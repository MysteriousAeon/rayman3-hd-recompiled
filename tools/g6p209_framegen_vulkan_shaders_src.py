"""G6-P209: Original MIT-licensed GLSL 450 compute shaders for Vulkan image-based Frame Generation.

Algorithmically identical to tools/g6p184_framegen_shaders_src.py (D3D12 HLSL).
Compiled deterministically at build time by tools/g6p209_framegen_vulkan_shader_build.py
using the pinned glslangValidator from external/rexglue-sdk/thirdparty/glslang.
Contains zero proprietary Xbox 360 or Xenia shader code.
"""

COMMON_HEADER = r"""#version 450

layout(push_constant) uniform SynthCB {
  uint full_w;
  uint full_h;
  uint dst_w;
  uint dst_h;
  uint src_w;
  uint src_h;
  uint search_radius;
  uint use_prior;
  uint synth_mode;
  float cut_threshold;
  float hud_threshold;
  float mv_scale;
} cb;
"""

SHADERS_GLSL: dict[str, str] = {
    'luma_downsample_init_cs': COMMON_HEADER + r"""
layout(set = 0, binding = 0) uniform sampler2D g_src_rgba0;
layout(set = 0, binding = 1) uniform sampler2D g_src_rgba1;
layout(set = 0, binding = 4, r8) uniform writeonly image2D g_out_luma0;
layout(set = 0, binding = 5, r8) uniform writeonly image2D g_out_luma1;
layout(set = 0, binding = 6, std430) buffer CutStats { uint data[]; } g_out_stats;

float RgbToLuma(vec3 c) {
  return dot(c, vec3(0.299, 0.587, 0.114));
}

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;
void main() {
  uvec2 dtid = gl_GlobalInvocationID.xy;
  if (dtid.x >= cb.dst_w || dtid.y >= cb.dst_h) return;
  vec2 uv = (vec2(dtid) + 0.5) / vec2(cb.dst_w, cb.dst_h);
  vec4 c0 = textureLod(g_src_rgba0, uv, 0.0);
  vec4 c1 = textureLod(g_src_rgba1, uv, 0.0);
  float l0 = RgbToLuma(c0.rgb);
  float l1 = RgbToLuma(c1.rgb);
  imageStore(g_out_luma0, ivec2(dtid), vec4(l0, 0.0, 0.0, 0.0));
  imageStore(g_out_luma1, ivec2(dtid), vec4(l1, 0.0, 0.0, 0.0));
  if ((dtid.x & 3u) == 0u && (dtid.y & 3u) == 0u) {
    float ad = abs(l1 - l0);
    atomicAdd(g_out_stats.data[0], uint(round(ad * 255.0)));
    atomicAdd(g_out_stats.data[1], 1u);
    if (ad > 0.12) atomicAdd(g_out_stats.data[2], 1u);
    if (min(c0.a, c1.a) > 0.5) atomicAdd(g_out_stats.data[3], 1u);
  }
}
""",
    'luma_downsample_2x_cs': COMMON_HEADER + r"""
layout(set = 0, binding = 0) uniform sampler2D g_luma0;
layout(set = 0, binding = 1) uniform sampler2D g_luma1;
layout(set = 0, binding = 4, r8) uniform writeonly image2D g_out_luma0;
layout(set = 0, binding = 5, r8) uniform writeonly image2D g_out_luma1;

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;
void main() {
  uvec2 dtid = gl_GlobalInvocationID.xy;
  if (dtid.x >= cb.dst_w || dtid.y >= cb.dst_h) return;
  vec2 uv = (vec2(dtid) + 0.5) / vec2(cb.dst_w, cb.dst_h);
  float l0 = textureLod(g_luma0, uv, 0.0).r;
  float l1 = textureLod(g_luma1, uv, 0.0).r;
  imageStore(g_out_luma0, ivec2(dtid), vec4(l0, 0.0, 0.0, 0.0));
  imageStore(g_out_luma1, ivec2(dtid), vec4(l1, 0.0, 0.0, 0.0));
}
""",
    'block_match_cs': COMMON_HEADER + r"""
layout(set = 0, binding = 0) uniform sampler2D g_luma0;
layout(set = 0, binding = 1) uniform sampler2D g_luma1;
layout(set = 0, binding = 2) uniform sampler2D g_prior_mv;
layout(set = 0, binding = 4, rg16f) uniform writeonly image2D g_out_mv;

float BlockCost(vec2 pA, vec2 pB, vec2 inv_size) {
  float sad = 0.0;
  for (int dy = -2; dy <= 2; ++dy) {
    for (int dx = -2; dx <= 2; ++dx) {
      vec2 off = vec2(float(dx), float(dy));
      float a = textureLod(g_luma0, (pA + off + 0.5) * inv_size, 0.0).r;
      float b = textureLod(g_luma1, (pB + off + 0.5) * inv_size, 0.0).r;
      sad += abs(a - b);
    }
  }
  return sad;
}

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;
void main() {
  uvec2 dtid = gl_GlobalInvocationID.xy;
  if (dtid.x >= cb.dst_w || dtid.y >= cb.dst_h) return;
  vec2 inv_src = 1.0 / vec2(cb.src_w, cb.src_h);
  vec2 pA = (vec2(dtid) + 0.5) * (vec2(cb.src_w, cb.src_h) / vec2(cb.dst_w, cb.dst_h));

  vec2 base_mv = vec2(0.0, 0.0);
  if (cb.use_prior != 0u) {
    vec2 prior_uv = (vec2(dtid) + 0.5) / vec2(cb.dst_w, cb.dst_h);
    base_mv = textureLod(g_prior_mv, prior_uv, 0.0).xy * 2.0;
  }

  float zero_cost = BlockCost(pA, pA, inv_src);
  float best_cost = zero_cost;
  vec2 best_mv = vec2(0.0, 0.0);

  if (cb.use_prior != 0u) {
    float prior_cost = BlockCost(pA, pA + base_mv, inv_src);
    if (prior_cost + 0.002 < best_cost) {
      best_cost = prior_cost;
      best_mv = base_mv;
    }
  }

  int r = int(cb.search_radius);
  int step = (r > 6) ? 2 : 1;
  vec2 center_mv = best_mv;

  for (int dy = -r; dy <= r; dy += step) {
    for (int dx = -r; dx <= r; dx += step) {
      if (dx == 0 && dy == 0) continue;
      vec2 cand = center_mv + vec2(float(dx), float(dy));
      float c = BlockCost(pA, pA + cand, inv_src) + 0.0015 * length(cand);
      if (c < best_cost) {
        best_cost = c;
        best_mv = cand;
      }
    }
  }

  if (step > 1) {
    vec2 refine_center = best_mv;
    for (int dy = -1; dy <= 1; ++dy) {
      for (int dx = -1; dx <= 1; ++dx) {
        if (dx == 0 && dy == 0) continue;
        vec2 cand = refine_center + vec2(float(dx), float(dy));
        float c = BlockCost(pA, pA + cand, inv_src) + 0.0015 * length(cand);
        if (c < best_cost) {
          best_cost = c;
          best_mv = cand;
        }
      }
    }
  }

  float c0 = BlockCost(pA, pA + best_mv, inv_src);
  float cx_m = BlockCost(pA, pA + best_mv + vec2(-1.0, 0.0), inv_src);
  float cx_p = BlockCost(pA, pA + best_mv + vec2( 1.0, 0.0), inv_src);
  float cy_m = BlockCost(pA, pA + best_mv + vec2(0.0, -1.0), inv_src);
  float cy_p = BlockCost(pA, pA + best_mv + vec2(0.0,  1.0), inv_src);
  float denom_x = (cx_m - 2.0 * c0 + cx_p);
  float denom_y = (cy_m - 2.0 * c0 + cy_p);
  float sub_x = (abs(denom_x) > 1e-4) ? clamp(0.5 * (cx_m - cx_p) / denom_x, -0.5, 0.5) : 0.0;
  float sub_y = (abs(denom_y) > 1e-4) ? clamp(0.5 * (cy_m - cy_p) / denom_y, -0.5, 0.5) : 0.0;
  best_mv += vec2(sub_x, sub_y);

  if (zero_cost <= c0 + 0.015) best_mv = vec2(0.0, 0.0);
  imageStore(g_out_mv, ivec2(dtid), vec4(best_mv, 0.0, 0.0));
}
""",
    'flow_smooth_cs': COMMON_HEADER + r"""
layout(set = 0, binding = 2) uniform sampler2D g_prior_mv;
layout(set = 0, binding = 4, rg16f) uniform writeonly image2D g_out_mv;

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;
void main() {
  uvec2 dtid = gl_GlobalInvocationID.xy;
  if (dtid.x >= cb.dst_w || dtid.y >= cb.dst_h) return;
  vec2 v[9];
  int k = 0;
  for (int dy = -1; dy <= 1; ++dy) {
    for (int dx = -1; dx <= 1; ++dx) {
      ivec2 p = clamp(ivec2(dtid) + ivec2(dx, dy), ivec2(0, 0), ivec2(int(cb.dst_w) - 1, int(cb.dst_h) - 1));
      v[k++] = texelFetch(g_prior_mv, p, 0).xy;
    }
  }
  float best_dist = 1e9;
  vec2 best_v = v[4];
  for (int i = 0; i < 9; ++i) {
    float d = 0.0;
    for (int j = 0; j < 9; ++j) {
      vec2 diff = v[i] - v[j];
      d += abs(diff.x) + abs(diff.y);
    }
    if (d < best_dist) {
      best_dist = d;
      best_v = v[i];
    }
  }
  imageStore(g_out_mv, ivec2(dtid), vec4(best_v, 0.0, 0.0));
}
""",
    'synthesize_midpoint_cs': COMMON_HEADER + r"""
layout(set = 0, binding = 0) uniform sampler2D g_src_rgba0;
layout(set = 0, binding = 1) uniform sampler2D g_src_rgba1;
layout(set = 0, binding = 2) uniform sampler2D g_mv_fwd;
layout(set = 0, binding = 3) uniform sampler2D g_mv_bwd;
layout(set = 0, binding = 4, rgba8) uniform writeonly image2D g_out_rgba;
layout(set = 0, binding = 6, std430) readonly buffer CutStats { uint data[]; } g_cut_stats;
layout(set = 0, binding = 7, std430) buffer QualStats { uint data[]; } g_qual_stats;

// G6-P245: the middle between a colour of each picture. With the HUD known, a colour counts only when the HUD covers its
// place as much as the pixel being made: nothing is taken from under the HUD, and the world behind a clear panel moves.
vec4 Blend(vec4 a, vec4 b, bool hud_known, float hud, out float err) {
  bool bad_a = hud_known && abs(a.a - hud) > 0.1, bad_b = hud_known && abs(b.a - hud) > 0.1;
  err = length(a.rgb - b.rgb);
  if (bad_a && bad_b) {
    err = 1.0;
    return b;
  }
  if (bad_a || bad_b) {
    err = 0.1;
    return bad_a ? b : a;
  }
  return 0.5 * (a + b);
}

layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;
void main() {
  uvec2 dtid = gl_GlobalInvocationID.xy;
  if (dtid.x >= cb.full_w || dtid.y >= cb.full_h) return;
  vec2 inv_full = 1.0 / vec2(cb.full_w, cb.full_h);
  vec2 uv = (vec2(dtid) + 0.5) * inv_full;
  bool record_sample = ((dtid.x & 7u) == 0u) && ((dtid.y & 7u) == 0u);

  vec4 c0_static = textureLod(g_src_rgba0, uv, 0.0);
  vec4 c1_static = textureLod(g_src_rgba1, uv, 0.0);

  if (cb.synth_mode == 0u) {
    imageStore(g_out_rgba, ivec2(dtid), vec4(c1_static.rgb, 1.0));
    return;
  }
  if (cb.synth_mode == 1u) {
    imageStore(g_out_rgba, ivec2(dtid), vec4(0.5 * (c0_static.rgb + c1_static.rgb), 1.0));
    return;
  }

  if (record_sample) atomicAdd(g_qual_stats.data[0], 1u);

  uint sum_diff = g_cut_stats.data[0];
  uint sample_cnt = max(g_cut_stats.data[1], 1u);
  uint high_cnt = g_cut_stats.data[2];
  float global_mad = (float(sum_diff) / float(sample_cnt)) / 255.0;
  float high_frac = float(high_cnt) / float(sample_cnt);
  if (global_mad > cb.cut_threshold && high_frac > 0.65) {
    if (record_sample) atomicAdd(g_qual_stats.data[2], 1u);
    imageStore(g_out_rgba, ivec2(dtid), vec4(c1_static.rgb, 1.0));
    return;
  }

  // G6-P245: alpha is the title's HUD (rex/r3hd_hud_mask.h): 0 none, 1/3 lightly over the world, 2/3 and 1 HUD; 1 all
  // over a picture when that is not known. The HUD is shown as in the newer picture: never moved, never blended.
  bool hud_known = g_cut_stats.data[3] * 2u < sample_cnt;
  float hud = hud_known ? max(c0_static.a, c1_static.a) : 0.0;
  if (hud > 0.5) {
    if (record_sample) atomicAdd(g_qual_stats.data[1], 1u);
    imageStore(g_out_rgba, ivec2(dtid), vec4(c1_static.rgb, 1.0));
    return;
  }

  float static_diff = max(abs(c0_static.r - c1_static.r),
                      max(abs(c0_static.g - c1_static.g), abs(c0_static.b - c1_static.b)));
  if (static_diff < cb.hud_threshold) {
    float thr = cb.hud_threshold * 1.8;
    float d_px = length(textureLod(g_src_rgba0, uv + vec2( 2.0,  0.0) * inv_full, 0.0).rgb -
                        textureLod(g_src_rgba1, uv + vec2( 2.0,  0.0) * inv_full, 0.0).rgb);
    float d_nx = length(textureLod(g_src_rgba0, uv + vec2(-2.0,  0.0) * inv_full, 0.0).rgb -
                        textureLod(g_src_rgba1, uv + vec2(-2.0,  0.0) * inv_full, 0.0).rgb);
    float d_py = length(textureLod(g_src_rgba0, uv + vec2( 0.0,  2.0) * inv_full, 0.0).rgb -
                        textureLod(g_src_rgba1, uv + vec2( 0.0,  2.0) * inv_full, 0.0).rgb);
    float d_ny = length(textureLod(g_src_rgba0, uv + vec2( 0.0, -2.0) * inv_full, 0.0).rgb -
                        textureLod(g_src_rgba1, uv + vec2( 0.0, -2.0) * inv_full, 0.0).rgb);
    int static_neighbors = (d_px < thr ? 1 : 0) + (d_nx < thr ? 1 : 0) +
                           (d_py < thr ? 1 : 0) + (d_ny < thr ? 1 : 0);
    if (static_neighbors >= 3) {
      if (record_sample) atomicAdd(g_qual_stats.data[1], 1u);
      imageStore(g_out_rgba, ivec2(dtid), vec4(c1_static.rgb, 1.0));
      return;
    }
  }

  vec2 mv_fwd = textureLod(g_mv_fwd, uv, 0.0).xy * cb.mv_scale;
  vec2 mv_bwd = textureLod(g_mv_bwd, uv, 0.0).xy * cb.mv_scale;
  vec2 v_est = 0.5 * (mv_fwd - mv_bwd);
  vec2 uv0 = clamp(uv - 0.5 * v_est * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  vec2 uv1 = clamp(uv + 0.5 * v_est * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);

  vec2 f_at_0 = textureLod(g_mv_fwd, uv0, 0.0).xy * cb.mv_scale;
  vec2 b_at_1 = textureLod(g_mv_bwd, uv1, 0.0).xy * cb.mv_scale;
  float fb_inconsistency = length(f_at_0 + b_at_1);

  float color_err, err_f, err_b;
  vec4 mid = Blend(textureLod(g_src_rgba0, uv0, 0.0), textureLod(g_src_rgba1, uv1, 0.0),
                     hud_known, hud, color_err);

  vec2 uv0_f = clamp(uv - 0.5 * mv_fwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  vec2 uv1_f = clamp(uv + 0.5 * mv_fwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  vec4 w0_f = textureLod(g_src_rgba0, uv0_f, 0.0);
  vec4 mid_f = Blend(w0_f, textureLod(g_src_rgba1, uv1_f, 0.0), hud_known, hud, err_f);

  vec2 uv0_b = clamp(uv + 0.5 * mv_bwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  vec2 uv1_b = clamp(uv - 0.5 * mv_bwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  vec4 w1_b = textureLod(g_src_rgba1, uv1_b, 0.0);
  vec4 mid_b = Blend(textureLod(g_src_rgba0, uv0_b, 0.0), w1_b, hud_known, hud, err_b);

  vec4 out_col;
  if (fb_inconsistency < 2.5 && color_err <= err_f + 0.02 && color_err <= err_b + 0.02) {
    out_col = mid;
  } else if (err_f < err_b) {
    out_col = (err_f < 0.25) ? mid_f : w0_f;
  } else {
    out_col = (err_b < 0.25) ? mid_b : w1_b;
  }

  float best_err = min(color_err, min(err_f, err_b));
  bool hard_fallback = (best_err > 0.22) || (best_err > 0.12 && fb_inconsistency > 2.5);
  // G6-P246: where no movement fits (a spinning or flashing thing), the pictures are still moved, never shown at the old
  // place: their middle, or the newer one alone where they differ strongly. Pixels left unmoved gave such things ragged edges.
  // Not without a known HUD (movies): there it would pull lines that stand still along with the picture behind them.
  vec4 moved = textureLod(g_src_rgba1, uv1, 0.0);
  if (!hud_known || abs(moved.a - hud) > 0.1) moved = c1_static;
  if (hard_fallback && !hud_known) {
    out_col = c1_static;
  } else if (hard_fallback) {
    out_col = mix(0.5 * (moved + textureLod(g_src_rgba0, uv0, 0.0)), moved, smoothstep(0.3, 0.6, color_err));
  } else if (fb_inconsistency > 1.8 && best_err > 0.10) {
    float alpha = smoothstep(0.10, 0.22, best_err);
    out_col = mix(out_col, moved, alpha);
  }

  if (record_sample) {
    if (hard_fallback) atomicAdd(g_qual_stats.data[2], 1u);
    atomicAdd(g_qual_stats.data[3], uint(round(min(best_err, 1.0) * 255.0)));
  }
  imageStore(g_out_rgba, ivec2(dtid), vec4(clamp(out_col.rgb, vec3(0.0), vec3(1.0)), 1.0));
}
""",
}
