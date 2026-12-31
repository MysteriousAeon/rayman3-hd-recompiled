// Final pass: the scene (t0) through the gamma curve of the title (table of 256 values per channel in b0, computed from
// the ramp that D3D loads into the display output). The scene has its own resolution and is scaled to the window here,
// with black bars outside of the picture: bilinear, and from more than two scene pixels per window pixel on as
// the average of all scene pixels under the window pixel, because bilinear would leave some of them out.

#include "r3_resample.hlsli"

Texture2D<float4> r3Scene : register(t0);

#ifdef R3_PRESENT_TABLE_IN_SET  // PlayStation 4, see kSceneRanges in renderer.cpp
cbuffer R3Present : register(b1, space0) {
#else
cbuffer R3Present : register(b0, space1) {
#endif
    float4 r3Lut[256];  // rgb: output for the inputs 0..255
    float4 r3Gamma;  // x = 1: curve on
    float4 r3Map;  // scene pixel = window pixel * xy + zw
    float4 r3Rect;  // area of the picture in the window: x0, y0, x1, y1
    float4 r3Skip;  // hint for skipping a scene (scene_skip.h): opacity, progress, dark picture, 1 = PlayStation button
};

// --- Hint: hold this button to skip ------------------------------------------------------------------------------
// Drawn with distances to simple shapes, in units of 1/580 of the height of the picture: no texture and no text to
// translate. From the left: the controller button in a ring that fills up, the Backspace key, two arrows.
float R3Box(float2 p, float2 h, float r) {
    const float2 q = abs(p) - h + r;
    return length(max(q, 0)) + min(max(q.x, q.y), 0) - r;
}
float R3Arrow(float2 p, float w, float h) {  // triangle that points to the right, from x = 0 to w
    const float2 n = normalize(float2(h, w));
    return max(-p.x, dot(float2(p.x - w, abs(p.y)), n));
}
void R3Paint(inout float3 c, float3 color, float distance, float unit, float opacity) {
    c = lerp(c, color, saturate(0.5 - distance * unit) * opacity);
}
void R3Hint(inout float3 c, float2 pixel) {
    const float unit = (r3Rect.w - r3Rect.y) / 580.0;
    const float2 p = (pixel - r3Rect.zw) / unit + float2(112, 56);  // 0 = middle of the hint
    if (any(abs(p) > float2(80, 24))) return;
    const float3 white = 0.95;
    const float a = r3Skip.x, running = r3Skip.z;
    R3Paint(c, 0, R3Box(p, float2(72, 21), 21), unit, 0.6 * a);
    const float2 b = p - float2(-49, 0);
    if (r3Skip.w > 0.5) {
        R3Paint(c, 0.13, length(b) - 11, unit, a);
        R3Paint(c, float3(0.93, 0.42, 0.38), abs(length(b) - 5.6) - 1.1, unit, a);
    } else {
        R3Paint(c, float3(0.76, 0.16, 0.13), length(b) - 11, unit, a);
        const float upper = abs(R3Box(b - float2(0.2, -2.7), float2(2.9, 2.7), 2.2)) - 0.9;
        const float lower = abs(R3Box(b - float2(0.6, 2.7), float2(3.3, 2.7), 2.4)) - 0.9;
        const float back = R3Box(b - float2(-2.7, 0), float2(0.9, 6.3), 0.2);
        R3Paint(c, white, min(min(upper, lower), back), unit, a);
    }
    const float ring = abs(length(b) - 14.6) - 1.3;
    const float turn = frac(atan2(b.x, -b.y) / 6.2831853 + 1.0);  // 0 at the top, clockwise
    R3Paint(c, white, ring, unit, 0.25 * a * step(0.001, r3Skip.y));
    R3Paint(c, white, ring, unit, a * step(turn, r3Skip.y) * step(0.001, r3Skip.y));
    const float2 k = p - float2(-3, 0);
    R3Paint(c, white, abs(R3Box(k, float2(15, 10), 3)) - 0.7, unit, a);
    R3Paint(c, white, min(R3Box(k - float2(2, 0), float2(6, 0.9), 0.2), R3Arrow(float2(-k.x - 1, k.y), 7, 4.5)), unit, a);
    const float arrows = min(R3Arrow(p - float2(32, 0), 11, 8), R3Arrow(p - float2(44, 0), 11, 8));
    R3Paint(c, white, arrows, unit, max(a, 0.7 * running));
}

struct R3PresentV2P {
    float4 pos : SV_Position;
};

R3PresentV2P VSMain(uint vid : SV_VertexID) {
    R3PresentV2P o;
    float2 uv = float2((vid << 1) & 2, vid & 2);
    o.pos = float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}

float4 PSMain(R3PresentV2P i) : SV_Target {
    if (any(i.pos.xy < r3Rect.xy) || any(i.pos.xy >= r3Rect.zw)) return float4(0, 0, 0, 1);
    uint sw, sh;
    r3Scene.GetDimensions(sw, sh);
    const float2 center = i.pos.xy * r3Map.xy + r3Map.zw;
    const int2 size = int2(sw, sh);
    float3 c = max(r3Map.x, r3Map.y) > 2.001 ? R3Average(r3Scene, size, center, r3Map.xy) : R3Bilinear(r3Scene, size, center);
    if (r3Gamma.x > 0.5) {
        uint3 v = uint3(saturate(c) * 255.0 + 0.5);
        c = float3(r3Lut[v.r].r, r3Lut[v.g].g, r3Lut[v.b].b);
    }
    if (r3Skip.x + r3Skip.z > 0) {
        c *= 1 - r3Skip.z;
        R3Hint(c, i.pos.xy);
    }
    return float4(c, 1);
}
