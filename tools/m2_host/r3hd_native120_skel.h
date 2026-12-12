// G6-P192 / G6-P193 / G6-P194: Generalized time-based read-only GPU skinning palette
// (matDeformation[96]) verification probe. Inert by default (returns immediately unless
// R3HD_EXP_NATIVE_120/FPS is active AND R3HD_EXP_NATIVE_120_SKEL_PROBE=1). Never mutates guest memory.
//
// Works for ANY arbitrary integer FPS (61..360) and Unlimited mode:
//   - On sim frames (alpha ~= 0.0, rendering S(E-1)), evaluates all intermediate frames collected
//     during the preceding epoch against prev_end S(E-2) and curr_end S(E-1), checking
//     |r1 - alpha_i| < 0.22 and |r2 - (1 - alpha_i)| < 0.22!
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <unordered_map>
#include <vector>

#include "r3hd_native120.h"

namespace r3hd_native120 {

inline bool IsSkelProbeEnabled() {
  static const bool on = []() {
    if (!IsDecoupledMode(GetMode())) return false;
    const char* e = std::getenv("R3HD_EXP_NATIVE_120_SKEL_PROBE");
    if (!e || !e[0]) return false;
    return std::strcmp(e, "1") == 0 || std::strcmp(e, "on") == 0 ||
           std::strcmp(e, "true") == 0 || std::strcmp(e, "ON") == 0;
  }();
  return on;
}

inline constexpr uint32_t kSkelPaletteOffset = 880;
inline constexpr uint32_t kSkelPaletteBytes = 96 * 16;
inline constexpr size_t kSkelNumBones = 32;

struct BonePalette {
  uint32_t raw[384];  // big-endian words
};

inline bool IsBoneRigid3x4(const BonePalette& pal, size_t b, float t_out[3]) {
  const size_t i0 = b * 4;
  const size_t i1 = (b + 32) * 4;
  const size_t i2 = (b + 64) * 4;
  float m[9] = {
      R3Matrix::WordToF32(pal.raw[i0 + 0]), R3Matrix::WordToF32(pal.raw[i0 + 1]), R3Matrix::WordToF32(pal.raw[i0 + 2]),
      R3Matrix::WordToF32(pal.raw[i1 + 0]), R3Matrix::WordToF32(pal.raw[i1 + 1]), R3Matrix::WordToF32(pal.raw[i1 + 2]),
      R3Matrix::WordToF32(pal.raw[i2 + 0]), R3Matrix::WordToF32(pal.raw[i2 + 1]), R3Matrix::WordToF32(pal.raw[i2 + 2]),
  };
  t_out[0] = R3Matrix::WordToF32(pal.raw[i0 + 3]);
  t_out[1] = R3Matrix::WordToF32(pal.raw[i1 + 3]);
  t_out[2] = R3Matrix::WordToF32(pal.raw[i2 + 3]);
  for (int i = 0; i < 9; ++i) {
    if (!std::isfinite(m[i])) return false;
  }
  if (!std::isfinite(t_out[0]) || !std::isfinite(t_out[1]) || !std::isfinite(t_out[2])) return false;
  float rot[9];
  for (int r = 0; r < 3; ++r) {
    const float a = m[r * 3 + 0], bb = m[r * 3 + 1], c = m[r * 3 + 2];
    const float len = std::sqrt(a * a + bb * bb + c * c);
    if (len < 1e-5f || len > 1e4f) return false;
    rot[r * 3 + 0] = a / len;
    rot[r * 3 + 1] = bb / len;
    rot[r * 3 + 2] = c / len;
  }
  const float det = rot[0] * (rot[4] * rot[8] - rot[5] * rot[7]) -
                    rot[1] * (rot[3] * rot[8] - rot[5] * rot[6]) +
                    rot[2] * (rot[3] * rot[7] - rot[4] * rot[6]);
  return (det > 0.5f && det < 1.5f) || (det < -0.5f && det > -1.5f);
}

#if defined(_WIN32)

class SkelProbe {
 public:
  void Reset() {
    cache_.clear();
    pages_.Clear();
    last_was_render_only_ = false;
  }

  void OnUpload(uint8_t* base, uint32_t params_addr, uint8_t pass,
                bool is_render_only, float alpha, int target_fps, bool can_interp) {
    if (!base || !can_interp) return;
    const uint32_t pal_addr = params_addr + kSkelPaletteOffset;
    if (pal_addr < 0x10000u || pal_addr > 0xFFFF0000u || (pal_addr & 3u) != 0) return;
    if (!pages_.Readable(base, pal_addr, kSkelPaletteBytes)) return;

    const uint64_t key = (static_cast<uint64_t>(params_addr) << 1) | (pass & 1u);
    BonePalette cur{};
    std::memcpy(cur.raw, base + pal_addr, kSkelPaletteBytes);

    if (!is_render_only) {
      if (last_was_render_only_) {
        ++win_frames_;
        if (win_frames_ >= 60) {
          const double avg_r1 = win_moved_bones_ ? (win_sum_r1_ / win_moved_bones_) : 0.0;
          const double avg_r2 = win_moved_bones_ ? (win_sum_r2_ / win_moved_bones_) : 0.0;
          const double avg_err = win_moved_bones_ ? (win_sum_err_ / win_moved_bones_) : 0.0;
          if (target_fps == 120) {
            REXLOG_INFO("G6P192 skel_probe skel={} frames={} draws_even={} draws_odd={} "
                        "moved_bones={} interp_half={} stuck_60hz={} avg_r1={:.3f} avg_r2={:.3f} "
                        "rigid_ok={} nonrigid={}",
                        IsSkeletalInterpEnabled() ? "on" : "off", win_frames_, win_draws_sim_,
                        win_draws_ro_, win_moved_bones_, win_interp_ok_, win_stuck_60hz_, avg_r1,
                        avg_r2, win_rigid_ok_, win_nonrigid_);
          } else {
            const double p0 = win_slot_n_[0] ? (win_slot_r_[0] / win_slot_n_[0]) : 0.0;
            const double p1 = win_slot_n_[1] ? (win_slot_r_[1] / win_slot_n_[1]) : 0.0;
            const double p2 = win_slot_n_[2] ? (win_slot_r_[2] / win_slot_n_[2]) : 0.0;
            // G6-P196: e_p* is the mean scheduler-expected fraction per ordinal slot and inters_*
            // counts per-actor ticks by their number of mid-tick (0.05..0.95) render-only samples.
            const double e0 = win_slot_n_[0] ? (win_slot_e_[0] / win_slot_n_[0]) : 0.0;
            const double e1 = win_slot_n_[1] ? (win_slot_e_[1] / win_slot_n_[1]) : 0.0;
            const double e2 = win_slot_n_[2] ? (win_slot_e_[2] / win_slot_n_[2]) : 0.0;
            REXLOG_INFO("G6P192 skel_probe target_fps={} skel={} frames={} moved_bones={} "
                        "interp_ok={} stuck_60hz={} avg_err={:.3f} r_p0={:.3f} r_p1={:.3f} "
                        "r_p2={:.3f} rigid_ok={} nonrigid={} e_p0={:.3f} e_p1={:.3f} e_p2={:.3f} "
                        "inters_le2={} inters_3={} inters_ge4={}",
                        target_fps, IsSkeletalInterpEnabled() ? "on" : "off", win_frames_,
                        win_moved_bones_, win_interp_ok_, win_stuck_60hz_, avg_err, p0, p1, p2,
                        win_rigid_ok_, win_nonrigid_, e0, e1, e2, win_inters_hist_[0],
                        win_inters_hist_[1], win_inters_hist_[2]);
          }
          win_frames_ = 0;
          win_draws_sim_ = 0;
          win_draws_ro_ = 0;
          win_moved_bones_ = 0;
          win_interp_ok_ = 0;
          win_stuck_60hz_ = 0;
          win_sum_r1_ = 0.0;
          win_sum_r2_ = 0.0;
          win_sum_err_ = 0.0;
          win_rigid_ok_ = 0;
          win_nonrigid_ = 0;
          for (int k = 0; k < 3; ++k) {
            win_slot_r_[k] = 0.0;
            win_slot_e_[k] = 0.0;
            win_slot_n_[k] = 0;
            win_inters_hist_[k] = 0;
          }
        }
      }
      last_was_render_only_ = false;
      ++win_draws_sim_;

      auto& st = cache_[key];
      if (st.has_end && !st.inters.empty()) {
        const float span = 1.0f + alpha - st.end_alpha;
        ++win_inters_hist_[st.inters.size() <= 2 ? 0 : (st.inters.size() == 3 ? 1 : 2)];
        if (span > 0.25f) {
          for (size_t b = 0; b < kSkelNumBones; ++b) {
            float t_prev[3], t_end[3];
            const bool ok = IsBoneRigid3x4(cur, b, t_end);
            if (ok) ++win_rigid_ok_;
            else ++win_nonrigid_;
            if (!ok || !IsBoneRigid3x4(st.end, b, t_prev)) continue;

            const float dx = t_end[0] - t_prev[0];
            const float dy = t_end[1] - t_prev[1];
            const float dz = t_end[2] - t_prev[2];
            const float d_step = std::sqrt(dx * dx + dy * dy + dz * dz);
            if (d_step <= 1e-3f) continue;

            for (size_t idx = 0; idx < st.inters.size(); ++idx) {
              float t_p[3];
              if (!IsBoneRigid3x4(st.inters[idx].pal, b, t_p)) continue;
              const float ex1 = t_p[0] - t_prev[0], ey1 = t_p[1] - t_prev[1], ez1 = t_p[2] - t_prev[2];
              const float ex2 = t_end[0] - t_p[0], ey2 = t_end[1] - t_p[1], ez2 = t_end[2] - t_p[2];
              const float r1 = std::sqrt(ex1 * ex1 + ey1 * ey1 + ez1 * ez1) / d_step;
              const float r2 = std::sqrt(ex2 * ex2 + ey2 * ey2 + ez2 * ez2) / d_step;
              const float expected = std::clamp((st.inters[idx].alpha - st.end_alpha) / span, 0.0f, 1.0f);
              ++win_moved_bones_;
              win_sum_r1_ += r1;
              win_sum_r2_ += r2;
              win_sum_err_ += std::fabs(r1 - expected);
              if (idx < 3) {
                win_slot_r_[idx] += r1;
                win_slot_e_[idx] += expected;
                ++win_slot_n_[idx];
              }
              if (std::fabs(r1 - expected) < 0.22f && std::fabs(r2 - (1.0f - expected)) < 0.22f) {
                ++win_interp_ok_;
              } else {
                ++win_stuck_60hz_;
              }
            }
          }
        }
      }
      st.end = cur;
      st.end_alpha = alpha;
      st.has_end = true;
      st.inters.clear();
    } else {
      last_was_render_only_ = true;
      ++win_draws_ro_;
      if (alpha > 0.05f && alpha < 0.95f) {
        auto& st = cache_[key];
        // G6-P196: one sample per render frame. Some actors upload the same palette block more than
        // once per frame (identical alpha); those duplicates shifted every later ordinal slot and
        // compressed r_p0..r_p2 in a content-dependent, run-invariant way (E-692).
        if (st.inters.size() < 8 && (st.inters.empty() || st.inters.back().alpha != alpha)) {
          st.inters.push_back({cur, alpha});
        }
      }
    }
  }

 private:
  struct InterSample {
    BonePalette pal{};
    float alpha = 0.5f;
  };
  struct Entry {
    std::vector<InterSample> inters;
    BonePalette end{};
    float end_alpha = 0.0f;
    bool has_end = false;
  };

  PageCache pages_;
  std::unordered_map<uint64_t, Entry> cache_;
  bool last_was_render_only_ = false;
  uint32_t win_frames_ = 0;
  uint32_t win_draws_sim_ = 0;
  uint32_t win_draws_ro_ = 0;
  uint32_t win_moved_bones_ = 0;
  uint32_t win_interp_ok_ = 0;
  uint32_t win_stuck_60hz_ = 0;
  double win_sum_r1_ = 0.0;
  double win_sum_r2_ = 0.0;
  double win_sum_err_ = 0.0;
  double win_slot_r_[3]{0.0, 0.0, 0.0};
  uint32_t win_slot_n_[3]{0, 0, 0};
  double win_slot_e_[3]{0.0, 0.0, 0.0};
  uint32_t win_inters_hist_[3]{0, 0, 0};
  uint32_t win_rigid_ok_ = 0;
  uint32_t win_nonrigid_ = 0;
};

inline SkelProbe& GetSkelProbe() {
  static SkelProbe p;
  return p;
}

#endif  // _WIN32

}  // namespace r3hd_native120
