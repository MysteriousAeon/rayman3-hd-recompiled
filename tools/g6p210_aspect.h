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
extern "C" float R3HDAspectUiYScale(uint64_t vs_hash, uint64_t ps_hash);
