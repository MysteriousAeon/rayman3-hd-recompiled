// G6-P227 (D-453): the in-game settings page without a window: the real page, the real engine on a synthetic home, the real live
// session, real ImGui layout. Synthetic inputs only: no SDL initialization, device, desktop event, renderer or game.
//   R3HD_PCSET_NAV_HOME / _PYTHON / _TOOLS name the synthetic home, the Python and the tools folder.
#include <rex/r3hd_pcset_nav.h>
#include "m2_host/r3hd_settings_page.h"
#include "m2_host/r3hd_live_session.h"
#include <chrono>
#include <cstdio>
#include <set>
#include <string>
#include <vector>

namespace rex::ui {
ImGuiDialog::ImGuiDialog(ImGuiDrawer* drawer) : imgui_drawer_(drawer) {}
ImGuiDialog::~ImGuiDialog() = default;
void ImGuiDialog::Close() { has_close_pending_ = true; }
void ImGuiDialog::Draw() {
  OnDraw(ImGui::GetIO());
  if (has_close_pending_) { OnClose(); delete this; }
}
}  // namespace rex::ui

using namespace r3hd_pcset;

namespace {
int checks = 0, failures = 0;
void Check(const std::string& name, bool ok) {
  ++checks;
  if (!ok) { ++failures; std::printf("FAIL %s\n", name.c_str()); }
}

struct Fixture {
  ImGuiContext* context = ImGui::CreateContext();
  r3hd_live_apply::Session session;
  std::vector<std::function<void()>> posted;
  Page* page = nullptr;
  Page::Options options;
  int closed = 0;
  std::vector<std::vector<std::pair<std::string, std::string>>> inputs;

  explicit Fixture(r3hd_live_apply::Values launch) {
    ImGui::SetCurrentContext(context);
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.DisplaySize = ImVec2(1280, 720);
    io.DeltaTime = 1.0f / 60.0f;
    io.BackendFlags |= ImGuiBackendFlags_HasGamepad;  // as GamepadNavigation::Update does while the page is open
    LoadPageFonts(io.Fonts, options.fonts);
    unsigned char* pixels;
    int w, h;
    io.Fonts->GetTexDataAsAlpha8(&pixels, &w, &h);
    std::printf("atlas %dx%d\n", w, h);
    r3hd_live_apply::Session::Hooks hooks;
    hooks.hud = [](bool) {};
    hooks.discord = [] {};
    hooks.later = [this](std::function<void()> f) { posted.push_back(std::move(f)); };
    rex::cvar::SetFlagByName("fullscreen", "false");  // the runtime's own default is full screen
    session.Start(std::move(launch), std::move(hooks));
  }
  ~Fixture() {
    if (page) delete page;
    ImGui::DestroyContext(context);
  }
  void Open(const Engine& engine, bool gameplay = true) {
    Host host;
    host.closed = [this] { page = nullptr; ++closed; };
    host.values = [this] { return session.values(); };
    host.apply = [this](const r3hd_live_apply::Values& v) { session.Apply(v, "test"); };
    host.apply_input = [this](const std::vector<std::pair<std::string, std::string>>& r) { inputs.push_back(r); };
    host.input_differs = [](const std::pair<std::string, std::string>&) { return false; };
    host.status = [this](const std::string& k) { return session.StatusFor(k); };
    host.late_changes = [this] { return session.late_changes(); };
    options.gameplay = gameplay;
    page = new Page(nullptr, host, engine, options);
  }
  void Frame() {
    ImGui::NewFrame();
    if (page) page->Draw();
    ImGui::Render();
  }
  void Frames(int n) { for (int i = 0; i < n; ++i) Frame(); }
  bool Wait() {
    for (int i = 0; i < 3000; ++i) {
      Frame();
      if (!page || !page->BusyNow()) { Frames(2); return true; }
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    return false;
  }
  void Key(ImGuiKey key, int hold = 2) {
    ImGui::GetIO().AddKeyEvent(key, true);
    Frames(hold);
    ImGui::GetIO().AddKeyEvent(key, false);
    Frames(2);
  }
  void Pad(uint16_t mask) {
    NavPad p;
    p.buttons = mask;
    GamepadNavigation::Feed(ImGui::GetIO(), p);
    Frames(2);
    GamepadNavigation::Feed(ImGui::GetIO(), {});
    Frames(2);
  }
  void Click(ImVec2 at) {
    auto& io = ImGui::GetIO();
    io.AddMousePosEvent(at.x, at.y);
    Frames(2);
    io.AddMouseButtonEvent(0, true);
    Frames(2);
    io.AddMouseButtonEvent(0, false);
    Frames(2);
  }
  // The middle of a text that was drawn last.
  bool Find(const std::string& what, const std::string& text, ImVec2* at) {
    std::vector<Page::Drawn> drawn;
    page->record = &drawn;
    Frame();
    page->record = nullptr;
    for (const auto& d : drawn)
      if (d.what == what && (text.empty() || d.text == text)) {
        *at = ImVec2((d.box.min.x + d.box.max.x) * 0.5f, (d.box.min.y + d.box.max.y) * 0.5f);
        return true;
      }
    return false;
  }
  bool FocusRow(const std::string& id) {
    for (int i = 0; i < 80 && page->FocusId() != id; ++i) Key(ImGuiKey_DownArrow);
    for (int i = 0; i < 80 && page->FocusId() != id; ++i) Key(ImGuiKey_UpArrow);
    return page->FocusId() == id;
  }
};
}  // namespace

int main(int argc, char** argv) {
  Engine engine;
  engine.home = Widen(std::getenv("R3HD_PCSET_NAV_HOME"));
  engine.python = Widen(std::getenv("R3HD_PCSET_NAV_PYTHON"));
  engine.tools = Widen(std::getenv("R3HD_PCSET_NAV_TOOLS"));
  const std::string lang = argc > 1 ? argv[1] : "en";
  const r3hd_live_apply::Values launch{{"hud_toggle", "off"}, {"display_vsync", "off"}, {"frame_gen", "off"},
                                       {"frame_rate_limit", "60"}, {"controller_prompts", "auto"}, {"discord_presence", "on"},
                                       {"window_size", "auto"}, {"display", "windowed"}};
  {  // the language of this run, as the Settings app saves it
    std::string out;
    DWORD code = 1;
    RunEngine(engine, {L"set-option", L"--set", Widen("ui_language=" + lang)}, out, code);
    Check("the Settings language is set", code == 0);
  }
  Fixture f(launch);

  // ------------------------------------------------------------------- a held press never acts; every setting once --
  ImGui::GetIO().AddKeyEvent(ImGuiKey_GamepadFaceDown, true);
  ImGui::GetIO().AddKeyEvent(ImGuiKey_Enter, true);
  f.Open(engine);
  Check("the installation's model loads", f.Wait());
  f.Frames(30);
  Check("the press that opened the page does nothing while it is held", f.page->AreaIndex() == 0);
  ImGui::GetIO().AddKeyEvent(ImGuiKey_GamepadFaceDown, false);
  ImGui::GetIO().AddKeyEvent(ImGuiKey_Enter, false);
  f.Frames(4);
  Check("nor when it is released", f.page->AreaIndex() == 0 && f.page->CategoryIndex() == 0);

  std::map<std::string, int> seen;
  for (int c = 0; c < int(Category::kCount); ++c) {
    f.page->Go(Category(c), Sub::kNone);
    f.Frame();
    for (const auto& id : f.page->RowIds()) ++seen[id];
  }
  f.page->Go(Category::kGraphics, Sub::kCorrections);
  f.Frame();
  for (const auto& id : f.page->RowIds()) ++seen[id];
  const Model model = [&] {
    std::string out;
    DWORD code = 1;
    RunEngine(engine, {L"launcher-model"}, out, code);
    return ParseModel(out);
  }();
  Check("the engine's model is complete", model.ok && model.settings.size() > 20 && model.key_inputs.size() > 10 &&
                                              model.pad_actions.size() > 5 && model.presets.size() == 3);
  for (const auto& s : model.settings) Check("shown exactly once: " + s.key, seen[s.key] == 1);
  Check("the Settings language is shown once", seen["ui_language"] == 1);
  Category place;
  for (const auto& s : model.settings)
    if (s.scope == "preference") Check("has its own place: " + s.key, PlaceOf(s.key, &place));

  // ------------------------------------------------------------------------------------------- layout, every page --
  struct View { float w, h; };
  size_t texts = 0;
  for (View v : {View{1280, 720}, View{1280, 800}, View{1920, 1080}, View{1920, 1200}, View{2560, 1440}, View{3840, 2160}, View{1720, 720}, View{2560, 1080}, View{3440, 1440}, View{3840, 1600}, View{2560, 720}, View{5120, 1440}, View{1024, 768}, View{640, 480}}) {
    ImGui::GetIO().DisplaySize = ImVec2(v.w, v.h);
    for (int c = 0; c < int(Category::kCount); ++c)
      for (Sub sub : {Sub::kNone, Sub::kCorrections, Sub::kKeys, Sub::kPad, Sub::kMods}) {
        if (sub == Sub::kCorrections && c != int(Category::kGraphics)) continue;
        if (sub == Sub::kKeys && c != int(Category::kKeyboard)) continue;
        if (sub == Sub::kPad && c != int(Category::kController)) continue;
        if (sub == Sub::kMods && c != int(Category::kAdvanced)) continue;
        f.page->Go(Category(c), sub);
        f.Wait();
        const size_t rows = f.page->RowIds().size();
        for (size_t i = 0; i <= rows; ++i) {
          std::vector<Page::Drawn> drawn;
          f.page->record = &drawn;
          f.Frame();
          f.page->record = nullptr;
          const Page::Area2 screen{ImVec2(0, 0), ImVec2(v.w, v.h)};
          for (const auto& d : drawn) {
            ++texts;
            const bool row = d.what == "label" || d.what == "value" || d.what == "header" || d.what == "text";  // scrolled
            if (!d.room.Holds(d.box) || (!row && !screen.Holds(d.box)))
              Check("fits " + std::to_string(int(v.w)) + "x" + std::to_string(int(v.h)) + " " + d.what + ": " + d.text.substr(0, 60), false);
          }
          f.Key(ImGuiKey_DownArrow, 1);
        }
      }
  }
  Check("the layout was looked at", texts > 5000);
  std::printf("texts %zu\n", texts);
  ImGui::GetIO().DisplaySize = ImVec2(1280, 720);
  if (lang != "en") {
    std::printf("SETTINGS_PAGE %s checks=%d failures=%d\n", failures ? "FAIL" : "PASS", checks, failures);
    return failures ? 1 : 0;
  }

  // ------------------------------------------------------------------------------------ keyboard, pad and mouse --
  const auto reopen = [&] {
    if (f.page) { delete f.page; f.page = nullptr; }
    f.Open(engine);
    f.Wait();
    f.Frames(12);
  };
  reopen();
  for (int i = 0; i < 3; ++i) f.Key(ImGuiKey_DownArrow);
  Check("keyboard: down moves through the categories", f.page->CategoryIndex() == 3);
  f.Key(ImGuiKey_PageUp);
  Check("keyboard: Page Up is the previous category", f.page->CategoryIndex() == 2);
  f.Key(ImGuiKey_Enter);
  Check("keyboard: Enter goes to the rows", f.page->AreaIndex() == 1 && !f.page->FocusId().empty());
  Check("keyboard: to a row", f.FocusRow("gameplay_subtitles"));
  // D-549: gameplay_subtitles defaults to "all" (last option) in HD+, so LeftArrow changes to "original" and RightArrow restores it.
  f.Key(ImGuiKey_LeftArrow);
  Check("a choice is a change", f.page->HasChanges());
  f.Key(ImGuiKey_RightArrow);
  Check("and back is none", !f.page->HasChanges());
  f.Key(ImGuiKey_Escape);
  Check("Esc leaves the rows first", f.page && f.page->AreaIndex() == 0);
  f.Key(ImGuiKey_Escape);
  Check("and then the page", !f.page && f.closed == 1);

  reopen();
  f.Pad(8);  // right: to the rows of Display
  Check("pad: right goes to the rows", f.page->AreaIndex() == 1);
  f.Pad(0x2000);
  f.Pad(0x2000);
  Check("pad: B twice closes the page", !f.page);

  reopen();
  ImVec2 at;
  Check("mouse: the category is there", f.Find("category", "Controller", &at));
  f.Click(at);
  Check("mouse: a click chooses the category", f.page->CategoryIndex() == int(Category::kController));
  Check("mouse: the link is there", f.Find("label", "Controller buttons", &at));
  f.Click(at);
  Check("mouse: a click opens the sub page", f.page->SubIndex() == int(Sub::kPad));
  Check("mouse: the way back is there", f.Find("subpage", "", &at));
  f.Click(at);
  Check("mouse: and goes back to its link", f.page->SubIndex() == 0 && f.page->FocusId() == "link:pad");

  // ------------------------------------------------------------------------------- leaving with changes; applying --
  reopen();
  f.page->Go(Category::kGraphics, Sub::kNone);
  const std::string saved_hud = f.page->Saved("hud_toggle");  // another test may have saved it before
  Check("to the HUD key", f.FocusRow("hud_toggle"));
  f.Key(ImGuiKey_RightArrow);
  f.page->RequestClose();
  f.Frames(2);
  Check("leaving with a change asks", f.page && f.page->ModalIndex() == 1);
  f.Key(ImGuiKey_Escape);
  Check("Esc stays and keeps the change", f.page && f.page->ModalIndex() == 0 && f.page->HasChanges());
  f.page->RequestClose();
  f.Frames(2);
  f.Key(ImGuiKey_RightArrow);
  f.Key(ImGuiKey_Enter);
  Check("Discard leaves", !f.page);
  Check("and nothing was applied", r3hd_live_apply::At(f.session.values(), "hud_toggle") == "off");
  reopen();
  Check("nor saved", f.page->Saved("hud_toggle") == saved_hud);
  f.page->Go(Category::kGraphics, Sub::kNone);
  f.FocusRow("hud_toggle");
  f.Key(ImGuiKey_RightArrow);
  f.page->RequestClose();
  f.Frames(2);
  f.Key(ImGuiKey_Enter);
  Check("Apply applies at once", r3hd_live_apply::At(f.session.values(), "hud_toggle") == "f5");
  f.Wait();
  Check("and leaves once it is saved", !f.page);
  reopen();
  Check("saved", f.page->Saved("hud_toggle") == "f5");

  // ------------------------------------------------------------------------------- profiles and corrections, maps --
  f.page->Go(Category::kGraphics, Sub::kNone);
  const std::string before = f.page->Preset();
  Check("to the profile", f.FocusRow("preset"));
  while (f.page->Preset() != "vanilla") f.Key(ImGuiKey_LeftArrow);
  const auto all = [&](bool hd) {
    for (const auto& s : model.settings)
      if (s.scope != "preference" && f.page->Shown(s.key) != (hd ? s.hdplus : s.vanilla)) return false;
    return true;
  };
  Check("Vanilla sets every correction to its own value", all(false) && f.page->Shown("red_correction") == "original");
  Check("Vanilla has seamless music too (D-457)", f.page->Shown("seamless_loops") == "seamless");
  f.Key(ImGuiKey_RightArrow);
  Check("HD+ sets every correction", f.page->Preset() == "hdplus" && all(true));
  Check("HD+ has seamless music", f.page->Shown("seamless_loops") == "seamless");
  f.page->Go(Category::kGraphics, Sub::kCorrections);
  Check("to a correction", f.FocusRow("seamless_loops"));
  f.Key(ImGuiKey_LeftArrow);
  Check("a correction of its own makes it Custom", f.page->Preset() == "custom" && f.page->Shown("seamless_loops") == "original");
  f.Key(ImGuiKey_F10);
  const bool saved_whole = f.Wait();
  Check("saved as a whole", saved_whole && !f.page->Failed() && !f.page->HasChanges());
  reopen();
  Check("Custom on HD+ is read back", f.page->Preset() == "custom" && f.page->Saved("seamless_loops") == "original" && !f.page->HasChanges());
  Check("and the preference that was saved before is kept", f.page->Saved("hud_toggle") == "f5");

  f.page->Go(Category::kKeyboard, Sub::kKeys);
  std::string input;
  for (const auto& i : model.key_inputs)
    if (input.empty() && !i.hidden) input = i.id;
  Check("to a key", f.FocusRow("key:" + input));
  const std::string was = f.page->KeyOf(input, 0);
  f.Key(ImGuiKey_Enter);
  Check("Enter asks for a key", f.page->Capturing());
  f.Key(ImGuiKey_F4);
  Check("a reserved key is refused and it still asks", f.page->Capturing() && f.page->KeyOf(input, 0) == was);
  f.Key(ImGuiKey_Escape);
  Check("Esc cancels", !f.page->Capturing() && f.page->KeyOf(input, 0) == was && !f.page->HasChanges());
  f.Key(ImGuiKey_Enter);
  f.Key(ImGuiKey_Keypad7);
  Check("a free key is taken", !f.page->Capturing() && f.page->KeyOf(input, 0) == "Numpad7");
  f.Key(ImGuiKey_Enter);
  f.page->HostMouseButton("MMB");
  f.Frames(2);
  Check("a mouse button the drawer does not pass is taken", f.page->KeyOf(input, 0) == "MMB");
  f.page->Go(Category::kController, Sub::kPad);
  const std::string first = model.pad_actions[0].input, pad_before = f.page->PadOf(first);
  Check("to a button", f.FocusRow("pad:" + first));
  f.Key(ImGuiKey_RightArrow);
  const std::string pad_after = f.page->PadOf(first);
  std::set<std::string> buttons;
  for (const auto& a : model.pad) buttons.insert(f.page->PadOf(a.first));
  Check("buttons swap and the map stays complete", pad_after != pad_before && buttons.size() == model.pad.size());
  const size_t told = f.inputs.size();
  f.Key(ImGuiKey_F10);
  const bool maps_wait = f.Wait();
  Check("the maps are saved", maps_wait && !f.page->Failed() && !f.page->HasChanges());
  Check("and then given to the running game", f.inputs.size() > told && !f.inputs.back().empty());
  reopen();
  Check("the maps are read back", f.page->PadOf(first) == pad_after && f.page->KeyOf(input, 0) != was);
  Check("and the profile is still Custom", f.page->Preset() == "custom");

  // --------------------------------------------------------------------- how busy the graphics card is (G6-P286) --
  f.page->Go(Category::kGraphics, Sub::kNone);
  f.Wait();
  Check("the resolution's row", f.FocusRow("render_scale"));
  Check("nothing is said before the renderer has measured", f.page->Load("render_scale").empty());
  {
    auto& live = r3hd_live::Shared();
    live.picture_us = 16000, live.gpu_us = 8000, live.video_used_mb = 1536, live.video_budget_mb = 8192;
    const std::string load = f.page->Load("render_scale");
    Check("the card's part and its memory " + load, load.find("50") != std::string::npos && load.find("1.5") != std::string::npos && load.find("8.0") != std::string::npos);
    Check("only where it helps", f.page->Load("brightness").empty() && !f.page->Load("msaa").empty());
    f.Frames(3);
    live.picture_us = live.gpu_us = live.video_used_mb = live.video_budget_mb = 0;
  }

  // ---------------------------------------------------------------------------------- a kept mod list (G6-P282) --
  f.page->Go(Category::kAdvanced, Sub::kMods);
  for (int i = 0; i < 400 && !f.FocusRow("act:list2"); ++i) { f.Wait(); f.Frames(2); }
  Check("the kept list is offered", f.page->FocusId() == "act:list2");
  Check("nothing has changed yet", !f.page->HasChanges());
  f.Key(ImGuiKey_Enter);
  const auto order = [&] {
    std::string s;
    for (const auto& m : f.page->Mods()) s += m.id + (m.enabled ? "+" : "-");
    return s;
  };
  Check("it brings its mods, its order and the others off " + order(), order() == "two+one-three-" && f.page->HasChanges());
  f.Key(ImGuiKey_F10);
  Check("it is saved", f.Wait() && !f.page->Failed() && !f.page->HasChanges() && order() == "two+one-three-");

  // ------------------------------------------------------------------------------ no installation: this session only --
  delete f.page;
  f.page = nullptr;
  f.Open({});
  f.Frames(12);
  std::set<std::string> session_rows;
  for (int c = 0; c < int(Category::kCount); ++c) {
    f.page->Go(Category(c), Sub::kNone);
    f.Frame();
    for (const auto& id : f.page->RowIds()) session_rows.insert(id);
  }
  Check("without an installation the session's settings are shown", session_rows.count("display") && session_rows.count("mouse_camera"));
  Check("but no profile, maps or mods", !session_rows.count("preset") && !session_rows.count("link:keys") &&
                                            !session_rows.count("link:pad") && !session_rows.count("link:mods"));
  Check("and show what the session runs", f.page->Shown("display") == "windowed" && f.page->Saved("display") == "windowed" &&
                                              !f.page->HasChanges());
  f.page->Go(Category::kKeyboard, Sub::kNone);
  const std::string from = f.page->FocusId();
  f.page->HiddenAct("down");
  f.Frames(4);
  Check("the hidden runs' actions move the focus", !from.empty() && f.page->FocusId() != from);
  reopen();

  // --------------------------------------------------------------------------------------------- many openings --
  const int closed = f.closed;
  for (int i = 0; i < 20; ++i) {
    f.page->RequestClose();
    f.Frames(2);
    Check("closes", !f.page);
    f.Open(engine);
    f.Wait();
  }
  Check("closed once for every opening", f.closed == closed + 20);

  std::printf("SETTINGS_PAGE %s checks=%d failures=%d\n", failures ? "FAIL" : "PASS", checks, failures);
  return failures ? 1 : 0;
}
