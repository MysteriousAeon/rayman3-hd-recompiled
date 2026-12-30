// G6-P280: a wider field of view for the person who asks for it (R3HD_FIELD_OF_VIEW = wide10 | wide20 | wide30; anything else
// is the title's own view). Pure helpers; the hook is sub_821C0DC0's in m2_trace.cpp.
//
// The title keeps two angles in the camera record, +88 for the width and +92 for the height, and changes them itself when it
// zooms. sub_821C0DC0 makes the projection, the 3D-to-screen constants and the culling planes from them. For the length of that
// call both angles are wider, so that the picture shows 10, 20 or 30 % more to every side whatever the title's zoom is; then
// the title's own angles are put back, because sub_8211DAA8 compares them with the wanted ones in every frame.
//
// The planes come from the angles too and stay outside the picture: the title widens the ANGLE of the sides by 4/3, and
// tan(4/3 x) > 4/3 tan(x). kWidest keeps that side angle below 90 degrees.
//
// Film scenes (kFilmCamera) keep its framing: their actors wait just outside the picture.
#pragma once

#include <cmath>
#include <cstdint>
#include <cstring>

#include "r3hd_ultrawide.h"

namespace r3hd_view_angle {

inline constexpr uint32_t kAngles[2] = {88u, 92u};            // camera record
inline constexpr uint32_t kFilm = 0x82C06220u + 6996u;        // the object that plays film scenes (0: none yet) ...
inline constexpr uint32_t kFilmCamera = 96u;                  // ... and there: not 0 while its camera is used (sub_8210FA88)
inline constexpr float kWidest = 2.2f;                        // radians, the whole angle

inline float Parse(const char* value) {
  if (value && !std::strcmp(value, "wide10")) return 1.1f;
  if (value && !std::strcmp(value, "wide20")) return 1.2f;
  if (value && !std::strcmp(value, "wide30")) return 1.3f;
  return 1.0f;
}

inline float Widen(float angle, float factor) {
  if (!(angle > 0.0f && angle < kWidest) || !(factor > 1.0f)) return angle;
  const float wide = 2.0f * std::atan(std::tan(angle * 0.5f) * factor);
  return wide < kWidest ? wide : kWidest;
}

// For the length of one call.
class Wider {
 public:
  Wider(uint8_t* record, float factor) : record_(factor > 1.0f ? record : nullptr) {
    if (!record_) return;
    for (int i = 0; i < 2; ++i) {
      std::memcpy(own_[i], record_ + kAngles[i], 4);
      r3hd_ultrawide::StoreF(record_ + kAngles[i], Widen(r3hd_ultrawide::LoadF(own_[i]), factor));
    }
  }
  ~Wider() {
    if (record_)
      for (int i = 0; i < 2; ++i) std::memcpy(record_ + kAngles[i], own_[i], 4);
  }
  Wider(const Wider&) = delete;
  Wider& operator=(const Wider&) = delete;

 private:
  uint8_t* const record_;
  uint8_t own_[2][4]{};
};

}  // namespace r3hd_view_angle
