// Bink movies. The title decodes a frame on the CPU to three k_8 planes, Y (1280x720), Cr and Cb (640x360), in samplers
// 0, 1 and 2, and draws a rectangle in screen coordinates: DrawPrimitiveUP, triangle strip, 4 vertices (POSITION FLOAT3
// + TEXCOORD0 FLOAT2, 20 bytes). The original Bink shaders are inside the executable, not in the shader folder; this
// one was written from scratch. YUV to RGB uses the matrix in the title's pixel constants c0-c2 (BT.601): dot(cN, (Y,
// Cr, Cb, 1)).
#include "shaders/r3_common.hlsli"

cbuffer R3Draw : register(b0, space1) {
    float4 binkScreen : packoffset(c0);  // x, y = width, height of the viewport; z = 1 (y down) or -1
    R3_HEADER
};

cbuffer R3PixelConsts : register(b1, space1) {
    float4 yuvR : packoffset(c0);
    float4 yuvG : packoffset(c1);
    float4 yuvB : packoffset(c2);
};

#include "shaders/r3_fetch.hlsli"

Texture2D<float4> tY : register(t0);
Texture2D<float4> tCr : register(t1);
Texture2D<float4> tCb : register(t2);
SamplerState sY : register(s4);
SamplerState sCr : register(s5);
SamplerState sCb : register(s6);

R3V2P R3VSMain(uint vid : SV_VertexID) {
    R3V2P r = (R3V2P)0;
    float2 p = R3Fetch(vid, R3_SLOT_POSITION0, float4(0, 0, 0, 1)).xy / binkScreen.xy;
    r.pos = float4(p.x * 2 - 1, binkScreen.z * (1 - p.y * 2), 0, 1);
    r.t0.xy = R3Fetch(vid, R3_SLOT_TEXCOORD(0), float4(0, 0, 0, 1)).xy;
    return r;
}

float4 PSMain(R3V2P i) : SV_Target {
    float4 v = float4(tY.Sample(sY, i.t0.xy).r, tCr.Sample(sCr, i.t0.xy).r, tCb.Sample(sCb, i.t0.xy).r, 1);
    return float4(saturate(float3(dot(yuvR, v), dot(yuvG, v), dot(yuvB, v))), 1);
}
