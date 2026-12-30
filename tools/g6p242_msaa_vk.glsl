// G6-P242: the copies around the multisampled world, Vulkan. The same as g6p242_msaa.hlsl.
#version 450
#extension GL_EXT_samplerless_texture_functions : require
#ifdef VERTEX
void main() { gl_Position = vec4(vec2((gl_VertexIndex << 1) & 2, gl_VertexIndex & 2) * 2.0 - 1.0, 0.0, 1.0); }
#endif
#ifdef LOAD
layout(set = 0, binding = 0) uniform texture2D g_color;
layout(set = 1, binding = 0) uniform texture2D g_depth;
layout(location = 0) out vec4 o_color;
void main() {
  const ivec2 p = ivec2(gl_FragCoord.xy);
  o_color = texelFetch(g_color, p, 0);
  gl_FragDepth = texelFetch(g_depth, p, 0).r;
}
#endif
#ifdef BLEND
layout(set = 0, binding = 0) uniform texture2D g_color;
layout(location = 0) out vec4 o_color;
void main() { o_color = texelFetch(g_color, ivec2(gl_FragCoord.xy), 0); }
#endif
#ifdef STORE
layout(set = 0, binding = 0) uniform texture2DMS g_color;
layout(set = 1, binding = 0) uniform texture2DMS g_depth;
layout(location = 0) out vec4 o_color;
void main() {
  const ivec2 p = ivec2(gl_FragCoord.xy);
  o_color = (texelFetch(g_color, p, 0) + texelFetch(g_color, p, 1) + texelFetch(g_color, p, 2) + texelFetch(g_color, p, 3)) * 0.25;
  gl_FragDepth = texelFetch(g_depth, p, 0).r;
}
#endif
#ifdef MARK
layout(set = 1, binding = 1) uniform utexture2DMS g_stencil;
void main() { if (texelFetch(g_stencil, ivec2(gl_FragCoord.xy), 0).r == 0u) discard; }
#endif
