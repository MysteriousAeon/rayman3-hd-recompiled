// Overlays of the runtime (Dear ImGui: settings, console, notifications). Vertices as ImDrawVert (20 bytes: position
// float2, uv float2, color RGBA8) in r3ImVerts (root SRV t1); b0 converts ImGui pixels to clip space.

cbuffer R3Imgui : register(b0, space1) {
    float4 r3ImScaleOffset;  // clip = pos * xy + zw
};

ByteAddressBuffer r3ImVerts : register(t1, space1);
Texture2D<float4> r3ImTex : register(t0);
SamplerState r3ImSamp : register(s1);

struct R3ImV2P {
    float4 pos : SV_Position;
    float2 uv : TEXCOORD0;
    float4 col : COLOR0;
};

R3ImV2P VSMain(uint vid : SV_VertexID) {
    const uint o = vid * 20;
    const float2 p = asfloat(r3ImVerts.Load2(o));
    const float2 uv = asfloat(r3ImVerts.Load2(o + 8));
    const uint c = r3ImVerts.Load(o + 16);
    R3ImV2P r;
    r.pos = float4(p * r3ImScaleOffset.xy + r3ImScaleOffset.zw, 0, 1);
    r.uv = uv;
    r.col = float4(c & 255u, (c >> 8) & 255u, (c >> 16) & 255u, c >> 24) / 255.0;
    return r;
}

float4 PSMain(R3ImV2P i) : SV_Target {
    return i.col * r3ImTex.Sample(r3ImSamp, i.uv);
}
