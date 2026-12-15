"""G6-P210 (D-437): Native 16:10 aspect ratio SDK patch (replay after G6-P209 at the same pin).

Installs `tools/g6p210_aspect.h` -> `external/rexglue-sdk/include/rex/g6p210_aspect.h` and wires:
1. `src/kernel/xboxkrnl/xboxkrnl_video.cpp`:
   - Single process-wide `extern "C"` aspect-ratio state shared by `ui::Presenter`,
     `D3D12CommandProcessor`, `VulkanCommandProcessor`, `VdSwap`, and `r3hd` (`m2_trace.cpp`).
   - Read-only Bink movie active check (`0x82B3C338 != 0`) inside `VdSwap` so pre-rendered 16:9
     Bink movies and their `VS.sub` subtitles stay cleanly letterboxed at 16:9.
   - Bounded transition logging (`G6P210 aspect ...`), never per frame.
2. `src/ui/presenter.cpp`:
   - Reports presenter surface dimensions on connect/reconnect/resize (`R3HDAspectUpdateSurface`).
   - Applies effective display aspect ratio in `Presenter::GetGuestOutputPaintFlow`
     (`R3HDAspectApplyDisplayRatio`) for both D3D12 and Vulkan.
3. `src/graphics/d3d12/command_processor.cpp` & `src/graphics/vulkan/command_processor.cpp`:
   - Applies 2D UI vertical aspect counter-scaling (`viewport_info.ndc_scale[1] *= R3HDAspectUiYScale(...)`)
     for verified 2D UI shader pair `VS 0x9814110B04794E2C / PS 0xBD552EAB9088ECFD` while 16:10 is active.
"""
from m8_runtime_patch import patch_once
from m16_runtime_patch import install

VIDEO = "src/kernel/xboxkrnl/xboxkrnl_video.cpp"
PRESENTER = "src/ui/presenter.cpp"
D3D12_CP = "src/graphics/d3d12/command_processor.cpp"
VULKAN_CP = "src/graphics/vulkan/command_processor.cpp"

VIDEO_IMPL = """
// G6-P210 (D-437): single process-wide native 16:10 aspect-ratio state.
namespace {
struct G6P210State {
  g6p210::Mode mode = g6p210::ParseMode(std::getenv("R3HD_ASPECT_RATIO"));
  std::atomic<uint32_t> surface_w{0};
  std::atomic<uint32_t> surface_h{0};
  std::atomic<bool> bink_active{false};
  std::atomic<uint64_t> last_log_key{UINT64_MAX};

  void LogIfChanged(uint32_t w, uint32_t h, bool bink) {
    const bool active = g6p210::IsActiveFor(mode, w, h, bink);
    const uint64_t key = (uint64_t(w) << 32) | (uint64_t(h) << 2) | (uint64_t(active ? 1u : 0u) << 1) |
                         uint64_t(bink ? 1u : 0u);
    if (last_log_key.exchange(key, std::memory_order_relaxed) != key) {
      const float y_scale = g6p210::ComputeYScale(mode, w, h, bink);
      const char* state = bink ? "bink_16_9" : (active ? "active_16_10" : "inactive_16_9");
      REXLOG_INFO("G6P210 aspect mode={} state={} surface={}x{} y_scale={:.6f} bink={}",
                  g6p210::ModeName(mode), state, w, h, y_scale, bink ? 1 : 0);
    }
  }
};
G6P210State& GetG6P210State() {
  static G6P210State s;
  return s;
}
}  // namespace

extern "C" void R3HDAspectUpdateSurface(uint32_t width, uint32_t height) {
  auto& s = GetG6P210State();
  s.surface_w.store(width, std::memory_order_relaxed);
  s.surface_h.store(height, std::memory_order_relaxed);
  s.LogIfChanged(width, height, s.bink_active.load(std::memory_order_relaxed));
}

extern "C" void R3HDAspectOnSwap(const uint8_t* guest_base) {
  if (!guest_base) return;
  auto& s = GetG6P210State();
  const bool bink = g6p210::LoadBE32(guest_base, g6p210::kBinkHandleGuestAddr) != 0;
  const bool prev = s.bink_active.exchange(bink, std::memory_order_relaxed);
  if (prev != bink) {
    s.LogIfChanged(s.surface_w.load(std::memory_order_relaxed),
                   s.surface_h.load(std::memory_order_relaxed), bink);
  }
}

extern "C" void R3HDAspectApplyDisplayRatio(uint32_t* dar_x, uint32_t* dar_y,
                                            uint32_t surface_w, uint32_t surface_h) {
  if (!dar_x || !dar_y) return;
  auto& s = GetG6P210State();
  const uint32_t w = surface_w ? surface_w : s.surface_w.load(std::memory_order_relaxed);
  const uint32_t h = surface_h ? surface_h : s.surface_h.load(std::memory_order_relaxed);
  const bool bink = s.bink_active.load(std::memory_order_relaxed);
  g6p210::ComputeDisplayAspect(s.mode, w, h, bink, *dar_x, *dar_y);
}

extern "C" float R3HDAspectProjectionYScale() {
  auto& s = GetG6P210State();
  return g6p210::ComputeYScale(s.mode, s.surface_w.load(std::memory_order_relaxed),
                               s.surface_h.load(std::memory_order_relaxed),
                               s.bink_active.load(std::memory_order_relaxed));
}

extern "C" float R3HDAspectUiYScale(uint64_t vs_hash, uint64_t ps_hash) {
  if (!g6p210::ShouldScaleUiShader(vs_hash, ps_hash)) return 1.0f;
  return R3HDAspectProjectionYScale();
}
"""


VULKAN_CP_EDITS = [
    ("#include <SPIRV/GlslangToSpv.h>\n",
     "#include <SPIRV/GlslangToSpv.h>\n#include <rex/g6p210_aspect.h>\n"),
    ("  draw_util::GetHostViewportInfo(\n"
     "      regs, draw_scale, false,\n"
     "      device_properties.maxViewportDimensions[0], device_properties.maxViewportDimensions[1], true,\n"
     "      normalized_depth_control,\n"
     "      host_render_targets_used && render_target_cache_->depth_float24_convert_in_pixel_shader(),\n"
     "      host_render_targets_used, pixel_shader && pixel_shader->writes_depth(), viewport_info);\n",
     "  draw_util::GetHostViewportInfo(\n"
     "      regs, draw_scale, false,\n"
     "      device_properties.maxViewportDimensions[0], device_properties.maxViewportDimensions[1], true,\n"
     "      normalized_depth_control,\n"
     "      host_render_targets_used && render_target_cache_->depth_float24_convert_in_pixel_shader(),\n"
     "      host_render_targets_used, pixel_shader && pixel_shader->writes_depth(), viewport_info);\n"
     "  // G6-P210 (D-437): keep 2D UI quads (VS 9814110B04794E2C / PS BD552EAB9088ECFD) at 1:1 on 16:10.\n"
     "  viewport_info.ndc_scale[1] *= R3HDAspectUiYScale(\n"
     "      vertex_shader ? vertex_shader->ucode_data_hash() : 0ULL,\n"
     "      pixel_shader ? pixel_shader->ucode_data_hash() : 0ULL);\n"),
]


if __name__ == "__main__":
    install("g6p210_aspect.h")

    # 1. xboxkrnl_video.cpp: shared extern "C" state + VdSwap read-only Bink check.
    patch_once(VIDEO, [
        ("#include <rex/hook.h>\n",
         "#include <rex/hook.h>\n#include <rex/g6p210_aspect.h>\n"),
        ('extern "C" void R3HDFGRecordScene(uint32_t reasons) {\n',
         VIDEO_IMPL + '\nextern "C" void R3HDFGRecordScene(uint32_t reasons) {\n'),
        ("  // M44 (D-081): optional gameplay voice subtitles, off unless R3HD_GAMEPLAY_SUBTITLES=all.\n",
         "  // G6-P210 (D-437): read-only Bink active check (0x82B3C338) for 16:9 movie letterboxing.\n"
         "  R3HDAspectOnSwap(REX_KERNEL_MEMORY()->virtual_membase());\n"
         "  // M44 (D-081): optional gameplay voice subtitles, off unless R3HD_GAMEPLAY_SUBTITLES=all.\n"),
    ])

    # 2. ui/presenter.cpp: surface size tracking + display aspect ratio in GetGuestOutputPaintFlow.
    patch_once(PRESENTER, [
        ("#include <rex/ui/presenter.h>\n",
         "#include <rex/ui/presenter.h>\n#include <rex/g6p210_aspect.h>\n"),
        ("Presenter::GuestOutputPaintFlow Presenter::GetGuestOutputPaintFlow(\n"
         "    const GuestOutputProperties& properties, uint32_t host_rt_width, uint32_t host_rt_height,\n"
         "    uint32_t max_rt_width, uint32_t max_rt_height, const GuestOutputPaintConfig& config) const {\n"
         "  GuestOutputPaintFlow flow = {};\n",
         "Presenter::GuestOutputPaintFlow Presenter::GetGuestOutputPaintFlow(\n"
         "    const GuestOutputProperties& properties_in, uint32_t host_rt_width, uint32_t host_rt_height,\n"
         "    uint32_t max_rt_width, uint32_t max_rt_height, const GuestOutputPaintConfig& config) const {\n"
         "  GuestOutputPaintFlow flow = {};\n"
         "  GuestOutputProperties properties = properties_in;\n"
         "  // G6-P210 (D-437): apply native 16:10 display aspect ratio when active (16:9 kept for 16:9/Bink).\n"
         "  R3HDAspectApplyDisplayRatio(&properties.display_aspect_ratio_x, &properties.display_aspect_ratio_y,\n"
         "                              surface_width_in_paint_connection_, surface_height_in_paint_connection_);\n"),
        ("          surface_width_in_paint_connection_ = surface_width;\n"
         "          surface_height_in_paint_connection_ = surface_height;\n",
         "          surface_width_in_paint_connection_ = surface_width;\n"
         "          surface_height_in_paint_connection_ = surface_height;\n"
         "          R3HDAspectUpdateSurface(surface_width, surface_height);\n"),
    ])

    # 3. d3d12/command_processor.cpp: 2D UI vertical aspect counter-scale (after viewport cache lookup).
    patch_once(D3D12_CP, [
        ("#include <rex/m44_gameplay_subtitles.h>\n",
         "#include <rex/m44_gameplay_subtitles.h>\n#include <rex/g6p210_aspect.h>\n"),
        ("    previous_viewport_key_ = viewport_key;\n"
         "    previous_viewport_info_ = viewport_info;\n"
         "    viewport_cache_valid_ = true;\n"
         "  }\n",
         "    previous_viewport_key_ = viewport_key;\n"
         "    previous_viewport_info_ = viewport_info;\n"
         "    viewport_cache_valid_ = true;\n"
         "  }\n"
         "  // G6-P210 (D-437): keep 2D UI quads (VS 9814110B04794E2C / PS BD552EAB9088ECFD) at 1:1 on 16:10.\n"
         "  viewport_info.ndc_scale[1] *= R3HDAspectUiYScale(\n"
         "      vertex_shader ? vertex_shader->ucode_data_hash() : 0ULL,\n"
         "      pixel_shader ? pixel_shader->ucode_data_hash() : 0ULL);\n"),
    ])

    # 4. vulkan/command_processor.cpp: same 2D UI vertical aspect counter-scale.
    patch_once(VULKAN_CP, VULKAN_CP_EDITS)
