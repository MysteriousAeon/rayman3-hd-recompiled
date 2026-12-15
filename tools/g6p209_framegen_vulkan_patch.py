"""G6-P209: Optional Vulkan image-based Frame Generation (60->120 and hybrid 2x).

Replays after g6p208_vulkan_scale32_patch.py at the same pinned ReXGlue SDK.
Inert unless R3HD_EXP_FRAMEGEN=1 or R3HD_EXP_FRAMEGEN=hybrid (with
R3HD_EXP_NATIVE_FPS=120 or R3HD_EXP_FRAMEGEN_OUTPUT_FPS=121..360) is set.
Disabled under R3HD_NONINTRUSIVE=1 unless R3HD_EXP_FRAMEGEN_HIDDEN_TEST=1.

Steps:
  1. Re-install cross-platform g6p195_scene_history.h and install g6p209_framegen_vulkan.h.
  2. Compile/verify the 5 MIT-licensed GLSL 450 -> SPIR-V compute shaders into
     include/rex/g6p209_framegen_vulkan_shaders.h via g6p209_framegen_vulkan_shader_build.py.
  3. Open #if defined(_WIN32) scene-history guards in xboxkrnl_video.cpp and
     src/graphics/command_processor.cpp so Linux Vulkan shares the same scene-cut timeline.
  4. Wire r3hd_fg_vk::VulkanEngine into include/rex/ui/vulkan/presenter.h and
     src/ui/vulkan/vulkan_presenter.cpp.
"""
from __future__ import annotations

from m8_runtime_patch import SDK, patch_once
from m16_runtime_patch import install
import g6p209_framegen_vulkan_shader_build as fg_shaders

TAG = 'G6-P209'

VULKAN_PRESENTER_HDR = 'include/rex/ui/vulkan/presenter.h'
VULKAN_PRESENTER_CPP = 'src/ui/vulkan/vulkan_presenter.cpp'


def replace_if_present(rel: str, pairs: list[tuple[str, str]]) -> None:
    p = SDK / rel
    raw = p.read_bytes()
    eol = '\r\n' if b'\r\n' in raw else '\n'
    text = raw.decode('utf-8').replace('\r\n', '\n')
    changed = False
    for before, after in pairs:
        if before in text:
            text = text.replace(before, after, 1)
            changed = True
        else:
            assert after in text, (rel, before[:60])
    if changed:
        p.write_bytes(text.replace('\n', eol).encode('utf-8'))
        print(f'patched {rel}')


def main() -> int:
    install('g6p195_scene_history.h')
    install('g6p209_framegen_vulkan.h')
    changed, meta = fg_shaders.ensure()
    if changed:
        print('installed g6p209_framegen_vulkan_shaders.h', len(meta), 'shaders')

    # Open #if defined(_WIN32) guards on the cross-platform scene history plumbing.
    replace_if_present('src/kernel/xboxkrnl/xboxkrnl_video.cpp', [
        (
            '#if defined(_WIN32)\n'
            '#include <rex/g6p195_scene_history.h>\n'
            'namespace {\n'
            'thread_local r3hd_fg::RenderSceneHistory r3hd_render_scene;\n'
            'thread_local uint32_t r3hd_swap_scene = 0;\n'
            '}\n'
            'extern "C" void R3HDFGRecordScene(uint32_t reasons) {\n'
            '  r3hd_render_scene.Record(reasons);\n'
            '  if (reasons) REXLOG_INFO("R3HD_FG render_scene_break reasons={}", reasons);\n'
            '}\n'
            'extern "C" void R3HDFGSetSwapScene(uint32_t scene) { r3hd_swap_scene = scene; }\n'
            'extern "C" uint32_t R3HDFGSwapScene() { return r3hd_swap_scene; }\n'
            '#endif\n',
            '#include <rex/g6p195_scene_history.h>\n'
            'namespace {\n'
            'thread_local r3hd_fg::RenderSceneHistory r3hd_render_scene;\n'
            'thread_local uint32_t r3hd_swap_scene = 0;\n'
            '}\n'
            'extern "C" void R3HDFGRecordScene(uint32_t reasons) {\n'
            '  r3hd_render_scene.Record(reasons);\n'
            '  if (reasons) REXLOG_INFO("R3HD_FG render_scene_break reasons={}", reasons);\n'
            '}\n'
            'extern "C" void R3HDFGSetSwapScene(uint32_t scene) { r3hd_swap_scene = scene; }\n'
            'extern "C" uint32_t R3HDFGSwapScene() { return r3hd_swap_scene; }\n',
        ),
        (
            '  uint32_t scene = 0;\n'
            '#if defined(_WIN32)\n'
            '  scene = r3hd_render_scene.TakeForSwap();\n'
            '#endif\n',
            '  uint32_t scene = r3hd_render_scene.TakeForSwap();\n',
        ),
        (
            '  dwords[offset++] = *height;\n'
            '#if defined(_WIN32)\n'
            '  if (scene) {\n'
            '    dwords[offset++] = r3hd_fg::kSceneSwapTag;\n'
            '    dwords[offset++] = scene;\n'
            '  }\n'
            '#endif\n',
            '  dwords[offset++] = *height;\n'
            '  if (scene) {\n'
            '    dwords[offset++] = r3hd_fg::kSceneSwapTag;\n'
            '    dwords[offset++] = scene;\n'
            '  }\n',
        ),
    ])

    replace_if_present('src/graphics/command_processor.cpp', [
        (
            '#if defined(_WIN32)\n'
            '  uint32_t scene = 0;\n'
            '  if (count == 6) {\n'
            '    const uint32_t tag = reader->ReadAndSwap<uint32_t>();\n'
            '    const uint32_t marker = reader->ReadAndSwap<uint32_t>();\n'
            '    if (tag == r3hd_fg::kSceneSwapTag) scene = marker;\n'
            '    count -= 2;\n'
            '  }\n'
            '  if (scene) R3HDFGSetSwapScene(scene);\n'
            '#endif\n'
            '  reader->AdvanceRead((count - 4) * sizeof(uint32_t));\n\n'
            '  IssueSwap(frontbuffer_ptr, frontbuffer_width, frontbuffer_height);\n'
            '#if defined(_WIN32)\n'
            '  if (scene) R3HDFGSetSwapScene(0);\n'
            '#endif\n',
            '  uint32_t scene = 0;\n'
            '  if (count == 6) {\n'
            '    const uint32_t tag = reader->ReadAndSwap<uint32_t>();\n'
            '    const uint32_t marker = reader->ReadAndSwap<uint32_t>();\n'
            '    if (tag == r3hd_fg::kSceneSwapTag) scene = marker;\n'
            '    count -= 2;\n'
            '  }\n'
            '  if (scene) R3HDFGSetSwapScene(scene);\n'
            '  reader->AdvanceRead((count - 4) * sizeof(uint32_t));\n\n'
            '  IssueSwap(frontbuffer_ptr, frontbuffer_width, frontbuffer_height);\n'
            '  if (scene) R3HDFGSetSwapScene(0);\n',
        ),
    ])

    patch_once(VULKAN_PRESENTER_HDR, [
        (
            '#include <rex/ui/vulkan/ui_samplers.h>\n',
            '#include <rex/ui/vulkan/ui_samplers.h>\n'
            '#include <rex/g6p209_framegen_vulkan.h>  // G6-P209\n',
        ),
        (
            '  PaintContext paint_context_;\n',
            '  PaintContext paint_context_;\n'
            '  // G6-P209: Optional Vulkan image-based Frame Generation (inert unless R3HD_EXP_FRAMEGEN is set).\n'
            '  r3hd_fg_vk::VulkanEngine r3hd_fg_engine_;\n'
            '  uint64_t r3hd_fg_guest_seq_ = 0;\n'
            '  std::array<r3hd_fg_vk::SourceFrame, kGuestOutputMailboxSize> r3hd_fg_sources_{};\n',
        ),
    ])

    patch_once(VULKAN_PRESENTER_CPP, [
        (
            'namespace rex {\nnamespace ui {\nnamespace vulkan {\n',
            '#if !defined(_WIN32)\n'
            'extern "C" bool R3HDFGTrackScene() {\n'
            '  return r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled();\n'
            '}\n'
            'extern "C" void R3HDFGLogSceneBoundary(uint64_t source, uint32_t previous, uint32_t current,\n'
            '                                       int64_t source_dt_us, bool consecutive, bool cadence_ok) {\n'
            '  REXLOG_INFO("R3HD_FG scene_boundary source={} from={} to={} dt_us={} adjacent={} cadence={}",\n'
            '              source, previous, current, source_dt_us, consecutive, cadence_ok);\n'
            '}\n'
            'extern "C" void R3HDFGLogCadenceEvent(const char* kind, uint64_t source, int64_t source_dt_us,\n'
            '                                      int64_t due_in_us, int64_t last_present_call_us,\n'
            '                                      int64_t since_last_present_us) {\n'
            '  REXLOG_INFO("R3HD_FG cadence_event kind={} source={} dt_us={} due_in_us={} "\n'
            '              "last_present_call_us={} since_present_us={}",\n'
            '              kind, source, source_dt_us, due_in_us, last_present_call_us, since_last_present_us);\n'
            '}\n'
            '#endif\n\n'
            'namespace rex {\nnamespace ui {\nnamespace vulkan {\n',
        ),
        (
            '  is_vsync_implicit_out = paint_context_.swapchain_is_fifo;\n'
            '  return SurfacePaintConnectResult::kSuccess;\n',
            '  const bool fg_on = r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled();\n'
            '  is_vsync_implicit_out = paint_context_.swapchain_is_fifo || fg_on;\n'
            '  if (fg_on) {\n'
            '    const int64_t fg_prewarm_us = r3hd_fg_engine_.PrewarmPipelines(\n'
            '        vulkan_device_, guest_output_paint_image_descriptor_set_layout_);\n'
            '    r3hd_fg_engine_.StartPacer([this]() { RequestFollowupPaintFromBackend(); });\n'
            '    REXLOG_INFO("R3HD_FG active=1 backend=vulkan mode={} swapchain={}x{} prewarm_us={} "\n'
            '                "source_hz={} output_target_hz={} vsync_fifo={}",\n'
            '                r3hd_fg_vk::ModeName(r3hd_fg_vk::SelectedMode()),\n'
            '                paint_context_.swapchain_extent.width, paint_context_.swapchain_extent.height,\n'
            '                fg_prewarm_us,\n'
            '                r3hd_fg_vk::HybridEnabled() ? r3hd_fg_vk::HybridSourceHz() : 60.0,\n'
            '                r3hd_fg_vk::HybridEnabled() ? r3hd_fg_vk::HybridOutputHz() : 120.0,\n'
            '                paint_context_.swapchain_is_fifo ? 1 : 0);\n'
            '  }\n'
            '  return SurfacePaintConnectResult::kSuccess;\n',
        ),
        (
            'void VulkanPresenter::DisconnectPaintingFromSurfaceFromUIThreadImpl() {\n'
            '  paint_context_.DestroySwapchainAndVulkanSurface();\n'
            '}\n',
            'void VulkanPresenter::DisconnectPaintingFromSurfaceFromUIThreadImpl() {\n'
            '  if (r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled()) {\n'
            '    const auto totals = r3hd_fg_engine_.CurrentTotals();\n'
            '    REXLOG_INFO("R3HD_FG shutdown backend=vulkan orig={} mid={} skip_budget={} "\n'
            '                "skip_cadence={} superseded={} vsync_lim={} budget_lock={}",\n'
            '                totals.orig_presents, totals.mid_presents, totals.mid_skipped_budget,\n'
            '                totals.mid_skipped_cadence, totals.mid_superseded, totals.vsync_limited,\n'
            '                totals.budget_locked);\n'
            '    r3hd_fg_engine_.StopPacer();\n'
            '  }\n'
            '  paint_context_.DestroySwapchainAndVulkanSurface();\n'
            '  r3hd_fg_engine_.Shutdown();\n'
            '}\n',
        ),
        (
            '  if (refresher_succeeded) {\n'
            '    image_instance.ever_successfully_refreshed = true;\n'
            '  }\n',
            '  if (refresher_succeeded) {\n'
            '    image_instance.ever_successfully_refreshed = true;\n'
            '    r3hd_fg_sources_[mailbox_index] = {\n'
            '        ++r3hd_fg_guest_seq_, std::chrono::steady_clock::now(), R3HDFGSwapScene()};\n'
            '  }\n',
        ),
        (
            '  GuestOutputProperties guest_output_properties;\n'
            '  GuestOutputPaintConfig guest_output_paint_config;\n'
            '  std::shared_ptr<GuestOutputImage> guest_output_image;\n'
            '  {\n'
            '    uint32_t guest_output_mailbox_index;\n'
            '    std::unique_lock<std::mutex> guest_output_consumer_lock(ConsumeGuestOutput(\n'
            '        guest_output_mailbox_index, &guest_output_properties, &guest_output_paint_config));\n'
            '    if (guest_output_mailbox_index != UINT32_MAX) {\n'
            '      assert_true(guest_output_images_[guest_output_mailbox_index].ever_successfully_refreshed);\n'
            '      guest_output_image = guest_output_images_[guest_output_mailbox_index].image;\n'
            '    }\n',
            '  GuestOutputProperties guest_output_properties;\n'
            '  GuestOutputPaintConfig guest_output_paint_config;\n'
            '  std::shared_ptr<GuestOutputImage> guest_output_image;\n'
            '  r3hd_fg_vk::SourceFrame fg_source{};\n'
            '  {\n'
            '    uint32_t guest_output_mailbox_index;\n'
            '    std::unique_lock<std::mutex> guest_output_consumer_lock(ConsumeGuestOutput(\n'
            '        guest_output_mailbox_index, &guest_output_properties, &guest_output_paint_config));\n'
            '    if (guest_output_mailbox_index != UINT32_MAX) {\n'
            '      assert_true(guest_output_images_[guest_output_mailbox_index].ever_successfully_refreshed);\n'
            '      guest_output_image = guest_output_images_[guest_output_mailbox_index].image;\n'
            '      fg_source = r3hd_fg_sources_[guest_output_mailbox_index];\n'
            '    }\n',
        ),
        (
            '      if (guest_output_flow.effect_count) {\n'
            '        // Actually draw the guest output.\n',
            '      VkDescriptorSet fg_override_set = VK_NULL_HANDLE;\n'
            '      if (guest_output_flow.effect_count &&\n'
            '          (r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled())) {\n'
            '        bool fg_summary_ready = false;\n'
            '        r3hd_fg_vk::Summary fg_summary{};\n'
            '        const uint64_t fg_completed_sub =\n'
            '            paint_context_.submission_tracker.UpdateAndGetCompletedSubmission();\n'
            '        fg_override_set = r3hd_fg_engine_.OnPaint(\n'
            '            draw_command_buffer, guest_output_image->image(),\n'
            '            guest_output_image->extent().width, guest_output_image->extent().height,\n'
            '            fg_source, current_paint_submission_index, fg_completed_sub,\n'
            '            paint_context_.swapchain_is_fifo,\n'
            '            [this]() { paint_context_.submission_tracker.AwaitAllSubmissionsCompletion(); },\n'
            '            fg_summary_ready, fg_summary);\n'
            '        if (fg_summary_ready) {\n'
            '          REXLOG_INFO(\n'
            '              "R3HD_FG summary backend=vulkan window={} orig={} mid={} skip_budget={} "\n'
            '              "skip_cadence={} superseded={} gpu_p50_us={} gpu_p95_us={} gpu_max_us={} "\n'
            '              "int_p50_us={} int_p95_us={} cpu_p50_us={} hud_pct={} fb_pct={} "\n'
            '              "mae_x100={} vsync_lim={} budget_lock={}",\n'
            '              fg_summary.window, fg_summary.orig_presents, fg_summary.mid_presents,\n'
            '              fg_summary.mid_skipped_budget, fg_summary.mid_skipped_cadence,\n'
            '              fg_summary.mid_superseded, fg_summary.gpu_p50_us, fg_summary.gpu_p95_us,\n'
            '              fg_summary.gpu_max_us, fg_summary.interval_p50_us, fg_summary.interval_p95_us,\n'
            '              fg_summary.cpu_p50_us, fg_summary.static_hud_pct, fg_summary.fallback_pct,\n'
            '              fg_summary.warp_mae_x100, fg_summary.vsync_limited, fg_summary.budget_locked);\n'
            '        }\n'
            '      }\n'
            '      if (guest_output_flow.effect_count) {\n'
            '        // Actually draw the guest output.\n',
        ),
        (
            '          dfn.vkCmdBindDescriptorSets(\n'
            '              draw_command_buffer, VK_PIPELINE_BIND_POINT_GRAPHICS,\n'
            '              guest_output_paint_pipeline_layout, 0, 1,\n'
            '              &paint_context_.guest_output_descriptor_sets[effect_src_descriptor_set], 0, nullptr);\n',
            '          VkDescriptorSet src_desc_set =\n'
            '              (i == 0 && fg_override_set != VK_NULL_HANDLE)\n'
            '                  ? fg_override_set\n'
            '                  : paint_context_.guest_output_descriptor_sets[effect_src_descriptor_set];\n'
            '          dfn.vkCmdBindDescriptorSets(\n'
            '              draw_command_buffer, VK_PIPELINE_BIND_POINT_GRAPHICS,\n'
            '              guest_output_paint_pipeline_layout, 0, 1, &src_desc_set, 0, nullptr);\n',
        ),
        (
            '  // G6-P206 (D-433): Present-boundary deadline pacer for capped native high-FPS (inert at 60 Hz / FIFO / Unlimited).\n'
            '  r3hd_native120::PaceBeforePresent(paint_context_.swapchain_is_fifo ? 1 : 0);\n',
            '  // G6-P206 (D-433): Present-boundary deadline pacer for capped native high-FPS (inert at 60 Hz / FIFO / Unlimited / FrameGen).\n'
            '  if (!r3hd_fg_vk::Enabled() && !r3hd_fg_vk::HybridEnabled()) {\n'
            '    r3hd_native120::PaceBeforePresent(paint_context_.swapchain_is_fifo ? 1 : 0);\n'
            '  }\n',
        ),
        (
            '  switch (present_result) {\n'
            '    case VK_SUCCESS:\n'
            '      return PaintResult::kPresented;\n',
            '  if ((present_result == VK_SUCCESS || present_result == VK_SUBOPTIMAL_KHR) &&\n'
            '      (r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled())) {\n'
            '    r3hd_fg_engine_.NotePresentDone(paint_context_.swapchain_is_fifo);\n'
            '  }\n'
            '  switch (present_result) {\n'
            '    case VK_SUCCESS:\n'
            '      return PaintResult::kPresented;\n',
        ),
    ])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
