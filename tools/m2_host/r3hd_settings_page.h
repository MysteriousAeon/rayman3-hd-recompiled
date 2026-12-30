// G6-P227 (D-453): the in-game settings page. It opens from the game's own Help & Options menu ("PC Settings",
// r3hd_settings_menu.h) and with F4, and it is the F4 panel's Editor (r3hd_pc_settings.h) with another face: the same
// model, the same live session, the same writer. This file holds the pages, the input and the drawing; no setting,
// default or rule of its own, no guest memory, nothing of the game's artwork.
//
// Input: one set of actions (Act) from the keyboard, any controller and the mouse; nothing here uses ImGui's own
// navigation. Nothing acts before every key or button that was held when the page opened has been released once.
// Sizes are in units of 1/720 of the window's height, so the layout is the same at every resolution.
#pragma once
#include <array>
#include <deque>
#include <filesystem>
#include <initializer_list>
#include <set>
#include "r3hd_pc_settings.h"

namespace r3hd_pcset {

// Fonts baked at several sizes (OnConfigureFonts); the smallest one that is not enlarged is used.
struct PageFonts {
  std::vector<ImFont*> body, title;
};
// The first file that exists, at every size. English and Turkish, and the signs in their texts.
inline bool LoadPageFont(ImFontAtlas* atlas, std::vector<ImFont*>& out, const std::vector<std::string>& files,
                         std::initializer_list<float> sizes) {
  static constexpr ImWchar ranges[] = {0x0020, 0x00FF, 0x011E, 0x011F, 0x0130, 0x0131, 0x015E, 0x015F,
                                       0x2013, 0x2014, 0x2018, 0x201E, 0x2026, 0x2026, 0};
  for (const auto& file : files) {
    std::error_code error;
    if (!std::filesystem::is_regular_file(file, error)) continue;
    for (float size : sizes)
      if (ImFont* font = atlas->AddFontFromFileTTF(file.c_str(), size, nullptr, ranges)) out.push_back(font);
    if (!out.empty()) return true;
  }
  return false;
}
// Without any of these files the page uses the panel's font, enlarged.
inline void LoadPageFonts(ImFontAtlas* atlas, PageFonts& fonts) {
#if defined(_WIN32)
  const char* windir = std::getenv("WINDIR");
  const std::string dir = std::string(windir ? windir : "C:\\Windows") + "\\Fonts\\";
  const std::vector<std::string> body{dir + "segoeui.ttf", dir + "tahoma.ttf", dir + "arial.ttf"},
      title{dir + "segoeuib.ttf", dir + "tahomabd.ttf", dir + "arialbd.ttf"};  // E-728: sans, no serif headings
#else
  const std::vector<std::string> body{
      "/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
      "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
      "/usr/share/fonts/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
      "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
      "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"},
      title{"/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/noto/NotoSans-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"};
#endif
  LoadPageFont(atlas, fonts.body, body, {20.0f, 28.0f, 40.0f, 56.0f});
  LoadPageFont(atlas, fonts.title, title, {24.0f, 36.0f, 52.0f, 72.0f});
  REXLOG_INFO("R3HD page fonts body={} title={}", fonts.body.size(), fonts.title.size());
}

enum class Category { kDisplay, kGraphics, kAudio, kController, kKeyboard, kAdvanced, kCount };
enum class Sub { kNone, kCorrections, kKeys, kPad, kMods };
struct Placed {
  const char* key;
  Category category;
};
// Where each setting is shown. A correction is always on the Corrections page; a setting that is not named here is
// shown under Advanced (and the layout test fails).
inline constexpr Placed kPlaces[] = {
    {"display", Category::kDisplay},
    {"window_size", Category::kDisplay},
    {"ultrawide", Category::kDisplay},
    {"field_of_view", Category::kDisplay},
    {"display_vsync", Category::kDisplay},
    {"frame_rate_limit", Category::kDisplay},
    {"brightness", Category::kDisplay},
    {"render_scale", Category::kGraphics},
    {"scale_when_slow", Category::kGraphics},
    {"picture_scaling", Category::kGraphics},
    {"msaa", Category::kGraphics},
    {"frame_gen", Category::kGraphics},
    {"hud_toggle", Category::kGraphics},
    {"game_language", Category::kAudio},
    {"ui_language", Category::kAudio},
    {"gameplay_subtitles", Category::kAudio},
    {"subtitle_background", Category::kAudio},
    {"subtitle_size", Category::kAudio},
    {"mono_sound", Category::kAudio},
    {"background_sound", Category::kAudio},
    {"dualsense_speaker", Category::kAudio},
    {"dualsense_speaker_volume", Category::kAudio},
    {"controller_prompts", Category::kController},
    {"controller_camera_sensitivity", Category::kController},
    {"controller_invert_camera", Category::kController},
    {"controller_left_deadzone", Category::kController},
    {"controller_right_deadzone", Category::kController},
    {"controller_vibration", Category::kController},
    {"dualsense_light", Category::kController},
    {"dualsense_trigger", Category::kController},
    {"dualsense_trigger_strength", Category::kController},
    {"mouse_camera", Category::kKeyboard},
    {"mouse_sensitivity", Category::kKeyboard},
    {"mouse_buttons", Category::kKeyboard},
    {"discord_presence", Category::kAdvanced},
    {"diagnostics", Category::kAdvanced},
};
inline bool PlaceOf(const std::string& key, Category* out) {
  for (const auto& p : kPlaces)
    if (key == p.key) {
      *out = p.category;
      return true;
    }
  *out = Category::kAdvanced;
  return false;
}

// The keyboard map's name of a key that ImGui knows (config/controls/keymap.json); "" for one the game cannot read.
inline std::string MapKeyName(ImGuiKey key) {
  if (key >= ImGuiKey_A && key <= ImGuiKey_Z) return std::string(1, char('A' + (key - ImGuiKey_A)));
  if (key >= ImGuiKey_0 && key <= ImGuiKey_9) return std::string(1, char('0' + (key - ImGuiKey_0)));
  if (key >= ImGuiKey_F1 && key <= ImGuiKey_F12) return "F" + std::to_string(1 + (key - ImGuiKey_F1));
  if (key >= ImGuiKey_Keypad0 && key <= ImGuiKey_Keypad9) return "Numpad" + std::to_string(key - ImGuiKey_Keypad0);
  static const std::map<ImGuiKey, const char*> names = {
      {ImGuiKey_Minus, "Minus"}, {ImGuiKey_Equal, "Plus"}, {ImGuiKey_LeftBracket, "LBracket"},
      {ImGuiKey_RightBracket, "RBracket"}, {ImGuiKey_Semicolon, "Semicolon"}, {ImGuiKey_Apostrophe, "Quote"},
      {ImGuiKey_GraveAccent, "Backtick"}, {ImGuiKey_Backslash, "Backslash"}, {ImGuiKey_Comma, "Comma"},
      {ImGuiKey_Period, "Period"}, {ImGuiKey_Slash, "Slash"}, {ImGuiKey_Backspace, "Backspace"}, {ImGuiKey_Tab, "Tab"},
      {ImGuiKey_Enter, "Return"}, {ImGuiKey_KeypadEnter, "Return"}, {ImGuiKey_Space, "Space"},
      {ImGuiKey_LeftShift, "Shift"}, {ImGuiKey_RightShift, "Shift"}, {ImGuiKey_LeftCtrl, "Control"},
      {ImGuiKey_RightCtrl, "Control"}, {ImGuiKey_LeftAlt, "Alt"}, {ImGuiKey_RightAlt, "Alt"},
      {ImGuiKey_CapsLock, "CapsLock"}, {ImGuiKey_NumLock, "NumLock"}, {ImGuiKey_ScrollLock, "ScrollLock"},
      {ImGuiKey_Insert, "Insert"}, {ImGuiKey_Delete, "Delete"}, {ImGuiKey_Home, "Home"}, {ImGuiKey_End, "End"},
      {ImGuiKey_PageUp, "PageUp"}, {ImGuiKey_PageDown, "PageDown"}, {ImGuiKey_UpArrow, "Up"},
      {ImGuiKey_DownArrow, "Down"}, {ImGuiKey_LeftArrow, "Left"}, {ImGuiKey_RightArrow, "Right"},
      {ImGuiKey_KeypadAdd, "NumpadPlus"}, {ImGuiKey_KeypadSubtract, "NumpadMinus"},
      {ImGuiKey_KeypadMultiply, "NumpadStar"}, {ImGuiKey_KeypadDivide, "NumpadSlash"}};
  auto it = names.find(key);
  return it != names.end() ? it->second : "";
}

class Page final : public rex::ui::ImGuiDialog, public Editor {
 public:
  struct Options {
    PageFonts fonts;
    bool gameplay = false;              // opened with F4: the game may be running under it
    std::function<bool()> playstation;  // the button artwork this session shows
  };
  Page(rex::ui::ImGuiDrawer* drawer, Host host, Engine engine, Options options)
      : ImGuiDialog(drawer), Editor(std::move(host), std::move(engine)), options_(std::move(options)) {
    edit_profile_ = true;
    Open();
    REXLOG_INFO("R3HD page open persistence={} gameplay={}", engine_.usable() ? "home" : "none", options_.gameplay);
  }
  bool NeedsContinuousRepaint() const override { return true; }

  // F4, or the app: as Back at the top level. With changes that are not applied it asks first.
  void RequestClose() { close_wanted_ = true; }
  // A mouse button the drawer does not hand to ImGui (middle, 4, 5), while a key is being chosen.
  void HostMouseButton(const char* name) {
    if (modal_ == Modal::kCapture) captured_ = name;
  }
  bool Capturing() const { return modal_ == Modal::kCapture; }
  // Hidden runs only (R3HD_LIVE_TEST "nav:ACTION"): one action a frame, as if a key had given it. No key, pointer or
  // window is involved.
  void HiddenAct(const std::string& act) { test_acts_.push_back(act); }

  // ------------------------------------------------------------------------------------ for the tests only --
  struct Area2 {
    ImVec2 min, max;
    bool Holds(const Area2& o, float slack = 1.0f) const {
      return o.min.x >= min.x - slack && o.min.y >= min.y - slack && o.max.x <= max.x + slack && o.max.y <= max.y + slack;
    }
  };
  struct Drawn {
    std::string what, text;
    Area2 box, room;
  };
  std::vector<Drawn>* record = nullptr;
  std::vector<std::string> RowIds() const {
    std::vector<std::string> out;
    for (const auto& r : rows_) out.push_back(r.id);
    return out;
  }
  std::string FocusId() const { return area_ == Area::kRows && Focus() < rows_.size() ? rows_[Focus()].id : ""; }
  int AreaIndex() const { return int(area_); }
  int CategoryIndex() const { return int(category_); }
  int SubIndex() const { return int(sub_); }
  int ModalIndex() const { return int(modal_); }
  std::string Preset() const { return preset_; }
  std::string KeyOf(const std::string& input, int slot) const {
    return keys_.count(input) ? keys_.at(input)[size_t(slot)] : "";
  }
  std::string PadOf(const std::string& input) const { return pad_.count(input) ? pad_.at(input) : ""; }
  const std::vector<Mod>& Mods() const { return mods_; }
  bool HasChanges() const { return Dirty(); }
  std::string Load(const std::string& key) const { return LoadText(key); }
  bool Failed() const { return error_; }
  const std::string& Status() const { return status_; }
  bool BusyNow() const { return loading_ || saving_ || saving_mods_ || mods_job_; }
  void Go(Category category, Sub sub) {
    category_ = category;
    Enter(sub);
  }

 protected:
  void OnClose() override {
    if (confirm_) RevertDisplay("close");
    REXLOG_INFO("R3HD page close");
    if (host_.closed) host_.closed();
  }

  void OnDraw(ImGuiIO& io) override {
    if (opened_at_ < 0.0) opened_at_ = ImGui::GetTime();
    Poll();
    PollMods();
    io_ = &io;
    unit_ = std::max(0.5f, std::min(io.DisplaySize.y / 720.0f, io.DisplaySize.x / 1060.0f));
    if (sub_ == Sub::kMods && !mods_loaded_ && !mods_failed_) LoadMods();
    BuildRows();
    HandleInput();
    if (Finish()) return;
    BuildRows();  // what the input changed is what is drawn
    ImGui::SetNextWindowPos(ImVec2(0, 0));
    ImGui::SetNextWindowSize(io.DisplaySize);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 0));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowBorderSize, 0.0f);
    const ImGuiWindowFlags flags = ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings |
                                   ImGuiWindowFlags_NoBackground | ImGuiWindowFlags_NoNav | ImGuiWindowFlags_NoScrollWithMouse;
    if (ImGui::Begin("###r3hd_settings_page", nullptr, flags)) DrawPage(io);
    ImGui::End();
    ImGui::PopStyleVar(2);
  }

 private:
  // ------------------------------------------------------------------------------------------------ input --
  struct Act {
    bool up = false, down = false, left = false, right = false, ok = false, back = false;
    bool previous = false, next = false, apply = false, clear = false;
    int step = 1;  // grows while left or right is held
    bool Any() const { return up || down || left || right || ok || back || previous || next || apply || clear; }
  };
  enum class Device { kKeyboard, kPad, kMouse };
  enum class Area { kCategories, kRows, kFooter };
  enum class Modal { kNone, kLeave, kDisplay, kCapture };
  enum class Kind { kHeader, kSetting, kPreset, kLink, kLayout, kKey, kPad, kMod, kAction, kText };
  struct Row {
    Kind kind;
    std::string id, label;
    const Setting* setting = nullptr;
    size_t index = 0;
    float height = 0.0f;
    bool Takes() const { return kind != Kind::kHeader && kind != Kind::kText; }
  };
  static constexpr ImGuiKey kWatched[] = {
      ImGuiKey_UpArrow, ImGuiKey_DownArrow, ImGuiKey_LeftArrow, ImGuiKey_RightArrow, ImGuiKey_Enter, ImGuiKey_KeypadEnter,
      ImGuiKey_Space, ImGuiKey_Escape, ImGuiKey_PageUp, ImGuiKey_PageDown, ImGuiKey_Delete, ImGuiKey_F10,
      ImGuiKey_GamepadDpadUp, ImGuiKey_GamepadDpadDown, ImGuiKey_GamepadDpadLeft, ImGuiKey_GamepadDpadRight,
      ImGuiKey_GamepadFaceDown, ImGuiKey_GamepadFaceRight, ImGuiKey_GamepadL1, ImGuiKey_GamepadR1, ImGuiKey_GamepadStart,
      ImGuiKey_GamepadBack};
  static constexpr ImGuiKey kPadKeys[] = {
      ImGuiKey_GamepadDpadUp, ImGuiKey_GamepadDpadDown, ImGuiKey_GamepadDpadLeft, ImGuiKey_GamepadDpadRight,
      ImGuiKey_GamepadFaceDown, ImGuiKey_GamepadFaceRight, ImGuiKey_GamepadL1, ImGuiKey_GamepadR1, ImGuiKey_GamepadStart,
      ImGuiKey_GamepadBack};

  static bool Pressed(std::initializer_list<ImGuiKey> keys, bool repeat) {
    return std::any_of(keys.begin(), keys.end(), [&](ImGuiKey k) { return ImGui::IsKeyPressed(k, repeat); });
  }
  static int HeldStep(std::initializer_list<ImGuiKey> keys) {
    float held = 0.0f;
    for (ImGuiKey k : keys) held = std::max(held, ImGui::GetKeyData(ImGui::GetCurrentContext(), k)->DownDuration);
    return held > 2.5f ? 10 : held > 1.2f ? 5 : 1;
  }
  Act ReadActs() {
    Act a;
    a.up = Pressed({ImGuiKey_UpArrow, ImGuiKey_GamepadDpadUp}, true);
    a.down = Pressed({ImGuiKey_DownArrow, ImGuiKey_GamepadDpadDown}, true);
    a.left = Pressed({ImGuiKey_LeftArrow, ImGuiKey_GamepadDpadLeft}, true);
    a.right = Pressed({ImGuiKey_RightArrow, ImGuiKey_GamepadDpadRight}, true);
    a.ok = Pressed({ImGuiKey_Enter, ImGuiKey_KeypadEnter, ImGuiKey_Space, ImGuiKey_GamepadFaceDown}, false);
    a.back = Pressed({ImGuiKey_Escape, ImGuiKey_GamepadFaceRight}, false);
    a.previous = Pressed({ImGuiKey_PageUp, ImGuiKey_GamepadL1}, false);
    a.next = Pressed({ImGuiKey_PageDown, ImGuiKey_GamepadR1}, false);
    a.apply = Pressed({ImGuiKey_F10, ImGuiKey_GamepadStart}, false);    // X / Square (r3hd_pcset_nav.h)
    a.clear = Pressed({ImGuiKey_Delete, ImGuiKey_GamepadBack}, false);  // Y / Triangle
    a.step = HeldStep({ImGuiKey_LeftArrow, ImGuiKey_RightArrow, ImGuiKey_GamepadDpadLeft, ImGuiKey_GamepadDpadRight});
    if (!test_acts_.empty() && armed_) {
      const std::string act = std::move(test_acts_.front());
      test_acts_.pop_front();
      for (const auto& [name, flag] : {std::pair{"up", &a.up}, {"down", &a.down}, {"left", &a.left}, {"right", &a.right},
                                       {"ok", &a.ok}, {"back", &a.back}, {"previous", &a.previous}, {"next", &a.next},
                                       {"apply", &a.apply}})
        if (act == name) *flag = true;
      REXLOG_INFO("R3HD page act={} area={} category={} sub={} modal={} focus={} dirty={}", act, int(area_), int(category_),
                  int(sub_), int(modal_), FocusId(), Dirty());
    }
    bool pad = false;
    for (ImGuiKey k : kPadKeys) pad |= ImGui::IsKeyDown(k);
    if (pad) device_ = Device::kPad;
    else if (a.Any()) device_ = Device::kKeyboard;
    return a;
  }
  // False until everything that was down when the page opened (the press that chose the menu entry) is up.
  bool Armed() {
    if (armed_) return true;
    if (ImGui::GetTime() - opened_at_ < 0.12) return false;
    for (ImGuiKey k : kWatched)
      if (ImGui::IsKeyDown(k)) return false;
    if (ImGui::IsMouseDown(0)) return false;
    armed_ = true;
    return false;  // this frame's own presses still belong to what was before
  }
  bool MouseIn(const ImVec2& a, const ImVec2& b) const {
    const ImVec2 m = io_->MousePos;
    return m.x >= a.x && m.x < b.x && m.y >= a.y && m.y < b.y;
  }
  bool Clicked() const { return armed_ && !eat_click_ && io_->MouseClicked[0]; }

  size_t Focus() const {
    auto it = focus_.find(PageKey());
    return it != focus_.end() ? it->second : 0;
  }
  void SetFocus(size_t i) {
    focus_[PageKey()] = i;
    follow_ = true;
  }
  int PageKey() const { return int(category_) * 16 + int(sub_); }
  size_t Beside(size_t from, int step) const {  // the next row that can be focused, or `from`
    for (int i = int(from) + step; i >= 0 && i < int(rows_.size()); i += step)
      if (rows_[size_t(i)].Takes()) return size_t(i);
    return from;
  }
  void Enter(Sub sub) {
    sub_ = sub;
    scroll_ = scroll_to_ = 0.0f;
    BuildRows();
    area_ = Area::kRows;
    FixFocus();
    follow_ = true;
  }
  void FixFocus() {
    size_t f = Focus();
    if (f < rows_.size() && rows_[f].Takes()) return;
    f = rows_.empty() ? 0 : std::min(f, rows_.size() - 1);
    for (size_t i = f; i < rows_.size(); ++i)
      if (rows_[i].Takes()) { SetFocus(i); return; }
    for (size_t i = f; i-- > 0;)
      if (rows_[i].Takes()) { SetFocus(i); return; }
  }
  void ChangeCategory(int step) {
    const int n = int(Category::kCount);
    category_ = Category((int(category_) + n + step) % n);
    sub_ = Sub::kNone;
    scroll_ = scroll_to_ = 0.0f;
    BuildRows();
    FixFocus();
  }
  bool Working() const { return loading_ || saving_ || saving_mods_ || confirm_; }

  void HandleInput() {
    const Act a = ReadActs();
    const ImVec2 mouse = io_->MousePos;
    mouse_moved_ = mouse.x > -1e6f && (std::abs(mouse.x - last_mouse_.x) > 1.0f || std::abs(mouse.y - last_mouse_.y) > 1.0f);
    if (last_mouse_.x < -1e6f) mouse_moved_ = false;  // where the pointer already was
    last_mouse_ = mouse;
    if (mouse_moved_ || io_->MouseClicked[0]) device_ = Device::kMouse;
    if (eat_click_ && !ImGui::IsMouseDown(0)) eat_click_ = false;
    if (confirm_ && modal_ != Modal::kDisplay) {
      modal_ = Modal::kDisplay;
      modal_at_ = 1;
    }
    if (!confirm_ && modal_ == Modal::kDisplay) modal_ = Modal::kNone;
    if (!Armed()) return;
    if (modal_ != Modal::kNone) { ModalInput(a); return; }
    if (a.back) { Back(); return; }
    if (a.apply && Dirty() && !Working()) { ApplyAll(); return; }
    if (a.previous || a.next) { ChangeCategory(a.next ? 1 : -1); return; }
    switch (area_) {
      case Area::kCategories:
        if (a.up && int(category_) > 0) ChangeCategory(-1);
        if (a.down) {
          if (int(category_) + 1 < int(Category::kCount)) ChangeCategory(1);
          else if (Dirty()) { area_ = Area::kFooter; footer_from_ = Area::kCategories; button_ = 0; }
        }
        if ((a.ok || a.right) && !rows_.empty()) {
          area_ = Area::kRows;
          FixFocus();
        }
        return;
      case Area::kFooter:
        if (a.left) button_ = 0;
        if (a.right) button_ = 1;
        if (a.up || !Dirty()) area_ = footer_from_;
        if (a.ok && Dirty() && !Working()) PressFooter(button_);
        return;
      case Area::kRows: break;
    }
    if (rows_.empty()) {
      if (!loading_) area_ = Area::kCategories;
      return;
    }
    FixFocus();
    if (a.up) SetFocus(Beside(Focus(), -1));
    if (a.down) {
      const size_t next = Beside(Focus(), 1);
      if (next != Focus()) SetFocus(next);
      else if (Dirty()) { area_ = Area::kFooter; footer_from_ = Area::kRows; button_ = 0; }
    }
    const Row row = rows_[Focus()];
    if (a.left || a.right) StepRow(row, a.right ? 1 : -1, a.step);
    if (a.ok) ActivateRow(row);
    if (a.clear) ClearRow(row);
  }
  void Back() {
    if (area_ == Area::kFooter) { area_ = footer_from_; return; }
    if (sub_ != Sub::kNone) {
      const Sub from = sub_;
      sub_ = Sub::kNone;
      scroll_ = scroll_to_ = 0.0f;
      BuildRows();
      for (size_t i = 0; i < rows_.size(); ++i)
        if (rows_[i].kind == Kind::kLink && rows_[i].index == size_t(from)) SetFocus(i);
      area_ = Area::kRows;
      return;
    }
    if (area_ == Area::kRows) { area_ = Area::kCategories; return; }
    Leave();
  }
  void Leave() {
    if (Working()) return;
    if (Dirty()) {
      modal_ = Modal::kLeave;
      modal_at_ = 0;
    } else {
      closing_ = true;
    }
  }
  void ApplyAll() {
    leave_after_ = false;
    Apply();
  }
  void PressFooter(int button) {
    if (button == 0) ApplyAll();
    else DiscardAll();
    if (!Dirty() && area_ == Area::kFooter) area_ = footer_from_;
  }
  void DiscardAll() {
    Reset();
    mods_ = saved_mods_;
    status_.clear();
    error_ = false;
  }
  // Closes the page when that was asked for and nothing is under way any more. True: nothing more is drawn.
  bool Finish() {
    if (close_wanted_ && !Working()) {
      close_wanted_ = false;
      if (modal_ == Modal::kCapture) modal_ = Modal::kNone;
      if (modal_ == Modal::kNone) Leave();
    }
    if (leave_after_ && !Working()) {
      leave_after_ = false;
      if (!error_) closing_ = true;  // an error stays on the screen
    }
    if (!closing_) return false;
    Close();
    return true;
  }

  std::vector<std::string> ModalButtons() const {
    switch (modal_) {
      case Modal::kLeave: return {T("Apply"), T("Discard changes"), T("Stay")};
      case Modal::kDisplay: return {T("Keep"), T("Revert")};
      case Modal::kCapture: return {T("Cancel")};
      case Modal::kNone: break;
    }
    return {};
  }
  void ModalInput(const Act& a) {
    if (modal_ == Modal::kCapture) { CaptureInput(); return; }
    const int n = int(ModalButtons().size());
    if (a.left) modal_at_ = std::max(0, modal_at_ - 1);
    if (a.right) modal_at_ = std::min(n - 1, modal_at_ + 1);
    if (a.ok) PressModal(modal_at_);
    else if (a.back) PressModal(n - 1);  // Stay, Revert
  }
  void PressModal(int button) {
    const Modal was = modal_;
    modal_ = Modal::kNone;
    if (was == Modal::kDisplay) {
      if (button == 0) KeepDisplay();
      else RevertDisplay("person");
    } else if (was == Modal::kLeave) {
      if (button == 0) {
        Apply();
        leave_after_ = true;
      } else if (button == 1) {
        DiscardAll();
        closing_ = true;
      }
    }
  }
  void StartCapture(const std::string& input, int slot) {
    modal_ = Modal::kCapture;
    capture_input_ = input;
    capture_slot_ = slot;
    capture_until_ = ImGui::GetTime() + 10.0;
    capture_ready_ = false;
    captured_.clear();
    capture_note_.clear();
  }
  void CaptureInput() {
    if (ImGui::GetTime() >= capture_until_ || Pressed({ImGuiKey_Escape, ImGuiKey_GamepadFaceRight}, false)) {
      modal_ = Modal::kNone;
      return;
    }
    if (!capture_ready_) {  // the press that started it is not the choice
      capture_ready_ = !ImGui::IsKeyDown(ImGuiKey_Enter) && !ImGui::IsKeyDown(ImGuiKey_KeypadEnter) &&
                       !ImGui::IsKeyDown(ImGuiKey_Space) && !ImGui::IsMouseDown(0);
      captured_.clear();
      return;
    }
    std::string name = std::move(captured_);
    captured_.clear();
    if (name.empty() && io_->MouseClicked[0]) name = "LMB";
    if (name.empty() && io_->MouseClicked[1]) name = "RMB";
    for (int k = ImGuiKey_NamedKey_BEGIN; name.empty() && k < ImGuiKey_GamepadStart; ++k)
      if (ImGui::IsKeyPressed(ImGuiKey(k), false)) {
        name = MapKeyName(ImGuiKey(k));
        if (name.empty()) name = "?";
      }
    if (name.empty()) return;
    std::string why;
    if (AssignKey(capture_input_, capture_slot_, name, &why)) {
      modal_ = Modal::kNone;
      eat_click_ = true;
    } else {
      capture_note_ = why;
      capture_until_ = ImGui::GetTime() + 10.0;
    }
  }

  // ------------------------------------------------------------------------------------------------- rows --
  // The values a slider over values offers now (a NARROW row: the frame rate limit with frame generation).
  void Offered(const Setting& s, size_t* first, size_t* last) const {
    *first = 0;
    *last = s.values.empty() ? 0 : s.values.size() - 1;
    auto it = pending_.find(s.narrow_key);
    if (s.narrow_key.empty() || it == pending_.end() || it->second != s.narrow_value) return;
    for (size_t j = 0; j < s.values.size(); ++j) {
      if (s.values[j].value == s.narrow_from) *first = j;
      if (s.values[j].value == s.narrow_to) *last = j;
    }
  }
  size_t IndexOf(const Setting& s) const {
    const std::string& value = pending_.at(s.key);
    for (size_t j = 0; j < s.values.size(); ++j)
      if (s.values[j].value == value) return j;
    return 0;
  }
  size_t PresetAt() const {
    for (size_t i = 0; i < model_.presets.size(); ++i)
      if (model_.presets[i][0] == preset_) return i;
    return 0;
  }
  size_t LayoutAt() const {
    for (size_t i = 0; i < model_.layouts.size(); ++i)
      if (model_.layouts[i].key == layout_) return i;
    return 0;
  }
  bool CanChange(const Setting& s) const { return Editable(s) && Satisfied(s) && !Forced(s) && !Working(); }
  static size_t Move(size_t at, int way, size_t count) { return size_t(std::clamp(int(at) + way, 0, int(count) - 1)); }
  void StepRow(const Row& row, int way, int step) {
    if (Working()) return;
    switch (row.kind) {
      case Kind::kSetting: {
        const Setting& s = *row.setting;
        if (!CanChange(s)) return;
        if (s.slider) {
          const int v = std::atoi(pending_[s.key].c_str());
          SetValue(s, std::to_string(std::clamp(v + way * step, s.min, s.max)));
          return;
        }
        if (s.values.empty()) return;
        size_t first, last;
        Offered(s, &first, &last);
        const int at = std::clamp(int(IndexOf(s)), int(first), int(last));
        const int to = std::clamp(at + way * (s.value_slider ? step : 1), int(first), int(last));
        if (to != at) SetValue(s, s.values[size_t(to)].value);
        return;
      }
      case Kind::kPreset: ChoosePreset(model_.presets[Move(PresetAt(), way, model_.presets.size())][0]); return;
      case Kind::kLayout:
        if (const size_t to = Move(LayoutAt(), way, model_.layouts.size()); to != LayoutAt()) ChooseLayout(model_.layouts[to].key);
        return;
      case Kind::kKey: slot_ = way > 0 ? 1 : 0; return;
      case Kind::kPad: StepPad(row.id.substr(4), way); return;
      case Kind::kMod: MoveMod(row.index, way); return;
      default: return;
    }
  }
  void ActivateRow(const Row& row) {
    if (row.kind == Kind::kLink) { Enter(Sub(row.index)); return; }
    if (Working()) return;
    switch (row.kind) {
      case Kind::kSetting: {
        const Setting& s = *row.setting;
        if (!CanChange(s) || s.slider || s.value_slider || s.values.empty()) return;
        SetValue(s, s.values[(IndexOf(s) + 1) % s.values.size()].value);
        return;
      }
      case Kind::kPreset: ChoosePreset(model_.presets[(PresetAt() + 1) % model_.presets.size()][0]); return;
      case Kind::kLayout: ChooseLayout(model_.layouts[(LayoutAt() + 1) % model_.layouts.size()].key); return;
      case Kind::kKey: StartCapture(row.id.substr(4), slot_); return;
      case Kind::kPad: StepPad(row.id.substr(4), 1); return;
      case Kind::kMod: mods_[row.index].enabled = !mods_[row.index].enabled; return;
      case Kind::kAction:
        if (row.id == "act:usesaved") UseSaved();
        else if (row.id == "act:app") OpenSettingsApp();
        else if (row.id.starts_with("act:list")) UseKept(kept_[row.index]);  // G6-P282
        else if (row.id == "act:keys") ChooseLayout(layout_);
        else if (row.id == "act:pad")
          for (auto& [input, button] : pad_) button = input;
        return;
      default: return;
    }
  }
  void ClearRow(const Row& row) {
    if (row.kind != Kind::kKey || Working()) return;
    std::string why;
    error_ = !ClearKey(row.id.substr(4), slot_, &why);
    status_ = why;
  }
  // Left moves a mod up (it wins over the ones below), right moves it down.
  void MoveMod(size_t at, int way) {
    const int to = int(at) + way;
    if (to < 0 || to >= int(mods_.size())) return;
    std::swap(mods_[at], mods_[size_t(to)]);
    SetFocus(size_t(to));
  }

  void Add(Kind kind, std::string id, std::string label, const Setting* s = nullptr, size_t index = 0) {
    rows_.push_back({kind, std::move(id), std::move(label), s, index});
  }
  void BuildRows() {
    rows_.clear();
    if (loading_) return;
    if (sub_ == Sub::kCorrections) {
      for (const auto& s : model_.settings)
        if (Correction(s)) Add(Kind::kSetting, s.key, T(s.label), &s);
      return;
    }
    if (sub_ == Sub::kKeys) {
      Add(Kind::kLayout, "layout", T("Keyboard layout"));
      for (const auto& [group, name] : model_.key_groups) {
        bool head = false;
        for (const auto& i : model_.key_inputs) {
          if (i.group != group || i.hidden) continue;
          if (!head) Add(Kind::kHeader, "head:" + group, T(name));
          head = true;
          Add(Kind::kKey, "key:" + i.id, T(i.action));
        }
      }
      Add(Kind::kAction, "act:keys", T("Restore this layout's keys"));
      return;
    }
    if (sub_ == Sub::kPad) {
      for (const auto& [group, name] : model_.pad_groups) {
        Add(Kind::kHeader, "head:" + group, T(name));
        for (const auto& a : model_.pad_actions)
          if (a.group == group) Add(Kind::kPad, "pad:" + a.input, T(a.name));
      }
      Add(Kind::kAction, "act:pad", T("Restore the original buttons"));
      return;
    }
    if (sub_ == Sub::kMods) {
      if (!mods_loaded_) Add(Kind::kText, "text:mods", mods_failed_ ? T("The mod list cannot be read.") : T("Loading mods..."));
      else if (mods_.empty()) Add(Kind::kText, "text:mods", T("No mods are installed. The Settings app installs them."));
      for (size_t i = 0; i < mods_.size(); ++i) Add(Kind::kMod, "mod:" + mods_[i].id, mods_[i].name, nullptr, i);
      if (mods_loaded_ && !mods_.empty() && !kept_.empty()) {
        Add(Kind::kHeader, "head:lists", T("My lists"));
        for (size_t i = 0; i < kept_.size(); ++i)
          Add(Kind::kAction, "act:list" + kept_[i].number,
              Fill(Fill(T("List {number}: {mods}"), "number", kept_[i].number), "mods",
                   kept_[i].names.empty() ? T("every mod off") : kept_[i].names), nullptr, i);
      }
      return;
    }
    if (category_ == Category::kGraphics && !model_.presets.empty()) Add(Kind::kPreset, "preset", T("Profile"));
    for (const auto& p : kPlaces) {
      if (p.category != category_) continue;
      const Setting* s = Find(p.key);
      if (s && !Correction(*s)) Add(Kind::kSetting, s->key, T(s->label), s);
    }
    if (category_ == Category::kAdvanced) {
      Category unused;
      for (const auto& s : model_.settings)
        if (!Correction(s) && !PlaceOf(s.key, &unused)) Add(Kind::kSetting, s.key, T(s.label), &s);
    }
    const auto link = [&](Sub sub, const char* id, const std::string& label) {
      Add(Kind::kLink, id, label, nullptr, size_t(sub));
    };
    if (category_ == Category::kGraphics && !model_.presets.empty()) link(Sub::kCorrections, "link:corrections", T("Corrections"));
    if (category_ == Category::kController && !model_.pad_actions.empty()) link(Sub::kPad, "link:pad", T("Controller buttons"));
    if (category_ == Category::kKeyboard && !model_.key_inputs.empty()) link(Sub::kKeys, "link:keys", T("Keyboard keys"));
    if (category_ == Category::kAdvanced) {
      if (engine_.usable()) link(Sub::kMods, "link:mods", T("Mods"));
      if (LauncherChanged()) Add(Kind::kAction, "act:usesaved", T("Apply Changes from Launcher"));
      if (!engine_.settings_app.empty()) Add(Kind::kAction, "act:app", T("Open Settings app"));
    }
  }

  // ------------------------------------------------------------------------------------------------- draw --
  // G6-P227 acceptance 5 (E-728): a plain, translucent panel over the game's own menu scene, which keeps running
  // under it. One accent colour; focus is a filled row with an accent bar and outline; a setting that cannot be changed
  // shows a lock and no arrows, not only another colour; a change not applied yet has a dot. No artwork of the game, no
  // ornaments, no serif type. (Replaces the rejected stone, gold and diamond design.)
  static constexpr ImU32 kShadeTop = IM_COL32(4, 8, 14, 110), kShadeBottom = IM_COL32(4, 8, 14, 175),
                         kPanel = IM_COL32(15, 19, 27, 236), kBand = IM_COL32(255, 255, 255, 7),
                         kLine = IM_COL32(255, 255, 255, 30), kWell = IM_COL32(0, 0, 0, 46),
                         kHover = IM_COL32(255, 255, 255, 12), kSelect = IM_COL32(255, 255, 255, 22),
                         kAccent = IM_COL32(96, 196, 255, 255), kAccentSoft = IM_COL32(96, 196, 255, 70),
                         kAccentText = IM_COL32(150, 214, 255, 255), kText = IM_COL32(236, 240, 245, 255),
                         kValue = IM_COL32(255, 255, 255, 255), kMuted = IM_COL32(166, 176, 190, 255),
                         kOff = IM_COL32(112, 120, 132, 255), kTrack = IM_COL32(255, 255, 255, 40),
                         kWarn = IM_COL32(255, 170, 120, 255), kGood = IM_COL32(150, 220, 150, 255);
  float U(float x) const { return x * unit_; }
  struct Type {
    ImFont* font;
    float size;
  };
  static ImFont* Pick(const std::vector<ImFont*>& fonts, float size) {
    for (ImFont* f : fonts)
      if (f->LegacySize >= size * 0.97f) return f;
    return fonts.empty() ? ImGui::GetFont() : fonts.back();
  }
  Type Body(float size) const { return {Pick(options_.fonts.body, U(size)), U(size)}; }
  // The same family in bold (OnConfigureFonts), for the title, the categories and the headers.
  Type Title(float size) const {
    return {Pick(options_.fonts.title.empty() ? options_.fonts.body : options_.fonts.title, U(size)), U(size)};
  }
  static ImVec2 Measure(const Type& f, const std::string& s, float wrap = 0.0f) {
    return f.font->CalcTextSizeA(f.size, FLT_MAX, wrap, s.c_str(), s.c_str() + s.size());
  }
  // Text, with its place kept for the layout test: `room_min` .. `room_max` is where it must stay.
  ImVec2 Text(const Type& f, ImVec2 at, ImU32 color, const std::string& s, float wrap, const char* what, ImVec2 room_min,
              ImVec2 room_max) {
    const ImVec2 size = Measure(f, s, wrap);
    dl_->AddText(f.font, f.size, ImVec2(std::floor(at.x), std::floor(at.y)), color, s.c_str(), s.c_str() + s.size(), wrap);
    if (record) record->push_back({what, s, {at, ImVec2(at.x + size.x, at.y + size.y)}, {room_min, room_max}});
    return size;
  }
  // A chevron: < or >.
  void Arrow(ImVec2 c, float r, bool right, ImU32 color) const {
    const float d = right ? 1.0f : -1.0f;
    const ImVec2 points[] = {ImVec2(c.x - d * r * 0.45f, c.y - r), ImVec2(c.x + d * r * 0.45f, c.y),
                             ImVec2(c.x - d * r * 0.45f, c.y + r)};
    dl_->AddPolyline(points, 3, color, ImDrawFlags_None, U(2.2f));
  }
  void ArrowUp(ImVec2 c, float r, bool up, ImU32 color) const {
    const float d = up ? -1.0f : 1.0f;
    const ImVec2 points[] = {ImVec2(c.x - r, c.y - d * r * 0.45f), ImVec2(c.x, c.y + d * r * 0.45f),
                             ImVec2(c.x + r, c.y - d * r * 0.45f)};
    dl_->AddPolyline(points, 3, color, ImDrawFlags_None, U(2.2f));
  }
  // A padlock: the row cannot be changed here.
  void Lock(ImVec2 c, float r, ImU32 color) const {
    dl_->AddRectFilled(ImVec2(c.x - r, c.y - r * 0.15f), ImVec2(c.x + r, c.y + r), color, U(1.5f));
    constexpr float kPi = 3.14159265f;  // IM_PI is imgui_internal.h's
    dl_->PathArcTo(ImVec2(c.x, c.y - r * 0.15f), r * 0.62f, kPi, 2.0f * kPi, 10);
    dl_->PathStroke(color, ImDrawFlags_None, U(1.8f));
  }
  void Panel(ImVec2 a, ImVec2 b) const {
    dl_->AddRectFilled(a, b, kPanel, U(12));
    dl_->AddRect(a, b, kLine, U(12), 0, U(1));
  }
  // The focused row or category: filled, an accent bar on the left, an accent outline.
  void Focused(ImVec2 a, ImVec2 b, bool outline) const {
    dl_->AddRectFilled(a, b, kSelect, U(6));
    dl_->AddRectFilled(ImVec2(a.x, a.y + U(6)), ImVec2(a.x + U(4), b.y - U(6)), kAccent, U(2));
    if (outline) dl_->AddRect(a, b, kAccent, U(6), 0, U(1.5f));
  }
  bool Press(ImVec2 a, ImVec2 b, const std::string& label, bool focused, bool enabled) {
    const bool hover = enabled && device_ == Device::kMouse && MouseIn(a, b);
    dl_->AddRectFilled(a, b, focused || hover ? kAccentSoft : kHover, U(6));
    dl_->AddRect(a, b, focused || hover ? kAccent : kLine, U(6), 0, U(focused ? 2.0f : 1.0f));
    const Type f = Body(17);
    const ImVec2 size = Measure(f, label);
    Text(f, ImVec2((a.x + b.x - size.x) * 0.5f, (a.y + b.y - size.y) * 0.5f), enabled ? kText : kOff, label, 0.0f, "button", a, b);
    return hover && Clicked();
  }

  void DrawPage(const ImGuiIO& io) {
    dl_ = ImGui::GetWindowDrawList();
    if (record) record->clear();
    const bool modal = modal_ != Modal::kNone;
    const ImVec2 view = io.DisplaySize;
    dl_->AddRectFilledMultiColor(ImVec2(0, 0), view, kShadeTop, kShadeTop, kShadeBottom, kShadeBottom);
    const float w = std::min(view.x - U(48), U(1240)), h = std::min(view.y - U(40), U(680));
    const ImVec2 a(std::floor((view.x - w) * 0.5f), std::floor((view.y - h) * 0.5f)), b(a.x + w, a.y + h);
    Panel(a, b);
    const float top = a.y + U(68), foot = b.y - U(62);
    dl_->AddRectFilled(ImVec2(a.x + U(1), a.y + U(1)), ImVec2(b.x - U(1), top), kBand, U(12), ImDrawFlags_RoundCornersTop);

    Text(Title(28), ImVec2(a.x + U(32), a.y + U(17)), kText, T("PC Settings"), 0.0f, "title", a, ImVec2(b.x, top));
    if (options_.gameplay) {
      const Type f = Body(15);
      const std::string s = T("The game keeps running while this page is open.");
      Text(f, ImVec2(b.x - U(32) - Measure(f, s).x, a.y + U(27)), kMuted, s, 0.0f, "running", ImVec2(a.x + U(330), a.y),
           ImVec2(b.x, top));
    }
    dl_->AddLine(ImVec2(a.x, top), ImVec2(b.x, top), kLine, U(1));
    dl_->AddLine(ImVec2(a.x, foot), ImVec2(b.x, foot), kLine, U(1));

    const float list_x = a.x + U(16), rows_x = list_x + U(236), detail_x = b.x - U(24) - U(300);
    dl_->AddLine(ImVec2(rows_x - U(10), top), ImVec2(rows_x - U(10), foot), kLine, U(1));
    DrawCategories(ImVec2(list_x, top + U(12)), ImVec2(rows_x - U(22), foot - U(8)), modal);
    DrawRows(ImVec2(rows_x + U(4), top + U(12)), ImVec2(detail_x - U(18), foot - U(10)), modal);
    DrawDetail(ImVec2(detail_x, top + U(16)), ImVec2(b.x - U(24), foot - U(12)));
    DrawFooter(ImVec2(a.x + U(28), foot + U(10)), ImVec2(b.x - U(24), b.y - U(12)), modal);
    if (modal) DrawModal(view);
  }

  std::string CategoryName(Category c) const {
    switch (c) {
      case Category::kDisplay: return T("Display");
      case Category::kGraphics: return T("Graphics");
      case Category::kAudio: return T("Audio & Language");
      case Category::kController: return T("Controller");
      case Category::kKeyboard: return T("Keyboard & Mouse");
      case Category::kAdvanced: return T("Advanced");
      case Category::kCount: break;
    }
    return "";
  }
  void DrawCategories(ImVec2 a, ImVec2 b, bool modal) {
    float y = a.y;
    const Type f = Title(18);
    const float wrap = b.x - a.x - U(30);
    int clicked = -1;
    for (int i = 0; i < int(Category::kCount); ++i) {
      const std::string name = CategoryName(Category(i));
      const bool here = i == int(category_);
      const float text = Measure(f, name, wrap).y;
      const ImVec2 p(a.x, y), q(b.x, y + std::max(U(46), text + U(16)));
      const bool hover = !modal && device_ == Device::kMouse && MouseIn(p, q);
      // The open category stays marked while the rows have the focus; the outline says where the focus is.
      if (here) Focused(p, q, area_ == Area::kCategories);
      else if (hover) dl_->AddRectFilled(p, q, kHover, U(6));
      Text(f, ImVec2(p.x + U(22), (p.y + q.y - text) * 0.5f), here ? kText : kMuted, name, wrap, "category", p, q);
      if (hover && Clicked()) clicked = i;
      y = q.y + U(4);
    }
    if (clicked < 0) return;
    ChangeCategory(clicked - int(category_));
    area_ = Area::kRows;
  }

  static constexpr float kLabelPart = 0.56f;
  float RowHeight(const Row& row, float width) const {
    if (row.kind == Kind::kHeader) return U(38);
    if (row.kind == Kind::kText) return Measure(Body(18), row.label, width - U(40)).y + U(20);
    const bool wide = row.kind == Kind::kLink || row.kind == Kind::kAction;
    return std::max(U(44), Measure(Body(18), row.label, width * (wide ? 0.9f : kLabelPart) - U(30)).y + U(18));
  }
  std::string SubName() const {
    switch (sub_) {
      case Sub::kCorrections: return T("Corrections");
      case Sub::kKeys: return T("Keyboard keys");
      case Sub::kPad: return T("Controller buttons");
      case Sub::kMods: return T("Mods");
      case Sub::kNone: break;
    }
    return "";
  }
  void DrawRows(ImVec2 a, ImVec2 b, bool modal) {
    const bool mouse = !modal && device_ == Device::kMouse;
    if (sub_ != Sub::kNone) {  // the name of the page, and the way back for the mouse
      const ImVec2 q(b.x, a.y + U(40));
      const bool hover = mouse && MouseIn(a, q);
      if (hover) dl_->AddRectFilled(a, q, kHover, U(6));
      Arrow(ImVec2(a.x + U(14), a.y + U(19)), U(7), false, hover ? kAccent : kMuted);
      Text(Title(20), ImVec2(a.x + U(32), a.y + U(6)), kText, SubName(), 0.0f, "subpage", a, q);
      if (hover && Clicked()) {
        area_ = Area::kRows;
        Back();
        return;
      }
      a.y += U(44);
    }
    dl_->AddRectFilled(a, b, kWell, U(8));
    if (loading_) {
      Text(Body(18), ImVec2(a.x + U(20), a.y + U(16)), kMuted, T("Loading settings..."), 0.0f, "loading", a, b);
      return;
    }
    const float width = b.x - a.x - U(14);
    float total = 0.0f, focus_top = 0.0f, focus_bottom = 0.0f;
    for (size_t i = 0; i < rows_.size(); ++i) {
      rows_[i].height = RowHeight(rows_[i], width);
      if (i == Focus()) {
        focus_top = total;
        focus_bottom = total + rows_[i].height;
      }
      total += rows_[i].height;
    }
    const float room = b.y - a.y, most = std::max(0.0f, total - room);
    if (!modal && MouseIn(a, b) && io_->MouseWheel != 0.0f) {
      scroll_to_ -= io_->MouseWheel * U(88);
      follow_ = false;
    }
    if (follow_) {  // a little more than the focused row is kept in view, so a header above it shows too
      scroll_to_ = std::min(scroll_to_, focus_top - U(44));
      scroll_to_ = std::max(scroll_to_, focus_bottom + U(44) - room);
    }
    scroll_to_ = std::clamp(scroll_to_, 0.0f, most);
    scroll_ += (scroll_to_ - scroll_) * std::min(1.0f, io_->DeltaTime * 18.0f);
    if (std::abs(scroll_to_ - scroll_) < 0.5f) scroll_ = scroll_to_;
    dl_->PushClipRect(a, b, true);
    float y = a.y - scroll_;
    const bool inside = mouse && MouseIn(a, b);
    for (size_t i = 0; i < rows_.size(); ++i) {
      const ImVec2 p(a.x, y), q(a.x + width, y + rows_[i].height);
      y = q.y;
      if (q.y < a.y || p.y > b.y) continue;
      if (inside && rows_[i].Takes() && MouseIn(p, q) && drag_.empty() && (mouse_moved_ || Clicked())) {
        focus_[PageKey()] = i;
        area_ = Area::kRows;
      }
      const Row row = rows_[i];
      if (DrawRow(row, p, q, area_ == Area::kRows && i == Focus(), inside)) break;  // the rows may be others now
    }
    dl_->PopClipRect();
    if (most > 0.0f) {
      const float bar = std::max(U(40), room * room / total), at = a.y + (room - bar) * (scroll_ / most);
      dl_->AddRectFilled(ImVec2(b.x - U(6), a.y), b, kTrack, U(3));
      dl_->AddRectFilled(ImVec2(b.x - U(6), at), ImVec2(b.x, at + bar), kMuted, U(3));
    }
  }
  bool RowChanged(const Row& row) const {
    const std::string id = row.id.size() > 4 ? row.id.substr(4) : "";
    switch (row.kind) {
      case Kind::kSetting: return Changed(row.setting->key);
      case Kind::kPreset: return preset_ != saved_preset_;
      case Kind::kLayout: return layout_ != model_.keyboard_layout;
      case Kind::kKey: return keys_.count(id) && model_.keys.count(id) && keys_.at(id) != model_.keys.at(id);
      case Kind::kPad: return pad_.count(id) && model_.pad.count(id) && pad_.at(id) != model_.pad.at(id);
      case Kind::kMod: return row.index >= saved_mods_.size() || !(mods_[row.index] == saved_mods_[row.index]);
      default: return false;
    }
  }
  // True: the row acted in a way that may have replaced the rows.
  bool DrawRow(const Row& row, ImVec2 p, ImVec2 q, bool focused, bool mouse) {
    if (row.kind == Kind::kHeader) {
      const ImVec2 size = Text(Title(16), ImVec2(p.x + U(16), p.y + U(13)), kAccentText, row.label, 0.0f, "header", p, q);
      const float line = p.y + U(13) + size.y * 0.55f;
      dl_->AddLine(ImVec2(p.x + U(28) + size.x, line), ImVec2(q.x - U(12), line), kLine, U(1));
      return false;
    }
    if (row.kind == Kind::kText) {
      Text(Body(18), ImVec2(p.x + U(20), p.y + U(10)), kMuted, row.label, q.x - p.x - U(40), "text", p, q);
      return false;
    }
    if (focused) Focused(p, q, true);
    const bool click = mouse && MouseIn(p, q) && Clicked();
    const float mid = (p.y + q.y) * 0.5f;
    const bool wide = row.kind == Kind::kLink || row.kind == Kind::kAction;
    const float split = p.x + (q.x - p.x) * kLabelPart;
    const bool enabled = row.kind == Kind::kSetting ? CanChange(*row.setting) : row.kind == Kind::kLink || !Working();
    if (RowChanged(row)) dl_->AddCircleFilled(ImVec2(p.x + U(13), mid), U(3.5f), kAccent);  // changed, not applied
    const Type f = Body(18);
    const float wrap = wide ? (q.x - p.x) * 0.9f - U(30) : split - p.x - U(30);
    Text(f, ImVec2(p.x + U(22), mid - Measure(f, row.label, wrap).y * 0.5f), enabled ? kText : kOff, row.label, wrap, "label", p,
         ImVec2(wide ? q.x : split, q.y));
    if (wide) {
      Arrow(ImVec2(q.x - U(20), mid), U(7), true, focused ? kAccent : kMuted);
      if (click) ActivateRow(row);
      return click;
    }
    const ImVec2 ca(split, p.y), cb(q.x - U(10), q.y);
    switch (row.kind) {
      case Kind::kSetting: {
        const Setting& s = *row.setting;
        if (s.slider || s.value_slider) SliderControl(s, ca, cb, enabled, focused, mouse);
        else ChoiceControl(row, ValueLabel(s, Forced(s) ? s.forced_value : pending_.at(s.key)), ca, cb, enabled, focused, click);
        return false;
      }
      case Kind::kPreset: ChoiceControl(row, T(model_.presets[PresetAt()][1]), ca, cb, enabled, focused, click); return false;
      case Kind::kLayout:
        ChoiceControl(row, model_.layouts.empty() ? layout_ : T(model_.layouts[LayoutAt()].name), ca, cb, enabled, focused, click);
        return false;
      case Kind::kPad: {
        std::string name;
        for (const auto& button : model_.pad_buttons)
          if (button[0] == PadOf(row.id.substr(4))) name = T(button[1]);
        ChoiceControl(row, name, ca, cb, enabled, focused, click);
        return false;
      }
      case Kind::kKey: KeyControl(row, ca, cb, focused, click); return false;
      case Kind::kMod: return ModControl(row, ca, cb, focused, click);
      default: return false;
    }
  }
  void Fit(const std::string& s, ImVec2 a, ImVec2 b, ImU32 color, const char* what) {  // centered; smaller when it must
    float size = 17;
    while (size > 11 && Measure(Body(size), s).x > b.x - a.x) size -= 0.5f;
    const Type f = Body(size);
    const ImVec2 m = Measure(f, s);
    Text(f, ImVec2((a.x + b.x - m.x) * 0.5f, (a.y + b.y - m.y) * 0.5f), color, s, 0.0f, what, a, b);
  }
  void ChoiceControl(const Row& row, const std::string& value, ImVec2 a, ImVec2 b, bool enabled, bool focused, bool click) {
    const float mid = (a.y + b.y) * 0.5f;
    if (!enabled) {  // no arrows to press, and a lock: not only another colour
      Lock(ImVec2(b.x - U(12), mid), U(6), kOff);
      Fit(value, ImVec2(a.x + U(24), a.y), ImVec2(b.x - U(24), b.y), kOff, "value");
      return;
    }
    const ImU32 arrow = focused ? kAccent : kMuted;
    Arrow(ImVec2(a.x + U(12), mid), U(7), false, arrow);
    Arrow(ImVec2(b.x - U(12), mid), U(7), true, arrow);
    Fit(value, ImVec2(a.x + U(24), a.y), ImVec2(b.x - U(24), b.y), kValue, "value");
    if (!click) return;
    const float x = io_->MousePos.x;
    if (x >= a.x && x < a.x + U(40)) StepRow(row, -1, 1);
    else if (x >= b.x - U(40)) StepRow(row, 1, 1);
    else if (x >= a.x) ActivateRow(row);
  }
  void SliderControl(const Setting& s, ImVec2 a, ImVec2 b, bool enabled, bool focused, bool mouse) {
    size_t first = 0, last = 0;
    int low = s.min, high = s.max, at = std::atoi(pending_.at(s.key).c_str());
    std::string text = std::to_string(at) + " %";
    if (s.value_slider) {
      Offered(s, &first, &last);
      low = int(first);
      high = int(last);
      at = int(IndexOf(s));
      if (at < low || at > high) at = low;  // a stored value that is not offered now runs as the first one
      text = T(s.values[size_t(at)].label);
    }
    const ImVec2 la(a.x + U(6), a.y), lb(b.x - U(100), b.y);
    const float mid = (a.y + b.y) * 0.5f, span = lb.x - la.x;
    const float part = high > low ? std::clamp(float(at - low) / float(high - low), 0.0f, 1.0f) : 0.0f;
    dl_->AddRectFilled(ImVec2(la.x, mid - U(2)), ImVec2(lb.x, mid + U(2)), kTrack, U(2));
    const ImVec2 knob(la.x + span * part, mid);
    if (enabled) {
      dl_->AddRectFilled(ImVec2(la.x, mid - U(2)), ImVec2(knob.x, mid + U(2)), kAccent, U(2));
      dl_->AddCircleFilled(knob, U(focused ? 9.0f : 7.0f), kValue);
      if (focused) dl_->AddCircle(knob, U(11.5f), kAccent, 0, U(2));
    } else {  // a hollow knob and a lock
      dl_->AddCircle(knob, U(6.0f), kOff, 0, U(1.5f));
      Lock(ImVec2(b.x - U(8), mid), U(5), kOff);
    }
    Fit(text, ImVec2(lb.x + U(12), a.y), ImVec2(enabled ? b.x : b.x - U(18), b.y), enabled ? kValue : kOff, "value");
    if (mouse && enabled && Clicked() && MouseIn(ImVec2(la.x - U(10), a.y), ImVec2(lb.x + U(10), b.y))) drag_ = s.key;
    if (drag_ != s.key) return;
    if (!ImGui::IsMouseDown(0) || !enabled) {
      drag_.clear();
      return;
    }
    const int to = low + int(std::lround(std::clamp((io_->MousePos.x - la.x) / span, 0.0f, 1.0f) * float(high - low)));
    SetValue(s, s.value_slider ? s.values[size_t(to)].value : std::to_string(to));
  }
  void KeyControl(const Row& row, ImVec2 a, ImVec2 b, bool focused, bool click) {
    const std::string id = row.id.substr(4);
    const float half = (b.x - a.x) * 0.5f;
    for (int i = 0; i < 2; ++i) {
      const ImVec2 p(a.x + half * float(i) + U(4), a.y + U(6)), q(a.x + half * float(i + 1) - U(4), b.y - U(6));
      if (click && MouseIn(p, q) && !Working()) {
        slot_ = i;
        StartCapture(id, i);
      }
      const bool here = focused && slot_ == i;
      dl_->AddRectFilled(p, q, here ? kAccentSoft : kWell, U(5));
      dl_->AddRect(p, q, here ? kAccent : kLine, U(5), 0, U(here ? 2.0f : 1.0f));
      const std::string key = KeyOf(id, i);
      if (!key.empty()) Fit(KeyLabel(key), ImVec2(p.x + U(4), p.y), ImVec2(q.x - U(4), q.y), kValue, "value");
    }
  }
  bool ModControl(const Row& row, ImVec2 a, ImVec2 b, bool focused, bool click) {
    const bool on = mods_[row.index].enabled;
    const float mid = (a.y + b.y) * 0.5f;
    const ImU32 arrow = focused ? kAccent : kMuted;
    Fit(on ? T("On") : T("Off"), a, ImVec2(b.x - U(70), b.y), on ? kValue : kMuted, "value");
    if (row.index > 0) ArrowUp(ImVec2(b.x - U(50), mid), U(7), true, arrow);  // no arrow where it cannot move
    if (row.index + 1 < mods_.size()) ArrowUp(ImVec2(b.x - U(20), mid), U(7), false, arrow);
    if (!click || Working()) return false;
    const float x = io_->MousePos.x;
    if (x >= b.x - U(65) && x < b.x - U(35)) MoveMod(row.index, -1);
    else if (x >= b.x - U(35)) MoveMod(row.index, 1);
    else ActivateRow(row);
    return true;
  }

  // What the focused row does, and what became of it.
  struct Detail {
    std::string title, text, state, warn;
  };
  Detail Describe() const {
    Detail d;
    if (loading_ || area_ == Area::kCategories || Focus() >= rows_.size()) return d;
    const Row& row = rows_[Focus()];
    d.title = row.label;
    switch (row.kind) {
      case Kind::kSetting: {
        const Setting& s = *row.setting;
        d.text = s.help.empty() ? "" : T(s.help);
        d.state = Changed(s.key) ? WhenText(s.key) : ResultText(s.key, WhenText(s.key));
        if (!Editable(s)) d.state = T("Can be changed in the Settings app.");
        auto running = session_.find(s.key);
        if (s.key != "ui_language" && !IsLive(s.key) && running != session_.end() && running->second != pending_.at(s.key))
          d.state += "\n" + Fill(T("This session: {value}"), "value", s.slider ? running->second + " %" : ValueLabel(s, running->second));
        if (const std::string load = LoadText(s.key); !load.empty()) d.state += "\n" + load;
        if (Forced(s)) d.warn = T(s.forced_note);
        else if (!Satisfied(s))
          for (const auto& [other, value] : s.needs)
            if (const Setting* o = Find(other); o && pending_.at(other) != value)
              d.warn = Fill(Fill(T("Needs {setting}: {value}."), "setting", T(o->label)), "value", ValueLabel(*o, value));
        break;
      }
      case Kind::kPreset: d.text = T(model_.presets[PresetAt()][2]); break;
      case Kind::kLayout:
        if (!model_.layouts.empty()) d.text = T(model_.layouts[LayoutAt()].text);
        break;
      case Kind::kKey: d.text = T("Two keys can do the same thing. A key that is already used is swapped."); break;
      case Kind::kPad: d.text = T("The button that is chosen changes places with this one."); break;
      case Kind::kMod: {
        const Mod& m = mods_[row.index];
        d.title = m.name + (m.version.empty() ? "" : "  " + m.version);
        d.text = m.description;
        d.state = ModState(m) + "\n" + T("Changes apply the next time the game starts. A mod higher in the list wins.");
        if (m.gameplay)
          d.warn = T("Warning: this mod changes game logic. While it is active the game awards no new achievements, and progress saved with it may depend on it. Back up your saves first.");
        break;
      }
      case Kind::kLink:
        if (Sub(row.index) == Sub::kCorrections)
          d.text = T("What each profile corrects of the Xbox 360 version. Changing one here makes the profile Custom.");
        break;
      case Kind::kAction:
        if (row.id == "act:usesaved") d.text = T("Settings were changed in the launcher. Apply supported changes to the current game session.");
        if (row.id == "act:app") d.text = T("Installs mods and repairs the installation.");
        if (row.id.starts_with("act:list"))
          d.text = T("Turns on the mods of this list, in its order, and the others off. Counts after Apply, the next time the game starts. Lists are kept in the Settings app.");
        break;
      default: break;
    }
    return d;
  }
  void DrawDetail(ImVec2 a, ImVec2 b) {
    const Detail d = Describe();
    if (d.title.empty()) return;
    dl_->AddLine(a, ImVec2(a.x, b.y), kLine, U(1));
    a.x += U(18);
    const float wrap = b.x - a.x;
    // Long help (frame generation, in Turkish) is set smaller instead of running out of the page.
    const auto height = [&](float s) {
      float h = Measure(Title(19), d.title, wrap).y + U(10);
      for (const std::string* t : {&d.text, &d.warn, &d.state})
        if (!t->empty()) h += Measure(Body(s), *t, wrap).y + U(12);
      return h;
    };
    float size = 17;
    while (size > 12 && height(size) > b.y - a.y) size -= 0.5f;
    ImVec2 at = a;
    at.y += Text(Title(19), at, kText, d.title, wrap, "detail title", a, b).y + U(10);
    if (!d.text.empty()) at.y += Text(Body(size), at, kText, d.text, wrap, "detail", a, b).y + U(12);
    if (!d.warn.empty()) at.y += Text(Body(size), at, kWarn, d.warn, wrap, "detail warning", a, b).y + U(12);
    if (!d.state.empty()) Text(Body(size), at, kMuted, d.state, wrap, "detail state", a, b);
  }

  // A controller button as the session's artwork has it, or the keyboard key.
  enum class Glyph { kOk, kBack, kApply };
  float DrawHint(ImVec2 at, Glyph g, const std::string& label, ImVec2 a, ImVec2 b) {
    const Type f = Body(16);
    float x = at.x;
    const float mid = at.y;
    if (device_ == Device::kPad) {
      const float r = U(12);
      const ImVec2 c(x + r, mid);
      dl_->AddCircleFilled(c, r, kSelect);
      dl_->AddCircle(c, r, kLine, 0, U(1.5f));
      if (options_.playstation && options_.playstation()) {
        const float s = U(5.5f), t = U(2);
        if (g == Glyph::kOk) {
          dl_->AddLine(ImVec2(c.x - s, c.y - s), ImVec2(c.x + s, c.y + s), kText, t);
          dl_->AddLine(ImVec2(c.x + s, c.y - s), ImVec2(c.x - s, c.y + s), kText, t);
        } else if (g == Glyph::kBack) {
          dl_->AddCircle(c, s * 1.1f, kText, 0, t);
        } else {
          dl_->AddRect(ImVec2(c.x - s, c.y - s), ImVec2(c.x + s, c.y + s), kText, 0, 0, t);
        }
      } else {
        const char* letter = g == Glyph::kOk ? "A" : g == Glyph::kBack ? "B" : "X";
        const ImVec2 m = Measure(f, letter);
        dl_->AddText(f.font, f.size, ImVec2(c.x - m.x * 0.5f, c.y - m.y * 0.5f), kText, letter);
      }
      x += 2 * r + U(7);
    } else {
      const std::string key = g == Glyph::kOk ? KeyLabel("Return") : g == Glyph::kBack ? KeyLabel("Escape") : "F10";
      const ImVec2 m = Measure(f, key);
      dl_->AddRectFilled(ImVec2(x, mid - U(13)), ImVec2(x + m.x + U(12), mid + U(13)), kSelect, U(4));
      dl_->AddRect(ImVec2(x, mid - U(13)), ImVec2(x + m.x + U(12), mid + U(13)), kLine, U(4), 0, U(1));
      dl_->AddText(f.font, f.size, ImVec2(x + U(6), mid - m.y * 0.5f), kText, key.c_str());
      x += m.x + U(19);
    }
    return x + Text(f, ImVec2(x, mid - Measure(f, label).y * 0.5f), kMuted, label, 0.0f, "hint", a, b).x + U(20);
  }
  void DrawFooter(ImVec2 a, ImVec2 b, bool modal) {
    const bool shown = Dirty() || Working(), can = Dirty() && !Working();
    const std::string apply = T("Apply"), discard = T("Discard changes");
    const Type f = Body(17);
    const float wa = std::max(U(110), Measure(f, apply).x + U(32)), wd = std::max(U(110), Measure(f, discard).x + U(32));
    const ImVec2 db(b.x, b.y - U(2)), da(b.x - wd, a.y + U(2)), ab(da.x - U(12), db.y), aa(ab.x - wa, da.y);
    const ImVec2 room(shown ? aa.x - U(16) : b.x, b.y);
    int pressed = -1;
    if (shown) {
      const bool foot = area_ == Area::kFooter && !modal;
      if (Press(aa, ab, apply, foot && button_ == 0, can)) pressed = 0;
      if (Press(da, db, discard, foot && button_ == 1, can)) pressed = 1;
    }
    if (!status_.empty()) {
      const float wrap = room.x - a.x;
      float size = 16;
      while (size > 11 && Measure(Body(size), status_, wrap).y > b.y - a.y) size -= 0.5f;
      const ImVec2 at(a.x, (a.y + b.y - Measure(Body(size), status_, wrap).y) * 0.5f);
      Text(Body(size), at, error_ ? kWarn : kGood, status_, wrap, "status", a, room);
    } else if (device_ != Device::kMouse) {
      const float mid = (a.y + b.y) * 0.5f;
      float x = DrawHint(ImVec2(a.x, mid), Glyph::kOk, T("Select"), a, room);
      x = DrawHint(ImVec2(x, mid), Glyph::kBack, T("Go back"), a, room);
      if (can) DrawHint(ImVec2(x, mid), Glyph::kApply, T("Apply"), a, room);
    }
    if (!modal && pressed >= 0) PressFooter(pressed);
  }

  void DrawModal(ImVec2 view) {
    dl_->AddRectFilled(ImVec2(0, 0), view, IM_COL32(0, 0, 0, 120));
    std::string title, text;
    if (modal_ == Modal::kLeave) {
      title = T("Apply your changes?");
      text = T("Some changes are not applied yet.");
    } else if (modal_ == Modal::kDisplay) {
      title = T("Keep this display mode?");
      text = Fill(T("The previous display mode returns in {seconds} seconds unless you keep this one."), "seconds",
                  std::to_string(std::max(0, int(std::ceil(confirm_deadline_ - ImGui::GetTime())))));
    } else {
      const KeyInput* in = Input(capture_input_);
      title = Fill(T("Press a key for {action}. Esc cancels."), "action", in ? T(in->action) : capture_input_);
      text = capture_note_;
    }
    const auto buttons = ModalButtons();
    const Type f = Body(18), big = Title(22);
    float row = -U(14);
    std::vector<float> widths;
    for (const auto& s : buttons) {
      widths.push_back(std::max(U(120), Measure(Body(17), s).x + U(34)));
      row += widths.back() + U(14);
    }
    const float w = std::min(view.x - U(60), std::max(U(560), row + U(64))), wrap = w - U(64);
    const float th = Measure(big, title, wrap).y, bh = text.empty() ? 0.0f : Measure(f, text, wrap).y + U(14);
    const float h = U(28) + th + U(14) + bh + U(72);
    const ImVec2 a(std::floor((view.x - w) * 0.5f), std::floor((view.y - h) * 0.5f)), b(a.x + w, a.y + h);
    Panel(a, b);
    dl_->AddRectFilled(ImVec2(a.x + U(1), a.y + U(1)), ImVec2(b.x - U(1), a.y + U(5)), kAccent, U(12), ImDrawFlags_RoundCornersTop);
    Text(big, ImVec2(a.x + U(32), a.y + U(28)), kText, title, wrap, "modal title", a, b);
    if (!text.empty()) Text(f, ImVec2(a.x + U(32), a.y + U(42) + th), kText, text, wrap, "modal", a, b);
    float x = a.x + (w - row) * 0.5f;
    int pressed = -1;
    for (size_t i = 0; i < buttons.size(); ++i) {
      const ImVec2 p(x, b.y - U(62)), q(x + widths[i], b.y - U(22));
      if (mouse_moved_ && MouseIn(p, q)) modal_at_ = int(i);
      // While a key is being chosen every mouse button is a choice too, so Cancel is Esc, the pad's Back or the time.
      const bool capture = modal_ == Modal::kCapture;
      if (Press(p, q, buttons[i], int(i) == modal_at_ || capture, true) && !capture) pressed = int(i);
      x = q.x + U(14);
    }
    if (pressed < 0) return;
    eat_click_ = true;
    PressModal(pressed);
  }

  Options options_;
  ImGuiIO* io_ = nullptr;
  ImDrawList* dl_ = nullptr;
  float unit_ = 1.0f;
  std::vector<Row> rows_;
  std::map<int, size_t> focus_;
  Category category_ = Category::kDisplay;
  Sub sub_ = Sub::kNone;
  Area area_ = Area::kCategories, footer_from_ = Area::kRows;
  Modal modal_ = Modal::kNone;
  Device device_ = Device::kPad;
  int button_ = 0, modal_at_ = 0, slot_ = 0;
  float scroll_ = 0.0f, scroll_to_ = 0.0f;
  bool follow_ = true, armed_ = false, mouse_moved_ = false, eat_click_ = false;
  bool close_wanted_ = false, closing_ = false, leave_after_ = false;
  ImVec2 last_mouse_{-1e7f, -1e7f};
  std::string drag_, capture_input_, captured_, capture_note_;
  int capture_slot_ = 0;
  bool capture_ready_ = false;
  double opened_at_ = -1.0, capture_until_ = 0.0;
  std::deque<std::string> test_acts_;
};

}  // namespace r3hd_pcset
