// Checks tools/m2_host/r3hd_aspect_cull.h on a big-endian camera record, as the title lays it out. Run by
// tools/g6p210_aspect_regression.py.
#include <cstdio>
#include <random>
#include <vector>

#include "g6p210_aspect.h"
#include "m2_host/r3hd_aspect_cull.h"

using namespace r3hd_aspect_cull;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

struct Record {
  std::vector<uint8_t> b = std::vector<uint8_t>(216, 0xEE);
  void Word(uint32_t o, uint32_t v) { for (int i = 0; i < 4; ++i) b[o + i] = uint8_t(v >> (24 - 8 * i)); }
  uint32_t Word(uint32_t o) const { return uint32_t(b[o]) << 24 | uint32_t(b[o + 1]) << 16 | uint32_t(b[o + 2]) << 8 | b[o + 3]; }
  void Set(uint32_t o, float f) { uint32_t v; std::memcpy(&v, &f, 4); Word(o, v); }
  float Get(uint32_t o) const { const uint32_t v = Word(o); float f; std::memcpy(&f, &v, 4); return f; }
  // What sub_821C0DC0 leaves: outward unit normals (0, +-cos, -sin) of the half angle.
  void Build(float half) {
    Word(0, kPerspectiveCamera);
    Set(176, std::cos(half)); Set(180, -std::sin(half));
    Set(192, -std::cos(half)); Set(196, -std::sin(half));
  }
  // The title's test (sub_8229FC70): a sphere is dropped when it lies wholly outside a plane.
  bool Drops(float y, float z, float r) const {
    return Get(176) * y + Get(180) * z > r || Get(192) * y + Get(196) * z > r;
  }
};

int main() {
  for (const float half : {0.35f, 0.5f, 0.65f}) {
    const float t = std::tan(half);
    Record r;
    r.Build(half);
    const auto original = r.b;
    CHECK(!WidenCameraPlanes(r.b.data(), 1.0f) && r.b == original);  // 16:9: not one byte
    // A small object at depth 10 just inside each edge of the 16:10 picture.
    const float y = 10.0f * t / 0.9f * 0.995f;
    CHECK(r.Drops(y, 10.0f, 0.05f) && r.Drops(-y, 10.0f, 0.05f));  // the reported defect
    CHECK(WidenCameraPlanes(r.b.data(), 0.9f));
    CHECK(!r.Drops(y, 10.0f, 0.05f) && !r.Drops(-y, 10.0f, 0.05f));
    CHECK(r.Drops(y * 1.03f, 10.0f, 0.05f) && r.Drops(-y * 1.03f, 10.0f, 0.05f));  // and no wider than the picture
    for (const uint32_t o : kPlaneYOffsets) CHECK(std::fabs(std::hypot(r.Get(o), r.Get(o + 4)) - 1.0f) < 1e-6f);
    for (uint32_t i = 0; i < r.b.size(); ++i) {
      if ((i < 176 || i >= 184) && (i < 192 || i >= 200)) CHECK(r.b[i] == original[i]);  // nothing else is written
    }
    // The title rebuilds a record on every call: the result is the same each time, and 16:9 gets its own planes back.
    const auto wide = r.b;
    r.Build(half); WidenCameraPlanes(r.b.data(), 0.9f); CHECK(r.b == wide);
    r.Build(half); WidenCameraPlanes(r.b.data(), 1.0f); CHECK(r.b == original);
    // Not rebuilt (another record type): left alone, whatever its words hold.
    r.Word(0, 4);
    const auto other = r.b;
    CHECK(!WidenCameraPlanes(r.b.data(), 0.9f) && r.b == other);
  }
  Record bad;
  bad.Build(0.5f);
  for (const uint32_t o : {176u, 180u}) bad.Set(o, 0.0f);
  bad.Word(192, 0x7FC00000u);
  const auto before = bad.b;
  WidenCameraPlanes(bad.b.data(), 0.9f);
  CHECK(bad.b == before);  // unset or not finite
  // Live changes: the scale the host gives for each surface, and during a movie.
  using g6p210::ComputeYScale;
  using g6p210::Mode;
  CHECK(ComputeYScale(Mode::kAuto, 1280, 720, false) == 1.0f && ComputeYScale(Mode::kAuto, 1280, 800, false) == 0.9f);
  CHECK(ComputeYScale(Mode::kAuto, 1280, 800, true) == 1.0f && ComputeYScale(Mode::kForce16_9, 1280, 800, false) == 1.0f);
  CHECK(ComputeYScale(Mode::kAuto, 2560, 1080, false) == 1.0f && ComputeYScale(Mode::kAuto, 0, 0, false) == 1.0f);
  // A movie around a level load: the shape changes and changes back between two camera updates, with a view built between.
  {
    ViewShape s;
    CHECK(!s.NeedsSetUp(1.0f));                         // 16:9 from the start: never
    CHECK(s.NeedsSetUp(0.9f) && !s.NeedsSetUp(0.9f));   // once per change
    CHECK(s.Build(0.9f) == 0.9f && s.InUse() == 0.9f && !s.NeedsSetUp(0.9f));
    s.Build(1.0f);
    CHECK(s.NeedsSetUp(0.9f) && !s.NeedsSetUp(0.9f));
  }
  // Any order of events: after a camera update every view has the shape the update saw.
  {
    ViewShape s;
    std::mt19937 random(16);
    const float scales[4] = {1.0f, 0.9f, 0.87f, 0.93f};
    float scale = 1.0f, view[4] = {1.0f, 1.0f, 1.0f, 1.0f};
    int updates = 0, set_ups = 0, changes = 0;
    for (int i = 0; i < 200000; ++i) {
      const unsigned event = random() % 16;
      if (event == 0) { const float next = scales[random() % 4]; changes += next != scale; scale = next; }
      else if (event < 4) view[random() % 4] = s.Build(scale);  // field of view, bars, a new view
      else if (event == 4) s.Build(scale);                      // a record on the stack (portal)
      else {
        ++updates;
        if (s.NeedsSetUp(scale)) { ++set_ups; for (float& v : view) v = s.Build(scale); }
        for (const float v : view) CHECK(v == scale);
      }
    }
    CHECK(updates > 100000 && set_ups > 1000 && set_ups <= 2 * changes);
  }
  std::printf("R3HD_ASPECT_CULL_TEST %s\n", failures ? "FAIL" : "PASS");
  return failures != 0;
}
