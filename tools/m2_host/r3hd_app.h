#pragma once
#include <cstdlib>
#include <rex/cvar.h>
#include <rex/rex_app.h>
#include <rex/r3hd_hostui_gate.h>
#include <rex/platform/env.h>
#include <rex/r3hd_button_prompts_sdl.h>
#include <rex/ui/keybinds.h>
#include <rex/logging.h>
#include "m2_trace.h"
#include "r3hd_window_icon.h"
#include "r3hd_discord.h"
#include "r3hd_pc_settings.h"
#include "r3hd_settings_page.h"
#include "r3hd_settings_menu.h"
#include "r3hd_hud_toggle.h"
#include "r3hd_live_session.h"
#include "r3hd_first_shaders_table.h"
#ifdef R3HD_NATIVE_RENDERER
#include "../native_renderer/src/app_bridge.h"
#endif
#include <fstream>
#include <limits>
#include <sstream>
#include <thread>
void R3hdSwirlInitialize();
const uint8_t* FirstShaderImage(uint32_t address, uint32_t bytes);  // m2_trace.cpp
#ifdef R3HD_PRIVATE_CAPTURE
#include "trailer_capture_input.h"
#include <limits>
#include <fstream>
#include <sstream>
#endif
class R3hdApp : public rex::ReXApp {
 public:
  using rex::ReXApp::ReXApp;
  static std::unique_ptr<rex::ui::WindowedApp> Create(rex::ui::WindowedAppContext& ctx) {
    M2InstallEarlyCrashHandler();
    return std::unique_ptr<R3hdApp>(new R3hdApp(ctx, "r3hd", PPCImageConfig));
  }
  void OnPostInitLogging() override { M2InstallCrashHandler(); REXLOG_INFO("M2 host_start"); R3hdSwirlInitialize(); M9SelectLicenseMode(); }
#ifdef R3HD_NATIVE_RENDERER
  void OnPreSetup(rex::RuntimeConfig& config) override { r3port::Configure(config); }
  std::unique_ptr<rex::ui::ImmediateDrawer> OnCreateImmediateDrawer() override {
    return r3port::CreateDrawer(window(), app_context());
  }
#endif
  // D-032: this private build runs the title as its full version unless trial mode is requested.
  // Only bit 0 of the upstream license_mask setting is set (the bit the title's full-version latch
  // tests); R3HD_TRIAL leaves the runtime default 0. An explicit non-default license_mask is not
  // touched. This is a compatibility setting, not an ownership or entitlement check.
  static void M9SelectLicenseMode() {
    const bool trial = std::getenv("R3HD_TRIAL") != nullptr;
    const bool explicit_mask = rex::cvar::HasNonDefaultValue("license_mask");
    if (trial) rex::cvar::ResetToDefault("license_mask");
    else if (!explicit_mask) rex::cvar::SetFlagByName("license_mask", "1");
    REXLOG_INFO("M9 license_mode={} source={}", trial ? "trial" : "full",
                trial ? "R3HD_TRIAL" : explicit_mask ? "license_mask setting" : "build default");
  }
  void OnPostLoadXexImage() override { REXLOG_INFO("M2 xex_loaded entry=820E13F8"); }
  void OnPostSetup() override { REXLOG_INFO("M2 runtime_initialized"); }
  void OnPreLaunchModule() override {
#ifdef _WIN32
    // G6-P43 (D-299): this executable has its own uninitialized static SDL; ask rexruntime.
    const auto style = r3hd_prompts::RuntimeLaunchStyle();
#else
    const auto style = r3hd_prompts::LaunchStyle();
#endif
    // G6-P227 acceptance 2 (E-728): PlayStation is published only with the artwork plan this launch prepared
    // (r3hd_button_prompts.py, R3HD_BUTTON_PROMPTS_PLAN). Without one the game's own textures stay Xbox, and the host
    // pages read this value too: they used to show PlayStation while the game showed Xbox. The live switch
    // (r3hd_live_session.h ChoosePrompts) has the same rule.
    const char* plan = std::getenv("R3HD_BUTTON_PROMPTS_PLAN");
    const bool artwork = plan && *plan;
    const bool wanted = style == r3hd_prompts::Style::PlayStation;
    const char* value = wanted && artwork ? "playstation" : "xbox";
    if (wanted && !artwork) REXLOG_WARN("R3HD prompts launch_selection wanted=playstation reason=no_artwork_plan");
#ifdef _WIN32
    const bool published = _putenv_s("R3HD_BUTTON_PROMPTS_EFFECTIVE", value) == 0;
#else
    const bool published = setenv("R3HD_BUTTON_PROMPTS_EFFECTIVE", value, 1) == 0;
#endif
    REXLOG_INFO("R3HD prompts launch_selection={} published={}", value, published);
    REXLOG_INFO("M2 launch_prepared");
    CompleteShaderStorage();
    StartLiveSettings();
  }
  // G6-P291 (D-521): the renderer reads its shader storage right after this.
  void CompleteShaderStorage() {
    const char* test = std::getenv("R3HD_FIRST_SHADERS");   // private test switch
    if (cache_root().empty() || game_data_root().empty() || (test && !std::strcmp(test, "off"))) return;
    const auto t0 = std::chrono::steady_clock::now();
    const auto r = r3hd_first::Complete(r3hd_first::kTable, cache_root() / "shaders" / "shareable", "5841123F", game_data_root(),
                                        FirstShaderImage);
    REXLOG_INFO("R3HD first_shaders added={} pipelines={} ms={} note={}", r.shaders, r.pipelines,
                std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - t0).count(), r.note);
  }
  void OnPostLaunchModule(rex::system::XThread*) override {
    REXLOG_INFO("R3HD discord policy={}", std::getenv("R3HD_NONINTRUSIVE") ? "suppressed" :
                r3hd::DiscordPresence::Enabled() ? "enabled" : "off");
    discord_.Start();
    StartPcSettingsTest();
    StartLiveSettingsTest();
#ifdef R3HD_PRIVATE_CAPTURE
    StartCaptureInputTest();
#endif
  }
  void OnGuestThreadExit(rex::system::XThread*) override { REXLOG_INFO("M2 guest_thread_exit"); }
  // D-139: the in-game PC Settings panel (r3hd_pc_settings.h). F4 is reserved in the keyboard map, so it never
  // collides with a player's binding; with -DevOverlay the SDK's own F4 overlay is registered first and wins.
  void OnConfigureFonts(ImFontAtlas* atlas) override {
    ConfigurePanelFont(atlas);  // first: it is the drawer's default font
    r3hd_pcset::LoadPageFonts(atlas, page_fonts_);
  }
  void ConfigurePanelFont(ImFontAtlas* atlas) { R3HD_PCSET_POSIX_FONTS(atlas, pcset_host_.font)
    const char* windir = std::getenv("WINDIR");
    for (const char* name : {"segoeui.ttf", "tahoma.ttf", "arial.ttf"}) {
      std::string path = std::string(windir ? windir : "C:\\Windows") + "\\Fonts\\" + name;
      if (!std::filesystem::exists(path)) continue;
      ImFontConfig config;
      config.OversampleH = 2;
      config.OversampleV = 1;
      pcset_host_.font = atlas->AddFontFromFileTTF(path.c_str(), r3hd_pcset::kFontSize, &config, r3hd_pcset::kFontRanges);
      REXLOG_INFO("R3HD pcset font={}", name);
      return;
    }
    REXLOG_INFO("R3HD pcset font=default");
  }
  void OnCreateDialogs(rex::ui::ImGuiDrawer* drawer) override {
    pcset_drawer_ = drawer;
    rex::ui::RegisterBind("bind_pc_settings", "F4", "Open or close the PC Settings panel", [this] { TogglePcSettings("key"); });
    // G6-P227 (D-453): "PC Settings" in the title's Help & Options (r3hd_settings_menu.h). The guest's menu thread only
    // posts; the guest's own menu stays as it is under the page, paused or not as the title has it.
    r3hd_settings_menu::opener.Set([this] {
      app_context().CallInUIThreadDeferred([this] { if (!pcset_ && !page_) OpenPcSettings("menu"); });
    });
  }
  // F4 opens the same page; R3HD_PCSET_UI=panel keeps the earlier panel on F4.
  void TogglePcSettings(const char* source) {
    if (pcset_) pcset_->RequestClose();
    else if (page_) page_->RequestClose();
    else OpenPcSettings(source);
  }
  void OpenPcSettings(const char* source) {
    if (!pcset_drawer_ || !window()) return;
    const bool from_menu = std::string_view(source) == "menu";
    const char* ui = std::getenv("R3HD_PCSET_UI");
    const bool panel = !from_menu && ui && std::string_view(ui) == "panel";
    SetHostUiInputBlocked(true);  // before the panel draws or takes any event: the guest sees neutral input
    pcset_drawer_->SetHostUiGamepadNavigation(true);
    if (std::getenv("R3HD_NONINTRUSIVE")) rex::platform::env::set(r3hd_hostui::kTestSourceBlocked, "1");  // D-142
    window()->SetHostUiCursor(true);
    REXLOG_INFO("R3HD pcset source={}", source);
    pcset_host_.values = [this] { return live_.values(); };
    pcset_host_.apply = [this](const r3hd_live_apply::Values& values) { live_.Apply(values, "panel"); };
    pcset_host_.apply_input = [this](const std::vector<std::pair<std::string, std::string>>& rows) {
      live_.ApplyInput(rows, "panel");
    };
    pcset_host_.input_differs = [](const std::pair<std::string, std::string>& row) {
      return r3hd_live_apply::Session::InputDiffers(row);
    };
    pcset_host_.status = [this](const std::string& key) { return live_.StatusFor(key); };
    pcset_host_.late_changes = [this] { return live_.late_changes(); };
    pcset_host_.session_revision = [this] { return pcset_revision_; };
    pcset_host_.set_session_revision = [this](const std::string& revision) {
      if (revision == pcset_revision_) return;
      REXLOG_INFO("R3HD pcset session_revision={}", revision.substr(0, 12));
      pcset_revision_ = revision;
    };
    pcset_host_.closed = [this] {
      pcset_ = nullptr;
      page_ = nullptr;
      if (window()) window()->RemoveInputListener(&page_mouse_);
      if (pcset_drawer_) pcset_drawer_->SetHostUiGamepadNavigation(false);
      if (window()) window()->SetHostUiCursor(false);
      SetHostUiInputBlocked(false);  // held input stays withheld until released (r3hd_hostui_gate.h)
      if (std::getenv("R3HD_NONINTRUSIVE")) rex::platform::env::unset(r3hd_hostui::kTestSourceBlocked);  // D-142
    };
    if (panel) {
      pcset_ = new r3hd_pcset::Panel(pcset_drawer_, pcset_host_, r3hd_pcset::Engine::FromEnvironment());
      return;
    }
    page_ = new r3hd_pcset::Page(pcset_drawer_, pcset_host_, r3hd_pcset::Engine::FromEnvironment(),
                                 {page_fonts_, !from_menu, [] {
                                    return r3hd_live::Peek("R3HD_BUTTON_PROMPTS_EFFECTIVE") == "playstation";
                                  }});
    page_mouse_.page = &page_;
    window()->AddInputListener(&page_mouse_, std::numeric_limits<size_t>::max());
  }
  r3hd_pcset::Editor* PcSettingsEditor() {
    return page_ ? static_cast<r3hd_pcset::Editor*>(page_) : pcset_;
  }
  // G6-P221 (D-450): the settings of the running game (r3hd_live_session.h).
  void StartLiveSettings() {
    r3hd_live::Shared().log = [](const char* line) { REXLOG_INFO("{}", line); };
    r3hd_live_apply::Session::Hooks hooks;
    hooks.presenter = [this]() -> rex::ui::Presenter* {
      auto* graphics = runtime() ? runtime()->graphics_system() : nullptr;
      return graphics ? graphics->presenter() : nullptr;
    };
    hooks.window = [this] { return window(); };
    hooks.hud = [this](bool on) { SetHudInput(on); };
    hooks.discord = [this] {
      if (r3hd::DiscordPresence::Enabled()) discord_.Start();
      else discord_.Stop();
    };
    hooks.later = [this](std::function<void()> f) { app_context().CallInUIThreadDeferred(std::move(f)); };
#if !defined(_WIN32)
    hooks.vulkan = true;
#endif
    live_.Start(r3hd_pcset::ParsePairs(r3hd_pcset::Narrow(r3hd_pcset::Env(L"R3HD_PCSET_SESSION"))), std::move(hooks));
    pcset_revision_ = r3hd_pcset::Narrow(r3hd_pcset::Env(L"R3HD_PCSET_REVISION"));  // G6-P227 acceptance 3 (E-728)
  }
  // Issue #6 / D-301: only with hud_toggle on is F5 taken from the game (r3hd_hud_toggle.h); off registers nothing.
  // G6-P221: also while the game runs; turning it off shows the HUD again.
  void SetHudInput(bool on) {
    if (!window() || on == bool(hud_input_)) return;
    if (!on) {
      window()->RemoveInputListener(hud_input_.get());
      window()->RemoveListener(hud_input_.get());
      hud_input_.reset();
      r3hd_hud::state.Reset();
      return;
    }
    hud_input_ = std::make_shared<r3hd_hud::Input>([this] {
      return HostUiInputBlocked() || (pcset_drawer_ &&
          (pcset_drawer_->GetIO().WantCaptureKeyboard || pcset_drawer_->GetIO().WantCaptureMouse));
    });
    r3hd_hud::state.Focus(window()->HasFocus());
    window()->AddListener(hud_input_.get());
    window()->AddInputListener(hud_input_.get(), std::numeric_limits<size_t>::max());
  }
  // Hidden runs only: R3HD_LIVE_TEST=FILE, one line "seq word word ..." that is replaced for every step. A word is
  // key=value (one batch per line), input:name=value, nav:ACTION (the page), or a command: status, panel, failnext.
  void StartLiveSettingsTest() {
    const char* path = std::getenv("R3HD_LIVE_TEST");
    if (!path || !std::getenv("R3HD_NONINTRUSIVE")) return;
    REXLOG_INFO("R3HD live test ready");
    live_test_ = std::jthread([this, path = std::string(path)](std::stop_token stop) {
      unsigned last = 0;
      while (!stop.stop_requested()) {
        std::ifstream in(path);
        std::string line;
        if (std::getline(in, line) && line.ends_with(" .")) {  // the end mark: never a half-written line
          std::istringstream words(line);
          unsigned seq = 0;
          if (words >> seq && seq > last) {
            last = seq;
            std::vector<std::string> items;
            for (std::string w; words >> w && w != ".";) items.push_back(w);
            app_context().CallInUIThread([this, seq, items] { RunLiveSettingsTest(seq, items); });
          }
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
      }
    });
  }
  void RunLiveSettingsTest(unsigned seq, const std::vector<std::string>& items) {
    r3hd_live_apply::Values wanted;
    std::vector<std::pair<std::string, std::string>> input;
    REXLOG_INFO("R3HD live test seq={} words={}", seq, items.size());
    for (const auto& item : items) {
      const size_t eq = item.find('=');
      if (item == "status") live_.LogStatus();
      else if (item == "panel") TogglePcSettings("test");
      else if (item == "failnext") live_.FailNextReconnect();
      else if ((item == "apply" || item == "usesaved" || item == "panelstate") && PcSettingsEditor())
        PcSettingsEditor()->HiddenTest(item, "", "");
      else if (item.rfind("nav:", 0) == 0 && page_) page_->HiddenAct(item.substr(4));
      else if (item.rfind("choose:", 0) == 0 && eq != std::string::npos && PcSettingsEditor())
        PcSettingsEditor()->HiddenTest("choose", item.substr(7, eq - 7), item.substr(eq + 1));
      else if (eq == std::string::npos) REXLOG_WARN("R3HD live test word={} unknown", item);
      else if (item.rfind("input:", 0) == 0) input.push_back({item.substr(6, eq - 6), item.substr(eq + 1)});
      else wanted[item.substr(0, eq)] = item.substr(eq + 1);
    }
    if (!wanted.empty()) live_.Apply(wanted, "test");
    if (!input.empty()) live_.ApplyInput(input, "test");
  }
  // Hidden runs only: R3HD_PCSET_TEST=SECONDS,SECONDS,... toggles the panel at those times after launch (no key,
  // window, focus or cursor change; a hidden window never touches cursor state and never starts the engine).
  void StartPcSettingsTest() {
    const char* plan = std::getenv("R3HD_PCSET_TEST");
    if (!plan || !std::getenv("R3HD_NONINTRUSIVE")) return;
    std::vector<int> times;
    for (const auto& item : r3hd_pcset::Split(plan, ',')) times.push_back(std::atoi(item.c_str()));
    REXLOG_INFO("R3HD pcset test toggles={}", times.size());
    std::thread([this, times] {
      int at = 0;
      for (int t : times) {
        if (t > at) std::this_thread::sleep_for(std::chrono::seconds(t - at));
        at = t;
        app_context().CallInUIThread([this] { TogglePcSettings("test"); });
      }
    }).detach();
  }
  bool OnWindowCloseRequested() override {
    // ReXApp's first OnClosing listener hard-exits: later listeners never run.
    // Clear shell properties while the HWND still exists, before that exit.
    icon_.image.Reset();
    REXLOG_INFO("R3HD icon_cleanup=window_close");
    return true;  // retain the SDK's default close policy
  }
  bool SetupPresentation() override {
    // Distinguish the game from Settings/setup before SDL creates a taskbar button.
    const HRESULT identity = SetCurrentProcessExplicitAppUserModelID(r3hd::kGameAppId);
    REXLOG_INFO("R3HD taskbar_identity={}", SUCCEEDED(identity) ? "game" : "system_fallback");
    if (!rex::ReXApp::SetupPresentation()) return false;
    // Keep the SDK/application IDs used by paths and tests; expose a stable product title to Windows.
    if (window()) window()->SetTitle("Rayman 3 HD Recompiled");
    REXLOG_INFO("R3HD hud_toggle={}", r3hd_hud::Enabled() ? "f5" : "off");
    SetHudInput(r3hd_hud::Enabled());
    StartHudInputTest();
#ifdef R3HD_PRIVATE_CAPTURE
    if (window()) {
      capture_input_ = std::make_shared<trailer_capture::Input>([this] {
        return HostUiInputBlocked() || (pcset_drawer_ &&
            (pcset_drawer_->GetIO().WantCaptureKeyboard || pcset_drawer_->GetIO().WantCaptureMouse));
      });
      trailer_capture::state.Focus(window()->HasFocus());
      window()->AddListener(capture_input_.get());
      window()->AddInputListener(capture_input_.get(), std::numeric_limits<size_t>::max());
      REXLOG_INFO("TRAILER_INPUT shortcut=F5 consumed=1 priority=max");
    }
#endif
    // The SDK has opened the real HWND, including its initial fullscreen state.
    // It keeps that HWND across fullscreen changes. Never create or show another window.
    if (window() && !game_data_root().empty()) {
      icon_.window = window();
      icon_.file = game_data_root().parent_path() / "play_icon.ico";
      window()->AddListener(&icon_);
      icon_.Apply();
    }
    size_.live = &live_;
    if (window()) window()->AddListener(&size_);
    return true;
  }
  void OnShutdown() override {
#ifdef R3HD_NATIVE_RENDERER
    r3port::Shutdown();
#endif
    live_.Close();  // a reconnection that still waits does nothing
    live_test_ = {};
#ifdef R3HD_PRIVATE_CAPTURE
    capture_test_.request_stop();
    if (capture_test_.joinable()) capture_test_.join();
    if (window() && capture_input_) {
      window()->RemoveInputListener(capture_input_.get());
      window()->RemoveListener(capture_input_.get());
    }
    capture_input_.reset();
    trailer_capture::state.Focus(false);
#endif
    if (hud_test_.joinable()) {
      hud_test_.request_stop();
      hud_test_.join();
    }
    if (window() && hud_input_) {
      window()->RemoveInputListener(hud_input_.get());
      window()->RemoveListener(hud_input_.get());
    }
    hud_input_.reset();
    r3hd_hud::state.Focus(false);
    discord_.Stop();
    r3hd_settings_menu::opener.Set(nullptr);
    if (pcset_) {  // the drawer goes away with the app; no input to give back any more
      pcset_host_.closed = nullptr;
      delete pcset_;
      pcset_ = nullptr;
    }
    if (page_) {
      if (window()) window()->RemoveInputListener(&page_mouse_);
      delete page_;
      page_ = nullptr;
    }
    if (icon_.window) icon_.window->RemoveListener(&icon_);
    icon_.image.Reset();  // guest exit can shut down without an OnClosing event
    icon_.window = nullptr;
  }

 private:
#ifdef R3HD_PRIVATE_CAPTURE
  std::shared_ptr<trailer_capture::Input> capture_input_;
  std::jthread capture_test_;
  // Explicit hidden-test source only. Calls the identical native listener callbacks on the UI thread;
  // never dispatches an OS message, changes real focus or sends input to another window.
  void StartCaptureInputTest() {
    const char* path = std::getenv("R3HD_CAPTURE_INPUT_TEST");
    if (!path || !std::getenv("R3HD_NONINTRUSIVE") || !capture_input_) return;
    std::weak_ptr<trailer_capture::Input> weak = capture_input_;
    capture_test_ = std::jthread([this, weak, path = std::string(path)](std::stop_token stop) {
      unsigned last = 0;
      while (!stop.stop_requested()) {
        std::ifstream in(path);
        unsigned seq = 0; int value = 0; std::string op;
        if ((in >> seq >> op >> value) && seq > last) {
          last = seq;
          app_context().CallInUIThread([this, weak, seq, op, value] {
            auto input = weak.lock();
            if (!input) return;
            bool handled = false;
            if (op == "focus") {
              rex::ui::UISetupEvent e(window(), false);
              if (value) input->OnGotFocus(e); else input->OnLostFocus(e);
            } else if (op == "down" || op == "up" || op == "f4") {
              using K = rex::ui::VirtualKey;
              rex::ui::KeyEvent e(window(), op == "f4" ? K::kF4 : K::kF5, 1, value != 0,
                                  false, false, false, false);
              if (op == "up") input->OnKeyUp(e); else input->OnKeyDown(e);
              handled = e.is_handled();
              if (!handled) rex::ui::ProcessKeyEvent(e);
            }
            REXLOG_INFO("TRAILER_INPUT_TEST seq={} op={} value={} handled={} hidden={} pcset={}",
                        seq, op, value, handled, trailer_capture::state.Hidden(), HostUiInputBlocked());
          });
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
      }
    });
  }
#endif
  r3hd::DiscordPresence discord_;
  std::shared_ptr<r3hd_hud::Input> hud_input_;  // D-301: null unless hud_toggle is on
  std::jthread hud_test_;
  // G6-P189: hidden-test-only F5/focus bridge (R3HD_NONINTRUSIVE + R3HD_HUD_INPUT_TEST). Calls the exact
  // production r3hd_hud::Input callbacks on the UI thread; never dispatches OS input or changes desktop focus.
  void StartHudInputTest() {
    const char* path = std::getenv("R3HD_HUD_INPUT_TEST");
    if (!path || !std::getenv("R3HD_NONINTRUSIVE")) return;
    hud_test_ = std::jthread([this, path = std::string(path)](std::stop_token stop) {
      unsigned last = 0;
      while (!stop.stop_requested()) {
        std::ifstream in(path);
        unsigned seq = 0; int value = 0; std::string op;
        if ((in >> seq >> op >> value) && seq > last) {
          last = seq;
          app_context().CallInUIThread([this, seq, op, value] {
            auto input = hud_input_;  // null while hud_toggle is off: the key belongs to the game
            if (!input) {
              REXLOG_INFO("R3HD hud_input_test seq={} op={} value={} handled=false listener=off", seq, op, value);
              return;
            }
            bool handled = false;
            if (op == "focus") {
              rex::ui::UISetupEvent e(window(), false);
              if (value) input->OnGotFocus(e); else input->OnLostFocus(e);
            } else if (op == "down" || op == "up") {
              rex::ui::KeyEvent e(window(), rex::ui::VirtualKey::kF5, 1, value != 0,
                                  false, false, false, false);
              if (op == "up") input->OnKeyUp(e); else input->OnKeyDown(e);
              handled = e.is_handled();
            }
            REXLOG_INFO("R3HD hud_input_test seq={} op={} value={} handled={} hidden={}",
                        seq, op, value, handled, r3hd_hud::state.Hidden());
          });
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
      }
    });
  }
  rex::ui::ImGuiDrawer* pcset_drawer_ = nullptr;
  r3hd_pcset::Panel* pcset_ = nullptr;  // D-139: deletes itself when it closes (ImGuiDialog)
  r3hd_pcset::Page* page_ = nullptr;    // G6-P227: likewise; never open together with the panel
  r3hd_pcset::PageFonts page_fonts_;
  // The mouse buttons the drawer does not pass to ImGui, for the page's "press a key". Registered while it is open.
  struct PageMouse final : rex::ui::WindowInputListener {
    r3hd_pcset::Page** page = nullptr;
    void OnMouseDown(rex::ui::MouseEvent& e) override {
      using B = rex::ui::MouseEvent::Button;
      const char* name = e.button() == B::kMiddle ? "MMB" : e.button() == B::kX1 ? "MB4" : e.button() == B::kX2 ? "MB5" : nullptr;
      if (name && page && *page) (*page)->HostMouseButton(name);
    }
  } page_mouse_;
  r3hd_pcset::Host pcset_host_;
  r3hd_live_apply::Session live_;  // G6-P221 (D-450)
  std::string pcset_revision_;  // the settings.json revision this session runs (r3hd_pcset::Host::session_revision)
  std::jthread live_test_;
  struct SizeListener : rex::ui::WindowListener {  // G6-P243: Auto and the ultrawide view follow a window size chosen here
    r3hd_live_apply::Session* live = nullptr;
    void OnResize(rex::ui::UISetupEvent&) override { live->WindowResized(); }
  } size_;
  struct IconListener : rex::ui::WindowListener {
    rex::ui::Window* window = nullptr;
    std::filesystem::path file;
    r3hd::WindowIcon image;
    void Apply() {
      const bool local = image.Attach((HWND)window->GetNativeWindowHandle(), file);
      REXLOG_INFO("R3HD window_icon={}", local ? "local_package" : "resource_fallback");
      REXLOG_INFO("R3HD taskbar_icon={}", image.taskbar_local() ? "local_package" : "system_fallback");
    }
    void OnOpened(rex::ui::UISetupEvent&) override { Apply(); }
    void OnClosing(rex::ui::UIEvent&) override { image.Reset(); }
  } icon_;
};
