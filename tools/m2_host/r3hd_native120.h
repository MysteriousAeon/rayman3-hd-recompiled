// G6-P191: Strictly opt-in native 120 FPS research prototype (host-side guest hooks).
// Disabled by default (inert unless R3HD_EXP_NATIVE_120 is set to "decoupled" or "sim_floor"
// and R3HD_EXP_FRAMEGEN is not active).
//
// Modes:
//   off        - Default production 60 Hz behavior; all hooks return immediately.
//   sim_floor  - Approach A1: 120 Hz vblank, +0xBC (nominal_frame_len) preserved at 1/60 s,
//                only sub_8210D348 step-filter floor lowered to 1000/120 ms (8 ms step).
//   decoupled  - Approach B-Native: 120 Hz vblank, preserved exact 60 Hz simulation
//                (sub_8210FA88 + sub_8210D5B8 run on even frames only), native 120 Hz guest
//                rendering (sub_8210DF38 -> sub_8210DD98) with Dynamic World SuperObject
//                3D matrix interpolation on even frames and exact curr_matrices on odd frames.
#pragma once

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <atomic>
#include <cstring>
#include <thread>
#include <unordered_map>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#else
#include <ctime>
#include <pthread.h>
#endif

#ifndef REX_LOGGING_H_STUB
#include <rex/logging.h>
#endif
#if defined(__has_include) && __has_include(<rex/g6p196_frame_rate_config.h>)
#include <rex/g6p196_frame_rate_config.h>
#else
#include "../g6p196_frame_rate_config.h"
#endif

namespace r3hd_native120 {

enum class Mode : int {
  kOff = 0,
  kSimFloor = 1,
  kDecoupled = 2,
  kDecoupledNoInterp = 3,
  kDecoupledCamOnly = 4,
  kDecoupledActorOnly = 5,
};

inline bool IsDecoupledMode(Mode m) {
  return m == Mode::kDecoupled || m == Mode::kDecoupledNoInterp ||
         m == Mode::kDecoupledCamOnly || m == Mode::kDecoupledActorOnly;
}

inline bool IsFrameGenConflict() {
  const r3hd_live::Value env = r3hd_live::Env("R3HD_EXP_FRAMEGEN");
  const char* fg = env.c_str();
  if (!fg || !fg[0]) return false;
  return std::strcmp(fg, "1") == 0 || std::strcmp(fg, "on") == 0 ||
         std::strcmp(fg, "true") == 0 || std::strcmp(fg, "ON") == 0;
}

inline constexpr int kMinNativeFps = 60;
inline constexpr int kMaxNativeFps = 360;

struct NativeFpsTarget {
  int target_fps = 60;  // 60 = off; 61..360 = capped; 0 when unlimited=true
  uint32_t target_x2 = 120;  // G6-P196: exact rate in half-FPS units (0 when unlimited)
  bool unlimited = false;
  bool active = false;
  bool unsupported = false;
};

inline NativeFpsTarget ParseNativeFpsTarget(const char* e) {
  NativeFpsTarget t{};
  if (!e || !e[0] || std::strcmp(e, "0") == 0 || std::strcmp(e, "off") == 0 ||
      std::strcmp(e, "OFF") == 0 || std::strcmp(e, "60") == 0) {
    t.target_fps = 60;
    return t;
  }
  if (std::strcmp(e, "unlimited") == 0 || std::strcmp(e, "UNLIMITED") == 0 ||
      std::strcmp(e, "uncapped") == 0 || std::strcmp(e, "UNCAPPED") == 0) {
    t.target_fps = 0;
    t.unlimited = true;
    t.active = true;
    return t;
  }
  for (const char* p = e; *p; ++p) {
    if (!std::isdigit(static_cast<unsigned char>(*p))) {
      t.unsupported = true;
      return t;
    }
  }
  char* end = nullptr;
  const long val = std::strtol(e, &end, 10);
  if (end == e || *end != '\0' || val < kMinNativeFps || val > kMaxNativeFps) {
    t.unsupported = true;
    return t;
  }
  if (val == 60) {
    t.target_fps = 60;
    return t;
  }
  t.target_fps = static_cast<int>(val);
  t.active = true;
  return t;
}

// G6-P196 (D-416): native source target for the generalized 2x frame-generation output selection.
inline NativeFpsTarget TargetFromHybrid(const r3hd_rate::HybridSelection& h) {
  NativeFpsTarget t{};
  if (h.Active()) {
    t.target_x2 = h.source_x2;
    t.target_fps = int((h.source_x2 + 1u) / 2u);
    t.active = true;
  } else if (h.kind == r3hd_rate::HybridOutput::kRefused) {
    t.unsupported = true;
  }
  return t;
}

inline NativeFpsTarget WithX2(NativeFpsTarget t) {
  t.target_x2 = t.unlimited ? 0u : uint32_t(t.target_fps) * 2u;
  return t;
}

inline NativeFpsTarget ResolveNativeFpsTarget() {
  return []() {
    const r3hd_rate::HybridSelection h = r3hd_rate::SelectHybridOutputFromEnv();
    if (h.kind != r3hd_rate::HybridOutput::kNotRequested) {
      if (h.kind == r3hd_rate::HybridOutput::kRefused) {
        REXLOG_WARN("G6P196 framegen_output REFUSED reason={}; native rendering stays off", h.reason);
      }
      NativeFpsTarget t = TargetFromHybrid(h);
      return t.unsupported ? NativeFpsTarget{} : t;
    }
    return WithX2([]() {
    const r3hd_rate::RateEnv env;
    const char* fps_e = env.fps.c_str();
    const char* mode_e = env.mode.c_str();
    if (fps_e && fps_e[0]) {
      NativeFpsTarget t = ParseNativeFpsTarget(fps_e);
      if (t.unsupported) {
        REXLOG_WARN("G6P194 native_fps unsupported rate='{}' (supported: 60..360, unlimited); staying off", fps_e);
        return NativeFpsTarget{};
      }
      if (t.active && mode_e && std::strcmp(mode_e, "sim_floor") == 0) {
        t.target_fps = 120;
        t.unlimited = false;
      }
      return t;
    }
    if (mode_e && mode_e[0] && std::strcmp(mode_e, "0") != 0 && std::strcmp(mode_e, "off") != 0) {
      NativeFpsTarget t{};
      t.target_fps = 120;
      t.active = true;
      return t;
    }
    return NativeFpsTarget{};
    }());
  }();
}

inline Mode ResolveMode(const NativeFpsTarget& tgt) {
  return [&tgt]() {
    const r3hd_rate::RateEnv env;
    const char* fps_e = env.fps.c_str();
    const char* e = env.mode.c_str();
    const bool mode_unset = (!e || !e[0] || std::strcmp(e, "0") == 0 || std::strcmp(e, "off") == 0);
    Mode parsed = Mode::kOff;
    if (!mode_unset) {
      if (std::strcmp(e, "decoupled") == 0) {
        parsed = Mode::kDecoupled;
      } else if (std::strcmp(e, "decoupled_nointerp") == 0) {
        parsed = Mode::kDecoupledNoInterp;
      } else if (std::strcmp(e, "decoupled_camonly") == 0) {
        parsed = Mode::kDecoupledCamOnly;
      } else if (std::strcmp(e, "decoupled_actoronly") == 0) {
        parsed = Mode::kDecoupledActorOnly;
      } else if (std::strcmp(e, "sim_floor") == 0) {
        parsed = Mode::kSimFloor;
      } else {
        REXLOG_WARN("G6P191 native120 unknown mode='{}'; staying off", e);
        return Mode::kOff;
      }
    }
    const r3hd_rate::HybridSelection hsel = r3hd_rate::SelectHybridOutputFromEnv();
    if (hsel.kind != r3hd_rate::HybridOutput::kNotRequested) {
      if (!tgt.active) return Mode::kOff;
      if (parsed == Mode::kOff) parsed = Mode::kDecoupled;
      REXLOG_INFO("G6P196 native120 active mode={} source_x2={} output_fps={}",
                  mode_unset ? "decoupled" : e, tgt.target_x2, hsel.output_fps);
      return parsed;
    }
    if (fps_e && fps_e[0]) {
      if (!tgt.active) {
        return Mode::kOff;
      }
      if (parsed == Mode::kOff) {
        parsed = Mode::kDecoupled;
      }
    }
    if (parsed == Mode::kOff) return Mode::kOff;
    if (IsFrameGenConflict()) {
      REXLOG_WARN("G6P191 native120 mode='{}' target_fps={} REFUSED: incompatible with R3HD_EXP_FRAMEGEN=1",
                  mode_unset ? "decoupled" : e, tgt.unlimited ? -1 : tgt.target_fps);
      return Mode::kOff;
    }
    if (tgt.unlimited) {
      REXLOG_INFO("G6P191 native120 active mode={} target_hz=unlimited", mode_unset ? "decoupled" : e);
    } else {
      REXLOG_INFO("G6P191 native120 active mode={} target_hz={}", mode_unset ? "decoupled" : e, tgt.target_fps);
    }
    return parsed;
  }();
}

// G6-P221 (D-450): the choice in force. Every hook of one frame must see the same one, so a live change is taken only at
// the start of a frame (DecoupledController::AdoptAtFrameStart), on the thread that runs the main loop.
struct Latched {
  uint32_t epoch = r3hd_live::PresentEpoch();
  NativeFpsTarget target = ResolveNativeFpsTarget();
  std::atomic<Mode> mode{ResolveMode(target)};
};
inline Latched& InForce() {
  static Latched l;
  return l;
}
inline NativeFpsTarget GetNativeFpsTarget() { return InForce().target; }
inline Mode GetMode() { return InForce().mode.load(std::memory_order_relaxed); }

inline bool IsSkeletalInterpEnabled() {
  static r3hd_live::Presented<bool> on;  // G6-P221 (D-450)
  return on.Get([]() {
    const r3hd_live::Value env = r3hd_live::Env("R3HD_EXP_NATIVE_120_SKEL");
    const char* e = env.c_str();
    if (!e || !e[0]) return false;
    return std::strcmp(e, "1") == 0 || std::strcmp(e, "on") == 0 ||
           std::strcmp(e, "true") == 0 || std::strcmp(e, "ON") == 0;
  });
}

// Returns >= 0.0f if an explicit override was set via R3HD_EXP_NATIVE_120_ALPHA, else -1.0f (auto).
inline float GetOverrideAlpha() {
  static const float alpha = []() {
    const char* e = std::getenv("R3HD_EXP_NATIVE_120_ALPHA");
    if (!e || !e[0]) return -1.0f;
    char* end = nullptr;
    const float v = std::strtof(e, &end);
    if (end == e || !std::isfinite(v)) return -1.0f;
    return std::clamp(v, 0.0f, 1.0f);
  }();
  return alpha;
}

// G6-P197 (D-419): render-only passes replay the simulation frame's CRT rand() draws (default on);
// R3HD_EXP_NATIVE_RAND_REPLAY=0 disables it for A/B diagnostics only.
inline bool IsRandReplayEnabled() {
  static const bool on = []() {
    const char* e = std::getenv("R3HD_EXP_NATIVE_RAND_REPLAY");
    return !(e && e[0] == '0');
  }();
  return on;
}

// G6-P197 (D-418): diagnostic-only switch back to the G6-P191 zeroing of the absolute clock +0x6C on
// render-only passes (default off; the clock is kept at the current simulation time).
inline bool IsLegacyClockZero() {
  static const bool on = []() {
    const char* e = std::getenv("R3HD_EXP_NATIVE_ZERO_CLOCK");
    return e && e[0] == '1';
  }();
  return on;
}

// Pure deterministic time-based simulation & arbitrary-rate render scheduler (unit-testable).
// Maintains an exact rational 60.0000 Hz simulation grid (origin_us + sim_tick * 1e6/60) with
// zero cumulative rounding drift, and computes continuous visual interpolation alpha in [0, 1]
// from actual elapsed time within the current simulation epoch for ANY FPS (61..360 or unlimited).
struct TimeBasedScheduler {
  static constexpr double kSimPeriodUs = 1000000.0 / 60.0;
  static constexpr double kStallReanchorUs = 100000.0;  // 100 ms load/pause stall -> re-anchor

  int target_fps = 120;      // 61..360 or 0 when unlimited
  bool unlimited = false;
  bool initialized = false;
  double origin_us = 0.0;
  int64_t sim_tick = 0;      // Next simulation tick index (epoch_start = origin + (sim_tick-1)*T)
  bool run_sim = true;
  float alpha = 0.0f;
  uint64_t sim_late_clamps = 0;
  uint64_t stall_reanchors = 0;
  // G6-P196 (D-416): render rate in half-FPS units (exact for 82.5 / 118.5 FPS frame-generation
  // sources). 0 when unlimited.
  uint32_t target_x2 = 240;
  // G6-P196 (D-416): phase re-alignment is allowed only after the sim-triggering render phase has
  // been stable for kPhaseStableTicks consecutive ticks. A GPU-limited render stream below the
  // target walks through all phases; re-aligning on each tick discarded 1..6 ms per tick and slowed
  // the simulation to 55.8..58.3 Hz in the G6-P195 1440p Native240 trace.
  static constexpr int kPhaseStableTicks = 2;
  static constexpr double kPhaseStableUs = 250.0;
  double last_phase_off_us = -1.0e9;
  int phase_stable_ticks = 0;
  uint64_t phase_realigns = 0;

  void Configure(int fps, bool is_unlimited) {
    ConfigureX2(is_unlimited ? 0u : uint32_t(fps) * 2u, is_unlimited);
  }

  void ConfigureX2(uint32_t fps_x2, bool is_unlimited) {
    target_x2 = is_unlimited ? 0u : fps_x2;
    target_fps = is_unlimited ? 0 : int((fps_x2 + 1u) / 2u);
    unlimited = is_unlimited;
    initialized = false;
    origin_us = 0.0;
    sim_tick = 0;
    run_sim = true;
    alpha = 0.0f;
    sim_late_clamps = 0;
    stall_reanchors = 0;
    last_phase_off_us = -1.0e9;
    phase_stable_ticks = 0;
    phase_realigns = 0;
  }

  // Exact integer multiples of 60 FPS (120/180/240/300/360) have a fixed render phase per sim tick.
  bool IsSimMultiple() const { return !unlimited && target_x2 > 120u && (target_x2 % 120u) == 0u; }

  double NextSimDueUs() const { return origin_us + double(sim_tick) * kSimPeriodUs; }
  double EpochStartUs() const { return origin_us + double(sim_tick - 1) * kSimPeriodUs; }

  // Called at OnSimGate: returns true to SKIP simulation (render-only frame), false to RUN sim.
  bool BeginFrame(double now_us) {
    if (!initialized) {
      initialized = true;
      origin_us = now_us;
      sim_tick = 1;
      run_sim = true;
      alpha = 0.0f;
      return false;
    }

    const double due = NextSimDueUs();
    if (now_us - due > kStallReanchorUs) {
      // Loading screen / alt-tab / pause stall: re-anchor cleanly with zero catch-up burst.
      origin_us = now_us;
      sim_tick = 1;
      run_sim = true;
      alpha = 0.0f;
      ++stall_reanchors;
      return false;
    }

    // For exact integer multiples of 60 Hz (120/180/240/300/360), allow a small early-trigger
    // tolerance (up to 25% of a render period, max 1 ms) so 50 MHz tick rounding never causes
    // a 1-frame phase slip. For non-integer rates (97/144/165/237) and Unlimited, trigger
    // strictly at now_us >= due.
    double tol = 0.0;
    if (IsSimMultiple()) {
      tol = (std::min)(1000.0, 0.25 * (2000000.0 / double(target_x2)));
    }

    if (now_us >= due - tol) {
      run_sim = true;
      ++sim_tick;
      // Bounded catch-up under <60 FPS GPU overload: never let lag exceed 1 full sim period
      // (prevents spiral of death while preserving max 1 sim update per rendered frame).
      const double lag = now_us - NextSimDueUs();
      if (lag > 0.0) {
        origin_us += lag;
        ++sim_late_clamps;
      }
      // For exact integer multiples of 60 Hz (120/180/240/300/360), gently keep sim frames
      // phase-aligned to alpha=0.00 after a small phase offset (<6 ms) while leaving genuine
      // <60 FPS overload to the bounded lag clamp above.
      const double phase_off = now_us - EpochStartUs();
      if (std::fabs(phase_off - last_phase_off_us) < kPhaseStableUs) {
        if (phase_stable_ticks < kPhaseStableTicks) ++phase_stable_ticks;
      } else {
        phase_stable_ticks = 0;
      }
      last_phase_off_us = phase_off;
      if (IsSimMultiple() && lag <= 0.0 && phase_off > 1000.0 && phase_off < 6000.0 &&
          phase_stable_ticks >= kPhaseStableTicks) {
        origin_us = now_us - double(sim_tick - 1) * kSimPeriodUs;
        ++phase_realigns;
        phase_stable_ticks = 0;
        last_phase_off_us = 0.0;
      }
      const double a = (now_us - EpochStartUs()) / kSimPeriodUs;
      alpha = float(std::clamp(a, 0.0, 1.0));
      return false;
    }

    run_sim = false;
    const double a = (now_us - EpochStartUs()) / kSimPeriodUs;
    alpha = float(std::clamp(a, 0.0, 1.0));
    return true;
  }

  bool IsRenderOnly() const { return !run_sim; }
  float Alpha(float override_alpha = -1.0f) const {
    if (override_alpha >= 0.0f) return std::clamp(override_alpha, 0.0f, 1.0f);
    return alpha;
  }
};

// Guest addresses (VERIFIED in RE_NOTES.md):
inline constexpr uint32_t kDynamicWorldPtr = 0x82C05F48;
inline constexpr uint32_t kViewportTablePtr = 0x82C06220 + 1496;  // sub_8211D7C8 -> vp[0] -> active camera SO
inline constexpr uint32_t kGlobalFrameStampAddr = 0x82CA6588;     // g_ulFrameStamp checked by sub_822F74B0
inline constexpr uint32_t kLevelNameAddr = 0x82C06221;
inline constexpr uint32_t kSimDtFloatAddr = 0x82C06220 + 0x6C;
inline constexpr uint32_t kSimDtMsRawAddr = 0x82C06220 + 0x70;
inline constexpr uint32_t kSimStepMsAddr = 0x82C06220 + 0xB4;
inline constexpr uint32_t kPauseWordAddr = 0x82875F2C;
inline constexpr uint32_t kWorldWordAddr = 0x82836F60;

inline constexpr size_t kMaxWalkNodes = 4096;
inline constexpr int kMaxWalkDepth = 24;
inline constexpr float kMaxInterpDistSq = 100.0f;  // 10.0 world units per 60 Hz frame
inline constexpr float kMinInterpQuatDot = 0.70f;  // ~91 deg single-frame snap guard

inline uint32_t Swap32(uint32_t v) {
  return (v >> 24) | ((v >> 8) & 0xFF00u) | ((v << 8) & 0xFF0000u) | (v << 24);
}

// Fast 64 KiB page cache for guest memory safety (eliminates per-frame VirtualQuery overhead).
// 0 = unknown, 1 = invalid, 2 = readable, 3 = writable. Flushed on level change.
class PageCache {
 public:
  PageCache() : pages_(65536, 0) {}
  void Clear() { std::memset(pages_.data(), 0, pages_.size()); }

  bool Readable(const uint8_t* base, uint32_t addr, size_t len) {
    return Check(base, addr, len, 2);
  }
  bool Writable(const uint8_t* base, uint32_t addr, size_t len) {
    return Check(base, addr, len, 3);
  }

 private:
  bool Check(const uint8_t* base, uint32_t addr, size_t len, uint8_t need) {
    if (!base || addr < 0x10000u || len == 0 || addr > 0xFFFF0000u - len) return false;
    const uint32_t p0 = addr >> 16;
    const uint32_t p1 = (addr + static_cast<uint32_t>(len) - 1u) >> 16;
    for (uint32_t p = p0; p <= p1; ++p) {
      uint8_t st = pages_[p];
      if (st == 0) {
        st = QueryPage(base, p << 16);
        pages_[p] = st;
      }
      if (st < need) return false;
    }
    return true;
  }

  static uint8_t QueryPage(const uint8_t* base, uint32_t page_addr) {
#if defined(_WIN32)
    MEMORY_BASIC_INFORMATION mbi{};
    if (VirtualQuery(base + page_addr, &mbi, sizeof(mbi)) != sizeof(mbi)) return 1;
    if (mbi.State != MEM_COMMIT) return 1;
    const uintptr_t end = reinterpret_cast<uintptr_t>(mbi.BaseAddress) + mbi.RegionSize;
    if (reinterpret_cast<uintptr_t>(base + page_addr) + 0x10000u > end) return 1;
    const DWORD p = mbi.Protect & 0xFFu;
    if (p == PAGE_NOACCESS || (mbi.Protect & PAGE_GUARD)) return 1;
    if (p == PAGE_READWRITE || p == PAGE_EXECUTE_READWRITE || p == PAGE_WRITECOPY ||
        p == PAGE_EXECUTE_WRITECOPY) {
      return 3;
    }
    return 2;
#else
    // G6-P206 (D-433): POSIX 64 KiB page permission check via /proc/self/maps (called only on PageCache miss).
    const uintptr_t target_start = reinterpret_cast<uintptr_t>(base + page_addr);
    const uintptr_t target_end = target_start + 0x10000u;
    FILE* f = std::fopen("/proc/self/maps", "r");
    if (!f) return 1;
    uint8_t state = 1;
    char line[512];
    while (std::fgets(line, sizeof(line), f)) {
      unsigned long long start = 0, end = 0;
      char perms[8] = {};
      if (std::sscanf(line, "%llx-%llx %7s", &start, &end, perms) != 3) continue;
      if (static_cast<uintptr_t>(end) <= target_start) continue;
      if (static_cast<uintptr_t>(start) > target_start) break;
      if (static_cast<uintptr_t>(end) >= target_end && perms[0] == 'r') {
        state = (perms[1] == 'w') ? 3 : 2;
      }
      break;
    }
    std::fclose(f);
    return state;
#endif
  }

  std::vector<uint8_t> pages_;
};

inline uint32_t LoadBE32(const uint8_t* base, uint32_t addr) {
  uint32_t v;
  std::memcpy(&v, base + addr, 4);
  return Swap32(v);
}

inline void StoreBE32(uint8_t* base, uint32_t addr, uint32_t v) {
  const uint32_t be = Swap32(v);
  std::memcpy(base + addr, &be, 4);
}

struct R3Matrix {
  uint32_t raw[16];  // exact big-endian words for lossless restore

  static float WordToF32(uint32_t be_word) {
    const uint32_t h = Swap32(be_word);
    float f;
    std::memcpy(&f, &h, 4);
    return f;
  }
  static uint32_t F32ToWord(float f) {
    uint32_t h;
    std::memcpy(&h, &f, 4);
    return Swap32(h);
  }
};

struct MatrixEntry {
  uint32_t addr;
  R3Matrix mat;
  uint32_t skeleton = 0;  // bones: which bone hangs on which in their actor (WalkSO); 0 = no bone
};

struct StampEntry {
  uint32_t so_addr;
  uint32_t saved_stamp;
};

struct Quat {
  float w, x, y, z;
};

inline Quat Mat3ToQuat(const float m[9]) {
  Quat q{};
  const float tr = m[0] + m[4] + m[8];
  if (tr > 0.0f) {
    const float s = std::sqrt(tr + 1.0f) * 2.0f;
    q.w = 0.25f * s;
    q.x = (m[7] - m[5]) / s;
    q.y = (m[2] - m[6]) / s;
    q.z = (m[3] - m[1]) / s;
  } else if (m[0] > m[4] && m[0] > m[8]) {
    const float s = std::sqrt(1.0f + m[0] - m[4] - m[8]) * 2.0f;
    q.w = (m[7] - m[5]) / s;
    q.x = 0.25f * s;
    q.y = (m[1] + m[3]) / s;
    q.z = (m[2] + m[6]) / s;
  } else if (m[4] > m[8]) {
    const float s = std::sqrt(1.0f + m[4] - m[0] - m[8]) * 2.0f;
    q.w = (m[2] - m[6]) / s;
    q.x = (m[1] + m[3]) / s;
    q.y = 0.25f * s;
    q.z = (m[5] + m[7]) / s;
  } else {
    const float s = std::sqrt(1.0f + m[8] - m[0] - m[4]) * 2.0f;
    q.w = (m[3] - m[1]) / s;
    q.x = (m[2] + m[6]) / s;
    q.y = (m[5] + m[7]) / s;
    q.z = 0.25f * s;
  }
  const float n = std::sqrt(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
  if (n > 1e-6f) {
    q.w /= n; q.x /= n; q.y /= n; q.z /= n;
  } else {
    q = {1.0f, 0.0f, 0.0f, 0.0f};
  }
  return q;
}

inline void QuatToMat3(const Quat& q, float m[9]) {
  const float xx = q.x * q.x, yy = q.y * q.y, zz = q.z * q.z;
  const float xy = q.x * q.y, xz = q.x * q.z, yz = q.y * q.z;
  const float wx = q.w * q.x, wy = q.w * q.y, wz = q.w * q.z;
  m[0] = 1.0f - 2.0f * (yy + zz);
  m[1] = 2.0f * (xy - wz);
  m[2] = 2.0f * (xz + wy);
  m[3] = 2.0f * (xy + wz);
  m[4] = 1.0f - 2.0f * (xx + zz);
  m[5] = 2.0f * (yz - wx);
  m[6] = 2.0f * (xz - wy);
  m[7] = 2.0f * (yz + wx);
  m[8] = 1.0f - 2.0f * (xx + yy);
}

inline Quat SlerpQuat(Quat q0, Quat q1, float alpha) {
  float dot = q0.w * q1.w + q0.x * q1.x + q0.y * q1.y + q0.z * q1.z;
  if (dot < 0.0f) {
    q1.w = -q1.w; q1.x = -q1.x; q1.y = -q1.y; q1.z = -q1.z;
    dot = -dot;
  }
  if (dot > 0.9995f) {
    Quat q{q0.w + alpha * (q1.w - q0.w), q0.x + alpha * (q1.x - q0.x),
           q0.y + alpha * (q1.y - q0.y), q0.z + alpha * (q1.z - q0.z)};
    const float n = std::sqrt(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
    if (n > 1e-6f) { q.w /= n; q.x /= n; q.y /= n; q.z /= n; }
    return q;
  }
  const float clamped = std::clamp(dot, -1.0f, 1.0f);
  const float theta = std::acos(clamped);
  const float sin_theta = std::sin(theta);
  if (sin_theta < 1e-6f) return q0;
  const float w0 = std::sin((1.0f - alpha) * theta) / sin_theta;
  const float w1 = std::sin(alpha * theta) / sin_theta;
  return {w0 * q0.w + w1 * q1.w, w0 * q0.x + w1 * q1.x,
          w0 * q0.y + w1 * q1.y, w0 * q0.z + w1 * q1.z};
}

inline bool DecomposeMat3(const R3Matrix& in, float rot[9], float scale[3]) {
  const int idx[9] = {1, 2, 3, 5, 6, 7, 9, 10, 11};
  float m[9];
  for (int i = 0; i < 9; ++i) {
    m[i] = R3Matrix::WordToF32(in.raw[idx[i]]);
    if (!std::isfinite(m[i])) return false;
  }
  for (int r = 0; r < 3; ++r) {
    const float a = m[r * 3 + 0], b = m[r * 3 + 1], c = m[r * 3 + 2];
    const float len = std::sqrt(a * a + b * b + c * c);
    if (len < 1e-5f || len > 1e4f) return false;
    scale[r] = len;
    rot[r * 3 + 0] = a / len;
    rot[r * 3 + 1] = b / len;
    rot[r * 3 + 2] = c / len;
  }
  float det = rot[0] * (rot[4] * rot[8] - rot[5] * rot[7]) -
              rot[1] * (rot[3] * rot[8] - rot[5] * rot[6]) +
              rot[2] * (rot[3] * rot[7] - rot[4] * rot[6]);
  if (det < -0.5f && det > -1.5f) {
    // Mirrored bone/object: factor sign into scale[0] so rot is a proper SO(3) rotation.
    scale[0] = -scale[0];
    rot[0] = -rot[0]; rot[1] = -rot[1]; rot[2] = -rot[2];
    det = -det;
  }
  return det > 0.5f && det < 1.5f;
}

// True while the three rows of the 3x3 part are orthogonal (within 0.01 of a right angle), i.e. while the matrix is a
// rotation with one scale per row, the only form DecomposeMat3 can represent.
inline bool RowsOrthogonal(const R3Matrix& in) {
  float v[3][3];
  for (int r = 0; r < 3; ++r)
    for (int c = 0; c < 3; ++c) v[r][c] = R3Matrix::WordToF32(in.raw[4 * r + 1 + c]);
  auto dot = [&](int a, int b) { return v[a][0] * v[b][0] + v[a][1] * v[b][1] + v[a][2] * v[b][2]; };
  const float n0 = dot(0, 0), n1 = dot(1, 1), n2 = dot(2, 2);
  const float d01 = dot(0, 1), d02 = dot(0, 2), d12 = dot(1, 2);
  constexpr float kTol = 0.01f * 0.01f;
  return d01 * d01 <= kTol * n0 * n1 && d02 * d02 <= kTol * n0 * n2 && d12 * d12 <= kTol * n1 * n2;
}

// Generalized transform interpolation for arbitrary normalized fraction alpha in [0, 1].
// Supports 120 FPS (alpha=0.5) as well as future higher rates (e.g. 240 FPS: 0.25/0.50/0.75).
inline bool InterpolateTransform(const R3Matrix& prev, const R3Matrix& curr, float alpha,
                                 R3Matrix& out, float& out_t_delta, bool& out_cut) {
  out = curr;
  out_t_delta = 0.0f;
  out_cut = false;
  alpha = std::clamp(alpha, 0.0f, 1.0f);
  if (std::memcmp(prev.raw, curr.raw, sizeof(prev.raw)) == 0) {
    return false;
  }
  const float ptx = R3Matrix::WordToF32(prev.raw[13]);
  const float pty = R3Matrix::WordToF32(prev.raw[14]);
  const float ptz = R3Matrix::WordToF32(prev.raw[15]);
  const float ctx = R3Matrix::WordToF32(curr.raw[13]);
  const float cty = R3Matrix::WordToF32(curr.raw[14]);
  const float ctz = R3Matrix::WordToF32(curr.raw[15]);
  if (!std::isfinite(ptx) || !std::isfinite(pty) || !std::isfinite(ptz) ||
      !std::isfinite(ctx) || !std::isfinite(cty) || !std::isfinite(ctz)) {
    out_cut = true;
    return false;
  }
  const float dx = ctx - ptx, dy = cty - pty, dz = ctz - ptz;
  const float d2 = dx * dx + dy * dy + dz * dz;
  if (d2 > kMaxInterpDistSq) {
    out_cut = true;
    return false;
  }
  out_t_delta = std::sqrt(d2);

  const float oma = 1.0f - alpha;
  // A bone below a non-uniformly scaled parent has a local matrix with shear: the rotation times the inverse of the
  // parent's scale, so its rows are not orthogonal. DecomposeMat3 keeps only a rotation and three row lengths and would
  // drop that shear, and the bone composed with its parent comes out stretched on interpolated frames (up to 1.4x on
  // Makuku's head and legs). Such matrices are blended element by element, which keeps the shear.
  if (!RowsOrthogonal(prev) || !RowsOrthogonal(curr)) {
    static constexpr int kIdx[9] = {1, 2, 3, 5, 6, 7, 9, 10, 11};
    float m0[9], m1[9], d01 = 0.0f, d00 = 0.0f, d11 = 0.0f;
    for (int i = 0; i < 9; ++i) {
      m0[i] = R3Matrix::WordToF32(prev.raw[kIdx[i]]);
      m1[i] = R3Matrix::WordToF32(curr.raw[kIdx[i]]);
      d01 += m0[i] * m1[i];
      d00 += m0[i] * m0[i];
      d11 += m1[i] * m1[i];
    }
    if (!(d01 > 0.6f * std::sqrt(d00 * d11))) {  // a snap (or a non-finite value), not a motion
      out_cut = true;
      return false;
    }
    for (int i = 0; i < 9; ++i) out.raw[kIdx[i]] = R3Matrix::F32ToWord(oma * m0[i] + alpha * m1[i]);
    out.raw[13] = R3Matrix::F32ToWord(oma * ptx + alpha * ctx);
    out.raw[14] = R3Matrix::F32ToWord(oma * pty + alpha * cty);
    out.raw[15] = R3Matrix::F32ToWord(oma * ptz + alpha * ctz);
    return true;
  }
  float r0[9], s0[3], r1[9], s1[3];
  if (!DecomposeMat3(prev, r0, s0) || !DecomposeMat3(curr, r1, s1)) {
    out.raw[13] = R3Matrix::F32ToWord(oma * ptx + alpha * ctx);
    out.raw[14] = R3Matrix::F32ToWord(oma * pty + alpha * cty);
    out.raw[15] = R3Matrix::F32ToWord(oma * ptz + alpha * ctz);
    return true;
  }

  Quat q0 = Mat3ToQuat(r0);
  Quat q1 = Mat3ToQuat(r1);
  float dot = q0.w * q1.w + q0.x * q1.x + q0.y * q1.y + q0.z * q1.z;
  if (dot < 0.0f) {
    q1.w = -q1.w; q1.x = -q1.x; q1.y = -q1.y; q1.z = -q1.z;
    dot = -dot;
  }
  if (dot < kMinInterpQuatDot) {
    out_cut = true;
    return false;
  }

  const Quat qm = SlerpQuat(q0, q1, alpha);
  float rm[9];
  QuatToMat3(qm, rm);
  const int idx[9] = {1, 2, 3, 5, 6, 7, 9, 10, 11};
  for (int r = 0; r < 3; ++r) {
    const float sm = oma * s0[r] + alpha * s1[r];
    for (int c = 0; c < 3; ++c) {
      out.raw[idx[r * 3 + c]] = R3Matrix::F32ToWord(rm[r * 3 + c] * sm);
    }
  }
  out.raw[13] = R3Matrix::F32ToWord(oma * ptx + alpha * ctx);
  out.raw[14] = R3Matrix::F32ToWord(oma * pty + alpha * cty);
  out.raw[15] = R3Matrix::F32ToWord(oma * ptz + alpha * ctz);
  return true;
}

inline bool InterpolateMidpoint(const R3Matrix& prev, const R3Matrix& curr, R3Matrix& out,
                                float& out_t_delta, bool& out_cut) {
  return InterpolateTransform(prev, curr, 0.5f, out, out_t_delta, out_cut);
}

// G6-P197: opt-in render-only persistent-write census (R3HD_EXP_NATIVE_WRITE_CENSUS=1, default off).
// Read-only diagnostic: at up to kMaxSamples gameplay ticks it copies committed writable guest memory
// below the physical views (0x00000000..0x9FFFFFFF) at the start of every render-only frame of that tick
// and of the following simulation frame, and logs which 32-bit words each render-only pass changed. A
// word that changes during render-only passes (inputs identical when the interpolation alpha is fixed)
// is render-frequency-dependent state; the same comparison over an idle interval of equal length gives
// the other-thread noise floor. Never writes guest memory. The time spent copying is reported so the
// caller can hide it from the simulation clock.
inline bool IsWriteCensusEnabled() {
  static const bool on = []() {
    const char* e = std::getenv("R3HD_EXP_NATIVE_WRITE_CENSUS");
    return e && (e[0] == '1' || e[0] == 'o' || e[0] == 'O');
  }();
  return on;
}

#if defined(_WIN32)
// G6-P197: opt-in hardware data watchpoint (R3HD_EXP_NATIVE_CENSUS_WRITEWATCH=<hex guest address>)
// armed on the guest main thread during the first census sample. Logs the module-relative host
// address of every write to that 4-byte guest word (resolved offline against r3hd.pdb) and whether
// the frame was render-only. Diagnostic only: debug registers are cleared when the sample ends.
struct WriteWatch {
  static std::atomic<int>& RenderOnly() { static std::atomic<int> v{0}; return v; }
  static std::atomic<int>& Hits() { static std::atomic<int> v{0}; return v; }
  static uint32_t& Guest() { static uint32_t g = 0; return g; }

  static uint32_t Configured() {
    static const uint32_t a = []() -> uint32_t {
      const char* e = std::getenv("R3HD_EXP_NATIVE_CENSUS_WRITEWATCH");
      return (e && e[0]) ? (uint32_t(std::strtoul(e, nullptr, 16)) & ~3u) : 0u;
    }();
    return a;
  }

  static LONG CALLBACK Handler(EXCEPTION_POINTERS* ep) {
    if (ep->ExceptionRecord->ExceptionCode != EXCEPTION_SINGLE_STEP) return EXCEPTION_CONTINUE_SEARCH;
    if (!(ep->ContextRecord->Dr6 & 1u)) return EXCEPTION_CONTINUE_SEARCH;
    ep->ContextRecord->Dr6 = 0;
    const int n = Hits().fetch_add(1);
    if (n < 96) {
      const uintptr_t rip = uintptr_t(ep->ExceptionRecord->ExceptionAddress);
      const uintptr_t mod = uintptr_t(GetModuleHandleW(nullptr));
      REXLOG_INFO("G6P197 writewatch hit={} guest={:08X} rva={:X} ro={}", n, Guest(), uint64_t(rip - mod),
                  RenderOnly().load());
    }
    return EXCEPTION_CONTINUE_EXECUTION;
  }

  // Sets or clears DR0 on the calling thread through a helper thread (a thread cannot reliably
  // change its own debug registers).
  static void Arm(const uint8_t* base, bool on) {
    static PVOID veh = nullptr;
    if (on && !veh) veh = AddVectoredExceptionHandler(1, Handler);
    HANDLE self = nullptr;
    if (!DuplicateHandle(GetCurrentProcess(), GetCurrentThread(), GetCurrentProcess(), &self,
                         THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_SET_CONTEXT, FALSE, 0)) {
      return;
    }
    const uintptr_t host = uintptr_t(base) + Guest();
    std::thread t([self, host, on]() {
      if (SuspendThread(self) == DWORD(-1)) return;
      CONTEXT c{};
      c.ContextFlags = CONTEXT_DEBUG_REGISTERS;
      if (GetThreadContext(self, &c)) {
        c.Dr0 = on ? host : 0;
        c.Dr6 = 0;
        // L0 enable, RW0 = 01 (write), LEN0 = 11 (4 bytes).
        c.Dr7 = on ? ((c.Dr7 & ~0xF0003ull) | 0x1ull | (0x1ull << 16) | (0x3ull << 18)) : (c.Dr7 & ~0xF0003ull);
        SetThreadContext(self, &c);
      }
      ResumeThread(self);
    });
    t.join();
    CloseHandle(self);
    REXLOG_INFO("G6P197 writewatch {} guest={:08X}", on ? "armed" : "cleared", Guest());
  }
};

class RenderWriteCensus {
 public:
  static constexpr int kMaxSamples = 8;
  static constexpr int kMaxPasses = 6;
  static constexpr uint64_t kFirstSampleSim = 600;  // 10 s of simulation after gameplay starts
  static constexpr uint64_t kSampleEverySim = 240;
  static constexpr size_t kMaxWords = 400000;
  static constexpr uint64_t kMaxBytes = 1536ull << 20;

  // Optional raw dump (R3HD_EXP_NATIVE_CENSUS_DUMP=<existing dir>) of the particle-owner pool
  // (0x82C21D80, 132-byte entries, < 800; RE_NOTES D-218) at the first render-only frame of the
  // sampled tick (a) and of the next tick (b): about 100 KiB per file, at most 16 files.
  static constexpr uint32_t kDumpAddr = 0x82C21D80;
  static constexpr uint32_t kDumpLen = 800u * 132u;

  bool Done() const { return samples_ >= kMaxSamples && stage_ == 0 && watch_tail_ == 0; }

  // Simulation frame with gameplay interpolation active: arm a sample for the following frames.
  void MaybeArm(uint64_t sim_frames) {
    if (Done() || stage_ != 0) return;
    if (sim_frames < next_sim_) return;
    if (next_sim_ == 0) {
      next_sim_ = sim_frames + kFirstSampleSim;
      return;
    }
    next_sim_ = sim_frames + kSampleEverySim;
    stage_ = 1;
  }

  // Called at the start of every frame (before the simulation gate decision takes effect).
  // Returns microseconds spent in the census.
  double OnFrameStart(const uint8_t* base, bool render_only, const char* level) {
    if (!base) return 0.0;
    if (stage_ == 0 && watch_tail_ == 0) return 0.0;
    const double t0 = HostUs();
    Watch(base, render_only, t0);
    WriteWatch::RenderOnly().store(render_only ? 1 : 0);
    if (stage_ == 0) {
      if (watch_armed_ && watch_tail_ == 0) {
        WriteWatch::Arm(base, false);
        watch_armed_ = false;
      }
      return HostUs() - t0;
    }
    if (stage_ == 1) {
      if (!render_only) {
        stage_ = 0;  // no render-only pass after this tick (e.g. 60 FPS target)
      } else {
        Dump(base, 'a', samples_);
        if (samples_ == 0 && WriteWatch::Configured()) {
          WriteWatch::Guest() = WriteWatch::Configured();
          WriteWatch::Arm(base, true);
          watch_armed_ = true;
        }
        words_.clear();
        passes_ = 0;
        std::fill(std::begin(pass_words_), std::end(pass_words_), 0);
        if (Snapshot(base)) stage_ = 2;
        else stage_ = 0;
      }
    } else if (stage_ == 2) {
      if (passes_ < kMaxPasses) {
        pass_words_[passes_] = DiffAndUpdate(base, passes_ + 1);
        ++passes_;
      }
      if (!render_only || passes_ >= kMaxPasses) {
        // Noise floor: an idle interval of the same copy length with no main-thread guest work.
        Snapshot(base);
        noise_words_ = DiffAndUpdate(base, 0);
        Report(level);
        watch_tail_ = 8;
        ++samples_;
        stage_ = DumpDir() ? 3 : 0;
        if (samples_ >= kMaxSamples) {
          std::vector<Region>().swap(regions_);
          std::unordered_map<uint32_t, WordRec>().swap(words_);
        }
      }
    } else if (stage_ == 3) {
      if (render_only) {
        Dump(base, 'b', samples_ - 1);
        stage_ = 0;
      }
    }
    return HostUs() - t0;
  }

 private:
  struct Region {
    uint32_t addr = 0;
    std::vector<uint8_t> copy;
  };
  struct WordRec {
    uint32_t first = 0;     // value before the first changing pass
    uint32_t last = 0;      // value after the last changing pass
    uint8_t pass_mask = 0;  // bit p set: changed during render-only pass p (1-based); bit 0: noise interval
    uint8_t changes = 0;
  };

  static double HostUs() {
    LARGE_INTEGER f, n;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&n);
    return double(n.QuadPart) * 1000000.0 / double(f.QuadPart);
  }

  // Optional per-frame value watch (R3HD_EXP_NATIVE_CENSUS_WATCH=hexaddr,hexaddr,..., at most 8) from the
  // armed sample through eight frames after it: frame kind, host time and the big-endian words.
  void Watch(const uint8_t* base, bool render_only, double t_us) {
    static const std::vector<uint32_t> addrs = []() {
      std::vector<uint32_t> v;
      const char* e = std::getenv("R3HD_EXP_NATIVE_CENSUS_WATCH");
      while (e && *e && v.size() < 8) {
        char* end = nullptr;
        const unsigned long a = std::strtoul(e, &end, 16);
        if (end == e) break;
        v.push_back(uint32_t(a) & ~3u);
        e = (*end == ',') ? end + 1 : end;
      }
      return v;
    }();
    if (watch_tail_ > 0 && stage_ == 0) --watch_tail_;
    if (addrs.empty()) return;
    char buf[160] = {};
    size_t n = 0;
    for (uint32_t a : addrs) {
      MEMORY_BASIC_INFORMATION mbi{};
      uint32_t v = 0xDEADDEADu;
      if (VirtualQuery(base + a, &mbi, sizeof(mbi)) == sizeof(mbi) && mbi.State == MEM_COMMIT) {
        std::memcpy(&v, base + a, 4);
        v = Swap32(v);
      }
      n += std::snprintf(buf + n, sizeof(buf) - n, "%s%08X", n ? "," : "", v);
      if (n >= sizeof(buf)) break;
    }
    REXLOG_INFO("G6P197 watch sample={} stage={} ro={} t_us={:.0f} v={}", samples_, stage_, render_only ? 1 : 0,
                t_us, buf);
  }

  static const char* DumpDir() {
    static const char* dir = []() -> const char* {
      const char* e = std::getenv("R3HD_EXP_NATIVE_CENSUS_DUMP");
      return (e && e[0]) ? e : nullptr;
    }();
    return dir;
  }

  void Dump(const uint8_t* base, char tag, int sample) {
    const char* dir = DumpDir();
    if (!dir) return;
    MEMORY_BASIC_INFORMATION mbi{};
    if (VirtualQuery(base + kDumpAddr, &mbi, sizeof(mbi)) != sizeof(mbi) || mbi.State != MEM_COMMIT) return;
    char path[512];
    std::snprintf(path, sizeof(path), "%s\\census_pool_s%d_%c.bin", dir, sample, tag);
    if (FILE* f = std::fopen(path, "wb")) {
      std::fwrite(base + kDumpAddr, 1, kDumpLen, f);
      std::fclose(f);
    }
  }

  bool Snapshot(const uint8_t* base) {
    regions_.clear();
    uint64_t total = 0;
    uint64_t addr = 0x00010000ull;
    while (addr < 0xA0000000ull) {
      MEMORY_BASIC_INFORMATION mbi{};
      if (VirtualQuery(base + addr, &mbi, sizeof(mbi)) != sizeof(mbi)) break;
      const uint64_t rbase = uint64_t(static_cast<const uint8_t*>(mbi.BaseAddress) - base);
      uint64_t rend = rbase + mbi.RegionSize;
      if (rend > 0xA0000000ull) rend = 0xA0000000ull;
      const DWORD prot = mbi.Protect & 0xFF;
      if (mbi.State == MEM_COMMIT && !(mbi.Protect & PAGE_GUARD) &&
          (prot == PAGE_READWRITE || prot == PAGE_EXECUTE_READWRITE || prot == PAGE_WRITECOPY)) {
        const uint64_t start = rbase < addr ? addr : rbase;
        const uint64_t len = rend - start;
        if (total + len > kMaxBytes) return false;
        Region r;
        r.addr = uint32_t(start);
        r.copy.assign(base + start, base + start + len);
        regions_.push_back(std::move(r));
        total += len;
      }
      if (rend <= addr) break;
      addr = rend;
    }
    snapshot_bytes_ = total;
    return !regions_.empty();
  }

  // Compares current guest memory with the stored copy, records changed words under bit `pass`
  // (0 = noise interval) and refreshes the copy. Returns the number of changed words.
  uint64_t DiffAndUpdate(const uint8_t* base, int pass) {
    uint64_t changed = 0;
    for (auto& r : regions_) {
      const uint8_t* cur = base + r.addr;
      uint8_t* old = r.copy.data();
      const size_t len = r.copy.size();
      // Skip a region another thread decommitted or re-protected since the copy.
      MEMORY_BASIC_INFORMATION mbi{};
      if (VirtualQuery(cur, &mbi, sizeof(mbi)) != sizeof(mbi) || mbi.State != MEM_COMMIT ||
          (mbi.Protect & PAGE_GUARD) || (mbi.Protect & 0xFF) == PAGE_NOACCESS ||
          static_cast<const uint8_t*>(mbi.BaseAddress) + mbi.RegionSize < cur + len) {
        continue;
      }
      for (size_t off = 0; off + 64 <= len; off += 64) {
        if (std::memcmp(cur + off, old + off, 64) == 0) continue;
        for (size_t w = off; w < off + 64; w += 4) {
          uint32_t a, b;
          std::memcpy(&a, old + w, 4);
          std::memcpy(&b, cur + w, 4);
          if (a == b) continue;
          ++changed;
          const uint32_t ga = r.addr + uint32_t(w);
          auto it = words_.find(ga);
          if (it == words_.end()) {
            if (words_.size() >= kMaxWords) { ++dropped_; continue; }
            it = words_.emplace(ga, WordRec{Swap32(a), 0, 0, 0}).first;
          }
          it->second.last = Swap32(b);
          it->second.pass_mask |= uint8_t(1u << pass);
          if (it->second.changes < 255) ++it->second.changes;
        }
        std::memcpy(old + off, cur + off, 64);
      }
    }
    return changed;
  }

  void Report(const char* level) {
    // Render-rate words: changed in every render-only pass of the tick and never in the noise interval.
    const uint8_t all_passes = uint8_t(((1u << (passes_ + 1)) - 1u) & ~1u);
    struct Line { uint32_t addr; uint32_t every; uint32_t some; uint32_t first; uint32_t last; uint32_t word; };
    std::vector<Line> lines;
    std::unordered_map<uint32_t, size_t> line_index;
    uint64_t every = 0, some = 0, noisy = 0;
    for (const auto& [a, rec] : words_) {
      if (rec.pass_mask & 1u) { ++noisy; continue; }
      const bool all = passes_ >= 2 && (rec.pass_mask & all_passes) == all_passes;
      if (all) ++every; else ++some;
      const uint32_t la = a & ~63u;
      auto li = line_index.find(la);
      if (li == line_index.end()) {
        if (lines.size() >= 65536) continue;
        li = line_index.emplace(la, lines.size()).first;
        lines.push_back({la, 0, 0, rec.first, rec.last, a});
      }
      Line* it = &lines[li->second];
      if (all) {
        if (it->every == 0) { it->first = rec.first; it->last = rec.last; it->word = a; }
        ++it->every;
      } else {
        ++it->some;
      }
    }
    std::sort(lines.begin(), lines.end(), [](const Line& x, const Line& y) {
      return x.every != y.every ? x.every > y.every : x.addr < y.addr;
    });
    REXLOG_INFO("G6P197 census sample={} level={} passes={} snapshot_mb={:.1f} pass_words={},{},{},{} "
                "noise_words={} every_pass_words={} some_pass_words={} noise_excluded={} lines={} dropped={}",
                samples_, level ? level : "", passes_, double(snapshot_bytes_) / 1048576.0, pass_words_[0],
                pass_words_[1], pass_words_[2], pass_words_[3], noise_words_, every, some, noisy, lines.size(),
                dropped_);
    // Value classes of the every-pass words: small monotonic counters (render epochs), pointers (per-frame
    // allocation cursors), finite floats (candidate render-rate visual state) and other.
    uint64_t n_counter = 0, n_pointer = 0, n_float = 0, n_other = 0;
    struct FloatWord { uint32_t addr; uint32_t first; uint32_t last; };
    std::vector<FloatWord> floats, others;
    for (const auto& [a, rec] : words_) {
      if (rec.pass_mask & 1u) continue;
      if (!(passes_ >= 2 && (rec.pass_mask & all_passes) == all_passes)) continue;
      const uint32_t f = rec.first, t = rec.last;
      const auto is_ptr = [](uint32_t v) { return v >= 0x40000000u && v != 0xFFFFFFFFu; };
      const auto is_flt = [](uint32_t v) {
        const uint32_t e = (v >> 23) & 0xFFu;
        return v == 0u || (e >= 100u && e <= 160u);
      };
      if (f < 0x01000000u && t < 0x01000000u && t > f && t - f < 0x10000u) {
        ++n_counter;
      } else if (is_ptr(f) && is_ptr(t) && ((f ^ t) >> 24) == 0 && (f & 3u) == 0 && (t & 3u) == 0) {
        ++n_pointer;
      } else if (is_flt(f) && is_flt(t)) {
        ++n_float;
        if (floats.size() < 4096) floats.push_back({a, f, t});
      } else {
        ++n_other;
        if (others.size() < 4096) others.push_back({a, f, t});
      }
    }
    REXLOG_INFO("G6P197 census classes sample={} counter={} pointer={} float={} other={}", samples_, n_counter,
                n_pointer, n_float, n_other);
    const auto f32 = [](uint32_t v) { float x; std::memcpy(&x, &v, 4); return x; };
    std::sort(floats.begin(), floats.end(), [](const FloatWord& x, const FloatWord& y) { return x.addr < y.addr; });
    std::sort(others.begin(), others.end(), [](const FloatWord& x, const FloatWord& y) { return x.addr < y.addr; });
    int shown = 0;
    for (const auto& w : floats) {
      if (shown++ >= 48) break;
      REXLOG_INFO("G6P197 census float sample={} word={:08X} first={:08X} last={:08X} f={:.6g}->{:.6g}", samples_,
                  w.addr, w.first, w.last, f32(w.first), f32(w.last));
    }
    shown = 0;
    for (const auto& w : others) {
      if (shown++ >= 16) break;
      REXLOG_INFO("G6P197 census other sample={} word={:08X} first={:08X} last={:08X}", samples_, w.addr, w.first,
                  w.last);
    }
    shown = 0;
    for (const auto& l : lines) {
      if (shown >= 24 || l.every == 0) break;
      REXLOG_INFO("G6P197 census line sample={} addr={:08X} every={} some={} word={:08X} first={:08X} last={:08X}",
                  samples_, l.addr, l.every, l.some, l.word, l.first, l.last);
      ++shown;
    }
  }

  std::vector<Region> regions_;
  std::unordered_map<uint32_t, WordRec> words_;
  uint64_t pass_words_[kMaxPasses] = {};
  uint64_t noise_words_ = 0;
  uint64_t snapshot_bytes_ = 0;
  uint64_t dropped_ = 0;
  uint64_t next_sim_ = 0;
  int samples_ = 0;
  int passes_ = 0;
  int stage_ = 0;
  int watch_tail_ = 0;
  bool watch_armed_ = false;
};
#else
// G6-P206 (D-433): G6-P197 research write-census is Windows-only; no-op stub on POSIX.
class RenderWriteCensus {
 public:
  bool Done() const { return true; }
  void MaybeArm(uint64_t) {}
  double OnFrameStart(const uint8_t*, bool, const char*) { return 0.0; }
};
#endif

inline uint64_t CurrentThreadIdHost() {
#if defined(_WIN32)
  return static_cast<uint64_t>(GetCurrentThreadId());
#else
  return static_cast<uint64_t>(pthread_self());
#endif
}

class DecoupledController {
 public:
  DecoupledController() {
    prev_list_.reserve(1024);
    curr_list_.reserve(1024);
    restore_list_.reserve(1024);
    stamp_restore_list_.reserve(1024);
    visited_hash_.assign(8192, 0u);
    const NativeFpsTarget tgt = GetNativeFpsTarget();
    sched_.ConfigureX2(tgt.target_x2, tgt.unlimited);
#if defined(_WIN32)
    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    qpc_freq_ = f.QuadPart > 0 ? double(f.QuadPart) : 10000000.0;
#endif
  }

  void RestoreSavedDt(uint8_t* base) {
    if (!dt_saved_ || !base) return;
    if (clock_saved_ && pages_.Writable(base, kSimDtFloatAddr, 4)) StoreBE32(base, kSimDtFloatAddr, saved_dt_f_);
    clock_saved_ = false;
    if (pages_.Writable(base, kSimDtMsRawAddr, 4)) StoreBE32(base, kSimDtMsRawAddr, saved_dt_ms_raw_);
    if (pages_.Writable(base, kSimStepMsAddr, 4)) StoreBE32(base, kSimStepMsAddr, saved_step_ms_);
    dt_saved_ = false;
  }

  double NowUs() const {
#if defined(_WIN32)
    LARGE_INTEGER now_li;
    QueryPerformanceCounter(&now_li);
    // census_debt_us_ is non-zero only under the opt-in G6-P197 write census.
    return double(now_li.QuadPart) * 1000000.0 / qpc_freq_ - census_debt_us_;
#else
    timespec ts{};
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return double(ts.tv_sec) * 1000000.0 + double(ts.tv_nsec) * 0.001 - census_debt_us_;
#endif
  }

  // G6-P197 (D-419): sub_826BA5C0 (CRT rand) probe; r3 = per-thread data, seed at +20. Only the
  // main guest thread (the one running the main-loop hooks) is recorded.
  void OnRandCall(uint32_t ptd) {
    if (ptd == 0 || main_tid_ == 0 || CurrentThreadIdHost() != main_tid_) return;
    rand_seed_addr_ = ptd + 20u;
  }

  // G6-P221 (D-450): called first in every frame, in every mode. Puts back what a render-only pass may still hold, gives
  // the simulation its own camera, then starts the new mode without history: its first frame simulates.
  void AdoptAtFrameStart(uint8_t* base) {
    Latched& in_force = InForce();
    const uint32_t epoch = r3hd_live::PresentEpoch();
    if (epoch == in_force.epoch || !base) return;
    in_force.epoch = epoch;
    RestoreSavedDt(base);
    RestoreRandAfterReplay(base);
    if (has_post_sim_cam_ && pages_.Writable(base, saved_cam_mg_addr_, sizeof(R3Matrix))) {
      std::memcpy(base + saved_cam_mg_addr_, post_even_cam_mg_.raw, sizeof(R3Matrix));
    }
    prev_list_.clear();
    curr_list_.clear();
    restore_list_.clear();
    stamp_restore_list_.clear();
    cam_saved_ = has_post_sim_cam_ = can_interp_this_frame_ = false;
    rand_pre_valid_ = rand_post_valid_ = false;
    in_force.target = ResolveNativeFpsTarget();
    const Mode mode = ResolveMode(in_force.target);
    in_force.mode.store(mode, std::memory_order_relaxed);
    sched_.ConfigureX2(in_force.target.target_x2, in_force.target.unlimited);
    last_log_clamps_ = last_log_reanchors_ = 0;
    last_log_render_ = render_frames_;
    last_log_sim_ = sim_frames_;
    last_log_interp_ = interp_frames_;
    log_window_start_us_ = 0.0;
    REXLOG_INFO("R3HD live native mode={} target_x2={} unlimited={} epoch={}", int(mode), in_force.target.target_x2,
                in_force.target.unlimited ? 1 : 0, epoch);
  }

  bool OnSimGate(uint8_t* base) {
    if (!base) return false;
    main_tid_ = CurrentThreadIdHost();
    RestoreSavedDt(base);  // Safety fallback if a prior render-only frame took an early exit
    RestoreRandAfterReplay(base);
    const double now_us = NowUs();
    const bool render_only = sched_.BeginFrame(now_us);
    if (IsWriteCensusEnabled() && !census_.Done()) {
      census_debt_us_ += census_.OnFrameStart(base, render_only, last_level_);
    }
    if (render_only) {
      return true;  // Render-only frame: skip sub_8210FA88 simulation
    }

    // Simulation frame: restore exact post-render guest camera before sub_8210FA88 runs.
    if (has_post_sim_cam_ && pages_.Writable(base, saved_cam_mg_addr_, sizeof(R3Matrix))) {
      std::memcpy(base + saved_cam_mg_addr_, post_even_cam_mg_.raw, sizeof(R3Matrix));
    }
    ++sim_frames_;
    if (log_window_start_us_ <= 0.0) log_window_start_us_ = now_us;

    char lvl[32] = {};
    if (pages_.Readable(base, kLevelNameAddr, 31)) {
      std::memcpy(lvl, base + kLevelNameAddr, 31);
      lvl[31] = '\0';
    }
    if (std::strcmp(lvl, last_level_) != 0) {
      pages_.Clear();
      prev_list_.clear();
      curr_list_.clear();
      stamp_restore_list_.clear();
      cam_saved_ = false;
      has_post_sim_cam_ = false;
      rand_pre_valid_ = false;
      rand_post_valid_ = false;
      std::strncpy(last_level_, lvl, sizeof(last_level_) - 1);
      last_level_[sizeof(last_level_) - 1] = '\0';
      can_interp_this_frame_ = false;
      return false;
    }

    const uint32_t pause = pages_.Readable(base, kPauseWordAddr, 4) ? LoadBE32(base, kPauseWordAddr) : 1;
    const uint32_t world = pages_.Readable(base, kWorldWordAddr, 4) ? LoadBE32(base, kWorldWordAddr) : 0;
    const bool gameplay = (pause == 0 && world >= 1 && world <= 9 && lvl[0] != '\0' &&
                           std::strcmp(lvl, "menumap") != 0 && std::strcmp(lvl, "staff") != 0 &&
                           std::strcmp(lvl, "endgame") != 0);
    if (GetMode() == Mode::kDecoupledNoInterp || !gameplay) {
      prev_list_.clear();
      curr_list_.clear();
      stamp_restore_list_.clear();
      can_interp_this_frame_ = false;
      return false;
    }

    can_interp_this_frame_ = true;
    if (IsWriteCensusEnabled()) census_.MaybeArm(sim_frames_);
    return false;
  }

  bool OnTimerGate(uint8_t* base) {
    if (!sched_.IsRenderOnly()) return false;
    if (base && !dt_saved_) {
      // G6-P197 (D-418): +0x6C is the absolute gameplay clock in integer ms (sub_8218A100 converts it
      // to seconds; sub_8210D760 rewinds it after a pause), not a delta. Render-only passes keep it at
      // the current simulation time so self-updating consumers (now - last, then last = now) see zero
      // elapsed time. Zeroing it made sub_82200200 / sub_821FFDF0 and sub_82231A60 clamp a negative
      // step to a full 1/60 s (or a wrapped unsigned step) on every render-only pass.
      // R3HD_EXP_NATIVE_ZERO_CLOCK=1 restores the G6-P191 zeroing for A/B diagnostics only.
      if (IsLegacyClockZero() && pages_.Writable(base, kSimDtFloatAddr, 4)) {
        saved_dt_f_ = LoadBE32(base, kSimDtFloatAddr);
        StoreBE32(base, kSimDtFloatAddr, 0);
        clock_saved_ = true;
      }
      if (pages_.Writable(base, kSimDtMsRawAddr, 4)) {
        saved_dt_ms_raw_ = LoadBE32(base, kSimDtMsRawAddr);
        StoreBE32(base, kSimDtMsRawAddr, 0);
      }
      if (pages_.Writable(base, kSimStepMsAddr, 4)) {
        saved_step_ms_ = LoadBE32(base, kSimStepMsAddr);
        StoreBE32(base, kSimStepMsAddr, 0);
      }
      dt_saved_ = true;
    }
    return true;
  }

  void OnPreRender(uint8_t* base) {
    ++render_frames_;
    if (!base) return;
    phase_pre_us_ = NowUs();

    // G6-P197 (D-419): CRT rand() stream. The simulation frame records the seed before its render;
    // each render-only pass restarts from that seed so it draws the same random values as the
    // simulation frame's render (original 60 Hz per-draw randomness), and OnPostGpuGate restores the
    // seed the pass found, so the render-only window draws nothing from the shared stream and
    // gameplay consumes exactly the original per-tick sequence.
    if (IsRandReplayEnabled() && rand_seed_addr_ && pages_.Writable(base, rand_seed_addr_, 4)) {
      if (!sched_.IsRenderOnly()) {
        rand_pre_ = LoadBE32(base, rand_seed_addr_);
        rand_pre_valid_ = true;
        rand_post_valid_ = false;
      } else if (rand_pre_valid_ && rand_post_valid_) {
        rand_resume_ = LoadBE32(base, rand_seed_addr_);
        StoreBE32(base, rand_seed_addr_, rand_pre_);
        rand_replayed_ = true;
        ++rand_replays_;
      }
    }

    if (!sched_.IsRenderOnly()) {
      // Simulation frame: snapshot true post-sim active camera global matrix (+0x24)
      // BEFORE sub_8210DF38 -> sub_82286AD0 -> sub_822F74B0 can overwrite it.
      cam_saved_ = false;
      const uint32_t cam_so = GetActiveCameraSO(base);
      if (cam_so && pages_.Readable(base, cam_so, 0x28)) {
        const uint32_t cam_mg = LoadBE32(base, cam_so + 0x24);
        if (cam_mg >= 0x10000u && cam_mg < 0x80000000u && (cam_mg & 3u) == 0 &&
            pages_.Writable(base, cam_mg, sizeof(R3Matrix))) {
          saved_cam_mg_addr_ = cam_mg;
          std::memcpy(saved_cam_mg_.raw, base + cam_mg, sizeof(R3Matrix));
          cam_saved_ = true;
        }
      }
      if (can_interp_this_frame_) {
        if (!curr_list_.empty()) {
          prev_list_.swap(curr_list_);
        }
        CollectMatrices(base, curr_list_);
      } else {
        prev_list_.clear();
        curr_list_.clear();
        stamp_restore_list_.clear();
      }
    } else {
      // Render-only frame: restore exact post-sim S(E) camera before interpolation.
      if (cam_saved_ && pages_.Writable(base, saved_cam_mg_addr_, sizeof(R3Matrix))) {
        std::memcpy(base + saved_cam_mg_addr_, saved_cam_mg_.raw, sizeof(R3Matrix));
      }
    }

    restore_list_.clear();
    if (!can_interp_this_frame_ || prev_list_.empty() || curr_list_.empty()) {
      return;
    }

    const float alpha = sched_.Alpha(GetOverrideAlpha());
    if (alpha >= 0.999f) {
      return;  // Guest memory already holds exact curr_list_ (S(E))
    }

    uint32_t moved = 0;
    uint32_t cuts = 0;
    float max_dt = 0.0f;

    // Linear two-pointer merge over immutable epoch endpoints: prev_list_ (S(E-1)) -> curr_list_ (S(E)).
    // Never interpolates previously interpolated state; works for arbitrary alpha in [0, 1].
    size_t ip = 0, ic = 0;
    while (ip < prev_list_.size() && ic < curr_list_.size()) {
      const uint32_t ap = prev_list_[ip].addr;
      const uint32_t ac = curr_list_[ic].addr;
      if (ap < ac) {
        ++ip;
      } else if (ac < ap) {
        ++ic;
      } else {
        R3Matrix mid{};
        float td = 0.0f;
        bool cut = false;
        if (prev_list_[ip].skeleton != curr_list_[ic].skeleton) {
          // The title gives the bones of an actor other parents and other jobs when some animations begin and end (21 of
          // Rayman's 26 at his idle ones). A blend of the two local matrices then belongs to neither pose: he stood up to
          // 2.3 units too high for one step. The bones keep the pose of the new step, as at 60 FPS.
          ++cuts;
        } else if (InterpolateTransform(prev_list_[ip].mat, curr_list_[ic].mat, alpha, mid, td, cut)) {
          std::memcpy(base + ac, mid.raw, sizeof(R3Matrix));
          restore_list_.push_back(curr_list_[ic]);
          ++moved;
          if (td > max_dt) max_dt = td;
        } else if (cut) {
          ++cuts;
        }
        ++ip;
        ++ic;
      }
    }
    if (moved > 0 && sched_.IsRenderOnly()) {
      ++interp_frames_;
      window_actors_interp_ += moved;
      window_cuts_ += cuts;
      if (max_dt > window_max_t_delta_) window_max_t_delta_ = max_dt;
    }
  }

  void OnPostRender(uint8_t* base) {
    const double now_us = NowUs();
    const double phase_us = now_us - phase_pre_us_;
    if (phase_us > 100.0 && phase_us < 50000.0) {
      phase_us_ema_ = (phase_us_ema_ <= 0.0) ? phase_us : (phase_us_ema_ * 0.85 + phase_us * 0.15);
    }

    if (!sched_.IsRenderOnly() && base && cam_saved_ &&
        pages_.Writable(base, saved_cam_mg_addr_, sizeof(R3Matrix))) {
      // Save post-sub_822F74B0 camera global matrix for restoration before next sub_8210FA88.
      std::memcpy(post_even_cam_mg_.raw, base + saved_cam_mg_addr_, sizeof(R3Matrix));
      has_post_sim_cam_ = true;
    }

    if (base) {
      for (const auto& e : restore_list_) {
        std::memcpy(base + e.addr, e.mat.raw, sizeof(R3Matrix));
      }
      // Always restore frame_stamp (+0x28) on all m_local-driven SuperObjects (including child bones)
      // so the next render-only frame recomposes exact G(alpha) from restored L(E).
      for (const auto& st : stamp_restore_list_) {
        if (pages_.Writable(base, st.so_addr + 0x28, 4)) {
          StoreBE32(base, st.so_addr + 0x28, st.saved_stamp);
        }
      }
      if (cam_saved_ && pages_.Writable(base, saved_cam_mg_addr_, sizeof(R3Matrix))) {
        std::memcpy(base + saved_cam_mg_addr_, saved_cam_mg_.raw, sizeof(R3Matrix));
      }
    }
    restore_list_.clear();

    // Log once per 60 simulation ticks (~1.0 s wall-clock at any arbitrary or unlimited FPS).
    if (sim_frames_ - last_log_sim_ >= 60) {
      const uint64_t dr = render_frames_ - last_log_render_;
      const uint64_t ds = sim_frames_ - last_log_sim_;
      const uint64_t di = interp_frames_ - last_log_interp_;
      const double win_s = (log_window_start_us_ > 0.0 && now_us > log_window_start_us_)
                               ? ((now_us - log_window_start_us_) / 1000000.0)
                               : 1.0;
      const uint64_t clamps = sched_.sim_late_clamps - last_log_clamps_;
      const uint64_t reanc = sched_.stall_reanchors - last_log_reanchors_;
      REXLOG_INFO("G6P191 native120 mode=decoupled target_fps={} skel={} render={} sim={} "
                  "interp_frames={} sim_hz={:.2f} render_hz={:.2f} actors_interp={} "
                  "max_t_delta={:.4f} cut_snaps={} walk_max_nodes={} walk_max_depth={} "
                  "walk_trunc={} sim_clamps={} reanchors={} phase_ema_us={:.0f} level={} "
                  "phase_realigns={} target_x2={} rand_replays={}",
                  sched_.unlimited ? -1 : sched_.target_fps, IsSkeletalInterpEnabled() ? "on" : "off",
                  dr, ds, di, double(ds) / win_s, double(dr) / win_s, window_actors_interp_,
                  window_max_t_delta_, window_cuts_, window_walk_max_nodes_, window_walk_max_depth_,
                  window_walk_trunc_, clamps, reanc, phase_us_ema_, last_level_,
                  sched_.phase_realigns, sched_.target_x2, rand_replays_ - last_log_rand_replays_);
      last_log_rand_replays_ = rand_replays_;
      last_log_render_ = render_frames_;
      last_log_sim_ = sim_frames_;
      last_log_interp_ = interp_frames_;
      last_log_clamps_ = sched_.sim_late_clamps;
      last_log_reanchors_ = sched_.stall_reanchors;
      log_window_start_us_ = now_us;
      window_actors_interp_ = 0;
      window_cuts_ = 0;
      window_max_t_delta_ = 0.0f;
      window_walk_max_nodes_ = 0;
      window_walk_max_depth_ = 0;
      window_walk_trunc_ = 0;
    }
  }

  bool OnPostGpuGate(uint8_t* base) {
    if (!sched_.IsRenderOnly()) {
      if (rand_pre_valid_ && base && rand_seed_addr_ && pages_.Readable(base, rand_seed_addr_, 4)) {
        rand_post_ = LoadBE32(base, rand_seed_addr_);
        rand_post_valid_ = true;
      }
      return false;
    }
    RestoreRandAfterReplay(base);
    RestoreSavedDt(base);
    return true;
  }

  void RestoreRandAfterReplay(uint8_t* base) {
    if (!rand_replayed_ || !base) return;
    if (pages_.Writable(base, rand_seed_addr_, 4)) StoreBE32(base, rand_seed_addr_, rand_resume_);
    rand_replayed_ = false;
  }

  bool IsOddFrame() const { return sched_.IsRenderOnly(); }
  bool IsRenderOnlyPhase() const { return sched_.IsRenderOnly(); }
  float CurrentAlpha() const { return sched_.Alpha(GetOverrideAlpha()); }
  int TargetFps() const { return sched_.unlimited ? 0 : sched_.target_fps; }
  bool CanInterpThisFrame() const { return can_interp_this_frame_; }

 private:
  uint32_t GetActiveCameraSO(const uint8_t* base) {
    if (!pages_.Readable(base, kViewportTablePtr, 4)) return 0;
    const uint32_t vp0 = LoadBE32(base, kViewportTablePtr);
    if (!vp0 || !pages_.Readable(base, vp0, 4)) return 0;
    return LoadBE32(base, vp0);
  }

  void RecordSOMatrices(const uint8_t* base, uint32_t so, bool is_cam, bool interp_matrix,
                        uint32_t g_stamp, std::vector<MatrixEntry>& out) {
    if (!so || !pages_.Readable(base, so, 0x2C)) return;
    const uint32_t m_local = LoadBE32(base, so + 0x20);
    const uint32_t m_global = LoadBE32(base, so + 0x24);
    const uint32_t so_stamp = LoadBE32(base, so + 0x28);
    auto record = [&](uint32_t m_addr) {
      if (m_addr >= 0x10000u && m_addr < 0x80000000u && (m_addr & 3u) == 0 &&
          pages_.Writable(base, m_addr, sizeof(R3Matrix))) {
        MatrixEntry e{};
        e.addr = m_addr;
        std::memcpy(e.mat.raw, base + m_addr, sizeof(R3Matrix));
        out.push_back(e);
      }
    };
    if (is_cam) {
      // Camera global matrix (+0x24) is uploaded by sub_8211DAA8 before sub_822F74B0 and
      // preserved explicitly via saved_cam_mg_ / post_even_cam_mg_.
      record(m_global);
      return;
    }
    if (so_stamp != g_stamp) {
      // Normal m_local-driven SuperObject: always save frame_stamp (+0x28) for odd-frame
      // recomposition by sub_822F74B0 even when skeletal child-bone interpolation is off,
      // so child bones recompose cleanly against the restored parent root on odd frames.
      if (interp_matrix) record(m_local);
      stamp_restore_list_.push_back({so, so_stamp});
    } else if (interp_matrix) {
      // Pre-stamped by sub_8210FA88 (m_global already holds G(N) and sub_822F74B0 will skip it).
      record(m_global);
    }
  }

  bool VisitedInsert(uint32_t so) {
    // Open-addressed hash set over 8192 slots (mask 8191); returns false if already present.
    uint32_t idx = ((so >> 4) * 2654435761u) & 8191u;
    for (uint32_t probe = 0; probe < 8192u; ++probe) {
      const uint32_t cur = visited_hash_[idx];
      if (cur == so) return false;
      if (cur == 0u) {
        visited_hash_[idx] = so;
        visited_used_.push_back(idx);
        return true;
      }
      idx = (idx + 1u) & 8191u;
    }
    return false;
  }

  void VisitedClear() {
    for (uint32_t idx : visited_used_) visited_hash_[idx] = 0u;
    visited_used_.clear();
  }

  void WalkSO(const uint8_t* base, uint32_t so, uint32_t parent, int depth, int interp_max_depth, uint32_t cam_so,
              uint32_t skip_so, uint32_t g_stamp, std::vector<MatrixEntry>& out) {
    while (so != 0) {
      if (visited_used_.size() >= kMaxWalkNodes) {
        ++window_walk_trunc_;
        break;
      }
      if (!VisitedInsert(so)) break;
      if (depth > window_walk_max_depth_) window_walk_max_depth_ = depth;
      if (!pages_.Readable(base, so, 0x2C)) break;
      if (depth == 0) skeleton_ = 0;
      else skeleton_ += (((so ^ (parent * 2654435761u)) * 2246822519u) >> 7) * 3266489917u;  // in any order
      if (so != skip_so) {
        RecordSOMatrices(base, so, so == cam_so, depth <= interp_max_depth, g_stamp, out);
      }
      const size_t bones = out.size();
      if (depth < kMaxWalkDepth) {
        const uint32_t child = LoadBE32(base, so + 0x08);
        if (child) WalkSO(base, child, so, depth + 1, interp_max_depth, cam_so, skip_so, g_stamp, out);
      } else if (LoadBE32(base, so + 0x08) != 0) {
        ++window_walk_trunc_;
      }
      if (depth == 0)
        for (size_t i = bones; i < out.size(); ++i) out[i].skeleton = skeleton_ | 1u;
      so = LoadBE32(base, so + 0x14);
    }
  }

  void CollectMatrices(const uint8_t* base, std::vector<MatrixEntry>& out) {
    out.clear();
    VisitedClear();
    stamp_restore_list_.clear();
    const Mode m = GetMode();
    // Skeletal Off: interpolate depth 0 only (DynamicWorld Perso actor roots + camera), while
    // still saving child-bone frame_stamps so sub_822F74B0 recomposes exact 60 Hz child poses
    // against restored parent roots on odd frames (zero ghosting/bounce).
    // Skeletal On: interpolate full DynamicWorld bone hierarchy (depth 0..kMaxWalkDepth) in
    // local bone space via SlerpQuat(alpha) BEFORE sub_822F74B0 composition.
    const int interp_max_depth = IsSkeletalInterpEnabled() ? kMaxWalkDepth : 0;
    const uint32_t cam_so = GetActiveCameraSO(base);
    const uint32_t g_stamp =
        pages_.Readable(base, kGlobalFrameStampAddr, 4) ? LoadBE32(base, kGlobalFrameStampAddr) : 0u;
    if (m == Mode::kDecoupledCamOnly) {
      RecordSOMatrices(base, cam_so, true, true, g_stamp, out);
    } else {
      if (pages_.Readable(base, kDynamicWorldPtr, 4)) {
        const uint32_t root = LoadBE32(base, kDynamicWorldPtr);
        if (root && pages_.Readable(base, root, 0x2C)) {
          const uint32_t first_child = LoadBE32(base, root + 0x08);
          if (first_child) {
            WalkSO(base, first_child, root, 0, interp_max_depth, cam_so,
                   (m == Mode::kDecoupledActorOnly) ? cam_so : 0u, g_stamp, out);
          }
        }
      }
      if (m == Mode::kDecoupled && cam_so) {
        RecordSOMatrices(base, cam_so, true, true, g_stamp, out);
      }
    }
    if (visited_used_.size() > window_walk_max_nodes_) {
      window_walk_max_nodes_ = visited_used_.size();
    }
    std::sort(out.begin(), out.end(),
              [](const MatrixEntry& a, const MatrixEntry& b) { return a.addr < b.addr; });
    out.erase(std::unique(out.begin(), out.end(),
                          [](const MatrixEntry& a, const MatrixEntry& b) { return a.addr == b.addr; }),
              out.end());
  }

  PageCache pages_;
  TimeBasedScheduler sched_;
  RenderWriteCensus census_;
  double census_debt_us_ = 0.0;
#if defined(_WIN32)
  double qpc_freq_ = 10000000.0;
#endif
  double phase_pre_us_ = 0.0;
  double log_window_start_us_ = 0.0;
  double phase_us_ema_ = 0.0;
  bool can_interp_this_frame_ = false;
  bool dt_saved_ = false;
  bool clock_saved_ = false;
  uint64_t main_tid_ = 0;
  uint32_t rand_seed_addr_ = 0;
  uint32_t skeleton_ = 0;  // MatrixEntry::skeleton of the actor that WalkSO is in
  uint32_t rand_pre_ = 0;
  uint32_t rand_post_ = 0;
  uint32_t rand_resume_ = 0;  // seed found at render-only PreRender; restored after the pass
  bool rand_pre_valid_ = false;
  bool rand_post_valid_ = false;
  bool rand_replayed_ = false;
  uint64_t rand_replays_ = 0;
  uint64_t last_log_rand_replays_ = 0;
  uint32_t saved_dt_f_ = 0;
  uint32_t saved_dt_ms_raw_ = 16;
  uint32_t saved_step_ms_ = 16;
  bool cam_saved_ = false;
  bool has_post_sim_cam_ = false;
  uint32_t saved_cam_mg_addr_ = 0;
  R3Matrix saved_cam_mg_{};
  R3Matrix post_even_cam_mg_{};
  char last_level_[32] = {};
  std::vector<MatrixEntry> prev_list_;
  std::vector<MatrixEntry> curr_list_;
  std::vector<MatrixEntry> restore_list_;
  std::vector<StampEntry> stamp_restore_list_;
  std::vector<uint32_t> visited_hash_;
  std::vector<uint32_t> visited_used_;

  uint64_t render_frames_ = 0;
  uint64_t sim_frames_ = 0;
  uint64_t interp_frames_ = 0;
  uint64_t last_log_render_ = 0;
  uint64_t last_log_sim_ = 0;
  uint64_t last_log_interp_ = 0;
  uint64_t window_actors_interp_ = 0;
  uint64_t window_cuts_ = 0;
  float window_max_t_delta_ = 0.0f;
  size_t window_walk_max_nodes_ = 0;
  int window_walk_max_depth_ = 0;
  uint64_t window_walk_trunc_ = 0;
  uint64_t last_log_clamps_ = 0;
  uint64_t last_log_reanchors_ = 0;
};

inline DecoupledController& Controller() {
  static DecoupledController c;
  return c;
}

}  // namespace r3hd_native120
