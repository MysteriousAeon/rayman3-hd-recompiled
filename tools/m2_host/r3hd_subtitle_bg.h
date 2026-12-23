// G6-P211 (D-438): Optional subtitle background customization (Issue #18).
//
// Target-binary facts (5841123F, VERIFIED):
//   * The Xbox 360 HD release stores its dedicated subtitle dark frame texture
//     (`menu\subtitle_dark_frame.tga`) at guest global 0x8287603C.
//   * Across the entire image, 0x8287603C has ONLY TWO read sites, both exclusively for subtitles:
//       1. Gameplay & real-time cinematic subtitles: sub_8218C0E0 (loc_8218C260)
//          - 0x8218C268: `cmplwi cr6, r11, 0` -> `beq 0x8218C308` (skips dark frame, draws text)
//          - 0x8218C2C0: `bl 0x821EC988` with `f1 = 255.0f` (sets dark frame alpha)
//       2. Bink movie subtitles (VS.sub): sub_8222CF00
//          - 0x8222CF84: `cmplwi cr6, r3, 0` -> `beq 0x8222CFEC` (skips dark frame, draws text)
//          - 0x8222CFA0: `bl 0x821EC988` with `f1 = 255.0f` (sets dark frame alpha)
//   * Unrelated HUD elements (health bars, scoreboard, combo meter, tutorial boxes), menus, and
//     real-time cinematic letterbox bars never read 0x8287603C and are 100% unaffected.
//   * All hooks modify only temporary PPC registers (r11/r3/f1); zero guest memory is written.
//   * Works identically on Windows D3D12, Windows/Linux Vulkan, 16:9, 16:10, 1.5x, Native High-FPS,
//     Frame Generation, HD+, and mods.
#pragma once

#include <cstdint>
#include <cstdlib>
#include <cstring>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>  // G6-P221 (D-450)
#else
#include "../r3hd_live.h"   // the standalone test
#endif

namespace r3hd_subbg {

enum class Mode : uint8_t {
  kOriginal = 0,  // Default: unmodified Xbox 360 HD dark frame (alpha 255.0).
  kSubtle = 1,    // 50% opacity (alpha * 0.5 = 127.5) for balanced readability on bright scenes.
  kOff = 2,       // Skips Subtitle_dark_frame.tga via the title's own early-exit branches.
};

inline constexpr float kSubtleAlphaScale = 0.5f;

inline Mode ParseMode(const char* value) {
  if (!value || value[0] == '\0') return Mode::kOriginal;
  if (std::strcmp(value, "off") == 0) return Mode::kOff;
  if (std::strcmp(value, "subtle") == 0) return Mode::kSubtle;
  return Mode::kOriginal;
}

inline const char* ModeName(Mode mode) {
  switch (mode) {
    case Mode::kOriginal: return "original";
    case Mode::kSubtle: return "subtle";
    case Mode::kOff: return "off";
  }
  return "original";
}

inline bool ShouldSkipBackground(Mode mode) {
  return mode == Mode::kOff;
}

inline float ApplyAlpha(Mode mode, float original_alpha) {
  return mode == Mode::kSubtle ? (original_alpha * kSubtleAlphaScale) : original_alpha;
}

inline Mode ActiveMode() {
  static r3hd_live::Cached<Mode> mode;
  return mode.Get([] { return ParseMode(r3hd_live::Env("R3HD_SUBTITLE_BACKGROUND").c_str()); });
}

}  // namespace r3hd_subbg
