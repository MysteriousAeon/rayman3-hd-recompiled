"""G6-P184: Original MIT-licensed HLSL compute shader source for 120 Hz framegen."""

HLSL_SOURCE = r"""// G6-P184: Original MIT-licensed HLSL compute shaders for experimental 120 Hz D3D12
// image-space midpoint frame generation (extracted verbatim from tools/g6p182_framegen.h).
// Compiled deterministically at build time by tools/g6p184_shader_build.py using the
// pinned Windows SDK FXC (10.0.26100.0). Contains zero proprietary Xbox 360 shader code.

cbuffer SynthCB : register(b0) {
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
};

Texture2D<float4> g_src_rgba0 : register(t0);
Texture2D<float4> g_src_rgba1 : register(t1);
Texture2D<float>  g_luma0     : register(t0);
Texture2D<float>  g_luma1     : register(t1);
Texture2D<float2> g_prior_mv  : register(t2);
Texture2D<float2> g_mv_fwd    : register(t2);
Texture2D<float2> g_mv_bwd    : register(t3);
StructuredBuffer<uint> g_cut_stats : register(t4);

RWTexture2D<unorm float>  g_out_luma0 : register(u0);
RWTexture2D<unorm float>  g_out_luma1 : register(u1);
RWTexture2D<float2>       g_out_mv    : register(u0);
RWTexture2D<float4>       g_out_rgba  : register(u0);
RWStructuredBuffer<uint>  g_qual_stats : register(u1);
RWStructuredBuffer<uint>  g_out_stats : register(u2);

SamplerState g_linear_clamp : register(s0);

float RgbToLuma(float3 c) {
  return dot(c, float3(0.299, 0.587, 0.114));
}

[numthreads(8, 8, 1)]
void LumaDownsampleInitCS(uint3 dtid : SV_DispatchThreadID) {
  if (dtid.x >= dst_w || dtid.y >= dst_h) return;
  float2 uv = (float2(dtid.xy) + 0.5) / float2(dst_w, dst_h);
  float4 c0 = g_src_rgba0.SampleLevel(g_linear_clamp, uv, 0);
  float4 c1 = g_src_rgba1.SampleLevel(g_linear_clamp, uv, 0);
  float l0 = RgbToLuma(c0.rgb);
  float l1 = RgbToLuma(c1.rgb);
  g_out_luma0[dtid.xy] = l0;
  g_out_luma1[dtid.xy] = l1;
  if ((dtid.x & 3) == 0 && (dtid.y & 3) == 0) {
    float ad = abs(l1 - l0);
    InterlockedAdd(g_out_stats[0], uint(round(ad * 255.0)));
    InterlockedAdd(g_out_stats[1], 1u);
    if (ad > 0.12) InterlockedAdd(g_out_stats[2], 1u);
    if (min(c0.a, c1.a) > 0.5) InterlockedAdd(g_out_stats[3], 1u);
  }
}

[numthreads(8, 8, 1)]
void LumaDownsample2xCS(uint3 dtid : SV_DispatchThreadID) {
  if (dtid.x >= dst_w || dtid.y >= dst_h) return;
  float2 uv = (float2(dtid.xy) + 0.5) / float2(dst_w, dst_h);
  g_out_luma0[dtid.xy] = g_luma0.SampleLevel(g_linear_clamp, uv, 0);
  g_out_luma1[dtid.xy] = g_luma1.SampleLevel(g_linear_clamp, uv, 0);
}

float BlockCost(Texture2D<float> texA, Texture2D<float> texB, float2 pA, float2 pB, float2 inv_size) {
  float sad = 0.0;
  [unroll]
  for (int dy = -2; dy <= 2; ++dy) {
    [unroll]
    for (int dx = -2; dx <= 2; ++dx) {
      float2 off = float2(dx, dy);
      float a = texA.SampleLevel(g_linear_clamp, (pA + off + 0.5) * inv_size, 0);
      float b = texB.SampleLevel(g_linear_clamp, (pB + off + 0.5) * inv_size, 0);
      sad += abs(a - b);
    }
  }
  return sad;
}

[numthreads(8, 8, 1)]
void BlockMatchCS(uint3 dtid : SV_DispatchThreadID) {
  if (dtid.x >= dst_w || dtid.y >= dst_h) return;
  float2 inv_src = 1.0 / float2(src_w, src_h);
  float2 pA = (float2(dtid.xy) + 0.5) * (float2(src_w, src_h) / float2(dst_w, dst_h));

  float2 base_mv = float2(0.0, 0.0);
  if (use_prior != 0) {
    float2 prior_uv = (float2(dtid.xy) + 0.5) / float2(dst_w, dst_h);
    base_mv = g_prior_mv.SampleLevel(g_linear_clamp, prior_uv, 0) * 2.0;
  }

  float zero_cost = BlockCost(g_luma0, g_luma1, pA, pA, inv_src);
  float best_cost = zero_cost;
  float2 best_mv = float2(0.0, 0.0);

  if (use_prior != 0) {
    float prior_cost = BlockCost(g_luma0, g_luma1, pA, pA + base_mv, inv_src);
    if (prior_cost + 0.002 < best_cost) {
      best_cost = prior_cost;
      best_mv = base_mv;
    }
  }

  int r = int(search_radius);
  int step = (r > 6) ? 2 : 1;
  float2 center_mv = best_mv;

  for (int dy = -r; dy <= r; dy += step) {
    for (int dx = -r; dx <= r; dx += step) {
      if (dx == 0 && dy == 0) continue;
      float2 cand = center_mv + float2(dx, dy);
      float c = BlockCost(g_luma0, g_luma1, pA, pA + cand, inv_src) + 0.0015 * length(cand);
      if (c < best_cost) {
        best_cost = c;
        best_mv = cand;
      }
    }
  }

  if (step > 1) {
    float2 refine_center = best_mv;
    [unroll]
    for (int dy = -1; dy <= 1; ++dy) {
      [unroll]
      for (int dx = -1; dx <= 1; ++dx) {
        if (dx == 0 && dy == 0) continue;
        float2 cand = refine_center + float2(dx, dy);
        float c = BlockCost(g_luma0, g_luma1, pA, pA + cand, inv_src) + 0.0015 * length(cand);
        if (c < best_cost) {
          best_cost = c;
          best_mv = cand;
        }
      }
    }
  }

  float c0 = BlockCost(g_luma0, g_luma1, pA, pA + best_mv, inv_src);
  float cx_m = BlockCost(g_luma0, g_luma1, pA, pA + best_mv + float2(-1, 0), inv_src);
  float cx_p = BlockCost(g_luma0, g_luma1, pA, pA + best_mv + float2( 1, 0), inv_src);
  float cy_m = BlockCost(g_luma0, g_luma1, pA, pA + best_mv + float2(0, -1), inv_src);
  float cy_p = BlockCost(g_luma0, g_luma1, pA, pA + best_mv + float2(0,  1), inv_src);
  float denom_x = (cx_m - 2.0 * c0 + cx_p);
  float denom_y = (cy_m - 2.0 * c0 + cy_p);
  float sub_x = (abs(denom_x) > 1e-4) ? clamp(0.5 * (cx_m - cx_p) / denom_x, -0.5, 0.5) : 0.0;
  float sub_y = (abs(denom_y) > 1e-4) ? clamp(0.5 * (cy_m - cy_p) / denom_y, -0.5, 0.5) : 0.0;
  best_mv += float2(sub_x, sub_y);

  if (zero_cost <= c0 + 0.015) best_mv = float2(0.0, 0.0);
  g_out_mv[dtid.xy] = best_mv;
}

[numthreads(8, 8, 1)]
void FlowSmoothCS(uint3 dtid : SV_DispatchThreadID) {
  if (dtid.x >= dst_w || dtid.y >= dst_h) return;
  float2 v[9];
  int k = 0;
  [unroll]
  for (int dy = -1; dy <= 1; ++dy) {
    [unroll]
    for (int dx = -1; dx <= 1; ++dx) {
      int2 p = clamp(int2(dtid.xy) + int2(dx, dy), int2(0, 0), int2(dst_w - 1, dst_h - 1));
      v[k++] = g_prior_mv[p];
    }
  }
  float best_dist = 1e9;
  float2 best_v = v[4];
  [unroll]
  for (int i = 0; i < 9; ++i) {
    float d = 0.0;
    [unroll]
    for (int j = 0; j < 9; ++j) {
      float2 diff = v[i] - v[j];
      d += abs(diff.x) + abs(diff.y);
    }
    if (d < best_dist) {
      best_dist = d;
      best_v = v[i];
    }
  }
  g_out_mv[dtid.xy] = best_v;
}

// G6-P245: the middle between a colour of each picture. With the HUD known, a colour counts only when the HUD covers its
// place as much as the pixel being made: nothing is taken from under the HUD, and the world behind a clear panel moves.
float4 Blend(float4 a, float4 b, bool hud_known, float hud, out float err) {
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

[numthreads(8, 8, 1)]
void SynthesizeMidpointCS(uint3 dtid : SV_DispatchThreadID) {
  if (dtid.x >= full_w || dtid.y >= full_h) return;
  float2 inv_full = 1.0 / float2(full_w, full_h);
  float2 uv = (float2(dtid.xy) + 0.5) * inv_full;
  bool record_sample = ((dtid.x & 7) == 0) && ((dtid.y & 7) == 0);

  float4 c0_static = g_src_rgba0.SampleLevel(g_linear_clamp, uv, 0);
  float4 c1_static = g_src_rgba1.SampleLevel(g_linear_clamp, uv, 0);

  if (synth_mode == 0) {
    g_out_rgba[dtid.xy] = c1_static;
    return;
  }
  if (synth_mode == 1) {
    g_out_rgba[dtid.xy] = 0.5 * (c0_static + c1_static);
    return;
  }

  if (record_sample) InterlockedAdd(g_qual_stats[0], 1u);

  uint sum_diff = g_cut_stats[0];
  uint sample_cnt = max(g_cut_stats[1], 1u);
  uint high_cnt = g_cut_stats[2];
  float global_mad = (float(sum_diff) / float(sample_cnt)) / 255.0;
  float high_frac = float(high_cnt) / float(sample_cnt);
  if (global_mad > cut_threshold && high_frac > 0.65) {
    if (record_sample) InterlockedAdd(g_qual_stats[2], 1u);
    g_out_rgba[dtid.xy] = c1_static;
    return;
  }

  // G6-P245: alpha is the title's HUD (rex/r3hd_hud_mask.h): 0 none, 1/3 lightly over the world, 2/3 and 1 HUD; 1 all
  // over a picture when that is not known. The HUD is shown as in the newer picture: never moved, never blended.
  bool hud_known = g_cut_stats[3] * 2 < sample_cnt;
  float hud = hud_known ? max(c0_static.a, c1_static.a) : 0.0;
  if (hud > 0.5) {
    if (record_sample) InterlockedAdd(g_qual_stats[1], 1u);
    g_out_rgba[dtid.xy] = c1_static;
    return;
  }

  float static_diff = max(abs(c0_static.r - c1_static.r),
                      max(abs(c0_static.g - c1_static.g), abs(c0_static.b - c1_static.b)));
  if (static_diff < hud_threshold) {
    float thr = hud_threshold * 1.8;
    float d_px = length(g_src_rgba0.SampleLevel(g_linear_clamp, uv + float2( 2.0,  0.0) * inv_full, 0).rgb -
                        g_src_rgba1.SampleLevel(g_linear_clamp, uv + float2( 2.0,  0.0) * inv_full, 0).rgb);
    float d_nx = length(g_src_rgba0.SampleLevel(g_linear_clamp, uv + float2(-2.0,  0.0) * inv_full, 0).rgb -
                        g_src_rgba1.SampleLevel(g_linear_clamp, uv + float2(-2.0,  0.0) * inv_full, 0).rgb);
    float d_py = length(g_src_rgba0.SampleLevel(g_linear_clamp, uv + float2( 0.0,  2.0) * inv_full, 0).rgb -
                        g_src_rgba1.SampleLevel(g_linear_clamp, uv + float2( 0.0,  2.0) * inv_full, 0).rgb);
    float d_ny = length(g_src_rgba0.SampleLevel(g_linear_clamp, uv + float2( 0.0, -2.0) * inv_full, 0).rgb -
                        g_src_rgba1.SampleLevel(g_linear_clamp, uv + float2( 0.0, -2.0) * inv_full, 0).rgb);
    int static_neighbors = (d_px < thr ? 1 : 0) + (d_nx < thr ? 1 : 0) +
                           (d_py < thr ? 1 : 0) + (d_ny < thr ? 1 : 0);
    if (static_neighbors >= 3) {
      if (record_sample) InterlockedAdd(g_qual_stats[1], 1u);
      g_out_rgba[dtid.xy] = c1_static;
      return;
    }
  }

  float2 mv_fwd = g_mv_fwd.SampleLevel(g_linear_clamp, uv, 0) * mv_scale;
  float2 mv_bwd = g_mv_bwd.SampleLevel(g_linear_clamp, uv, 0) * mv_scale;
  float2 v_est = 0.5 * (mv_fwd - mv_bwd);
  float2 uv0 = clamp(uv - 0.5 * v_est * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  float2 uv1 = clamp(uv + 0.5 * v_est * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);

  float2 f_at_0 = g_mv_fwd.SampleLevel(g_linear_clamp, uv0, 0) * mv_scale;
  float2 b_at_1 = g_mv_bwd.SampleLevel(g_linear_clamp, uv1, 0) * mv_scale;
  float fb_inconsistency = length(f_at_0 + b_at_1);

  float color_err, err_f, err_b;
  float4 mid = Blend(g_src_rgba0.SampleLevel(g_linear_clamp, uv0, 0), g_src_rgba1.SampleLevel(g_linear_clamp, uv1, 0),
                     hud_known, hud, color_err);

  float2 uv0_f = clamp(uv - 0.5 * mv_fwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  float2 uv1_f = clamp(uv + 0.5 * mv_fwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  float4 w0_f = g_src_rgba0.SampleLevel(g_linear_clamp, uv0_f, 0);
  float4 mid_f = Blend(w0_f, g_src_rgba1.SampleLevel(g_linear_clamp, uv1_f, 0), hud_known, hud, err_f);

  float2 uv0_b = clamp(uv + 0.5 * mv_bwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  float2 uv1_b = clamp(uv - 0.5 * mv_bwd * inv_full, 0.5 * inv_full, 1.0 - 0.5 * inv_full);
  float4 w1_b = g_src_rgba1.SampleLevel(g_linear_clamp, uv1_b, 0);
  float4 mid_b = Blend(g_src_rgba0.SampleLevel(g_linear_clamp, uv0_b, 0), w1_b, hud_known, hud, err_b);

  float4 out_col;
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
  float4 moved = g_src_rgba1.SampleLevel(g_linear_clamp, uv1, 0);
  if (!hud_known || abs(moved.a - hud) > 0.1) moved = c1_static;
  if (hard_fallback && !hud_known) {
    out_col = c1_static;
  } else if (hard_fallback) {
    out_col = lerp(0.5 * (moved + g_src_rgba0.SampleLevel(g_linear_clamp, uv0, 0)), moved, smoothstep(0.3, 0.6, color_err));
  } else if (fb_inconsistency > 1.8 && best_err > 0.10) {
    float alpha = smoothstep(0.10, 0.22, best_err);
    out_col = lerp(out_col, moved, alpha);
  }

  if (record_sample) {
    if (hard_fallback) InterlockedAdd(g_qual_stats[2], 1u);
    InterlockedAdd(g_qual_stats[3], uint(round(min(best_err, 1.0) * 255.0)));
  }
  g_out_rgba[dtid.xy] = float4(saturate(out_col.rgb), 1.0);
}
"""
