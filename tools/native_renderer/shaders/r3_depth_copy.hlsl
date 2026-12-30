// Copy of the scene depth for soft particles, when the title changes the depth between its own copy and the particles.
// Normally they read the depth itself.

Texture2D<float> r3Depth : register(t0);

float4 VSMain(uint vid : SV_VertexID) : SV_Position {
    float2 uv = float2((vid << 1) & 2, vid & 2);
    return float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
}

float PSMain(float4 pos : SV_Position) : SV_Target {
    return r3Depth.Load(int3(pos.xy, 0));
}
