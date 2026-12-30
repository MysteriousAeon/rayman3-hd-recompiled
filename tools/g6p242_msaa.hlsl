// G6-P242: the copies around the multisampled world. Original code, MIT like the rest of the project.
struct Out { float4 color : SV_Target0; float depth : SV_Depth; };

void vs_main(uint id : SV_VertexID, out float4 position : SV_Position) {
  position = float4(float2((id << 1) & 2, id & 2) * float2(2, -2) + float2(-1, 1), 0, 1);
}

#ifdef LOAD  // one sample a pixel to all four
Texture2D<float4> g_color : register(t0);
Texture2D<float> g_depth : register(t1);
Out ps_main(float4 position : SV_Position) {
  Out o;
  o.color = g_color.Load(int3(position.xy, 0));
  o.depth = g_depth.Load(int3(position.xy, 0));
  return o;
}
#endif

#ifdef BLEND  // colour only
Texture2D<float4> g_color : register(t0);
float4 blend_main(float4 position : SV_Position) : SV_Target0 { return g_color.Load(int3(position.xy, 0)); }
#endif

#ifdef STORE  // colour: the mean; depth: one sample, never a mean of near and far
Texture2DMS<float4, 4> g_color : register(t0);
Texture2DMS<float, 4> g_depth : register(t1);
Out ps_main(float4 position : SV_Position) {
  Out o;
  const int2 p = int2(position.xy);
  o.color = (g_color.Load(p, 0) + g_color.Load(p, 1) + g_color.Load(p, 2) + g_color.Load(p, 3)) * 0.25f;
  o.depth = g_depth.Load(p, 0);
  return o;
}
#endif

#ifdef MARK  // after STORE: the stencil mark, from the same sample as the depth (the value is the stencil reference)
Texture2DMS<uint4, 4> g_stencil : register(t1);
void mark_main(float4 position : SV_Position) {
  if (g_stencil.Load(int2(position.xy), 0).g == 0) discard;
}
#endif
