"""Replay last in the patch chain: experimental opt-in 120 Hz D3D12 frame synthesis (G6-P182).

Strictly inert unless R3HD_EXP_FRAMEGEN=1 is set in the process environment.
When unset, zero extra textures, pipelines, threads, or presents are created, preserving
the production 60 FPS D3D12 presentation path identically.

Touches only D3D12Presenter (include/rex/ui/d3d12/d3d12_presenter.h and
src/ui/d3d12/d3d12_presenter.cpp). Zero changes to generated PPC, guest clocks/vblank,
input, audio, or Settings UI.
"""
from m8_runtime_patch import patch_once
from m16_runtime_patch import install
import g6p184_shader_build

BASE_HDR = 'include/rex/ui/presenter.h'
HDR = 'include/rex/ui/d3d12/d3d12_presenter.h'
CPP = 'src/ui/d3d12/d3d12_presenter.cpp'

if __name__ == '__main__':
    g6p184_shader_build.ensure()
    install('g6p182_framegen.h')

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
         '  std::atomic<uint64_t> r3hd_fg_guest_seq_{0};\n'),
    ])

    patch_once(CPP, [
        # Force UI-thread presentation when experimental 120 Hz framegen is enabled so guest CP never blocks.
        ('      is_vsync_implicit_out = r3hdvsync::Enabled();  // D-220\n'
         '      return SurfacePaintConnectResult::kSuccessUnchanged;\n',
         '      is_vsync_implicit_out = r3hdvsync::Enabled() || r3hd_fg::Enabled();  // D-220 / G6-P182\n'
         '      return SurfacePaintConnectResult::kSuccessUnchanged;\n'),
        ('  is_vsync_implicit_out = r3hdvsync::Enabled();  // D-220\n'
         '  return SurfacePaintConnectResult::kSuccess;\n',
         '  is_vsync_implicit_out = r3hdvsync::Enabled() || r3hd_fg::Enabled();  // D-220 / G6-P182\n'
         '  if (r3hd_fg::Enabled()) {\n'
         '    const int64_t fg_prewarm_us =\n'
         '        paint_context_.r3hd_fg_engine.PrewarmPipelines(device, provider_.GetDirectQueue());\n'
         '    paint_context_.r3hd_fg_engine.StartPacer([this]() {\n'
         '      RequestFollowupPaintFromBackend();\n'
         '    });\n'
         '    REXLOG_INFO("R3HD_FG active=1 mode={} swapchain={}x{} prewarm_us={}",\n'
         '                r3hd_fg::ModeName(r3hd_fg::SelectedMode()),\n'
         '                paint_context_.swap_chain_width, paint_context_.swap_chain_height,\n'
         '                fg_prewarm_us);\n'
         '  }\n'
         '  return SurfacePaintConnectResult::kSuccess;\n'),
        ('void D3D12Presenter::DisconnectPaintingFromSurfaceFromUIThreadImpl() {\n'
         '  paint_context_.DestroySwapChain();\n'
         '}\n',
         'void D3D12Presenter::DisconnectPaintingFromSurfaceFromUIThreadImpl() {\n'
         '  if (r3hd_fg::Enabled()) {\n'
         '    paint_context_.r3hd_fg_engine.StopPacer();\n'
         '    const auto tot = paint_context_.r3hd_fg_engine.CurrentTotals();\n'
         '    REXLOG_INFO("R3HD_FG shutdown total_orig={} total_mid={} skip_budget={} skip_cadence={} superseded={} vsync_lim={} budget_lock={}",\n'
         '                tot.orig_presents, tot.mid_presents, tot.mid_skipped_budget,\n'
         '                tot.mid_skipped_cadence, tot.mid_superseded, tot.vsync_limited, tot.budget_locked);\n'
         '  }\n'
         '  paint_context_.DestroySwapChain();\n'
         '}\n'),
        ('  if (r3hd_latency_waitable) {  // D-220\n',
         '  // G6-P182: release framegen resources after AwaitSwapChainUsageCompletion().\n'
         '  r3hd_fg_engine.Shutdown();\n'
         '  if (r3hd_latency_waitable) {  // D-220\n'),
        ('  guest_output_resource_refresher_submission_tracker_.NextSubmission();\n'
         '  return refresher_succeeded;\n',
         '  guest_output_resource_refresher_submission_tracker_.NextSubmission();\n'
         '  if (refresher_succeeded && r3hd_fg::Enabled()) {\n'
         '    r3hd_fg_guest_seq_.fetch_add(1, std::memory_order_release);\n'
         '  }\n'
         '  return refresher_succeeded;\n'),
        ('  if (guest_output_resource) {\n'
         '    GuestOutputPaintFlow guest_output_flow = GetGuestOutputPaintFlow(\n',
         '  if (guest_output_resource && r3hd_fg::Enabled()) {\n'
         '    bool fg_sum_ready = false;\n'
         '    r3hd_fg::Summary fg_sum{};\n'
         '    auto fg_tex = paint_context_.r3hd_fg_engine.PreparePresent(\n'
         '        device, provider_.GetDirectQueue(), command_list, guest_output_resource.Get(),\n'
         '        r3hd_fg_guest_seq_.load(std::memory_order_acquire),\n'
         '        paint_context_.paint_submission_tracker.GetCompletedSubmission(),\n'
         '        current_paint_submission, execute_ui_drawers,\n'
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
         '          "static_hud_pct={} fallback_pct={} warp_mae_x100={} occluded={} vsync_lim={} budget_lock={}",\n'
         '          fg_sum.window, fg_sum.orig_presents, fg_sum.mid_presents,\n'
         '          fg_sum.mid_skipped_budget, fg_sum.mid_skipped_cadence, fg_sum.mid_superseded,\n'
         '          fg_sum.gpu_p50_us, fg_sum.gpu_p95_us, fg_sum.gpu_p99_us, fg_sum.gpu_max_us,\n'
         '          fg_sum.interval_p50_us, fg_sum.interval_p95_us, fg_sum.interval_p99_us,\n'
         '          fg_sum.cpu_p50_us, fg_sum.cpu_p95_us, fg_sum.cpu_max_us, fg_sum.frame_age_p50_us,\n'
         '          fg_sum.static_hud_pct, fg_sum.fallback_pct, fg_sum.warp_mae_x100,\n'
         '          fg_sum.occluded_count, fg_sum.vsync_limited, fg_sum.budget_locked);\n'
         '    }\n'
         '  }\n'
         '  if (guest_output_resource) {\n'
         '    GuestOutputPaintFlow guest_output_flow = GetGuestOutputPaintFlow(\n'),
        ('    const int r3hd_class = present_result == DXGI_STATUS_OCCLUDED ? 1 : FAILED(present_result) ? 2 : 0;\n',
         '    if (r3hd_fg::Enabled()) {\n'
         '      if (paint_context_.r3hd_fg_engine.NotifyPresentResult(\n'
         '              present_result, r3hd_call_us, r3hd_wait_us, r3hdvsync::Enabled())) {\n'
         '        REXLOG_INFO("R3HD_FG vsync_refresh_limited=1 call_us={} wait_us={}", r3hd_call_us, r3hd_wait_us);\n'
         '      }\n'
         '    }\n'
         '    const int r3hd_class = present_result == DXGI_STATUS_OCCLUDED ? 1 : FAILED(present_result) ? 2 : 0;\n'),
    ])
    print('g6p182_framegen_patch: OK')
