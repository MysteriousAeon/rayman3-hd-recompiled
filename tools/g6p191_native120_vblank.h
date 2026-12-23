// G6-P191 / G6-P193 / G6-P194: Strictly opt-in time-based native high-FPS SDK vblank selector.
// Disabled by default (returns 0.0 -> preserves original 60 Hz guest vblank).
//
// Supported configurations (all mutually exclusive with R3HD_EXP_FRAMEGEN=1):
//   - R3HD_EXP_NATIVE_FPS=60|0|off        -> disabled (original 60 Hz)
//   - R3HD_EXP_NATIVE_FPS=<61..360>       -> arbitrary integer FPS limit in 1 FPS increments
//   - R3HD_EXP_NATIVE_FPS=unlimited|uncapped -> unlocked native rendering (2000 Hz vblank ceiling,
//                                               zero pacer wait; bounded by hardware / V-Sync)
//   - Legacy R3HD_EXP_NATIVE_120=decoupled|decoupled_nointerp|decoupled_camonly|decoupled_actoronly|
//     sim_floor|sim_120 (with R3HD_EXP_NATIVE_FPS unset) -> 120 FPS (exact backwards compatibility)
//   - Unsupported / malformed R3HD_EXP_NATIVE_FPS values (<60 except 0, >360, non-integer) are
//     explicitly rejected (returns 0.0, stays strictly at original 60 Hz).
#pragma once

#include <atomic>
#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <cstring>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <condition_variable>
#include <ctime>
#include <mutex>
#include <sched.h>
#endif

#if defined(__has_include) && __has_include(<rex/g6p196_frame_rate_config.h>)
#include <rex/g6p196_frame_rate_config.h>
#else
#include "g6p196_frame_rate_config.h"
#endif

namespace r3hd_native120 {

inline constexpr int kMinNativeFps = 60;
inline constexpr int kMaxNativeFps = 360;
// Technical guest-vblank signal ceiling for Unlimited mode (0.5 ms); prevents vblank-worker
// busy-spinning while never capping realistic GPU/CPU render throughput.
inline constexpr double kUnlimitedVblankHz = 2000.0;

struct NativeFpsConfig {
  int target_fps = 60;       // 60 = off; 61..360 = capped; 0 when unlimited=true
  uint32_t target_x2 = 120;  // G6-P196: exact rate in half-FPS units (0 when unlimited)
  bool unlimited = false;
  bool active = false;
  bool unsupported = false;
  bool refused_conflict = false;
};

inline bool IsFrameGenEnvActive() {
  const r3hd_live::Value env = r3hd_live::Env("R3HD_EXP_FRAMEGEN");
  const char* fg = env.c_str();
  if (!fg || !fg[0]) return false;
  return std::strcmp(fg, "1") == 0 || std::strcmp(fg, "on") == 0 ||
         std::strcmp(fg, "true") == 0 || std::strcmp(fg, "ON") == 0;
}

// Pure deterministic parser (unit-testable without env vars).
inline NativeFpsConfig ParseNativeFpsString(const char* fps_str) {
  NativeFpsConfig cfg{};
  if (!fps_str || !fps_str[0] || std::strcmp(fps_str, "0") == 0 ||
      std::strcmp(fps_str, "off") == 0 || std::strcmp(fps_str, "OFF") == 0 ||
      std::strcmp(fps_str, "60") == 0) {
    cfg.target_fps = 60;
    cfg.active = false;
    return cfg;
  }
  if (std::strcmp(fps_str, "unlimited") == 0 || std::strcmp(fps_str, "UNLIMITED") == 0 ||
      std::strcmp(fps_str, "uncapped") == 0 || std::strcmp(fps_str, "UNCAPPED") == 0) {
    cfg.target_fps = 0;
    cfg.unlimited = true;
    cfg.active = true;
    return cfg;
  }
  // Strict positive base-10 integer check (rejects "144.5", "-60", "144fps", "abc").
  for (const char* p = fps_str; *p; ++p) {
    if (!std::isdigit(static_cast<unsigned char>(*p))) {
      cfg.unsupported = true;
      return cfg;
    }
  }
  char* end = nullptr;
  const long val = std::strtol(fps_str, &end, 10);
  if (end == fps_str || *end != '\0' || val < kMinNativeFps || val > kMaxNativeFps) {
    cfg.unsupported = true;
    return cfg;
  }
  if (val == 60) {
    cfg.target_fps = 60;
    cfg.active = false;
    return cfg;
  }
  cfg.target_fps = static_cast<int>(val);
  cfg.active = true;
  return cfg;
}

inline NativeFpsConfig ResolveLegacyNativeFpsConfig();

// G6-P196 (D-416): R3HD_EXP_FRAMEGEN_OUTPUT_FPS decides the native source when set (see
// g6p196_frame_rate_config.h); otherwise the unchanged G6-P194 rules apply.
inline NativeFpsConfig ResolveNativeFpsConfig() {
  const r3hd_rate::HybridSelection h = r3hd_rate::SelectHybridOutputFromEnv();
  if (h.kind != r3hd_rate::HybridOutput::kNotRequested) {
    NativeFpsConfig cfg{};
    if (h.Active()) {
      cfg.active = true;
      cfg.target_x2 = h.source_x2;
      cfg.target_fps = int((h.source_x2 + 1u) / 2u);
    } else if (h.kind == r3hd_rate::HybridOutput::kRefused) {
      cfg.unsupported = true;
    } else {
      cfg.refused_conflict = true;  // published 60 -> 120 selected: native vblank stays original
    }
    return cfg;
  }
  NativeFpsConfig cfg = ResolveLegacyNativeFpsConfig();
  cfg.target_x2 = cfg.unlimited ? 0u : uint32_t(cfg.target_fps) * 2u;
  return cfg;
}

inline NativeFpsConfig ResolveLegacyNativeFpsConfig() {
  const r3hd_rate::RateEnv env;
  const char* fps_env = env.fps.c_str();
  const char* mode_env = env.mode.c_str();
  const bool mode_unset = (!mode_env || !mode_env[0] || std::strcmp(mode_env, "0") == 0 ||
                           std::strcmp(mode_env, "off") == 0);
  const bool mode_sim = (!mode_unset && (std::strcmp(mode_env, "sim_floor") == 0 ||
                                         std::strcmp(mode_env, "sim_120") == 0));
  const bool mode_dec = (!mode_unset && (std::strcmp(mode_env, "decoupled") == 0 ||
                                         std::strcmp(mode_env, "decoupled_nointerp") == 0 ||
                                         std::strcmp(mode_env, "decoupled_camonly") == 0 ||
                                         std::strcmp(mode_env, "decoupled_actoronly") == 0));
  NativeFpsConfig cfg{};
  if (!mode_unset && !mode_sim && !mode_dec) {
    cfg.unsupported = true;
    return cfg;
  }
  if (fps_env && fps_env[0]) {
    cfg = ParseNativeFpsString(fps_env);
    if (cfg.unsupported || !cfg.active) return cfg;
    if (mode_sim) {
      cfg.target_fps = 120;
      cfg.unlimited = false;
    }
  } else if (mode_dec || mode_sim) {
    cfg.target_fps = 120;
    cfg.active = true;
  }
  if (cfg.active && IsFrameGenEnvActive()) {
    cfg.active = false;
    cfg.unlimited = false;
    cfg.target_fps = 60;
    cfg.refused_conflict = true;
  }
  return cfg;
}

inline bool IsUnlimitedNativeFps() {
  return ResolveNativeFpsConfig().unlimited;
}

inline double VblankHz(bool* refused_conflict = nullptr) {
  const NativeFpsConfig cfg = ResolveNativeFpsConfig();
  if (cfg.refused_conflict) {
    if (refused_conflict) *refused_conflict = true;
    return 0.0;
  }
  if (!cfg.active) return 0.0;
  return cfg.unlimited ? kUnlimitedVblankHz : double(cfg.target_x2) * 0.5;
}

// G6-P198 (D-420): Unlimited native rendering uses the 2000 Hz guest vblank only as a ceiling
// signal. Its 500 us period is shorter than the pinned worker's 600 us final spin, so the precise
// deadline wait never slept and the "GPU VSync" thread used a whole host core. Unlimited therefore
// waits on the high-resolution timer alone; the pinned interval, catch-up delivery, interrupt,
// counter and register-wait release are unchanged. Capped native modes (RunCappedVblankLoop) and
// the original 60 Hz path keep their spin. R3HD_EXP_NATIVE_UNLIMITED_VBLANK_SPIN=1 restores the
// spin for A/B diagnostics only.
inline bool UnlimitedVblankSleepOnlyFor(const NativeFpsConfig& cfg, const char* spin_env) {
  if (spin_env && std::strcmp(spin_env, "1") == 0) return false;
  return cfg.active && cfg.unlimited && !cfg.refused_conflict;
}

inline bool UnlimitedVblankSleepOnly() {
  static r3hd_live::Presented<bool> on;  // G6-P221 (D-450)
  return on.Get([] {
    return UnlimitedVblankSleepOnlyFor(ResolveNativeFpsConfig(),
                                       std::getenv("R3HD_EXP_NATIVE_UNLIMITED_VBLANK_SPIN"));
  });
}

#if defined(_WIN32)
// One call per pinned-loop iteration: sleeps toward the next deadline on a high-resolution
// waitable timer (at most 4 ms per call, so the exit flag stays live) and never spins.
template <typename QueryTicks>
inline void SleepUntilVblank(uint64_t deadline_ticks, uint64_t tick_frequency, QueryTicks&& query) {
  static thread_local HANDLE timer =
      CreateWaitableTimerExW(nullptr, nullptr, 0x00000002 /* high resolution */, TIMER_ALL_ACCESS);
  const uint64_t now = query();
  if (now >= deadline_ticks || !tick_frequency) return;
  const uint64_t remaining_us = (deadline_ticks - now) * 1000000ull / tick_frequency;
  const uint64_t sleep_us = (std::min)(remaining_us, uint64_t(4000));
  if (timer && sleep_us > 0) {
    LARGE_INTEGER due;
    due.QuadPart = -int64_t(sleep_us) * 10;
    SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE);
    WaitForSingleObject(timer, 10);
  } else {
    ::Sleep(sleep_us > 0 ? 1 : 0);
  }
}
#else
// G6-P206 (D-433): POSIX counterpart of SleepUntilVblank (CLOCK_MONOTONIC sleep, at most 4 ms per call, no spin).
template <typename QueryTicks>
inline void SleepUntilVblank(uint64_t deadline_ticks, uint64_t tick_frequency, QueryTicks&& query) {
  const uint64_t now = query();
  if (now >= deadline_ticks || !tick_frequency) return;
  const uint64_t remaining_us = (deadline_ticks - now) * 1000000ull / tick_frequency;
  const uint64_t sleep_us = (std::min)(remaining_us, uint64_t(4000));
  if (sleep_us > 0) {
    timespec ts{time_t(sleep_us / 1000000ull), long((sleep_us % 1000000ull) * 1000ull)};
    while (clock_nanosleep(CLOCK_MONOTONIC, 0, &ts, &ts) == EINTR) {
    }
  }
}
#endif

// ---------------------------------------------------------------------------------------------
// G6-P196 (D-416): exact rational vblank grid with late-slot pull-in for capped native modes.
//
// The title releases one swap per frame from a command-processor WAIT_REG_MEM that the guest
// vblank interrupt satisfies. On a fixed N Hz grid, a frame whose command processing finishes
// just after a vblank (host GPU fence back-pressure) waits for the following vblank: a 1.06x
// period frame costs 2x. The G6-P195 1440p Native240 trace showed 28..30 such 8.3 ms swaps per
// second while the GPU sustained ~4.4 ms frames, which RTSS draws as regular downward FPS spikes.
//
// Pull-in rule: if at least one vblank fired after the command processor's previous wait was
// released (the slot was missed), the next wait receives an immediate vblank and the grid
// re-anchors there. Consecutive released swaps therefore stay >= one period apart; a sustained
// stream never misses a slot and is untouched; Unlimited (2000 Hz) and the original 60 Hz path
// never pull in. Deadlines are base + k * 2 * freq / rate_x2 (exact, no per-frame truncation).
struct VblankGrid {
  uint64_t freq = 0;
  uint32_t rate_x2 = 0;
  uint64_t base = 0;
  uint64_t k = 1;

  void Configure(uint64_t tick_frequency, uint32_t x2, uint64_t now) {
    freq = tick_frequency;
    rate_x2 = x2 ? x2 : 120u;
    base = now;
    k = 1;
  }
  uint64_t Deadline() const {
    // 2 * freq * k / x2 without overflow for any realistic k (freq <= 2^32, k <= 2^30).
    const uint64_t num = 2ull * freq;
    return base + (num / rate_x2) * k + ((num % rate_x2) * k) / rate_x2;
  }
  void Advance() { ++k; }
  void Reanchor(uint64_t now) {
    base = now;
    k = 1;
  }
  uint64_t PeriodTicks() const { return (2ull * freq) / rate_x2; }
};

// Shared between the guest vblank worker and the command-processor thread.
struct PullInState {
  std::atomic<uint64_t> fire_seq{0};         // vblanks delivered (worker)
  std::atomic<uint64_t> released_at_seq{0};  // fire_seq observed when the CP's last wait ended
  std::atomic<uint64_t> request_seq{0};      // fire_seq for which the CP asked for a pull-in
  std::atomic<uint32_t> cp_waiting{0};
  std::atomic<uint64_t> pulls{0};
  std::atomic<uint64_t> requests{0};

  // CP thread, at the start of a blocking WAIT_REG_MEM. Returns true when a pull-in is requested.
  bool OnWaitBegin() {
    cp_waiting.store(1, std::memory_order_seq_cst);
    const uint64_t f = fire_seq.load(std::memory_order_seq_cst);
    if (f > released_at_seq.load(std::memory_order_relaxed)) {
      request_seq.store(f, std::memory_order_seq_cst);
      requests.fetch_add(1, std::memory_order_relaxed);
      return true;
    }
    return false;
  }
  // CP thread, when the wait has ended.
  void OnWaitEnd() {
    released_at_seq.store(fire_seq.load(std::memory_order_seq_cst), std::memory_order_relaxed);
    cp_waiting.store(0, std::memory_order_seq_cst);
  }
  // Worker: called immediately before delivering a vblank.
  void OnFire() { fire_seq.fetch_add(1, std::memory_order_seq_cst); }
  // Worker: a request is valid only while the CP still waits and no vblank was delivered since.
  bool TakeValidRequest() {
    const uint64_t r = request_seq.exchange(0, std::memory_order_seq_cst);
    return r != 0 && r == fire_seq.load(std::memory_order_seq_cst) &&
           cp_waiting.load(std::memory_order_seq_cst) != 0;
  }
};

inline PullInState& PullIn() {
  static PullInState s;
  return s;
}

// Capped native modes only (includes the hybrid frame-generation source).
inline bool PullInEnabled() {
  static r3hd_live::Presented<bool> on;  // G6-P221 (D-450)
  return on.Get([] {
    const char* e = std::getenv("R3HD_EXP_NATIVE_VBLANK_PULLIN");
    if (e && (std::strcmp(e, "0") == 0 || std::strcmp(e, "off") == 0)) return false;
    const NativeFpsConfig cfg = ResolveNativeFpsConfig();
    return cfg.active && !cfg.unlimited && !cfg.refused_conflict;
  });
}

inline uint32_t VblankRateX2() {
  const NativeFpsConfig cfg = ResolveNativeFpsConfig();
  return (cfg.active && !cfg.unlimited && !cfg.refused_conflict) ? cfg.target_x2 : 0u;
}

#if defined(_WIN32)
inline HANDLE PullInEvent() {
  static const HANDLE ev = CreateEventW(nullptr, FALSE, FALSE, nullptr);
  return ev;
}
#else
// G6-P206 (D-433): POSIX pull-in wakeup for capped native high-FPS vblank worker.
struct PosixPullInEvent {
  std::mutex mu;
  std::condition_variable cv;
  bool signaled = false;

  void Signal() {
    {
      std::lock_guard<std::mutex> lock(mu);
      signaled = true;
    }
    cv.notify_one();
  }

  void WaitUs(uint64_t sleep_us) {
    std::unique_lock<std::mutex> lock(mu);
    cv.wait_for(lock, std::chrono::microseconds(sleep_us), [&] { return signaled; });
    signaled = false;
  }
};

inline PosixPullInEvent& PullInEventPosix() {
  static PosixPullInEvent ev;
  return ev;
}
#endif

// CP hooks (no-ops unless PullInEnabled()).
inline void CpWaitBegin() {
  if (!PullInEnabled()) return;
  if (PullIn().OnWaitBegin()) {
#if defined(_WIN32)
    SetEvent(PullInEvent());
#else
    PullInEventPosix().Signal();
#endif
  }
}
inline void CpWaitEnd() {
  // A wait that began before a live change ends here too, so the waiting mark never outlives its mode.
  if (!PullInEnabled() && !PullIn().cp_waiting.load(std::memory_order_relaxed)) return;
  PullIn().OnWaitEnd();
}

#if defined(_WIN32)
// Guest vblank worker body for capped native modes (Windows, M16 precise deadline mode). Same
// delivery as the pinned worker (counter, interrupt, CP register-wait release) on an exact
// rational grid, plus the pull-in rule above. vsync cvar Off keeps the pinned 1 ms cadence.
template <typename Running, typename Fire, typename Late, typename Query, typename VsyncOn>
inline void RunCappedVblankLoop(Running&& running, Fire&& fire, Late&& late, Query&& query,
                                VsyncOn&& vsync_on, uint64_t freq, uint32_t rate_x2,
                                uint64_t spin_us) {
  VblankGrid grid;
  grid.Configure(freq, rate_x2, query());
  const bool pull = PullInEnabled();
  HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, 0x00000002 /* high resolution */,
                                        TIMER_ALL_ACCESS);
  HANDLE ev = PullInEvent();
  PullInState& st = PullIn();
  uint64_t fires = 0, pulls = 0, last_requests = 0, catchups = 0, windows = 0;
  auto deliver = [&]() {
    st.OnFire();
    fire();
    ++fires;
#if defined(REXLOG_INFO)
    if (fires % 1200 == 0) {
      const uint64_t req = st.requests.load(std::memory_order_relaxed);
      REXLOG_INFO("G6P196 native_vblank window={} fires=1200 pulls={} requests={} catchups={} "
                  "rate_x2={} pullin={}",
                  ++windows, pulls, req - last_requests, catchups, rate_x2, pull ? 1 : 0);
      pulls = 0;
      catchups = 0;
      last_requests = req;
    }
#endif
  };
  while (running()) {
    if (!vsync_on()) {
      deliver();
      ::Sleep(1);
      grid.Reanchor(query());
      continue;
    }
    uint64_t now = query();
    const uint64_t due = grid.Deadline();
    if (now >= due) {
      // Pinned semantics: deliver every elapsed vblank. A stall longer than 8 periods re-anchors
      // instead of bursting (loading / debugger / host suspend).
      if (now - due > 8 * grid.PeriodTicks()) {
        late(now - due);
        deliver();
        grid.Reanchor(now);
        ++catchups;
        continue;
      }
      while (now >= grid.Deadline() && running()) {
        late(now - grid.Deadline());
        deliver();
        grid.Advance();
      }
      continue;
    }
    if (pull && st.TakeValidRequest()) {
      deliver();
      ++pulls;
      st.pulls.fetch_add(1, std::memory_order_relaxed);
      grid.Reanchor(query());
      continue;
    }
    const uint64_t remaining_us = (due - now) * 1000000ull / (freq ? freq : 1);
    if (remaining_us > spin_us) {
      const uint64_t sleep_us = (std::min)(remaining_us - spin_us, uint64_t(4000));
      HANDLE hs[2] = {timer, ev};
      if (timer) {
        LARGE_INTEGER li;
        li.QuadPart = -int64_t(sleep_us) * 10;
        SetWaitableTimer(timer, &li, 0, nullptr, nullptr, FALSE);
        WaitForMultipleObjects(pull ? 2 : 1, hs, FALSE, 10);
      } else if (pull) {
        WaitForSingleObject(ev, 1);
      } else {
        ::Sleep(1);
      }
      continue;
    }
    // Final yield leg to the deadline (bounded by 3 ms of host time); a pull-in request ends it.
    LARGE_INTEGER f, t0, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t0);
    const long long limit = f.QuadPart * 3 / 1000;
    while (now < due) {
      if (pull && st.request_seq.load(std::memory_order_relaxed) != 0) break;
      YieldProcessor();
      QueryPerformanceCounter(&t);
      if (t.QuadPart - t0.QuadPart > limit) break;
      now = query();
    }
  }
  if (timer) CloseHandle(timer);
}
#else
// G6-P206 (D-433): POSIX counterpart of RunCappedVblankLoop (exact rational grid + late-slot pull-in).
template <typename Running, typename Fire, typename Late, typename Query, typename VsyncOn>
inline void RunCappedVblankLoop(Running&& running, Fire&& fire, Late&& late, Query&& query,
                                VsyncOn&& vsync_on, uint64_t freq, uint32_t rate_x2,
                                uint64_t spin_us) {
  VblankGrid grid;
  grid.Configure(freq, rate_x2, query());
  const bool pull = PullInEnabled();
  PullInState& st = PullIn();
  uint64_t fires = 0, pulls = 0, last_requests = 0, catchups = 0, windows = 0;
  auto deliver = [&]() {
    st.OnFire();
    fire();
    ++fires;
#if defined(REXLOG_INFO)
    if (fires % 1200 == 0) {
      const uint64_t req = st.requests.load(std::memory_order_relaxed);
      REXLOG_INFO("G6P196 native_vblank window={} fires=1200 pulls={} requests={} catchups={} "
                  "rate_x2={} pullin={}",
                  ++windows, pulls, req - last_requests, catchups, rate_x2, pull ? 1 : 0);
      pulls = 0;
      catchups = 0;
      last_requests = req;
    }
#endif
  };
  while (running()) {
    if (!vsync_on()) {
      deliver();
      timespec ts{0, 1000000L};
      while (clock_nanosleep(CLOCK_MONOTONIC, 0, &ts, &ts) == EINTR) {
      }
      grid.Reanchor(query());
      continue;
    }
    uint64_t now = query();
    const uint64_t due = grid.Deadline();
    if (now >= due) {
      if (now - due > 8 * grid.PeriodTicks()) {
        late(now - due);
        deliver();
        grid.Reanchor(now);
        ++catchups;
        continue;
      }
      while (now >= grid.Deadline() && running()) {
        late(now - grid.Deadline());
        deliver();
        grid.Advance();
      }
      continue;
    }
    if (pull && st.TakeValidRequest()) {
      deliver();
      ++pulls;
      st.pulls.fetch_add(1, std::memory_order_relaxed);
      grid.Reanchor(query());
      continue;
    }
    const uint64_t remaining_us = (due - now) * 1000000ull / (freq ? freq : 1);
    if (remaining_us > spin_us) {
      const uint64_t sleep_us = (std::min)(remaining_us - spin_us, uint64_t(4000));
      if (pull) {
        PullInEventPosix().WaitUs(sleep_us);
      } else {
        timespec ts{time_t(sleep_us / 1000000ull), long((sleep_us % 1000000ull) * 1000ull)};
        while (clock_nanosleep(CLOCK_MONOTONIC, 0, &ts, &ts) == EINTR) {
        }
      }
      continue;
    }
    timespec t0{}, t{};
    clock_gettime(CLOCK_MONOTONIC, &t0);
    while (now < due) {
      if (pull && st.request_seq.load(std::memory_order_relaxed) != 0) break;
#if defined(__x86_64__) || defined(__i386__)
      __builtin_ia32_pause();
#else
      sched_yield();
#endif
      clock_gettime(CLOCK_MONOTONIC, &t);
      if ((t.tv_sec - t0.tv_sec) * 1000000000ll + (t.tv_nsec - t0.tv_nsec) > 3000000ll) break;
      now = query();
    }
  }
}
#endif

}  // namespace r3hd_native120
