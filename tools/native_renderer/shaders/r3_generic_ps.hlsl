// Substitute for pixel shaders that were not converted: texture of sampler 0 (TEXCOORD0) x color (TEXCOORD5).
#include "shaders/r3_common.hlsli"

Texture2D<float4> gTexture : register(t0);
SamplerState gSampler : register(s4);

cbuffer R3Draw : register(b0, space1) {
    R3_HEADER
};

float4 PSMain(R3V2P i) : SV_Target {
    float4 t = R3Tex(r3Misc.w, 0, gTexture, gSampler, i.t0.xy);
    float4 c;
    c.rgb = saturate(t.rgb * i.t5.rgb * r3Misc.y);
    c.a = r3Misc.z > 0.5 ? t.a : t.a * i.t5.a;
    clip(c.a - r3Misc.x);
    return c;
}
