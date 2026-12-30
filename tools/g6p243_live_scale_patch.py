"""G6-P243 (D-467): the render resolution changes while the game runs, the renderers' side. Replays last, after
g6p242_msaa_patch.py.

tools/r3hd_rescale.h says when, what is lost and how the previous scale returns. Here: the safe point at the end of a
frame, where the SDK also clears its caches; making the three scale-dependent caches again (Direct3D 12 and Vulkan);
the memory the system offers; and the two places where a render target or texture may fail to be made later.

Without a request the only new work is one comparison at the end of a frame."""
from __future__ import annotations

from m16_runtime_patch import install
from m8_runtime_patch import patch_once

D3D = "src/graphics/d3d12/command_processor.cpp"
VK = "src/graphics/vulkan/command_processor.cpp"
EDITS: dict[str, list[tuple[str, str]]] = {}

VIEWS = '''    // kEdramRawSRV.
    render_target_cache_->WriteEdramRawSRVDescriptor(provider.OffsetViewDescriptor(
        view_bindless_heap_cpu_start_, uint32_t(SystemBindlessView::kEdramRawSRV)));
    // kEdramR32UintSRV.
    render_target_cache_->WriteEdramUintPow2SRVDescriptor(
        provider.OffsetViewDescriptor(view_bindless_heap_cpu_start_,
                                      uint32_t(SystemBindlessView::kEdramR32UintSRV)),
        2);
    // kEdramR32G32UintSRV.
    render_target_cache_->WriteEdramUintPow2SRVDescriptor(
        provider.OffsetViewDescriptor(view_bindless_heap_cpu_start_,
                                      uint32_t(SystemBindlessView::kEdramR32G32UintSRV)),
        3);
    // kEdramR32G32B32A32UintSRV.
    render_target_cache_->WriteEdramUintPow2SRVDescriptor(
        provider.OffsetViewDescriptor(view_bindless_heap_cpu_start_,
                                      uint32_t(SystemBindlessView::kEdramR32G32B32A32UintSRV)),
        4);
    // kEdramRawUAV.
    render_target_cache_->WriteEdramRawUAVDescriptor(provider.OffsetViewDescriptor(
        view_bindless_heap_cpu_start_, uint32_t(SystemBindlessView::kEdramRawUAV)));
    // kEdramR32UintUAV.
    render_target_cache_->WriteEdramUintPow2UAVDescriptor(
        provider.OffsetViewDescriptor(view_bindless_heap_cpu_start_,
                                      uint32_t(SystemBindlessView::kEdramR32UintUAV)),
        2);
    // kEdramR32G32UintUAV.
    render_target_cache_->WriteEdramUintPow2UAVDescriptor(
        provider.OffsetViewDescriptor(view_bindless_heap_cpu_start_,
                                      uint32_t(SystemBindlessView::kEdramR32G32UintUAV)),
        3);
    // kEdramR32G32B32A32UintUAV.
    render_target_cache_->WriteEdramUintPow2UAVDescriptor(
        provider.OffsetViewDescriptor(view_bindless_heap_cpu_start_,
                                      uint32_t(SystemBindlessView::kEdramR32G32B32A32UintUAV)),
        4);
'''

DECLARATIONS = '''
  // G6-P243: the scale-dependent caches, made again between two frames (rex/r3hd_rescale.h).
  void R3HDRescale();
  bool R3HDMakeCaches(r3hd_rescale::Scale scale);
'''

# What both renderers do the same way. @LOST@: the renderer's own mark for "no more drawing".
RESCALE = '''
// G6-P243: called with the graphics card idle, nothing open and the caches already cleared.
void @CLASS@::R3HDRescale() {
  auto& control = r3hd_rescale::Get();
  const auto start = std::chrono::steady_clock::now();
  const auto ms = [&] {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
  };
  r3hd_rescale::Scale wanted;
  const bool change = control.Begin(
      wanted, [&](r3hd_rescale::Scale scale) { return R3HDScaleSupported(scale); },
      [&](uint64_t& used, uint64_t& budget) { R3HDVideoMemory(used, budget); });
  if (!change) return;
  const r3hd_rescale::Scale before = control.Before();
  // The active shaders belong to the pipeline cache: keep their code, in the byte order of the console's memory.
  struct Kept {
    xenos::ShaderType type;
    std::vector<uint32_t> code;
  };
  std::vector<Kept> kept;
  for (Shader* shader : {active_vertex_shader_, active_pixel_shader_}) {
    if (!shader) continue;
    Kept k{shader->type(), shader->ucode_data()};
    for (uint32_t& dword : k.code) dword = rex::byte_swap(dword);
    kept.push_back(std::move(k));
  }
  active_vertex_shader_ = nullptr;
  active_pixel_shader_ = nullptr;
  r3hd_rescale::Scale made;
  for (const r3hd_rescale::Scale scale : {wanted, before, r3hd_rescale::Scale{2, 2}}) {
    if (R3HDMakeCaches(scale)) {
      made = scale;
      break;
    }
    REXGPU_ERROR("R3HD rescale scale={}x{} halves: the caches could not be made", scale.x2, scale.y2);
  }
  if (!made) {  // not even 1x: as a lost graphics card
    @LOST@ = true;
    if (graphics_system_) graphics_system_->OnHostGpuLossFromAnyThread(true);
    return;
  }
  const double created = ms();
  if (control.title_id) {
    pipeline_cache_->InitializeShaderStorage(control.cache_root, control.title_id, true);
  }
  for (const Kept& k : kept) {
    Shader* shader = LoadShader(k.type, 0, k.code.data(), uint32_t(k.code.size()));
    (k.type == xenos::ShaderType::kVertex ? active_vertex_shader_ : active_pixel_shader_) = shader;
  }
  const bool retreat = control.retreat();
  control.Done(wanted, made);
  REXGPU_INFO("R3HD rescale frame={} from={}x{} to={}x{} halves asked={}x{} retreat={} created_ms={:.1f} total_ms={:.1f} "
              "frame_ms={:.1f} gpu_ms={:.1f}",
              frame_current_, before.x2, before.y2, made.x2, made.y2, wanted.x2, wanted.y2, retreat ? 1 : 0, created,
              ms(), control.pace().each / 1000, control.pace().gpu / 1000);
}
'''

D3D_PARTS = '''
void D3D12CommandProcessor::R3HDWriteEdramViews() {  // G6-P243: these views belong to the render target cache
  if (!bindless_resources_used_) return;
  const ui::d3d12::D3D12Provider& provider = GetD3D12Provider();
''' + VIEWS + '''}

bool D3D12CommandProcessor::R3HDScaleSupported(r3hd_rescale::Scale scale) const {
  if (scale.x2 == 1) return false;  // G6-P304: 1:2 has Vulkan shaders only
  uint32_t x = scale.Rational() ? 2 : scale.X(), y = scale.Rational() ? 2 : scale.Y();  // 3:2 asks for the room of 2x
  return D3D12TextureCache::ClampDrawResolutionScaleToMaxSupported(x, y, GetD3D12Provider());
}

void D3D12CommandProcessor::R3HDVideoMemory(uint64_t& used, uint64_t& budget) const {
  const LUID luid = GetD3D12Provider().GetDevice()->GetAdapterLuid();
  Microsoft::WRL::ComPtr<IDXGIFactory4> factory;
  Microsoft::WRL::ComPtr<IDXGIAdapter3> adapter;
  DXGI_QUERY_VIDEO_MEMORY_INFO info = {};
  if (FAILED(GetD3D12Provider().GetDXGIFactory()->QueryInterface(IID_PPV_ARGS(&factory))) ||
      FAILED(factory->EnumAdapterByLuid(luid, IID_PPV_ARGS(&adapter))) ||
      FAILED(adapter->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &info))) {
    return;
  }
  used = info.CurrentUsage;
  budget = info.Budget;
}

bool D3D12CommandProcessor::R3HDMakeCaches(r3hd_rescale::Scale scale) {
  pipeline_cache_.reset();
  texture_cache_.reset();
  render_target_cache_.reset();
  if (r3hd_rescale::Control::Test("create")) return false;
  g6p89::ActiveFlag().store(scale.Rational() ? scale.x2 : 0);  // the caches and the shader translators read it while they are made
  render_target_cache_ = std::make_unique<D3D12RenderTargetCache>(*register_file_, *memory_, scale.X(), scale.Y(),
                                                                  *this, bindless_resources_used_);
  if (!render_target_cache_->Initialize()) return false;
  texture_cache_ = D3D12TextureCache::Create(*register_file_, *shared_memory_, scale.X(), scale.Y(), *this,
                                             bindless_resources_used_);
  if (!texture_cache_) return false;
  pipeline_cache_ = std::make_unique<PipelineCache>(*this, *register_file_, *render_target_cache_.get(),
                                                    bindless_resources_used_);
  if (!pipeline_cache_->Initialize()) return false;
  R3HDWriteEdramViews();
  current_texture_layout_uid_vertex_ = current_texture_layout_uid_pixel_ = 0;
  current_sampler_layout_uid_vertex_ = current_sampler_layout_uid_pixel_ = 0;
  return true;
}
'''

VK_PARTS = '''
bool VulkanCommandProcessor::R3HDScaleSupported(r3hd_rescale::Scale) const { return true; }

void VulkanCommandProcessor::R3HDVideoMemory(uint64_t& used, uint64_t& budget) const {
  const ui::vulkan::VulkanDevice* const vulkan_device = GetVulkanDevice();
  if (!vulkan_device->extensions().ext_EXT_memory_budget) return;
  VkPhysicalDeviceMemoryBudgetPropertiesEXT room = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_BUDGET_PROPERTIES_EXT};
  VkPhysicalDeviceMemoryProperties2 memory = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_PROPERTIES_2, &room};
  vulkan_device->vulkan_instance()->functions().vkGetPhysicalDeviceMemoryProperties2(vulkan_device->physical_device(),
                                                                                     &memory);
  for (uint32_t i = 0; i < memory.memoryProperties.memoryHeapCount; ++i) {  // the largest of the card's own
    if ((memory.memoryProperties.memoryHeaps[i].flags & VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) && room.heapBudget[i] > budget) {
      used = room.heapUsage[i];
      budget = room.heapBudget[i];
    }
  }
}

bool VulkanCommandProcessor::R3HDMakeCaches(r3hd_rescale::Scale scale) {
  // Framebuffers and images of the old caches were destroyed with them or wait in the lists that are empty by now.
  texture_cache_.reset();
  pipeline_cache_.reset();
  render_target_cache_.reset();
  if (r3hd_rescale::Control::Test("create")) return false;
  g6p89::ActiveFlag().store(scale.Rational() ? scale.x2 : 0);  // the caches and the shader translators read it while they are made
  render_target_cache_ =
      std::make_unique<VulkanRenderTargetCache>(*register_file_, *memory_, scale.X(), scale.Y(), *this);
  if (!render_target_cache_->Initialize(r3hd_rescale::Get().shared_memory_bindings)) return false;
  pipeline_cache_ = std::make_unique<VulkanPipelineCache>(*this, *register_file_, *render_target_cache_,
                                                          guest_shader_vertex_stages_);
  if (!pipeline_cache_->Initialize()) return false;
  texture_cache_ = VulkanTextureCache::Create(*register_file_, *shared_memory_, scale.X(), scale.Y(), *this,
                                              guest_shader_pipeline_stages_);
  if (!texture_cache_) return false;
  if (render_target_cache_->GetPath() == RenderTargetCache::Path::kPixelShaderInterlock) {
    const VkDescriptorBufferInfo edram = {render_target_cache_->edram_buffer(), 0, VK_WHOLE_SIZE};
    VkWriteDescriptorSet write = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    write.dstSet = shared_memory_and_edram_descriptor_set_;
    write.dstBinding = 1;
    write.descriptorCount = 1;
    write.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
    write.pBufferInfo = &edram;
    GetVulkanDevice()->functions().vkUpdateDescriptorSets(GetVulkanDevice()->device(), 1, &write, 0, nullptr);
  }
  return true;
}
'''


def common(name: str, lost: str, parts: str, fence: str, frames: str) -> list[tuple[str, str]]:
    storage = "  CommandProcessor::InitializeShaderStorage(cache_root, title_id, blocking);\n"
    head = f"void {name}::InitializeShaderStorage("
    return [
        (storage, "  r3hd_rescale::Get().cache_root = cache_root;  // G6-P243\n"
                  "  r3hd_rescale::Get().title_id = title_id;\n" + storage),
        (head, (parts + RESCALE).lstrip("\n").replace("@CLASS@", name).replace("@LOST@", lost) + "\n" + head),
        ("    if (cache_clear_requested_ && AwaitAllQueueOperationsCompletion()) {\n      cache_clear_requested_ = false;\n",
         "    r3hd_rescale::Sample r3hd_frame;  // G6-P273, G6-P274\n"
         "    {\n"  # G6-P283: always, for the log
         f"      {fence}(0);\n"
         f"      const uint64_t last = closed_frame_submissions_[(frame_current_ + {frames} - 1) % {frames}];\n"
         f"      r3hd_frame.behind = closed_frame_submissions_[(frame_current_ + {frames} - 2) % {frames}] > submission_completed_;\n"
         "      r3hd_frame.gpu = r3hd_gpu_time_.FrameEnd(last, submission_completed_);\n"
         "      r3hd_frame.now = uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(\n"
         "                                    std::chrono::steady_clock::now().time_since_epoch()).count());\n"
         "      r3hd_frame.target_x2 = r3hd_rescale::Get().Target();\n"
         "      if (const auto load = r3hd_rescale::Get().load.Add(r3hd_frame)) {  // G6-P283: every ten seconds\n"
         "        uint64_t used = 0, budget = 0;\n"
         "        R3HDVideoMemory(used, budget);\n"
         "        r3hd_live::Shared().picture_us = uint32_t(load.each_ms * 1000);\n"
         "        r3hd_live::Shared().gpu_us = uint32_t(load.gpu_ms * 1000);\n"
         "        r3hd_live::Shared().video_used_mb = uint32_t(used >> 20);\n"
         "        r3hd_live::Shared().video_budget_mb = uint32_t(budget >> 20);\n"
         "        REXGPU_INFO(\"R3HD load pictures={} each_ms={:.2f} wanted_ms={:.2f} gpu_ms={:.2f} seconds={} slow_card={} slow_other={} \"\n"
         "                    \"memory_mb={} budget_mb={}\", load.pictures, load.each_ms, 2000.0 / r3hd_frame.target_x2, load.gpu_ms,\n"
         "                    load.seconds, load.slow_card, load.slow_other, used >> 20, budget >> 20);\n"
         "      }\n"
         "    }\n"
         "    const bool r3hd_rescale_due = r3hd_rescale::Get().Due(r3hd_frame);  // G6-P243\n"
         "    if ((cache_clear_requested_ || r3hd_rescale_due) && AwaitAllQueueOperationsCompletion()) {\n"
         "      const bool r3hd_clear_memory = cache_clear_requested_;\n"
         "      cache_clear_requested_ = false;\n"),
        ("      shared_memory_->ClearCache();\n    }\n",
         "      if (r3hd_clear_memory) shared_memory_->ClearCache();\n"
         "      if (r3hd_rescale_due) R3HDRescale();\n    }\n"),
    ]


EDITS[D3D] = [
    (VIEWS, "    R3HDWriteEdramViews();\n"),
    ("    deferred_command_list_.Execute(command_list_, command_list_1_);\n",  # G6-P274
     "    r3hd_gpu_time_.Begin(provider.GetDevice(), direct_queue, command_list_, submission_current_);\n"
     "    deferred_command_list_.Execute(command_list_, command_list_1_);\n"
     "    r3hd_gpu_time_.End(command_list_, submission_current_);\n"),
    *common("D3D12CommandProcessor", "device_removed_", D3D_PARTS, "CheckSubmissionFence", "kQueueFrames"),
]
EDITS[VK] = [
    ("#include <rex/graphics/vulkan/shared_memory.h>\n",
     "#include <rex/graphics/vulkan/shared_memory.h>\n#include <rex/m3_gpu_trace.h>  // G6-P304\n"),
    ("  uint32_t shared_memory_binding_count = UINT32_C(1) << shared_memory_binding_count_log2;\n",
     "  uint32_t shared_memory_binding_count = UINT32_C(1) << shared_memory_binding_count_log2;\n"
     "  r3hd_rescale::Get().shared_memory_bindings = shared_memory_binding_count;  // G6-P243\n"),
    ("    deferred_command_buffer_.Execute(command_buffer.buffer);\n",  # G6-P274
     "    r3hd_gpu_time_.Begin(vulkan_device, command_buffer.buffer, GetCurrentSubmission());\n"
     "    deferred_command_buffer_.Execute(command_buffer.buffer);\n"
     "    r3hd_gpu_time_.End(command_buffer.buffer, GetCurrentSubmission());\n"),
    ("void VulkanCommandProcessor::ShutdownContext() {\n  AwaitAllQueueOperationsCompletion();\n",
     "void VulkanCommandProcessor::ShutdownContext() {\n  AwaitAllQueueOperationsCompletion();\n"
     "  r3hd_gpu_time_.Shutdown(GetVulkanDevice());  // G6-P274\n"),
    *common("VulkanCommandProcessor", "device_lost_", VK_PARTS, "CheckSubmissionFenceAndDeviceLoss", "kMaxFramesInFlight"),
    ("  // was not called), to prevent leaking per-frame resources.\n  EndSubmission(true);\n",
     "  // was not called), to prevent leaking per-frame resources.\n  EndSubmission(true);\n"
     "  m3gpu::Picture(presenter, ++m3gpu::counters().swaps);  // G6-P304: the pictures a hidden test asks for\n"),
]
SWAP = "// Called at the end of the backend's swap handling, on the command-processor thread.\n"
EDITS["include/rex/m3_gpu_trace.h"] = [  # G6-P304: the picture part of Swap by itself, for Vulkan
    (SWAP, "inline void Picture(rex::ui::Presenter* presenter, uint64_t n);\n\n" + SWAP),
    ("  if (!presenter || !CaptureAt(n)) return;\n",
     "  Picture(presenter, n);\n}\n\n"
     "// Writes picture n if somebody asked for it (CaptureAt); normal play never does.\n"
     "inline void Picture(rex::ui::Presenter* presenter, uint64_t n) {\n"
     "  if (!presenter || !CaptureAt(n)) return;\n"),
]
QUERIES = '''  bool R3HDScaleSupported(r3hd_rescale::Scale scale) const;
  void R3HDVideoMemory(uint64_t& used, uint64_t& budget) const;
'''
CONTEXT = "  bool SetupContext() override;\n  void ShutdownContext() override;\n"
INCLUDE = "#include <rex/graphics/command_processor.h>\n"
EDITS["include/rex/graphics/d3d12/command_processor.h"] = [
    (INCLUDE, INCLUDE + "#include <rex/r3hd_gpu_time_d3d12.h>\n#include <rex/r3hd_rescale.h>  // G6-P243\n"),
    (CONTEXT, CONTEXT + DECLARATIONS + QUERIES + "  void R3HDWriteEdramViews();\n"
     "  r3hd_gpu_time::D3D12 r3hd_gpu_time_;  // G6-P274\n"),
]
EDITS["include/rex/graphics/vulkan/command_processor.h"] = [
    (INCLUDE, INCLUDE + "#include <rex/r3hd_gpu_time_vulkan.h>\n#include <rex/r3hd_rescale.h>  // G6-P243\n"),
    (CONTEXT, CONTEXT + DECLARATIONS + QUERIES + "  r3hd_gpu_time::Vulkan r3hd_gpu_time_;  // G6-P274\n"),
]
EDITS["src/graphics/pipeline/render_target/cache.cpp"] = [
    ("namespace rex::graphics {\n", "#include <rex/r3hd_rescale.h>  // G6-P243\n\nnamespace rex::graphics {\n"),
    ("    render_target = CreateRenderTarget(key);\n",
     "    render_target = r3hd_rescale::Control::Test(\"later\") ? nullptr : CreateRenderTarget(key);  // G6-P243\n"
     "    if (!render_target) r3hd_rescale::Get().NoteFailure();\n"),
]
EDITS["src/graphics/pipeline/texture/cache.cpp"] = [
    ("namespace rex::graphics {\n", "#include <rex/r3hd_rescale.h>  // G6-P243\n\nnamespace rex::graphics {\n"),
    ("    if (!new_texture) {\n      key.LogAction(\"Failed to create\");\n",
     "    if (!new_texture) {\n      if (key.scaled_resolve) r3hd_rescale::Get().NoteFailure();  // G6-P243\n"
     "      key.LogAction(\"Failed to create\");\n"),
]


def main() -> int:
    install("r3hd_rescale.h")
    for name in ("r3hd_gpu_time.h", "r3hd_gpu_time_d3d12.h", "r3hd_gpu_time_vulkan.h"):
        install(name)
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
