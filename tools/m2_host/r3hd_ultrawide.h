// G6-P232: a wider 3D view (Hor+) on 21:9 to 32:9 screens, through the title's own pixel shape. Pure helpers; the hooks
// are in m2_trace.cpp ("G6-P232"). Off unless the player turns it on (R3HD_ULTRAWIDE=on, rex/g6p210_aspect.h decides).
//
// View. The display record holds two factors, +8 for the width and +12 for the height, both 1.0 on the console.
// sub_821C0DC0 multiplies the viewport size by them before it builds the projection, the 3D-to-screen constants and the
// culling planes. With +8 = `wide` = (W / H) / (16 / 9) for the duration of that call, all of them are right for a W x H
// picture drawn into the title's 1280 x 720 buffer. Only the side planes need another value: the title multiplies the
// ANGLE of the field of view by the picture's shape, not its tangent, so they pass 90 degrees at 32:9 with a wide camera
// and drop visible objects. FixSidePlanes keeps the title's own 16:9 margin and scales the tangent.
//
// Interface. Everything 2D is written into one vertex buffer (36 bytes a vertex; x, y first, 0 to 1 across the picture)
// and drawn by the functions between 0x821E2768 and 0x821E7900. Narrow moves the vertices of one draw towards the middle
// by the same factor, so every shape and every distance inside the 16:9 area is as before. What covers the whole width
// (fades, backgrounds, cinematic bars) stays as wide as the picture. FromScene is for things that start at a 3D place.
//
// Painted pages. The menu draws a 16:9 painting over the whole picture and places its parts on it, so narrowing the parts
// alone would take them out of their frames. While such a page is shown the whole picture is 16:9, like a movie. A page is
// a picture that one of the menu's functions (0x82133000 to 0x8213A000) draws over everything; the title screen has none.
// The loading screen is one too. It has its own thread and draws past the 2D functions: sub_821C9DD0 draws and shows it.
//
// Scenes that end inside the picture. A few arcade games are a small stage in front of nothing. SceneLimit names the widest
// shape that still shows only stage; wider screens get bars there, never a stretched picture. R3HD_ULTRAWIDE_SCENES=off
// turns the limits off. Every entry needs pictures of the end of its scenery (G6-P232, section 8).
#pragma once

#include <cmath>
#include <cstdint>
#include <cstring>
#include <initializer_list>

namespace r3hd_ultrawide {

inline constexpr uint32_t kDisplayPixelWidth = 8u;  // display record: factor for the width
inline constexpr uint32_t kFirst2D = 0x821E2768u, kEnd2D = 0x821E7900u;  // return addresses of the 2D draws
inline constexpr uint32_t kFirstMenu = 0x82133000u, kEndMenu = 0x8213A000u;  // return addresses of the menu's pictures
inline constexpr uint32_t kVertexBytes = 36u;

inline float LoadF(const uint8_t* p) {
  const uint32_t v = uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
  float f;
  std::memcpy(&f, &v, 4);
  return f;
}
inline void StoreF(uint8_t* p, float f) {
  uint32_t v;
  std::memcpy(&v, &f, 4);
  for (int i = 0; i < 4; ++i) p[i] = uint8_t(v >> (24 - 8 * i));
}

// `level`: the title's name of the running level. 0 = no limit.
inline constexpr float k16x9 = 16.0f / 9.0f, k21x9 = 2.4f;  // 21:9 as sold: 2.37 to 2.40
struct Scene {
  const char* level;
  float aspect;
};
inline constexpr Scene kScenes[] = {
    {"commando", k16x9},  // Commando: a gorge open to both sides
    {"toudi_00", k16x9},  // 2D Madness: flat layers that begin at the edge of the 16:9 picture
    {"ten_map", k21x9},   // Racket Jump: the stands end at the lower left of a 32:9 picture
};
inline float SceneLimit(const char* level) {
  for (const Scene& scene : kScenes) {
    const char *a = scene.level, *b = level;
    while (*a && (*b | 0x20) == (*a | 0x20)) ++a, ++b;  // the title writes names in either case; '_' | 0x20 is no letter
    if (!*a && !*b) return scene.aspect;
  }
  return 0.0f;
}

// `record`: a perspective camera sub_821C0DC0 has just built. `view_ratio`: height / width of its viewport in pixels.
inline bool FixSidePlanes(uint8_t* record, float view_ratio, float wide) {
  const float half = LoadF(record + 88) * 0.75f / view_ratio * 0.5f;  // the title's own 16:9 angle
  if (!(half > 0.0f && half < 1.5f)) return false;
  const float t = std::tan(half) * wide, n = 1.0f / std::sqrt(1.0f + t * t);
  for (const uint32_t o : {140u, 156u}) {  // outward normal (+-cos, 0, -sin)
    StoreF(record + o, std::copysign(n, LoadF(record + o)));
    StoreF(record + o + 8, -t * n);
  }
  return true;
}

// Does this draw cover the whole picture? (Four corners of a rectangle; x and y from 0 to 1.)
inline bool CoversAll(const uint8_t* vertices, uint32_t count) {
  if (!vertices || count != 4u) return false;
  float low[2] = {1e9f, 1e9f}, high[2] = {-1e9f, -1e9f};
  for (uint32_t i = 0; i < count; ++i)
    for (uint32_t k = 0; k < 2; ++k) {
      const float v = LoadF(vertices + i * kVertexBytes + k * 4u);
      low[k] = v < low[k] ? v : low[k];
      high[k] = v > high[k] ? v : high[k];
    }
  return low[0] <= 0.002f && low[1] <= 0.002f && high[0] >= 0.998f && high[1] >= 0.998f;
}

// Vertices of a quad list draw: six indices for four vertices.
inline uint32_t QuadVertices(uint32_t indices) { return indices / 6u * 4u; }

// The vertices of one 2D draw. False: nothing to do (full width, or not a 2D vertex list after all).
inline bool Narrow(uint8_t* vertices, uint32_t count, float wide) {
  if (!vertices || !count || count > 4096u || !(wide > 1.0f)) return false;
  float low = 1e9f, high = -1e9f;
  for (uint32_t i = 0; i < count; ++i) {
    const float x = LoadF(vertices + i * kVertexBytes);
    if (!(x > -8.0f && x < 9.0f)) return false;
    low = x < low ? x : low;
    high = x > high ? x : high;
  }
  if (low <= 0.002f && high >= 0.998f) return false;
  for (uint32_t i = 0; i < count; ++i) {
    uint8_t* const x = vertices + i * kVertexBytes;
    StoreF(x, 0.5f + (LoadF(x) - 0.5f) / wide);
  }
  return true;
}

// Things of the interface that start at a place of the 3D scene (points that fly to the counter): sub_8227AC50 gives the
// place in percent of the whole picture. Widened first, it is right again after Narrow.
inline float FromScene(float percent, float wide) { return 50.0f + (percent - 50.0f) * wide; }

}  // namespace r3hd_ultrawide
