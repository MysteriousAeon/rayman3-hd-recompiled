// Rays for the baked ambient occlusion (src/occlusion_bake.h): how open the surroundings of a point are. The same as
// Openness and Bvh::Trace in occlusion_bake.cpp, which do it on the processor.

ByteAddressBuffer r3Nodes : register(t0);  // OcclusionScene::nodes
ByteAddressBuffer r3Triangles : register(t1);
ByteAddressBuffer r3Directions : register(t2);
ByteAddressBuffer r3Points : register(t3);  // OcclusionPoint
RWByteAddressBuffer r3Result : register(u4);  // float per point: 0 to 1, or -1 = inside of another object

#include "shaders/r3_gpu.hlsli"

struct R3BakeConsts {  // GpuOcclusionTracer::Consts
    uint points, nodes, rays, firstRays;
    float reach, lift, pad0, pad1;
};
R3_PUSH_CONSTANTS(R3BakeConsts, r3c);

float3 R3Safe(float3 v) { return select(abs(v) < 1e-12, select(v < 0, -1e-12, 1e-12), v); }

// Distance to the nearest triangle, or `reach`. back: it was hit from its invisible side.
float R3Trace(float3 o, float3 d, float reach, out bool back) {
    back = false;
    const float3 inv = 1.0 / R3Safe(d);
    uint i = 0;
    while (i < r3c.nodes) {
        const uint4 a = r3Nodes.Load4(32 * i), b = r3Nodes.Load4(32 * i + 16);
        const float3 t0 = (asfloat(a.xyz) - o) * inv, t1 = (asfloat(b.xyz) - o) * inv;
        const float3 lo = min(t0, t1), hi = max(t0, t1);
        if (max(max(lo.x, lo.y), max(lo.z, 0.0)) > min(min(hi.x, hi.y), min(hi.z, reach))) {
            i = a.w;
            continue;
        }
        for (uint k = b.w >> 8, end = k + (b.w & 255); k < end; ++k) {
            const float4 p0 = asfloat(r3Triangles.Load4(48 * k)), p1 = asfloat(r3Triangles.Load4(48 * k + 16)),
                         p2 = asfloat(r3Triangles.Load4(48 * k + 32));
            const float3 p = cross(d, p2.xyz);
            const float det = dot(p1.xyz, p);
            if (abs(det) < 1e-9) continue;
            const float3 s = o - p0.xyz, q = cross(s, p1.xyz);
            const float u = dot(s, p) / det, v = dot(d, q) / det, dist = dot(p2.xyz, q) / det;
            if (u < 0.0 || v < 0.0 || u + v > 1.0 || dist <= 1e-4 || dist >= reach) continue;
            reach = dist;
            back = dot(d, float3(p0.w, p1.w, p2.w)) > 0.0;
        }
        ++i;
    }
    return reach;
}

[numthreads(64, 1, 1)]
void TraceCS(uint3 id : SV_DispatchThreadID) {
    if (id.x >= r3c.points) return;
    const float3 p = asfloat(r3Points.Load3(24 * id.x)), n = asfloat(r3Points.Load3(24 * id.x + 12));
    const float sign = n.z < 0 ? -1.0 : 1.0, f = -1.0 / (sign + n.z), g = n.x * n.y * f;
    const float3 t = float3(1.0 + sign * n.x * n.x * f, sign * g, -sign * n.x), s = float3(g, sign + n.y * n.y * f, -n.y);
    const float3 o = p + n * r3c.lift;
    float closed = 0;
    uint behind = 0;
    for (uint i = 0; i < r3c.rays; ++i) {
        if (i == r3c.firstRays && closed == 0.0) break;  // nothing near in any direction
        const float3 d = asfloat(r3Directions.Load3(16 * i));
        bool back;
        const float dist = R3Trace(o, t * d.x + s * d.y + n * d.z, r3c.reach, back);
        closed += saturate(1.0 - dist / r3c.reach);
        behind += back ? 1 : 0;
    }
    r3Result.Store(4 * id.x, asuint(behind * 4 > r3c.rays ? -1.0 : 1.0 - closed / float(r3c.rays)));
}
