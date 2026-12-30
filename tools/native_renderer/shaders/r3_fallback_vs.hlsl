// Substitute for vertex shaders that were not converted: position x matrix in c0-c3, TEXCOORD0, COLOR0.
#include "shaders/r3_common.hlsli"

cbuffer R3Draw : register(b0, space1) {
    float4x4 matMVP : packoffset(c0);
    R3_HEADER
};

#include "shaders/r3_fetch.hlsli"

R3V2P R3VSMain(uint vid : SV_VertexID) {
    R3V2P r = (R3V2P)0;
    r.pos = mul(R3Fetch(vid, R3_SLOT_POSITION0, float4(0, 0, 0, 1)), matMVP);
    r.t0.xy = R3Fetch(vid, R3_SLOT_TEXCOORD(0), float4(0, 0, 0, 1)).xy;
    r.t5 = R3Fetch(vid, R3_SLOT_COLOR0, float4(0.5, 0.5, 0.5, 1));
    return r;
}
