// G6-P263 (D-490): two comfort settings, both live. Installed as include/rex/r3hd_comfort.h by tools/r3hd_comfort_patch.py.
//
//   R3HD_BRIGHTNESS = 50..150 percent (default 100: the picture as it is). A curve over the last table every picture goes
//       through (the console's display gamma ramp): black stays black and white stays white, the tones between become lighter
//       or darker, so nothing is cut off. No work for the graphics card: only the table's 256 entries differ. It covers the
//       game, its films, menus and texts, in Direct3D 12 and Vulkan; the Settings panel and other overlays are not touched.
//   R3HD_VIBRATION = 0..100 percent (default 100). Both motors of every controller, before any driver sees the request.
//
//   R3HD_SOUND_MONO = off | on (default off; G6-P269, D-495). Left and right become their mean, in front and behind, so nothing is
//       heard on one side only: for one ear, one earphone or one speaker. Speech in the middle keeps its strength.
//   R3HD_SOUND_BACKGROUND = on | off | pause (default on). Off: silent while another window has the keyboard, with a short fade both
//       ways; the game goes on. Pause (G6-P287, D-516): the game stands still, too: the renderer waits before it ends a picture
//       and the sound worker before it asks the game for more, both without a lock, so the game's own threads soon wait for them.
//       A window that never had the keyboard counts as in front.
//
// With the defaults the table, the request and the sound are passed on untouched, bit by bit.
#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <thread>

#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>
#else
#include "r3hd_live.h"  // the standalone test
#endif

namespace r3hd_comfort {

// A whole number from `low` to `high`; anything else is the default.
inline int Percent(const char* text, int low, int high, int otherwise) {
  if (!text || !*text) return otherwise;
  char* end = nullptr;
  const long v = std::strtol(text, &end, 10);
  return *end || v < low || v > high ? otherwise : static_cast<int>(v);
}

inline double Curve(double x, int percent) { return std::pow(std::clamp(x, 0.0, 1.0), 100.0 / percent); }

// The 256-entry table: blue, green, red of 10 bits each, the two upper bits unused.
inline void Table256(const uint32_t* from, uint32_t* to, int percent) {
  for (int i = 0; i < 256; ++i) {
    uint32_t v = from[i] & 0xC0000000u;
    for (int shift = 0; shift < 30; shift += 10)
      v |= static_cast<uint32_t>(std::lround(1023.0 * Curve((from[i] >> shift & 1023) / 1023.0, percent))) << shift;
    to[i] = v;
  }
}

// The table of 128 straight pieces for red, green, blue in turn: where a piece starts (low half) and how much it rises (high half).
// The lowest six bits of both are always zero in the console.
inline void TablePieces(const uint32_t* from, uint32_t* to, int percent) {
  const auto at = [&](uint32_t v) { return static_cast<uint32_t>(std::lround(65472.0 * Curve(v / 65472.0, percent))) & 0xFFC0u; };
  for (int i = 0; i < 128 * 3; ++i) {
    const uint32_t start = from[i] & 0xFFFFu, rise = from[i] >> 16;
    const uint32_t a = at(start), b = at(std::min(start + rise, 65472u));
    to[i] = a | (b - a) << 16;
  }
}

struct Live {
  uint32_t generation = 0;
  int percent = 0;
  // True once after each real change; the first call only reads.
  bool Moved(const char* name, int low, int high) {
    const uint32_t now = r3hd_live::Generation();
    if (now == generation) return false;
    const bool first = !generation;
    generation = now;
    const int before = percent;
    percent = Percent(r3hd_live::Env(name).c_str(), low, high, 100);
    return !first && percent != before;
  }
};

// One renderer per process, and only its swap thread asks.
inline Live& Brightness() {
  static Live live;
  return live;
}
inline bool BrightnessMoved() { return Brightness().Moved("R3HD_BRIGHTNESS", 50, 150); }

// The table to upload: `table` itself at 100 percent.
inline const void* Ramp(const void* table, bool pieces) {
  if (!Brightness().percent) BrightnessMoved();
  const int percent = Brightness().percent;
  if (percent == 100) return table;
  static uint32_t own[128 * 3];
  const auto* from = static_cast<const uint32_t*>(table);
  pieces ? TablePieces(from, own, percent) : Table256(from, own, percent);
  return own;
}

inline uint16_t Vibration(uint16_t speed, int percent) {
  return static_cast<uint16_t>((uint32_t(speed) * uint32_t(percent) + 50) / 100);
}
// The present strength. Requests come from the title's threads, a few in a second at most.
inline int VibrationPercent() { return Percent(r3hd_live::Env("R3HD_VIBRATION").c_str(), 0, 100, 100); }


struct SoundChoice { bool mono = false, background = true, pause = false; };
inline SoundChoice Sound() {
  static r3hd_live::Cached<SoundChoice> now;   // two loads between changes: asked 190 times a second
  return now.Get([] {
    const auto background = r3hd_live::Env("R3HD_SOUND_BACKGROUND");
    return SoundChoice{r3hd_live::Env("R3HD_SOUND_MONO").text() == "on", background.text() != "off" && background.text() != "pause",
                       background.text() == "pause"};
  });
}

inline bool Away() {
  static const bool test = std::getenv("R3HD_NONINTRUSIVE") && std::getenv("R3HD_TEST_AWAY");  // hidden runs only: nobody ever looks at them
  return test || R3HDLiveTable()->away.load(std::memory_order_relaxed);
}
// The caller holds no lock. Returns at once unless the game is to stand still; `running`: false when the game is ending.
template <typename Running>
inline void StandStill(Running running) {
  while (Sound().pause && Away() && running()) std::this_thread::sleep_for(std::chrono::milliseconds(20));
}

inline void Mono(float* data, int frames, int channels) {
  for (int i = 0; i < frames; ++i, data += channels) {
    data[0] = data[1] = (data[0] + data[1]) * 0.5f;
    if (channels == 6) data[4] = data[5] = (data[4] + data[5]) * 0.5f;   // front left and right, centre, bass, back left and right
  }
}

// From `level` towards `to` by at most `step` in this block, evenly. Returns the level at the end.
inline float Fade(float* data, int frames, int channels, float level, float to, float step) {
  const float end = level + std::clamp(to - level, -step, step);
  for (int i = 0; i < frames; ++i)
    for (int c = 0; c < channels; ++c) *data++ *= level + (end - level) * float(i + 1) / float(frames);
  return end;
}

// The last step before the sound device; interleaved, 2 or 6 channels.
inline void Finish(float* data, int frames, int channels) {
  const SoundChoice choice = Sound();
  if (choice.mono) Mono(data, frames, channels);
  static std::atomic<float> level{1.0f};   // several streams may share it: the fade is then a little quicker
  const float now = level.load(std::memory_order_relaxed);
  const float to = (!choice.background || choice.pause) && Away() ? 0.0f : 1.0f;
  if (now != 1.0f || to != 1.0f) level.store(Fade(data, frames, channels, now, to, 0.1f), std::memory_order_relaxed);
}

}  // namespace r3hd_comfort
