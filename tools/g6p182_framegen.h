// G6-P182 / G6-P195: Experimental opt-in D3D12 image-space midpoint frame generator.
//
// Off by default. R3HD_EXP_FRAMEGEN=1 selects the published-style 60 -> 120 path.
// R3HD_EXP_FRAMEGEN=hybrid with R3HD_EXP_NATIVE_FPS=120 selects the 120 -> 240 prototype.
// G6-P196: R3HD_EXP_FRAMEGEN=hybrid with R3HD_EXP_FRAMEGEN_OUTPUT_FPS=<121..360> selects a 2x output
// target whose native source renders at exactly OUTPUT/2 (see g6p196_frame_rate_config.h).
// R3HD_EXP_FRAMEGEN_MODE=flow|blend|hold applies to the published-style path only.
// In hybrid mode the FG presenter exclusively paces the output.
//
// Architecture (D-379 / D-383 / D-386 / D-396):
//   - Single swapchain & queue owner: all D3D12 work runs on the UI thread inside
//     D3D12Presenter::PaintAndPresentImpl (via kUIThreadOnRequest). The guest
//     command-processor thread never blocks on synthesis or Present.
//   - Immutable 2-slot color history (history_[0], history_[1]) copied from the guest
//     mailbox output (R10G10B10A2_UNORM) before mailbox recycling.
//   - Zero per-frame descriptor mutation: static SRV/UAV descriptor tables for both
//     (prev=0, curr=1) and (prev=1, curr=0) orientations eliminate GPU descriptor races.
//   - Causal 120 Hz schedule:
//       * On arrival of consecutive 60 Hz guest frame F_k (after F_{k-1}):
//           1. Synthesize Mid(F_{k-1}, F_k) on the GPU and present it immediately (t_arrival).
//           2. Arm a lightweight timer pacer for t_arrival + guest_dt / 2 (zero D3D12 calls
//              on the pacer thread; calls RequestFollowupPaintFromBackend only).
//       * At t_arrival + guest_dt / 2:
//           3. Present the real original frame F_k directly and advance history.
//   - Fail-closed guards:
//       * Skips synthesis on first frame, resolution change, non-consecutive sequence,
//         cadence gaps, occluded->visible Alt-Tab transitions, or device loss.
//       * GPU budget uses a source-period-relative limit in hybrid mode and 10 ms in the
//         published-style path, with finite cooldowns and re-probes after overruns.
//       * V-Sync display-refresh guard: if V-Sync On blocks Present+wait > 11.5 ms for 4
//         consecutive visible frames (e.g. 60 Hz monitor), fails closed cleanly to 60 FPS.
//       * 4K (w > 2560) flow-pyramid cap: runs motion estimation at 1/4->1/8->1/16 while
//         warping full-resolution 4K color textures.
#pragma once

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <d3d12.h>
#include <wrl/client.h>

#if defined(__has_include) && __has_include(<rex/g6p184_framegen_shaders.h>)
#include <rex/g6p184_framegen_shaders.h>
#define R3HD_FG_HAS_PRECOMPILED_DXBC 1
#elif defined(__has_include) && __has_include("g6p184_framegen_shaders.h")
#include "g6p184_framegen_shaders.h"
#define R3HD_FG_HAS_PRECOMPILED_DXBC 1
#else
#define R3HD_FG_HAS_PRECOMPILED_DXBC 0
#endif

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include "g6p195_scene_history.h"
#include "g6p196_frame_rate_config.h"

namespace r3hd_fg {

enum class Mode : uint32_t {
  kHold = 0,
  kBlend = 1,
  kFlow = 3,
};

inline bool Enabled() {
  static r3hd_live::Presented<bool> enabled;  // G6-P221 (D-450)
  return enabled.Get([]() {
    const r3hd_live::Value fg = r3hd_live::Env("R3HD_EXP_FRAMEGEN");
    // G6-P196: a conflicting R3HD_EXP_FRAMEGEN_OUTPUT_FPS refuses the published path too.
    return fg.text() == "1" &&
           r3hd_rate::SelectHybridOutputFromEnv().kind != r3hd_rate::HybridOutput::kRefused;
  });
}

inline constexpr int kHybridSourceHz = 120;
inline constexpr uint32_t kLegacyHybridSourceX2 = 240;

inline bool SelectHybrid(const char* fg, const char* fps, const char* native_mode) {
  return fg && std::strcmp(fg, "hybrid") == 0 && fps && std::strcmp(fps, "120") == 0 &&
         (!native_mode || !*native_mode || std::strcmp(native_mode, "off") == 0 ||
          std::strcmp(native_mode, "0") == 0 || std::strcmp(native_mode, "decoupled") == 0);
}

// G6-P196: pure selection of the hybrid source rate in half-FPS units (0 = hybrid off). The
// explicit output target takes precedence; without it only the G6-P195 120 -> 240 pair selects.
inline uint32_t SelectHybridSourceX2(const char* fg, const char* output, const char* fps,
                                     const char* native_mode) {
  const r3hd_rate::HybridSelection h = r3hd_rate::SelectHybridOutput(fg, output, fps, native_mode);
  if (h.kind != r3hd_rate::HybridOutput::kNotRequested) return h.Active() ? h.source_x2 : 0u;
  return SelectHybrid(fg, fps, native_mode) ? kLegacyHybridSourceX2 : 0u;
}

inline uint32_t HybridSourceX2() {
  static r3hd_live::Presented<uint32_t> x2;  // G6-P221 (D-450)
  return x2.Get([] {
    const r3hd_rate::RateEnv env;
    return SelectHybridSourceX2(env.fg.c_str(), env.output.c_str(), env.fps.c_str(), env.mode.c_str());
  });
}

inline bool HybridEnabled() { return HybridSourceX2() != 0; }

// Source and output rates for logs and the presenter (exact: 82.5 for a 165 FPS output).
inline double HybridSourceHz() { return double(HybridSourceX2()) * 0.5; }
inline double HybridOutputHz() { return double(HybridSourceX2()); }

inline bool HybridHiddenTest() {
  static r3hd_live::Presented<bool> enabled;
  return enabled.Get([] {
    const char* probe = std::getenv("R3HD_EXP_FRAMEGEN_HIDDEN_TEST");
    const char* hidden = std::getenv("R3HD_NONINTRUSIVE");
    return HybridEnabled() && hidden && std::strcmp(hidden, "1") == 0 &&
           probe && std::strcmp(probe, "1") == 0;
  });
}

// G6-P228 (D-457): hidden runs only. A private desktop never makes a V-Sync present wait, so the guard would never act there.
// R3HD_FG_TEST_SLOW="FROM:COUNT[,FROM:COUNT]" reports COUNT generated presents from the FROM-th on as 17 ms ones.
inline bool SlowPresentTest(const char* spec, uint64_t n) {
  while (spec && *spec) {
    char* end = nullptr;
    const uint64_t from = std::strtoull(spec, &end, 10);
    if (end == spec || *end != ':') return false;
    spec = end + 1;
    const uint64_t count = std::strtoull(spec, &end, 10);
    if (end == spec) return false;
    if (n >= from && n - from < count) return true;
    spec = *end == ',' ? end + 1 : nullptr;
  }
  return false;
}
inline const char* SlowPresentSpec() {
  static const char* const spec = [] {
    const char* hidden = std::getenv("R3HD_NONINTRUSIVE");
    return hidden && std::strcmp(hidden, "1") == 0 ? std::getenv("R3HD_FG_TEST_SLOW") : nullptr;
  }();
  return spec;
}

struct SourceFrame {
  uint64_t sequence = 0;
  std::chrono::steady_clock::time_point published{};
  uint32_t scene = 0;
};

inline Mode SelectedMode() {
  static r3hd_live::Presented<Mode> mode;
  return mode.Get([]() {
    if (HybridEnabled()) return Mode::kFlow;
    char buf[32]{};
    DWORD n = GetEnvironmentVariableA("R3HD_EXP_FRAMEGEN_MODE", buf, sizeof(buf));
    if (n == 0 || n >= sizeof(buf) || std::strcmp(buf, "flow") == 0) return Mode::kFlow;
    if (std::strcmp(buf, "blend") == 0) return Mode::kBlend;
    if (std::strcmp(buf, "hold") == 0) return Mode::kHold;
    return Mode::kFlow;
  });
}

inline const char* ModeName(Mode m) {
  switch (m) {
    case Mode::kHold: return "hold";
    case Mode::kBlend: return "blend";
    case Mode::kFlow: return "flow_hq";
  }
  return "unknown";
}

// G6-P184: Compute shaders are precompiled deterministically at build time from
// tools/g6p184_framegen_shaders.hlsl into include/rex/g6p184_framegen_shaders.h (74,928 B DXBC).
// Zero runtime D3DCompile / d3dcompiler_47.dll dependency.

struct SynthCB {
  uint32_t full_w, full_h;
  uint32_t dst_w, dst_h;
  uint32_t src_w, src_h;
  uint32_t search_radius, use_prior;
  uint32_t synth_mode;
  float cut_threshold, hud_threshold;
  float mv_scale;
};

struct Summary {
  uint64_t window = 0;
  uint64_t orig_presents = 0;
  uint64_t mid_presents = 0;
  uint64_t mid_skipped_budget = 0;
  uint64_t mid_skipped_cadence = 0;
  uint64_t mid_superseded = 0;
  int64_t gpu_p50_us = 0;
  int64_t gpu_p95_us = 0;
  int64_t gpu_p99_us = 0;
  int64_t gpu_max_us = 0;
  int64_t interval_p50_us = 0;
  int64_t interval_p95_us = 0;
  int64_t interval_p99_us = 0;
  int64_t cpu_p50_us = 0;
  int64_t cpu_p95_us = 0;
  int64_t cpu_max_us = 0;
  int64_t frame_age_p50_us = 0;
  uint32_t static_hud_pct = 0;
  uint32_t fallback_pct = 0;
  uint32_t warp_mae_x100 = 0;
  uint32_t occluded_count = 0;
  uint32_t vsync_limited = 0;
  uint32_t budget_locked = 0;
  // G6-P196 continuation: deferred-original paint lateness against its due time, Present call
  // duration and measured midpoint->original spacing (hybrid presentation diagnostics).
  int64_t orig_late_p50_us = 0;
  int64_t orig_late_p99_us = 0;
  int64_t orig_late_max_us = 0;
  int64_t present_call_p99_us = 0;
  int64_t present_call_max_us = 0;
  int64_t mid_orig_p50_us = 0;
  int64_t mid_orig_p99_us = 0;
  int64_t mid_orig_max_us = 0;
};

// Pure-CPU testable state machine for Policy F budget cooldown/backoff, sustained 60 Hz cadence lock,
// closed-loop half-interval lead compensation, and V-Sync refresh guard.
// D-457: with V-Sync a generated pair is two presents. A queue of one leaves no slack: a single late flip then blocks the
// pair's second present until the next source frame replaces it, and every following pair is late as well.
inline constexpr uint32_t kPairFrameLatency = 2;

struct GuardState {
  static constexpr double kMaxSynthGpuBudgetUs = 10000.0;
  static constexpr uint32_t kCooldownStrike1 = 120;
  static constexpr uint32_t kCooldownStrike2 = 300;
  static constexpr uint32_t kCooldownStrike3 = 600;
  static constexpr uint32_t kMaxStrikes = 3;
  static constexpr uint32_t kWarmupSamples = 8;
  static constexpr uint32_t kCleanDecayMidpoints = 30;
  static constexpr int64_t kVsyncSlowThresholdUs = 11500;
  static constexpr uint32_t kVsyncSlowStrikes = 4;
  // D-457: a trip pauses generation and probes again; only repeated trips without clean presents in between mean that the
  // display really cannot show the generated rate.
  static constexpr uint32_t kVsyncMaxTrips = 3;
  static constexpr uint32_t kVsyncCleanPresents = 60;
  // G6-P186: Sustained 60 Hz cadence lock prevents isolated 16.7 ms Bink frames inside 30 FPS
  // cinematics from triggering spurious midpoints (36 FPS / 8.3 ms + 41.7 ms spikes).
  static constexpr int64_t kCadenceMinUs = 10000;
  static constexpr int64_t kCadenceMaxUs = 22000;
  static constexpr uint32_t kCadenceLockFrames = 8;

  explicit GuardState(double source_hz = 60.0)
      : hybrid_(source_hz != 60.0), source_period_us_(1000000.0 / source_hz),
        guest_dt_ema_us_(source_period_us_) {}

  // G6-P196 (D-416): hybrid deferral target. Half of the measured source interval, bounded to
  // [0.5, 0.625] of the configured source period, so a slightly GPU-limited but admitted source
  // (late-slot pull-in delivers 1.0..1.25 periods) keeps midpoint and original evenly spaced.
  double HybridHalfTargetUs() const {
    return std::clamp(guest_dt_ema_us_ * 0.5, source_period_us_ * 0.5, source_period_us_ * 0.625);
  }
  // Source publication must be fresh enough to show the midpoint well before the deferred
  // original: 30% of the source period, capped at the validated 2.5 ms (120 Hz: 2.5 ms exactly).
  double MaxSourceAgeUs() const { return (std::min)(2500.0, source_period_us_ * 0.30); }
  double SourcePeriodUs() const { return source_period_us_; }

  const bool hybrid_;
  const double source_period_us_;
  std::array<double, 8> gpu_ring_{};
  uint32_t gpu_ring_pos_ = 0;
  uint32_t gpu_ring_cnt_ = 0;
  double recent_gpu_worst_us_ = 0.0;
  uint32_t warmup_samples_ = 0;
  uint32_t budget_cooldown_ = 0;
  uint32_t budget_overrun_strikes_ = 0;
  uint32_t clean_midpoints_ = 0;
  bool budget_locked_ = false;  // True while in extended strike-3+ backoff

  uint32_t cadence_streak_ = 0;
  double guest_dt_ema_us_;
  double lead_us_ = 0.0;

  uint32_t vsync_slow_streak_ = 0;
  uint32_t vsync_trips_ = 0;
  uint32_t vsync_clean_ = 0;
  uint32_t vsync_cooldown_ = 0;
  bool vsync_refresh_limited_ = false;

  void ResetVsyncGuard() {
    vsync_slow_streak_ = vsync_trips_ = vsync_clean_ = vsync_cooldown_ = 0;
    vsync_refresh_limited_ = false;
  }

  // One present of a generated pair with V-Sync on. True when this one trips the guard.
  bool RecordVsyncPair(int64_t us) {
    if (vsync_refresh_limited_) return false;
    if (us <= kVsyncSlowThresholdUs) {
      vsync_slow_streak_ = 0;
      if (++vsync_clean_ >= kVsyncCleanPresents) vsync_trips_ = 0;
      return false;
    }
    if (++vsync_slow_streak_ < kVsyncSlowStrikes) return false;
    vsync_slow_streak_ = vsync_clean_ = 0;
    if (++vsync_trips_ >= kVsyncMaxTrips) {
      vsync_refresh_limited_ = true;
    } else {
      vsync_cooldown_ = vsync_trips_ == 1 ? kCooldownStrike1 : kCooldownStrike3;
    }
    return true;
  }

  void ResetCadenceLock() {
    cadence_streak_ = 0;
    guest_dt_ema_us_ = source_period_us_;
    if (hybrid_) lead_us_ = 0.0;
  }

  void ResetForResolutionChange() {
    gpu_ring_.fill(0.0);
    gpu_ring_pos_ = 0;
    gpu_ring_cnt_ = 0;
    recent_gpu_worst_us_ = 0.0;
    warmup_samples_ = 0;
    budget_cooldown_ = 0;
    budget_overrun_strikes_ = 0;
    clean_midpoints_ = 0;
    budget_locked_ = false;
    ResetCadenceLock();
  }

  // Require sustained source cadence before generating between adjacent frames.
  bool RecordGuestCadence(bool consecutive, bool has_prev, int64_t guest_dt_us) {
    const double min_us = hybrid_ ? source_period_us_ * 0.75 : kCadenceMinUs;
    const double max_us = hybrid_ ? source_period_us_ * 1.25 : kCadenceMaxUs;
    if (consecutive && has_prev && guest_dt_us >= min_us && guest_dt_us <= max_us) {
      if (cadence_streak_ < kCadenceLockFrames) ++cadence_streak_;
      guest_dt_ema_us_ = 0.875 * guest_dt_ema_us_ + 0.125 * double(guest_dt_us);
      return cadence_streak_ >= kCadenceLockFrames;
    }
    ResetCadenceLock();
    return false;
  }

  int64_t ComputeHalfDelayUs() const {
    if (hybrid_) return int64_t(std::llround(HybridHalfTargetUs() - lead_us_));
    const int64_t target_half = std::clamp<int64_t>(int64_t(std::llround(guest_dt_ema_us_ * 0.5)), 7000, 8500);
    return std::clamp<int64_t>(target_half - int64_t(std::llround(lead_us_)), 6000, 8500);
  }

  void UpdateLeadUs(int64_t actual_mid_to_orig_us) {
    if (hybrid_) {
      const double target = HybridHalfTargetUs();
      if (actual_mid_to_orig_us >= target * 0.6 && actual_mid_to_orig_us <= target * 1.4) {
        lead_us_ = std::clamp(lead_us_ + (actual_mid_to_orig_us - target) * 0.125, 0.0, 800.0);
      }
      return;
    }
    if (actual_mid_to_orig_us < 5000 || actual_mid_to_orig_us > 12000) return;
    const double target_half = std::clamp(guest_dt_ema_us_ * 0.5, 7000.0, 8500.0);
    const double err = double(actual_mid_to_orig_us) - target_half;
    lead_us_ = std::clamp(lead_us_ + err * 0.125, 0.0, 1200.0);
  }

  void RecordGpuSample(double us) {
    const double limit = GpuLimitUs();
    if (!hybrid_ && warmup_samples_ < kWarmupSamples) {
      ++warmup_samples_;
      if (us <= limit) {
        gpu_ring_[gpu_ring_pos_ % 8] = us;
        gpu_ring_pos_ = (gpu_ring_pos_ + 1) % 8;
        gpu_ring_cnt_ = (std::min)(gpu_ring_cnt_ + 1u, 8u);
      }
      return;
    }
    gpu_ring_[gpu_ring_pos_ % 8] = us;
    gpu_ring_pos_ = (gpu_ring_pos_ + 1) % 8;
    gpu_ring_cnt_ = (std::min)(gpu_ring_cnt_ + 1u, 8u);
    double w = 0.0;
    for (uint32_t k = 0; k < gpu_ring_cnt_; ++k) w = (std::max)(w, gpu_ring_[k]);
    recent_gpu_worst_us_ = w;
    if (us > limit) {
      ++budget_overrun_strikes_;
      clean_midpoints_ = 0;
      // Start the next sample window at slot zero, where the scan starts.
      gpu_ring_pos_ = 0;
      gpu_ring_cnt_ = 0;
      recent_gpu_worst_us_ = 0.0;
      if (budget_overrun_strikes_ >= kMaxStrikes) {
        budget_locked_ = true;
        budget_cooldown_ = kCooldownStrike3;
      } else if (budget_overrun_strikes_ == 2) {
        budget_cooldown_ = kCooldownStrike2;
      } else {
        budget_cooldown_ = kCooldownStrike1;
      }
    } else {
      budget_locked_ = false;
      ++clean_midpoints_;
      if (clean_midpoints_ >= kCleanDecayMidpoints && budget_overrun_strikes_ > 0) {
        budget_overrun_strikes_ = 0;
        clean_midpoints_ = 0;
      }
    }
  }

  bool CheckBudgetAndTick() {
    if (vsync_refresh_limited_) return false;
    if (vsync_cooldown_ > 0) {
      --vsync_cooldown_;
      return false;
    }
    if (budget_cooldown_ > 0) {
      --budget_cooldown_;
      return false;
    }
    return recent_gpu_worst_us_ <= GpuLimitUs();
  }

  double GpuLimitUs() const { return hybrid_ ? source_period_us_ * 0.36 : kMaxSynthGpuBudgetUs; }

  // True when this call trips the guard. `generated`: the present showed a midpoint or its deferred original. Others say
  // nothing about the display: right after a pause the waitable alone takes a whole source period (D-457).
  bool RecordPresentTiming(bool visible_ok, bool vsync_enabled, bool generated, int64_t total_present_us) {
    return vsync_enabled && visible_ok && generated && RecordVsyncPair(total_present_us);
  }
};

class Engine {
 public:
  static constexpr DXGI_FORMAT kGuestFormat = DXGI_FORMAT_R10G10B10A2_UNORM;
  static constexpr DXGI_FORMAT kLumaFormat = DXGI_FORMAT_R8_UNORM;
  static constexpr DXGI_FORMAT kFlowFormat = DXGI_FORMAT_R16G16_FLOAT;
  static constexpr uint32_t kQuerySlots = 8;
  static constexpr uint32_t kReadbackStride = 32;  // 16B timestamps + 16B quality stats
  static constexpr double kMaxSynthGpuBudgetUs = GuardState::kMaxSynthGpuBudgetUs;

  ~Engine() { Shutdown(); }

  r3hd_live::FrameGenWatch watch_;  // G6-P228 (D-457)

  void InvalidateHistory() {
    CancelPacer();
    pending_orig_ = false;
    has_prev_ = false;
    has_last_guest_ = false;
    has_last_mid_present_ = false;
    guard_.ResetCadenceLock();
  }

  bool SkipRepaint(uint64_t seq) const {
    return HybridEnabled() && !failed_ && !was_occluded_ && has_prev_ &&
           seq == last_guest_seq_ && (!pending_orig_ || std::chrono::steady_clock::now() < pending_due_);
  }

  // G6-P221 (D-450): the guard is built around the source rate, which a live change can move. Called at each connection;
  // the rate can only differ after a Shutdown(), so a resize keeps its guard.
  void RearmGuard() {
    const double hz = HybridEnabled() ? HybridSourceHz() : 60.0;
    if (guard_.source_period_us_ == 1000000.0 / hz) return;
    std::destroy_at(&guard_);
    std::construct_at(&guard_, hz);
  }

  void Shutdown() {
    StopPacer();
    ReleaseResources();
    cs_rs_.Reset();
    luma_init_pso_.Reset();
    luma_down_pso_.Reset();
    block_match_pso_.Reset();
    flow_smooth_pso_.Reset();
    synth_pso_.Reset();
    qheap_.Reset();
    qbuf_.Reset();
    pipelines_ready_ = false;
    failed_ = false;
    room_.Made();
    has_prev_ = false;
    pending_orig_ = false;
    was_occluded_ = false;
    last_guest_seq_ = 0;
    guard_.ResetForResolutionChange();
    guard_.ResetVsyncGuard();
    watch_.Reset();
    r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kOff);
  }

  // G6-P184: Prewarm precompiled DXBC compute PSOs off the presentation critical path
  // (during swapchain connect, before the first guest frame arrives). Returns init duration in us,
  // or -1 on failure (fails closed to 60 FPS).
  int64_t PrewarmPipelines(ID3D12Device* device, ID3D12CommandQueue* queue) {
    if (!Enabled() || failed_ || !device || !queue) return -1;
    if (pipelines_ready_) return 0;
    const auto t0 = std::chrono::steady_clock::now();
    if (!InitPipelines(device, queue)) {
      failed_ = true;
      return -1;
    }
    return std::chrono::duration_cast<std::chrono::microseconds>(
               std::chrono::steady_clock::now() - t0).count();
  }

  void StartPacer(std::function<void()> request_paint_cb) {
    StopPacer();
    pacer_cb_ = std::move(request_paint_cb);
    pacer_stop_ = false;
    pacer_armed_ = false;
    pacer_thread_ = std::thread([this]() { PacerLoop(); });
  }

  void StopPacer() {
    if (pacer_thread_.joinable()) {
      {
        std::lock_guard<std::mutex> lk(pacer_mtx_);
        pacer_stop_ = true;
        pacer_armed_ = false;
        pacer_armed_atomic_.store(false, std::memory_order_release);
        if (pacer_wake_ev_) SetEvent(pacer_wake_ev_);
      }
      pacer_cv_.notify_all();
      pacer_thread_.join();
    }
    pacer_cb_ = nullptr;
  }

  // Called on UI thread immediately after swap_chain->Present().
  // Handles device loss, occluded->visible Alt-Tab recovery, and V-Sync 60 Hz refresh mismatch.
  // Returns true when the V-Sync guard trips (for logging); IsVsyncLimited() tells a pause from the lasting limit.
  bool NotifyPresentResult(HRESULT hr, int64_t present_call_us, int64_t wait_us, bool vsync_enabled) {
    const bool generated = current_present_is_mid_ || current_present_is_deferred_orig_;
    if (hr == DXGI_ERROR_DEVICE_REMOVED || hr == DXGI_ERROR_DEVICE_RESET) {
      CancelPacer();
      pending_orig_ = false;
      failed_ = true;
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = false;
      return false;
    }
    if (SUCCEEDED(hr)) {
      const auto p_now = std::chrono::steady_clock::now();
      recent_presents_[recent_present_count_++ % recent_presents_.size()] = {
          current_present_is_mid_ ? 'm' : current_present_is_deferred_orig_ ? 'o' : 'p', present_call_us, wait_us,
          has_last_present_return_
              ? std::chrono::duration_cast<std::chrono::microseconds>(p_now - last_present_return_).count()
              : 0};
      if (present_call_us >= 0) present_call_samples_.push_back(present_call_us);
      last_present_call_us_ = present_call_us;
      last_present_return_ = p_now;
      has_last_present_return_ = true;
      if (current_present_is_mid_) {
        last_mid_present_tp_ = p_now;
        has_last_mid_present_ = true;
      } else if (current_present_is_deferred_orig_ && has_last_mid_present_) {
        const int64_t actual_us =
            std::chrono::duration_cast<std::chrono::microseconds>(p_now - last_mid_present_tp_).count();
        guard_.UpdateLeadUs(actual_us);
        if (actual_us >= 0 && actual_us < 100000) mid_orig_samples_.push_back(actual_us);
      }
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = false;
    } else {
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = false;
    }
    if (generated && SlowPresentSpec() && SlowPresentTest(SlowPresentSpec(), generated_presents_++))
      return guard_.RecordPresentTiming(true, vsync_enabled, true, 17000);
    if (hr == DXGI_STATUS_OCCLUDED) {
      ++occluded_count_;
      // The approved private desktop can submit work but has no display retirement.
      if (HybridHiddenTest()) return false;
      was_occluded_ = true;
      if (HybridEnabled()) InvalidateHistory();
      return false;
    }
    if (SUCCEEDED(hr)) {
      if (was_occluded_) {
        // Transitioned from occluded (e.g. Alt-Tab / minimize) back to visible:
        // flush stale history so the first visible frame never interpolates across the gap.
        was_occluded_ = false;
        CancelPacer();
        pending_orig_ = false;
        has_prev_ = false;
        has_last_guest_ = false;
        has_last_mid_present_ = false;
        guard_.ResetCadenceLock();
      }
      return guard_.RecordPresentTiming(true, vsync_enabled, generated, present_call_us + wait_us);
    }
    return false;
  }

  bool IsBudgetLocked() const { return guard_.budget_locked_; }
  bool IsVsyncLimited() const { return guard_.vsync_refresh_limited_; }

  // The presents before a guard trip, oldest first: kind (m midpoint, o its original, p plain):call+wait/interval in us.
  std::string RecentPresents() const {
    std::string out;
    const size_t n = recent_presents_.size();
    for (size_t i = recent_present_count_ > n ? recent_present_count_ - n : 0; i < recent_present_count_; ++i) {
      const auto& p = recent_presents_[i % n];
      if (!out.empty()) out += ' ';
      out += p.kind;
      out += ':' + std::to_string(p.call_us) + '+' + std::to_string(p.wait_us) + '/' + std::to_string(p.interval_us);
    }
    return out;
  }

  // Called on UI thread inside D3D12Presenter::PaintAndPresentImpl.
  // Returns the effective R10G10B10A2_UNORM resource (in PIXEL_SHADER_RESOURCE state)
  // to paint into the swapchain backbuffer (either synth_out_ or curr_tex_), or nullptr
  // to fall back to the caller's original guest_output_resource.
  Microsoft::WRL::ComPtr<ID3D12Resource> PreparePresent(
      ID3D12Device* device, ID3D12CommandQueue* queue, ID3D12GraphicsCommandList* cl,
      ID3D12Resource* guest_output, SourceFrame source, uint64_t completed_paint_sub,
      uint64_t current_paint_sub, bool vsync_enabled,
      const std::function<void()>& await_gpu_idle, bool& summary_ready_out, Summary& summary_out) {
    summary_ready_out = false;
    const bool hybrid = HybridEnabled();
    if (failed_ && (Enabled() || hybrid)) r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kFailed);
    if ((!Enabled() && !hybrid) || failed_ || !guest_output) return nullptr;
    const uint64_t guest_seq = source.sequence;
    const auto cpu_start = std::chrono::steady_clock::now();

    if (!pipelines_ready_) {
      if (!InitPipelines(device, queue)) {
        failed_ = true;
        return nullptr;
      }
    }

    // Harvest completed GPU synthesis timestamps & quality stats from earlier submissions
    HarvestGpuTimers(completed_paint_sub);

    const auto now = std::chrono::steady_clock::now();
    if (has_last_present_) {
      int64_t dt_us = std::chrono::duration_cast<std::chrono::microseconds>(now - last_present_tp_).count();
      if (dt_us > 0 && dt_us < 200000) interval_samples_.push_back(dt_us);
    }
    last_present_tp_ = now;
    has_last_present_ = true;

    D3D12_RESOURCE_DESC gdesc = guest_output->GetDesc();
    uint32_t gw = uint32_t(gdesc.Width);
    uint32_t gh = uint32_t(gdesc.Height);
    if (gw < 64 || gh < 64 || gdesc.Format != kGuestFormat) return nullptr;

    if (gw != w_ || gh != h_) {
      if (!room_.Try(gw, gh, now)) {
        r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kFailed);
        return nullptr;
      }
      await_gpu_idle();
      ReleaseResources();
      InvalidateHistory();
      if (r3hd_rate::Room::Refused() || !InitWorkspace(device, gw, gh)) {
        ReleaseResources();
        room_.Failed(gw, gh, now);
        return nullptr;
      }
      room_.Made();
      last_guest_seq_ = 0;
      query_valid_.fill(false);
      guard_.ResetForResolutionChange();
    }

    auto record_cpu = [&]() {
      int64_t cpu_us = std::chrono::duration_cast<std::chrono::microseconds>(
                           std::chrono::steady_clock::now() - cpu_start).count();
      if (cpu_us >= 0) cpu_samples_.push_back(cpu_us);
    };

    // Case 1: Pacer woke us to present the deferred real original frame F_k (no newer guest frame yet)
    if (pending_orig_ && guest_seq == last_guest_seq_) {
      pending_orig_ = false;
      CancelPacer();
      int64_t age_us = std::chrono::duration_cast<std::chrono::microseconds>(now - pending_orig_arrival_).count();
      if (age_us > 0 && age_us < 100000) frame_age_samples_.push_back(age_us);
      const int64_t late_us = std::chrono::duration_cast<std::chrono::microseconds>(now - pending_due_).count();
      if (late_us > -100000 && late_us < 100000) orig_late_samples_.push_back(late_us);
      std::swap(prev_idx_, curr_idx_);
      has_prev_ = true;
      ++orig_presents_;
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = true;
      record_cpu();
      MaybeFlushSummary(summary_ready_out, summary_out);
      return history_[prev_idx_];
    }

    // Case 2: Redundant repaint with no new guest frame and no pending original -> show latest history
    if (guest_seq == last_guest_seq_) {
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = false;
      if (has_prev_) return history_[prev_idx_];
      return nullptr;
    }

    // Case 3: A NEW guest frame arrived!
    if (pending_orig_) {
      if (hybrid) {
        LogCadenceEvent("supersede", guest_seq, hybrid ? source.published : now, now,
                        std::chrono::duration_cast<std::chrono::microseconds>(pending_due_ - now).count());
      }
      pending_orig_ = false;
      CancelPacer();
      std::swap(prev_idx_, curr_idx_);
      has_prev_ = true;
      ++mid_superseded_;
      if (hybrid) InvalidateHistory();
    }

    const auto guest_tp = hybrid ? source.published : now;
    int64_t guest_dt_us = 0;
    if (has_last_guest_) {
      guest_dt_us = std::chrono::duration_cast<std::chrono::microseconds>(guest_tp - last_guest_tp_).count();
    }
    last_guest_tp_ = guest_tp;
    has_last_guest_ = true;

    const bool consecutive = (last_guest_seq_ != 0 && guest_seq == last_guest_seq_ + 1);
    last_guest_seq_ = guest_seq;

    const bool scene_ok = CompatibleScenes(last_source_scene_, source.scene);
    const bool was_locked = guard_.cadence_streak_ >= GuardState::kCadenceLockFrames;
    const bool cadence_ok = guard_.RecordGuestCadence(consecutive, has_prev_, guest_dt_us);
    if (hybrid && was_locked && !cadence_ok) {
      LogCadenceEvent(consecutive ? "interval" : "gap", guest_seq, guest_tp, now, 0, guest_dt_us);
    }
    if (has_prev_ && last_source_scene_ != source.scene) {
      R3HDFGLogSceneBoundary(guest_seq, last_source_scene_, source.scene, guest_dt_us, consecutive, cadence_ok);
    }
    last_source_scene_ = source.scene;
    const auto source_age_us =
        std::chrono::duration_cast<std::chrono::microseconds>(now - guest_tp).count();
    const uint32_t qslot = query_cursor_ % kQuerySlots;
    const bool budget_ok = guard_.CheckBudgetAndTick() &&
        (!hybrid || (!vsync_enabled && !was_occluded_ && source_age_us >= 0 &&
                     double(source_age_us) < guard_.MaxSourceAgeUs() && !query_valid_[qslot]));
    if (hybrid && scene_ok && cadence_ok && budget_ok) {
      cl->EndQuery(qheap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, qslot * 2);
    }

    // Copy immutable guest_output into history_[curr_idx_]
    ID3D12Resource* curr_tex = history_[curr_idx_].Get();
    {
      D3D12_RESOURCE_BARRIER bs[2] = {
          Transition(guest_output, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_SOURCE),
          Transition(curr_tex, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_DEST),
      };
      cl->ResourceBarrier(2, bs);
      cl->CopyResource(curr_tex, guest_output);
      D3D12_RESOURCE_BARRIER bs_back[2] = {
          Transition(guest_output, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
          Transition(curr_tex, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs_back);
    }

    r3hd_live::ReportFrameGen(watch_.Source(scene_ok && cadence_ok && budget_ok, guard_.vsync_refresh_limited_,
                                            guard_.vsync_cooldown_ > 0, guard_.budget_cooldown_ > 0));
    if (!scene_ok || !cadence_ok || !budget_ok) {
      if (has_prev_ && !cadence_ok) ++mid_skipped_cadence_;
      if (cadence_ok && !budget_ok) ++mid_skipped_budget_;
      std::swap(prev_idx_, curr_idx_);
      has_prev_ = true;
      ++orig_presents_;
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = false;
      record_cpu();
      MaybeFlushSummary(summary_ready_out, summary_out);
      return history_[prev_idx_];
    }

    // ADMITTED: Synthesize Mid(prev_tex, curr_tex) -> synth_out_ using pre-populated static descriptors
    ID3D12Resource* prev_tex = history_[prev_idx_].Get();
    const uint32_t orientation = prev_idx_;  // 0: (prev=0, curr=1), 1: (prev=1, curr=0)

    ++query_cursor_;
    query_sub_[qslot] = current_paint_sub;
    query_valid_[qslot] = true;

    {
      D3D12_RESOURCE_BARRIER bs[3] = {
          Transition(prev_tex, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(curr_tex, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(synth_out_.Get(), D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
      };
      cl->ResourceBarrier(3, bs);
    }

    if (!hybrid) cl->EndQuery(qheap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, qslot * 2);
    RecordSynthesis(cl, uint32_t(SelectedMode()), orientation);
    cl->EndQuery(qheap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, qslot * 2 + 1);
    cl->ResolveQueryData(qheap_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, qslot * 2, 2, qbuf_.Get(),
                         qslot * kReadbackStride);

    // Copy 16-byte quality stats into readback buffer slot (+16 bytes after timestamps)
    {
      auto b_q0 = Transition(qual_buf_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE);
      cl->ResourceBarrier(1, &b_q0);
      cl->CopyBufferRegion(qbuf_.Get(), qslot * kReadbackStride + 16, qual_buf_.Get(), 0, 16);
      auto b_q1 = Transition(qual_buf_.Get(), D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_COMMON);
      cl->ResourceBarrier(1, &b_q1);
    }

    {
      D3D12_RESOURCE_BARRIER bs[3] = {
          Transition(prev_tex, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
          Transition(curr_tex, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
          Transition(synth_out_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(3, bs);
    }

    // G6-P185: Strictly opt-in bounded diagnostic triplet readback (max 2 triplets = 6 textures <= 8).
    // Completely inert unless R3HD_EXP_FRAMEGEN_CAPTURE_DIR is set in the environment.
    MaybeRecordDiagTriplet(device, cl, prev_tex, synth_out_.Get(), curr_tex, guest_seq, current_paint_sub);

    pending_orig_ = true;
    pending_orig_arrival_ = now;
    const int64_t half_delay_us = guard_.ComputeHalfDelayUs();
    pending_due_ = now + std::chrono::microseconds(half_delay_us);
    ArmPacer(pending_due_);
    ++mid_presents_;
    current_present_is_mid_ = true;
    current_present_is_deferred_orig_ = false;
    record_cpu();
    MaybeFlushSummary(summary_ready_out, summary_out);
    return synth_out_;
  }

  Summary CurrentTotals() const {
    Summary s{};
    s.window = window_idx_;
    s.orig_presents = total_orig_ + orig_presents_;
    s.mid_presents = total_mid_ + mid_presents_;
    s.mid_skipped_budget = total_skip_budget_ + mid_skipped_budget_;
    s.mid_skipped_cadence = total_skip_cadence_ + mid_skipped_cadence_;
    s.mid_superseded = total_superseded_ + mid_superseded_;
    s.occluded_count = occluded_count_;
    s.vsync_limited = guard_.vsync_refresh_limited_ ? 1u : 0u;
    s.budget_locked = guard_.budget_locked_ ? 1u : 0u;
    return s;
  }

 private:
  static constexpr UINT kPassStride = 8;
  static constexpr UINT kNumPasses = 14;  // Passes 11 & 13 hold orientation 1 (prev=1, curr=0)

  static D3D12_RESOURCE_BARRIER Transition(ID3D12Resource* res, D3D12_RESOURCE_STATES before,
                                           D3D12_RESOURCE_STATES after) {
    D3D12_RESOURCE_BARRIER b{};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource = res;
    b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore = before;
    b.Transition.StateAfter = after;
    return b;
  }

  static int64_t PacerSpinUs() {
    static const int64_t v = []() {
      char buf[32]{};
      DWORD n = GetEnvironmentVariableA("R3HD_FG_SPIN_US", buf, sizeof(buf));
      long parsed = (n > 0 && n < sizeof(buf)) ? std::atol(buf) : 800;
      return int64_t(std::clamp<long>(parsed, 0, 2000));
    }();
    return v;
  }

  void ArmPacer(std::chrono::steady_clock::time_point due) {
    {
      std::lock_guard<std::mutex> lk(pacer_mtx_);
      pacer_due_ = due;
      pacer_armed_ = true;
      pacer_armed_atomic_.store(true, std::memory_order_release);
      if (pacer_wake_ev_) SetEvent(pacer_wake_ev_);
    }
    pacer_cv_.notify_one();
  }

  void CancelPacer() {
    std::lock_guard<std::mutex> lk(pacer_mtx_);
    pacer_armed_ = false;
    pacer_armed_atomic_.store(false, std::memory_order_release);
    if (pacer_wake_ev_) SetEvent(pacer_wake_ev_);
  }

  void PacerLoop() {
    HANDLE wake_ev = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    HANDLE hi_timer = CreateWaitableTimerExW(
        nullptr, nullptr, 0x00000002 /* CREATE_WAITABLE_TIMER_HIGH_RESOLUTION */, TIMER_ALL_ACCESS);
    const int64_t spin_us = PacerSpinUs();
    if (wake_ev && hi_timer) {
      {
        std::lock_guard<std::mutex> lk(pacer_mtx_);
        pacer_wake_ev_ = wake_ev;
      }
      HANDLE handles[2] = {wake_ev, hi_timer};
      for (;;) {
        bool stop = false, armed = false;
        std::chrono::steady_clock::time_point due{};
        {
          std::lock_guard<std::mutex> lk(pacer_mtx_);
          stop = pacer_stop_;
          armed = pacer_armed_;
          due = pacer_due_;
        }
        if (stop) break;
        if (!armed) {
          WaitForSingleObject(wake_ev, INFINITE);
          continue;
        }
        auto now = std::chrono::steady_clock::now();
        int64_t rem_us = std::chrono::duration_cast<std::chrono::microseconds>(due - now).count();
        if (rem_us > spin_us + (HybridEnabled() ? 500 : 0)) {
          // G6-P186 (D-043/D-046 hybrid deadline wait): sleep on the high-resolution waitable timer
          // until spin_us before the deadline, then yield to eliminate ~500 us OS timer overshoot.
          int64_t sleep_100ns = (rem_us - spin_us) * 10;
          if (sleep_100ns < 1000) sleep_100ns = 1000;
          LARGE_INTEGER li{};
          li.QuadPart = -sleep_100ns;
          SetWaitableTimer(hi_timer, &li, 0, nullptr, nullptr, FALSE);
          WaitForMultipleObjects(2, handles, FALSE, INFINITE);
          continue;
        }
        // Final bounded YieldProcessor() leg (max 3 ms safety cap, immediately abortable on cancel/stop).
        const auto spin_start = now;
        while (now < due && pacer_armed_atomic_.load(std::memory_order_acquire)) {
          YieldProcessor();
          now = std::chrono::steady_clock::now();
          if (std::chrono::duration_cast<std::chrono::microseconds>(now - spin_start).count() > 3000) break;
        }
        std::function<void()> cb;
        {
          std::lock_guard<std::mutex> lk(pacer_mtx_);
          if (pacer_stop_ || !pacer_armed_) continue;
          if (pacer_due_ != due) continue;  // Re-armed while spinning
          pacer_armed_ = false;
          pacer_armed_atomic_.store(false, std::memory_order_release);
          cb = pacer_cb_;
        }
        if (cb) cb();
      }
      {
        std::lock_guard<std::mutex> lk(pacer_mtx_);
        pacer_wake_ev_ = nullptr;
      }
      CancelWaitableTimer(hi_timer);
      CloseHandle(hi_timer);
      CloseHandle(wake_ev);
      return;
    }
    if (hi_timer) CloseHandle(hi_timer);
    if (wake_ev) CloseHandle(wake_ev);

    std::unique_lock<std::mutex> lk(pacer_mtx_);
    while (!pacer_stop_) {
      if (!pacer_armed_) {
        pacer_cv_.wait(lk, [this]() { return pacer_stop_ || pacer_armed_; });
        continue;
      }
      auto due = pacer_due_;
      pacer_cv_.wait_until(lk, due, [this, due]() { return pacer_stop_ || !pacer_armed_ || pacer_due_ != due; });
      if (pacer_stop_ || !pacer_armed_) continue;
      if (std::chrono::steady_clock::now() >= pacer_due_) {
        pacer_armed_ = false;
        auto cb = pacer_cb_;
        lk.unlock();
        if (cb) cb();
        lk.lock();
      }
    }
  }

  void HarvestGpuTimers(uint64_t completed_sub) {
    if (!qbuf_ || gpu_freq_ == 0) return;
    uint8_t* base = nullptr;
    D3D12_RANGE rr{0, kQuerySlots * kReadbackStride};
    if (FAILED(qbuf_->Map(0, &rr, reinterpret_cast<void**>(&base)))) return;
    for (uint32_t i = 0; i < kQuerySlots; ++i) {
      if (query_valid_[i] && completed_sub >= query_sub_[i]) {
        const uint64_t* ts = reinterpret_cast<const uint64_t*>(base + i * kReadbackStride);
        const uint32_t* qs = reinterpret_cast<const uint32_t*>(base + i * kReadbackStride + 16);
        uint64_t t0 = ts[0];
        uint64_t t1 = ts[1];
        query_valid_[i] = false;
        if (t1 > t0) {
          double us = double(t1 - t0) * 1e6 / double(gpu_freq_);
          gpu_samples_.push_back(int64_t(us));
          guard_.RecordGpuSample(us);
        }
        if (qs[0] > 0) {
          qual_sampled_ += qs[0];
          qual_static_ += qs[1];
          qual_fallback_ += qs[2];
          qual_err_sum_ += qs[3];
        }
      }
    }
    qbuf_->Unmap(0, nullptr);
    MaybeFlushDiagTriplet(completed_sub);
  }

  void MaybeFlushSummary(bool& ready, Summary& out) {
    if (orig_presents_ + mid_presents_ < 300) return;
    ++window_idx_;
    total_orig_ += orig_presents_;
    total_mid_ += mid_presents_;
    total_skip_budget_ += mid_skipped_budget_;
    total_skip_cadence_ += mid_skipped_cadence_;
    total_superseded_ += mid_superseded_;

    out = {};
    out.window = window_idx_;
    out.orig_presents = orig_presents_;
    out.mid_presents = mid_presents_;
    out.mid_skipped_budget = mid_skipped_budget_;
    out.mid_skipped_cadence = mid_skipped_cadence_;
    out.mid_superseded = mid_superseded_;
    out.occluded_count = occluded_count_;
    out.vsync_limited = guard_.vsync_refresh_limited_ ? 1u : 0u;
    out.budget_locked = guard_.budget_locked_ ? 1u : 0u;
    if (!gpu_samples_.empty()) {
      std::sort(gpu_samples_.begin(), gpu_samples_.end());
      out.gpu_p50_us = gpu_samples_[gpu_samples_.size() / 2];
      out.gpu_p95_us = gpu_samples_[(gpu_samples_.size() * 95) / 100];
      out.gpu_p99_us = gpu_samples_[(gpu_samples_.size() * 99) / 100];
      out.gpu_max_us = gpu_samples_.back();
    }
    if (!interval_samples_.empty()) {
      std::sort(interval_samples_.begin(), interval_samples_.end());
      out.interval_p50_us = interval_samples_[interval_samples_.size() / 2];
      out.interval_p95_us = interval_samples_[(interval_samples_.size() * 95) / 100];
      out.interval_p99_us = interval_samples_[(interval_samples_.size() * 99) / 100];
    }
    if (!cpu_samples_.empty()) {
      std::sort(cpu_samples_.begin(), cpu_samples_.end());
      out.cpu_p50_us = cpu_samples_[cpu_samples_.size() / 2];
      out.cpu_p95_us = cpu_samples_[(cpu_samples_.size() * 95) / 100];
      out.cpu_max_us = cpu_samples_.back();
    }
    if (!frame_age_samples_.empty()) {
      std::sort(frame_age_samples_.begin(), frame_age_samples_.end());
      out.frame_age_p50_us = frame_age_samples_[frame_age_samples_.size() / 2];
    }
    auto tails = [](std::vector<int64_t>& v, int64_t& p50, int64_t& p99, int64_t& mx) {
      if (v.empty()) return;
      std::sort(v.begin(), v.end());
      p50 = v[v.size() / 2];
      p99 = v[(v.size() * 99) / 100];
      mx = v.back();
    };
    int64_t call_p50 = 0;
    tails(orig_late_samples_, out.orig_late_p50_us, out.orig_late_p99_us, out.orig_late_max_us);
    tails(present_call_samples_, call_p50, out.present_call_p99_us, out.present_call_max_us);
    tails(mid_orig_samples_, out.mid_orig_p50_us, out.mid_orig_p99_us, out.mid_orig_max_us);
    if (qual_sampled_ > 0) {
      out.static_hud_pct = uint32_t((qual_static_ * 100) / qual_sampled_);
      out.fallback_pct = uint32_t((qual_fallback_ * 100) / qual_sampled_);
      uint64_t warped = (qual_sampled_ > qual_static_) ? (qual_sampled_ - qual_static_) : 1;
      out.warp_mae_x100 = uint32_t((qual_err_sum_ * 100) / (warped * 255));
    }

    orig_presents_ = mid_presents_ = mid_skipped_budget_ = mid_skipped_cadence_ = mid_superseded_ = 0;
    occluded_count_ = 0;
    qual_sampled_ = qual_static_ = qual_fallback_ = qual_err_sum_ = 0;
    gpu_samples_.clear();
    interval_samples_.clear();
    cpu_samples_.clear();
    frame_age_samples_.clear();
    orig_late_samples_.clear();
    present_call_samples_.clear();
    mid_orig_samples_.clear();
    ready = true;
  }

  bool InitPipelines(ID3D12Device* device, ID3D12CommandQueue* queue) {
#if !R3HD_FG_HAS_PRECOMPILED_DXBC
    (void)device;
    (void)queue;
    return false;
#else
    if (FAILED(queue->GetTimestampFrequency(&gpu_freq_))) gpu_freq_ = 0;
    cbv_srv_uav_inc_ = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);

    D3D12_DESCRIPTOR_RANGE srv_range{};
    srv_range.RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_SRV;
    srv_range.NumDescriptors = 5;
    srv_range.BaseShaderRegister = 0;

    D3D12_DESCRIPTOR_RANGE uav_range{};
    uav_range.RangeType = D3D12_DESCRIPTOR_RANGE_TYPE_UAV;
    uav_range.NumDescriptors = 3;
    uav_range.BaseShaderRegister = 0;

    D3D12_ROOT_PARAMETER params[3]{};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[0].Constants.ShaderRegister = 0;
    params[0].Constants.Num32BitValues = sizeof(SynthCB) / 4;
    params[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    params[1].DescriptorTable.NumDescriptorRanges = 1;
    params[1].DescriptorTable.pDescriptorRanges = &srv_range;
    params[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[2].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    params[2].DescriptorTable.NumDescriptorRanges = 1;
    params[2].DescriptorTable.pDescriptorRanges = &uav_range;
    params[2].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;

    D3D12_STATIC_SAMPLER_DESC samp{};
    samp.Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR;
    samp.AddressU = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    samp.AddressV = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    samp.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    samp.ShaderRegister = 0;
    samp.ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;

    D3D12_ROOT_SIGNATURE_DESC rsd{};
    rsd.NumParameters = 3;
    rsd.pParameters = params;
    rsd.NumStaticSamplers = 1;
    rsd.pStaticSamplers = &samp;

    Microsoft::WRL::ComPtr<ID3DBlob> blob, err;
    HMODULE d3d12_mod = GetModuleHandleW(L"d3d12.dll");
    if (!d3d12_mod) d3d12_mod = LoadLibraryW(L"d3d12.dll");
    auto serialize_fn = d3d12_mod ? reinterpret_cast<PFN_D3D12_SERIALIZE_ROOT_SIGNATURE>(
                                        GetProcAddress(d3d12_mod, "D3D12SerializeRootSignature"))
                                  : nullptr;
    if (!serialize_fn) return false;
    if (FAILED(serialize_fn(&rsd, D3D_ROOT_SIGNATURE_VERSION_1, &blob, &err))) return false;
    if (FAILED(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(),
                                           IID_PPV_ARGS(&cs_rs_)))) return false;

    auto make_cs = [&](const uint8_t* dxbc, size_t dxbc_size,
                       Microsoft::WRL::ComPtr<ID3D12PipelineState>& out_pso) -> bool {
      D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};
      desc.pRootSignature = cs_rs_.Get();
      desc.CS = {dxbc, dxbc_size};
      return SUCCEEDED(device->CreateComputePipelineState(&desc, IID_PPV_ARGS(&out_pso)));
    };

    if (!make_cs(r3hd_fg_dxbc::kLumaDownsampleInitCS, sizeof(r3hd_fg_dxbc::kLumaDownsampleInitCS), luma_init_pso_)) return false;
    if (!make_cs(r3hd_fg_dxbc::kLumaDownsample2xCS, sizeof(r3hd_fg_dxbc::kLumaDownsample2xCS), luma_down_pso_)) return false;
    if (!make_cs(r3hd_fg_dxbc::kBlockMatchCS, sizeof(r3hd_fg_dxbc::kBlockMatchCS), block_match_pso_)) return false;
    if (!make_cs(r3hd_fg_dxbc::kFlowSmoothCS, sizeof(r3hd_fg_dxbc::kFlowSmoothCS), flow_smooth_pso_)) return false;
    if (!make_cs(r3hd_fg_dxbc::kSynthesizeMidpointCS, sizeof(r3hd_fg_dxbc::kSynthesizeMidpointCS), synth_pso_)) return false;

    D3D12_QUERY_HEAP_DESC qhd{};
    qhd.Type = D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
    qhd.Count = kQuerySlots * 2;
    if (FAILED(device->CreateQueryHeap(&qhd, IID_PPV_ARGS(&qheap_)))) return false;

    D3D12_HEAP_PROPERTIES rhp{};
    rhp.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC rbd{};
    rbd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    rbd.Width = kQuerySlots * kReadbackStride;
    rbd.Height = 1;
    rbd.DepthOrArraySize = 1;
    rbd.MipLevels = 1;
    rbd.SampleDesc.Count = 1;
    rbd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    if (FAILED(device->CreateCommittedResource(&rhp, D3D12_HEAP_FLAG_NONE, &rbd,
                                               D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                               IID_PPV_ARGS(&qbuf_)))) return false;

    pipelines_ready_ = true;
    return true;
#endif
  }

  void ReleaseResources() {
    for (auto& h : history_) h.Reset();
    luma0_2_.Reset(); luma1_2_.Reset();
    luma0_4_.Reset(); luma1_4_.Reset();
    luma0_8_.Reset(); luma1_8_.Reset();
    mv_fwd_8_.Reset(); mv_bwd_8_.Reset();
    mv_fwd_4_.Reset(); mv_bwd_4_.Reset();
    mv_fwd_2_.Reset(); mv_bwd_2_.Reset();
    mv_fwd_smooth_.Reset(); mv_bwd_smooth_.Reset();
    synth_out_.Reset();
    stats_buf_.Reset();
    qual_buf_.Reset();
    zero_upload_.Reset();
    diag_rb_.Reset();
    diag_pending_ = false;
    heap_.Reset();
    w_ = h_ = 0;
  }

  static const char* DiagCaptureDir() {
    static const std::string dir = []() {
      char buf[512]{};
      DWORD n = GetEnvironmentVariableA("R3HD_EXP_FRAMEGEN_CAPTURE_DIR", buf, sizeof(buf));
      return (n > 0 && n < sizeof(buf)) ? std::string(buf, n) : std::string();
    }();
    return dir.empty() ? nullptr : dir.c_str();
  }

  void MaybeRecordDiagTriplet(ID3D12Device* dev, ID3D12GraphicsCommandList* cl,
                              ID3D12Resource* prev_tex, ID3D12Resource* mid_tex, ID3D12Resource* curr_tex,
                              uint64_t guest_seq, uint64_t current_sub) {
    const char* dir = DiagCaptureDir();
    if (!dir || diag_pending_ || diag_captures_done_ >= 2) return;
    const uint64_t total_m = total_mid_ + mid_presents_;
    static const uint64_t first = [] {
      char buffer[16]{};
      const DWORD len = GetEnvironmentVariableA("R3HD_EXP_FRAMEGEN_CAPTURE_MIDPOINT", buffer, sizeof(buffer));
      if (len == 0 || len >= sizeof(buffer)) return uint64_t{180};
      char* end = nullptr;
      const auto value = std::strtoull(buffer, &end, 10);
      return value >= 1 && value <= 100000 && *end == '\0' ? uint64_t(value) : uint64_t{180};
    }();
    const uint64_t target = first + 60u * diag_captures_done_;
    if (total_m < target) return;

    const UINT row_pitch = (w_ * 4u + 255u) & ~255u;
    const uint64_t tex_bytes = uint64_t(row_pitch) * h_;
    if (!diag_rb_) {
      D3D12_HEAP_PROPERTIES rhp{};
      rhp.Type = D3D12_HEAP_TYPE_READBACK;
      D3D12_RESOURCE_DESC rbd{};
      rbd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
      rbd.Width = tex_bytes * 3u;
      rbd.Height = 1;
      rbd.DepthOrArraySize = 1;
      rbd.MipLevels = 1;
      rbd.SampleDesc.Count = 1;
      rbd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
      if (FAILED(dev->CreateCommittedResource(&rhp, D3D12_HEAP_FLAG_NONE, &rbd,
                                              D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                              IID_PPV_ARGS(&diag_rb_)))) {
        return;
      }
    }

    D3D12_RESOURCE_BARRIER to_src[3] = {
        Transition(prev_tex, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_SOURCE),
        Transition(mid_tex, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_SOURCE),
        Transition(curr_tex, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COPY_SOURCE),
    };
    cl->ResourceBarrier(3, to_src);

    ID3D12Resource* srcs[3] = {prev_tex, mid_tex, curr_tex};
    for (uint32_t i = 0; i < 3; ++i) {
      D3D12_TEXTURE_COPY_LOCATION dst_loc{};
      dst_loc.pResource = diag_rb_.Get();
      dst_loc.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
      dst_loc.PlacedFootprint.Offset = tex_bytes * i;
      dst_loc.PlacedFootprint.Footprint.Format = kGuestFormat;
      dst_loc.PlacedFootprint.Footprint.Width = w_;
      dst_loc.PlacedFootprint.Footprint.Height = h_;
      dst_loc.PlacedFootprint.Footprint.Depth = 1;
      dst_loc.PlacedFootprint.Footprint.RowPitch = row_pitch;
      D3D12_TEXTURE_COPY_LOCATION src_loc{};
      src_loc.pResource = srcs[i];
      src_loc.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
      src_loc.SubresourceIndex = 0;
      cl->CopyTextureRegion(&dst_loc, 0, 0, 0, &src_loc, nullptr);
    }

    D3D12_RESOURCE_BARRIER to_srv[3] = {
        Transition(prev_tex, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
        Transition(mid_tex, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
        Transition(curr_tex, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
    };
    cl->ResourceBarrier(3, to_srv);

    diag_pending_ = true;
    diag_pending_sub_ = current_sub;
    diag_pending_seq_ = guest_seq;
    diag_row_pitch_ = row_pitch;
  }

  void MaybeFlushDiagTriplet(uint64_t completed_sub) {
    if (!diag_pending_ || !diag_rb_ || completed_sub < diag_pending_sub_) return;
    const char* dir = DiagCaptureDir();
    diag_pending_ = false;
    if (!dir) return;
    const uint64_t tex_bytes = uint64_t(diag_row_pitch_) * h_;
    uint8_t* ptr = nullptr;
    D3D12_RANGE rr{0, SIZE_T(tex_bytes * 3u)};
    if (FAILED(diag_rb_->Map(0, &rr, reinterpret_cast<void**>(&ptr)))) return;
    const char* names[3] = {"prev", "mid", "curr"};
    for (uint32_t i = 0; i < 3; ++i) {
      char path[640]{};
      std::snprintf(path, sizeof(path), "%s\\triplet_%u_%s.raw", dir, diag_captures_done_, names[i]);
      if (FILE* f = std::fopen(path, "wb")) {
        std::fwrite(ptr + tex_bytes * i, 1, SIZE_T(tex_bytes), f);
        std::fclose(f);
      }
    }
    char mpath[640]{};
    std::snprintf(mpath, sizeof(mpath), "%s\\triplet_%u_meta.txt", dir, diag_captures_done_);
    if (FILE* f = std::fopen(mpath, "w")) {
      std::fprintf(f, "w=%u h=%u row_pitch=%u guest_seq=%llu mode=%s\n",
                   w_, h_, diag_row_pitch_, (unsigned long long)diag_pending_seq_,
                   ModeName(SelectedMode()));
      std::fclose(f);
    }
    diag_rb_->Unmap(0, nullptr);
    ++diag_captures_done_;
  }

  bool CreateTex(ID3D12Device* dev, uint32_t w, uint32_t h, DXGI_FORMAT fmt,
                 D3D12_RESOURCE_FLAGS flags, D3D12_RESOURCE_STATES st,
                 Microsoft::WRL::ComPtr<ID3D12Resource>& out) {
    D3D12_HEAP_PROPERTIES hp{};
    hp.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_RESOURCE_DESC d{};
    d.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    d.Width = w;
    d.Height = h;
    d.DepthOrArraySize = 1;
    d.MipLevels = 1;
    d.Format = fmt;
    d.SampleDesc.Count = 1;
    d.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    d.Flags = flags;
    return SUCCEEDED(dev->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &d, st, nullptr,
                                                  IID_PPV_ARGS(&out)));
  }

  bool InitWorkspace(ID3D12Device* dev, uint32_t full_w, uint32_t full_h) {
    w_ = full_w; h_ = full_h;
    // Cap optical-flow pyramid base at 1/4 for >=1440p (2560x1440 and 3840x2160) so GPU cost
    // stays well inside budget even under P5/P8 low-power GPU clocks while warping full-res color.
    if (w_ >= 2560) {
      w2_ = (w_ + 3) / 4; h2_ = (h_ + 3) / 4;
      mv_scale_ = 4.0f;
    } else {
      w2_ = (w_ + 1) / 2; h2_ = (h_ + 1) / 2;
      mv_scale_ = 2.0f;
    }
    w4_ = (w2_ + 1) / 2; h4_ = (h2_ + 1) / 2;
    w8_ = (w4_ + 1) / 2; h8_ = (h4_ + 1) / 2;
    fw2_ = (w2_ + 1) / 2; fh2_ = (h2_ + 1) / 2;
    fw4_ = (w4_ + 1) / 2; fh4_ = (h4_ + 1) / 2;
    fw8_ = (w8_ + 1) / 2; fh8_ = (h8_ + 1) / 2;

    if (!CreateTex(dev, w_, h_, kGuestFormat, D3D12_RESOURCE_FLAG_NONE,
                   D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, history_[0])) return false;
    if (!CreateTex(dev, w_, h_, kGuestFormat, D3D12_RESOURCE_FLAG_NONE,
                   D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, history_[1])) return false;
    if (!CreateTex(dev, w_, h_, kGuestFormat, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                   D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, synth_out_)) return false;

    auto mk = [&](uint32_t tw, uint32_t th, DXGI_FORMAT fmt, Microsoft::WRL::ComPtr<ID3D12Resource>& r) {
      return CreateTex(dev, tw, th, fmt, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                       D3D12_RESOURCE_STATE_UNORDERED_ACCESS, r);
    };
    if (!mk(w2_, h2_, kLumaFormat, luma0_2_) || !mk(w2_, h2_, kLumaFormat, luma1_2_)) return false;
    if (!mk(w4_, h4_, kLumaFormat, luma0_4_) || !mk(w4_, h4_, kLumaFormat, luma1_4_)) return false;
    if (!mk(w8_, h8_, kLumaFormat, luma0_8_) || !mk(w8_, h8_, kLumaFormat, luma1_8_)) return false;
    if (!mk(fw8_, fh8_, kFlowFormat, mv_fwd_8_) || !mk(fw8_, fh8_, kFlowFormat, mv_bwd_8_)) return false;
    if (!mk(fw4_, fh4_, kFlowFormat, mv_fwd_4_) || !mk(fw4_, fh4_, kFlowFormat, mv_bwd_4_)) return false;
    if (!mk(fw2_, fh2_, kFlowFormat, mv_fwd_2_) || !mk(fw2_, fh2_, kFlowFormat, mv_bwd_2_)) return false;
    if (!mk(fw2_, fh2_, kFlowFormat, mv_fwd_smooth_) || !mk(fw2_, fh2_, kFlowFormat, mv_bwd_smooth_)) return false;

    D3D12_HEAP_PROPERTIES dhp{}; dhp.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_HEAP_PROPERTIES uhp{}; uhp.Type = D3D12_HEAP_TYPE_UPLOAD;
    D3D12_RESOURCE_DESC bd{};
    bd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    bd.Width = 64; bd.Height = 1; bd.DepthOrArraySize = 1; bd.MipLevels = 1;
    bd.SampleDesc.Count = 1; bd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    bd.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
    if (FAILED(dev->CreateCommittedResource(&dhp, D3D12_HEAP_FLAG_NONE, &bd,
                                            D3D12_RESOURCE_STATE_COMMON, nullptr,
                                            IID_PPV_ARGS(&stats_buf_)))) return false;
    if (FAILED(dev->CreateCommittedResource(&dhp, D3D12_HEAP_FLAG_NONE, &bd,
                                            D3D12_RESOURCE_STATE_COMMON, nullptr,
                                            IID_PPV_ARGS(&qual_buf_)))) return false;
    bd.Flags = D3D12_RESOURCE_FLAG_NONE;
    if (FAILED(dev->CreateCommittedResource(&uhp, D3D12_HEAP_FLAG_NONE, &bd,
                                            D3D12_RESOURCE_STATE_GENERIC_READ, nullptr,
                                            IID_PPV_ARGS(&zero_upload_)))) return false;
    void* zp = nullptr;
    if (SUCCEEDED(zero_upload_->Map(0, nullptr, &zp))) {
      std::memset(zp, 0, 64);
      zero_upload_->Unmap(0, nullptr);
    }

    D3D12_DESCRIPTOR_HEAP_DESC hd{};
    hd.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    hd.NumDescriptors = kNumPasses * kPassStride;
    hd.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
    if (FAILED(dev->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&heap_)))) return false;

    PopulateDescriptors(dev);
    return true;
  }

  D3D12_CPU_DESCRIPTOR_HANDLE CpuAt(UINT pass, UINT slot) const {
    auto h = heap_->GetCPUDescriptorHandleForHeapStart();
    h.ptr += SIZE_T(pass * kPassStride + slot) * cbv_srv_uav_inc_;
    return h;
  }

  D3D12_GPU_DESCRIPTOR_HANDLE GpuAt(UINT pass, UINT slot) const {
    auto h = heap_->GetGPUDescriptorHandleForHeapStart();
    h.ptr += UINT64(pass * kPassStride + slot) * cbv_srv_uav_inc_;
    return h;
  }

  void MakeTexSrv(ID3D12Device* dev, UINT pass, UINT slot, ID3D12Resource* res, DXGI_FORMAT fmt) {
    D3D12_SHADER_RESOURCE_VIEW_DESC d{};
    d.Format = fmt;
    d.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
    d.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    d.Texture2D.MipLevels = 1;
    dev->CreateShaderResourceView(res, &d, CpuAt(pass, slot));
  }

  void MakeTexUav(ID3D12Device* dev, UINT pass, UINT slot, ID3D12Resource* res, DXGI_FORMAT fmt) {
    D3D12_UNORDERED_ACCESS_VIEW_DESC d{};
    d.Format = fmt;
    d.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE2D;
    dev->CreateUnorderedAccessView(res, nullptr, &d, CpuAt(pass, 5 + slot));
  }

  void MakeBufUav(ID3D12Device* dev, UINT pass, UINT slot, ID3D12Resource* res) {
    D3D12_UNORDERED_ACCESS_VIEW_DESC d{};
    d.Format = DXGI_FORMAT_UNKNOWN;
    d.ViewDimension = D3D12_UAV_DIMENSION_BUFFER;
    d.Buffer.NumElements = 4;
    d.Buffer.StructureByteStride = 4;
    dev->CreateUnorderedAccessView(res, nullptr, &d, CpuAt(pass, 5 + slot));
  }

  void PopulateDescriptors(ID3D12Device* dev) {
    // Pass 0 (orientation 0: prev=0, curr=1) & Pass 11 (orientation 1: prev=1, curr=0)
    MakeTexSrv(dev, 0, 0, history_[0].Get(), kGuestFormat);
    MakeTexSrv(dev, 0, 1, history_[1].Get(), kGuestFormat);
    MakeTexUav(dev, 0, 0, luma0_2_.Get(), kLumaFormat);
    MakeTexUav(dev, 0, 1, luma1_2_.Get(), kLumaFormat);
    MakeBufUav(dev, 0, 2, stats_buf_.Get());

    MakeTexSrv(dev, 11, 0, history_[1].Get(), kGuestFormat);
    MakeTexSrv(dev, 11, 1, history_[0].Get(), kGuestFormat);
    MakeTexUav(dev, 11, 0, luma0_2_.Get(), kLumaFormat);
    MakeTexUav(dev, 11, 1, luma1_2_.Get(), kLumaFormat);
    MakeBufUav(dev, 11, 2, stats_buf_.Get());

    MakeTexSrv(dev, 1, 0, luma0_2_.Get(), kLumaFormat);
    MakeTexSrv(dev, 1, 1, luma1_2_.Get(), kLumaFormat);
    MakeTexUav(dev, 1, 0, luma0_4_.Get(), kLumaFormat);
    MakeTexUav(dev, 1, 1, luma1_4_.Get(), kLumaFormat);

    MakeTexSrv(dev, 2, 0, luma0_4_.Get(), kLumaFormat);
    MakeTexSrv(dev, 2, 1, luma1_4_.Get(), kLumaFormat);
    MakeTexUav(dev, 2, 0, luma0_8_.Get(), kLumaFormat);
    MakeTexUav(dev, 2, 1, luma1_8_.Get(), kLumaFormat);

    MakeTexSrv(dev, 3, 0, luma0_8_.Get(), kLumaFormat);
    MakeTexSrv(dev, 3, 1, luma1_8_.Get(), kLumaFormat);
    MakeTexUav(dev, 3, 0, mv_fwd_8_.Get(), kFlowFormat);

    MakeTexSrv(dev, 4, 0, luma1_8_.Get(), kLumaFormat);
    MakeTexSrv(dev, 4, 1, luma0_8_.Get(), kLumaFormat);
    MakeTexUav(dev, 4, 0, mv_bwd_8_.Get(), kFlowFormat);

    MakeTexSrv(dev, 5, 0, luma0_4_.Get(), kLumaFormat);
    MakeTexSrv(dev, 5, 1, luma1_4_.Get(), kLumaFormat);
    MakeTexSrv(dev, 5, 2, mv_fwd_8_.Get(), kFlowFormat);
    MakeTexUav(dev, 5, 0, mv_fwd_4_.Get(), kFlowFormat);

    MakeTexSrv(dev, 6, 0, luma1_4_.Get(), kLumaFormat);
    MakeTexSrv(dev, 6, 1, luma0_4_.Get(), kLumaFormat);
    MakeTexSrv(dev, 6, 2, mv_bwd_8_.Get(), kFlowFormat);
    MakeTexUav(dev, 6, 0, mv_bwd_4_.Get(), kFlowFormat);

    MakeTexSrv(dev, 7, 0, luma0_2_.Get(), kLumaFormat);
    MakeTexSrv(dev, 7, 1, luma1_2_.Get(), kLumaFormat);
    MakeTexSrv(dev, 7, 2, mv_fwd_4_.Get(), kFlowFormat);
    MakeTexUav(dev, 7, 0, mv_fwd_2_.Get(), kFlowFormat);

    MakeTexSrv(dev, 8, 0, luma1_2_.Get(), kLumaFormat);
    MakeTexSrv(dev, 8, 1, luma0_2_.Get(), kLumaFormat);
    MakeTexSrv(dev, 8, 2, mv_bwd_4_.Get(), kFlowFormat);
    MakeTexUav(dev, 8, 0, mv_bwd_2_.Get(), kFlowFormat);

    MakeTexSrv(dev, 9, 2, mv_fwd_2_.Get(), kFlowFormat);
    MakeTexUav(dev, 9, 0, mv_fwd_smooth_.Get(), kFlowFormat);

    MakeTexSrv(dev, 10, 2, mv_bwd_2_.Get(), kFlowFormat);
    MakeTexUav(dev, 10, 0, mv_bwd_smooth_.Get(), kFlowFormat);

    // Pass 12 (orientation 0: prev=0, curr=1) & Pass 13 (orientation 1: prev=1, curr=0)
    D3D12_SHADER_RESOURCE_VIEW_DESC sd{};
    sd.Format = DXGI_FORMAT_UNKNOWN;
    sd.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    sd.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    sd.Buffer.NumElements = 4;
    sd.Buffer.StructureByteStride = 4;

    MakeTexSrv(dev, 12, 0, history_[0].Get(), kGuestFormat);
    MakeTexSrv(dev, 12, 1, history_[1].Get(), kGuestFormat);
    MakeTexSrv(dev, 12, 2, mv_fwd_smooth_.Get(), kFlowFormat);
    MakeTexSrv(dev, 12, 3, mv_bwd_smooth_.Get(), kFlowFormat);
    dev->CreateShaderResourceView(stats_buf_.Get(), &sd, CpuAt(12, 4));
    MakeTexUav(dev, 12, 0, synth_out_.Get(), kGuestFormat);
    MakeBufUav(dev, 12, 1, qual_buf_.Get());

    MakeTexSrv(dev, 13, 0, history_[1].Get(), kGuestFormat);
    MakeTexSrv(dev, 13, 1, history_[0].Get(), kGuestFormat);
    MakeTexSrv(dev, 13, 2, mv_fwd_smooth_.Get(), kFlowFormat);
    MakeTexSrv(dev, 13, 3, mv_bwd_smooth_.Get(), kFlowFormat);
    dev->CreateShaderResourceView(stats_buf_.Get(), &sd, CpuAt(13, 4));
    MakeTexUav(dev, 13, 0, synth_out_.Get(), kGuestFormat);
    MakeBufUav(dev, 13, 1, qual_buf_.Get());
  }

  void RecordSynthesis(ID3D12GraphicsCommandList* cl, uint32_t mode, uint32_t orientation) {
    ID3D12DescriptorHeap* heaps[] = {heap_.Get()};
    cl->SetDescriptorHeaps(1, heaps);
    cl->SetComputeRootSignature(cs_rs_.Get());

    const UINT init_pass = (orientation == 0) ? 0u : 11u;
    const UINT synth_pass = (orientation == 0) ? 12u : 13u;

    auto dispatch = [&](UINT pass, ID3D12PipelineState* pso, const SynthCB& cb, uint32_t gw, uint32_t gh) {
      cl->SetPipelineState(pso);
      cl->SetComputeRoot32BitConstants(0, sizeof(SynthCB) / 4, &cb, 0);
      cl->SetComputeRootDescriptorTable(1, GpuAt(pass, 0));
      cl->SetComputeRootDescriptorTable(2, GpuAt(pass, 5));
      cl->Dispatch((gw + 7) / 8, (gh + 7) / 8, 1);
    };

    // Zero stats_buf_ and qual_buf_
    {
      D3D12_RESOURCE_BARRIER bz0[2] = {
          Transition(stats_buf_.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_DEST),
          Transition(qual_buf_.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_DEST),
      };
      cl->ResourceBarrier(2, bz0);
      cl->CopyBufferRegion(stats_buf_.Get(), 0, zero_upload_.Get(), 0, 16);
      cl->CopyBufferRegion(qual_buf_.Get(), 0, zero_upload_.Get(), 0, 16);
      D3D12_RESOURCE_BARRIER bz1[2] = {
          Transition(stats_buf_.Get(), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
          Transition(qual_buf_.Get(), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
      };
      cl->ResourceBarrier(2, bz1);
    }

    SynthCB cb{};
    cb.full_w = w_; cb.full_h = h_;
    cb.synth_mode = mode;
    cb.cut_threshold = 0.175f;
    cb.hud_threshold = 0.015f;
    cb.mv_scale = mv_scale_;

    if (mode == 0 || mode == 1) {
      auto bs_back = Transition(stats_buf_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COMMON);
      cl->ResourceBarrier(1, &bs_back);
      cb.dst_w = w_; cb.dst_h = h_;
      dispatch(synth_pass, synth_pso_.Get(), cb, w_, h_);
      return;
    }

    cb.dst_w = w2_; cb.dst_h = h2_; cb.src_w = w_; cb.src_h = h_;
    dispatch(init_pass, luma_init_pso_.Get(), cb, w2_, h2_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(luma0_2_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(luma1_2_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(stats_buf_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(3, bs);
    }

    cb.dst_w = w4_; cb.dst_h = h4_; cb.src_w = w2_; cb.src_h = h2_;
    dispatch(1, luma_down_pso_.Get(), cb, w4_, h4_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(luma0_4_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(luma1_4_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs);
    }

    cb.dst_w = w8_; cb.dst_h = h8_; cb.src_w = w4_; cb.src_h = h4_;
    dispatch(2, luma_down_pso_.Get(), cb, w8_, h8_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(luma0_8_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(luma1_8_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs);
    }

    cb.dst_w = fw8_; cb.dst_h = fh8_; cb.src_w = w8_; cb.src_h = h8_;
    cb.search_radius = (w_ > 1920 && w_ <= 2560) ? 5u : 4u; cb.use_prior = 0;
    dispatch(3, block_match_pso_.Get(), cb, fw8_, fh8_);
    dispatch(4, block_match_pso_.Get(), cb, fw8_, fh8_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(mv_fwd_8_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(mv_bwd_8_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs);
    }

    cb.dst_w = fw4_; cb.dst_h = fh4_; cb.src_w = w4_; cb.src_h = h4_;
    cb.search_radius = 2; cb.use_prior = 1;
    dispatch(5, block_match_pso_.Get(), cb, fw4_, fh4_);
    dispatch(6, block_match_pso_.Get(), cb, fw4_, fh4_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(mv_fwd_4_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(mv_bwd_4_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs);
    }

    cb.dst_w = fw2_; cb.dst_h = fh2_; cb.src_w = w2_; cb.src_h = h2_;
    cb.search_radius = 2; cb.use_prior = 1;
    dispatch(7, block_match_pso_.Get(), cb, fw2_, fh2_);
    dispatch(8, block_match_pso_.Get(), cb, fw2_, fh2_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(mv_fwd_2_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(mv_bwd_2_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs);
    }

    cb.dst_w = fw2_; cb.dst_h = fh2_;
    dispatch(9, flow_smooth_pso_.Get(), cb, fw2_, fh2_);
    dispatch(10, flow_smooth_pso_.Get(), cb, fw2_, fh2_);
    {
      D3D12_RESOURCE_BARRIER bs[] = {
          Transition(mv_fwd_smooth_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
          Transition(mv_bwd_smooth_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
      };
      cl->ResourceBarrier(2, bs);
    }

    cb.dst_w = w_; cb.dst_h = h_;
    dispatch(synth_pass, synth_pso_.Get(), cb, w_, h_);

    D3D12_RESOURCE_BARRIER back[] = {
        Transition(luma0_2_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(luma1_2_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(luma0_4_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(luma1_4_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(luma0_8_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(luma1_8_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_fwd_8_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_bwd_8_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_fwd_4_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_bwd_4_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_fwd_2_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_bwd_2_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_fwd_smooth_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(mv_bwd_smooth_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_UNORDERED_ACCESS),
        Transition(stats_buf_.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COMMON),
    };
    cl->ResourceBarrier(UINT(sizeof(back) / sizeof(back[0])), back);
  }

  bool pipelines_ready_ = false;
  bool failed_ = false;
  r3hd_rate::Room room_;  // G6-P296
  uint64_t gpu_freq_ = 0;
  UINT cbv_srv_uav_inc_ = 0;

  Microsoft::WRL::ComPtr<ID3D12RootSignature> cs_rs_;
  Microsoft::WRL::ComPtr<ID3D12PipelineState> luma_init_pso_, luma_down_pso_, block_match_pso_,
      flow_smooth_pso_, synth_pso_;
  Microsoft::WRL::ComPtr<ID3D12QueryHeap> qheap_;
  Microsoft::WRL::ComPtr<ID3D12Resource> qbuf_;
  std::array<uint64_t, kQuerySlots> query_sub_{};
  std::array<bool, kQuerySlots> query_valid_{};
  uint32_t query_cursor_ = 0;

  uint32_t w_ = 0, h_ = 0, w2_ = 0, h2_ = 0, w4_ = 0, h4_ = 0, w8_ = 0, h8_ = 0;
  uint32_t fw2_ = 0, fh2_ = 0, fw4_ = 0, fh4_ = 0, fw8_ = 0, fh8_ = 0;
  float mv_scale_ = 2.0f;
  std::array<Microsoft::WRL::ComPtr<ID3D12Resource>, 2> history_;
  uint32_t prev_idx_ = 0, curr_idx_ = 1;
  bool has_prev_ = false;
  bool pending_orig_ = false;
  bool was_occluded_ = false;
  uint64_t last_guest_seq_ = 0;
  uint32_t last_source_scene_ = 0;

  Microsoft::WRL::ComPtr<ID3D12Resource> luma0_2_, luma1_2_, luma0_4_, luma1_4_, luma0_8_, luma1_8_;
  Microsoft::WRL::ComPtr<ID3D12Resource> mv_fwd_8_, mv_bwd_8_, mv_fwd_4_, mv_bwd_4_, mv_fwd_2_,
      mv_bwd_2_, mv_fwd_smooth_, mv_bwd_smooth_;
  Microsoft::WRL::ComPtr<ID3D12Resource> synth_out_, stats_buf_, qual_buf_, zero_upload_, diag_rb_;
  bool diag_pending_ = false;
  uint64_t diag_pending_sub_ = 0, diag_pending_seq_ = 0;
  uint32_t diag_row_pitch_ = 0, diag_captures_done_ = 0;
  Microsoft::WRL::ComPtr<ID3D12DescriptorHeap> heap_;

  std::chrono::steady_clock::time_point last_guest_tp_{}, last_present_tp_{}, pending_orig_arrival_{},
      last_mid_present_tp_{};
  bool has_last_guest_ = false, has_last_present_ = false, has_last_mid_present_ = false;
  bool current_present_is_mid_ = false, current_present_is_deferred_orig_ = false;

  GuardState guard_{HybridEnabled() ? HybridSourceHz() : 60.0};
  std::chrono::steady_clock::time_point pending_due_{};

  uint64_t window_idx_ = 0;
  uint64_t orig_presents_ = 0, mid_presents_ = 0, mid_skipped_budget_ = 0, mid_skipped_cadence_ = 0,
           mid_superseded_ = 0;
  uint64_t total_orig_ = 0, total_mid_ = 0, total_skip_budget_ = 0, total_skip_cadence_ = 0,
           total_superseded_ = 0;
  uint32_t occluded_count_ = 0;
  uint64_t qual_sampled_ = 0, qual_static_ = 0, qual_fallback_ = 0, qual_err_sum_ = 0;
  std::vector<int64_t> gpu_samples_, interval_samples_, cpu_samples_, frame_age_samples_;
  std::vector<int64_t> orig_late_samples_, present_call_samples_, mid_orig_samples_;
  int64_t last_present_call_us_ = -1;
  std::chrono::steady_clock::time_point last_present_return_{};
  bool has_last_present_return_ = false;
  struct RecentPresent {
    char kind;
    int64_t call_us, wait_us, interval_us;
  };
  std::array<RecentPresent, 12> recent_presents_{};
  size_t recent_present_count_ = 0;
  uint64_t generated_presents_ = 0;  // counted for SlowPresentTest only
  uint32_t cadence_events_logged_ = 0;
  static constexpr uint32_t kMaxCadenceEvents = 48;

  // G6-P196 continuation: one line per lost hybrid lock, capped per process. due_in_us > 0 means
  // the new source arrived before the deferred original was due; dt_us is the source interval.
  void LogCadenceEvent(const char* kind, uint64_t seq, std::chrono::steady_clock::time_point source_tp,
                       std::chrono::steady_clock::time_point now, int64_t due_in_us,
                       int64_t dt_override_us = -1) {
    if (cadence_events_logged_ >= kMaxCadenceEvents) return;
    ++cadence_events_logged_;
    const int64_t dt_us = dt_override_us >= 0 ? dt_override_us
        : (has_last_guest_ ? std::chrono::duration_cast<std::chrono::microseconds>(source_tp - last_guest_tp_).count()
                           : -1);
    const int64_t since_present_us = has_last_present_return_
        ? std::chrono::duration_cast<std::chrono::microseconds>(now - last_present_return_).count() : -1;
    R3HDFGLogCadenceEvent(kind, seq, dt_us, due_in_us, last_present_call_us_, since_present_us);
  }

  std::mutex pacer_mtx_;
  std::condition_variable pacer_cv_;
  std::thread pacer_thread_;
  std::function<void()> pacer_cb_;
  std::chrono::steady_clock::time_point pacer_due_{};
  HANDLE pacer_wake_ev_ = nullptr;
  std::atomic<bool> pacer_armed_atomic_{false};
  bool pacer_armed_ = false;
  bool pacer_stop_ = false;
};

}  // namespace r3hd_fg
