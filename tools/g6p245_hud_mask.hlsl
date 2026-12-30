// G6-P245: the display's gamma ramp (256 entries), as apply_gamma_table_cs of the SDK, with the HUD mask in alpha
// (rex/r3hd_hud_mask.h). Made with FXC by g6p245_hud_mask_shader_build.py.
cbuffer Constants : register(b0) { uint2 size; };
Buffer<float4> ramp : register(t0);
Texture2D<float4> source : register(t1);
RWTexture2D<unorm float4> dest : register(u0);

// Kept in 2 bits: 0 no HUD, 1/3 and 2/3 the world still shows through, 1 HUD only (or nothing known).
float Mask(float a) { return a < 1.5 / 255.0 ? 0.0 : a < 0.5 ? 1.0 / 3.0 : a < 0.95 ? 2.0 / 3.0 : 1.0; }

[numthreads(16, 8, 1)]
void main(uint3 id : SV_DispatchThreadID) {
  if (any(id.xy >= size)) return;
  const float4 colour = source.Load(int3(id.xy, 0));
  const uint3 i = uint3(colour.rgb * 255.0 + 0.5);
  dest[id.xy] = float4(ramp[i.r].b, ramp[i.g].g, ramp[i.b].r, Mask(colour.a));
}
