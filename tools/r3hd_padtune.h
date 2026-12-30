// G6-P205 (D-432): controller stick deadzones and camera sensitivity. Pure decisions, no SDK call:
// tools/r3hd_padtune_patch.py installs this header and calls it from the SDK's InputSystem::GetState for physical pads
// only (never the synthetic keyboard / mouse / NOP devices), after the D-115 / D-116 controller map; tools/r3hd_padtune_test.cpp
// drives it without the SDK.
//
// Evidence (RE_NOTES "Controller sticks: the title's dead zone and the camera's turn rate"):
//  * The title's poll sub_822331D8 zeroes every stick axis on its own whose magnitude is below 9830.0f (constant at
//    0x82014B70; 9830 / 32767 = 30.0 %), a square (per-axis) dead zone, then scales each axis by 100 / 32767
//    (0x82014B74) into the engine's 0 .. 100 analog force. Nothing in the port filters a stick before that.
//  * The camera is the title's camera scripts (StdCam), not an input layer: past its own threshold (about 0.7) the
//    horizontal stick turns it at a fixed rate; more deflection changes nothing (E-315). The mouse camera (D-138)
//    therefore buys stick time. A larger stick value cannot turn it faster, a smaller one stops it.
//
// Deadzone (per stick, of the PHYSICAL stick, so a drifting stick keeps its zone when D-116 exchanges the sticks): a
// per-axis remap that replaces the title's dead zone instead of adding a second one. A physical axis below the chosen
// zone D sends 0; from D to full it is spread linearly over the title's live range 9830 .. 32767, so the title starts
// to answer exactly at D and full deflection stays full (no lost saturation). At the default 30 % (= the title's own
// 9830) the value passes unchanged: bit-for-bit the original input.
//
// Camera sensitivity (of the GUEST right stick, whatever physical stick feeds it): 100 % = the title's own speed, also
// its fastest. Below 100 % the horizontal axis is sent on only that share of the guest's polls (sigma-delta, one poll =
// one guest frame), the rest as 0, like the mouse camera's stick time. The share comes from a table measured in the
// game (DutyFor, E-705), because the title's turn is not proportional to the share of polls.
// Only in gameplay (D-138's read-only facts: a world, not a front-end level, pause word 0) and not in Look Mode
// (D-143, where the title ignores the right stick); menus, pause, scenes before the first swap get the stick
// unchanged. The vertical axis is never modulated: the title moves the camera height only on a sustained push (E-315).
//
// Inverted camera (G6-P258, D-479): the horizontal axis, the vertical axis or both change sign where the stick moves the
// camera: the guest right stick in gameplay, and the guest left stick in Look Mode. Never in menus, pause or movement.
//
// Configuration (play.ps1 sets these from the Settings; absent = default; anything else than a plain integer in range
// = default and the start-up line says state=invalid): R3HD_PAD_LEFT_DEADZONE / R3HD_PAD_RIGHT_DEADZONE = 5 .. 60
// (percent, default 30), R3HD_PAD_CAMERA = 20 .. 100 (percent, default 100),
// R3HD_PAD_INVERT = off | horizontal | vertical | both (default off).
#pragma once

#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include "r3hd_live.h"  // G6-P221 (D-450): follows a live change; the launch value without one
#include "r3hd_mouse.h"  // D-138 / D-145: gameplay and Look Mode, read-only facts of the title

namespace r3hd_padtune {

inline constexpr int kFull = 32767;
inline constexpr int kTitleDeadzone = 9830;  // sub_822331D8: |axis| < 9830.0f -> 0
inline constexpr int kDefaultDeadzone = 30, kMinDeadzone = 5, kMaxDeadzone = 60;      // percent of full deflection
inline constexpr int kDefaultCamera = 100, kMinCamera = 20, kMaxCamera = 100;         // percent of the title's rate (E-705: below ~20 % it steps)
inline constexpr int kUsers = 4;

// Percent -> raw axis units (30 % -> 9830, the title's own).
inline int RawFromPercent(int percent) { return (percent * kFull + 50) / 100; }

// One physical axis through a dead zone of `zone` raw units (see the header comment). zone == kTitleDeadzone is the
// identity, the value untouched.
inline int16_t Axis(int16_t v, int zone) {
  if (zone == kTitleDeadzone) return v;
  int a = v < 0 ? -int(v) : int(v);
  if (a > kFull) a = kFull;  // -32768
  if (a < zone) return 0;
  const int span = kFull - zone;
  int out = kTitleDeadzone + ((a - zone) * (kFull - kTitleDeadzone) + span / 2) / span;
  if (out > kFull) out = kFull;
  return int16_t(v < 0 ? -out : out);
}

enum class State { kDefault, kCustom, kInvalid };

inline const char* StateName(State s) {
  return s == State::kCustom ? "custom" : s == State::kInvalid ? "invalid" : "default";
}

// A plain decimal integer in min..max, else fallback (and *bad = true when a value was given but not usable).
inline int Percent(const char* text, int min, int max, int fallback, bool* bad) {
  if (!text || !*text) return fallback;
  if (std::strlen(text) > 3) { *bad = true; return fallback; }
  int n = 0;
  for (const char* c = text; *c; ++c) {
    if (*c < '0' || *c > '9') { *bad = true; return fallback; }
    n = n * 10 + (*c - '0');
  }
  if (n < min || n > max) { *bad = true; return fallback; }
  return n;
}

struct Config {
  int left = kDefaultDeadzone, right = kDefaultDeadzone, camera = kDefaultCamera;  // percent
  bool invert_x = false, invert_y = false;
  State state = State::kDefault;

  static Config Parse(const char* left, const char* right, const char* camera, const char* invert = nullptr) {
    Config c;
    bool bad = false;
    c.left = Percent(left, kMinDeadzone, kMaxDeadzone, kDefaultDeadzone, &bad);
    c.right = Percent(right, kMinDeadzone, kMaxDeadzone, kDefaultDeadzone, &bad);
    c.camera = Percent(camera, kMinCamera, kMaxCamera, kDefaultCamera, &bad);
    const std::string turned = invert ? invert : "";
    c.invert_x = turned == "horizontal" || turned == "both";
    c.invert_y = turned == "vertical" || turned == "both";
    bad = bad || !(c.invert_x || c.invert_y || turned.empty() || turned == "off");
    const bool custom = !c.Default();
    c.state = bad ? State::kInvalid : custom ? State::kCustom : State::kDefault;  // a bad value is its default
    return c;
  }
  bool Default() const {
    return left == kDefaultDeadzone && right == kDefaultDeadzone && camera == kDefaultCamera && !invert_x && !invert_y;
  }

  // The camera's axes with the other sign: of the guest right stick in gameplay, of the left one in Look Mode.
  void Invert(int16_t& lx, int16_t& ly, int16_t& rx, int16_t& ry, bool gameplay, bool look) const {
    if (!gameplay) return;
    int16_t& x = look ? lx : rx;
    int16_t& y = look ? ly : ry;
    if (invert_x) x = int16_t(x == -32768 ? kFull : -x);
    if (invert_y) y = int16_t(y == -32768 ? kFull : -y);
  }

  // The PHYSICAL sticks' zones on the GUEST sticks' values: sticks_swapped = the D-116 map gave the guest's left stick
  // the physical right stick (and the right the left). Then the inverted camera.
  void ApplyDeadzones(int16_t& lx, int16_t& ly, int16_t& rx, int16_t& ry, bool sticks_swapped) const {
    const int guest_left = RawFromPercent(sticks_swapped ? right : left);
    const int guest_right = RawFromPercent(sticks_swapped ? left : right);
    lx = Axis(lx, guest_left), ly = Axis(ly, guest_left);
    rx = Axis(rx, guest_right), ry = Axis(ry, guest_right);
    Invert(lx, ly, rx, ry, r3hd_mouse::Gameplay(r3hd_mouse::Context()), r3hd_mouse::LookMode());
  }
};

// Percent of the title's own turn speed -> the share of polls (per mille) that carry the push. Not proportional:
// the title answers each isolated poll of a push with a short turn of its own (E-705), so a poll alone turns the
// camera further than a poll inside a held push. Measured in the game (E-705: hidden duty sweep, menu_20, 60 Hz
// guest polls, steady horizontal rate against the full push's ~74 deg/s, the median of E-705's full-rate holds);
// linear between the points. The title
// cannot turn smoothly much slower: 60 per mille still gives ~16 %, 40 per mille turns in visible steps.
struct DutyPoint { int percent, permille; };
inline constexpr DutyPoint kDutyTable[] = {
    {20, 110}, {22, 200}, {26, 300}, {29, 400}, {34, 500}, {42, 600},
    {50, 700}, {63, 800}, {78, 900}, {88, 950}, {100, 1000},
};

inline int DutyFor(int percent) {
  const int n = int(sizeof(kDutyTable) / sizeof(kDutyTable[0]));
  if (percent <= kDutyTable[0].percent) return kDutyTable[0].permille;
  for (int i = 1; i < n; ++i) {
    const DutyPoint a = kDutyTable[i - 1], b = kDutyTable[i];
    if (percent <= b.percent)
      return a.permille + ((percent - a.percent) * (b.permille - a.permille) + (b.percent - a.percent) / 2) /
                              (b.percent - a.percent);
  }
  return 1000;
}

// The camera's horizontal stick time, per guest user (D-325: a pad is a guest user of its own).
class CameraTurn {
  std::atomic<int> duty_;  // per mille of a push's polls that carry it; 1000 = all (the original)
  int sweep_[32] = {};
  int sweep_n_ = 0, sweep_i_ = 0;
  int acc_[kUsers] = {};
  bool held_[kUsers] = {};
  std::mutex mutex_;

 public:
  explicit CameraTurn(int percent) : duty_(percent >= 100 ? 1000 : DutyFor(percent)) {}

  // Test only: each new push takes the next duty of the list (cycling), per mille 1 .. 1000.
  void Sweep(const char* list) {
    for (const char* c = list; c && *c && sweep_n_ < 32;) {
      int v = 0, digits = 0;
      while (*c >= '0' && *c <= '9' && digits < 5) v = v * 10 + (*c++ - '0'), ++digits;
      if (digits && v >= 1 && v <= 1000) sweep_[sweep_n_++] = v;
      while (*c && (*c < '0' || *c > '9')) ++c;
    }
  }
  int Duty() const { return duty_; }
  // G6-P221 (D-450): a new camera speed from the next poll on. The running share keeps its place, so a held push
  // neither jumps nor stops.
  void SetPercent(int percent) { duty_ = percent >= 100 ? 1000 : DutyFor(percent); }

  // One guest poll of `user`: the guest right stick's horizontal value to send. live = gameplay and not Look Mode.
  int16_t Apply(uint32_t user, int16_t rx, bool live) {
    if ((duty_ >= 1000 && !sweep_n_) || user >= uint32_t(kUsers)) return rx;
    std::lock_guard<std::mutex> lock(mutex_);
    const int a = rx < 0 ? -int(rx) : int(rx);
    if (!live || a < kTitleDeadzone) {  // released (the title sees 0) or out of gameplay: the next push starts afresh
      held_[user] = false;
      return rx;
    }
    if (!held_[user]) {
      held_[user] = true;
      if (sweep_n_) duty_ = sweep_[sweep_i_++ % sweep_n_];
      acc_[user] = 1000 - duty_;  // the first poll of a push turns at once
    }
    acc_[user] += duty_;
    if (acc_[user] >= 1000) {
      acc_[user] -= 1000;
      return rx;
    }
    return 0;
  }
};

inline std::string Describe(const Config& c) {
  return "left_deadzone=" + std::to_string(c.left) + " right_deadzone=" + std::to_string(c.right) +
         " camera=" + std::to_string(c.camera) +
         (c.invert_x && c.invert_y ? " invert=both" : c.invert_x ? " invert=horizontal" : c.invert_y ? " invert=vertical" : "");
}

// The configuration in force: the launch one, or the one chosen while the game runs (G6-P221).
inline const Config& Get() {
  static r3hd_live::Cached<Config> config;
  return config.Get([] {
    const r3hd_live::Value left = r3hd_live::Env("R3HD_PAD_LEFT_DEADZONE");
    const r3hd_live::Value right = r3hd_live::Env("R3HD_PAD_RIGHT_DEADZONE");
    const r3hd_live::Value camera = r3hd_live::Env("R3HD_PAD_CAMERA");
    const r3hd_live::Value invert = r3hd_live::Env("R3HD_PAD_INVERT");
    return Config::Parse(left.c_str(), right.c_str(), camera.c_str(), invert.c_str());
  });
}


// Test only (tools/r3hd_padtune_game.py): a hidden run's scheduled pad state passes through the same deadzones and
// camera time as a physical pad's, so the effect can be measured in the game without opening a controller (D-053).
// Off unless both variables are set; tools/play.ps1 clears R3HD_PADTUNE_TEST.
inline bool ScheduleTest() {
  static const bool on = std::getenv("R3HD_NONINTRUSIVE") && std::getenv("R3HD_PADTUNE_TEST");
  return on;
}

// The camera time of this process. Test only: R3HD_PADTUNE_TEST_DUTY (a list of per-mille duties, one per push) when
// ScheduleTest(), for the E-705 calibration sweep.
inline CameraTurn& Camera() {
  static CameraTurn camera(Get().camera);
  static const bool swept = [] {
    if (ScheduleTest()) camera.Sweep(std::getenv("R3HD_PADTUNE_TEST_DUTY"));
    return true;
  }();
  (void)swept;
  if (!ScheduleTest() || !std::getenv("R3HD_PADTUNE_TEST_DUTY")) camera.SetPercent(Get().camera);
  return camera;
}

}  // namespace r3hd_padtune
