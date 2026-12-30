// G6-P295: larger subtitles for the person who asks for them (R3HD_SUBTITLE_SIZE = large | larger; anything else is the title's own
// size). Pure helpers; the hooks of sub_82225418 and sub_821E30E0 are in m2_trace.cpp.
//
// The title draws a text with sub_82225418(screen, text). Two of its callers matter: sub_8222CF00 draws the subtitles of movies, and
// sub_82226420 every text in one of 200 slots: menus, hints, and in the slot that a variable names the subtitles of voices. For the length of that call the text gets a larger size, a copy of its string in
// which the size codes \z \w \h are larger too, and another place: a voice's text grows downwards while the screen has room, because a
// hint about a button can stand right above it, and then upwards; a movie's text only upwards. sub_82224B10, the title's
// own measure, says how wide and high the text is; a text that would leave the screen gets the size that fits. The dark box
// behind it (sub_821E30E0, from the same two places) grows with it.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <string>

namespace r3hd_subsize {

// where sub_82225418 returns to: voices (first to measure, then to draw), movies
inline constexpr uint32_t kVoiceText[2] = {0x8222665Cu, 0x8222673Cu}, kMovieText = 0x8222D020u;
// where sub_821E30E0 returns to
inline constexpr uint32_t kVoiceBox = 0x8218C308u, kMovieBox = 0x8222CFECu;
inline constexpr uint32_t kSlots = 0x82C5C6E0u, kSlotBytes = 40, kSlotCount = 200;  // the texts sub_82226420 draws
inline constexpr uint32_t kVoiceSlot = 0x82837340u;                                 // the number of the voices' slot
inline uint32_t SlotOf(uint32_t number) { return number < kSlotCount ? kSlots + number * kSlotBytes : 0; }  // 0: none
// a text: +0 string, +4 x and +8 y as shares of the screen, +0x10 size, +0x1B not 0: size 1 instead
inline constexpr uint32_t kTextY = 8, kTextSize = 0x10, kTextPlain = 0x1B, kTextBytes = 0x1C;
// what sub_82224B10 reads: the size it is asked for, the font
inline constexpr uint32_t kSizeX = 0x82C5C584u, kSizeY = 0x82C5C580u, kFont = 0x82C5C569u;
// and what the title sets before every measurement of its own (sub_822258E8): the screen, the letters' width and height
inline constexpr uint32_t kScreen = 0x82BCE194u, kScaleX = 0x82839208u, kScaleY = 0x82839204u;
inline constexpr uint32_t kMovieTextAt = 0x82B3C458u;  // the text sub_8222CF00 draws; its string gets kMoviePrefix in front
inline constexpr const char* kMoviePrefix = "\\jc\\z140:";
inline constexpr size_t kLongest = 1024;             // bytes of a string; a longer one stays as it is
inline constexpr float kFill = 0.95f;                // of the screen's width

inline float Parse(const char* value) {
  if (value && !std::strcmp(value, "large")) return 1.25f;
  if (value && !std::strcmp(value, "larger")) return 1.5f;
  return 1.0f;
}

// The size for a text that is `width` of the screen's width at its own size: never smaller than its own.
inline float Fit(float wanted, float width) {
  if (!(wanted > 1.0f) || !(width > 0.0f) || !(width < 4.0f)) return 1.0f;
  return std::max(1.0f, std::min(wanted, kFill / width));
}

// The letters' width and height for a screen, as sub_822258E8 and sub_82225418 choose them.
struct Scale {
  float x = 0.8f, y = 0.8f;
};
inline Scale ScaleOf(float wide, float high) {
  Scale s;
  const float shape = high / wide;
  if (shape > 0.5625f) s.y = 0.5625f / shape;
  else if (shape < 0.5625f) s.x = shape * 1.7777778f;
  return s;
}

// \z140: \w120: \h90: are sizes in percent and count in place of the text's own size.
inline std::string Codes(const std::string& text, float factor) {
  std::string out;
  for (size_t i = 0; i < text.size();) {
    const bool code = text[i] == '\\' && i + 1 < text.size();
    if (code && (text[i + 1] == 'z' || text[i + 1] == 'w' || text[i + 1] == 'h')) {
      size_t end = i + 2;
      int percent = 0;
      while (end < text.size() && end < i + 6 && text[end] >= '0' && text[end] <= '9') percent = percent * 10 + (text[end++] - '0');
      if (end > i + 2 && end < text.size() && text[end] == ':') {
        out += text.substr(i, 2) + std::to_string(int(float(percent) * factor + 0.5f));
        i = end;
        continue;
      }
    }
    out += text[i++];
    if (code) out += text[i++];
  }
  return out;
}

// Every \l: starts another row.
inline float Rows(const std::string& text) {
  int rows = 1;
  for (size_t i = 0; i + 1 < text.size(); ++i)
    if (text[i] == '\\') rows += text[++i] == 'l';
  return float(rows);
}
// The part of `taller` that has to go upwards because the last row would end below kBottom. The title's y is the middle of the first row.
inline constexpr float kBottom = 0.95f;
inline float Rise(float y, float height, float taller, float rows) {
  return std::max(0.0f, std::min(taller, y + height * (rows - 0.5f) / rows + taller - kBottom));
}
// How far up the middle of the first row goes for that: less than nothing is down.
inline float Lift(float taller, float rise, float rows) { return rise - taller * 0.5f / rows; }

struct Box {
  float left, top, right, bottom;  // shares of the screen
};
// The dark box for a text that is `width` wide (share of the screen) and `taller` higher than at its own size, `rise` of it upwards. Its picture fades at
// both sides: 0.875 of it is dark. For a text that fills the screen the faded part lies outside.
inline constexpr float kDark = 0.875f, kOutside = 0.06f;
inline Box Grow(Box b, float width, float taller, float rise) {
  const float half = std::min(0.5f + kOutside, width * 0.5f / kDark + 0.01f), middle = (b.left + b.right) * 0.5f;
  if (!(half > 0.0f) || !(rise >= 0.0f) || !(taller >= rise)) return b;
  b.left = std::max(-kOutside, std::min(b.left, middle - half));
  b.right = std::min(1.0f + kOutside, std::max(b.right, middle + half));
  b.top = std::max(0.0f, b.top - rise);
  if (taller > rise) b.bottom = std::max(b.bottom, std::min(1.0f, b.bottom + taller - rise));
  return b;
}

}  // namespace r3hd_subsize
