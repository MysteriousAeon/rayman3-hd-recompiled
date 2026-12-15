"""G6-P206 (D-433): Native Linux / Vulkan backend modernization (last in the patch chain).

Touches only Vulkan backend files (never compiled by the Windows D3D12 build):
1. src/ui/vulkan/vulkan_presenter.cpp:
   - Wire r3hd_native120::PaceBeforePresent(paint_context_.swapchain_is_fifo ? 1 : 0) right before
     vkQueuePresentKHR so capped Native High-FPS (61..360 FPS) gets Present-boundary deadline pacing on
     Linux Vulkan (inert at 60 Hz, Unlimited, and FIFO V-Sync).
2. src/ui/vulkan/vulkan_provider.cpp:
   - One-shot structured R3HD_GPU vulkan_device / vulkan_selected diagnostics (adapter name, type,
     vendor/device IDs, driverVersion, apiVersion) for support reports (G6-P190/P199 parity).
   - Discrete GPU tie-breaker preference when vulkan_device == -1 and feature scores tie.
3. include/rex/graphics/vulkan/texture_cache.h & src/graphics/vulkan/texture_cache.cpp:
   - Wire host-side high-resolution texture replacement (G6-P202/P203/P204) via
     tools/g6p202_texture_replace_vulkan.h (reusing platform-independent tools/g6p202_texture_replace.h).
   - Completely inert unless R3HD_TEXTURE_REPLACE or R3HD_TEXTURE_REPLACE_LOG=1 is set.
"""
from pathlib import Path
import shutil

from m8_runtime_patch import SDK, patch_once

ROOT = Path(__file__).resolve().parents[1]
VK_TEXREPL_SRC = ROOT / 'tools' / 'g6p202_texture_replace_vulkan.h'
VK_TEXREPL_DST = SDK / 'include' / 'rex' / 'g6p202_texture_replace_vulkan.h'

PRESENTER = 'src/ui/vulkan/vulkan_presenter.cpp'
PROVIDER = 'src/ui/vulkan/vulkan_provider.cpp'
TEX_H = 'include/rex/graphics/vulkan/texture_cache.h'
TEX_CPP = 'src/graphics/vulkan/texture_cache.cpp'

PRESENTER_EDITS = [
    ('#include <rex/ui/vulkan/util.h>\n',
     '#include <rex/ui/vulkan/util.h>\n'
     '#include <rex/g6p191_native120_pacer.h>  // G6-P206 (D-433)\n'),
    ('  VkResult present_result;\n'
     '  {\n'
     '    const VulkanDevice::Queue::Acquisition queue_acquisition =\n'
     '        vulkan_device_->AcquireQueue(paint_context_.present_queue_family, 0);\n'
     '    present_result = dfn.vkQueuePresentKHR(queue_acquisition.queue(), &present_info);\n'
     '  }\n',
     '  // G6-P206 (D-433): Present-boundary deadline pacer for capped native high-FPS (inert at 60 Hz / FIFO / Unlimited).\n'
     '  r3hd_native120::PaceBeforePresent(paint_context_.swapchain_is_fifo ? 1 : 0);\n'
     '  VkResult present_result;\n'
     '  {\n'
     '    const VulkanDevice::Queue::Acquisition queue_acquisition =\n'
     '        vulkan_device_->AcquireQueue(paint_context_.present_queue_family, 0);\n'
     '    present_result = dfn.vkQueuePresentKHR(queue_acquisition.queue(), &present_info);\n'
     '  }\n'),
]

PROVIDER_EDITS = [
    ('  for (size_t physical_device_index = 0; physical_device_index < physical_devices.size();\n'
     '       ++physical_device_index) {\n'
     '    VkPhysicalDeviceProperties physical_device_properties;\n'
     '    ifn.vkGetPhysicalDeviceProperties(physical_devices[physical_device_index],\n'
     '                                      &physical_device_properties);\n'
     '    REXLOG_WARN("* {}: {}", physical_device_index, physical_device_properties.deviceName);\n'
     '  }\n',
     '  for (size_t physical_device_index = 0; physical_device_index < physical_devices.size();\n'
     '       ++physical_device_index) {\n'
     '    VkPhysicalDeviceProperties physical_device_properties;\n'
     '    ifn.vkGetPhysicalDeviceProperties(physical_devices[physical_device_index],\n'
     '                                      &physical_device_properties);\n'
     '    REXLOG_WARN("* {}: {}", physical_device_index, physical_device_properties.deviceName);\n'
     '    const char* type_name = "other";\n'
     '    switch (physical_device_properties.deviceType) {\n'
     '      case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU: type_name = "discrete"; break;\n'
     '      case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU: type_name = "integrated"; break;\n'
     '      case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU: type_name = "virtual"; break;\n'
     '      case VK_PHYSICAL_DEVICE_TYPE_CPU: type_name = "cpu"; break;\n'
     '      default: break;\n'
     '    }\n'
     '    REXLOG_INFO("R3HD_GPU vulkan_device index={} name=\\"{}\\" type={} vendor=0x{:04X} device=0x{:04X} "\n'
     '                "driver=0x{:08X} api={}.{}.{}",\n'
     '                physical_device_index, physical_device_properties.deviceName, type_name,\n'
     '                physical_device_properties.vendorID, physical_device_properties.deviceID,\n'
     '                physical_device_properties.driverVersion,\n'
     '                VK_API_VERSION_MAJOR(physical_device_properties.apiVersion),\n'
     '                VK_API_VERSION_MINOR(physical_device_properties.apiVersion),\n'
     '                VK_API_VERSION_PATCH(physical_device_properties.apiVersion));\n'
     '  }\n'),
    ('      struct PhysicalDeviceScore {\n'
     '        VkPhysicalDevice physical_device;\n'
     '        uint32_t score;\n'
     '      };\n',
     '      struct PhysicalDeviceScore {\n'
     '        VkPhysicalDevice physical_device;\n'
     '        uint32_t score;\n'
     '        uint32_t type_rank;\n'
     '      };\n'),
    ('        scored_devices.push_back({physical_device, score});\n'
     '      }\n'
     '\n'
     '      std::stable_sort(scored_devices.begin(), scored_devices.end(),\n'
     '                       [](const PhysicalDeviceScore& a, const PhysicalDeviceScore& b) {\n'
     '                         return a.score > b.score;\n'
     '                       });\n'
     '\n'
     '      if (!scored_devices.empty() && scored_devices.front().score != scored_devices.back().score) {\n',
     '        VkPhysicalDeviceProperties props = {};\n'
     '        ifn.vkGetPhysicalDeviceProperties(physical_device, &props);\n'
     '        uint32_t type_rank = 1;\n'
     '        if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) type_rank = 3;\n'
     '        else if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU) type_rank = 2;\n'
     '        else if (props.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU) type_rank = 0;\n'
     '        scored_devices.push_back({physical_device, score, type_rank});\n'
     '      }\n'
     '\n'
     '      std::stable_sort(scored_devices.begin(), scored_devices.end(),\n'
     '                       [](const PhysicalDeviceScore& a, const PhysicalDeviceScore& b) {\n'
     '                         if (a.score != b.score) return a.score > b.score;\n'
     '                         return a.type_rank > b.type_rank;\n'
     '                       });\n'
     '\n'
     '      if (!scored_devices.empty() &&\n'
     '          (scored_devices.front().score != scored_devices.back().score ||\n'
     '           scored_devices.front().type_rank != scored_devices.back().type_rank)) {\n'),
    ('  if (with_presentation) {\n'
     '    provider->ui_samplers_ = UISamplers::Create(provider->vulkan_device_.get());\n',
     '  {  // G6-P206 (D-433): one-shot selected Vulkan GPU summary for support reports.\n'
     '    VkPhysicalDeviceProperties sel_props = {};\n'
     '    ifn.vkGetPhysicalDeviceProperties(provider->vulkan_device_->physical_device(), &sel_props);\n'
     '    REXLOG_INFO("R3HD_GPU vulkan_selected name=\\"{}\\" vendor=0x{:04X} device=0x{:04X} driver=0x{:08X} "\n'
     '                "api={}.{}.{} explicit_index={}",\n'
     '                sel_props.deviceName, sel_props.vendorID, sel_props.deviceID, sel_props.driverVersion,\n'
     '                VK_API_VERSION_MAJOR(sel_props.apiVersion), VK_API_VERSION_MINOR(sel_props.apiVersion),\n'
     '                VK_API_VERSION_PATCH(sel_props.apiVersion), REXCVAR_GET(vulkan_device));\n'
     '  }\n'
     '\n'
     '  if (with_presentation) {\n'
     '    provider->ui_samplers_ = UISamplers::Create(provider->vulkan_device_.get());\n'),
]

TEX_H_EDITS = [
    ('#include <unordered_map>\n'
     '#include <utility>\n',
     '#include <unordered_map>\n'
     '#include <unordered_set>\n'
     '#include <utility>\n'),
    ('#include <rex/ui/vulkan/mem_alloc.h>\n',
     '#include <rex/ui/vulkan/mem_alloc.h>\n'
     '\n'
     '// G6-P206 (D-433): host-side texture replacement for Vulkan (rex/g6p202_texture_replace_vulkan.h).\n'
     'namespace r3hd_texrepl {\n'
     'struct VulkanReplacement;\n'
     'class VulkanManager;\n'
     '}  // namespace r3hd_texrepl\n'),
    ('      uint32_t mip_base_map : 1;            // 22\n',
     '      uint32_t mip_base_map : 1;            // 22\n'
     '      // G6-P206 (D-433): log2 of a bound replacement\'s scale; shifts the sampler LOD window.\n'
     '      uint32_t g6p202_lod_shift : 3;        // 25\n'),
    ('  void UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) override;\n'
     '\n'
     ' private:\n',
     '  void UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) override;\n'
     '\n'
     '  void G6P202OnBaseLoaded(Texture& texture) override;  // G6-P206 (D-433)\n'
     '\n'
     ' private:\n'),
    ('    VkImageView GetView(bool is_signed, uint32_t host_swizzle, bool is_array = true);\n'
     '    VkImageView GetOrCreate3DAs2DImageView(bool is_signed, uint32_t host_swizzle);\n'
     '\n'
     '   private:\n',
     '    VkImageView GetView(bool is_signed, uint32_t host_swizzle, bool is_array = true);\n'
     '    VkImageView GetOrCreate3DAs2DImageView(bool is_signed, uint32_t host_swizzle);\n'
     '\n'
     '    static constexpr VkComponentSwizzle ComponentSwizzleFor(uint32_t texture_swizzle,\n'
     '                                                            uint32_t component_index) {\n'
     '      return GetComponentSwizzle(texture_swizzle, component_index);\n'
     '    }\n'
     '\n'
     '    // G6-P206 (D-433): Vulkan high-resolution texture replacement state.\n'
     '    std::shared_ptr<r3hd_texrepl::VulkanReplacement> g6p202_replacement;\n'
     '    bool g6p202_waiting = false;\n'
     '    uint8_t g6p202_wait_format = 0;\n'
     '    uint32_t g6p202_wait_width = 0, g6p202_wait_height = 0;\n'
     '    uint64_t g6p202_wait_hash = 0;\n'
     '    bool g6p202_listed = false;\n'
     '    uint32_t g6p202_epoch = 0;\n'
     '\n'
     '   private:\n'),
    ('  bool scaled_resolve_last_usage_write_ = false;\n'
     '  std::pair<uint64_t, uint64_t> scaled_resolve_last_written_range_{0, 0};\n'
     '};\n',
     '  bool scaled_resolve_last_usage_write_ = false;\n'
     '  std::pair<uint64_t, uint64_t> scaled_resolve_last_written_range_{0, 0};\n'
     '\n'
     '  // G6-P206 (D-433): Vulkan host-side texture replacement manager and tracking.\n'
     '  void G6P202Pump();\n'
     '  void G6P202Attach(VulkanTexture& texture, std::shared_ptr<r3hd_texrepl::VulkanReplacement> replacement);\n'
     '  void G6P202Retry(VulkanTexture& texture);\n'
     '  void G6P202DetachStale();\n'
     '  std::unique_ptr<r3hd_texrepl::VulkanManager> g6p202_;\n'
     '  std::unordered_set<VulkanTexture*> g6p202_waiting_;\n'
     '  std::unordered_set<VulkanTexture*> g6p202_attached_;\n'
     '  bool g6p202_rebind_ = false;\n'
     '  uint64_t g6p202_frame_ = 0;\n'
     '};\n'),
]

TEX_CPP_HELPERS = '''
// G6-P206 (D-433): Vulkan host-side high-resolution texture replacement helpers (mirrors D3D12 G6-P202/P203).
void VulkanTextureCache::G6P202Attach(VulkanTexture& texture,
                                      std::shared_ptr<r3hd_texrepl::VulkanReplacement> replacement) {
  if (replacement) {
    texture.g6p202_replacement = std::move(replacement);
    g6p202_attached_.insert(&texture);
  } else {
    texture.g6p202_replacement.reset();
    g6p202_attached_.erase(&texture);
  }
}

void VulkanTextureCache::G6P202OnBaseLoaded(Texture& base_texture) {
  if (!g6p202_ || !g6p202_->enabled()) return;
  auto& texture = static_cast<VulkanTexture&>(base_texture);
  const bool had = texture.g6p202_replacement != nullptr;
  if (had) {
    G6P202Attach(texture, nullptr);
    g6p202_rebind_ = true;
  }
  if (texture.g6p202_waiting) {
    texture.g6p202_waiting = false;
    g6p202_waiting_.erase(&texture);
  }
  texture.g6p202_listed = false;
  const TextureKey key = texture.key();
  if (key.dimension != xenos::DataDimension::k2DOrStacked || key.signed_separate || key.scaled_resolve) {
    return;
  }
  r3hd_texrepl::GuestFormat gf;
  switch (key.format) {
    case xenos::TextureFormat::k_DXT1:
    case xenos::TextureFormat::k_DXT1_AS_16_16_16_16:
      gf = r3hd_texrepl::GuestFormat::kDXT1;
      break;
    case xenos::TextureFormat::k_DXT2_3:
    case xenos::TextureFormat::k_DXT2_3_AS_16_16_16_16:
      gf = r3hd_texrepl::GuestFormat::kDXT3;
      break;
    case xenos::TextureFormat::k_DXT4_5:
    case xenos::TextureFormat::k_DXT4_5_AS_16_16_16_16:
      gf = r3hd_texrepl::GuestFormat::kDXT5;
      break;
    default:
      return;
  }
  const uint32_t w = key.GetWidth(), h = key.GetHeight();
  if (!g6p202_->Wants(gf, w, h)) return;
  const uint32_t base_addr = key.base_page << 12;
  const uint32_t base_size = texture.GetGuestBaseSize();
  if (base_size == 0) return;
  const uint8_t* ptr = shared_memory().g6p202_memory().TranslatePhysical(base_addr);
  if (!ptr) return;
  const auto t0 = std::chrono::steady_clock::now();
  const uint64_t hash = r3hd_texrepl::HashGuestBase(ptr, base_size);
  const uint64_t us = uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(
                                   std::chrono::steady_clock::now() - t0)
                                   .count());
  r3hd_texrepl::Key rk{hash, w, h, gf};
  bool pending = false, listed = false;
  char detail[64];
  std::snprintf(detail, sizeof(detail), "base=%08x size=%u", base_addr, base_size);
  auto repl = g6p202_->OnBaseLoaded(rk, key.mip_max_level + 1, us, &pending, detail, &listed);
  if (listed) {
    texture.g6p202_listed = true;
    texture.g6p202_wait_format = uint8_t(gf);
    texture.g6p202_wait_width = w;
    texture.g6p202_wait_height = h;
    texture.g6p202_wait_hash = hash;
    texture.g6p202_epoch = g6p202_->retry_epoch();
  }
  if (repl) {
    G6P202Attach(texture, std::move(repl));
    g6p202_rebind_ = true;
  } else if (pending) {
    texture.g6p202_waiting = true;
    g6p202_waiting_.insert(&texture);
  }
}

void VulkanTextureCache::G6P202Retry(VulkanTexture& texture) {
  if (!g6p202_ || !g6p202_->active() || !texture.g6p202_listed || texture.g6p202_replacement) return;
  r3hd_texrepl::Key rk{texture.g6p202_wait_hash, texture.g6p202_wait_width, texture.g6p202_wait_height,
                       r3hd_texrepl::GuestFormat(texture.g6p202_wait_format)};
  bool pending = false;
  auto repl = g6p202_->Retry(rk, &pending);
  if (repl) {
    G6P202Attach(texture, std::move(repl));
    g6p202_rebind_ = true;
  } else if (pending && !texture.g6p202_waiting) {
    texture.g6p202_waiting = true;
    g6p202_waiting_.insert(&texture);
  }
}

void VulkanTextureCache::G6P202DetachStale() {
  if (!g6p202_ || g6p202_attached_.empty()) return;
  std::vector<VulkanTexture*> stale;
  for (VulkanTexture* t : g6p202_attached_) {
    if (t && t->g6p202_replacement &&
        g6p202_frame_ - t->g6p202_replacement->last_used_frame >= r3hd_texrepl::VulkanManager::kStaleFrames) {
      stale.push_back(t);
    }
  }
  if (stale.empty()) return;
  for (VulkanTexture* t : stale) {
    G6P202Attach(*t, nullptr);
  }
  g6p202_rebind_ = true;
  g6p202_->NoteDetached(uint32_t(stale.size()));
}

void VulkanTextureCache::G6P202Pump() {
  if (!g6p202_) return;
  const uint64_t submission = command_processor_.GetCurrentSubmission();
  const uint32_t ready = g6p202_->Pump(
      submission, g6p202_frame_,
      [this](VkImage image, VkBuffer staging, const VkBufferImageCopy* regions, uint32_t count) {
        command_processor_.PushImageMemoryBarrier(
            image, ui::vulkan::util::InitializeSubresourceRange(),
            VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0,
            VK_ACCESS_TRANSFER_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED,
            VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        command_processor_.SubmitBarriers(true);
        DeferredCommandBuffer& cb = command_processor_.deferred_command_buffer();
        VkBufferImageCopy* dst = cb.CmdCopyBufferToImageEmplace(
            staging, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, count);
        std::memcpy(dst, regions, sizeof(VkBufferImageCopy) * count);
        command_processor_.PushImageMemoryBarrier(
            image, ui::vulkan::util::InitializeSubresourceRange(),
            VK_PIPELINE_STAGE_TRANSFER_BIT, guest_shader_pipeline_stages_,
            VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT,
            VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
      });
  if (g6p202_waiting_.empty()) return;
  for (auto it = g6p202_waiting_.begin(); it != g6p202_waiting_.end();) {
    VulkanTexture* t = *it;
    r3hd_texrepl::Key rk{t->g6p202_wait_hash, t->g6p202_wait_width, t->g6p202_wait_height,
                         r3hd_texrepl::GuestFormat(t->g6p202_wait_format)};
    auto repl = ready ? g6p202_->FindResident(rk) : nullptr;
    if (repl) {
      G6P202Attach(*t, std::move(repl));
      t->g6p202_waiting = false;
      it = g6p202_waiting_.erase(it);
      g6p202_rebind_ = true;
    } else if (g6p202_->IsFailed(rk)) {
      t->g6p202_waiting = false;
      it = g6p202_waiting_.erase(it);
    } else {
      ++it;
    }
  }
}
'''

TEX_CPP_EDITS = [
    ('#include <rex/graphics/vulkan/texture_cache.h>\n',
     '#include <rex/graphics/vulkan/texture_cache.h>\n'
     '#include <rex/g6p202_texture_replace_vulkan.h>  // G6-P206 (D-433)\n'),
    ('  // Textures memory is allocated using the Vulkan Memory Allocator, destroy all\n'
     '  // textures before destroying VMA.\n'
     '  DestroyAllTextures(true);\n'
     '\n'
     '  if (vma_allocator_ != VK_NULL_HANDLE) {\n',
     '  // Textures memory is allocated using the Vulkan Memory Allocator, destroy all\n'
     '  // textures before destroying VMA.\n'
     '  DestroyAllTextures(true);\n'
     '  // G6-P206 (D-433): release Vulkan texture replacements before destroying VMA.\n'
     '  g6p202_waiting_.clear();\n'
     '  g6p202_attached_.clear();\n'
     '  if (g6p202_) {\n'
     '    g6p202_->ReleaseAll();\n'
     '    g6p202_.reset();\n'
     '  }\n'
     '\n'
     '  if (vma_allocator_ != VK_NULL_HANDLE) {\n'),
    ('void VulkanTextureCache::BeginFrame() {\n'
     '  TextureCache::BeginFrame();\n'
     '\n'
     '  std::memset(unsupported_format_features_used_, 0, sizeof(unsupported_format_features_used_));\n'
     '}\n',
     'void VulkanTextureCache::BeginFrame() {\n'
     '  TextureCache::BeginFrame();\n'
     '\n'
     '  std::memset(unsupported_format_features_used_, 0, sizeof(unsupported_format_features_used_));\n'
     '  // G6-P206 (D-433): collect completed staging buffers and enforce budget.\n'
     '  if (g6p202_ && g6p202_->enabled()) {\n'
     '    ++g6p202_frame_;\n'
     '    g6p202_->Collect(command_processor_.GetCompletedSubmission());\n'
     '    if (g6p202_->TakeDetachRequest()) {\n'
     '      G6P202DetachStale();\n'
     '    }\n'
     '    g6p202_->MaybeLogStats(g6p202_frame_);\n'
     '  }\n'
     '}\n'),
    ('  TextureCache::RequestTextures(used_texture_mask);\n'
     '\n'
     '  // Pre-create 3D-as-2D wrappers while still in texture request phase.\n',
     '  // G6-P206 (D-433): upload prepared replacement textures on the render thread.\n'
     '  if (g6p202_ && g6p202_->HasPrepared()) {\n'
     '    G6P202Pump();\n'
     '  }\n'
     '\n'
     '  TextureCache::RequestTextures(used_texture_mask);\n'
     '\n'
     '  if (g6p202_ && g6p202_->active()) {\n'
     '    uint32_t g6p202_epoch = g6p202_->retry_epoch();\n'
     '    uint32_t retry_mask = used_texture_mask, retry_index;\n'
     '    while (rex::bit_scan_forward(retry_mask, &retry_index)) {\n'
     '      retry_mask &= ~(uint32_t(1) << retry_index);\n'
     '      const TextureBinding* retry_binding = GetValidTextureBinding(retry_index);\n'
     '      VulkanTexture* t = retry_binding ? static_cast<VulkanTexture*>(retry_binding->texture) : nullptr;\n'
     '      if (t && t->g6p202_listed && !t->g6p202_replacement && t->g6p202_epoch != g6p202_epoch) {\n'
     '        t->g6p202_epoch = g6p202_epoch;\n'
     '        G6P202Retry(*t);\n'
     '      }\n'
     '    }\n'
     '  }\n'
     '\n'
     '  if (g6p202_rebind_) {\n'
     '    g6p202_rebind_ = false;\n'
     '    UpdateTextureBindingsImpl(~uint32_t(0));\n'
     '  }\n'
     '\n'
     '  // Pre-create 3D-as-2D wrappers while still in texture request phase.\n'),
    ('      // Will be referenced by the command buffer, so mark as used.\n'
     '      binding_texture->MarkAsUsed();\n',
     '      // Will be referenced by the command buffer, so mark as used.\n'
     '      binding_texture->MarkAsUsed();\n'
     '      if (binding_texture->g6p202_replacement) {  // G6-P206 (D-433)\n'
     '        binding_texture->g6p202_replacement->last_used_submission =\n'
     '            command_processor_.GetCurrentSubmission();\n'
     '        binding_texture->g6p202_replacement->last_used_frame = g6p202_frame_;\n'
     '      }\n'),
    ('  parameters.aniso_filter = aniso_filter;\n'
     '\n'
     '  return parameters;\n',
     '  parameters.aniso_filter = aniso_filter;\n'
     '\n'
     '  // G6-P206 (D-433): shift sampler LOD window by log2(scale) when a replacement is bound.\n'
     '  if (g6p202_ && g6p202_->active()) {\n'
     '    const TextureBinding* texture_binding = GetValidTextureBinding(binding.fetch_constant);\n'
     '    const VulkanTexture* bound =\n'
     '        texture_binding ? static_cast<const VulkanTexture*>(texture_binding->texture) : nullptr;\n'
     '    if (bound && bound->g6p202_replacement) {\n'
     '      parameters.g6p202_lod_shift = bound->g6p202_replacement->scale_log2;\n'
     '    }\n'
     '  }\n'
     '\n'
     '  return parameters;\n'),
    ('  sampler_create_info.minLod = float(parameters.mip_min_level);\n'
     '  if (parameters.mip_base_map) {\n'
     '    assert_false(parameters.mip_linear);\n'
     '    sampler_create_info.maxLod = sampler_create_info.minLod + 0.25f;\n'
     '  } else {\n'
     '    sampler_create_info.maxLod = VK_LOD_CLAMP_NONE;\n'
     '  }\n',
     '  sampler_create_info.minLod = float(parameters.mip_min_level);\n'
     '  if (parameters.mip_base_map) {\n'
     '    assert_false(parameters.mip_linear);\n'
     '    sampler_create_info.maxLod = sampler_create_info.minLod + 0.25f;\n'
     '  } else {\n'
     '    sampler_create_info.maxLod = VK_LOD_CLAMP_NONE;\n'
     '  }\n'
     '  if (parameters.g6p202_lod_shift) {  // G6-P206 (D-433): guest level L is replacement level L + shift\n'
     '    uint32_t shift = parameters.g6p202_lod_shift;\n'
     '    sampler_create_info.minLod = float(r3hd_texrepl::ShiftedMinLevel(parameters.mip_min_level, shift));\n'
     '    if (parameters.mip_base_map) {\n'
     '      sampler_create_info.maxLod = float(parameters.mip_min_level + shift) + 0.25f;\n'
     '    }\n'
     '  }\n'),
    ('        vulkan_binding.image_view_unsigned =\n'
     '            static_cast<VulkanTexture*>(binding->texture)->GetView(false, binding->host_swizzle);\n',
     '        auto* vk_tex = static_cast<VulkanTexture*>(binding->texture);\n'
     '        VkImageView repl_view = VK_NULL_HANDLE;\n'
     '        if (vk_tex->g6p202_replacement && g6p202_) {\n'
     '          repl_view = g6p202_->GetOrCreateView(\n'
     '              *vk_tex->g6p202_replacement, binding->host_swizzle, vk_tex->key().mip_max_level + 1,\n'
     '              VulkanTexture::ComponentSwizzleFor);\n'
     '        }\n'
     '        vulkan_binding.image_view_unsigned =\n'
     '            repl_view != VK_NULL_HANDLE ? repl_view : vk_tex->GetView(false, binding->host_swizzle);\n'),
    ('        if (uses_unsigned && host_format_pair.format_unsigned.format != VK_FORMAT_UNDEFINED) {\n'
     '          vulkan_binding.image_view_unsigned = texture->GetView(false, binding->host_swizzle);\n'
     '        }\n',
     '        if (uses_unsigned && host_format_pair.format_unsigned.format != VK_FORMAT_UNDEFINED) {\n'
     '          VkImageView repl_view = VK_NULL_HANDLE;\n'
     '          if (texture->g6p202_replacement && g6p202_) {\n'
     '            repl_view = g6p202_->GetOrCreateView(\n'
     '                *texture->g6p202_replacement, binding->host_swizzle, texture->key().mip_max_level + 1,\n'
     '                VulkanTexture::ComponentSwizzleFor);\n'
     '          }\n'
     '          vulkan_binding.image_view_unsigned =\n'
     '              repl_view != VK_NULL_HANDLE ? repl_view : texture->GetView(false, binding->host_swizzle);\n'
     '        }\n'),
    ('VulkanTextureCache::VulkanTexture::~VulkanTexture() {\n'
     '  const VulkanTextureCache& vulkan_texture_cache =\n'
     '      static_cast<const VulkanTextureCache&>(texture_cache());\n',
     'VulkanTextureCache::VulkanTexture::~VulkanTexture() {\n'
     '  auto& vulkan_texture_cache = static_cast<VulkanTextureCache&>(texture_cache());\n'
     '  if (g6p202_waiting) {\n'
     '    vulkan_texture_cache.g6p202_waiting_.erase(this);\n'
     '  }\n'
     '  if (g6p202_replacement) {\n'
     '    vulkan_texture_cache.g6p202_attached_.erase(this);\n'
     '  }\n'),
    ('  if (IsDrawResolutionScaled() && !InitializeScaledResolveBuffer()) {\n'
     '    return false;\n'
     '  }\n',
     '  if (IsDrawResolutionScaled() && !InitializeScaledResolveBuffer()) {\n'
     '    return false;\n'
     '  }\n'
     '\n'
     '  // G6-P206 (D-433): off unless R3HD_TEXTURE_REPLACE / R3HD_TEXTURE_REPLACE_LOG=1.\n'
     '  g6p202_ = std::make_unique<r3hd_texrepl::VulkanManager>();\n'
     '  g6p202_->Init(vulkan_device, vma_allocator_, [](const char* line) { REXGPU_INFO("{}", line); });\n'),
    ('}  // namespace rex::graphics::vulkan\n',
     TEX_CPP_HELPERS + '\n}  // namespace rex::graphics::vulkan\n'),
]


if __name__ == '__main__':
    VK_TEXREPL_DST.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(VK_TEXREPL_SRC, VK_TEXREPL_DST)
    patch_once(PRESENTER, PRESENTER_EDITS)
    patch_once(PROVIDER, PROVIDER_EDITS)
    patch_once(TEX_H, TEX_H_EDITS)
    patch_once(TEX_CPP, TEX_CPP_EDITS)
    print('G6P206_VULKAN_MODERN_PATCH_OK')
