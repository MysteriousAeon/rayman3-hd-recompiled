// G6-P210 (D-437): Native 16:10 aspect ratio support (Vert+ 3D projection + frustum culling,
// aspect-correct 2D HUD/menus/subtitles, automatic 16:9 Bink movie letterboxing) across
// Windows D3D12 and Linux/Windows Vulkan. Installed as include/rex/g6p210_aspect.h by
// tools/g6p210_aspect_patch.py.
//
// Policy:
//   * R3HD_ASPECT_RATIO unset or "auto" (default): activates native 16:10 automatically when the
//     actual presenter surface aspect ratio (W / H) is in [1.55, 1.65] (covering 1280x800,
//     1440x900, 1680x1050, 1920x1200, 2560x1600; exact 16:10 = 1.60). Every 16:9 surface
//     (1280x720, 1920x1080, 2560x1440, 3840x2160) stays 100% inactive (y_scale = 1.0f,
//     display_aspect_ratio unchanged = 1280:720).
//   * R3HD_ASPECT_RATIO="16:9" or "original": disables 16:10 even on a 16:10 surface (keeps
//     original 16:9 letterboxed presentation).
//   * R3HD_ASPECT_RATIO="16:10": forces 16:10 (y_scale = 0.9f, display_aspect_ratio = 16:10).
//
// Target facts (5841123F, VERIFIED):
//   * Guest render targets and EDRAM tile allocations stay at 1280x720 (scaled by 1x/1.5x/2x/3x),
//     preserving EDRAM layout, MSAA, 1.5x scale, Native High-FPS, FrameGen and HD+.
//   * 3D projection & frustum culling converge at 0x821C0EFC with yScale in f7 immediately before
//     `stfs f7, 136(r31)` and `fmr f11, f7` (frustum culling). Scaling f7 by
//     (W/H) / (16/9) (= 0.9f at 16:10) gives exact 1:1 square pixels (Vert+, +11.1% vertical FOV)
//     and widens vertical frustum culling by 10/9.
//   * 2D UI/HUD/menus/fonts/subtitles all draw through VS 0x9814110B04794E2C / PS 0xBD552EAB9088ECFD.
//     Scaling ndc_scale[1] by the same factor (0.9f at 16:10) keeps all 2D UI at exact 1:1 square
//     pixels centered vertically (40 px safe margin top/bottom on 1280x800), while full-screen
//     clears (VS 0x1E6883FCCDE1F688), post-processing (VS 0x5990F3B63782B080 / 0xFD86209995FDC0BB),
//     and real-time cinematic viewport letterbox bars (sub_821109F8) fill the full 16:10 screen.
//   * Pre-rendered Bink movies hold a non-zero HBINK handle at guest address 0x82B3C338 while
//     sub_8222D178 is playing (cleared to 0 on exit). Read-only inspection in VdSwap restores
//     16:9 letterboxed presentation during Bink playback so movies & VS.sub subtitles never stretch.
#pragma once

#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>  // for the state in xboxkrnl_video.cpp (G6-P232)
#endif

namespace g6p210 {

inline constexpr uint32_t kGuestWidth = 1280u;
inline constexpr uint32_t kGuestHeight = 720u;
inline constexpr double kGuestAspect = 16.0 / 9.0;
inline constexpr double k1610MinAspect = 1.55;
inline constexpr double k1610MaxAspect = 1.65;
inline constexpr float kExact1610YScale = 0.9f;  // (16/10) / (16/9) = 9/10

// Guest HBINK handle word written by sub_8222D178 (r31 = 0x82B3C338, 0 when no movie is open).
inline constexpr uint32_t kBinkHandleGuestAddr = 0x82B3C338u;

// Verified 2D UI quad vertex/pixel shader hashes (menus, fonts, HUD, scoreboard, subtitles).
inline constexpr uint64_t kUi2dVertexShaderHash = 0x9814110B04794E2CULL;
inline constexpr uint64_t kUi2dPixelShaderHash = 0xBD552EAB9088ECFDULL;

enum class Mode : uint8_t {
  kAuto = 0,
  kForce16_9 = 1,
  kForce16_10 = 2,
};

inline Mode ParseMode(const char* value) {
  if (!value || value[0] == '\0') return Mode::kAuto;
  if (std::strcmp(value, "16:9") == 0 || std::strcmp(value, "original") == 0 ||
      std::strcmp(value, "off") == 0) {
    return Mode::kForce16_9;
  }
  if (std::strcmp(value, "16:10") == 0) {
    return Mode::kForce16_10;
  }
  return Mode::kAuto;
}

inline const char* ModeName(Mode mode) {
  switch (mode) {
    case Mode::kAuto: return "auto";
    case Mode::kForce16_9: return "16:9";
    case Mode::kForce16_10: return "16:10";
  }
  return "auto";
}

inline bool Is1610Surface(uint32_t width, uint32_t height) {
  if (width == 0 || height == 0) return false;
  const double aspect = double(width) / double(height);
  return aspect >= k1610MinAspect && aspect <= k1610MaxAspect;
}

// G6-P232: a wider 3D view on 21:9 to 32:9 screens, only when the player asks for it. R3HD_ULTRAWIDE: absent, "off" or
// anything unknown = off; "on" = the shape of the window; "W:H" = that shape whatever the window is (hidden tests).
// The factor is (W / H) / (16 / 9); 1 = the title's own picture. The title widens its projection, screen constants and
// planes with it (m2_host/r3hd_ultrawide.h), and the presenter shows the picture at its own shape instead of 16:9 with
// bars. Movies and the title's painted full-screen pages (menus) are 16:9: factor 1 while one is shown. Past 32:9 the
// picture stays 32:9, with bars. `limit` (0 = none) is the widest shape of the scene shown (r3hd_ultrawide.h, SceneLimit).
inline constexpr double kWideMinAspect = 1.85, kWideMaxAspect = 32.0 / 9.0;
struct Wide {
  bool on = false;
  double forced = 0.0;
};
inline Wide ParseWide(const char* value) {
  if (!value) return {};
  if (std::strcmp(value, "on") == 0) return {true, 0.0};
  char* end = nullptr;
  const double w = std::strtod(value, &end);
  if (end == value || *end != ':') return {};
  const char* second = end + 1;
  const double h = std::strtod(second, &end);
  if (end == second || *end || !(h > 0.0) || !(w / h >= kWideMinAspect) || !(w / h <= kWideMaxAspect + 1e-6)) return {};
  return {true, w / h};
}
inline double WideAspect(const Wide& wide, uint32_t width, uint32_t height, bool bink_active, double limit = 0.0) {
  if (!wide.on || bink_active || (wide.forced == 0.0 && (!width || !height))) return 0.0;
  double aspect = wide.forced != 0.0 ? wide.forced : double(width) / double(height);
  if (limit != 0.0 && aspect > limit) aspect = limit;
  return aspect < kWideMinAspect ? 0.0 : aspect > kWideMaxAspect ? kWideMaxAspect : aspect;
}
inline float WideFactor(const Wide& wide, uint32_t width, uint32_t height, bool bink_active, double limit = 0.0) {
  const double aspect = WideAspect(wide, width, height, bink_active, limit);
  return aspect == 0.0 ? 1.0f : float(aspect / kGuestAspect);
}

// The shape of one frame, from the title to the screen: 0 = the title's own, otherwise the factor in 2^-18 (up to 2^19).
// In the swap packet it sits above the 12 bits of the picture's width. The presenter reads it as a ratio, 16 x factor to 9.
inline constexpr uint32_t kShapeShift = 12u, kPackedHeight = 9u << 18;
inline uint32_t PackWide(float wide) { return wide > 1.0f && wide <= 2.001f ? uint32_t(double(wide) * (1u << 18) + 0.5) : 0u; }

inline bool IsActiveFor(Mode mode, uint32_t width, uint32_t height, bool bink_active) {
  if (bink_active) return false;
  if (mode == Mode::kForce16_9) return false;
  if (mode == Mode::kForce16_10) return true;
  return Is1610Surface(width, height);
}

inline float ComputeYScale(Mode mode, uint32_t width, uint32_t height, bool bink_active) {
  if (!IsActiveFor(mode, width, height, bink_active)) return 1.0f;
  if (mode == Mode::kForce16_10 && !Is1610Surface(width, height)) {
    return kExact1610YScale;
  }
  // Exact ratio: (W / H) / (16 / 9) = (9 * W) / (16 * H).
  // For exact 16:10 (1280x800, 1920x1200, 2560x1600): 9*16 / (16*10) = 0.9f exactly.
  if (uint64_t(width) * 10u == uint64_t(height) * 16u) {
    return kExact1610YScale;
  }
  const double scale = (double(width) / double(height)) / kGuestAspect;
  if (scale < 0.87) return 0.87f;
  if (scale > 0.93) return 0.93f;
  return float(scale);
}

inline bool ComputeDisplayAspect(Mode mode, uint32_t width, uint32_t height, bool bink_active,
                                 uint32_t& dar_x, uint32_t& dar_y) {
  if (!IsActiveFor(mode, width, height, bink_active)) {
    return false;
  }
  if (mode == Mode::kForce16_10 && !Is1610Surface(width, height)) {
    dar_x = 16u;
    dar_y = 10u;
    return true;
  }
  dar_x = width;
  dar_y = height;
  return true;
}

inline bool ShouldScaleUiShader(uint64_t vs_hash, uint64_t ps_hash) {
  return vs_hash == kUi2dVertexShaderHash && ps_hash == kUi2dPixelShaderHash;
}

inline uint32_t LoadBE32(const uint8_t* base, uint32_t addr) {
  uint32_t v = 0;
  std::memcpy(&v, base + addr, 4);
  return (v >> 24) | ((v >> 8) & 0xFF00u) | ((v << 8) & 0xFF0000u) | (v << 24);
}

}  // namespace g6p210

// Single process-wide state ABI (implemented once in xboxkrnl_video.cpp so Presenter,
// D3D12CommandProcessor, VulkanCommandProcessor, VdSwap, and r3hd midasm hooks share one state).
extern "C" void R3HDAspectUpdateSurface(uint32_t width, uint32_t height);
extern "C" void R3HDAspectOnSwap(const uint8_t* guest_base);
extern "C" void R3HDAspectApplyDisplayRatio(uint32_t* dar_x, uint32_t* dar_y,
                                            uint32_t surface_w, uint32_t surface_h);
extern "C" float R3HDAspectProjectionYScale();
extern "C" float R3HDAspectWide();  // G6-P232: factor for the width of the 3D view; 1 = the title's own
extern "C" void R3HDAspectSceneLimit(float aspect);  // G6-P232: the widest shape of the scene shown; 0 = none
extern "C" uint32_t R3HDAspectFrameShape();
extern "C" void R3HDAspectSetSwapShape(uint32_t shape);
extern "C" void R3HDAspectStampFrame(uint32_t* dar_x, uint32_t* dar_y);
extern "C" void R3HDAspectLogPicture(int32_t x, int32_t y, uint32_t width, uint32_t height);
extern "C" void R3HDAspectPage();   // G6-P232: a painted 16:9 page covers the picture: factor 1, like a movie
extern "C" float R3HDAspectUiYScale(uint64_t vs_hash, uint64_t ps_hash);
