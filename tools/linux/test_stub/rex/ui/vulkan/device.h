// Minimal mock VulkanDevice + Vulkan types for standalone Linux unit tests of
// tools/g6p202_texture_replace_vulkan.h (no GPU or Vulkan driver required).
#pragma once

#include <cstdint>
#include <unordered_set>

using VkDevice = void*;
using VkImage = uint64_t;
using VkBuffer = uint64_t;
using VkImageView = uint64_t;
using VkDeviceSize = uint64_t;
using VkResult = int32_t;
using VkFlags = uint32_t;
using VkImageAspectFlags = VkFlags;
using VkImageUsageFlags = VkFlags;
using VkBufferUsageFlags = VkFlags;
using VkImageViewCreateFlags = VkFlags;
using VkImageCreateFlags = VkFlags;
using VkBufferCreateFlags = VkFlags;

#define VK_NULL_HANDLE 0
constexpr VkResult VK_SUCCESS = 0;
constexpr VkResult VK_ERROR_OUT_OF_HOST_MEMORY = -1;

enum VkStructureType {
  VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO = 15,
  VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO = 14,
  VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO = 12,
};

enum VkFormat {
  VK_FORMAT_UNDEFINED = 0,
  VK_FORMAT_R8G8B8A8_UNORM = 37,
  VK_FORMAT_BC1_RGBA_UNORM_BLOCK = 132,
  VK_FORMAT_BC2_UNORM_BLOCK = 135,
  VK_FORMAT_BC3_UNORM_BLOCK = 137,
};

enum VkImageType { VK_IMAGE_TYPE_2D = 1 };
enum VkImageViewType { VK_IMAGE_VIEW_TYPE_2D_ARRAY = 5 };
enum VkImageTiling { VK_IMAGE_TILING_OPTIMAL = 0 };
enum VkSharingMode { VK_SHARING_MODE_EXCLUSIVE = 0 };
enum VkImageLayout { VK_IMAGE_LAYOUT_UNDEFINED = 0 };
enum VkSampleCountFlagBits { VK_SAMPLE_COUNT_1_BIT = 1 };
enum VkComponentSwizzle {
  VK_COMPONENT_SWIZZLE_IDENTITY = 0,
  VK_COMPONENT_SWIZZLE_ZERO = 1,
  VK_COMPONENT_SWIZZLE_ONE = 2,
  VK_COMPONENT_SWIZZLE_R = 3,
  VK_COMPONENT_SWIZZLE_G = 4,
  VK_COMPONENT_SWIZZLE_B = 5,
  VK_COMPONENT_SWIZZLE_A = 6,
};

constexpr VkImageAspectFlags VK_IMAGE_ASPECT_COLOR_BIT = 1;
constexpr VkImageUsageFlags VK_IMAGE_USAGE_TRANSFER_DST_BIT = 2;
constexpr VkImageUsageFlags VK_IMAGE_USAGE_SAMPLED_BIT = 4;
constexpr VkBufferUsageFlags VK_BUFFER_USAGE_TRANSFER_SRC_BIT = 1;

struct VkExtent3D { uint32_t width, height, depth; };
struct VkOffset3D { int32_t x, y, z; };
struct VkComponentMapping { VkComponentSwizzle r, g, b, a; };
struct VkImageSubresourceRange {
  VkImageAspectFlags aspectMask;
  uint32_t baseMipLevel, levelCount, baseArrayLayer, layerCount;
};
struct VkImageSubresourceLayers {
  VkImageAspectFlags aspectMask;
  uint32_t mipLevel, baseArrayLayer, layerCount;
};
struct VkBufferImageCopy {
  VkDeviceSize bufferOffset;
  uint32_t bufferRowLength, bufferImageHeight;
  VkImageSubresourceLayers imageSubresource;
  VkOffset3D imageOffset;
  VkExtent3D imageExtent;
};
struct VkImageViewCreateInfo {
  VkStructureType sType;
  const void* pNext;
  VkImageViewCreateFlags flags;
  VkImage image;
  VkImageViewType viewType;
  VkFormat format;
  VkComponentMapping components;
  VkImageSubresourceRange subresourceRange;
};
struct VkImageCreateInfo {
  VkStructureType sType;
  const void* pNext;
  VkImageCreateFlags flags;
  VkImageType imageType;
  VkFormat format;
  VkExtent3D extent;
  uint32_t mipLevels, arrayLayers;
  VkSampleCountFlagBits samples;
  VkImageTiling tiling;
  VkImageUsageFlags usage;
  VkSharingMode sharingMode;
  uint32_t queueFamilyIndexCount;
  const uint32_t* pQueueFamilyIndices;
  VkImageLayout initialLayout;
};
struct VkBufferCreateInfo {
  VkStructureType sType;
  const void* pNext;
  VkBufferCreateFlags flags;
  VkDeviceSize size;
  VkBufferUsageFlags usage;
  VkSharingMode sharingMode;
  uint32_t queueFamilyIndexCount;
  const uint32_t* pQueueFamilyIndices;
};

namespace r3hd_mock_vk {
struct State {
  uint64_t next_view = 100;
  std::unordered_set<VkImageView> live_views;
  uint32_t views_created = 0;
  uint32_t views_destroyed = 0;
  bool fail_create_view = false;
  VkImageViewCreateInfo last_view_ci{};
};
inline State& GlobalState() {
  static State s;
  return s;
}
inline VkResult MockCreateImageView(VkDevice, const VkImageViewCreateInfo* ci, const void*, VkImageView* out) {
  auto& st = GlobalState();
  st.last_view_ci = *ci;
  if (st.fail_create_view) {
    *out = VK_NULL_HANDLE;
    return VK_ERROR_OUT_OF_HOST_MEMORY;
  }
  VkImageView v = ++st.next_view;
  st.live_views.insert(v);
  ++st.views_created;
  *out = v;
  return VK_SUCCESS;
}
inline void MockDestroyImageView(VkDevice, VkImageView v, const void*) {
  auto& st = GlobalState();
  st.live_views.erase(v);
  ++st.views_destroyed;
}
}  // namespace r3hd_mock_vk

namespace rex::ui::vulkan {
class VulkanDevice {
 public:
  struct Properties {
    bool imageViewFormatSwizzle = true;
  };
  struct Functions {
    VkResult (*vkCreateImageView)(VkDevice, const VkImageViewCreateInfo*, const void*, VkImageView*) =
        r3hd_mock_vk::MockCreateImageView;
    void (*vkDestroyImageView)(VkDevice, VkImageView, const void*) = r3hd_mock_vk::MockDestroyImageView;
  };
  const Properties& properties() const { return props_; }
  Properties& mutable_properties() { return props_; }
  const Functions& functions() const { return fns_; }
  VkDevice device() const { return reinterpret_cast<VkDevice>(0x1); }
 private:
  Properties props_;
  Functions fns_;
};
}  // namespace rex::ui::vulkan
