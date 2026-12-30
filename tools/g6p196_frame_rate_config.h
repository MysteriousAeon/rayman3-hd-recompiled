// G6-P196 (D-416): shared, pure resolver for the generalized 2x frame-generation output selection.
//
// Installed as include/rex/g6p196_frame_rate_config.h. Used by the guest vblank selector
// (g6p191_native120_vblank.h), the native high-FPS host hooks (m2_host/r3hd_native120.h) and the
// D3D12 frame generator (g6p182_framegen.h) so the three agree on one source/output decision.
//
// Experimental syntax (no Settings exposure):
//   R3HD_EXP_FRAMEGEN=hybrid R3HD_EXP_FRAMEGEN_OUTPUT_FPS=<121..360>
//       Native source renders at exactly OUTPUT/2 FPS (half-integer for odd outputs, e.g. 165 -> 82.5)
//       and the presenter inserts one generated midpoint per source pair.
//   Optional R3HD_EXP_NATIVE_FPS=<n> with OUTPUT_FPS must satisfy 2*n == OUTPUT, else everything is
//   refused (original 60 Hz, frame generation off).
//   R3HD_EXP_NATIVE_120 must be unset/off/0/decoupled with OUTPUT_FPS (interpolating render path).
//
// Unchanged legacy selections (OUTPUT_FPS unset):
//   R3HD_EXP_FRAMEGEN=1                                  published 60 -> 120 path.
//   R3HD_EXP_FRAMEGEN=hybrid R3HD_EXP_NATIVE_FPS=120     G6-P195 120 -> 240 hybrid.
//   R3HD_EXP_NATIVE_FPS=<61..360|unlimited>              native-only.
//
// OUTPUT_FPS=120 is not a hybrid target: its source would be the original 60 Hz renderer, which is
// the published path (R3HD_EXP_FRAMEGEN=1, optionally with OUTPUT_FPS=120). Any other OUTPUT_FPS
// combined with R3HD_EXP_FRAMEGEN=1, or OUTPUT_FPS without a frame-generation selection, is refused.
// Unlimited-source frame generation is not supported.
#pragma once

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>  // G6-P221 (D-450)
#else
#include "r3hd_live.h"
#endif

namespace r3hd_rate {

inline constexpr uint32_t kMinHybridOutputFps = 121;
inline constexpr uint32_t kMaxHybridOutputFps = 360;

enum class HybridOutput : int {
  kNotRequested = 0,  // OUTPUT_FPS unset: legacy selection rules apply unchanged.
  kHybrid = 1,        // generalized hybrid accepted.
  kPublished120 = 2,  // R3HD_EXP_FRAMEGEN=1 with OUTPUT_FPS=120 (published path, native off).
  kRefused = 3,       // invalid or conflicting: frame generation and native rendering stay off.
};

struct HybridSelection {
  HybridOutput kind = HybridOutput::kNotRequested;
  uint32_t output_fps = 0;  // exact output Present target
  uint32_t source_x2 = 0;   // native source rate in half-FPS units (== output_fps)
  const char* reason = "";

  bool Active() const { return kind == HybridOutput::kHybrid; }
  double SourceHz() const { return source_x2 ? double(source_x2) * 0.5 : 0.0; }
  double SourcePeriodUs() const { return source_x2 ? 2000000.0 / double(source_x2) : 0.0; }
  double OutputPeriodUs() const { return output_fps ? 1000000.0 / double(output_fps) : 0.0; }
};

inline bool ParseStrictUint(const char* s, uint32_t& out) {
  if (!s || !*s) return false;
  uint64_t v = 0;
  for (const char* p = s; *p; ++p) {
    if (!std::isdigit(static_cast<unsigned char>(*p))) return false;
    v = v * 10u + uint64_t(*p - '0');
    if (v > 100000u) return false;
  }
  out = uint32_t(v);
  return true;
}

inline bool IsUnset(const char* s) {
  return !s || !*s || std::strcmp(s, "0") == 0 || std::strcmp(s, "off") == 0 ||
         std::strcmp(s, "OFF") == 0;
}

// Pure: decides the generalized selection from the four environment strings.
inline HybridSelection SelectHybridOutput(const char* fg, const char* output, const char* native_fps,
                                          const char* native_mode) {
  HybridSelection s{};
  if (!output || !*output) return s;  // legacy rules
  uint32_t out = 0;
  if (!ParseStrictUint(output, out)) {
    s.kind = HybridOutput::kRefused;
    s.reason = "output_not_integer";
    return s;
  }
  s.output_fps = out;
  const bool fg_published = fg && std::strcmp(fg, "1") == 0;
  const bool fg_hybrid = fg && std::strcmp(fg, "hybrid") == 0;
  if (fg_published) {
    if (out == 120 && IsUnset(native_fps)) {
      s.kind = HybridOutput::kPublished120;
      s.reason = "published_60_to_120";
    } else {
      s.kind = HybridOutput::kRefused;
      s.reason = "published_path_is_120_only";
    }
    return s;
  }
  if (!fg_hybrid) {
    s.kind = HybridOutput::kRefused;
    s.reason = "output_without_framegen";
    return s;
  }
  if (out < kMinHybridOutputFps || out > kMaxHybridOutputFps) {
    s.kind = HybridOutput::kRefused;
    s.reason = out == 120 ? "output_120_uses_published_path" : "output_out_of_range";
    return s;
  }
  if (!(IsUnset(native_mode) || std::strcmp(native_mode, "decoupled") == 0)) {
    s.kind = HybridOutput::kRefused;
    s.reason = "native_mode_conflict";
    return s;
  }
  if (native_fps && *native_fps) {
    uint32_t n = 0;
    if (!ParseStrictUint(native_fps, n) || n * 2u != out) {
      s.kind = HybridOutput::kRefused;
      s.reason = "native_fps_conflict";
      return s;
    }
  }
  s.kind = HybridOutput::kHybrid;
  s.source_x2 = out;
  s.reason = "hybrid";
  return s;
}

// The four strings every selection is made of. Keep the object while the pointers are used.
struct RateEnv {
  r3hd_live::Value fg = r3hd_live::Env("R3HD_EXP_FRAMEGEN");
  r3hd_live::Value output = r3hd_live::Env("R3HD_EXP_FRAMEGEN_OUTPUT_FPS");
  r3hd_live::Value fps = r3hd_live::Env("R3HD_EXP_NATIVE_FPS");
  r3hd_live::Value mode = r3hd_live::Env("R3HD_EXP_NATIVE_120");
};
inline HybridSelection SelectHybridOutputFromEnv() {
  const RateEnv env;
  return SelectHybridOutput(env.fg.c_str(), env.output.c_str(), env.fps.c_str(), env.mode.c_str());
}

// G6-P296 (D-526): Frame Generation needs pictures of its own at the size the game renders at. When the card has no room for them after a
// change of the resolution, the game goes on without generated frames and it is tried again: at once for another size, for the same size
// after 5 s, then 10, 20, 40, and every 60 s. Both renderers.
class Room {
 public:
  using Clock = std::chrono::steady_clock;
  // May the pictures be made now?
  bool Try(uint32_t w, uint32_t h, Clock::time_point now) const { return !w_ || w != w_ || h != h_ || now >= next_; }
  void Failed(uint32_t w, uint32_t h, Clock::time_point now) {
    wait_ = w == w_ && h == h_ ? std::min(wait_ * 2, 60) : 5;
    w_ = w, h_ = h;
    next_ = now + std::chrono::seconds(wait_);
  }
  void Made() { *this = {}; }
  // For tests: R3HD_TEST_FRAMEGEN_NO_ROOM=n lets the first n tries of this run fail.
  static bool Refused() {
    static int left = [] {
      const char* n = std::getenv("R3HD_TEST_FRAMEGEN_NO_ROOM");
      return n ? std::atoi(n) : 0;
    }();
    return left > 0 && left-- > 0;
  }

 private:
  uint32_t w_ = 0, h_ = 0;
  int wait_ = 0;
  Clock::time_point next_{};
};

}  // namespace r3hd_rate
