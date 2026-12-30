// SMAA 1x (Jimenez et al., iryoku/smaa) on the scene, before the gamma curve. The title has MLAA by the same authors
// (the passes mlaa_edge, mlaa_weight and mlaa_blend, which are left out); SMAA is its successor. Three full-screen
// passes:
//   EdgeVS/EdgePS      edges from the luminance of the scene (t0) -> edge target
//   WeightVS/WeightPS  blending weights (t0 edges, t1 AreaTex, t2 SearchTex) -> weight target
//   BlendVS/BlendPS    blending of neighbors (t0 scene, t1 weights) -> picture

cbuffer R3Smaa : register(b0, space1) {
    float4 r3SmaaMetrics;  // 1/width, 1/height, width, height of the scene
};

#define SMAA_RT_METRICS r3SmaaMetrics
#define SMAA_PRESET_HIGH
#define SMAA_CUSTOM_SL 1

SamplerState LinearSampler : register(s4);  // linear, clamp
SamplerState PointSampler : register(s5);  // nearest, clamp

// As SMAA_HLSL_4_1 in SMAA.hlsl, but with samplers in registers instead of effect state blocks.
#define SMAATexture2D(tex) Texture2D tex
#define SMAATexturePass2D(tex) tex
#define SMAASampleLevelZero(tex, coord) tex.SampleLevel(LinearSampler, coord, 0)
#define SMAASampleLevelZeroPoint(tex, coord) tex.SampleLevel(PointSampler, coord, 0)
#define SMAASampleLevelZeroOffset(tex, coord, offset) tex.SampleLevel(LinearSampler, coord, 0, offset)
#define SMAASample(tex, coord) tex.Sample(LinearSampler, coord)
#define SMAASamplePoint(tex, coord) tex.Sample(PointSampler, coord)
#define SMAASampleOffset(tex, coord, offset) tex.Sample(LinearSampler, coord, offset)
#define SMAA_FLATTEN [flatten]
#define SMAA_BRANCH [branch]
#define SMAATexture2DMS2(tex) Texture2DMS<float4, 2> tex
#define SMAALoad(tex, pos, sample) tex.Load(pos, sample)
#define SMAAGather(tex, coord) tex.Gather(LinearSampler, coord, 0)

#include "smaa/SMAA.hlsl"

Texture2D r3T0 : register(t0);
Texture2D r3T1 : register(t1);
Texture2D r3T2 : register(t2);

struct R3SmaaV2P {
    float4 pos : SV_Position;
    float2 uv : TEXCOORD0;
    float2 pix : TEXCOORD1;
    float4 off0 : TEXCOORD2;
    float4 off1 : TEXCOORD3;
    float4 off2 : TEXCOORD4;
};

R3SmaaV2P R3SmaaBase(uint vid) {
    R3SmaaV2P o = (R3SmaaV2P)0;
    o.uv = float2((vid << 1) & 2, vid & 2);  // full-screen triangle
    o.pos = float4(o.uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}

R3SmaaV2P EdgeVS(uint vid : SV_VertexID) {
    R3SmaaV2P o = R3SmaaBase(vid);
    float4 off[3];
    SMAAEdgeDetectionVS(o.uv, off);
    o.off0 = off[0];
    o.off1 = off[1];
    o.off2 = off[2];
    return o;
}

float4 EdgePS(R3SmaaV2P i) : SV_Target {
    float4 off[3] = {i.off0, i.off1, i.off2};
    return float4(SMAALumaEdgeDetectionPS(i.uv, off, r3T0), 0, 0);  // discards pixels without an edge; the depth of the others is 0
}

R3SmaaV2P WeightVS(uint vid : SV_VertexID) {
    R3SmaaV2P o = R3SmaaBase(vid);
    float4 off[3];
    o.pos.z = 0.5;  // the depth test passes where the edge pass wrote 0
    SMAABlendingWeightCalculationVS(o.uv, o.pix, off);
    o.off0 = off[0];
    o.off1 = off[1];
    o.off2 = off[2];
    return o;
}

float4 WeightPS(R3SmaaV2P i) : SV_Target {
    float4 off[3] = {i.off0, i.off1, i.off2};
    return SMAABlendingWeightCalculationPS(i.uv, i.pix, off, r3T0, r3T1, r3T2, float4(0, 0, 0, 0));
}

R3SmaaV2P BlendVS(uint vid : SV_VertexID) {
    R3SmaaV2P o = R3SmaaBase(vid);
    float4 off;
    SMAANeighborhoodBlendingVS(o.uv, off);
    o.off0 = off;
    return o;
}

float4 BlendPS(R3SmaaV2P i) : SV_Target {
    return SMAANeighborhoodBlendingPS(i.uv, i.off0, r3T0, r3T1);
}
