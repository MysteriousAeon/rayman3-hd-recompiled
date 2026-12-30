// Windowless real-ImGui regression for Settings navigation. Synthetic inputs only:
// no SDL initialization, device opening, desktop events, renderer or game process.
#include <rex/r3hd_pcset_nav.h>
#include "m2_host/r3hd_pc_settings.h"
#include "m2_host/r3hd_live_session.h"
#include <imgui_internal.h>
#include <cstdio>
#include <string>
#include <vector>

// The real panel without a window: these few members take the place of the runtime's, which would add the dialog to a
// drawer of a real window.
namespace rex::ui {
ImGuiDialog::ImGuiDialog(ImGuiDrawer* drawer) : imgui_drawer_(drawer) {}
ImGuiDialog::~ImGuiDialog() = default;
void ImGuiDialog::Close() { has_close_pending_ = true; }
void ImGuiDialog::Draw() {
  OnDraw(ImGui::GetIO());
  if (has_close_pending_) { OnClose(); delete this; }
}
}  // namespace rex::ui

using r3hd_pcset::GamepadNavigation;
using r3hd_pcset::NavPad;

namespace {
struct Fixture {
  ImGuiContext* context = ImGui::CreateContext();
  GamepadNavigation navigation;
  ImGuiID category = 0, combo = 0, slider = 0, toggle = 0, save = 0;
  ImGuiID extra[12]{};
  float content_scroll = 0.0f;
  ImVec2 category_center;
  int choice = 0, value = 50, category_clicks = 0, saves = 0;
  bool enabled = false;

  Fixture() {
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.DisplaySize = ImVec2(800, 600);
    io.DeltaTime = 1.0f / 60.0f;
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard | ImGuiConfigFlags_NavEnableGamepad;
    io.BackendFlags |= ImGuiBackendFlags_HasGamepad | ImGuiBackendFlags_RendererHasTextures;
    io.Fonts->AddFontDefault();
  }
  ~Fixture() { ImGui::DestroyContext(context); }

  void Frame(NavPad raw = {}) {
    GamepadNavigation::Feed(ImGui::GetIO(), navigation.Filter(1, raw));
    ImGui::NewFrame();
    ImGui::SetNextWindowPos(ImVec2(20, 20));
    ImGui::SetNextWindowSize(ImVec2(500, 500));
    ImGui::Begin("Settings navigation fixture", nullptr,
                 ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoMove |
                 ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoCollapse);
    ImGui::BeginChild("##settings", ImVec2(0, -80), ImGuiChildFlags_NavFlattened);
    ImGui::SeparatorText("Display");
    category = ImGui::GetID("Category");
    if (ImGui::Button("Category")) ++category_clicks;
    ImGui::SetItemDefaultFocus();
    const ImVec2 lo = ImGui::GetItemRectMin(), hi = ImGui::GetItemRectMax();
    category_center = ImVec2((lo.x + hi.x) / 2, (lo.y + hi.y) / 2);
    if (r3hd_pcset::BeginSettingRows("display", 160)) {
      r3hd_pcset::DrawSettingRow("Unavailable setting", "Next start", "", [&] {
        ImGui::BeginDisabled();
        ImGui::Button("##unavailable");
        ImGui::EndDisabled();
      });
      r3hd_pcset::DrawSettingRow("Display mode", "Applies now", "", [&] {
        combo = ImGui::GetID("##display");
        ImGui::Combo("##display", &choice, "Window\0Fullscreen\0");
      });
      r3hd_pcset::EndSettingRows();
    }
    ImGui::SeparatorText("Controls");
    if (r3hd_pcset::BeginSettingRows("controls", 160)) {
      r3hd_pcset::DrawSettingRow("Sensitivity", "Applies now", "", [&] {
        slider = ImGui::GetID("##sensitivity");
        ImGui::SliderInt("##sensitivity", &value, 0, 100);
      });
      r3hd_pcset::DrawSettingRow("Mouse camera", "Applies now", "", [&] {
        toggle = ImGui::GetID("##camera");
        ImGui::Checkbox("##camera", &enabled);
      });
      for (int i = 0; i < 12; ++i) {
        ImGui::PushID(i);
        r3hd_pcset::DrawSettingRow("Other preference", "Next start", "", [&] {
          extra[i] = ImGui::GetID("##extra");
          ImGui::Button("##extra");
        });
        ImGui::PopID();
      }
      r3hd_pcset::EndSettingRows();
    }
    content_scroll = ImGui::GetScrollY();
    ImGui::EndChild();
    ImGui::Separator();
    ImGui::TextUnformatted("Changes are saved only after Apply.");
    save = ImGui::GetID("Apply");
    if (ImGui::Button("Apply")) ++saves;
    ImGui::End();
    ImGui::Render();
  }
  void Settle() { for (int i = 0; i < 4; ++i) Frame(); }
  void Tap(uint16_t buttons) {
    NavPad p;
    p.buttons = buttons;
    Frame(p);
    Settle();
  }
  bool Focused(ImGuiID id) const { return context->NavId == id; }
  bool PopupOpen() const { return context->OpenPopupStack.Size != 0; }
};

// G6-P199 (D-421): the frame rate limit's value slider (60 ... 360, Unlimited) on its own.
struct ValueFixture {
  ImGuiContext* context = ImGui::CreateContext();
  GamepadNavigation navigation;
  std::vector<std::string> labels;
  size_t index = 0, first = 0, last = 0;
  ImGuiID id = 0;
  std::string shown;
  ValueFixture() {
    ImGui::SetCurrentContext(context);
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.DisplaySize = ImVec2(800, 600);
    io.DeltaTime = 1.0f / 60.0f;
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard | ImGuiConfigFlags_NavEnableGamepad;
    io.BackendFlags |= ImGuiBackendFlags_HasGamepad | ImGuiBackendFlags_RendererHasTextures;
    io.Fonts->AddFontDefault();
    labels.push_back("60 FPS (Original)");
    for (int v = 61; v <= 360; ++v) labels.push_back(std::to_string(v) + " FPS");
    labels.push_back("Unlimited");
    last = labels.size() - 1;
  }
  ~ValueFixture() { ImGui::DestroyContext(context); }
  void Frame(NavPad raw = {}, bool shift = false) {
    ImGui::GetIO().AddKeyEvent(ImGuiMod_Shift, shift);
    GamepadNavigation::Feed(ImGui::GetIO(), navigation.Filter(1, raw));
    ImGui::NewFrame();
    ImGui::SetNextWindowPos(ImVec2(20, 20));
    ImGui::SetNextWindowSize(ImVec2(500, 200));
    ImGui::Begin("Frame rate fixture", nullptr, ImGuiWindowFlags_NoSavedSettings);
    id = ImGui::GetID("##rate");
    r3hd_pcset::ValueSlider("##rate", labels, first, last, index);
    ImGui::SetItemDefaultFocus();
    shown = labels[index];
    ImGui::End();
    ImGui::Render();
  }
  void Settle() { for (int i = 0; i < 4; ++i) Frame(); }
  void Tap(uint16_t buttons, bool shift = false) {
    NavPad p;
    p.buttons = buttons;
    Frame(p, shift);
    Settle();
  }
};

// G6-P221 (D-450): the real panel on the real live session. There is no presenter here, so every presentation change
// fails and must be taken back; tools/g6p221_live_settings_hidden.py shows the successful ones in the game.
struct LiveFixture {
  ImGuiContext* context = ImGui::CreateContext();
  r3hd_live_apply::Session session;
  std::vector<std::function<void()>> posted;
  r3hd_pcset::Panel* panel = nullptr;
  bool hud = false;
  int discord = 0;
  std::string revision;  // G6-P227 acceptance 3: what the app keeps as the session's settings revision
  explicit LiveFixture(const r3hd_pcset::Engine& engine, r3hd_live_apply::Values launch) {
    ImGui::SetCurrentContext(context);
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.DisplaySize = ImVec2(1280, 720);
    io.DeltaTime = 1.0f / 60.0f;
    io.BackendFlags |= ImGuiBackendFlags_RendererHasTextures;
    io.Fonts->AddFontDefault();
    r3hd_live_apply::Session::Hooks hooks;
    hooks.hud = [this](bool on) { hud = on; };
    hooks.discord = [this] { ++discord; };
    hooks.later = [this](std::function<void()> f) { posted.push_back(std::move(f)); };
    session.Start(std::move(launch), std::move(hooks));
    Open(engine);
  }
  ~LiveFixture() {
    session.Close();
    Close();
    ImGui::DestroyContext(context);
  }
  void Open(const r3hd_pcset::Engine& engine) {
    r3hd_pcset::Host host;
    host.closed = [this] { panel = nullptr; };
    host.values = [this] { return session.values(); };
    host.apply = [this](const r3hd_live_apply::Values& v) { session.Apply(v, "test"); };
    host.apply_input = [this](const std::vector<std::pair<std::string, std::string>>& r) { session.ApplyInput(r, "test"); };
    host.input_differs = [](const std::pair<std::string, std::string>& r) { return r3hd_live_apply::Session::InputDiffers(r); };
    host.status = [this](const std::string& k) { return session.StatusFor(k); };
    host.late_changes = [this] { return session.late_changes(); };
    host.session_revision = [this] { return revision; };
    host.set_session_revision = [this](const std::string& r) { revision = r; };
    panel = new r3hd_pcset::Panel(nullptr, host, engine);
  }
  void Close() {
    if (!panel) return;
    panel->RequestClose();
    Frame();
  }
  void Frame() {
    ImGui::NewFrame();
    if (panel) panel->Draw();
    ImGui::Render();
  }
  void Post() {
    auto now = std::move(posted);
    posted.clear();
    for (auto& f : now) f();
  }
  // Until the engine process answered; every answer ends with a loaded model.
  bool Wait() {
    for (int i = 0; i < 3000; ++i) {
      Frame();
      if (!panel->Busy()) return true;
      std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    return false;
  }
  std::string Now(const char* key) { return r3hd_live_apply::At(session.values(), key); }
  r3hd_live_apply::State State(const char* key) { return session.StatusFor(key).state; }
};
}  // namespace

int main() {
  int checks = 0, failures = 0;
  const auto check = [&](const char* name, bool ok) {
    ++checks;
    if (!ok) { ++failures; std::printf("FAIL %s\n", name); }
  };
  constexpr uint16_t A = 0x1000, B = 0x2000, Down = 2, Right = 8;

  {
    ImGuiContext* ctx = ImGui::CreateContext();
    auto& io = ImGui::GetIO();
    io.ConfigFlags = ImGuiConfigFlags_NavEnableKeyboard;
    GamepadNavigation nav;
    nav.Update(io, true, false);  // unfocused: no SDL/device access
    check("panel enables gamepad navigation", (io.ConfigFlags & ImGuiConfigFlags_NavEnableGamepad) != 0);
    nav.Update(io, false, false);
    check("close restores prior gamepad flags without losing keyboard navigation",
          io.ConfigFlags == ImGuiConfigFlags_NavEnableKeyboard && !(io.BackendFlags & ImGuiBackendFlags_HasGamepad));
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableGamepad;
    io.BackendFlags |= ImGuiBackendFlags_HasGamepad;
    nav.Update(io, true, false);
    nav.Update(io, false, false);
    check("preexisting gamepad flags survive close", (io.ConfigFlags & ImGuiConfigFlags_NavEnableGamepad) &&
          (io.BackendFlags & ImGuiBackendFlags_HasGamepad));
    ImGui::DestroyContext(ctx);
  }

  {
    GamepadNavigation nav;
    NavPad held;
    held.buttons = A | B;
    held.thumb_lx = 32767;
    auto first = nav.Filter(10, held);
    check("held A/B and stick do not arm on opening",
          first.buttons == 0 && first.thumb_lx == 0);
    auto again = nav.Filter(10, held);
    check("held inputs remain withheld", again.buttons == 0 && again.thumb_lx == 0);
    nav.Filter(10, {});
    auto fresh = nav.Filter(10, held);
    check("fresh A/B and stick pass after release", fresh.buttons == (A | B) && fresh.thumb_lx == 32767);
    auto other = nav.Filter(20, held);
    check("new pad has an independent release gate", other.buttons == 0 && other.thumb_lx == 0);
    check("second pad cannot suppress first pad", nav.Filter(10, held).buttons == (A | B));
    nav.Reset();
    check("reset re-arms opening release gate", nav.Filter(10, held).buttons == 0);
    nav.Filter(10, {});
    NavPad one;
    one.buttons = A;
    check("single fresh button survives reset and release", nav.Filter(10, one).buttons == A);
  }

  {
    Fixture f;
    f.Settle();
    check("initial default focus is category", f.Focused(f.category));
    f.Tap(Down);
    check("down skips disabled item and focuses dropdown", f.Focused(f.combo));
    check("controller navigation shows focus cursor", f.context->NavCursorVisible);
    check("controller becomes active navigation source", f.context->NavInputSource == ImGuiInputSource_Gamepad);
    f.Tap(A);
    check("A opens dropdown", f.PopupOpen());
    const int saved_choice = f.choice;
    f.Tap(Down);
    f.Tap(B);
    check("B cancels dropdown without applying its highlighted choice", !f.PopupOpen() && f.choice == saved_choice);
    check("dropdown cancel does not activate underlying buttons", f.saves == 0 && f.category_clicks == 0);
    check("dropdown cancel returns focus to its control", f.Focused(f.combo));
    f.Tap(A);
    f.Tap(Down);
    f.Tap(A);
    check("A confirms a dropdown choice", !f.PopupOpen() && f.choice == 1);
    f.Tap(Down);
    check("down moves from dropdown to slider", f.Focused(f.slider));
    f.Tap(A);
    const int before = f.value;
    f.Tap(Right);
    check("right changes active slider", f.value > before && f.value <= 100);
    f.Tap(B);
    check("B leaves slider editing without activating Apply", f.context->ActiveId == 0 && f.saves == 0);
    f.Tap(Down);
    check("down reaches toggle", f.Focused(f.toggle));
    f.Tap(A);
    check("A changes toggle", f.enabled);
    bool all_reachable = true;
    for (int i = 0; i < 12; ++i) { f.Tap(Down); all_reachable &= f.Focused(f.extra[i]); }
    check("every row remains reachable across scrolling content", all_reachable && f.content_scroll > 0.0f);
    f.Tap(Down);
    check("down crosses flattened content child into Apply footer", f.Focused(f.save));
    f.Tap(A);
    check("Apply requires explicit activation", f.saves == 1);

    auto& io = ImGui::GetIO();
    io.AddMousePosEvent(100, 100);
    io.AddMouseWheelEvent(0, 100);
    f.Settle();
    io.AddMousePosEvent(f.category_center.x, f.category_center.y);
    f.Frame();
    io.AddMouseButtonEvent(0, true);
    f.Frame();
    io.AddMouseButtonEvent(0, false);
    f.Settle();
    check("mouse works after controller navigation", f.category_clicks == 1);
    check("mouse click hides controller cursor", !f.context->NavCursorVisible);
    f.Tap(Down);
    check("controller resumes from mouse-selected control", f.Focused(f.combo) && f.context->NavCursorVisible);

    // Keyboard uses the same ImGui navigation, without remapping or desktop input.
    io.AddKeyEvent(ImGuiKey_DownArrow, true);
    f.Frame();
    io.AddKeyEvent(ImGuiKey_DownArrow, false);
    f.Settle();
    check("keyboard remains usable after controller and mouse", f.Focused(f.slider));

    NavPad stick;
    stick.thumb_ly = -15000;
    for (int i = 0; i < 4; ++i) f.Frame(stick);
    check("stick inside navigation dead zone neither presses down nor changes focus",
          !ImGui::IsKeyDown(ImGuiKey_GamepadDpadDown) && f.Focused(f.slider));
    stick.thumb_ly = -32768;
    f.Frame(stick);
    f.Settle();
    check("fresh left-stick down moves focus to toggle", f.Focused(f.toggle));
    check("left-stick navigation restores controller source and visible focus",
          f.context->NavInputSource == ImGuiInputSource_Gamepad && f.context->NavCursorVisible);
    stick.thumb_ly = 32767;
    f.Frame(stick);
    f.Settle();
    check("left-stick up moves focus back to slider", f.Focused(f.slider));
  }
  {  // G6-P199 (D-421): exact single steps by controller and keyboard, the Unlimited end, the FG range
    ValueFixture f;
    constexpr uint16_t A = 0x1000, B = 0x2000, Left = 4, Right = 8;
    f.Settle();
    check("value slider: focused first", f.context->NavId == f.id && f.shown == "60 FPS (Original)");
    f.Tap(Left);  // a first D-pad press shows the navigation cursor (no neighbour to move to)
    check("value slider: an inactive slider's D-pad press changes nothing", f.shown == "60 FPS (Original)");
    f.Tap(A);
    check("value slider: A starts editing", f.context->ActiveId == f.id);
    f.Tap(Right);
    check("value slider: D-pad right is exactly +1 FPS", f.shown == "61 FPS");
    for (int i = 0; i < 176; ++i) f.Tap(Right);
    check("value slider: 177 presses reach exactly 237 FPS", f.shown == "237 FPS");
    f.Tap(Left);
    check("value slider: D-pad left is exactly -1 FPS", f.shown == "236 FPS");
    f.Tap(B);
    check("value slider: B leaves editing", f.context->ActiveId == 0 && f.shown == "236 FPS");
    f.index = f.last - 1;
    f.Tap(A);
    f.Tap(Right);
    check("value slider: Unlimited is the position after 360 FPS", f.shown == "Unlimited");
    f.Tap(Right);
    check("value slider: stays at Unlimited", f.shown == "Unlimited");
    f.Tap(Left);
    check("value slider: back to 360 FPS", f.shown == "360 FPS");
    f.Tap(B);
    f.index = 0;
    f.Settle();
    f.Tap(A);
    for (int i = 0; i < 3; ++i) { ImGui::GetIO().AddKeyEvent(ImGuiKey_RightArrow, true); f.Frame(); ImGui::GetIO().AddKeyEvent(ImGuiKey_RightArrow, false); f.Settle(); }
    check("value slider: keyboard right arrow is exactly +1 FPS", f.shown == "63 FPS");
    ImGui::GetIO().AddKeyEvent(ImGuiKey_RightArrow, true); f.Frame({}, true); ImGui::GetIO().AddKeyEvent(ImGuiKey_RightArrow, false); f.Settle();
    check("value slider: Shift+right is exactly +10 FPS", f.shown == "73 FPS");
    f.Tap(B);
    f.first = 60;  // frame generation on: 120 ... 360
    f.last = 300;
    f.index = 60;
    f.Settle();
    f.Tap(A);
    f.Tap(Left);
    check("value slider: frame generation range stops at 120 FPS", f.shown == "120 FPS");
    f.index = 299;
    f.Settle();
    f.Tap(Right);
    f.Tap(Right);
    check("value slider: frame generation range stops at 360 FPS, no Unlimited", f.shown == "360 FPS");
    f.Tap(B);
  }
  {  // G6-P199 (D-424): the engine's FORCED row: V-Sync off while Frame Generation is above 120 FPS
    std::string text = "R3HD_LAUNCHER_MODEL\t5\n";
    text += "SETTING\tdisplay_vsync\tdisplay\tpreference\tplatform\tV-Sync\thelp\t\toff\toff\ton\n";
    text += "VALUE\tdisplay_vsync\toff\tOff\nVALUE\tdisplay_vsync\ton\tOn\n";
    text += "FORCED\tdisplay_vsync\toff\tframe_gen\ton\tframe_rate_limit\t121\t360\tV-Sync note\n";
    text += "SETTING\tframe_rate_limit\tdisplay\tpreference\tenhancement\tFrame Rate Limit\thelp\t\t60\t60\t165\n";
    for (int v = 60; v <= 360; ++v)
      text += "VALUE\tframe_rate_limit\t" + std::to_string(v) + "\t" + std::to_string(v) + " FPS\n";
    text += "VALUE\tframe_rate_limit\tunlimited\tUnlimited\n";
    text += "SETTING\tframe_gen\tdisplay\tpreference\tenhancement\tFrame Generation\thelp\t\toff\toff\ton\n";
    text += "VALUE\tframe_gen\toff\tOff\nVALUE\tframe_gen\ton\tOn\nEND\n";
    const auto m = r3hd_pcset::ParseModel(text);
    check("forced row: parsed", m.ok && m.settings[0].forced_value == "off" && m.settings[0].forced_when_key == "frame_gen" &&
                                    m.settings[0].forced_within_key == "frame_rate_limit" && m.settings[0].forced_from == "121" &&
                                    m.settings[0].forced_to == "360" && m.settings[0].forced_note == "V-Sync note");
    const auto forced = [&](const char* fg, const char* limit) {
      std::map<std::string, std::string> v{{"display_vsync", "on"}, {"frame_gen", fg}, {"frame_rate_limit", limit}};
      return r3hd_pcset::ForcedApplies(m, v, m.settings[0]);
    };
    check("forced: FG on at 121, 165, 237 and 360 FPS turns V-Sync off",
          forced("on", "121") && forced("on", "165") && forced("on", "237") && forced("on", "360"));
    check("forced: FG on at 120 (and the stored 60 / Unlimited that run as 120) keeps V-Sync the person's choice",
          !forced("on", "120") && !forced("on", "60") && !forced("on", "unlimited"));
    check("forced: FG off never forces V-Sync", !forced("off", "165") && !forced("off", "360") && !forced("off", "unlimited"));
    check("forced: a setting without a FORCED row is never forced",
          !r3hd_pcset::ForcedApplies(m, {{"frame_gen", "on"}, {"frame_rate_limit", "165"}}, m.settings[1]));
  }
  const char* home = std::getenv("R3HD_PCSET_NAV_HOME");
  using S = r3hd_live_apply::State;
  {  // no installation: the session's own options work and nothing is saved
    LiveFixture f({}, {{"display", "windowed"}, {"mouse_camera", "off"}});
    f.Frame();
    rex::cvar::SetFlagByName("fullscreen", "true");  // the fullscreen key: the session is not told
    check("live: a display mode changed by its key is read back", f.Now("display") == "fullscreen");
    f.session.Apply({{"display", "windowed"}}, "test");
    check("live: and can be changed back", rex::cvar::GetFlagByName("fullscreen") == "false" && f.Now("display") == "windowed");
    f.panel->HiddenTest("choose", "mouse_camera", "on");
    f.panel->HiddenTest("apply", "", "");
    f.Frame();
    check("live: Apply reaches the runtime's own setting",
          rex::cvar::GetFlagByName("mnk_mouse") == "true" && f.State("mouse_camera") == S::kApplied);
    check("live: Apply leaves a display mode that changed outside the panel alone", f.Now("display") == "windowed");
    rex::cvar::SetFlagByName("mnk_mouse", "false");
  }
  if (home) {
    r3hd_pcset::Engine engine;
    engine.home = r3hd_pcset::Widen(home);
    engine.python = r3hd_pcset::Widen(std::getenv("R3HD_PCSET_NAV_PYTHON"));
    engine.tools = r3hd_pcset::Widen(std::getenv("R3HD_PCSET_NAV_TOOLS"));
    // Launched with HUD toggle off and V-Sync off, as the saved settings say; the stick deadzone from a launch parameter.
    LiveFixture f(engine, {{"hud_toggle", "off"}, {"display_vsync", "off"}, {"frame_gen", "off"}, {"frame_rate_limit", "60"},
                           {"controller_left_deadzone", "30"}, {"controller_prompts", "auto"}, {"discord_presence", "on"},
                           {"beam_color", "restored"}, {"window_size", "auto"}, {"display", "windowed"}});
    check("panel: the installation's model loads", f.Wait());
    f.panel->HiddenTest("choose", "hud_toggle", "f5");
    f.panel->HiddenTest("choose", "discord_presence", "off");
    f.panel->HiddenTest("choose", "game_language", "fr");
    check("panel: a choice acts only after Apply", !f.hud && f.Now("hud_toggle") == "off");
    f.panel->HiddenTest("apply", "", "");
    check("panel: Apply acts at once, before the file is written", f.hud && f.discord == 1 && f.Now("hud_toggle") == "f5");
    check("panel: a key for the next start says so and changes nothing",
          f.State("game_language") == S::kRestart && f.Now("game_language") != "fr");
    check("panel: saved", f.Wait() && f.panel->Saved("hud_toggle") == "f5" && f.panel->Saved("game_language") == "fr" &&
                              f.panel->Saved("discord_presence") == "off");
    // G6-P227 acceptance 1 (E-728): after Apply and the reload, without reopening, the rows show what now runs. The
    // panel used to keep the values it opened with (Editor::ReadLive), so this showed Off until it was opened again.
    check("panel: after Apply the row shows the new value without reopening",
          f.panel->Shown("hud_toggle") == "f5" && f.panel->Shown("discord_presence") == "off");
    // The fixture runs V-Sync off against the saved HD+ On, as a launch parameter would: saved and running differ at the
    // same revision, which is not a change from the launcher.
    check("panel: its own Apply is not a change from the launcher", f.panel->SavedDiffers() && !f.panel->LauncherChanged());
    f.panel->HiddenTest("choose", "hud_toggle", "off");
    f.panel->HiddenTest("apply", "", "");
    check("panel: a second Apply acts and shows too", f.Wait() && f.Now("hud_toggle") == "off" &&
                                                         f.panel->Shown("hud_toggle") == "off" && f.panel->Saved("hud_toggle") == "off");
    f.panel->HiddenTest("choose", "hud_toggle", "f5");
    f.panel->HiddenTest("apply", "", "");
    check("panel: and a third", f.Wait() && f.Now("hud_toggle") == "f5" && f.panel->Shown("hud_toggle") == "f5" &&
                                    !f.panel->LauncherChanged());
    check("panel: a consumer that has not asked is not called applied", f.State("hud_toggle") == S::kWaiting);
    r3hd_live::Env("R3HD_HUD_TOGGLE");
    check("panel: applied once it asked", f.State("hud_toggle") == S::kApplied);

    // G6-P243 (D-467): the rendering resolution through the panel. The renderer is this test: it reads the wanted scale
    // from the live table as r3hd_rescale.h does, and answers with the scale that runs or with a reason.
    auto& runs = r3hd_live::Shared().draw_scale_x2;
    runs.store(2u << 16 | 2u);
    f.panel->HiddenTest("choose", "render_scale", "2");
    check("resolution: a choice acts only after Apply", f.posted.empty() && f.Now("render_scale") != "2");
    f.panel->HiddenTest("apply", "", "");
    check("resolution: Apply posts one change and publishes nothing before it runs",
          f.posted.size() == 1 && r3hd_live::Peek("R3HD_DRAW_SCALE").empty());
    f.Post();
    check("resolution: published for the renderer, not called applied before it answers",
          r3hd_live::Peek("R3HD_DRAW_SCALE") == "2x2" && f.State("render_scale") == S::kWaiting);
    runs.store(4u << 16 | 4u);
    check("resolution: the renderer took it", std::string(r3hd_live::Env("R3HD_DRAW_SCALE").c_str()) == "2x2" &&
                                                  f.State("render_scale") == S::kApplied);
    check("resolution: saved and shown", f.Wait() && f.panel->Saved("render_scale") == "2" && f.panel->Shown("render_scale") == "2");
    f.panel->HiddenTest("choose", "render_scale", "3");
    f.panel->HiddenTest("apply", "", "");
    f.Post();
    r3hd_live::Env("R3HD_DRAW_SCALE");
    r3hd_live::Fail("R3HD_DRAW_SCALE", "memory");
    check("resolution: refused by the renderer, the one before is named with the reason",
          f.Now("render_scale") == "2" && f.State("render_scale") == S::kFailed &&
              f.session.StatusFor("render_scale").reason == "memory");
    check("resolution: the row shows what runs", f.Wait() && f.panel->Shown("render_scale") == "2");
    f.panel->HiddenTest("choose", "render_scale", "1");
    f.panel->HiddenTest("apply", "", "");
    f.Post();
    runs.store(2u << 16 | 2u);
    r3hd_live::Env("R3HD_DRAW_SCALE");
    check("resolution: the next choice works after a refusal", f.Wait() && f.Now("render_scale") == "1" &&
                                                                   f.State("render_scale") == S::kApplied && f.posted.empty());

    // Rapid changes are one reconnection; without a presenter it fails, everything returns and the panel shows it.
    f.panel->HiddenTest("choose", "display_vsync", "on");
    f.panel->HiddenTest("apply", "", "");
    f.session.Apply({{"frame_rate_limit", "144"}}, "test");
    f.session.Apply({{"frame_gen", "on"}}, "test");
    check("presentation: one reconnection is posted for three choices", f.posted.size() == 1 && f.State("display_vsync") == S::kWaiting);
    check("presentation: nothing is published before it runs", r3hd_live::Peek("R3HD_DISPLAY_VSYNC") != "on");
    f.Post();
    check("presentation: a failure is taken back completely",
          f.Now("display_vsync") == "off" && f.Now("frame_rate_limit") == "60" && f.Now("frame_gen") == "off" &&
              r3hd_live::Peek("R3HD_EXP_FRAMEGEN").empty() && r3hd_live::Peek("R3HD_DISPLAY_VSYNC") != "on" &&
              f.State("display_vsync") == S::kFailed && f.State("frame_gen") == S::kFailed);
    check("presentation: the panel shows what runs after the failure", f.Wait() && f.panel->Shown("display_vsync") == "off");
    // G6-P227 acceptance 3 (E-728): the saved V-Sync differs from what runs after the failure, but this session saved it,
    // so the launcher's changes are not offered (they used to be: "Use the saved settings now").
    check("panel: a failure after its own Apply offers no launcher changes", f.panel->SavedDiffers() && !f.panel->LauncherChanged());

    // The launcher saves the HUD key while the game runs: offered once the panel is opened again.
    {
      std::string out;
      DWORD code = 1;
      r3hd_pcset::RunEngine(engine, {L"set-preferences", L"--set", L"hud_toggle=off"}, out, code);
      check("launcher: the Settings app's save", code == 0);
    }
    f.Close();
    f.Open(engine);
    check("panel: reopened", f.Wait() && f.panel->LauncherChanged() && f.panel->Shown("hud_toggle") == "f5");
    // An edit that is not applied is kept: Apply Changes from Launcher does not overwrite it.
    f.panel->HiddenTest("choose", "discord_presence", "on");
    f.panel->HiddenTest("usesaved", "", "");
    check("panel: the launcher's HUD key is in use, the display mode is not touched",
          !f.hud && f.Now("hud_toggle") == "off" && f.Now("display") == "windowed");
    check("panel: the person's own edit is kept, not applied", f.panel->Shown("discord_presence") == "on" &&
                                                                  f.Now("discord_presence") == "off");
    check("panel: and the launcher's changes are not offered again", !f.panel->LauncherChanged());
    {
      // G6-P228 (D-457): with frame generation on, the row says what the generator reports, not only that it is applied.
      r3hd_live_apply::Session on;
      r3hd_live_apply::Session::Hooks hooks;
      hooks.later = [](std::function<void()>) {};
      on.Start({{"frame_gen", "on"}, {"frame_rate_limit", "120"}}, hooks);
      r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kDisplayLimit);
      const auto stopped = on.StatusFor("frame_gen");
      r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kActive);
      check("frame generation: a stopped generator is not called applied",
            stopped.reason == "display_limit" && on.StatusFor("frame_gen").reason == "active" &&
                on.StatusFor("display_vsync").reason.empty() && f.session.StatusFor("frame_gen").reason != "active");
      r3hd_live::ReportFrameGen(r3hd_live::FrameGen::kOff);
      on.Close();
    }
    f.Post();
    f.session.Close();
    const size_t before = f.posted.size();
    f.session.Apply({{"hud_toggle", "f5"}}, "test");  // the launcher's Off is in use
    check("session: nothing acts after shutdown", f.Now("hud_toggle") == "off" && f.posted.size() == before);
  }
  std::printf("R3HD_PCSET_NAV_TEST %s %d/%d\n", failures ? "FAIL" : "PASS", checks - failures, checks);
  return failures ? 1 : 0;
}
