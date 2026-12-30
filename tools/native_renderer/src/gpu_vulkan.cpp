// See gpu_backend.h. For the validation layer of Vulkan use VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation; it writes to
// the standard output.
#include "gpu_backend.h"

#include <cstdlib>
#include <string_view>

#include <rex/logging.h>

#include "app_bridge.h"
#include "plume_vulkan.h"

namespace plume {
extern std::unique_ptr<RenderInterface> CreateVulkanInterface();
}

namespace r3plume {
namespace {

using namespace plume;

class VulkanBackend final : public GpuBackend {
 public:
  const char* Name() const override { return "Vulkan"; }
  RenderShaderFormat ShaderFormat() const override { return RenderShaderFormat::SPIRV; }

  std::unique_ptr<RenderInterface> CreateInterface() override {
    auto api = CreateVulkanInterface();
    return api && static_cast<VulkanInterface*>(api.get())->isValid() ? std::move(api) : nullptr;
  }

  std::string Attach(RenderDevice* device, FILE* log) override {
    auto* vulkan = static_cast<VulkanDevice*>(device);
    if (!vulkan->isValid()) return "a Vulkan device";
    device_ = vulkan;
    VkPhysicalDeviceFeatures feats{};
    vkGetPhysicalDeviceFeatures(device_->physicalDevice, &feats);
    supportsBC_ = feats.textureCompressionBC != VK_FALSE;
    const VkPhysicalDeviceProperties& p = device_->physicalDeviceProperties;
    const auto& caps = device_->getCapabilities();
    REXLOG_INFO("R3PLUME vulkan_device=\"{}\" api={}.{}.{} driver={:#010x} vendor={:#06x} device_id={:#06x} "
                "push_desc={} desc_idx={} scalar_block={} bda={} sample_loc={} bc={} vram_mb={}",
                p.deviceName, VK_API_VERSION_MAJOR(p.apiVersion), VK_API_VERSION_MINOR(p.apiVersion),
                VK_API_VERSION_PATCH(p.apiVersion), p.driverVersion, p.vendorID, p.deviceID,
                device_->pushDescriptorSupported ? 1 : 0, caps.descriptorIndexing ? 1 : 0,
                caps.scalarBlockLayout ? 1 : 0, caps.bufferDeviceAddress ? 1 : 0,
                caps.sampleLocations ? 1 : 0, supportsBC_ ? 1 : 0,
                static_cast<unsigned long long>(device_->getDescription().dedicatedVideoMemory / (1024ull * 1024ull)));
    r3port::FlushPlumeLog();
    if (log) {
      std::fprintf(log, "Vulkan: %s, API %u.%u.%u, driver %08x\n", p.deviceName, VK_API_VERSION_MAJOR(p.apiVersion),
                   VK_API_VERSION_MINOR(p.apiVersion), VK_API_VERSION_PATCH(p.apiVersion), p.driverVersion);
      std::fflush(log);
    }
    // Root descriptors of Plume. Without the extension it binds ordinary sets, slower and only proven on the Android
    // emulator, so that needs R3HD_NATIVE_ROOT_SETS=1; otherwise such a card keeps the emulated renderer.
    const char* rootSets = std::getenv("R3HD_NATIVE_ROOT_SETS");
    return device_->pushDescriptorSupported || (rootSets && rootSets[0] == '1') ? "" : "VK_KHR_push_descriptor";
  }

  bool Valid(const RenderPipeline* pipeline) const override {
    if (!pipeline) return false;
    const auto* base = static_cast<const VulkanPipeline*>(pipeline);
    return base->type == VulkanPipeline::Type::Compute ? static_cast<const VulkanComputePipeline*>(base)->vk != VK_NULL_HANDLE
                                                       : static_cast<const VulkanGraphicsPipeline*>(base)->vk != VK_NULL_HANDLE;
  }
  bool Valid(const RenderTexture* texture) const override {
    return texture && static_cast<const VulkanTexture*>(texture)->vk != VK_NULL_HANDLE;
  }
  long ListError(const RenderCommandList*) const override { return 0; }

  void WaitForPresents() const override {
    if (device_) vkDeviceWaitIdle(device_->vk);
  }

  void SetBufferCount(RenderSwapChain* swap, uint32_t count) const override {
    auto* s = static_cast<VulkanSwapChain*>(swap);
    VkSurfaceCapabilitiesKHR caps{};
    vkGetPhysicalDeviceSurfaceCapabilitiesKHR(device_->physicalDevice, s->surface, &caps);
    count = std::max(count, caps.minImageCount);
    s->desc.textureCount = caps.maxImageCount ? std::min(count, caps.maxImageCount) : count;  // 0 = no limit
  }

  Memory MemoryUse() const override {
    Memory m;
    if (!device_) return m;
    const VkPhysicalDeviceMemoryProperties* heaps = nullptr;
    vmaGetMemoryProperties(device_->allocator, &heaps);
    VmaBudget budgets[VK_MAX_MEMORY_HEAPS] = {};
    vmaGetHeapBudgets(device_->allocator, budgets);
    for (uint32_t i = 0; i < heaps->memoryHeapCount; ++i) {
      const bool local = heaps->memoryHeaps[i].flags & VK_MEMORY_HEAP_DEVICE_LOCAL_BIT;
      (local ? m.used : m.systemUsed) += double(budgets[i].usage) / 1048576.0;
      (local ? m.budget : m.systemBudget) += double(budgets[i].budget) / 1048576.0;
    }
    return m;
  }

  std::string DriverId() const override {
    if (!device_) return {};
    const VkPhysicalDeviceProperties& p = device_->physicalDeviceProperties;
    char id[64];
    std::snprintf(id, sizeof(id), "vk %04x:%04x %08x", p.vendorID, p.deviceID, p.driverVersion);
    return id;
  }

  void Diagnose(const char*, FILE*) override {}

  RenderFormat ShadowMapFormat() const override { return RenderFormat::D32_FLOAT; }
  RenderFormat ShadowReadFormat() const override { return RenderFormat::D32_FLOAT; }
  bool SupportsBC() const override { return supportsBC_; }

 private:
  VulkanDevice* device_ = nullptr;
  bool supportsBC_ = true;
};

}  // namespace

bool UseVulkan() {
#ifdef _WIN32
  static const bool vulkan = [] {
    const char* v = std::getenv("R3HD_NATIVE_API");
    return v && std::string_view(v) == "vulkan";
  }();
  return vulkan;
#else
  return true;
#endif
}

#ifdef _WIN32
std::unique_ptr<GpuBackend> CreateD3D12Backend();  // gpu_d3d12.cpp
#endif

std::unique_ptr<GpuBackend> CreateBackend() {
#ifdef _WIN32
  if (!UseVulkan()) return CreateD3D12Backend();
#endif
  return std::make_unique<VulkanBackend>();
}

}  // namespace r3plume
