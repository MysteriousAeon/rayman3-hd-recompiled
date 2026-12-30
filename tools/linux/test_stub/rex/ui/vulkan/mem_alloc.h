// Minimal mock VMA header for standalone Linux unit tests of
// tools/g6p202_texture_replace_vulkan.h (tracks live images/buffers for leak detection).
#pragma once

#include <cstdint>
#include <unordered_map>
#include <vector>
#include <rex/ui/vulkan/device.h>

using VmaAllocator = void*;
using VmaAllocation = uint64_t;
using VmaAllocationCreateFlags = uint32_t;

enum VmaMemoryUsage {
  VMA_MEMORY_USAGE_GPU_ONLY = 1,
  VMA_MEMORY_USAGE_CPU_ONLY = 2,
};
constexpr VmaAllocationCreateFlags VMA_ALLOCATION_CREATE_MAPPED_BIT = 1;

struct VmaAllocationCreateInfo {
  VmaAllocationCreateFlags flags;
  VmaMemoryUsage usage;
};
struct VmaAllocationInfo {
  VkDeviceSize size;
  void* pMappedData;
};

constexpr uint32_t VK_MAX_MEMORY_HEAPS = 16;
constexpr uint32_t VK_MEMORY_HEAP_DEVICE_LOCAL_BIT = 1;
struct VkMemoryHeap {
  VkDeviceSize size;
  uint32_t flags;
};
struct VkPhysicalDeviceMemoryProperties {
  uint32_t memoryHeapCount;
  VkMemoryHeap memoryHeaps[VK_MAX_MEMORY_HEAPS];
};
struct VmaBudget {
  VkDeviceSize usage;
  VkDeviceSize budget;
};

namespace r3hd_mock_vma {
struct State {
  // A card with 8 GB beside a larger memory that is not the card's own.
  VkPhysicalDeviceMemoryProperties memory = {2, {{32ull << 30, 0}, {8ull << 30, VK_MEMORY_HEAP_DEVICE_LOCAL_BIT}}};
  uint64_t next_handle = 1000;
  std::unordered_map<VkImage, uint64_t> live_images;
  std::unordered_map<VkBuffer, std::vector<uint8_t>> live_buffers;
  uint32_t images_created = 0, images_destroyed = 0;
  uint32_t buffers_created = 0, buffers_destroyed = 0;
  uint32_t flushes = 0;
  uint64_t override_image_size = 0;  // 0 = compute from extent/format
  bool fail_create_image = false;
  bool fail_create_buffer = false;
};
inline State& GlobalState() {
  static State s;
  return s;
}
}  // namespace r3hd_mock_vma

inline void vmaGetMemoryProperties(VmaAllocator, const VkPhysicalDeviceMemoryProperties** out) {
  *out = &r3hd_mock_vma::GlobalState().memory;
}
inline void vmaGetHeapBudgets(VmaAllocator, VmaBudget* out) {
  const auto& memory = r3hd_mock_vma::GlobalState().memory;
  for (uint32_t i = 0; i < memory.memoryHeapCount; ++i) out[i] = {0, memory.memoryHeaps[i].size};
}

inline VkResult vmaCreateImage(VmaAllocator, const VkImageCreateInfo* ci, const VmaAllocationCreateInfo*,
                               VkImage* out_img, VmaAllocation* out_alloc, VmaAllocationInfo* out_info) {
  auto& st = r3hd_mock_vma::GlobalState();
  if (st.fail_create_image) return VK_ERROR_OUT_OF_HOST_MEMORY;
  uint64_t sz = st.override_image_size;
  if (!sz) {
    uint64_t bpp = (ci->format == VK_FORMAT_BC1_RGBA_UNORM_BLOCK) ? 1
                   : (ci->format == VK_FORMAT_R8G8B8A8_UNORM)     ? 4
                                                                  : 2;
    sz = uint64_t(ci->extent.width) * uint64_t(ci->extent.height) * bpp;
    if (sz < 4096) sz = 4096;
  }
  VkImage h = ++st.next_handle;
  st.live_images[h] = sz;
  ++st.images_created;
  *out_img = h;
  *out_alloc = h;
  if (out_info) {
    out_info->size = sz;
    out_info->pMappedData = nullptr;
  }
  return VK_SUCCESS;
}

inline void vmaDestroyImage(VmaAllocator, VkImage img, VmaAllocation) {
  auto& st = r3hd_mock_vma::GlobalState();
  st.live_images.erase(img);
  ++st.images_destroyed;
}

inline VkResult vmaCreateBuffer(VmaAllocator, const VkBufferCreateInfo* ci, const VmaAllocationCreateInfo*,
                                VkBuffer* out_buf, VmaAllocation* out_alloc, VmaAllocationInfo* out_info) {
  auto& st = r3hd_mock_vma::GlobalState();
  if (st.fail_create_buffer) return VK_ERROR_OUT_OF_HOST_MEMORY;
  VkBuffer h = ++st.next_handle;
  auto& vec = st.live_buffers[h];
  vec.resize(size_t(ci->size), 0);
  ++st.buffers_created;
  *out_buf = h;
  *out_alloc = h;
  if (out_info) {
    out_info->size = ci->size;
    out_info->pMappedData = vec.data();
  }
  return VK_SUCCESS;
}

inline void vmaDestroyBuffer(VmaAllocator, VkBuffer buf, VmaAllocation) {
  auto& st = r3hd_mock_vma::GlobalState();
  st.live_buffers.erase(buf);
  ++st.buffers_destroyed;
}

inline VkResult vmaFlushAllocation(VmaAllocator, VmaAllocation, VkDeviceSize, VkDeviceSize) {
  ++r3hd_mock_vma::GlobalState().flushes;
  return VK_SUCCESS;
}
