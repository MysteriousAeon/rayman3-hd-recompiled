// G6-P235: corrections and options that act on the title's own renderer state. Pure helpers; the hooks are in
// m2_trace.cpp ("G6-P235"). Everything here is off with the value "original", which is what Vanilla uses.
//
// texture_filter (R3HD_TEXTURE_FILTER): original | trilinear | aniso4 | aniso8 | aniso16
//   Device start-up (sub_821C4E70) sets linear minification and magnification for texture slots 0 to 3, once. The
//   title's end-of-frame anti-aliasing (sub_821DB128) then sets nearest for its own passes and nothing ever sets linear
//   again: from the second frame on the world is drawn with nearest texels between linear mip levels (VERIFIED: 1,002 of
//   1,030 world textures in ten kept records). The option gives the world pass (sub_8210DD98 .. sub_821DB128) the
//   start-up value back. The pass that puts the scene back together with its shadows (sub_821F78A0, which
//   prepares and draws it) reads colour and depth with nearest and the shadow map with linear and keeps that. Menus, fonts and the HUD are drawn after the world and keep nearest.
//   Anisotropy is the renderer's own option; it only acts on textures with linear filters and mip levels.
//
// edge_smoothing (R3HD_EDGE_SMOOTHING): original | corrected | off
//   The title smooths edges itself: MLAA (morphological anti-aliasing, the forerunner of SMAA) in three full-screen passes,
//   after the world and before the HUD: find steps in brightness, look up how far each step is from the ends of its edge,
//   blend with the neighbour across it. It knows one sample a pixel, so it cannot bring back what fell between samples;
//   for that there is msaa (rex/r3hd_msaa.h) and a higher render scale. "off" draws the passes with every weight at 0.
//   With "corrected" two mistakes
//   of the HD release and one of the larger picture are corrected, all in constants of its shaders:
//   * the weight pass reads the area table as 5 x 5 patterns of 32 distances (160 texels a side); the shipped table,
//     shaderTex\AreaMap.dds, is 85 x 85, 17 distances. Every weight is read at about half its distance;
//   * the weights are multiplied by 1.5. Next to a step they pass one half, so the edge turns over there;
//   * the passes step by 1 / 1280 and 1 / 720. In a picture drawn N times larger that is N pixels, and hardly any edge
//     is found (at 2x nothing visible is left of the smoothing).
//   Model of the passes against exact coverage, edge of slope 1:5: error 0.031 as shipped, 0.004 corrected.
//
// "none" (G6-P318, the console port's settings only): the three passes and the three copies of the picture they need are not drawn at all.
//   The picture is "off"'s; a weak graphics chip saves the time. The rest of the title's function runs, so every state is as after the passes.
//
// saving_box (R3HD_SAVING_BOX): original | light
//   The box behind "Saving..." is a plain rectangle, 0xC8000000: black at 78 %. The option draws that one box lighter.
#pragma once

#include <cstdint>
#include <cstdlib>
#include <cstring>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>  // G6-P221 (D-450)
#else
#include "../r3hd_live.h"   // the standalone test
#endif

namespace r3hd_picture {

inline bool Is(const char* value, const char* name) { return value && std::strcmp(value, name) == 0; }

// The renderer's anisotropy number (0 off, 3 = 4x, 4 = 8x, 5 = 16x), or -1 for the title's own filters.
inline int ParseFilter(const char* v) {
  return Is(v, "trilinear") ? 0 : Is(v, "aniso4") ? 3 : Is(v, "aniso8") ? 4 : Is(v, "aniso16") ? 5 : -1;
}
inline int Filter() {
  static r3hd_live::Cached<int> value;
  return value.Get([] { return ParseFilter(r3hd_live::Env("R3HD_TEXTURE_FILTER").c_str()); });
}
enum class Edges : uint8_t { kOriginal, kCorrected, kOff, kNone };
inline Edges ParseEdges(const char* v) {
  return Is(v, "corrected") ? Edges::kCorrected : Is(v, "off") ? Edges::kOff : Is(v, "none") ? Edges::kNone : Edges::kOriginal;
}
inline Edges Smoothing() {
  static r3hd_live::Cached<Edges> value;
  return value.Get([] { return ParseEdges(r3hd_live::Env("R3HD_EDGE_SMOOTHING").c_str()); });
}
inline bool LightSavingBox() {
  static r3hd_live::Cached<bool> value;
  return value.Get([] { return Is(r3hd_live::Env("R3HD_SAVING_BOX").c_str(), "light"); });
}
inline constexpr uint32_t kSavingBox = 0xC8000000u, kSavingBoxLight = 0x70000000u;

inline constexpr uint32_t kDevicePointer = 0x829A45D0u;      // the title's Direct3D device
inline constexpr uint32_t kSlots = 4;                        // what device start-up sets
inline constexpr uint32_t kEdgeVertexShader = 0x829A3F34u;   // neighbour offsets, passes 1 and 3
inline constexpr uint32_t kWeightPixelShader = 0x829A41ECu;  // pass 2
inline constexpr uint32_t kVertexCode = 32, kPixelCode = 24;  // in the shader object: its constants and microcode

inline uint32_t Load(const uint8_t* p) {
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
inline void Store(uint8_t* p, uint32_t v) {
  for (int i = 0; i < 4; ++i) p[i] = uint8_t(v >> (24 - 8 * i));
}
inline float AsFloat(uint32_t v) { float f; std::memcpy(&f, &v, 4); return f; }
inline uint32_t AsWord(float f) { uint32_t v; std::memcpy(&v, &f, 4); return v; }

// Four words as shipped, and what each becomes.
enum class To : uint8_t { kKeep, kStepX, kStepY, kDistances, kTableStep, kGain, kGainSwizzle };
struct Edit {
  bool vertex;         // which of the two shaders
  uint32_t words;      // how many of the four belong to it
  uint32_t shipped[4];
  To to[4];
};
inline constexpr Edit kEdits[] = {
    // c255 of the edge vertex shader: 1/1280, 1/720, -1/1280, -1/720
    {true, 4, {0x3A4CCCCDu, 0x3AB60B61u, 0xBA4CCCCDu, 0xBAB60B61u}, {To::kStepX, To::kStepY, To::kStepX, To::kStepY}},
    // c254, c255 of the weight pixel shader: -1.5, 1/720, -0.25/1280, 1/1280 and -1.5, 1/1280, -0.25/720, 0.9
    {false, 4, {0xBFC00000u, 0x3AB60B61u, 0xB94CCCCDu, 0x3A4CCCCDu}, {To::kKeep, To::kStepY, To::kStepX, To::kStepX}},
    {false, 4, {0xBFC00000u, 0x3A4CCCCDu, 0xB9B60B61u, 0x3F666666u}, {To::kKeep, To::kStepX, To::kStepY, To::kKeep}},
    // c252: 0.9, 1.5, 32, 1/159
    {false, 4, {0x3F666666u, 0x3FC00000u, 0x42000000u, 0x3BCE168Au}, {To::kKeep, To::kKeep, To::kDistances, To::kTableStep}},
    // Its last instruction, `mul oC0, r3, c252.yyyy` (1.5): the factor becomes c253.y, which is 1. c252.y itself is also
    // half of the search and stays. Off: c250.wwww, which is 0 (c250 = 8, -2, 0.5, 0).
    {false, 3, {0xC80F8000u, 0x0000B100u, 0xA103FC00u, 0}, {To::kKeep, To::kGainSwizzle, To::kGain, To::kKeep}},
};
inline constexpr int kEditCount = int(sizeof(kEdits) / sizeof(kEdits[0]));
inline constexpr uint32_t kSearch = 2048;  // both shaders' constants and code are smaller

inline uint32_t Corrected(const Edit& e, int i, Edges edges, float scale_x, float scale_y) {
  const uint32_t w = e.shipped[i];
  switch (e.to[i]) {
    case To::kStepX: return AsWord(AsFloat(w) / scale_x);
    case To::kStepY: return AsWord(AsFloat(w) / scale_y);
    case To::kDistances: return AsWord(17.0f);
    case To::kTableStep: return AsWord(1.0f / 84.0f);
    case To::kGain: return edges == Edges::kOff ? 0xA103FA00u : 0xA103FD00u;
    case To::kGainSwizzle: return edges == Edges::kOff ? 0x00001B00u : w;
    default: return w;
  }
}

// The only place in `size` bytes that holds the shipped words, or -1 (none or several).
inline int32_t Find(const uint8_t* p, uint32_t size, const Edit& e) {
  int32_t at = -1;
  for (uint32_t o = 0; o + 4 * e.words <= size; o += 4) {
    bool ok = true;
    for (uint32_t i = 0; ok && i < e.words; ++i) ok = Load(p + o + 4 * i) == e.shipped[i];
    if (!ok) continue;
    if (at >= 0) return -1;
    at = int32_t(o);
  }
  return at;
}

// The five edits as one: all are made or none. Holds the bytes it replaced and puts exactly those back.
class SmoothingEdits {
 public:
  enum class Result { kUnchanged, kApplied, kRestored, kNotFound };

  // Called before the passes are drawn. vertex / pixel: the shaders' constants and code, `kSearch` readable bytes each.
  Result Update(uint8_t* vertex, uint8_t* pixel, Edges edges, float scale_x, float scale_y) {
    if (vertex != vertex_ || pixel != pixel_) {  // other shader objects: the title loaded them again, as shipped
      vertex_ = vertex; pixel_ = pixel; state_ = State::kShipped;
    } else if (state_ == State::kApplied && Load(Place(kEditCount - 1) + 8) == kEdits[kEditCount - 1].shipped[2]) {
      state_ = State::kShipped;                  // the same place, written again
    }
    if (edges == Edges::kOriginal || edges == Edges::kNone || !vertex || !pixel) {
      if (state_ != State::kApplied) return Result::kUnchanged;
      for (int k = 0; k < kEditCount; ++k)
        for (uint32_t i = 0; i < kEdits[k].words; ++i) Store(Place(k) + 4 * i, before_[k][i]);
      state_ = State::kShipped;
      return Result::kRestored;
    }
    if (state_ == State::kRefused || (state_ == State::kApplied && edges == edges_ && scale_x == x_ && scale_y == y_)) return Result::kUnchanged;
    if (state_ == State::kShipped) {
      for (int k = 0; k < kEditCount; ++k) {
        at_[k] = Find(kEdits[k].vertex ? vertex : pixel, kSearch, kEdits[k]);
        if (at_[k] < 0) { state_ = State::kRefused; return Result::kNotFound; }
      }
      for (int k = 0; k < kEditCount; ++k)
        for (uint32_t i = 0; i < kEdits[k].words; ++i) before_[k][i] = Load(Place(k) + 4 * i);
    }
    for (int k = 0; k < kEditCount; ++k)
      for (uint32_t i = 0; i < kEdits[k].words; ++i)
        if (kEdits[k].to[i] != To::kKeep) Store(Place(k) + 4 * i, Corrected(kEdits[k], int(i), edges, scale_x, scale_y));
    state_ = State::kApplied; x_ = scale_x; y_ = scale_y; edges_ = edges;
    return Result::kApplied;
  }

 private:
  enum class State { kShipped, kApplied, kRefused };
  uint8_t* Place(int k) const { return (kEdits[k].vertex ? vertex_ : pixel_) + at_[k]; }
  uint8_t *vertex_ = nullptr, *pixel_ = nullptr;
  State state_ = State::kShipped;
  float x_ = 0, y_ = 0;
  Edges edges_ = Edges::kOriginal;
  int32_t at_[kEditCount] = {};
  uint32_t before_[kEditCount][4] = {};
};

}  // namespace r3hd_picture
