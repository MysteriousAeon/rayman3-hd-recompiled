// G6-P191 / G6-P193 / G6-P194: Strictly opt-in generalized Present-boundary deadline pacer
// for arbitrary integer Native FPS (61..360) and Unlimited mode.
// Inert in 60 Hz, FrameGen, V-Sync On, and Unlimited modes (Unlimited inserts zero wait).
// Preserves exact 120 Hz behavior (600 us headroom / 600 us spin) while scaling admission bounds
// and default headroom/spin smoothly for any arbitrary FPS target in 61..360.
// Automatically bypasses on 30 FPS Bink cinematics, loading screens, pauses, or late frames.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <cerrno>
#include <ctime>
#include <sched.h>
#endif

#ifndef REX_LOGGING_H_STUB
#include <rex/logging.h>
#include <rex/g6p191_native120_vblank.h>
#endif

namespace r3hd_native120 {

struct PaceDecision {
  int64_t wait_us = 0;       // 0 = present immediately
  int64_t slack_us = 0;      // deadline - arrival (negative if late)
  bool locked = false;
  bool late = false;
  bool bypassed = false;
};

// Pure deterministic state machine (unit-testable without OS timers).
struct PacerState {
  static constexpr int kLockStreak = 4;
  static constexpr int kMaxConsecutiveLate = 4;
  static constexpr double kMaxPllNudgeUs = 5.0;

  bool has_prev = false;
  double prev_arrival_us = 0.0;
  int good_streak = 0;
  int consecutive_late = 0;
  double lock_base_us = 0.0;
  double lock_max_offset_us = 0.0;
  bool locked = false;
  double next_deadline_us = 0.0;
  double slack_ema_us = 600.0;

  void Reset(double init_headroom = 600.0) {
    has_prev = false;
    prev_arrival_us = 0.0;
    good_streak = 0;
    consecutive_late = 0;
    lock_base_us = 0.0;
    lock_max_offset_us = 0.0;
    locked = false;
    next_deadline_us = 0.0;
    slack_ema_us = init_headroom;
  }

  PaceDecision Plan(double arrival_us, double target_hz, double headroom_us) {
    PaceDecision d{};
    if (target_hz <= 0.0 || headroom_us <= 0.0) {
      d.bypassed = true;
      Reset();
      return d;
    }
    const double period_us = 1000000.0 / target_hz;
    // Continuous period-scaled admission & recovery thresholds (works for any FPS in 61..360):
    // Always < 26 ms max_in_dt so 30 FPS Bink (33.3 ms) always bypasses cleanly.
    const double min_in_dt = (std::min)(4000.0, period_us * 0.45);
    const double max_in_dt = (std::min)(25000.0, (std::max)(10417.0, period_us * 2.4));
    const double max_wait = (std::min)(3000.0, period_us * 0.75);
    const double hard_late = (std::min)(2000.0, period_us * 0.50);
    const double max_lock_off = (std::min)(800.0, period_us * 0.15);
    const double reanchor_extra = (std::min)(1500.0, period_us * 0.30);

    if (!has_prev) {
      has_prev = true;
      prev_arrival_us = arrival_us;
      lock_base_us = arrival_us;
      lock_max_offset_us = 0.0;
      d.bypassed = true;
      return d;
    }
    const double in_dt = arrival_us - prev_arrival_us;
    prev_arrival_us = arrival_us;

    if (in_dt < min_in_dt || in_dt > max_in_dt) {
      good_streak = 0;
      consecutive_late = 0;
      lock_base_us = arrival_us;
      lock_max_offset_us = 0.0;
      locked = false;
      d.bypassed = true;
      return d;
    }

    if (!locked) {
      ++good_streak;
      const double off = arrival_us - (lock_base_us + double(good_streak) * period_us);
      if (off > lock_max_offset_us) lock_max_offset_us = off;
      if (good_streak < kLockStreak) {
        d.bypassed = true;
        return d;
      }
      locked = true;
      const double clamped_off = std::clamp(lock_max_offset_us, 0.0, max_lock_off);
      next_deadline_us = lock_base_us + double(good_streak) * period_us + clamped_off + headroom_us;
      slack_ema_us = headroom_us;
    }

    double slack = next_deadline_us - arrival_us;
    if (slack > headroom_us + reanchor_extra) {
      next_deadline_us = arrival_us + headroom_us;
      slack_ema_us = headroom_us;
      slack = headroom_us;
    }
    d.locked = true;
    d.slack_us = static_cast<int64_t>(std::llround(slack));

    if (slack < 0.0) {
      d.late = true;
      d.wait_us = 0;
      ++consecutive_late;
      if (-slack >= hard_late || consecutive_late >= kMaxConsecutiveLate) {
        next_deadline_us = arrival_us + period_us + headroom_us;
        slack_ema_us = headroom_us;
        consecutive_late = 0;
      } else {
        next_deadline_us += period_us + (std::min)(kMaxPllNudgeUs, -slack * 0.05);
        slack_ema_us = slack_ema_us * 0.90 + slack * 0.10;
      }
      return d;
    }

    consecutive_late = 0;
    const double wait = (std::min)(slack, max_wait);
    d.wait_us = static_cast<int64_t>(std::llround(wait));

    slack_ema_us = slack_ema_us * 0.95 + slack * 0.05;
    const double err = headroom_us - slack_ema_us;
    const double nudge = std::clamp(err * 0.015, -kMaxPllNudgeUs, kMaxPllNudgeUs);
    next_deadline_us += period_us + nudge;
    return d;
  }
};

// Windows high-resolution waitable timers have a practical ~500-750 us wakeup quantum.
// Keep spin margin above the timer quantum and only sleep when remaining time exceeds
// spin_us + kMinTimerSleepUs so steady-state headroom waits (~400..900 us) never
// enter SetWaitableTimer and oversleep past target_qpc.
inline constexpr int64_t kDefaultSpinMarginUs = 1000;
inline constexpr int64_t kMinTimerSleepUs = 500;

inline int64_t ComputeSleepBeforeSpinUs(int64_t rem_us, int64_t spin_us) {
  if (rem_us <= spin_us + kMinTimerSleepUs) return 0;
  return (std::min)(rem_us - spin_us, int64_t(3000));
}

inline int64_t DefaultHeadroomForHz(double hz) {
  if (hz <= 125.0) return 600;  // Exact accepted G6-P191/G6-P192 120 Hz default
  const double period_us = 1000000.0 / hz;
  return std::clamp<int64_t>(static_cast<int64_t>(std::llround(period_us * 0.12)), 400, 600);
}

inline int64_t DefaultSpinForHz(double /*hz*/) {
  return kDefaultSpinMarginUs;
}

#if !defined(REX_LOGGING_H_STUB)

// The override is fixed for the process; the default follows the rate, which a live change can move (G6-P221).
inline int64_t PacerOverrideUs(const char* name) {
  const char* e = std::getenv(name);
  return e && e[0] ? int64_t(std::clamp<long>(std::atol(e), 0, 2000)) : -1;
}
inline int64_t PacerHeadroomUs(double hz) {
  static const int64_t v = PacerOverrideUs("R3HD_NATIVE120_PACE_HEADROOM_US");
  return v < 0 ? DefaultHeadroomForHz(hz) : v;
}

inline int64_t PacerSpinUs(double hz) {
  static const int64_t v = PacerOverrideUs("R3HD_NATIVE120_PACE_SPIN_US");
  return v < 0 ? DefaultSpinForHz(hz) : v;
}

#if defined(_WIN32)
inline void WaitUntilQpc(int64_t target_qpc, int64_t freq, int64_t spin_us) {
  static thread_local HANDLE timer =
      CreateWaitableTimerExW(nullptr, nullptr, 0x00000002 /* high resolution */, TIMER_ALL_ACCESS);
  LARGE_INTEGER now_li;
  QueryPerformanceCounter(&now_li);
  int64_t now = now_li.QuadPart;
  if (now >= target_qpc || freq <= 0) return;

  const int64_t rem_us = (target_qpc - now) * 1000000ll / freq;
  const int64_t sleep_us = ComputeSleepBeforeSpinUs(rem_us, spin_us);
  if (sleep_us > 0) {
    if (timer) {
      LARGE_INTEGER due;
      due.QuadPart = -sleep_us * 10ll;
      SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE);
      WaitForSingleObject(timer, 5);
    } else {
      ::Sleep(1);
    }
    QueryPerformanceCounter(&now_li);
    now = now_li.QuadPart;
  }

  const int64_t cap_qpc = now + (freq * 3ll) / 1000ll;
  while (now < target_qpc && now < cap_qpc) {
    YieldProcessor();
    QueryPerformanceCounter(&now_li);
    now = now_li.QuadPart;
  }
}
#else
// G6-P206 (D-433): POSIX Present-boundary wait using CLOCK_MONOTONIC + clock_nanosleep + pause spin.
inline int64_t MonotonicNowNs() {
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return int64_t(ts.tv_sec) * 1000000000ll + int64_t(ts.tv_nsec);
}

inline void WaitUntilMonotonicNs(int64_t target_ns, int64_t spin_us) {
  int64_t now = MonotonicNowNs();
  if (now >= target_ns) return;
  const int64_t rem_us = (target_ns - now) / 1000ll;
  const int64_t sleep_us = ComputeSleepBeforeSpinUs(rem_us, spin_us);
  if (sleep_us > 0) {
    timespec ts{time_t(sleep_us / 1000000ll), long((sleep_us % 1000000ll) * 1000ll)};
    while (clock_nanosleep(CLOCK_MONOTONIC, 0, &ts, &ts) == EINTR) {
    }
    now = MonotonicNowNs();
  }
  const int64_t cap_ns = now + 3000000ll;
  while (now < target_ns && now < cap_ns) {
#if defined(__x86_64__) || defined(__i386__)
    __builtin_ia32_pause();
#else
    sched_yield();
#endif
    now = MonotonicNowNs();
  }
}
#endif

class PresentPacer {
 public:
  static constexpr size_t kWindow = 600;

  void PaceBeforePresent(int sync_interval) {
    // G6-P221 (D-450): follows the presenter; a new choice starts from an unlocked state.
    static r3hd_live::Presented<NativeFpsConfig> configured;
    const NativeFpsConfig& cfg = configured.Get([] { return ResolveNativeFpsConfig(); });
    if (&cfg != cfg_) {
      if (cfg_) state_ = PacerState{};
      cfg_ = &cfg;
    }
    // Completely inert in 60 Hz, FrameGen, and Unlimited modes (Unlimited never inserts waits).
    if (!cfg.active || cfg.unlimited || cfg.target_fps <= 60) return;
    const double hz = double(cfg.target_x2) * 0.5;  // G6-P196: exact half-FPS target
    if (sync_interval != 0) {
      state_.Reset(double(PacerHeadroomUs(hz)));
      return;  // V-Sync On: display/WSI owns scanout timing.
    }
    const int64_t headroom = PacerHeadroomUs(hz);
    if (headroom <= 0) return;

#if defined(_WIN32)
    if (freq_ == 0) {
      LARGE_INTEGER f;
      QueryPerformanceFrequency(&f);
      freq_ = f.QuadPart > 0 ? f.QuadPart : 10000000ll;
    }
    LARGE_INTEGER now_li;
    QueryPerformanceCounter(&now_li);
    const double arrival_us = double(now_li.QuadPart) * 1000000.0 / double(freq_);
    const PaceDecision d = state_.Plan(arrival_us, hz, double(headroom));

    if (d.wait_us > 0) {
      const int64_t target_qpc = now_li.QuadPart + (d.wait_us * freq_) / 1000000ll;
      WaitUntilQpc(target_qpc, freq_, PacerSpinUs(hz));
    }
#else
    const int64_t now_ns = MonotonicNowNs();
    const double arrival_us = double(now_ns) * 0.001;
    const PaceDecision d = state_.Plan(arrival_us, hz, double(headroom));

    if (d.wait_us > 0) {
      WaitUntilMonotonicNs(now_ns + d.wait_us * 1000ll, PacerSpinUs(hz));
    }
#endif

    RecordStats(d, hz);
  }

 private:
  void RecordStats(const PaceDecision& d, double hz) {
    if (d.locked) ++locked_n_;
    if (d.late) ++late_n_;
    if (d.bypassed) ++bypassed_n_;
    waits_[used_] = int32_t(d.wait_us);
    slacks_[used_] = int32_t(d.slack_us);
    ++used_;
    if (used_ < kWindow) return;

    std::array<int32_t, kWindow> ws = waits_;
    std::array<int32_t, kWindow> ss = slacks_;
    std::sort(ws.begin(), ws.end());
    std::sort(ss.begin(), ss.end());
    REXLOG_INFO("G6P191 native120_pace window={} n={} locked={} late={} bypassed={} "
                "wait_p50_us={} wait_p95_us={} slack_p50_us={} slack_p05_us={} "
                "headroom_us={} spin_us={} target_hz={:.0f}",
                ++windows_, kWindow, locked_n_, late_n_, bypassed_n_,
                ws[kWindow / 2], ws[kWindow * 95 / 100], ss[kWindow / 2], ss[kWindow * 5 / 100],
                PacerHeadroomUs(hz), PacerSpinUs(hz), hz);
    used_ = 0;
    locked_n_ = 0;
    late_n_ = 0;
    bypassed_n_ = 0;
  }

#if defined(_WIN32)
  int64_t freq_ = 0;
#endif
  PacerState state_;
  const NativeFpsConfig* cfg_ = nullptr;
  std::array<int32_t, kWindow> waits_{};
  std::array<int32_t, kWindow> slacks_{};
  size_t used_ = 0;
  uint32_t windows_ = 0;
  uint32_t locked_n_ = 0;
  uint32_t late_n_ = 0;
  uint32_t bypassed_n_ = 0;
};

inline void PaceBeforePresent(int sync_interval) {
  static PresentPacer pacer;
  pacer.PaceBeforePresent(sync_interval);
}

#endif  // !REX_LOGGING_H_STUB

}  // namespace r3hd_native120
