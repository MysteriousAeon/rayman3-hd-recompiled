// G6-P316 (D-546): which kind of pass the graphics chip spends its time on, for the console's report file.
//
// The renderer notes "from here on: a copy between render targets" and so on in its command list. While the list is played, a time stamp
// is written at each change. One submission in kEvery is measured; the sums go into the log every ten seconds. Nothing waits for a
// result: a set of stamps is read when its submission has ended, and a submission that finds no free set is not measured.
#pragma once
#include <algorithm>
#include <chrono>
#include <cstdint>

#include <rex/logging.h>
#include <rex/ui/vulkan/device.h>

#ifdef __SWITCH__
extern "C" volatile uint32_t r3hd_switch_clocks_mhz[3];
#else
inline volatile uint32_t r3hd_switch_clocks_mhz[3] = {0, 0, 0};
#endif

namespace r3hd_pass {

enum Kind : uint32_t { kDraw, kTransfer, kDepthStore, kResolve, kDump, kLoad, kUpload, kPicture, kDumpWait, kKinds };

class Timer {
 public:
  template <typename Device>
  void Begin(const Device* device, VkCommandBuffer buffer, uint64_t submission, uint64_t completed) {
    set_ = nullptr;
    if (!Ready(device)) return;
    Collect(completed);
    ++all_;
    Set& set = sets_[submission % kSets];
    if (submission % kEvery || set.submission) return;
    set = {submission, 0, {}};
    set_ = &set;
    buffer_ = buffer;
    first_ = uint32_t(submission % kSets) * kStamps;
    reset_(buffer, pool_, first_, kStamps);
    Stamp(kDraw);
  }
  void Mark(uint32_t kind) {
    if (set_ && set_->count < kStamps - 1 && set_->kind[set_->count - 1] != kind) Stamp(kind);
  }
  void End() {
    if (set_) Stamp(kDraw);
    set_ = nullptr;
  }
  template <typename Device>
  void Shutdown(const Device* device) {  // the graphics chip is idle
    if (pool_) device->functions().vkDestroyQueryPool(device_, pool_, nullptr);
    *this = {};
  }

 private:
  static constexpr uint32_t kSets = 15, kEvery = 5, kStamps = 256;  // so sets 0, 5 and 10 are used
  struct Set {
    uint64_t submission = 0;
    uint32_t count = 0;
    uint8_t kind[kStamps] = {};
  };
  void Stamp(uint32_t kind) {
    write_(buffer_, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, pool_, first_ + set_->count);
    set_->kind[set_->count++] = uint8_t(kind);
  }
  void Collect(uint64_t completed) {
    for (uint32_t s = 0; s < kSets; ++s) {
      Set& set = sets_[s];
      if (!set.submission || set.submission > completed) continue;
      uint64_t t[kStamps];
      if (results_(device_, pool_, s * kStamps, set.count, sizeof(t), t, sizeof(t[0]), VK_QUERY_RESULT_64_BIT) == VK_SUCCESS) {
        for (uint32_t i = 0; i + 1 < set.count; ++i) {
          if (t[i + 1] < t[i]) continue;
          ms_[set.kind[i]] += double(t[i + 1] - t[i]) * ms_per_tick_;
          ++passes_[set.kind[i]];
        }
        ++measured_;
      }
      set.submission = 0;
    }
    const auto now = std::chrono::steady_clock::now();
    if (now - since_ < std::chrono::seconds(10)) return;
    if (measured_) {
      REXGPU_INFO("R3HD passes measured={} of={} draw={:.1f}/{} transfer={:.1f}/{} depth_store={:.1f}/{} resolve={:.1f}/{} dump={:.1f}/{} "
                  "load={:.1f}/{} upload={:.1f}/{} picture={:.1f}/{} dump_wait={:.1f}/{} clocks={}/{}/{}MHz (ms/count, all measured submissions together)",
                  measured_, all_, ms_[0], passes_[0], ms_[1], passes_[1], ms_[2], passes_[2], ms_[3], passes_[3], ms_[4], passes_[4],
                  ms_[5], passes_[5], ms_[6], passes_[6], ms_[7], passes_[7], ms_[8], passes_[8],
                  uint32_t(r3hd_switch_clocks_mhz[0]), uint32_t(r3hd_switch_clocks_mhz[1]),
                  uint32_t(r3hd_switch_clocks_mhz[2]));
    }
    since_ = now, measured_ = all_ = 0;
    std::fill(ms_, ms_ + kKinds, 0.0), std::fill(passes_, passes_ + kKinds, 0u);
  }
  template <typename Device>
  bool Ready(const Device* device) {
    if (pool_ || failed_) return !failed_;
    failed_ = true;
    device_ = device->device();
    const auto& ifn = device->vulkan_instance()->functions();
    write_ = reinterpret_cast<PFN_vkCmdWriteTimestamp>(ifn.vkGetDeviceProcAddr(device_, "vkCmdWriteTimestamp"));
    results_ = reinterpret_cast<PFN_vkGetQueryPoolResults>(ifn.vkGetDeviceProcAddr(device_, "vkGetQueryPoolResults"));
    reset_ = device->functions().vkCmdResetQueryPool;
    VkPhysicalDeviceProperties limits = {};
    ifn.vkGetPhysicalDeviceProperties(device->physical_device(), &limits);
    ms_per_tick_ = double(limits.limits.timestampPeriod) / 1e6;
    VkQueryPoolCreateInfo info = {VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
    info.queryType = VK_QUERY_TYPE_TIMESTAMP;
    info.queryCount = kSets * kStamps;
    if (!write_ || !results_ || device->functions().vkCreateQueryPool(device_, &info, nullptr, &pool_) != VK_SUCCESS) {
      pool_ = VK_NULL_HANDLE;
      return false;
    }
    since_ = std::chrono::steady_clock::now();
    failed_ = false;
    return true;
  }
  Set sets_[kSets];
  Set* set_ = nullptr;
  VkCommandBuffer buffer_ = VK_NULL_HANDLE;
  uint32_t first_ = 0, measured_ = 0, all_ = 0;
  double ms_[kKinds] = {}, ms_per_tick_ = 0;
  uint32_t passes_[kKinds] = {};
  std::chrono::steady_clock::time_point since_;
  VkDevice device_ = VK_NULL_HANDLE;
  VkQueryPool pool_ = VK_NULL_HANDLE;
  PFN_vkCmdWriteTimestamp write_ = nullptr;
  PFN_vkGetQueryPoolResults results_ = nullptr;
  PFN_vkCmdResetQueryPool reset_ = nullptr;
  bool failed_ = false;
};
inline Timer g_timer;  // the renderer's own thread

}  // namespace r3hd_pass
