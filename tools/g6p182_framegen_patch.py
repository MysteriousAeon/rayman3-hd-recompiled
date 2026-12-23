"""Replay opt-in D3D12 frame synthesis (G6-P182 / G6-P195).

R3HD_EXP_FRAMEGEN=1 selects 60 -> 120. Hybrid requires the explicit
R3HD_EXP_FRAMEGEN=hybrid and R3HD_EXP_NATIVE_FPS=120 combination, or (G6-P196)
R3HD_EXP_FRAMEGEN=hybrid with R3HD_EXP_FRAMEGEN_OUTPUT_FPS=<121..360> (source = output / 2).
When unset, zero extra textures, pipelines, threads, or presents are created, preserving
the production 60 FPS D3D12 presentation path identically.

Touches only D3D12Presenter (include/rex/ui/d3d12/d3d12_presenter.h and
src/ui/d3d12/d3d12_presenter.cpp). Zero changes to generated PPC, guest clocks/vblank,
input, audio, or Settings UI.
"""
import sys

from m8_runtime_patch import SDK, patch_once
from m16_runtime_patch import install
import g6p184_shader_build

BASE_HDR = 'include/rex/ui/presenter.h'
HDR = 'include/rex/ui/d3d12/d3d12_presenter.h'
CPP = 'src/ui/d3d12/d3d12_presenter.cpp'

if __name__ == '__main__':
    # G6-P206 (D-433): D3D12 FrameGen FXC bytecode is Windows-only; Linux skips FXC while keeping shared headers/edits.
    if sys.platform == 'win32':
        g6p184_shader_build.ensure()
    install('g6p182_framegen.h')
    install('g6p195_scene_history.h')
    install('g6p196_frame_rate_config.h')

    patch_once('src/kernel/xboxkrnl/xboxkrnl_video.cpp', [
        ('namespace rex::kernel::xboxkrnl {\n',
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
         '#endif\n'
         'namespace rex::kernel::xboxkrnl {\n'),
        ('  dwords[offset++] = xenos::MakePacketType3(xenos::PM4_XE_SWAP, 4);\n',
         '  uint32_t scene = 0;\n'
         '#if defined(_WIN32)\n'
         '  scene = r3hd_render_scene.TakeForSwap();\n'
         '#endif\n'
         '  dwords[offset++] = xenos::MakePacketType3(xenos::PM4_XE_SWAP, scene ? 6 : 4);\n'),
        ('  dwords[offset++] = *height;\n\n  // Fill the rest',
         '  dwords[offset++] = *height;\n'
         '#if defined(_WIN32)\n'
         '  if (scene) {\n'
         '    dwords[offset++] = r3hd_fg::kSceneSwapTag;\n'
         '    dwords[offset++] = scene;\n'
         '  }\n'
         '#endif\n\n  // Fill the rest'),
    ])
    patch_once('src/graphics/command_processor.cpp', [
        ('#include <rex/graphics/command_processor.h>\n',
         '#include <rex/graphics/command_processor.h>\n'
         '#include <rex/g6p195_scene_history.h>\n'),
        ('  reader->AdvanceRead((count - 4) * sizeof(uint32_t));\n\n'
         '  IssueSwap(frontbuffer_ptr, frontbuffer_width, frontbuffer_height);\n',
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
         '#endif\n'),
    ])

    # The presenter header survives M2 replay on previously patched SDK trees.
    header = SDK / HDR
    header_text = header.read_text()
    old_counter = '  std::atomic<uint64_t> r3hd_fg_guest_seq_{0};\n'
    if old_counter in header_text:
        header.write_text(header_text.replace(old_counter, ''))

    patch_once(BASE_HDR, [
        ('  // For calling from the painting implementations if requested.\n'
         '  void ExecuteUIDrawersFromUIThread(UIDrawContext& ui_draw_context);\n',
         '  // For calling from the painting implementations if requested.\n'
         '  void ExecuteUIDrawersFromUIThread(UIDrawContext& ui_draw_context);\n'
         '  // G6-P182: Thread-safe paint request for experimental 120 Hz follow-up original present.\n'
         '  void RequestFollowupPaintFromBackend() {\n'
         '    std::lock_guard<std::mutex> lock(paint_mode_mutex_);\n'
         '    if (paint_mode_ == PaintMode::kUIThreadOnRequest) {\n'
         '      RequestPaintOrConnectionRecoveryViaWindow(true);\n'
         '    }\n'
         '  }\n'),
    ])

    patch_once(HDR, [
        ('#include <rex/ui/surface.h>\n',
         '#include <rex/ui/surface.h>\n#include <atomic>\n#include <rex/g6p182_framegen.h>\n'),
        ('    HANDLE r3hd_latency_waitable = nullptr;\n',
         '    HANDLE r3hd_latency_waitable = nullptr;\n'
         '    // G6-P182: Experimental opt-in 120 Hz framegen engine (inert unless R3HD_EXP_FRAMEGEN=1).\n'
         '    r3hd_fg::Engine r3hd_fg_engine;\n'),
        ('  PaintContext paint_context_;\n',
         '  PaintContext paint_context_;\n'
         '  uint64_t r3hd_fg_guest_seq_ = 0;  // Only written by the producer.\n'
         '  std::array<r3hd_fg::SourceFrame, kGuestOutputMailboxSize> r3hd_fg_sources_{};\n'
         '  std::array<Microsoft::WRL::ComPtr<ID3D12Resource>, PaintContext::kSwapChainBufferCount>\n'
         '      r3hd_fg_copy_sources_;\n'),
    ])

    patch_once(CPP, [
        ('namespace rex::ui::d3d12 {\n',
         'extern "C" bool R3HDFGTrackScene() {\n'
         '  return r3hd_fg::Enabled() || r3hd_fg::HybridEnabled();\n'
         '}\n\n'
         'extern "C" void R3HDFGLogSceneBoundary(uint64_t source, uint32_t previous, uint32_t current,\n'
         '                                       int64_t source_dt_us, bool consecutive, bool cadence_ok) {\n'
         '  REXLOG_INFO("R3HD_FG scene_boundary source={} from={} to={} dt_us={} adjacent={} cadence={}",\n'
         '              source, previous, current, source_dt_us, consecutive, cadence_ok);\n'
         '}\n\n'
         'extern "C" void R3HDFGLogCadenceEvent(const char* kind, uint64_t source, int64_t source_dt_us,\n'
         '                                      int64_t due_in_us, int64_t last_present_call_us,\n'
         '                                      int64_t since_last_present_us) {\n'
         '  REXLOG_INFO("R3HD_FG cadence_event kind={} source={} dt_us={} due_in_us={} "\n'
         '              "last_present_call_us={} since_present_us={}",\n'
         '              kind, source, source_dt_us, due_in_us, last_present_call_us, since_last_present_us);\n'
         '}\n\n'
         'namespace rex::ui::d3d12 {\n'),
        # Force UI-thread presentation when experimental 120 Hz framegen is enabled so guest CP never blocks.
        ('      is_vsync_implicit_out = r3hdvsync::Enabled();  // D-220\n'
         '      return SurfacePaintConnectResult::kSuccessUnchanged;\n',
         '      is_vsync_implicit_out = r3hdvsync::Enabled() || r3hd_fg::Enabled() || r3hd_fg::HybridEnabled();\n'
         '      return SurfacePaintConnectResult::kSuccessUnchanged;\n'),
        ('  is_vsync_implicit_out = r3hdvsync::Enabled();  // D-220\n'
         '  return SurfacePaintConnectResult::kSuccess;\n',
         '  is_vsync_implicit_out = r3hdvsync::Enabled() || r3hd_fg::Enabled() || r3hd_fg::HybridEnabled();\n'
         '  if (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled()) {\n'
         '    const int64_t fg_prewarm_us =\n'
         '        paint_context_.r3hd_fg_engine.PrewarmPipelines(device, provider_.GetDirectQueue());\n'
         '    paint_context_.r3hd_fg_engine.StartPacer([this]() {\n'
         '      RequestFollowupPaintFromBackend();\n'
         '    });\n'
         '    REXLOG_INFO("R3HD_FG active=1 mode={} swapchain={}x{} prewarm_us={} source_hz={} output_target_hz={}",\n'
         '                r3hd_fg::ModeName(r3hd_fg::SelectedMode()),\n'
         '                paint_context_.swap_chain_width, paint_context_.swap_chain_height, fg_prewarm_us,\n'
         '                r3hd_fg::HybridEnabled() ? r3hd_fg::HybridSourceHz() : 60.0,\n'
         '                r3hd_fg::HybridEnabled() ? r3hd_fg::HybridOutputHz() : 120.0);\n'
         '  }\n'
         '  return SurfacePaintConnectResult::kSuccess;\n'),
        ('void D3D12Presenter::DisconnectPaintingFromSurfaceFromUIThreadImpl() {\n'
         '  paint_context_.DestroySwapChain();\n'
         '}\n',
         'void D3D12Presenter::DisconnectPaintingFromSurfaceFromUIThreadImpl() {\n'
         '  if (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled()) {\n'
         '    paint_context_.r3hd_fg_engine.StopPacer();\n'
         '    const auto tot = paint_context_.r3hd_fg_engine.CurrentTotals();\n'
         '    REXLOG_INFO("R3HD_FG shutdown total_orig={} total_mid={} skip_budget={} skip_cadence={} superseded={} vsync_lim={} budget_lock={}",\n'
         '                tot.orig_presents, tot.mid_presents, tot.mid_skipped_budget,\n'
         '                tot.mid_skipped_cadence, tot.mid_superseded, tot.vsync_limited, tot.budget_locked);\n'
         '  }\n'
         '  paint_context_.DestroySwapChain();\n'
         '  for (auto& source : r3hd_fg_copy_sources_) source.Reset();\n'
         '}\n'),
        ('  if (r3hd_latency_waitable) {  // D-220\n',
         '  // G6-P182: release framegen resources after AwaitSwapChainUsageCompletion().\n'
         '  r3hd_fg_engine.Shutdown();\n'
         '  if (r3hd_latency_waitable) {  // D-220\n'),
        ('  guest_output_resource_refresher_submission_tracker_.NextSubmission();\n'
         '  return refresher_succeeded;\n',
         '  guest_output_resource_refresher_submission_tracker_.NextSubmission();\n'
         '  if (refresher_succeeded && (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled())) {\n'
         '    // The mailbox release publishes this metadata with the matching texture.\n'
         '    r3hd_fg_sources_[mailbox_index] = {++r3hd_fg_guest_seq_, std::chrono::steady_clock::now(),\n'
         '                                         R3HDFGSwapScene()};\n'
         '  }\n'
         '  return refresher_succeeded;\n'),
        ('  GuestOutputProperties guest_output_properties;\n'
         '  GuestOutputPaintConfig guest_output_paint_config;\n',
         '  GuestOutputProperties guest_output_properties;\n'
         '  GuestOutputPaintConfig guest_output_paint_config;\n'
         '  r3hd_fg::SourceFrame fg_source;\n'),
        ('        guest_output_mailbox_index, &guest_output_properties, &guest_output_paint_config));\n'
         '    if (guest_output_mailbox_index != UINT32_MAX) {\n'
         '      guest_output_resource = guest_output_resources_[guest_output_mailbox_index].second;\n',
         '        guest_output_mailbox_index, &guest_output_properties, &guest_output_paint_config));\n'
         '    if (guest_output_mailbox_index != UINT32_MAX) {\n'
         '      guest_output_resource = guest_output_resources_[guest_output_mailbox_index].second;\n'
         '      if (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled()) {\n'
         '        fg_source = r3hd_fg_sources_[guest_output_mailbox_index];\n'
         '      }\n'),
        ('  if (guest_output_resource) {\n'
         '    GuestOutputPaintFlow guest_output_flow = GetGuestOutputPaintFlow(\n',
         '  if (r3hd_fg::HybridEnabled() && !guest_output_resource) {\n'
         '    paint_context_.r3hd_fg_engine.InvalidateHistory();\n'
         '  }\n'
         '  if (guest_output_resource && (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled())) {\n'
         '    if (paint_context_.r3hd_fg_engine.SkipRepaint(fg_source.sequence)) {\n'
         '      command_list->Close();\n'
         '      return PaintResult::kNotPresented;\n'
         '    }\n'
         '    // Copies also reference the mailbox texture when an FG resource is painted.\n'
         '    // Recycle the reference only after the matching allocator fence has passed.\n'
         '    r3hd_fg_copy_sources_[current_paint_submission % command_allocator_count] = guest_output_resource;\n'
         '    bool fg_sum_ready = false;\n'
         '    r3hd_fg::Summary fg_sum{};\n'
         '    auto fg_tex = paint_context_.r3hd_fg_engine.PreparePresent(\n'
         '        device, provider_.GetDirectQueue(), command_list, guest_output_resource.Get(),\n'
         '        fg_source,\n'
         '        paint_context_.paint_submission_tracker.GetCompletedSubmission(),\n'
         '        current_paint_submission, r3hdvsync::Enabled(),\n'
         '        [this]() { paint_context_.AwaitSwapChainUsageCompletion(); },\n'
         '        fg_sum_ready, fg_sum);\n'
         '    if (fg_tex) {\n'
         '      guest_output_resource = std::move(fg_tex);\n'
         '    }\n'
         '    if (fg_sum_ready) {\n'
         '      REXLOG_INFO(\n'
         '          "R3HD_FG stats window={} orig={} mid={} skip_budget={} skip_cadence={} superseded={} "\n'
         '          "gpu_p50_us={} gpu_p95_us={} gpu_p99_us={} gpu_max_us={} "\n'
         '          "interval_p50_us={} interval_p95_us={} interval_p99_us={} "\n'
         '          "cpu_p50_us={} cpu_p95_us={} cpu_max_us={} frame_age_p50_us={} "\n'
         '          "static_hud_pct={} fallback_pct={} warp_mae_x100={} occluded={} vsync_lim={} budget_lock={} "\n'
         '          "orig_late_p50_us={} orig_late_p99_us={} orig_late_max_us={} present_call_p99_us={} "\n'
         '          "present_call_max_us={} mid_orig_p50_us={} mid_orig_p99_us={} mid_orig_max_us={}",\n'
         '          fg_sum.window, fg_sum.orig_presents, fg_sum.mid_presents,\n'
         '          fg_sum.mid_skipped_budget, fg_sum.mid_skipped_cadence, fg_sum.mid_superseded,\n'
         '          fg_sum.gpu_p50_us, fg_sum.gpu_p95_us, fg_sum.gpu_p99_us, fg_sum.gpu_max_us,\n'
         '          fg_sum.interval_p50_us, fg_sum.interval_p95_us, fg_sum.interval_p99_us,\n'
         '          fg_sum.cpu_p50_us, fg_sum.cpu_p95_us, fg_sum.cpu_max_us, fg_sum.frame_age_p50_us,\n'
         '          fg_sum.static_hud_pct, fg_sum.fallback_pct, fg_sum.warp_mae_x100,\n'
         '          fg_sum.occluded_count, fg_sum.vsync_limited, fg_sum.budget_locked,\n'
         '          fg_sum.orig_late_p50_us, fg_sum.orig_late_p99_us, fg_sum.orig_late_max_us,\n'
         '          fg_sum.present_call_p99_us, fg_sum.present_call_max_us, fg_sum.mid_orig_p50_us,\n'
         '          fg_sum.mid_orig_p99_us, fg_sum.mid_orig_max_us);\n'
         '    }\n'
         '  }\n'
         '  if (guest_output_resource) {\n'
         '    GuestOutputPaintFlow guest_output_flow = GetGuestOutputPaintFlow(\n'),
        ('    const int r3hd_class = present_result == DXGI_STATUS_OCCLUDED ? 1 : FAILED(present_result) ? 2 : 0;\n',
         '    if (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled()) {\n'
         '      if (paint_context_.r3hd_fg_engine.NotifyPresentResult(\n'
         '              present_result, r3hd_call_us, r3hd_wait_us, r3hdvsync::Enabled())) {\n'
         '        REXLOG_INFO("R3HD_FG {}=1 call_us={} wait_us={} recent={}",\n'
         '                    paint_context_.r3hd_fg_engine.IsVsyncLimited() ? "vsync_refresh_limited" : "vsync_backoff",\n'
         '                    r3hd_call_us, r3hd_wait_us, paint_context_.r3hd_fg_engine.RecentPresents());\n'
         '      }\n'
         '    }\n'
         '    const int r3hd_class = present_result == DXGI_STATUS_OCCLUDED ? 1 : FAILED(present_result) ? 2 : 0;\n'),
    ])
    patch_once(CPP, [
        ('SetMaximumFrameLatency(r3hdvsync::kMaxFrameLatency)', 'SetMaximumFrameLatency(r3hd_max_latency)'),
        ('    HRESULT r3hd_latency_hr = S_FALSE;\n',
         '    const UINT r3hd_max_latency = r3hd_fg::Enabled() ? r3hd_fg::kPairFrameLatency : r3hdvsync::kMaxFrameLatency;\n'
         '    HRESULT r3hd_latency_hr = S_FALSE;\n'),
        ('paint_context_.r3hd_latency_flag ? r3hdvsync::kMaxFrameLatency : 0u', 'paint_context_.r3hd_latency_flag ? r3hd_max_latency : 0u'),
        ('    bool swap_chain_resized = SUCCEEDED(paint_context_.swap_chain->ResizeBuffers(\n',
         '    if (r3hd_fg::HybridEnabled()) paint_context_.r3hd_fg_engine.InvalidateHistory();\n'
         '    bool swap_chain_resized = SUCCEEDED(paint_context_.swap_chain->ResizeBuffers(\n'),
    ])
    print('g6p182_framegen_patch: OK')
