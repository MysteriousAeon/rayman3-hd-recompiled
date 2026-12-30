// Baked ambient occlusion (baked_occlusion.h): one pass over the scene. The position in the world comes from the scene
// depth, the openness of the surface there from the sparse grid that occlusion_bake.cpp has made from the level.

Texture2D<float> r3Depth : register(t0);  // scene depth
Texture2D<uint2> r3Table : register(t1);  // hash table: key of a brick -> its place in the atlas
Texture3D<float4> r3Atlas : register(t2);  // bricks of 8 x 8 x 16: directions +x +y +z, then -x -y -z
SamplerState r3Linear : register(s3);  // linear, clamp

#include "shaders/r3_gpu.hlsli"

struct R3BakedConsts {  // BakedOcclusion::Consts
    float4 rayX;  // xyz: world direction per unit of ndc x and view depth
    float4 rayY;
    float4 rayZ;
    float4 eye;  // xyz: camera, from the middle of the level (BakedAo::origin)
    float4 rect;  // pixel -> ndc: xy * pixel + zw
    float4 depthFog;  // view depth = x / (depth - y); z, w: end of the fog, 1 / its length (0 = no fog)
    float4 atlas1;  // xyz: 1 / size of the atlas in texels, w: exponent
    uint4 size;  // x: entries of the table - 1, yz: size of the scene
};
R3_PUSH_CONSTANTS(R3BakedConsts, r3c);
#define r3RayX r3c.rayX
#define r3RayY r3c.rayY
#define r3RayZ r3c.rayZ
#define r3Eye r3c.eye
#define r3Rect r3c.rect
#define r3DepthFog r3c.depthFog
#define r3Atlas1 r3c.atlas1
#define r3Size r3c.size

static const float kVoxel = 0.5;  // kAoVoxel
static const float kCells = 7;  // kAoCells
static const uint kPerRow = 32;  // bricks in a row and in a column of the atlas (BakedOcclusion::kPerRow)

float R3ViewDepth(int2 p) { return r3DepthFog.x / (r3Depth.Load(int3(clamp(p, 0, int2(r3Size.yz) - 1), 0)) - r3DepthFog.y); }
float3 R3FromEye(int2 p, float w) {
    const float2 ndc = (p + 0.5) * r3Rect.xy + r3Rect.zw;
    return w * (r3RayX.xyz * ndc.x + r3RayY.xyz * ndc.y + r3RayZ.xyz);
}
float3 R3Shorter(float3 a, float3 b) { return dot(a, a) < dot(b, b) ? a : b; }

float R3Open(int2 p) {
    const float3 at = R3FromEye(p, R3ViewDepth(p));
    // Normal from the neighbors that continue the surface.
    const float3 dx = R3Shorter(at - R3FromEye(p - int2(1, 0), R3ViewDepth(p - int2(1, 0))), R3FromEye(p + int2(1, 0), R3ViewDepth(p + int2(1, 0))) - at);
    const float3 dy = R3Shorter(at - R3FromEye(p - int2(0, 1), R3ViewDepth(p - int2(0, 1))), R3FromEye(p + int2(0, 1), R3ViewDepth(p + int2(0, 1))) - at);
    float3 n = cross(dx, dy);
    n = dot(n, at) > 0 ? -n : n;  // towards the camera
    n /= max(length(n), 1e-20);

    const float3 g = (r3Eye.xyz + at) / kVoxel;
    const int3 brick = int3(floor(g / kCells));
    const uint3 b = uint3(brick + int3(1024, 1024, 512));  // AoBrickKey
    if (any(b > uint3(2047, 2047, 1023))) return 1.0;
    const uint key = b.x | (b.y << 11) | (b.z << 22);
    uint slot = 0xFFFFFFFF;
    uint i = (key * 2654435761u) >> 7;
    for (uint k = 0; k < 24; ++k, ++i) {
        i &= r3Size.x;
        const uint2 e = r3Table.Load(int3(i & 1023, i >> 10, 0));
        if (e.x == key) {
            slot = e.y;
            break;
        }
        if (e.x == 0xFFFFFFFF) return 1.0;  // no occlusion near here
    }
    if (slot == 0xFFFFFFFF) return 1.0;
    const float3 local = g - float3(brick) * kCells + 0.5;  // 0.5 ... 7.5: filtering stays inside of the brick
    const float3 corner = float3(slot % kPerRow, (slot / kPerRow) % kPerRow, slot / (kPerRow * kPerRow)) * float3(8, 8, 16);
    const float3 positive = r3Atlas.SampleLevel(r3Linear, (corner + local) * r3Atlas1.xyz, 0).rgb;
    const float3 negative = r3Atlas.SampleLevel(r3Linear, (corner + local + float3(0, 0, 8)) * r3Atlas1.xyz, 0).rgb;
    return dot(n * n, lerp(negative, positive, step(0.0, n)));
}

float4 ApplyVS(uint vid : SV_VertexID) : SV_Position {
    const float2 uv = float2((vid << 1) & 2, vid & 2);
    return float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
}

float4 ApplyPS(float4 pos : SV_Position) : SV_Target {
    const int2 p = int2(pos.xy);
    const float fog = r3DepthFog.w > 0 ? saturate((r3DepthFog.z - R3ViewDepth(p)) * r3DepthFog.w) : 1.0;
    return float4(lerp(1.0, pow(saturate(R3Open(p)), r3Atlas1.w), fog).xxx, 1.0);
}
