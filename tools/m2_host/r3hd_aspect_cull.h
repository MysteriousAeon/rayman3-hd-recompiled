// Native 16:10 (G6-P210): the top and bottom culling planes of the guest camera.
//
// Aspect1610ProjectionY scales the projection at 0x821C0EFC, so the picture shows more at the top and the bottom. The
// title does not take its culling planes from that projection: sub_821C0DC0 builds them from the 16:9 field of view and
// stores four outward unit normals in the camera record, and sub_8229FC70 drops an object whose bounding sphere lies
// wholly outside one of them. Objects in the added strips were therefore dropped while still on screen. The left and right planes are correct
// (16:10 keeps the horizontal field of view); only the top and bottom normals (0, y, z) need the wider angle.
//
// The hook (m2_trace.cpp) calls WidenCameraPlanes; tools/r3hd_aspect_cull_test.cpp checks the same code.
#pragma once

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>

namespace r3hd_aspect_cull {

// First word of a record sub_821C0DC0 builds projection and planes for. It leaves every other record's planes alone.
inline constexpr uint32_t kPerspectiveCamera = 103u;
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

// Call once after sub_821C0DC0 returns, with the host address of the camera record it was given. That function has just
// written all four planes from the 16:9 field of view, so there is no earlier result of ours to detect or to undo: at
// 16:9 the next call simply leaves the title's planes. Keep no state per record here (some records are on the guest
// stack). True when the planes were changed.
inline bool WidenCameraPlanes(uint8_t* record, float y_scale) {
  const auto load = [&](uint32_t offset) {
    const uint8_t* p = record + offset;
    return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
  };
  if (y_scale == 1.0f || load(0) != kPerspectiveCamera) return false;
  for (const uint32_t offset : kPlaneYOffsets) {
    uint32_t bits[2] = {load(offset), load(offset + 4)};
    float normal[2];
    std::memcpy(normal, bits, sizeof(normal));
    if (!WidenPlane(normal[0], normal[1], y_scale)) continue;
    std::memcpy(bits, normal, sizeof(bits));
    for (uint32_t i = 0; i < 8; ++i) record[offset + i] = uint8_t(bits[i / 4] >> (24 - 8 * (i % 4)));
  }
  return true;
}

// Which picture shape the title's views were built with. The shape can change at any moment (window size on another
// thread, start and end of a movie), but the title builds a view only when its field of view or its bars change. Every
// build reports the scale it used; the next camera update then asks once whether all views must be set up again. A build
// with another scale counts even when the shape has changed back since, for example a view built during a movie.
class ViewShape {
 public:
  // From the projection hook. Returns the scale, so projection and planes of one build always use the same value.
  float Build(float scale) {
    in_use_.store(scale, std::memory_order_relaxed);
    if (scale != shown_.load(std::memory_order_relaxed)) mixed_.store(true, std::memory_order_relaxed);
    return scale;
  }
  float InUse() const { return in_use_.load(std::memory_order_relaxed); }
  // True once per change. The caller then sets every view up again; builds during that set-up report as usual.
  bool NeedsSetUp(float scale) {
    const bool mixed = mixed_.exchange(false, std::memory_order_relaxed);
    return shown_.exchange(scale, std::memory_order_relaxed) != scale || mixed;
  }

 private:
  std::atomic<float> shown_{1.0f}, in_use_{1.0f};
  std::atomic<bool> mixed_{false};
};

}  // namespace r3hd_aspect_cull
