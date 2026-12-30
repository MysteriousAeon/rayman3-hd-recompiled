// G6-P274 (D-503): the time stamps of r3hd_gpu_time.h with Vulkan.
#pragma once
#include <rex/r3hd_gpu_time.h>
#include <rex/ui/vulkan/device.h>

namespace r3hd_gpu_time {

// `Device` is rex::ui::vulkan::VulkanDevice.
class Vulkan {
 public:
  template <typename Device>
  void Begin(const Device* device, VkCommandBuffer buffer, uint64_t submission) {
    open_ = false;
    if (!Ready(device)) return;
    const uint32_t at = Frames::Slot(submission) * 2;
    device->functions().vkCmdResetQueryPool(buffer, pool_, at, 2);
    write_(buffer, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, pool_, at);  // when everything before it is done
    open_ = true;
  }
  void End(VkCommandBuffer buffer, uint64_t submission) {
    if (!open_) return;
    write_(buffer, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, pool_, Frames::Slot(submission) * 2 + 1);
    frames_.Recorded(submission);
  }
  uint32_t FrameEnd(uint64_t last, uint64_t completed) {
    frames_.FrameEnd(last);
    if (pool_ == VK_NULL_HANDLE) return 0;
    return frames_.Take(completed, us_per_tick_, [&](uint32_t slot, uint64_t& begin, uint64_t& end) {
      uint64_t stamps[2] = {};
      if (results_(device_, pool_, slot * 2, 2, sizeof(stamps), stamps, sizeof(uint64_t), VK_QUERY_RESULT_64_BIT) !=
          VK_SUCCESS) {
        return false;
      }
      begin = stamps[0] & mask_, end = stamps[1] & mask_;
      return true;
    });
  }
  template <typename Device>
  void Shutdown(const Device* device) {  // the graphics card is idle
    if (pool_ != VK_NULL_HANDLE) device->functions().vkDestroyQueryPool(device_, pool_, nullptr);
    *this = {};
  }

 private:
  template <typename Device>
  bool Ready(const Device* device) {
    if (pool_ != VK_NULL_HANDLE || failed_) return !failed_;
    failed_ = true;
    const auto& ifn = device->vulkan_instance()->functions();
    device_ = device->device();
    write_ = reinterpret_cast<PFN_vkCmdWriteTimestamp>(ifn.vkGetDeviceProcAddr(device_, "vkCmdWriteTimestamp"));
    results_ = reinterpret_cast<PFN_vkGetQueryPoolResults>(ifn.vkGetDeviceProcAddr(device_, "vkGetQueryPoolResults"));
    VkPhysicalDeviceProperties limits = {};
    ifn.vkGetPhysicalDeviceProperties(device->physical_device(), &limits);
    us_per_tick_ = double(limits.limits.timestampPeriod) / 1000.0;
    VkQueueFamilyProperties families[16] = {};
    uint32_t count = 16;
    ifn.vkGetPhysicalDeviceQueueFamilyProperties(device->physical_device(), &count, families);
    const uint32_t family = device->queue_family_graphics_compute();
    const uint32_t bits = family < count ? families[family].timestampValidBits : 0;
    if (!write_ || !results_ || !bits || us_per_tick_ <= 0) return false;
    mask_ = bits >= 64 ? ~uint64_t(0) : (uint64_t(1) << bits) - 1;
    VkQueryPoolCreateInfo info = {VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
    info.queryType = VK_QUERY_TYPE_TIMESTAMP;
    info.queryCount = Frames::kSlots * 2;
    if (device->functions().vkCreateQueryPool(device_, &info, nullptr, &pool_) != VK_SUCCESS) {
      pool_ = VK_NULL_HANDLE;
      return false;
    }
    failed_ = false;
    return true;
  }
  Frames frames_;
  VkDevice device_ = VK_NULL_HANDLE;
  VkQueryPool pool_ = VK_NULL_HANDLE;
  PFN_vkCmdWriteTimestamp write_ = nullptr;
  PFN_vkGetQueryPoolResults results_ = nullptr;
  double us_per_tick_ = 0;
  uint64_t mask_ = 0;
  bool open_ = false, failed_ = false;
};

}  // namespace r3hd_gpu_time
