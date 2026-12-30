// G6-P221 (D-450): the settings of the running game: what it runs, what was chosen, what became of each choice. One per
// process, UI thread only. r3hd_live_apply.h says what a set of values means; this class makes it happen, in this order:
// the live table (read by every consumer at its own safe point), the runtime's own settings, the host's parts (F5
// listener, Discord, button artwork, window), and last the presenter, which needs the window thread outside any paint.
// Nothing here saves: the PC Settings panel does, through the installation's own writer.
#pragma once
#include <chrono>
#include <functional>
#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/r3hd_button_prompts_sdl.h>
#include <rex/ui/presenter.h>
#include <rex/ui/window.h>
#include "r3hd_live_apply.h"

namespace r3hd_live_apply {

class Session {
 public:
  struct Hooks {
    std::function<rex::ui::Presenter*()> presenter;
    std::function<rex::ui::Window*()> window;
    std::function<void(bool)> hud;                     // the F5 listener
    std::function<void()> discord;                     // start or stop, from the live table
    std::function<void(std::function<void()>)> later;  // the window thread, not now
    bool vulkan = false;
  };

  void Start(Values launch, Hooks hooks) {
    values_ = std::move(launch);
    FillFromLaunch(values_);
    hooks_ = std::move(hooks);
    in_force_ = values_;
    scale_before_ = At(values_, "render_scale", "auto");
    open_ = true;
  }
  // The app is going away: a reconnection that still waits does nothing.
  void Close() { open_ = false; }

  const Values& values() {
    ReadBack();
    return values_;
  }
  // Counts what changed here after Apply() returned (a connection that failed); the panel reads the values again.
  unsigned late_changes() {
    SettleScale();
    return late_changes_;
  }
  // The window has a new size. Only after a change made here: dragging its edge or a shortcut key keeps the resolution.
  void WindowResized() {
    if (open_ && std::chrono::steady_clock::now() < follow_size_until_) PostRescale();
  }
  Status StatusFor(const std::string& key) const {
    Status s = StatusOf(key, record_);
    // G6-P228 (D-457): the presenter took the setting; what the generator does with it is its own report.
    if (key == "frame_gen" && s.reason.empty() && (s.state == State::kApplied || s.state == State::kUnchanged) &&
        At(in_force_, "frame_gen") == "on")
      s.reason = r3hd_live::FrameGenName(r3hd_live::FrameGenNow());
    return s;
  }

  // Takes the live keys of `wanted`; a key that only the next start can use is recorded as such and changes nothing.
  void Apply(const Values& wanted, const char* source) {
    if (!open_) return;
    ReadBack();
    Values to = values_;
    std::vector<std::string> changed;
    for (const auto& [key, value] : wanted) {
      if (At(values_, key.c_str()) == value) {
        if (!Live(key)) record_.erase(key);
        continue;
      }
      REXLOG_INFO("R3HD live request key={} from={} to={} source={}", key, At(values_, key.c_str(), "(unknown)"), value,
                  source);
      if (!Live(key)) {
        record_[key] = {State::kRestart, ""};
        continue;
      }
      to[key] = value;
      record_[key] = {State::kApplied, ""};
      changed.push_back(key);
    }
    if (changed.empty()) return;
    const Target before = TargetOf(values_, hooks_.vulkan), after = TargetOf(to, hooks_.vulkan);
    const std::string prompts = At(values_, "controller_prompts");
    values_ = to;

    r3hd_live::Changes batch;
    bool present = false;
    for (const auto& [name, value] : Differences(before.env, after.env)) {
      if (PresentName(name)) present = true;
      else batch.push_back({name, value});
    }
    if (!batch.empty()) r3hd_live::Change(batch);
    for (const auto& [name, value] : Differences(before.cvars, after.cvars)) {
      if (name.rfind("vulkan_allow_", 0) == 0) present = true;
      else if (!rex::cvar::SetFlagByName(name, value)) Refused(name);
    }
    if (Has(changed, "controller_prompts")) ChoosePrompts(prompts);
    if (Has(changed, "hud_toggle") && hooks_.hud) hooks_.hud(At(values_, "hud_toggle") == "f5");
    if (Has(changed, "discord_presence") && hooks_.discord) hooks_.discord();
    // Not inside the panel's own paint: the window tells the presenter about its new size.
    if (Has(changed, "window_size")) hooks_.later([this] { if (open_) ResizeWindow(); });
    // The resolution follows what it is made from; the window may report its new size only later (WindowResized).
    const bool shape = Has(changed, "window_size") || Has(changed, "display") || Has(changed, "ultrawide");
    if (Has(changed, "render_scale") || (shape && values_.count("render_scale"))) {
      if (shape) follow_size_until_ = std::chrono::steady_clock::now() + std::chrono::seconds(3);
      PostRescale();
    }
    if (present || Has(changed, "frame_rate_limit") || Has(changed, "frame_gen") || Has(changed, "display_vsync")) {
      for (const char* key : kPresentKeys)
        if (Has(changed, key)) record_[key] = {State::kWaiting, ""};
      if (!reconnect_posted_) {
        reconnect_posted_ = true;
        hooks_.later([this] { Reconnect(); });
      }
    }
  }

  // The keyboard and controller maps (the engine's LIVEINPUT rows): runtime names with their complete new values.
  void ApplyInput(const std::vector<std::pair<std::string, std::string>>& rows, const char* source) {
    if (!open_) return;
    r3hd_live::Changes batch;
    for (const auto& row : rows)
      if (InputDiffers(row)) batch.push_back(row);
    if (batch.empty()) return;
    REXLOG_INFO("R3HD live request input names={} source={}", batch.size(), source);
    r3hd_live::Change(batch);
  }
  static bool InputDiffers(const std::pair<std::string, std::string>& row) {
    const auto& [name, value] = row;
    if (name == "R3HD_PAD_MAP") return r3hd_live::Peek(name.c_str()) != value;
    const std::string now = r3hd_live::Find(name.c_str()) == r3hd_live::State::kPending ? r3hd_live::Peek(name.c_str())
                                                                                        : rex::cvar::GetFlagByName(name);
    if (name == "mnk_walk_magnitude") return std::abs(std::atof(now.c_str()) - std::atof(value.c_str())) > 1e-6;
    return now != value;
  }

  // Hidden runs only: the next reconnection is treated as failed, to exercise the way back.
  void FailNextReconnect() { fail_next_ = true; }

  void LogStatus() const {
    static constexpr const char* kNames[] = {"unchanged", "applied", "waiting", "failed", "restart"};
    for (const auto& [key, unused] : record_) {
      const Status s = StatusFor(key);
      REXLOG_INFO("R3HD live status key={} value={} state={} reason={}", key, At(values_, key.c_str()),
                  kNames[int(s.state)], s.reason.empty() ? "-" : s.reason);
    }
  }

 private:
  static constexpr const char* kPresentKeys[] = {"display_vsync", "frame_rate_limit", "frame_gen"};
  static bool Has(const std::vector<std::string>& keys, const char* key) {
    return std::find(keys.begin(), keys.end(), key) != keys.end();
  }
  // Display mode and mouse are the runtime's own settings: a shortcut key or a launch argument changes them without us.
  void ReadBack() {
    SettleScale();
    const Target known = TargetOf(values_, hooks_.vulkan);
    for (const auto& [name, key] : kOwn) {
      auto it = known.cvars.find(name);
      const std::string now = rex::cvar::GetFlagByName(name);
      if (it != known.cvars.end() && it->second == now) continue;
      if (std::string(key) == "display") values_[key] = now == "true" ? "fullscreen" : "windowed";
      else if (std::string(key) != "mouse_sensitivity") values_[key] = now == "true" ? "on" : "off";
      else if (it == known.cvars.end() || std::abs(std::atof(now.c_str()) - std::atof(it->second.c_str())) > 1e-3)
        values_[key] = MousePercent(now);
    }
  }
  static constexpr std::pair<const char*, const char*> kOwn[] = {{"fullscreen", "display"},
                                                                 {"mnk_mouse", "mouse_camera"},
                                                                 {"mnk_mouse_buttons", "mouse_buttons"},
                                                                 {"mnk_sensitivity", "mouse_sensitivity"}};
  void Refused(const std::string& name) {
    REXLOG_WARN("R3HD live refused setting={}", name);
    for (const auto& [cvar, key] : kOwn)
      if (name == cvar) record_[key] = {State::kFailed, "refused"};  // ReadBack() gives the value that stayed
  }
  // D-199 / D-203: PlayStation artwork exists only with a plan that this launch prepared.
  void ChoosePrompts(const std::string& before) {
    const bool playstation = r3hd_prompts::RuntimeLaunchStyle() == r3hd_prompts::Style::PlayStation;
    if (playstation && r3hd_live::Launch("R3HD_BUTTON_PROMPTS_PLAN").empty()) {
      // What runs stays: the choice, the live table and the panel all say the style that is on the screen.
      values_["controller_prompts"] = before;
      r3hd_live::Change({{"R3HD_BUTTON_PROMPTS", before}});
      record_["controller_prompts"] = {State::kFailed, "artwork"};   // D-500: every launch tries to prepare it
      REXLOG_WARN("R3HD live prompts=playstation refused: this launch has no artwork plan");
      return;
    }
    r3hd_live::Change({{"R3HD_BUTTON_PROMPTS_EFFECTIVE", playstation ? "playstation" : "xbox"}});
  }
  void ResizeWindow() {
    rex::ui::Window* window = hooks_.window ? hooks_.window() : nullptr;
    const std::string wanted = At(values_, "window_size");
    Size chosen;
    const bool ok = window && window->ResizeFromUIThread([&](int width, int height, int frame_width, int frame_height,
                                                             double scale) {
      chosen = WindowSize(wanted, Area{width, height, frame_width, frame_height, scale});
      return std::pair<int, int>(chosen.width, chosen.height);
    });
    REXLOG_INFO("R3HD live window size={} client={}x{} accepted={}", wanted, chosen.width, chosen.height, ok ? 1 : 0);
    if (!ok) {
      record_["window_size"] = {State::kFailed, "window"};
      ++late_changes_;
    }
  }

  // G6-P243 (D-467): the renderer makes its part again between two frames (rex/r3hd_rescale.h).
  void PostRescale() {
    if (rescale_posted_) return;
    rescale_posted_ = true;
    hooks_.later([this] { Rescale(); });
  }
  void Rescale() {
    rescale_posted_ = false;
    if (!open_) return;
    SettleScale();
    rex::ui::Window* window = hooks_.window ? hooks_.window() : nullptr;
    const Size picture = window ? Size{int(window->GetActualPhysicalWidth()), int(window->GetActualPhysicalHeight())} : Size{};
    const std::string scale = DrawScale(At(values_, "render_scale", "auto"), At(values_, "ultrawide") == "on", picture);
    REXLOG_INFO("R3HD live scale setting={} picture={}x{} wanted={} runs={}", At(values_, "render_scale"), picture.width,
                picture.height, scale, DrawScaleNow(r3hd_live::Shared().draw_scale_x2.load()));
    r3hd_live::Change({{kDrawScaleEnv, scale}});
  }
  // The renderer went back to the resolution before (it reports why): the choice goes back too.
  void SettleScale() {
    std::string why;
    const std::string runs = DrawScaleNow(r3hd_live::Shared().draw_scale_x2.load());
    switch (r3hd_live::Find(kDrawScaleEnv, &why)) {
      case r3hd_live::State::kFailed: break;
      case r3hd_live::State::kAdopted:
        if (r3hd_live::Peek(kDrawScaleEnv) == runs) scale_before_ = At(values_, "render_scale", "auto");
        return;
      default: return;
    }
    REXLOG_WARN("R3HD live scale setting={} failed={} runs={}", At(values_, "render_scale"), why, runs);
    // The setting before, if it still means what runs; else the resolution that runs, by its own name.
    const std::string rows = runs == "1.5" ? runs : runs.empty() ? "auto" : runs.substr(runs.find('x') + 1);
    values_["render_scale"] = scale_before_ == "auto" || scale_before_ == rows ? scale_before_ : rows;
    record_["render_scale"] = {State::kFailed, why};
    r3hd_live::Change({{kDrawScaleEnv, runs}});
    ++late_changes_;
  }

  // One disconnection and connection for everything chosen until now; later choices post another one.
  void Reconnect() {
    reconnect_posted_ = false;
    if (!open_) return;
    Values wanted = in_force_;
    for (const char* key : kPresentKeys)
      if (values_.count(key)) wanted[key] = values_.at(key);
    if (!Publish(in_force_, wanted)) {  // changed and changed back before this ran
      for (const char* key : kPresentKeys)
        if (record_.count(key)) record_[key] = {State::kApplied, ""};
      in_force_ = wanted;
      return;
    }
    rex::ui::Presenter* presenter = hooks_.presenter ? hooks_.presenter() : nullptr;
    const auto start = std::chrono::steady_clock::now();
    bool ok = presenter && presenter->ReconfigureFromUIThread();
    if (fail_next_) {
      fail_next_ = false;
      ok = false;
    }
    if (ok) {
      in_force_ = wanted;
      for (const char* key : kPresentKeys)
        if (record_.count(key)) record_[key] = {State::kApplied, ""};
    } else {
      Publish(wanted, in_force_);
      const bool back = presenter && presenter->ReconfigureFromUIThread();
      for (const char* key : kPresentKeys) {
        if (At(wanted, key) == At(in_force_, key)) continue;
        values_[key] = At(in_force_, key);
        record_[key] = {State::kFailed, back ? "restored" : "lost"};
      }
      ++late_changes_;
      REXLOG_WARN("R3HD live reconnect=failed restored={}", back ? 1 : 0);
    }
    REXLOG_INFO("R3HD live reconnect ok={} vsync={} frame_gen={} limit={} us={}", ok ? 1 : 0,
                EffectiveVsync(in_force_), At(in_force_, "frame_gen"), At(in_force_, "frame_rate_limit"),
                std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - start).count());
  }
  // False: the two sets mean the same for the presenter.
  bool Publish(const Values& from, const Values& to) {
    const Target a = TargetOf(from, hooks_.vulkan), b = TargetOf(to, hooks_.vulkan);
    r3hd_live::Changes batch;
    for (const auto& item : Differences(a.env, b.env))
      if (PresentName(item.first)) batch.push_back(item);
    bool any = !batch.empty();
    if (any) r3hd_live::Change(batch);
    for (const auto& [name, value] : Differences(a.cvars, b.cvars)) {
      if (name.rfind("vulkan_allow_", 0) != 0) continue;
      rex::cvar::SetFlagByName(name, value);
      any = true;
    }
    return any;
  }

  Hooks hooks_;
  Values values_;    // what was chosen last (live keys)
  Values in_force_;  // what the presenter runs
  std::map<std::string, Status> record_;
  std::string scale_before_;  // the last render_scale the renderer really runs
  std::chrono::steady_clock::time_point follow_size_until_{};
  unsigned late_changes_ = 0;
  bool rescale_posted_ = false;
  bool open_ = false, reconnect_posted_ = false, fail_next_ = false;
};

}  // namespace r3hd_live_apply
