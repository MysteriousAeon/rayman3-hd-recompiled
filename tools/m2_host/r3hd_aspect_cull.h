// Native 16:10 (G6-P210): the top and bottom culling planes of the guest camera.
//
// Aspect1610ProjectionY scales the projection at 0x821C0EFC, so the picture shows more at the top and the bottom. The
// title does not take its culling planes from that projection: sub_821C0DC0 builds them from the 16:9 field of view and
// stores four inward unit normals in the camera record, and sub_8229FC70 tests every object's bounding sphere against
// them. Objects in the added strips were therefore dropped while still on screen. The left and right planes are correct
// (16:10 keeps the horizontal field of view); only the top and bottom normals (0, y, z) need the wider angle.
//
// The arithmetic is separate from the hook (m2_trace.cpp) so that tools/g6p210_aspect_regression.py can check it.
#pragma once

#include <cmath>
#include <cstdint>

namespace r3hd_aspect_cull {

inline constexpr uint32_t kPlaneYOffsets[2] = {176u, 192u};  // camera record: y of each normal, z in the next word

// Turns one unit normal to the field of view `y_scale` gives (0.9 at 16:10). y / z is the tangent of the half angle, so
// z is divided by the scale; the result is normalized again because the title compares it with a sphere radius.
inline bool WidenPlane(float& y, float& z, float y_scale) {
  const float wide_z = z / y_scale;
  const float len = std::sqrt(y * y + wide_z * wide_z);
  if (!(len > 1e-6f)) return false;  // unset or not finite: leave it alone
  y /= len;
  z = wide_z / len;
  return true;
}

}  // namespace r3hd_aspect_cull
