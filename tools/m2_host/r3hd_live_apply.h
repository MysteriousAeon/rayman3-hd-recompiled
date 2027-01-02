// G6-P221 (D-450): from the person's settings to what the running game needs. Pure: no window, no renderer, no UI.
//
// The launcher resolves the settings and starts the game with environment variables and runtime arguments
// (tools/play.ps1, tools/linux/r3hd_play.py, tools/r3hd_settings.py). While the game runs the same values are made here,
// and tools/g6p221_live_settings_regression.py compares both sides for every setting and every frame rate. A change is the
// difference of two complete sets, so a launch parameter nobody touched stays in force.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <utility>
#include <vector>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>
#else
#include "../r3hd_live.h"  // the standalone test
#endif

namespace r3hd_live_apply {

using Values = std::map<std::string, std::string>;  // registry key -> value

// When a new value acts. The table below is the one place that says so; the panel and the matrix in
// reports/post_release/G6P221_LIVE_SETTINGS.md follow it.
enum class When {
  kNow,        // the next frame, poll or sound that uses it
  kReconnect,  // now, after the presenter connected to the window again
  kRebuild,    // now, after the renderer was rebuilt between two frames
  kNextLoad,   // the next level load
  kNextBank,   // the next sound bank load, which is a level load too
  kRestart,    // the next start of the game
};

struct Row {
  const char* key;
  const char* env;  // "": made from several settings or not an environment variable
  When when;
};
inline constexpr Row kRows[] = {
    {"display", "", When::kNow},
    {"window_size", "", When::kNow},
    {"ultrawide", "R3HD_ULTRAWIDE", When::kNow},
    {"field_of_view", "R3HD_FIELD_OF_VIEW", When::kNow},
    {"render_scale", "", When::kRebuild},
    {"display_vsync", "R3HD_DISPLAY_VSYNC", When::kReconnect},
    {"frame_rate_limit", "", When::kReconnect},
    {"frame_gen", "", When::kReconnect},
    {"combo_close", "R3HD_COMBO_CLOSE", When::kNow},
    {"layer_coords", "R3HD_LAYER_COORDS", When::kNow},
    {"red_correction", "R3HD_RED_CORRECTION", When::kNow},
    {"texture_orient", "R3HD_TEXTURE_ORIENT", When::kNow},
    {"sky_clear", "R3HD_SKY_CLEAR", When::kNow},
    {"lit_uv_scroll", "R3HD_LIT_UV_SCROLL", When::kNow},
    {"power_swirl", "R3HD_POWER_SWIRL", When::kNow},
    {"beam_color", "R3HD_BEAM_COLOR", When::kNow},
    {"lockon_far_color", "R3HD_LOCKON_COLOR", When::kNow},
    {"crown_cutout", "R3HD_CROWN_CUTOUT", When::kNextLoad},
    {"enemy_outfits", "R3HD_ENEMY_OUTFITS", When::kNow},
    {"seamless_loops", "R3HD_SEAMLESS_LOOPS", When::kNextBank},
    {"texture_filter", "R3HD_TEXTURE_FILTER", When::kNow},
    {"edge_smoothing", "R3HD_EDGE_SMOOTHING", When::kNow},
    {"msaa", "R3HD_MSAA", When::kNow},
    {"saving_box", "R3HD_SAVING_BOX", When::kNow},
    {"gameplay_subtitles", "R3HD_GAMEPLAY_SUBTITLES", When::kNow},
    {"subtitle_background", "R3HD_SUBTITLE_BACKGROUND", When::kNow},
    {"subtitle_size", "R3HD_SUBTITLE_SIZE", When::kNow},
    {"hud_toggle", "R3HD_HUD_TOGGLE", When::kNow},
    {"controller_prompts", "R3HD_BUTTON_PROMPTS", When::kNow},
    {"controller_camera_sensitivity", "R3HD_PAD_CAMERA", When::kNow},
    {"controller_invert_camera", "R3HD_PAD_INVERT", When::kNow},
    {"controller_left_deadzone", "R3HD_PAD_LEFT_DEADZONE", When::kNow},
    {"controller_right_deadzone", "R3HD_PAD_RIGHT_DEADZONE", When::kNow},
    {"controller_vibration", "R3HD_VIBRATION", When::kNow},
    {"scale_when_slow", "R3HD_SCALE_WHEN_SLOW", When::kNow},
    {"picture_scaling", "R3HD_UPSCALE", When::kNow},
    {"brightness", "R3HD_BRIGHTNESS", When::kNow},
    {"mono_sound", "R3HD_SOUND_MONO", When::kNow},
    {"background_sound", "R3HD_SOUND_BACKGROUND", When::kNow},
    {"mouse_camera", "", When::kNow},
    {"mouse_sensitivity", "", When::kNow},
    {"mouse_buttons", "", When::kNow},
    {"discord_presence", "R3HD_DISCORD", When::kNow},
    {"dualsense_light", "R3HD_DS_LIGHT", When::kNow},
    {"dualsense_trigger", "R3HD_DS_TRIGGER", When::kNow},
    {"dualsense_trigger_strength", "R3HD_DS_TRIGGER_STRENGTH", When::kNow},
    {"dualsense_speaker", "R3HD_DS_SPEAKER", When::kNow},
    {"dualsense_speaker_volume", "R3HD_DS_SPEAKER_VOLUME", When::kNow},
    {"game_language", "", When::kRestart},
    {"ui_language", "", When::kRestart},
    {"cursor", "", When::kRestart},
    {"save_clock", "", When::kRestart},
    {"diagnostics", "", When::kRestart},
    {"pacing", "", When::kRestart},
    {"revisit", "", When::kRestart},
};
inline const Row* RowOf(const std::string& key) {
  for (const Row& r : kRows)
    if (key == r.key) return &r;
  return nullptr;
}
inline When WhenOf(const std::string& key) {
  const Row* r = RowOf(key);
  return r ? r->when : When::kRestart;
}
inline bool Live(const std::string& key) { return WhenOf(key) != When::kRestart; }

inline std::string At(const Values& v, const char* key, const char* otherwise = "") {
  auto it = v.find(key);
  return it != v.end() ? it->second : otherwise;
}

// ------------------------------------------------------------------------------------------- frame rate --
inline constexpr const char* kRateEnv[] = {"R3HD_EXP_FRAMEGEN", "R3HD_EXP_FRAMEGEN_OUTPUT_FPS", "R3HD_EXP_NATIVE_FPS",
                                           "R3HD_EXP_NATIVE_120", "R3HD_EXP_NATIVE_120_SKEL"};
inline constexpr const char* kVsyncEnv = "R3HD_DISPLAY_VSYNC";
inline bool PresentName(const std::string& name) {
  return name == kVsyncEnv || std::any_of(std::begin(kRateEnv), std::end(kRateEnv), [&](auto n) { return name == n; });
}
// r3hd_settings.frame_rate_plan: the variables of a frame rate limit and Frame Generation.
inline Values RateEnv(const std::string& limit, const std::string& frame_gen) {
  Values env;
  for (const char* name : kRateEnv) env[name] = "";
  const bool unlimited = limit == "unlimited";
  const int n = unlimited ? 0 : std::atoi(limit.c_str());
  if (frame_gen != "on") {
    if (!unlimited && n <= 60) return env;
    env["R3HD_EXP_NATIVE_FPS"] = limit;
  } else if (unlimited || n <= 120) {
    env["R3HD_EXP_FRAMEGEN"] = "1";
    return env;
  } else {
    env["R3HD_EXP_FRAMEGEN"] = "hybrid";
    env["R3HD_EXP_FRAMEGEN_OUTPUT_FPS"] = limit;
  }
  env["R3HD_EXP_NATIVE_120_SKEL"] = "on";
  return env;
}
// r3hd_settings.forced: V-Sync is off while Frame Generation is on and the limit is 121 ... 360.
inline std::string EffectiveVsync(const Values& v) {
  const std::string limit = At(v, "frame_rate_limit", "60");
  const bool above = At(v, "frame_gen") == "on" && limit != "unlimited" && std::atoi(limit.c_str()) > 120;
  return above ? "off" : At(v, "display_vsync", "off");
}

// ---------------------------------------------------------------------------------------- window size --
struct Size {
  int width = 0, height = 0;
  bool operator==(const Size&) const = default;
};
struct Area {
  int width = 0, height = 0, frame_width = 0, frame_height = 0;  // physical pixels; width 0: not known
  double scale = 1.0;                                            // the display scaling
};
// play.ps1 Get-WindowPlan: the client size in physical pixels, reduced to the work area in the listed steps.
inline Size WindowSize(const std::string& wanted, const Area& area) {
  if (wanted == "auto" || wanted.empty())
    return {int(std::lround(1280 * area.scale)), int(std::lround(720 * area.scale))};
  static constexpr Size k169[] = {{2560, 1440}, {1920, 1080}, {1600, 900}, {1280, 720}};
  static constexpr Size k1610[] = {{2560, 1600}, {1920, 1200}, {1280, 800}};
  static constexpr Size kWide[] = {{3440, 1440}, {2560, 1080}, {2560, 720}, {1720, 720}};  // G6-P232
  Size size;
  if (std::sscanf(wanted.c_str(), "%dx%d", &size.width, &size.height) != 2) return {};
  const auto fits = [&](const Size& s) {
    return s.width + area.frame_width <= area.width && s.height + area.frame_height <= area.height;
  };
  if (area.width <= 0 || fits(size)) return size;
  const auto listed = [&](const auto& list) { return std::find(std::begin(list), std::end(list), size) != std::end(list); };
  Size smaller;
  const auto reduce = [&](const auto& list) {
    for (const Size& s : list)
      if (!smaller.width && s.width < size.width && fits(s)) smaller = s;
  };
  if (listed(kWide)) {  // a wide window keeps its shape: the largest that fits, not the next listed one (often 21:9 for 32:9)
    const int room = area.width - area.frame_width, high = area.height - area.frame_height;
    int w = std::min(room, int(int64_t(high) * size.width / size.height));
    w -= w % 2;
    const int h = w * size.height / size.width;
    return {w, h - h % 2};
  }
  listed(k1610) ? reduce(k1610) : reduce(k169);
  if (smaller.width) return smaller;
  int h = std::max(360, std::min(area.height - area.frame_height, (area.width - area.frame_width) * 9 / 16));
  h -= h % 2;
  int w = h * 16 / 9;
  return {w - w % 2, h};
}

// ------------------------------------------------------------------------------------- render resolution --
// G6-P243 (D-467): what the renderer is asked for ("COLUMNSxROWS" in steps of 1280 x 720, or "1.5"; rex/r3hd_rescale.h).
// play.ps1 Get-AutoRenderScale and Get-WideColumns decide the same at a start.
inline constexpr const char* kDrawScaleEnv = "R3HD_DRAW_SCALE";
inline std::string DrawScale(const std::string& setting, bool ultrawide, const Size& picture) {
  if (setting == "1.5") return setting;
  const bool known = picture.width > 0 && picture.height > 0, automatic = setting == "auto";
  int rows = std::atoi(setting.c_str());
  if (automatic) rows = known ? std::min((picture.width + 1279) / 1280, (picture.height + 719) / 720) : 1;
  rows = std::clamp(rows, 1, 3);
  int columns = rows;
  const double aspect = known ? std::min(32.0 / 9.0, double(picture.width) / picture.height) : 0.0;
  if (ultrawide && aspect >= 1.85) {
    columns = std::min(4, int(std::ceil(rows * aspect * 9.0 / 16.0 - 0.05)));
    if (automatic) columns = std::min(columns, (picture.width + 1279) / 1280);
    columns = std::max(rows, columns);
  }
  return std::to_string(columns) + "x" + std::to_string(rows);
}
// The renderer's own report (r3hd_live::Table::draw_scale_x2) in the same words; "": it has not started.
inline std::string DrawScaleNow(uint32_t x2) {
  if (!x2) return "";
  if ((x2 & 0xFFFF) == 3) return "1.5";
  return std::to_string(x2 >> 17) + "x" + std::to_string((x2 & 0xFFFF) / 2);
}

// --------------------------------------------------------------------------------------------- mouse --
// D-138: percent -> the runtime's mouse sensitivity (play.ps1: 2 ** ((percent - 50) / 25), four decimals).
inline std::string MouseScale(const std::string& percent) {
  char text[32];
  std::snprintf(text, sizeof text, "%.4f", std::pow(2.0, (std::atoi(percent.c_str()) - 50) / 25.0));
  return text;
}

inline std::string MousePercent(const std::string& scale) {
  const double s = std::atof(scale.c_str());
  return std::to_string(s > 0.0 ? std::clamp(int(std::lround(50.0 + 25.0 * std::log2(s))), 1, 100) : 1);
}

// ---------------------------------------------------------------------------------------------- plan --
// Everything a set of values means for the runtime. Two of them are compared; nothing here acts.
struct Target {
  Values env;      // the live table's names
  Values cvars;    // the runtime's own live settings
  std::string window_size;
};
inline Target TargetOf(const Values& v, bool vulkan) {
  Target t;
  for (const Row& r : kRows)
    if (r.env[0] && v.count(r.key)) t.env[r.env] = v.at(r.key);
  if (v.count("frame_rate_limit") && v.count("frame_gen"))
    for (const auto& [name, value] : RateEnv(v.at("frame_rate_limit"), v.at("frame_gen"))) t.env[name] = value;
  if (v.count("display_vsync")) {
    const std::string vsync = EffectiveVsync(v);
    // The Vulkan presenter chooses by the present modes it may use (r3hd_play.py VSYNC_ON_ARGS): FIFO alone is V-Sync.
    if (!vulkan) t.env[kVsyncEnv] = vsync;
    else t.env.erase(kVsyncEnv);
    if (vulkan)
      for (const char* name : {"vulkan_allow_present_mode_immediate", "vulkan_allow_present_mode_mailbox",
                               "vulkan_allow_present_mode_fifo_relaxed"})
        t.cvars[name] = vsync == "on" ? "false" : "true";
  }
  if (v.count("display")) t.cvars["fullscreen"] = v.at("display") == "fullscreen" ? "true" : "false";
  if (v.count("mouse_camera")) t.cvars["mnk_mouse"] = v.at("mouse_camera") == "on" ? "true" : "false";
  if (v.count("mouse_buttons")) t.cvars["mnk_mouse_buttons"] = v.at("mouse_buttons") == "on" ? "true" : "false";
  if (v.count("mouse_sensitivity")) t.cvars["mnk_sensitivity"] = MouseScale(v.at("mouse_sensitivity"));
  t.window_size = At(v, "window_size");
  return t;
}
// The names whose value differs.
inline std::vector<std::pair<std::string, std::string>> Differences(const Values& from, const Values& to) {
  std::vector<std::pair<std::string, std::string>> out;
  for (const auto& [name, value] : to) {
    auto it = from.find(name);
    if (it == from.end() || it->second != value) out.push_back({name, value});
  }
  return out;
}

// The values this process was started with, as far as the launcher's "k=v;..." list does not name them: a game that a test
// or a person started with variables of their own. Keys that stay unknown are never touched by a plan.
inline void FillFromLaunch(Values& v) {
  const auto env = [](const char* name) { return r3hd_live::Launch(name); };
  for (const Row& r : kRows)
    if (r.env[0] && !v.count(r.key) && !env(r.env).empty()) v[r.key] = env(r.env);
  if (!v.count("frame_gen")) v["frame_gen"] = env("R3HD_EXP_FRAMEGEN").empty() ? "off" : "on";
  if (!v.count("frame_rate_limit")) {
    const std::string output = env("R3HD_EXP_FRAMEGEN_OUTPUT_FPS"), fps = env("R3HD_EXP_NATIVE_FPS");
    v["frame_rate_limit"] = !output.empty() ? output : !fps.empty() ? fps : v["frame_gen"] == "on" ? "120" : "60";
  }
  v.try_emplace("display_vsync", "off");
}

// ------------------------------------------------------------------------------------------- results --
enum class State {
  kUnchanged,  // the session still runs what it started with
  kApplied,    // a consumer took the value (or the runtime's own setting accepted it)
  kWaiting,    // chosen; its consumer has not asked yet
  kFailed,     // refused or undone; reason says why
  kRestart,    // only the next start can use it
};
struct Status {
  State state = State::kUnchanged;
  std::string reason;
};
// What became of one key: the writer's own record (cvars, window, failures) first, then the consumers of its variables.
inline Status StatusOf(const std::string& key, const std::map<std::string, Status>& record) {
  auto it = record.find(key);
  if (it == record.end()) return {};
  if (it->second.state != State::kApplied) return it->second;
  std::vector<const char*> names;
  // Not the skeletal switch: only a native mode asks for it, so it says nothing when native rendering was turned off.
  if (key == "frame_rate_limit" || key == "frame_gen") names.assign(std::begin(kRateEnv), std::end(kRateEnv) - 1);
  else if (key == "render_scale") names.push_back(kDrawScaleEnv);
  else if (const Row* r = RowOf(key); r && r->env[0]) names.push_back(r->env);
  Status s = it->second;
  for (const char* name : names) {
    std::string why;
    switch (r3hd_live::Find(name, &why)) {
      case r3hd_live::State::kFailed: return {State::kFailed, why};
      case r3hd_live::State::kPending: s.state = State::kWaiting; break;
      default: break;
    }
  }
  return s;
}

// G6-P228 (D-457): what the generator reports about itself while the setting is on; null: nothing to add.
inline const char* FrameGenText(const Status& s) {
  using enum State;
  if (s.state != kApplied && s.state != kUnchanged) return nullptr;
  static constexpr std::pair<std::string_view, const char*> kTexts[] = {
      {"active", "On. The game is showing generated frames."},
      {"uneven", "On. Waiting for a steady frame rate."},
      {"display_pause", "Paused briefly: the display fell behind. It will try again."},
      {"display_limit", "Stopped: the display could not keep up with V-Sync on. Turn it off and on to try again."},
      {"gpu_pause", "Paused: the graphics card needs too long. It will try again."},
      {"failed", "Not working: the graphics driver refused it."}};
  for (const auto& [name, text] : kTexts)
    if (s.reason == name) return text;
  return nullptr;
}

}  // namespace r3hd_live_apply
