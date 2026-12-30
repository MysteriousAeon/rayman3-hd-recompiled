// G6-P209: Experimental opt-in Vulkan image-based Frame Generation engine.
//
// Reuses the platform-independent scene history (g6p195_scene_history.h) and
// frame-rate selection (g6p196_frame_rate_config.h), plus the 5 MIT-licensed
// GLSL 450 -> SPIR-V compute shaders (g6p209_framegen_vulkan_shaders.h).
//
// Inert unless R3HD_EXP_FRAMEGEN=1 (60 -> 120) or R3HD_EXP_FRAMEGEN=hybrid
// with R3HD_EXP_NATIVE_FPS=120 / R3HD_EXP_FRAMEGEN_OUTPUT_FPS=<121..360>.
// Disabled under R3HD_NONINTRUSIVE=1 unless R3HD_EXP_FRAMEGEN_HIDDEN_TEST=1.
#pragma once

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
#include <thread>
#include <vector>

#include <rex/g6p195_scene_history.h>
#include <rex/g6p196_frame_rate_config.h>
#include <rex/g6p209_framegen_vulkan_shaders.h>
#include <rex/logging.h>
#include <rex/ui/vulkan/device.h>
#include <rex/ui/vulkan/util.h>

namespace r3hd_fg_vk {

enum class Mode : uint32_t {
  kHold = 0,
  kBlend = 1,
  kFlow = 2,
};

inline const char* ModeName(Mode m) {
  switch (m) {
    case Mode::kHold: return "hold";
    case Mode::kBlend: return "blend";
    case Mode::kFlow: return "flow_hq";
  }
  return "unknown";
}

inline const char* EnvStr(const char* name) {
  const char* v = std::getenv(name);
  return (v && *v) ? v : nullptr;
}

inline bool HiddenTestAllowed() {
  static const bool allowed = []() {
    const char* nonint = EnvStr("R3HD_NONINTRUSIVE");
    if (!nonint || std::strcmp(nonint, "1") != 0) return true;
    const char* ht = EnvStr("R3HD_EXP_FRAMEGEN_HIDDEN_TEST");
    return ht && std::strcmp(ht, "1") == 0;
  }();
  return allowed;
}

inline r3hd_rate::HybridSelection HybridConfig() {
  static r3hd_live::Presented<r3hd_rate::HybridSelection> sel;  // G6-P221 (D-450)
  return sel.Get([]() {
    if (!HiddenTestAllowed()) {
      r3hd_rate::HybridSelection off{};
      off.kind = r3hd_rate::HybridOutput::kRefused;
      off.reason = "nonintrusive";
      return off;
    }
    return r3hd_rate::SelectHybridOutputFromEnv();
  });
}

inline bool Enabled() {
  static r3hd_live::Presented<bool> on;
  return on.Get([]() {
    if (!HiddenTestAllowed()) return false;
    const auto sel = HybridConfig();
    if (sel.kind == r3hd_rate::HybridOutput::kRefused) return false;
    if (sel.kind == r3hd_rate::HybridOutput::kPublished120) return true;
    if (sel.kind == r3hd_rate::HybridOutput::kHybrid) return false;
    return r3hd_live::Env("R3HD_EXP_FRAMEGEN").text() == "1";
  });
}

inline bool HybridEnabled() {
  static r3hd_live::Presented<bool> on;
  return on.Get([]() {
    if (!HiddenTestAllowed()) return false;
    const auto sel = HybridConfig();
    if (sel.kind == r3hd_rate::HybridOutput::kHybrid) return true;
    if (sel.kind != r3hd_rate::HybridOutput::kNotRequested) return false;
    return r3hd_live::Env("R3HD_EXP_FRAMEGEN").text() == "hybrid" &&
           r3hd_live::Env("R3HD_EXP_NATIVE_FPS").text() == "120";
  });
}

inline double HybridSourceHz() {
  const auto sel = HybridConfig();
  if (sel.Active()) return sel.SourceHz();
  return HybridEnabled() ? 120.0 : 60.0;
}

inline double HybridOutputHz() {
  const auto sel = HybridConfig();
  if (sel.Active()) return double(sel.output_fps);
  return HybridEnabled() ? 240.0 : 120.0;
}

inline Mode SelectedMode() {
  static const Mode m = []() {
    const char* s = EnvStr("R3HD_EXP_FRAMEGEN_MODE");
    if (s) {
      if (std::strcmp(s, "hold") == 0) return Mode::kHold;
      if (std::strcmp(s, "blend") == 0) return Mode::kBlend;
    }
    return Mode::kFlow;
  }();
  return m;
}

struct SourceFrame {
  uint64_t seq = 0;
  std::chrono::steady_clock::time_point published{};
  uint32_t scene = 0;
};

struct SynthCB {
  uint32_t full_w, full_h;
  uint32_t dst_w, dst_h;
  uint32_t src_w, src_h;
  uint32_t search_radius, use_prior;
  uint32_t synth_mode;
  float cut_threshold, hud_threshold;
  float mv_scale;
};
static_assert(sizeof(SynthCB) == 48, "SynthCB push constant must be 48 bytes");

struct Summary {
  uint64_t window = 0;
  uint64_t orig_presents = 0;
  uint64_t mid_presents = 0;
  uint64_t mid_skipped_budget = 0;
  uint64_t mid_skipped_cadence = 0;
  uint64_t mid_superseded = 0;
  int64_t gpu_p50_us = 0;
  int64_t gpu_p95_us = 0;
  int64_t gpu_max_us = 0;
  int64_t interval_p50_us = 0;
  int64_t interval_p95_us = 0;
  int64_t cpu_p50_us = 0;
  int64_t cpu_p95_us = 0;
  uint32_t static_hud_pct = 0;
  uint32_t fallback_pct = 0;
  uint32_t warp_mae_x100 = 0;
  uint32_t vsync_limited = 0;
  uint32_t budget_locked = 0;
};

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
  static constexpr int64_t kCadenceMinUs = 10000;
  static constexpr int64_t kCadenceMaxUs = 22000;
  static constexpr uint32_t kCadenceLockFrames = 8;

  explicit GuardState(double source_hz = 60.0)
      : hybrid_(source_hz != 60.0),
        source_period_us_(1000000.0 / source_hz),
        guest_dt_ema_us_(source_period_us_) {}

  double HybridHalfTargetUs() const {
    return std::clamp(guest_dt_ema_us_ * 0.5, source_period_us_ * 0.5, source_period_us_ * 0.625);
  }
  double MaxSourceAgeUs() const { return std::min(2500.0, source_period_us_ * 0.30); }
  double GpuLimitUs() const {
    return hybrid_ ? std::min(kMaxSynthGpuBudgetUs, source_period_us_ * 0.35) : kMaxSynthGpuBudgetUs;
  }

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
  bool budget_locked_ = false;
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

  bool RecordGuestCadence(bool consecutive, bool has_prev, int64_t guest_dt_us) {
    const double min_us = hybrid_ ? source_period_us_ * 0.75 : double(kCadenceMinUs);
    const double max_us = hybrid_ ? source_period_us_ * 1.25 : double(kCadenceMaxUs);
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
    lead_us_ = std::clamp(lead_us_ + (double(actual_mid_to_orig_us) - target_half) * 0.125, 0.0, 1200.0);
  }

  void RecordGpuSample(double us) {
    const double limit = GpuLimitUs();
    if (!hybrid_ && warmup_samples_ < kWarmupSamples) {
      ++warmup_samples_;
      if (us <= limit) {
        gpu_ring_[gpu_ring_pos_ % 8] = us;
        gpu_ring_pos_ = (gpu_ring_pos_ + 1) % 8;
        gpu_ring_cnt_ = std::min(gpu_ring_cnt_ + 1u, 8u);
      }
      return;
    }
    gpu_ring_[gpu_ring_pos_ % 8] = us;
    gpu_ring_pos_ = (gpu_ring_pos_ + 1) % 8;
    gpu_ring_cnt_ = std::min(gpu_ring_cnt_ + 1u, 8u);
    double w = 0.0;
    for (uint32_t k = 0; k < gpu_ring_cnt_; ++k) w = std::max(w, gpu_ring_[k]);
    recent_gpu_worst_us_ = w;
    if (us > limit) {
      ++budget_overrun_strikes_;
      clean_midpoints_ = 0;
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
    return true;
  }

  void RecordPresentInterval(bool vsync_on, bool was_mid_to_orig, int64_t interval_us) {
    if (!vsync_on) return ResetVsyncGuard();
    if (was_mid_to_orig) RecordVsyncPair(interval_us);
  }
};

struct ImageRes {
  VkImage image = VK_NULL_HANDLE;
  VkDeviceMemory memory = VK_NULL_HANDLE;
  VkImageView view = VK_NULL_HANDLE;
  VkFormat format = VK_FORMAT_UNDEFINED;
  uint32_t width = 0;
  uint32_t height = 0;
};

struct BufferRes {
  VkBuffer buffer = VK_NULL_HANDLE;
  VkDeviceMemory memory = VK_NULL_HANDLE;
  void* mapped = nullptr;
};

class VulkanEngine {
 public:
  static constexpr uint32_t kQuerySlots = 8;
  static constexpr uint32_t kNumPasses = 14;
  static constexpr VkFormat kGuestFormat = VK_FORMAT_A2B10G10R10_UNORM_PACK32;
  static constexpr VkFormat kSynthFormat = VK_FORMAT_R8G8B8A8_UNORM;
  static constexpr VkFormat kLumaFormat = VK_FORMAT_R8_UNORM;
  static constexpr VkFormat kFlowFormat = VK_FORMAT_R16G16_SFLOAT;

  VulkanEngine() : guard_(HybridEnabled() ? HybridSourceHz() : 60.0) {}
  ~VulkanEngine() { Shutdown(); }

  VulkanEngine(const VulkanEngine&) = delete;
  VulkanEngine& operator=(const VulkanEngine&) = delete;

  int64_t PrewarmPipelines(const rex::ui::vulkan::VulkanDevice* vulkan_device,
                           VkDescriptorSetLayout presenter_sampled_layout) {
    if (pipelines_ready_ || failed_) return 0;
    const auto t0 = std::chrono::steady_clock::now();
    vulkan_device_ = vulkan_device;
    presenter_sampled_layout_ = presenter_sampled_layout;
    if (!InitPipelines()) {
      failed_ = true;
      return -1;
    }
    pipelines_ready_ = true;
    return std::chrono::duration_cast<std::chrono::microseconds>(
               std::chrono::steady_clock::now() - t0)
        .count();
  }

  void StartPacer(std::function<void()> wake_fn) {
    if (pacer_running_.exchange(true)) return;
    wake_fn_ = std::move(wake_fn);
    pacer_thread_ = std::thread([this]() { PacerLoop(); });
  }

  void StopPacer() {
    if (!pacer_running_.exchange(false)) return;
    {
      std::lock_guard<std::mutex> lk(pacer_mtx_);
      pacer_armed_ = false;
    }
    pacer_cv_.notify_all();
    if (pacer_thread_.joinable()) pacer_thread_.join();
  }

  // G6-P221 (D-450): see the Direct3D 12 engine.
  void RearmGuard() {
    const double hz = HybridEnabled() ? HybridSourceHz() : 60.0;
    if (guard_.source_period_us_ == 1000000.0 / hz) return;
    std::destroy_at(&guard_);
    std::construct_at(&guard_, hz);
  }

  void Shutdown() {
    StopPacer();
    ReleaseWorkspace();
    ReleasePipelines();
    pipelines_ready_ = false;
    failed_ = false;
    room_.Made();
    vulkan_device_ = nullptr;
    guard_.ResetVsyncGuard();
    watch_.Reset();
    r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kOff);
  }

  r3hd_live::FrameGenWatch watch_;  // G6-P228 (D-457)

  void InvalidateHistory() {
    has_prev_ = false;
    pending_orig_ = false;
    CancelPacer();
    guard_.ResetCadenceLock();
  }

  void NotePresentDone(bool vsync_on) {
    const auto now = std::chrono::steady_clock::now();
    if (has_last_present_done_) {
      const int64_t dt_us =
          std::chrono::duration_cast<std::chrono::microseconds>(now - last_present_done_tp_).count();
      if (current_present_is_deferred_orig_) {
        guard_.UpdateLeadUs(dt_us);
        guard_.RecordPresentInterval(vsync_on, true, dt_us);
      }
    }
    last_present_done_tp_ = now;
    has_last_present_done_ = true;
  }

  // Returns a VkDescriptorSet (matching VulkanPresenter's guest_output_sampled_image_descriptor_set_layout_)
  // to bind instead of the default guest_output descriptor set, or VK_NULL_HANDLE to pass through unchanged.
  VkDescriptorSet OnPaint(VkCommandBuffer cb, VkImage guest_image, uint32_t gw, uint32_t gh,
                          const SourceFrame& source, uint64_t current_paint_sub,
                          uint64_t completed_paint_sub, bool vsync_enabled,
                          const std::function<void()>& await_gpu_idle,
                          bool& summary_ready_out, Summary& summary_out) {
    summary_ready_out = false;
    if (failed_) r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kFailed);
    if (failed_ || !pipelines_ready_ || !vulkan_device_) return VK_NULL_HANDLE;
    if (gw < 64 || gh < 64) return VK_NULL_HANDLE;

    const auto cpu_start = std::chrono::steady_clock::now();
    const bool hybrid = HybridEnabled();
    const uint64_t guest_seq = source.seq;

    HarvestGpuTimers(completed_paint_sub);

    const auto now = std::chrono::steady_clock::now();
    if (has_last_present_) {
      int64_t dt_us = std::chrono::duration_cast<std::chrono::microseconds>(now - last_present_tp_).count();
      if (dt_us > 0 && dt_us < 200000) interval_samples_.push_back(dt_us);
    }
    last_present_tp_ = now;
    has_last_present_ = true;

    if (gw != w_ || gh != h_) {
      if (!room_.Try(gw, gh, now)) {
        r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kFailed);
        return VK_NULL_HANDLE;
      }
      await_gpu_idle();
      ReleaseWorkspace();
      InvalidateHistory();
      if (r3hd_rate::Room::Refused() || !InitWorkspace(gw, gh)) {
        ReleaseWorkspace();
        room_.Failed(gw, gh, now);
        return VK_NULL_HANDLE;
      }
      room_.Made();
      last_guest_seq_ = 0;
      query_valid_.fill(false);
      guard_.ResetForResolutionChange();
    }

    if (!workspace_layouts_init_) {
      InitWorkspaceLayouts(cb);
      workspace_layouts_init_ = true;
    }

    auto record_cpu = [&]() {
      int64_t cpu_us = std::chrono::duration_cast<std::chrono::microseconds>(
                           std::chrono::steady_clock::now() - cpu_start)
                           .count();
      if (cpu_us >= 0) cpu_samples_.push_back(cpu_us);
    };

    // Case 1: Pacer woke us to present the deferred real original frame F_k.
    if (pending_orig_ && guest_seq == last_guest_seq_) {
      pending_orig_ = false;
      CancelPacer();
      std::swap(prev_idx_, curr_idx_);
      has_prev_ = true;
      ++orig_presents_;
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = true;
      record_cpu();
      MaybeFlushSummary(summary_ready_out, summary_out);
      return present_sets_[prev_idx_];
    }

    // Case 2: Redundant repaint with no new guest frame -> show latest history.
    if (guest_seq == last_guest_seq_) {
      current_present_is_mid_ = false;
      current_present_is_deferred_orig_ = false;
      return has_prev_ ? present_sets_[prev_idx_] : VK_NULL_HANDLE;
    }

    // Case 3: New guest frame arrived.
    if (pending_orig_) {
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

    const bool scene_ok = r3hd_fg::CompatibleScenes(last_source_scene_, source.scene);
    const bool cadence_ok = guard_.RecordGuestCadence(consecutive, has_prev_, guest_dt_us);
    if (has_prev_ && last_source_scene_ != source.scene) {
      REXLOG_INFO("R3HD_FG scene_boundary source={} from={} to={} dt_us={} adjacent={} cadence={}",
                  guest_seq, last_source_scene_, source.scene, guest_dt_us, consecutive, cadence_ok);
    }
    last_source_scene_ = source.scene;

    const int64_t source_age_us =
        std::chrono::duration_cast<std::chrono::microseconds>(now - guest_tp).count();
    const uint32_t qslot = query_cursor_ % kQuerySlots;
    const bool budget_ok =
        guard_.CheckBudgetAndTick() &&
        (!hybrid || (!vsync_enabled && source_age_us >= 0 &&
                     double(source_age_us) < guard_.MaxSourceAgeUs() && !query_valid_[qslot]));

    // Copy immutable guest_image -> history_[curr_idx_].
    CopyGuestToHistory(cb, guest_image, history_[curr_idx_].image);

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
      return present_sets_[prev_idx_];
    }

    // ADMITTED: Synthesize Mid(history_[prev_idx_], history_[curr_idx_]) -> synth_out_.
    const auto& dfn = vulkan_device_->functions();
    const uint32_t orientation = prev_idx_;

    ++query_cursor_;
    query_sub_[qslot] = current_paint_sub;
    query_valid_[qslot] = true;

    if (timestamp_pool_ != VK_NULL_HANDLE && pfn_vkCmdWriteTimestamp_) {
      dfn.vkCmdResetQueryPool(cb, timestamp_pool_, qslot * 2, 2);
      pfn_vkCmdWriteTimestamp_(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, timestamp_pool_, qslot * 2);
    }

    // Transition synth_out_ from SHADER_READ_ONLY_OPTIMAL -> GENERAL for compute write.
    CmdImageBarrier(cb, synth_out_.image, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
                    VK_IMAGE_LAYOUT_GENERAL, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
                    VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_ACCESS_SHADER_READ_BIT,
                    VK_ACCESS_SHADER_WRITE_BIT);

    RecordSynthesis(cb, uint32_t(SelectedMode()), orientation);

    // Transition synth_out_ from GENERAL -> SHADER_READ_ONLY_OPTIMAL for presenter draw.
    CmdImageBarrier(cb, synth_out_.image, VK_IMAGE_LAYOUT_GENERAL,
                    VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
                    VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
                    VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT);

    // Copy 16-byte quality stats to host-visible readback buffer slot.
    {
      VkBufferMemoryBarrier bb{};
      bb.sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
      bb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
      bb.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
      bb.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      bb.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      bb.buffer = qual_buf_.buffer;
      bb.offset = 0;
      bb.size = 16;
      dfn.vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                               VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 1, &bb, 0, nullptr);
      VkBufferCopy region{};
      region.srcOffset = 0;
      region.dstOffset = qslot * 16;
      region.size = 16;
      dfn.vkCmdCopyBuffer(cb, qual_buf_.buffer, readback_buf_.buffer, 1, &region);
    }

    if (timestamp_pool_ != VK_NULL_HANDLE && pfn_vkCmdWriteTimestamp_) {
      pfn_vkCmdWriteTimestamp_(cb, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, timestamp_pool_,
                               qslot * 2 + 1);
    }

    pending_orig_ = true;
    const int64_t half_delay_us = guard_.ComputeHalfDelayUs();
    pending_due_ = now + std::chrono::microseconds(half_delay_us);
    ArmPacer(pending_due_);
    ++mid_presents_;
    current_present_is_mid_ = true;
    current_present_is_deferred_orig_ = false;
    record_cpu();
    MaybeFlushSummary(summary_ready_out, summary_out);
    return present_sets_[2];
  }

  Summary CurrentTotals() const {
    Summary s{};
    s.window = window_idx_;
    s.orig_presents = total_orig_ + orig_presents_;
    s.mid_presents = total_mid_ + mid_presents_;
    s.mid_skipped_budget = total_skip_budget_ + mid_skipped_budget_;
    s.mid_skipped_cadence = total_skip_cadence_ + mid_skipped_cadence_;
    s.mid_superseded = total_superseded_ + mid_superseded_;
    s.vsync_limited = guard_.vsync_refresh_limited_ ? 1u : 0u;
    s.budget_locked = guard_.budget_locked_ ? 1u : 0u;
    return s;
  }

 private:
  static int64_t PacerSpinUs() {
    static const int64_t v = []() {
      const char* s = EnvStr("R3HD_FG_SPIN_US");
      long parsed = s ? std::atol(s) : 800;
      return int64_t(std::clamp<long>(parsed, 0, 2000));
    }();
    return v;
  }

  void ArmPacer(std::chrono::steady_clock::time_point due) {
    {
      std::lock_guard<std::mutex> lk(pacer_mtx_);
      pacer_due_ = due;
      pacer_armed_ = true;
    }
    pacer_cv_.notify_one();
  }

  void CancelPacer() {
    std::lock_guard<std::mutex> lk(pacer_mtx_);
    pacer_armed_ = false;
  }

  void PacerLoop() {
    const auto spin_us = std::chrono::microseconds(PacerSpinUs());
    std::unique_lock<std::mutex> lk(pacer_mtx_);
    while (pacer_running_.load(std::memory_order_acquire)) {
      if (!pacer_armed_) {
        pacer_cv_.wait(lk, [this]() {
          return !pacer_running_.load(std::memory_order_acquire) || pacer_armed_;
        });
        continue;
      }
      const auto due = pacer_due_;
      const auto wake_at = due - spin_us;
      if (std::chrono::steady_clock::now() < wake_at) {
        pacer_cv_.wait_until(lk, wake_at, [this, due]() {
          return !pacer_running_.load(std::memory_order_acquire) || !pacer_armed_ ||
                 pacer_due_ != due;
        });
        if (!pacer_running_.load(std::memory_order_acquire) || !pacer_armed_ || pacer_due_ != due) {
          continue;
        }
      }
      lk.unlock();
      while (std::chrono::steady_clock::now() < due &&
             pacer_running_.load(std::memory_order_acquire)) {
        std::this_thread::yield();
      }
      lk.lock();
      if (pacer_running_.load(std::memory_order_acquire) && pacer_armed_ && pacer_due_ == due) {
        pacer_armed_ = false;
        auto fn = wake_fn_;
        lk.unlock();
        if (fn) fn();
        lk.lock();
      }
    }
  }

  void CmdImageBarrier(VkCommandBuffer cb, VkImage img, VkImageLayout old_layout,
                       VkImageLayout new_layout, VkPipelineStageFlags src_stage,
                       VkPipelineStageFlags dst_stage, VkAccessFlags src_access,
                       VkAccessFlags dst_access) const {
    VkImageMemoryBarrier b{};
    b.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    b.srcAccessMask = src_access;
    b.dstAccessMask = dst_access;
    b.oldLayout = old_layout;
    b.newLayout = new_layout;
    b.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    b.image = img;
    b.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    b.subresourceRange.baseMipLevel = 0;
    b.subresourceRange.levelCount = 1;
    b.subresourceRange.baseArrayLayer = 0;
    b.subresourceRange.layerCount = 1;
    vulkan_device_->functions().vkCmdPipelineBarrier(cb, src_stage, dst_stage, 0, 0, nullptr, 0,
                                                     nullptr, 1, &b);
  }

  void CopyGuestToHistory(VkCommandBuffer cb, VkImage guest_img, VkImage hist_img) const {
    const auto& dfn = vulkan_device_->functions();
    VkImageMemoryBarrier pre[2]{};
    pre[0].sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    pre[0].srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
    pre[0].dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    pre[0].oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    pre[0].newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    pre[0].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    pre[0].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    pre[0].image = guest_img;
    pre[0].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};

    pre[1].sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
    pre[1].srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
    pre[1].dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    pre[1].oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    pre[1].newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    pre[1].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    pre[1].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    pre[1].image = hist_img;
    pre[1].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};

    dfn.vkCmdPipelineBarrier(
        cb, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
        VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 2, pre);

    VkImageCopy region{};
    region.srcSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    region.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    region.extent = {w_, h_, 1};
    pfn_vkCmdCopyImage_(cb, guest_img, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, hist_img,
                        VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region);

    VkImageMemoryBarrier post[2] = {pre[0], pre[1]};
    post[0].srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
    post[0].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
    post[0].oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    post[0].newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;

    post[1].srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    post[1].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
    post[1].oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    post[1].newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;

    dfn.vkCmdPipelineBarrier(
        cb, VK_PIPELINE_STAGE_TRANSFER_BIT,
        VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr,
        0, nullptr, 2, post);
  }

  void InitWorkspaceLayouts(VkCommandBuffer cb) const {
    const auto& dfn = vulkan_device_->functions();
    std::vector<VkImageMemoryBarrier> bs;
    auto add = [&](VkImage img, VkImageLayout dst_layout, VkPipelineStageFlags dst_stage,
                   VkAccessFlags dst_access) {
      VkImageMemoryBarrier b{};
      b.sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
      b.srcAccessMask = 0;
      b.dstAccessMask = dst_access;
      b.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
      b.newLayout = dst_layout;
      b.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      b.image = img;
      b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
      bs.push_back(b);
      (void)dst_stage;
    };
    add(history_[0].image, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
        VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_ACCESS_SHADER_READ_BIT);
    add(history_[1].image, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
        VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_ACCESS_SHADER_READ_BIT);
    add(synth_out_.image, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
        VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, VK_ACCESS_SHADER_READ_BIT);
    VkImage gen_imgs[] = {luma0_2_.image,       luma1_2_.image,      luma0_4_.image,
                          luma1_4_.image,       luma0_8_.image,      luma1_8_.image,
                          mv_fwd_8_.image,      mv_bwd_8_.image,     mv_fwd_4_.image,
                          mv_bwd_4_.image,      mv_fwd_2_.image,     mv_bwd_2_.image,
                          mv_fwd_smooth_.image, mv_bwd_smooth_.image};
    for (VkImage img : gen_imgs) {
      add(img, VK_IMAGE_LAYOUT_GENERAL, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
          VK_ACCESS_SHADER_WRITE_BIT);
    }
    dfn.vkCmdPipelineBarrier(
        cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
        VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, 0, 0, nullptr,
        0, nullptr, uint32_t(bs.size()), bs.data());
  }

  bool InitPipelines() {
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();

    VkSamplerCreateInfo sci{};
    sci.sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO;
    sci.magFilter = VK_FILTER_LINEAR;
    sci.minFilter = VK_FILTER_LINEAR;
    sci.mipmapMode = VK_SAMPLER_MIPMAP_MODE_NEAREST;
    sci.addressModeU = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    sci.addressModeV = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    sci.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
    if (dfn.vkCreateSampler(dev, &sci, nullptr, &linear_sampler_) != VK_SUCCESS) return false;

    VkDescriptorSetLayoutBinding bindings[8]{};
    for (uint32_t i = 0; i < 4; ++i) {
      bindings[i].binding = i;
      bindings[i].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
      bindings[i].descriptorCount = 1;
      bindings[i].stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
    }
    for (uint32_t i = 4; i < 6; ++i) {
      bindings[i].binding = i;
      bindings[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
      bindings[i].descriptorCount = 1;
      bindings[i].stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
    }
    for (uint32_t i = 6; i < 8; ++i) {
      bindings[i].binding = i;
      bindings[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
      bindings[i].descriptorCount = 1;
      bindings[i].stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
    }
    VkDescriptorSetLayoutCreateInfo dsl_ci{};
    dsl_ci.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO;
    dsl_ci.bindingCount = 8;
    dsl_ci.pBindings = bindings;
    if (dfn.vkCreateDescriptorSetLayout(dev, &dsl_ci, nullptr, &cs_set_layout_) != VK_SUCCESS) {
      return false;
    }

    VkPushConstantRange pcr{};
    pcr.stageFlags = VK_SHADER_STAGE_COMPUTE_BIT;
    pcr.offset = 0;
    pcr.size = sizeof(SynthCB);
    VkPipelineLayoutCreateInfo pl_ci{};
    pl_ci.sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO;
    pl_ci.setLayoutCount = 1;
    pl_ci.pSetLayouts = &cs_set_layout_;
    pl_ci.pushConstantRangeCount = 1;
    pl_ci.pPushConstantRanges = &pcr;
    if (dfn.vkCreatePipelineLayout(dev, &pl_ci, nullptr, &cs_pipe_layout_) != VK_SUCCESS) {
      return false;
    }

    luma_init_pipe_ = rex::ui::vulkan::util::CreateComputePipeline(
        vulkan_device_, cs_pipe_layout_, shaders::k_luma_downsample_init_cs,
        shaders::k_luma_downsample_init_cs_size);
    luma_down_pipe_ = rex::ui::vulkan::util::CreateComputePipeline(
        vulkan_device_, cs_pipe_layout_, shaders::k_luma_downsample_2x_cs,
        shaders::k_luma_downsample_2x_cs_size);
    block_match_pipe_ = rex::ui::vulkan::util::CreateComputePipeline(
        vulkan_device_, cs_pipe_layout_, shaders::k_block_match_cs,
        shaders::k_block_match_cs_size);
    flow_smooth_pipe_ = rex::ui::vulkan::util::CreateComputePipeline(
        vulkan_device_, cs_pipe_layout_, shaders::k_flow_smooth_cs,
        shaders::k_flow_smooth_cs_size);
    synth_pipe_ = rex::ui::vulkan::util::CreateComputePipeline(
        vulkan_device_, cs_pipe_layout_, shaders::k_synthesize_midpoint_cs,
        shaders::k_synthesize_midpoint_cs_size);
    if (!luma_init_pipe_ || !luma_down_pipe_ || !block_match_pipe_ || !flow_smooth_pipe_ ||
        !synth_pipe_) {
      return false;
    }

    const auto& ifn = vulkan_device_->vulkan_instance()->functions();
    pfn_vkCmdCopyImage_ = reinterpret_cast<PFN_vkCmdCopyImage>(
        ifn.vkGetDeviceProcAddr(dev, "vkCmdCopyImage"));
    pfn_vkCmdFillBuffer_ = reinterpret_cast<PFN_vkCmdFillBuffer>(
        ifn.vkGetDeviceProcAddr(dev, "vkCmdFillBuffer"));
    pfn_vkCmdWriteTimestamp_ = reinterpret_cast<PFN_vkCmdWriteTimestamp>(
        ifn.vkGetDeviceProcAddr(dev, "vkCmdWriteTimestamp"));
    pfn_vkGetQueryPoolResults_ = reinterpret_cast<PFN_vkGetQueryPoolResults>(
        ifn.vkGetDeviceProcAddr(dev, "vkGetQueryPoolResults"));
    if (!pfn_vkCmdCopyImage_ || !pfn_vkCmdFillBuffer_) return false;

    VkPhysicalDeviceProperties phys_props{};
    ifn.vkGetPhysicalDeviceProperties(vulkan_device_->physical_device(), &phys_props);
    timestamp_period_ns_ = phys_props.limits.timestampPeriod;
    if (timestamp_period_ns_ > 0.0f && pfn_vkCmdWriteTimestamp_ && pfn_vkGetQueryPoolResults_) {
      VkQueryPoolCreateInfo qci{};
      qci.sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO;
      qci.queryType = VK_QUERY_TYPE_TIMESTAMP;
      qci.queryCount = kQuerySlots * 2;
      if (dfn.vkCreateQueryPool(dev, &qci, nullptr, &timestamp_pool_) != VK_SUCCESS) {
        timestamp_pool_ = VK_NULL_HANDLE;
      }
    }
    return true;
  }

  void ReleasePipelines() {
    if (!vulkan_device_) return;
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();
    auto dp = [&](VkPipeline& p) {
      if (p) { dfn.vkDestroyPipeline(dev, p, nullptr); p = VK_NULL_HANDLE; }
    };
    dp(luma_init_pipe_);
    dp(luma_down_pipe_);
    dp(block_match_pipe_);
    dp(flow_smooth_pipe_);
    dp(synth_pipe_);
    if (timestamp_pool_) {
      dfn.vkDestroyQueryPool(dev, timestamp_pool_, nullptr);
      timestamp_pool_ = VK_NULL_HANDLE;
    }
    if (cs_pipe_layout_) {
      dfn.vkDestroyPipelineLayout(dev, cs_pipe_layout_, nullptr);
      cs_pipe_layout_ = VK_NULL_HANDLE;
    }
    if (cs_set_layout_) {
      dfn.vkDestroyDescriptorSetLayout(dev, cs_set_layout_, nullptr);
      cs_set_layout_ = VK_NULL_HANDLE;
    }
    if (linear_sampler_) {
      dfn.vkDestroySampler(dev, linear_sampler_, nullptr);
      linear_sampler_ = VK_NULL_HANDLE;
    }
  }

  bool CreateImage(uint32_t w, uint32_t h, VkFormat fmt, VkImageUsageFlags usage, ImageRes& out) {
    VkImageCreateInfo ici{};
    ici.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
    ici.imageType = VK_IMAGE_TYPE_2D;
    ici.format = fmt;
    ici.extent = {w, h, 1};
    ici.mipLevels = 1;
    ici.arrayLayers = 1;
    ici.samples = VK_SAMPLE_COUNT_1_BIT;
    ici.tiling = VK_IMAGE_TILING_OPTIMAL;
    ici.usage = usage;
    ici.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    if (!rex::ui::vulkan::util::CreateDedicatedAllocationImage(
            vulkan_device_, ici, rex::ui::vulkan::util::MemoryPurpose::kDeviceLocal, out.image,
            out.memory)) {
      return false;
    }
    VkImageViewCreateInfo ivci{};
    ivci.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;
    ivci.image = out.image;
    ivci.viewType = VK_IMAGE_VIEW_TYPE_2D;
    ivci.format = fmt;
    ivci.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    if (vulkan_device_->functions().vkCreateImageView(vulkan_device_->device(), &ivci, nullptr,
                                                      &out.view) != VK_SUCCESS) {
      return false;
    }
    out.format = fmt;
    out.width = w;
    out.height = h;
    return true;
  }

  void DestroyImage(ImageRes& r) {
    if (!vulkan_device_) return;
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();
    if (r.view) { dfn.vkDestroyImageView(dev, r.view, nullptr); r.view = VK_NULL_HANDLE; }
    if (r.image) { dfn.vkDestroyImage(dev, r.image, nullptr); r.image = VK_NULL_HANDLE; }
    if (r.memory) { dfn.vkFreeMemory(dev, r.memory, nullptr); r.memory = VK_NULL_HANDLE; }
    r.width = r.height = 0;
  }

  bool CreateBuffer(VkDeviceSize sz, VkBufferUsageFlags usage,
                    rex::ui::vulkan::util::MemoryPurpose purpose, BufferRes& out, bool map) {
    if (!rex::ui::vulkan::util::CreateDedicatedAllocationBuffer(vulkan_device_, sz, usage, purpose,
                                                                out.buffer, out.memory)) {
      return false;
    }
    if (map) {
      if (vulkan_device_->functions().vkMapMemory(vulkan_device_->device(), out.memory, 0, sz, 0,
                                                  &out.mapped) != VK_SUCCESS) {
        return false;
      }
      std::memset(out.mapped, 0, size_t(sz));
    }
    return true;
  }

  void DestroyBuffer(BufferRes& b) {
    if (!vulkan_device_) return;
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();
    if (b.mapped && b.memory) {
      dfn.vkUnmapMemory(dev, b.memory);
      b.mapped = nullptr;
    }
    if (b.buffer) { dfn.vkDestroyBuffer(dev, b.buffer, nullptr); b.buffer = VK_NULL_HANDLE; }
    if (b.memory) { dfn.vkFreeMemory(dev, b.memory, nullptr); b.memory = VK_NULL_HANDLE; }
  }

  bool InitWorkspace(uint32_t full_w, uint32_t full_h) {
    w_ = full_w;
    h_ = full_h;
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

    const VkImageUsageFlags hist_u = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    const VkImageUsageFlags rw_u = VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;

    if (!CreateImage(w_, h_, kGuestFormat, hist_u, history_[0]) ||
        !CreateImage(w_, h_, kGuestFormat, hist_u, history_[1]) ||
        !CreateImage(w_, h_, kSynthFormat, rw_u, synth_out_) ||
        !CreateImage(w2_, h2_, kLumaFormat, rw_u, luma0_2_) ||
        !CreateImage(w2_, h2_, kLumaFormat, rw_u, luma1_2_) ||
        !CreateImage(w4_, h4_, kLumaFormat, rw_u, luma0_4_) ||
        !CreateImage(w4_, h4_, kLumaFormat, rw_u, luma1_4_) ||
        !CreateImage(w8_, h8_, kLumaFormat, rw_u, luma0_8_) ||
        !CreateImage(w8_, h8_, kLumaFormat, rw_u, luma1_8_) ||
        !CreateImage(fw8_, fh8_, kFlowFormat, rw_u, mv_fwd_8_) ||
        !CreateImage(fw8_, fh8_, kFlowFormat, rw_u, mv_bwd_8_) ||
        !CreateImage(fw4_, fh4_, kFlowFormat, rw_u, mv_fwd_4_) ||
        !CreateImage(fw4_, fh4_, kFlowFormat, rw_u, mv_bwd_4_) ||
        !CreateImage(fw2_, fh2_, kFlowFormat, rw_u, mv_fwd_2_) ||
        !CreateImage(fw2_, fh2_, kFlowFormat, rw_u, mv_bwd_2_) ||
        !CreateImage(fw2_, fh2_, kFlowFormat, rw_u, mv_fwd_smooth_) ||
        !CreateImage(fw2_, fh2_, kFlowFormat, rw_u, mv_bwd_smooth_)) {
      return false;
    }

    const VkBufferUsageFlags ssbo_u = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT |
                                      VK_BUFFER_USAGE_TRANSFER_DST_BIT |
                                      VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
    if (!CreateBuffer(64, ssbo_u, rex::ui::vulkan::util::MemoryPurpose::kDeviceLocal, stats_buf_,
                      false) ||
        !CreateBuffer(64, ssbo_u, rex::ui::vulkan::util::MemoryPurpose::kDeviceLocal, qual_buf_,
                      false) ||
        !CreateBuffer(kQuerySlots * 16, VK_BUFFER_USAGE_TRANSFER_DST_BIT,
                      rex::ui::vulkan::util::MemoryPurpose::kReadback, readback_buf_, true)) {
      return false;
    }

    // Descriptor pool for 14 compute pass sets + 3 presenter sampled-image sets.
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();
    VkDescriptorPoolSize pool_sizes[4]{};
    pool_sizes[0] = {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, kNumPasses * 4};
    pool_sizes[1] = {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, kNumPasses * 2};
    pool_sizes[2] = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, kNumPasses * 2};
    pool_sizes[3] = {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 3};
    VkDescriptorPoolCreateInfo dpci{};
    dpci.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO;
    dpci.maxSets = kNumPasses + 3;
    dpci.poolSizeCount = 4;
    dpci.pPoolSizes = pool_sizes;
    if (dfn.vkCreateDescriptorPool(dev, &dpci, nullptr, &desc_pool_) != VK_SUCCESS) return false;

    std::array<VkDescriptorSetLayout, kNumPasses> cs_layouts;
    cs_layouts.fill(cs_set_layout_);
    VkDescriptorSetAllocateInfo dsai{};
    dsai.sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO;
    dsai.descriptorPool = desc_pool_;
    dsai.descriptorSetCount = kNumPasses;
    dsai.pSetLayouts = cs_layouts.data();
    if (dfn.vkAllocateDescriptorSets(dev, &dsai, cs_sets_.data()) != VK_SUCCESS) return false;

    std::array<VkDescriptorSetLayout, 3> ps_layouts = {
        presenter_sampled_layout_, presenter_sampled_layout_, presenter_sampled_layout_};
    dsai.descriptorSetCount = 3;
    dsai.pSetLayouts = ps_layouts.data();
    if (dfn.vkAllocateDescriptorSets(dev, &dsai, present_sets_.data()) != VK_SUCCESS) return false;

    PopulateDescriptors();
    workspace_layouts_init_ = false;
    return true;
  }

  void ReleaseWorkspace() {
    if (!vulkan_device_) return;
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();
    if (desc_pool_) {
      dfn.vkDestroyDescriptorPool(dev, desc_pool_, nullptr);
      desc_pool_ = VK_NULL_HANDLE;
    }
    cs_sets_.fill(VK_NULL_HANDLE);
    present_sets_.fill(VK_NULL_HANDLE);
    DestroyBuffer(stats_buf_);
    DestroyBuffer(qual_buf_);
    DestroyBuffer(readback_buf_);
    DestroyImage(history_[0]);
    DestroyImage(history_[1]);
    DestroyImage(synth_out_);
    DestroyImage(luma0_2_); DestroyImage(luma1_2_);
    DestroyImage(luma0_4_); DestroyImage(luma1_4_);
    DestroyImage(luma0_8_); DestroyImage(luma1_8_);
    DestroyImage(mv_fwd_8_); DestroyImage(mv_bwd_8_);
    DestroyImage(mv_fwd_4_); DestroyImage(mv_bwd_4_);
    DestroyImage(mv_fwd_2_); DestroyImage(mv_bwd_2_);
    DestroyImage(mv_fwd_smooth_); DestroyImage(mv_bwd_smooth_);
    w_ = h_ = 0;
    workspace_layouts_init_ = false;
  }

  void PopulateDescriptors() {
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();

    auto write_pass = [&](uint32_t pass, VkImageView s0, VkImageView s1, VkImageView s2,
                          VkImageView s3, VkImageView u0, VkImageView u1) {
      VkDescriptorImageInfo si[4]{};
      VkImageView sviews[4] = {s0 ? s0 : history_[0].view, s1 ? s1 : history_[0].view,
                               s2 ? s2 : mv_fwd_8_.view, s3 ? s3 : mv_bwd_8_.view};
      for (uint32_t i = 0; i < 4; ++i) {
        si[i] = {linear_sampler_, sviews[i], VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
      }
      VkDescriptorImageInfo ui[2]{};
      ui[0] = {VK_NULL_HANDLE, u0 ? u0 : luma0_2_.view, VK_IMAGE_LAYOUT_GENERAL};
      ui[1] = {VK_NULL_HANDLE, u1 ? u1 : luma1_2_.view, VK_IMAGE_LAYOUT_GENERAL};
      VkDescriptorBufferInfo bi[2]{};
      bi[0] = {stats_buf_.buffer, 0, 64};
      bi[1] = {qual_buf_.buffer, 0, 64};

      VkWriteDescriptorSet ws[8]{};
      for (uint32_t i = 0; i < 4; ++i) {
        ws[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
        ws[i].dstSet = cs_sets_[pass];
        ws[i].dstBinding = i;
        ws[i].descriptorCount = 1;
        ws[i].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;
        ws[i].pImageInfo = &si[i];
      }
      for (uint32_t i = 0; i < 2; ++i) {
        ws[4 + i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
        ws[4 + i].dstSet = cs_sets_[pass];
        ws[4 + i].dstBinding = 4 + i;
        ws[4 + i].descriptorCount = 1;
        ws[4 + i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
        ws[4 + i].pImageInfo = &ui[i];
      }
      for (uint32_t i = 0; i < 2; ++i) {
        ws[6 + i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
        ws[6 + i].dstSet = cs_sets_[pass];
        ws[6 + i].dstBinding = 6 + i;
        ws[6 + i].descriptorCount = 1;
        ws[6 + i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
        ws[6 + i].pBufferInfo = &bi[i];
      }
      dfn.vkUpdateDescriptorSets(dev, 8, ws, 0, nullptr);
    };

    write_pass(0, history_[0].view, history_[1].view, nullptr, nullptr, luma0_2_.view, luma1_2_.view);
    write_pass(11, history_[1].view, history_[0].view, nullptr, nullptr, luma0_2_.view, luma1_2_.view);
    write_pass(1, luma0_2_.view, luma1_2_.view, nullptr, nullptr, luma0_4_.view, luma1_4_.view);
    write_pass(2, luma0_4_.view, luma1_4_.view, nullptr, nullptr, luma0_8_.view, luma1_8_.view);
    write_pass(3, luma0_8_.view, luma1_8_.view, nullptr, nullptr, mv_fwd_8_.view, nullptr);
    write_pass(4, luma1_8_.view, luma0_8_.view, nullptr, nullptr, mv_bwd_8_.view, nullptr);
    write_pass(5, luma0_4_.view, luma1_4_.view, mv_fwd_8_.view, nullptr, mv_fwd_4_.view, nullptr);
    write_pass(6, luma1_4_.view, luma0_4_.view, mv_bwd_8_.view, nullptr, mv_bwd_4_.view, nullptr);
    write_pass(7, luma0_2_.view, luma1_2_.view, mv_fwd_4_.view, nullptr, mv_fwd_2_.view, nullptr);
    write_pass(8, luma1_2_.view, luma0_2_.view, mv_bwd_4_.view, nullptr, mv_bwd_2_.view, nullptr);
    write_pass(9, nullptr, nullptr, mv_fwd_2_.view, nullptr, mv_fwd_smooth_.view, nullptr);
    write_pass(10, nullptr, nullptr, mv_bwd_2_.view, nullptr, mv_bwd_smooth_.view, nullptr);
    write_pass(12, history_[0].view, history_[1].view, mv_fwd_smooth_.view, mv_bwd_smooth_.view,
               synth_out_.view, nullptr);
    write_pass(13, history_[1].view, history_[0].view, mv_fwd_smooth_.view, mv_bwd_smooth_.view,
               synth_out_.view, nullptr);

    // Presenter sampled-image descriptor sets (binding 0 = SAMPLED_IMAGE).
    VkImageView pviews[3] = {history_[0].view, history_[1].view, synth_out_.view};
    VkDescriptorImageInfo pinfo[3]{};
    VkWriteDescriptorSet pws[3]{};
    for (uint32_t i = 0; i < 3; ++i) {
      pinfo[i] = {VK_NULL_HANDLE, pviews[i], VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
      pws[i].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
      pws[i].dstSet = present_sets_[i];
      pws[i].dstBinding = 0;
      pws[i].descriptorCount = 1;
      pws[i].descriptorType = VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
      pws[i].pImageInfo = &pinfo[i];
    }
    dfn.vkUpdateDescriptorSets(dev, 3, pws, 0, nullptr);
  }

  void RecordSynthesis(VkCommandBuffer cb, uint32_t mode, uint32_t orientation) const {
    const auto& dfn = vulkan_device_->functions();
    const uint32_t init_pass = (orientation == 0) ? 0u : 11u;
    const uint32_t synth_pass = (orientation == 0) ? 12u : 13u;

    auto dispatch = [&](uint32_t pass, VkPipeline pipe, const SynthCB& pc, uint32_t gw, uint32_t gh) {
      dfn.vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
      dfn.vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, cs_pipe_layout_, 0, 1,
                                  &cs_sets_[pass], 0, nullptr);
      dfn.vkCmdPushConstants(cb, cs_pipe_layout_, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(SynthCB),
                             &pc);
      dfn.vkCmdDispatch(cb, (gw + 7) / 8, (gh + 7) / 8, 1);
    };

    auto to_ro = [&](VkImage a, VkImage b) {
      VkImageMemoryBarrier bs[2]{};
      VkImage imgs[2] = {a, b};
      for (int i = 0; i < 2; ++i) {
        bs[i].sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
        bs[i].srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        bs[i].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        bs[i].oldLayout = VK_IMAGE_LAYOUT_GENERAL;
        bs[i].newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        bs[i].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        bs[i].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        bs[i].image = imgs[i];
        bs[i].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
      }
      dfn.vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                               VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 0, nullptr, 2,
                               bs);
    };

    // Zero stats_buf_ and qual_buf_ (16 bytes each).
    pfn_vkCmdFillBuffer_(cb, stats_buf_.buffer, 0, 16, 0);
    pfn_vkCmdFillBuffer_(cb, qual_buf_.buffer, 0, 16, 0);
    {
      VkBufferMemoryBarrier bb[2]{};
      bb[0].sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
      bb[0].srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
      bb[0].dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
      bb[0].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      bb[0].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      bb[0].buffer = stats_buf_.buffer;
      bb[0].size = 16;
      bb[1] = bb[0];
      bb[1].buffer = qual_buf_.buffer;
      dfn.vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT,
                               VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 2, bb, 0,
                               nullptr);
    }

    SynthCB pc{};
    pc.full_w = w_; pc.full_h = h_;
    pc.synth_mode = mode;
    pc.cut_threshold = 0.175f;
    pc.hud_threshold = 0.015f;
    pc.mv_scale = mv_scale_;

    if (mode == 0 || mode == 1) {
      pc.dst_w = w_; pc.dst_h = h_;
      dispatch(synth_pass, synth_pipe_, pc, w_, h_);
      return;
    }

    pc.dst_w = w2_; pc.dst_h = h2_; pc.src_w = w_; pc.src_h = h_;
    dispatch(init_pass, luma_init_pipe_, pc, w2_, h2_);
    {
      VkBufferMemoryBarrier sb{};
      sb.sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER;
      sb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
      sb.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
      sb.srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      sb.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      sb.buffer = stats_buf_.buffer;
      sb.size = 16;
      dfn.vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                               VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 1, &sb, 0,
                               nullptr);
      to_ro(luma0_2_.image, luma1_2_.image);
    }

    pc.dst_w = w4_; pc.dst_h = h4_; pc.src_w = w2_; pc.src_h = h2_;
    dispatch(1, luma_down_pipe_, pc, w4_, h4_);
    to_ro(luma0_4_.image, luma1_4_.image);

    pc.dst_w = w8_; pc.dst_h = h8_; pc.src_w = w4_; pc.src_h = h4_;
    dispatch(2, luma_down_pipe_, pc, w8_, h8_);
    to_ro(luma0_8_.image, luma1_8_.image);

    pc.dst_w = fw8_; pc.dst_h = fh8_; pc.src_w = w8_; pc.src_h = h8_;
    pc.search_radius = (w_ > 1920 && w_ <= 2560) ? 5u : 4u;
    pc.use_prior = 0;
    dispatch(3, block_match_pipe_, pc, fw8_, fh8_);
    dispatch(4, block_match_pipe_, pc, fw8_, fh8_);
    to_ro(mv_fwd_8_.image, mv_bwd_8_.image);

    pc.dst_w = fw4_; pc.dst_h = fh4_; pc.src_w = w4_; pc.src_h = h4_;
    pc.search_radius = 2;
    pc.use_prior = 1;
    dispatch(5, block_match_pipe_, pc, fw4_, fh4_);
    dispatch(6, block_match_pipe_, pc, fw4_, fh4_);
    to_ro(mv_fwd_4_.image, mv_bwd_4_.image);

    pc.dst_w = fw2_; pc.dst_h = fh2_; pc.src_w = w2_; pc.src_h = h2_;
    pc.search_radius = 2;
    pc.use_prior = 1;
    dispatch(7, block_match_pipe_, pc, fw2_, fh2_);
    dispatch(8, block_match_pipe_, pc, fw2_, fh2_);
    to_ro(mv_fwd_2_.image, mv_bwd_2_.image);

    pc.dst_w = fw2_; pc.dst_h = fh2_;
    dispatch(9, flow_smooth_pipe_, pc, fw2_, fh2_);
    dispatch(10, flow_smooth_pipe_, pc, fw2_, fh2_);
    to_ro(mv_fwd_smooth_.image, mv_bwd_smooth_.image);

    pc.dst_w = w_; pc.dst_h = h_;
    dispatch(synth_pass, synth_pipe_, pc, w_, h_);

    // Transition all 14 scratch images back to GENERAL for the next synthesis pass.
    VkImage scratch_imgs[14] = {luma0_2_.image,       luma1_2_.image,      luma0_4_.image,
                                luma1_4_.image,       luma0_8_.image,      luma1_8_.image,
                                mv_fwd_8_.image,      mv_bwd_8_.image,     mv_fwd_4_.image,
                                mv_bwd_4_.image,      mv_fwd_2_.image,     mv_bwd_2_.image,
                                mv_fwd_smooth_.image, mv_bwd_smooth_.image};
    VkImageMemoryBarrier back[14]{};
    for (int i = 0; i < 14; ++i) {
      back[i].sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER;
      back[i].srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
      back[i].dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
      back[i].oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
      back[i].newLayout = VK_IMAGE_LAYOUT_GENERAL;
      back[i].srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      back[i].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
      back[i].image = scratch_imgs[i];
      back[i].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    }
    dfn.vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                             VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 0, nullptr, 14,
                             back);
  }

  void HarvestGpuTimers(uint64_t completed_sub) {
    if (!vulkan_device_) return;
    const auto& dfn = vulkan_device_->functions();
    const VkDevice dev = vulkan_device_->device();
    for (uint32_t s = 0; s < kQuerySlots; ++s) {
      if (!query_valid_[s] || completed_sub < query_sub_[s]) continue;
      query_valid_[s] = false;
      if (timestamp_pool_ != VK_NULL_HANDLE && timestamp_period_ns_ > 0.0f &&
          pfn_vkGetQueryPoolResults_) {
        uint64_t ts[2]{};
        if (pfn_vkGetQueryPoolResults_(dev, timestamp_pool_, s * 2, 2, sizeof(ts), ts,
                                       sizeof(uint64_t), VK_QUERY_RESULT_64_BIT) == VK_SUCCESS &&
            ts[1] > ts[0]) {
          const double us = double(ts[1] - ts[0]) * double(timestamp_period_ns_) / 1000.0;
          if (us >= 0.0 && us < 500000.0) {
            gpu_samples_.push_back(int64_t(std::llround(us)));
            guard_.RecordGpuSample(us);
          }
        }
      }
      if (readback_buf_.mapped) {
        const uint32_t* q = reinterpret_cast<const uint32_t*>(readback_buf_.mapped) + s * 4;
        if (q[0] > 0) {
          qual_total_ += q[0];
          qual_hud_ += q[1];
          qual_fb_ += q[2];
          qual_mae_ += q[3];
        }
      }
    }
  }

  static int64_t Pct(std::vector<int64_t>& v, double p) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    size_t idx = size_t(std::clamp(p * double(v.size() - 1), 0.0, double(v.size() - 1)));
    return v[idx];
  }

  void MaybeFlushSummary(bool& ready, Summary& out) {
    if (orig_presents_ + mid_presents_ < 300) return;
    ready = true;
    out = {};
    out.window = ++window_idx_;
    out.orig_presents = orig_presents_;
    out.mid_presents = mid_presents_;
    out.mid_skipped_budget = mid_skipped_budget_;
    out.mid_skipped_cadence = mid_skipped_cadence_;
    out.mid_superseded = mid_superseded_;
    out.gpu_p50_us = Pct(gpu_samples_, 0.50);
    out.gpu_p95_us = Pct(gpu_samples_, 0.95);
    out.gpu_max_us = Pct(gpu_samples_, 1.00);
    out.interval_p50_us = Pct(interval_samples_, 0.50);
    out.interval_p95_us = Pct(interval_samples_, 0.95);
    out.cpu_p50_us = Pct(cpu_samples_, 0.50);
    out.cpu_p95_us = Pct(cpu_samples_, 0.95);
    if (qual_total_ > 0) {
      out.static_hud_pct = uint32_t((qual_hud_ * 100u) / qual_total_);
      out.fallback_pct = uint32_t((qual_fb_ * 100u) / qual_total_);
      out.warp_mae_x100 = uint32_t((qual_mae_ * 100u) / (qual_total_ * 255u));
    }
    out.vsync_limited = guard_.vsync_refresh_limited_ ? 1u : 0u;
    out.budget_locked = guard_.budget_locked_ ? 1u : 0u;

    total_orig_ += orig_presents_;
    total_mid_ += mid_presents_;
    total_skip_budget_ += mid_skipped_budget_;
    total_skip_cadence_ += mid_skipped_cadence_;
    total_superseded_ += mid_superseded_;
    orig_presents_ = mid_presents_ = mid_skipped_budget_ = mid_skipped_cadence_ = mid_superseded_ = 0;
    qual_total_ = qual_hud_ = qual_fb_ = qual_mae_ = 0;
    gpu_samples_.clear();
    interval_samples_.clear();
    cpu_samples_.clear();
  }

  const rex::ui::vulkan::VulkanDevice* vulkan_device_ = nullptr;
  VkDescriptorSetLayout presenter_sampled_layout_ = VK_NULL_HANDLE;
  VkSampler linear_sampler_ = VK_NULL_HANDLE;
  VkDescriptorSetLayout cs_set_layout_ = VK_NULL_HANDLE;
  VkPipelineLayout cs_pipe_layout_ = VK_NULL_HANDLE;
  VkPipeline luma_init_pipe_ = VK_NULL_HANDLE;
  VkPipeline luma_down_pipe_ = VK_NULL_HANDLE;
  VkPipeline block_match_pipe_ = VK_NULL_HANDLE;
  VkPipeline flow_smooth_pipe_ = VK_NULL_HANDLE;
  VkPipeline synth_pipe_ = VK_NULL_HANDLE;
  VkQueryPool timestamp_pool_ = VK_NULL_HANDLE;
  float timestamp_period_ns_ = 0.0f;
  PFN_vkCmdCopyImage pfn_vkCmdCopyImage_ = nullptr;
  PFN_vkCmdFillBuffer pfn_vkCmdFillBuffer_ = nullptr;
  PFN_vkCmdWriteTimestamp pfn_vkCmdWriteTimestamp_ = nullptr;
  PFN_vkGetQueryPoolResults pfn_vkGetQueryPoolResults_ = nullptr;

  VkDescriptorPool desc_pool_ = VK_NULL_HANDLE;
  std::array<VkDescriptorSet, kNumPasses> cs_sets_{};
  std::array<VkDescriptorSet, 3> present_sets_{};

  ImageRes history_[2]{};
  ImageRes synth_out_{};
  ImageRes luma0_2_{}, luma1_2_{};
  ImageRes luma0_4_{}, luma1_4_{};
  ImageRes luma0_8_{}, luma1_8_{};
  ImageRes mv_fwd_8_{}, mv_bwd_8_{};
  ImageRes mv_fwd_4_{}, mv_bwd_4_{};
  ImageRes mv_fwd_2_{}, mv_bwd_2_{};
  ImageRes mv_fwd_smooth_{}, mv_bwd_smooth_{};
  BufferRes stats_buf_{}, qual_buf_{}, readback_buf_{};

  uint32_t w_ = 0, h_ = 0;
  uint32_t w2_ = 0, h2_ = 0, w4_ = 0, h4_ = 0, w8_ = 0, h8_ = 0;
  uint32_t fw2_ = 0, fh2_ = 0, fw4_ = 0, fh4_ = 0, fw8_ = 0, fh8_ = 0;
  float mv_scale_ = 2.0f;
  bool workspace_layouts_init_ = false;
  bool pipelines_ready_ = false;
  bool failed_ = false;
  r3hd_rate::Room room_;  // G6-P296

  uint32_t prev_idx_ = 0;
  uint32_t curr_idx_ = 1;
  bool has_prev_ = false;
  bool pending_orig_ = false;
  bool current_present_is_mid_ = false;
  bool current_present_is_deferred_orig_ = false;
  uint64_t last_guest_seq_ = 0;
  uint32_t last_source_scene_ = 0;
  bool has_last_guest_ = false;
  bool has_last_present_ = false;
  bool has_last_present_done_ = false;
  std::chrono::steady_clock::time_point last_guest_tp_{};
  std::chrono::steady_clock::time_point last_present_tp_{};
  std::chrono::steady_clock::time_point last_present_done_tp_{};
  std::chrono::steady_clock::time_point pending_due_{};

  uint32_t query_cursor_ = 0;
  std::array<uint64_t, kQuerySlots> query_sub_{};
  std::array<bool, kQuerySlots> query_valid_{};
  GuardState guard_;

  uint64_t window_idx_ = 0;
  uint64_t orig_presents_ = 0, mid_presents_ = 0;
  uint64_t mid_skipped_budget_ = 0, mid_skipped_cadence_ = 0, mid_superseded_ = 0;
  uint64_t total_orig_ = 0, total_mid_ = 0;
  uint64_t total_skip_budget_ = 0, total_skip_cadence_ = 0, total_superseded_ = 0;
  uint64_t qual_total_ = 0, qual_hud_ = 0, qual_fb_ = 0, qual_mae_ = 0;
  std::vector<int64_t> gpu_samples_, interval_samples_, cpu_samples_;

  std::atomic<bool> pacer_running_{false};
  std::mutex pacer_mtx_;
  std::condition_variable pacer_cv_;
  bool pacer_armed_ = false;
  std::chrono::steady_clock::time_point pacer_due_{};
  std::function<void()> wake_fn_;
  std::thread pacer_thread_;
};

}  // namespace r3hd_fg_vk
