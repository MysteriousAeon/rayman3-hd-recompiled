// Ambient occlusion of the scene: XeGTAO (Intel, MIT, third_party/xegtao) on the scene depth. The title has no G-buffer,
// so the normals are made from the depth as well. Passes (ambient_occlusion.h):
//   DepthCS                               scene depth (t0) -> view depth with 5 levels (u2-u6)
//   MainMediumCS, MainHighCS view depth (t0) -> occlusion (u2), edges (u3)
//   Blur0CS - Blur3CS                     occlusion (t0), view depth (t1) -> occlusion (u2)
//   ApplyVS/ApplyPS                       occlusion (t0), view depth (t1) -> factor (blended: scene * factor)
// They cover the whole scene target. The bars around the picture have depth 1 and the last pass leaves them out.

// 32-bit floats: normals made from a 16-bit depth show as stripes on flat walls.
#define XE_GTAO_USE_HALF_FLOAT_PRECISION 0
#define XE_GTAO_FP32_DEPTHS
#define XE_GTAO_GENERATE_NORMALS_INPLACE
#define VA_SATURATE saturate  // from vaShared.hlsl of the sample that XeGTAO comes with
#include "third_party/xegtao/XeGTAO.h"

#include "shaders/r3_gpu.hlsli"

struct R3GtaoConsts {  // AmbientOcclusion::Consts
    GTAOConstants gtao;
    float4 fog;  // fogParam of the title: x > 0 = on, y = start, z = end (view depth)
    float4 apply;  // x = exponent of the factor; yzw: depth of a reflecting floor = y * pixel x + z * pixel y + w, 0 = none
};
R3_PUSH_CONSTANTS(R3GtaoConsts, r3c);
#define r3Gtao r3c.gtao
#define r3Fog r3c.fog
#define r3Apply r3c.apply

#include "third_party/xegtao/XeGTAO.hlsli"

SamplerState r3Point : register(s7);  // nearest, clamp
Texture2D<float> r3DepthT0 : register(t0);
Texture2D<uint> r3TermT0 : register(t0);
Texture2D<float> r3DepthT1 : register(t1);
RWTexture2D<float> r3Depth0 : register(u2);
RWTexture2D<float> r3Depth1 : register(u3);
RWTexture2D<float> r3Depth2 : register(u4);
RWTexture2D<float> r3Depth3 : register(u5);
RWTexture2D<float> r3Depth4 : register(u6);
R3_IMAGE_FORMAT("r8ui") RWTexture2D<uint> r3TermOut : register(u2);
R3_IMAGE_FORMAT("r8") RWTexture2D<unorm float> r3EdgesOut : register(u3);

// The same noise in every frame (NoiseIndex 0 in XeGTAO): there is no temporal anti-aliasing here that would average it.
// It is spread so evenly over neighboring pixels that the blur below removes it.
float2 R3Noise(uint2 p) {
    const uint index = HilbertIndex(p.x % XE_HILBERT_WIDTH, p.y % XE_HILBERT_WIDTH);
    return frac(0.5 + index * float2(0.75487766624669276005, 0.5698402909980532659114));
}

// View depth of four pixels (p = the first one, in the order of GatherRed). A reflecting floor counts as empty: the title draws
// it as a transparent plane that writes depth. Taken for a solid one, it darkened the edges that touch it, also where they glow.
float4 R3ViewDepth(uint2 p, float4 depth) {
    const float4 x = p.x + float4(0, 1, 1, 0), y = p.y + float4(1, 1, 0, 0);
    const float4 glass = r3Apply.y * x + r3Apply.z * y + r3Apply.w;
    // The rasterizer moves corners by up to 1/256 of a pixel.
    const float same = 2e-6 + 0.02 * (abs(r3Apply.y) + abs(r3Apply.z));
    depth = lerp(depth, 1.0, float4(abs(depth - glass) < same));
    return float4(XeGTAO_ClampDepth(XeGTAO_ScreenSpaceToViewSpaceDepth(depth.x, r3Gtao)),
                  XeGTAO_ClampDepth(XeGTAO_ScreenSpaceToViewSpaceDepth(depth.y, r3Gtao)),
                  XeGTAO_ClampDepth(XeGTAO_ScreenSpaceToViewSpaceDepth(depth.z, r3Gtao)),
                  XeGTAO_ClampDepth(XeGTAO_ScreenSpaceToViewSpaceDepth(depth.w, r3Gtao)));
}

// One value of the next smaller level from four of the last one, which lie `step` apart.
float R3NextDepth(uint2 g, uint step) {
    const float d = XeGTAO_DepthMIPFilter(g_scratchDepths[g.x][g.y], g_scratchDepths[g.x + step][g.y],
                                          g_scratchDepths[g.x][g.y + step], g_scratchDepths[g.x + step][g.y + step], r3Gtao);
    g_scratchDepths[g.x][g.y] = d;
    return d;
}

// XeGTAO_PrefilterDepths16x16 with R3ViewDepth.
[numthreads(8, 8, 1)]
void DepthCS(uint2 id : SV_DispatchThreadID, uint2 group : SV_GroupThreadID) {
    const uint2 p = id * 2;
    const float4 d = R3ViewDepth(p, r3DepthT0.GatherRed(r3Point, float2(p) * r3Gtao.ViewportPixelSize, int2(1, 1)));
    r3Depth0[p] = d.w;
    r3Depth0[p + uint2(1, 0)] = d.z;
    r3Depth0[p + uint2(0, 1)] = d.x;
    r3Depth0[p + uint2(1, 1)] = d.y;
    const float next = XeGTAO_DepthMIPFilter(d.w, d.z, d.x, d.y, r3Gtao);
    r3Depth1[id] = next;
    g_scratchDepths[group.x][group.y] = next;
    GroupMemoryBarrierWithGroupSync();
    if (all(group % 2 == 0)) r3Depth2[id / 2] = R3NextDepth(group, 1);
    GroupMemoryBarrierWithGroupSync();
    if (all(group % 4 == 0)) r3Depth3[id / 4] = R3NextDepth(group, 2);
    GroupMemoryBarrierWithGroupSync();
    if (all(group % 8 == 0)) r3Depth4[id / 8] = R3NextDepth(group, 4);
}

void R3Main(uint2 p, float slices, float steps) {
    // The normal given here is replaced inside (XE_GTAO_GENERATE_NORMALS_INPLACE).
    XeGTAO_MainPass(p, slices, steps, R3Noise(p), float3(0, 0, -1), r3Gtao, r3DepthT0, r3Point, r3TermOut, r3EdgesOut);
}

[numthreads(8, 8, 1)]
void MainMediumCS(uint2 p : SV_DispatchThreadID) { R3Main(p, 2, 2); }

[numthreads(8, 8, 1)]
void MainHighCS(uint2 p : SV_DispatchThreadID) { R3Main(p, 3, 3); }

// Our own blur instead of XeGTAO_Denoise, which leaves the rest of the noise to temporal anti-aliasing. 16 pixels per pass:
// four blocks of 2x2, `spacing` pixels apart, the first one at p + first. A pixel counts by how close it lies to the plane
// through p, so the blur follows sloped floors and stops at edges. Two dense passes, then two wide ones; each pair is
// shifted by half a pixel to both sides, so the picture stays in place.
void R3Blur(uint2 p, int first, int spacing, float gain) {
    const float2 px = r3Gtao.ViewportPixelSize;
    const float4 a = r3DepthT1.GatherRed(r3Point, p * px);  // the block that ends at p: x = left, y = p, z = above
    const float4 b = r3DepthT1.GatherRed(r3Point, (p + 1) * px);  // the block that starts at p: x = below, z = right
    const float z = a.y;
    const float2 before = z - float2(a.x, a.z), after = float2(b.z, b.x) - z;
    const float2 slope = lerp(before, after, step(abs(after), abs(before)));  // on the side where the surface continues
    const float scale = 1.0 / (z * 0.01 + dot(abs(slope), 0.5) + 1e-4);
    float weight = 0.25;  // p itself: at a thin edge no other pixel may count
    float sum = r3TermT0.Load(int3(p, 0)) * weight;
    for (int i = 0; i < 4; ++i) {
        const int2 o = int2(i & 1, i >> 1) * spacing + first;
        const float2 corner = (int2(p) + o + 1) * px;  // where the four pixels meet
        const float4 depth = r3DepthT1.GatherRed(r3Point, corner), term = r3TermT0.GatherRed(r3Point, corner);
        const float4 plane = z + slope.x * (o.x + float4(0, 1, 1, 0)) + slope.y * (o.y + float4(1, 1, 0, 0));
        const float4 w = saturate(1.5 - abs(depth - plane) * scale);
        sum += dot(term, w);
        weight += dot(w, 1.0);
    }
    r3TermOut[p] = uint(min(sum / weight * gain, 255.0) + 0.5);
}

[numthreads(8, 8, 1)]
void Blur0CS(uint2 p : SV_DispatchThreadID) { R3Blur(p, -2, 2, 1.0); }

[numthreads(8, 8, 1)]
void Blur1CS(uint2 p : SV_DispatchThreadID) { R3Blur(p, -1, 2, 1.0); }

[numthreads(8, 8, 1)]
void Blur2CS(uint2 p : SV_DispatchThreadID) { R3Blur(p, -3, 4, 1.0); }

[numthreads(8, 8, 1)]
void Blur3CS(uint2 p : SV_DispatchThreadID) { R3Blur(p, -2, 4, XE_GTAO_OCCLUSION_TERM_SCALE); }

float4 ApplyVS(uint vid : SV_VertexID) : SV_Position {
    const float2 uv = float2((vid << 1) & 2, vid & 2);
    return float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
}

float4 ApplyPS(float4 pos : SV_Position) : SV_Target {
    const int3 p = int3(pos.xy, 0);
    const float term = r3TermT0.Load(p) / 255.0;
    // Where the title fades to the color of the fog, the occlusion fades with it.
    const float fog = r3Fog.x > 0 ? saturate((r3Fog.z - r3DepthT1.Load(p)) / max(r3Fog.z - r3Fog.y, 1e-3)) : 1.0;
    return float4(lerp(1.0, pow(saturate(term), r3Apply.x), fog).xxx, 1.0);
}
