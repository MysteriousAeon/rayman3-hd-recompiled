// G6-P280 host test of tools/m2_host/r3hd_view_angle.h: a wider field of view. No game, no renderer.
#include <cstdio>
#include <cstdlib>

#include "m2_host/r3hd_view_angle.h"

static int checks = 0, failures = 0;
static void Check(bool ok, const char* what) {
  ++checks;
  if (!ok) {
    ++failures;
    std::printf("FAIL %s\n", what);
  }
}

int main() {
  using namespace r3hd_view_angle;
  using r3hd_ultrawide::LoadF, r3hd_ultrawide::StoreF;
  Check(Parse(nullptr) == 1.0f && Parse("") == 1.0f && Parse("original") == 1.0f && Parse("wide40") == 1.0f, "anything else is the title's own view");
  Check(Parse("wide10") == 1.1f && Parse("wide20") == 1.2f && Parse("wide30") == 1.3f, "the three values");
  for (const float factor : {1.1f, 1.2f, 1.3f})
    for (float angle = 0.1f; angle < 1.9f; angle += 0.05f) {
      const float wide = Widen(angle, factor);
      if (wide < kWidest) Check(std::fabs(std::tan(wide / 2) / std::tan(angle / 2) - factor) < 1e-3f, "so much more of the scene at every zoom");
      const float side = wide * (4.0f / 3.0f) / 2;  // the title's own rule for the planes at the sides
      Check(side < 1.5707f && std::tan(side) >= std::tan(wide / 2) * (4.0f / 3.0f), "the planes stay outside the picture");
    }
  Check(Widen(2.19f, 1.3f) == kWidest && Widen(2.5f, 1.3f) == 2.5f && Widen(0.0f, 1.3f) == 0.0f && Widen(-1.0f, 1.3f) == -1.0f && Widen(1.0f, 1.0f) == 1.0f, "limits");
  uint8_t record[256], was[256];
  for (int i = 0; i < 256; ++i) record[i] = uint8_t(i * 7);
  StoreF(record + 88, 1.0f);
  StoreF(record + 92, 0.8f);
  std::memcpy(was, record, sizeof(was));
  {
    const Wider wider(record, 1.2f);
    Check(LoadF(record + 88) == Widen(1.0f, 1.2f) && LoadF(record + 92) == Widen(0.8f, 1.2f), "both angles, for the length of the call");
    std::memcpy(was + 88, record + 88, 8);
    Check(!std::memcmp(was, record, sizeof(was)), "nothing else");
    StoreF(record + 132, 5.0f);
  }
  Check(LoadF(record + 88) == 1.0f && LoadF(record + 92) == 0.8f && LoadF(record + 132) == 5.0f, "the title's own angles are back, its results stay");
  std::memcpy(was, record, sizeof(was));
  { const Wider none(record, 1.0f), nowhere(nullptr, 1.3f); Check(!std::memcmp(was, record, sizeof(was)), "off: nothing is touched"); }
  std::printf("R3HD_VIEW_ANGLE_TEST %s %d checks, %d failures\n", failures ? "FAIL" : "PASS", checks, failures);
  return failures != 0;
}
