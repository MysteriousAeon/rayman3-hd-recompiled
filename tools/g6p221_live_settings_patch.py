"""G6-P221 (D-450): settings that change while the game runs. Replays last, after g6p218_xma_stream_end_patch.py.

Installs tools/r3hd_live.h (the override table above the launch environment) and gives the consumers inside the pinned
SDK their live points. The consumers in this repository's own headers read the table themselves. Without a live change
every path here returns the launch value, as before.

1. rexruntime owns the one table (Windows: an exported function; ELF: the weak definition in the header is one symbol
   for the whole process).
2. VdSwap re-reads the DualSense options and stops a playing controller sound when the speaker is turned off.
3. XFile remembers where the listed pages of the texture bundles went (r3hd_live_textures.h); VdSwap brings them up to
   date after a change.
4. The keyboard driver takes new bindings at the start of a guest poll, on the polling thread and under its own lock:
   the binding strings are never written while a poll reads them.
5. The presenter can take another V-Sync / frame generation / frame rate choice: it disconnects from the window with the
   old one, moves the epoch that all its users follow, and connects again. The vblank worker re-selects its loop.
6. Both renderers publish the drawing scale in effect (G6-P235).
"""
from __future__ import annotations

from m16_runtime_patch import install
from m8_runtime_patch import patch_once

EDITS: dict[str, list[tuple[str, str]]] = {
    # G6-P235: the title-side corrections need the scale in effect, after the device's own limits.
    'src/graphics/d3d12/command_processor.cpp': [
        (
            '#include <rex/memory/utils.h>\n',
            '#include <rex/memory/utils.h>\n#include <rex/r3hd_live.h>\n',
        ),
        (
            '    REXGPU_ERROR("Failed to initialize the render target cache");\n    return false;\n  }\n',
            '    REXGPU_ERROR("Failed to initialize the render target cache");\n    return false;\n  }\n  r3hd_live::Shared().draw_scale_x2.store(  // G6-P235: what the clamps above left\n      (g6p89::Active() ? 1u : 2u) * (draw_resolution_scale_x << 16 | draw_resolution_scale_y));\n',
        ),
    ],
    'src/graphics/vulkan/command_processor.cpp': [
        (
            '#include <rex/memory/utils.h>\n',
            '#include <rex/memory/utils.h>\n#include <rex/r3hd_live.h>\n',
        ),
        (
            '    REXGPU_ERROR("Failed to initialize the render target cache");\n    return false;\n  }\n',
            '    REXGPU_ERROR("Failed to initialize the render target cache");\n    return false;\n  }\n  r3hd_live::Shared().draw_scale_x2.store(  // G6-P235: what the clamps above left\n      (g6p89::Active() ? 1u : 2u) * (draw_resolution_scale_x << 16 | draw_resolution_scale_y));\n',
        ),
    ],
    'src/kernel/xboxkrnl/xboxkrnl_video.cpp': [
        (
            'extern "C" void R3HDFGRecordScene(uint32_t reasons) {\n',
            '#if defined(_WIN32)\n'
            '// G6-P221 (D-450): the process-wide table of live settings (rex/r3hd_live.h).\n'
            'extern "C" r3hd_live::Table* R3HDLiveTable() {\n'
            '  static r3hd_live::Table table;\n'
            '  return &table;\n'
            '}\n'
            '#endif\n'
            'extern "C" void R3HDFGRecordScene(uint32_t reasons) {\n',
        ),
        (
            '  // G6-P210 (D-437): read-only Bink active check (0x82B3C338) for 16:9 movie letterboxing.\n',
            '  r3hd_live_tex::OnSwap();  // G6-P221 (D-450)\n'
            '  // G6-P210 (D-437): read-only Bink active check (0x82B3C338) for 16:9 movie letterboxing.\n',
        ),
        (
            '#include <rex/r3hd_ds_state.h>\n',
            '#include <rex/r3hd_ds_state.h>\n#include <rex/r3hd_live_textures.h>\n',
        ),
        (
            '    static const bool ds_on = [] {\n'
            '      const auto s = r3hd_ds::state::Configured();\n',
            '    static r3hd_live::Cached<bool> ds_cached;  // G6-P221 (D-450)\n'
            '    const bool ds_on = ds_cached.Get([] {\n'
            '      const auto s = r3hd_ds::state::Configured();\n',
        ),
        (
            '      return s.light || s.trigger || r3hd_ds_speaker::Configured().on;  // D-141\n'
            '    }();\n',
            '      return s.light || s.trigger || r3hd_ds_speaker::Configured().on;  // D-141\n'
            '    });\n'
            '    static bool ds_speaker_was_on = false;  // the guest render thread only\n'
            '    const bool ds_speaker_on = r3hd_ds_speaker::Configured().on;\n'
            '    if (ds_speaker_was_on && !ds_speaker_on) r3hd_ds_speaker::Post(r3hd_ds_speaker::Request::kStop);\n'
            '    ds_speaker_was_on = ds_speaker_on;\n',
        ),
    ],
    'src/system/xfile.cpp': [
        (
            '#include <span>\n'
            '\n'
            'namespace rex::system {\n'
            '\n',
            '#include <map>\n'
            '#include <mutex>\n'
            '#include <span>\n'
            '#include <vector>\n'
            '\n'
            '#include <rex/filesystem/entry.h>\n'
            '#include <rex/m26_texture_orient.h>\n'
            '#include <rex/r3hd_beam_color.h>\n'
            '#include <rex/r3hd_button_prompts.h>\n'
            '#include <rex/r3hd_live_textures.h>\n'
            '#include <rex/r3hd_lockon_color.h>\n'
            '\n'
            '// G6-P221 (D-450): the bundle pages an option can change while the game runs, see rex/r3hd_live_textures.h.\n'
            'namespace r3hd_live_tex {\n'
            'static Tracker g_tracker;\n'
            '\n'
            'template <typename Bundle>\n'
            'static void AddPages(const Bundle* bundle, std::vector<Range>& out) {\n'
            '  for (size_t i = 0; bundle && i < bundle->page_count; ++i) {\n'
            '    for (int b = 0; b < 2; ++b) out.push_back({bundle->pages[i].offset[b], bundle->pages[i].size[b]});\n'
            '  }\n'
            '}\n'
            '// After the first read of the file, which loads the prompt plan.\n'
            'static const std::vector<Range>& RangesOf(rex::filesystem::Entry* entry) {\n'
            '  static std::mutex mutex;\n'
            '  static std::map<rex::filesystem::Entry*, std::vector<Range>> known;\n'
            '  std::lock_guard lock(mutex);\n'
            '  auto [it, fresh] = known.try_emplace(entry);\n'
            '  if (fresh) {\n'
            '    const std::filesystem::path name(entry->name());\n'
            '    std::vector<Range> all;\n'
            '    AddPages(r3hdbeam::FindBundle(name), all);\n'
            '    AddPages(r3hdlockon::FindBundle(name), all);\n'
            '    AddPages(m26tex::FindBundle(name), all);\n'
            '    if (m33mods::SameFileName(name, std::filesystem::path("fix.btf"))) {\n'
            '      auto& prompts = r3hd_prompts::state();\n'
            '      std::lock_guard prompt_lock(prompts.mutex);\n'
            '      for (const auto& target : prompts.plan.files) {\n'
            '        if (!m33mods::SameFileName(target.path, name)) continue;\n'
            '        for (const auto& range : target.ranges) all.push_back({range.offset, range.length});\n'
            '      }\n'
            '    }\n'
            '    it->second = Merge(std::move(all));\n'
            '  }\n'
            '  return it->second;\n'
            '}\n'
            'static void Delivered(rex::filesystem::File* file, uint64_t offset, uint32_t address, const uint8_t* bytes,\n'
            '                      size_t length, uint32_t generation) {\n'
            '  auto* entry = file->entry();\n'
            '  const std::string& name = entry->name();\n'
            '  if (name.size() < 4 || !length) return;\n'
            '  const char* end = name.c_str() + name.size() - 4;\n'
            '  if (end[0] != \'.\' || (end[1] | 32) != \'b\' || (end[2] | 32) != \'t\' || (end[3] | 32) != \'f\') return;\n'
            '  const auto& ranges = RangesOf(entry);\n'
            '  if (!ranges.empty()) g_tracker.Delivered(entry, ranges, offset, address, bytes, uint32_t(length), generation);\n'
            '}\n'
            '\n'
            'void OnSwap() {\n'
            '  const uint32_t generation = r3hd_live::Generation();\n'
            '  if (generation == 1 || !g_tracker.Stale(generation)) return;\n'
            '  auto* memory = REX_KERNEL_MEMORY();\n'
            '  const auto writable = [memory](uint32_t address, uint32_t length) -> rex::memory::BaseHeap* {\n'
            '    auto* heap = memory->LookupHeap(address);\n'
            '    return heap && heap == memory->LookupHeap(address + length - 1) &&\n'
            '                   heap->QueryRangeAccess(address, address + length - 1) == rex::memory::PageAccess::kReadWrite\n'
            '               ? heap : nullptr;\n'
            '  };\n'
            '  const auto physical = [](rex::memory::BaseHeap* heap) {\n'
            '    return heap->heap_type() == rex::memory::HeapType::kGuestPhysical ? static_cast<rex::memory::PhysicalHeap*>(heap)\n'
            '                                                                      : nullptr;\n'
            '  };\n'
            '  const Result r = g_tracker.Refresh(\n'
            '      generation,\n'
            '      [](void* file, uint64_t offset, uint8_t* out, uint32_t length) {\n'
            '        rex::filesystem::File* opened = nullptr;\n'
            '        auto* entry = static_cast<rex::filesystem::Entry*>(file);\n'
            '        if (XFAILED(entry->Open(rex::filesystem::FileAccess::kGenericRead, &opened)) || !opened) return false;\n'
            '        size_t got = 0;\n'
            '        const bool ok = XSUCCEEDED(opened->ReadSync(std::span<uint8_t>(out, length), size_t(offset), &got)) &&\n'
            '                        got == length;\n'
            '        opened->Destroy();\n'
            '        return ok;\n'
            '      },\n'
            '      [&](uint32_t address, uint32_t length) -> uint8_t* {\n'
            '        auto* heap = writable(address, length);\n'
            '        if (!heap) return nullptr;\n'
            '        auto* p = physical(heap);\n'
            '        return p ? memory->TranslatePhysical(p->GetPhysicalAddress(address)) : memory->TranslateVirtual(address);\n'
            '      },\n'
            '      [&](uint32_t address, uint32_t length) {  // as after a read: the GPU caches forget the range\n'
            '        if (auto* p = physical(memory->LookupHeap(address)))\n'
            '          p->TriggerCallbacks(rex::thread::global_critical_region::AcquireDirect(), address, length, true, true);\n'
            '      });\n'
            '  REXLOG_INFO("R3HD live textures generation={} rewritten={} bytes={} same={} dropped={} failed={}", generation,\n'
            '              r.rewritten, r.bytes, r.same, r.dropped, r.failed);\n'
            '}\n'
            '}  // namespace r3hd_live_tex\n'
            '\n'
            'namespace rex::system {\n'
            '\n',
        ),
        (
            '          result = file_->ReadSync(\n',
            '          const uint32_t live_generation = r3hd_live::Generation();  // G6-P221 (D-450)\n'
            '          result = file_->ReadSync(\n',
        ),
        (
            '                  buffer_length, true, true);\n'
            '            }\n',
            '                  buffer_length, true, true);\n'
            '            }\n'
            '            r3hd_live_tex::Delivered(\n'
            '                file_, byte_offset, buffer_guest_address,\n'
            '                buffer_physical_heap ? memory()->TranslatePhysical(\n'
            '                                           buffer_physical_heap->GetPhysicalAddress(buffer_guest_address))\n'
            '                                     : memory()->TranslateVirtual(buffer_guest_address),\n'
            '                bytes_read, live_generation);\n',
        ),
    ],
    'src/input/mnk/mnk_input_driver.cpp': [
        (
            '#include <rex/r3hd_mouse.h>\n',
            '#include <rex/r3hd_mouse.h>\n#include <rex/r3hd_live.h>  // G6-P221 (D-450)\n',
        ),
        (
            '  std::lock_guard lock(state_mutex_);\n'
            '\n'
            '  // D-139: a key held through a host panel',
            '  std::lock_guard lock(state_mutex_);\n'
            '  ApplyLiveBinds();  // G6-P221 (D-450)\n'
            '\n'
            '  // D-139: a key held through a host panel',
        ),
        (
            'static bool IsBindPressed(const bool (&key_down)[256], const std::string& cvar_val) {\n',
            '// G6-P221 (D-450): a keyboard map chosen while the game runs. Called by a guest poll under state_mutex_, the only\n'
            '// place that reads the bindings, so no poll sees a half-written one.\n'
            'static void ApplyLiveBinds() {\n'
            '  static uint32_t seen = 1;  // the table starts at 1: the launch values are already in the cvars\n'
            '  const uint32_t generation = r3hd_live::Generation();\n'
            '  if (generation == seen) return;\n'
            '  seen = generation;\n'
            '  static const char* const names[] = {\n'
            '      "keybind_a", "keybind_b", "keybind_x", "keybind_y", "keybind_left_trigger", "keybind_right_trigger",\n'
            '      "keybind_left_shoulder", "keybind_right_shoulder", "keybind_lstick_up", "keybind_lstick_down",\n'
            '      "keybind_lstick_left", "keybind_lstick_right", "keybind_lstick_press", "keybind_rstick_up",\n'
            '      "keybind_rstick_down", "keybind_rstick_left", "keybind_rstick_right", "keybind_rstick_press",\n'
            '      "keybind_dpad_up", "keybind_dpad_down", "keybind_dpad_left", "keybind_dpad_right", "keybind_back",\n'
            '      "keybind_start", "keybind_guide", "keybind_walk", "mnk_modifier_keys", "mnk_walk_magnitude"};\n'
            '  for (const char* name : names) {\n'
            '    if (r3hd_live::Find(name) != r3hd_live::State::kPending) continue;\n'
            '    if (!rex::cvar::SetFlagByName(name, r3hd_live::Env(name).text())) r3hd_live::Fail(name, "refused");\n'
            '  }\n'
            '}\n'
            '\n'
            'static bool IsBindPressed(const bool (&key_down)[256], const std::string& cvar_val) {\n',
        ),
    ],
    'include/rex/ui/presenter.h': [
        (
            '  void SetWindowSurfaceFromUIThread(Window* new_window, Surface* new_surface);\n',
            '  void SetWindowSurfaceFromUIThread(Window* new_window, Surface* new_surface);\n'
            '  // G6-P221 (D-450): disconnects from the window with the V-Sync / frame generation / frame rate choice in force,\n'
            '  // moves every user of it to the one now in the live table, and connects again. False if there was a working\n'
            '  // connection and there is none now; the caller puts the old values back and calls again. Not from a UI drawer.\n'
            '  bool ReconfigureFromUIThread();\n',
        ),
    ],
    # The size of the game window while it is open (the launcher's fit rule is the caller's).
    'include/rex/ui/window.h': [
        (
            '  virtual void ApplyNewFullscreen() {}\n',
            '  virtual void ApplyNewFullscreen() {}\n'
            '\n'
            ' public:\n'
            '  // G6-P221 (D-450): asks `choose` for a client size, given the usable desktop area, the window frame (physical\n'
            '  // pixels, width 0 if unknown) and the display scaling, and gives it to the open window. In fullscreen it is the\n'
            '  // size the window returns to. False: no open window, or the system refused.\n'
            '  using SizeChooser = std::function<std::pair<int, int>(int, int, int, int, double)>;\n'
            '  virtual bool ResizeFromUIThread(const SizeChooser& choose) { return false; }\n'
            '\n'
            ' protected:\n',
        ),
    ],
    'include/rex/ui/window_sdl.h': [
        (
            '  void ApplyNewFullscreen() override;\n',
            '  void ApplyNewFullscreen() override;\n'
            '  bool ResizeFromUIThread(const SizeChooser& choose) override;  // G6-P221 (D-450)\n',
        ),
    ],
    'src/ui/window_sdl.cpp': [
        (
            'void WindowSDL::ApplyNewTitle() {\n',
            'bool WindowSDL::ResizeFromUIThread(const SizeChooser& choose) {  // G6-P221 (D-450)\n'
            '  if (!sdl_window_) return false;\n'
            '  SDL_Rect area{};\n'
            '  const SDL_DisplayID display = SDL_GetDisplayForWindow(sdl_window_);\n'
            '  if (!SDL_GetDisplayUsableBounds(display, &area)) area = {};\n'
            '  int top = 0, left = 0, bottom = 0, right = 0;\n'
            '  SDL_GetWindowBordersSize(sdl_window_, &top, &left, &bottom, &right);\n'
            '  const float scale = SDL_GetWindowDisplayScale(sdl_window_);\n'
            '  const auto [width, height] =\n'
            '      choose(area.w, area.h, left + right, top + bottom, scale > 0.0f ? double(scale) : 1.0);\n'
            '  if (width < 1 || height < 1) return false;\n'
            '  const bool quiet = std::getenv("R3HD_NONINTRUSIVE") != nullptr;\n'
            '  if (!quiet && (SDL_GetWindowFlags(sdl_window_) & SDL_WINDOW_MAXIMIZED)) SDL_RestoreWindow(sdl_window_);\n'
            '  if (!SDL_SetWindowSize(sdl_window_, width, height)) return false;\n'
            '  int x = 0, y = 0;\n'
            '  if (!quiet && !IsFullscreen() && area.w > 0 && SDL_GetWindowPosition(sdl_window_, &x, &y) &&\n'
            '      (x - left < area.x || y - top < area.y || x + width + right > area.x + area.w ||\n'
            '       y + height + bottom > area.y + area.h)) {\n'
            '    SDL_SetWindowPosition(sdl_window_, SDL_WINDOWPOS_CENTERED_DISPLAY(display),\n'
            '                          SDL_WINDOWPOS_CENTERED_DISPLAY(display));\n'
            '  }\n'
            '  return true;\n'
            '}\n'
            '\n'
            'void WindowSDL::ApplyNewTitle() {\n',
        ),
    ],
    # Automatic button artwork looks again when a controller is connected. Not when one goes: a battery change in the
    # middle of a level must not turn the prompts around.
    'src/input/sdl/sdl_input_driver.cpp': [
        (
            '  REXLOG_INFO("SDL OnControllerDeviceAdded: connection order {}, device {}.", ordinal,\n'
            '              static_cast<uint64_t>(state.id));\n',
            '  REXLOG_INFO("SDL OnControllerDeviceAdded: connection order {}, device {}.", ordinal,\n'
            '              static_cast<uint64_t>(state.id));\n'
            '  if (const std::string choice = r3hd_live::Peek("R3HD_BUTTON_PROMPTS");  // G6-P221 (D-450)\n'
            '      (choice.empty() || choice == "auto") &&\n'
            '      !r3hd_live::Launch("R3HD_BUTTON_PROMPTS_EFFECTIVE").empty() &&\n'
            '      !r3hd_live::Launch("R3HD_BUTTON_PROMPTS_PLAN").empty()) {\n'
            '    r3hd_live::Change({{"R3HD_BUTTON_PROMPTS_EFFECTIVE",\n'
            '                        r3hd_prompts::RuntimeLaunchStyle() == r3hd_prompts::Style::PlayStation ? "playstation"\n'
            '                                                                                              : "xbox"}});\n'
            '  }\n',
        ),
    ],
    'src/ui/presenter.cpp': [
        (
            'void Presenter::OnSurfaceMonitorUpdateFromUIThread(bool old_monitor_potentially_disconnected) {\n',
            'bool Presenter::ReconfigureFromUIThread() {  // G6-P221 (D-450)\n'
            '  assert_false(is_executing_ui_drawers_);\n'
            '  bool was_paintable = false;\n'
            '  if (surface_) {\n'
            '    SetPaintModeFromUIThread(PaintMode::kNone);  // the guest output thread no longer paints or asks for paints\n'
            '    was_paintable = surface_paint_connection_state_ == SurfacePaintConnectionState::kConnectedPaintable;\n'
            '    DisconnectPaintingFromSurfaceFromUIThread(\n'
            '        SurfacePaintConnectionState::kUnconnectedRetryAtStateChange);\n'
            '  }\n'
            '  r3hd_live::NextPresentEpoch();\n'
            '  if (!surface_) return true;\n'
            '  bool request_repaint = false;\n'
            '  UpdateSurfacePaintConnectionFromUIThread(&request_repaint, true);\n'
            '  if (request_repaint) RequestPaintOrConnectionRecoveryViaWindow(true);\n'
            '  return !was_paintable ||\n'
            '         surface_paint_connection_state_ == SurfacePaintConnectionState::kConnectedPaintable;\n'
            '}\n'
            '\n'
            'void Presenter::OnSurfaceMonitorUpdateFromUIThread(bool old_monitor_potentially_disconnected) {\n',
        ),
        (
            '#include <rex/ui/presenter.h>\n',
            '#include <rex/ui/presenter.h>\n#include <rex/r3hd_live.h>\n',
        ),
    ],
    'src/ui/d3d12/d3d12_presenter.cpp': [
        (
            '    const int64_t fg_prewarm_us =\n        paint_context_.r3hd_fg_engine.PrewarmPipelines(',
            '    paint_context_.r3hd_fg_engine.RearmGuard();  // G6-P221 (D-450)\n'
            '    const int64_t fg_prewarm_us =\n        paint_context_.r3hd_fg_engine.PrewarmPipelines(',
        ),
        (
            '  if (refresher_succeeded && (r3hd_fg::Enabled() || r3hd_fg::HybridEnabled())) {\n',
            '  if (refresher_succeeded) {  // always: frame generation may start while the game runs (G6-P221)\n',
        ),
    ],
    'src/ui/vulkan/vulkan_presenter.cpp': [
        (
            '    const int64_t fg_prewarm_us = r3hd_fg_engine_.PrewarmPipelines(\n',
            '    r3hd_fg_engine_.RearmGuard();  // G6-P221 (D-450)\n'
            '    const int64_t fg_prewarm_us = r3hd_fg_engine_.PrewarmPipelines(\n',
        ),
    ],
    # The guest vblank worker chooses its loop again when the presenter moved to another choice.
    'src/graphics/graphics_system.cpp': [
        (
            '        system::X_VIDEO_MODE video_mode;\n',
            '        // G6-P221 (D-450): one pass per presentation choice; the loops below leave when it changes.\n'
            '        while (vsync_worker_running_) {\n'
            '        const uint32_t live_epoch = r3hd_live::PresentEpoch();\n'
            '        const auto serving = [this, live_epoch] {\n'
            '          return bool(vsync_worker_running_) && r3hd_live::PresentEpoch() == live_epoch;\n'
            '        };\n'
            '        system::X_VIDEO_MODE video_mode;\n',
        ),
        (
            '              [this] { return bool(vsync_worker_running_); },\n',
            '              serving,\n',
        ),
        (
            '              r3hd_native120::VblankRateX2(), m16vb::SpinUs());\n          return 0;\n',
            '              r3hd_native120::VblankRateX2(), m16vb::SpinUs());\n          continue;\n',
        ),
        (
            '        while (vsync_worker_running_) {\n          uint64_t current_time',
            '        while (serving()) {\n          uint64_t current_time',
        ),
        (
            '            rex::thread::Sleep(std::chrono::milliseconds(1));\n          }\n        }\n        return 0;\n',
            '            rex::thread::Sleep(std::chrono::milliseconds(1));\n          }\n        }\n        }\n        return 0;\n',
        ),
    ],
}


def main() -> int:
    install('r3hd_live.h')
    install('r3hd_live_textures.h')
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
