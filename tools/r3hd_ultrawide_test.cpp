// G6-P232: host test of the ultrawide decision (g6p210_aspect.h) and helpers (m2_host/r3hd_ultrawide.h). No game, no GPU.
#include "g6p210_aspect.h"
#include "m2_host/r3hd_ultrawide.h"

#include <cstdio>
#include <vector>

using namespace r3hd_ultrawide;
static int checks, failures;
static void Check(bool ok, const char* what) { ++checks; if (!ok) { ++failures; std::printf("FAIL %s\n", what); } }
static bool Near(double a, double b, double e = 1e-4) { return std::fabs(a - b) < e; }

static std::vector<uint8_t> Vertices(std::initializer_list<float> xs) {
  std::vector<uint8_t> v(xs.size() * kVertexBytes, 0x5A);
  size_t i = 0;
  for (float x : xs) StoreF(&v[i++ * kVertexBytes], x);
  return v;
}
static float X(const std::vector<uint8_t>& v, size_t i) { return LoadF(&v[i * kVertexBytes]); }

int main() {
  using namespace g6p210;
  for (const char* off : {"", "off", "ON", "16:9", "16:10", "32", "32:0", "32:9x", "40:9", "nan:1", ":9", "-32:-9"})
    Check(!ParseWide(off).on, off);
  Check(!ParseWide(nullptr).on, "unset");
  const Wide on = ParseWide("on"), forced = ParseWide("32:9");
  Check(on.on && on.forced == 0.0 && forced.on && Near(forced.forced, 32 / 9.0), "on and a forced shape");
  for (auto [w, h] : {std::pair{1280u, 720u}, {1920u, 1080u}, {1920u, 1200u}, {1366u, 768u}, {1024u, 768u}, {0u, 0u}, {1080u, 1920u}}) {
    Check(WideFactor(on, w, h, false) == 1.0f, "16:9 and narrower windows keep the title's own view");
    Check(WideFactor({}, w, h, false) == 1.0f, "off");
  }
  Check(Near(WideFactor(on, 2560, 1080, false), 4 / 3.0), "2560x1080");
  Check(Near(WideFactor(on, 3440, 1440, false), 3440 / 2560.0), "3440x1440");
  Check(Near(WideFactor(on, 3840, 1600, false), 1.35), "3840x1600");
  Check(Near(WideFactor(on, 5120, 1440, false), 2.0) && Near(WideFactor(on, 7680, 1080, false), 2.0), "32:9 is the widest");
  Check(WideFactor({}, 5120, 1440, false) == 1.0f && WideFactor(on, 5120, 1440, true) == 1.0f, "off, and while a movie plays");
  Check(Near(WideFactor(forced, 1280, 720, false), 2.0) && WideFactor(forced, 1280, 720, true) == 1.0f, "forced");

  // Scenes with a limit: never wider than it, 16:9 means the title's own view, other scenes as before.
  for (const Scene& scene : kScenes)
    for (auto [w, h] : {std::pair{1920u, 1080u}, {2560u, 1080u}, {3440u, 1440u}, {3840u, 1600u}, {5120u, 1440u}, {2560u, 720u}}) {
      const double free = WideFactor(on, w, h, false), held = WideFactor(on, w, h, false, SceneLimit(scene.level));
      Check(Near(held, free < scene.aspect / kGuestAspect ? free : scene.aspect / kGuestAspect) && held >= 1.0, scene.level);
      Check(WideFactor({}, w, h, false, scene.aspect) == 1.0f && WideFactor(on, w, h, true, scene.aspect) == 1.0f, "off, and a movie");
    }
  for (const auto& [w, h] : {std::pair{2560u, 1080u}, {3440u, 1440u}, {3840u, 1600u}})
    Check(Near(WideFactor(on, w, h, false, k21x9), WideFactor(on, w, h, false)), "a screen sold as 21:9 gets no bars from the 21:9 limit");
  Check(SceneLimit("COMMANDO") == k16x9 && SceneLimit("Ten_Map") == k21x9, "either case");
  for (const char* none : {"", "commando2", "command", "knaar_60", "wood_11", "menumap", "ten_ma"}) Check(SceneLimit(none) == 0.0f, none);
  Check(Near(WideFactor(forced, 0, 0, false), 2.0) && Near(WideFactor(forced, 0, 0, false, k21x9), 1.35), "a forced shape is held too");

  // The shape a frame carries: fits beside the width, and gives the window's own size back to the pixel.
  Check(PackWide(1.0f) == 0 && PackWide(0.5f) == 0 && PackWide(3.0f) == 0, "the title's own shape is 0");
  for (auto [w, h] : {std::pair{2560u, 1080u}, {3440u, 1440u}, {3840u, 1600u}, {5120u, 1440u}, {1720u, 720u}, {2560u, 720u}, {1917u, 803u}}) {
    const uint32_t shape = PackWide(WideFactor(on, w, h, false)), packet = 1280u | shape << kShapeShift;
    Check(packet >> kShapeShift == shape && (packet & 0xFFFu) == 1280u, "beside the width");
    Check(uint32_t(double(h) * (shape * 16u) / kPackedHeight + 0.5) == w && uint32_t(double(w) * kPackedHeight / (shape * 16u) + 0.5) == h, "fills the window");
    Check(uint64_t(kPackedHeight) * 100u < 1ull << 32, "the presenter's 32-bit scale");
  }

  for (const float wide : {4 / 3.0f, 43 / 32.0f, 1.35f, 2.0f}) {
    // Side planes: always outside the picture's edge, always under 90 degrees, unit length, signs kept.
    for (float fov = 0.4f; fov < 1.75f; fov += 0.01f) for (const float ratio : {720 / 1280.0f, 540 / 1280.0f}) {
      uint8_t r[208] = {};
      StoreF(r + 88, fov); StoreF(r + 140, 1.0f); StoreF(r + 156, -1.0f);
      if (!FixSidePlanes(r, ratio, wide)) { Check(fov * 0.75f / ratio * 0.5f >= 1.5f, "planes left alone only near 90 degrees"); continue; }
      const float picture = std::tan(fov / 2) / 1.3333f / ratio * wide;  // tangent of the edge
      const float x = LoadF(r + 140), z = LoadF(r + 148);
      Check(x > 0 && LoadF(r + 156) < 0 && LoadF(r + 164) == z, "plane signs");
      Check(Near(x * x + z * z, 1.0), "plane length");
      Check(-z / x >= picture * 0.999f, "plane outside the picture");
    }
    // 2D: shape and order kept, neighbours stay joined, full width untouched, only x is written.
    auto quad = Vertices({0.1f, 0.1f, 0.3f, 0.3f}), next = Vertices({0.3f, 0.3f, 0.35f, 0.35f});
    auto before = quad;
    Check(Narrow(quad.data(), 4, wide) && Narrow(next.data(), 4, wide), "2D quad");
    Check(Near((X(quad, 2) - X(quad, 0)) * wide, 0.2) && X(quad, 2) == X(next, 0), "shape kept and neighbours joined");
    Check(X(quad, 0) >= 0.5f - 0.5f / wide, "inside the 16:9 area");
    for (size_t i = 0; i < quad.size(); ++i) if (i % kVertexBytes >= 4) Check(quad[i] == before[i], "only x is written");
    auto full = Vertices({0.0f, 0.0f, 1.0f, 1.0f}); before = full;
    Check(!Narrow(full.data(), 4, wide) && full == before, "full width kept");
    auto mirrored = Vertices({0.9f, 0.9f, 0.1f, 0.1f});
    Check(Narrow(mirrored.data(), 4, wide) && X(mirrored, 0) > X(mirrored, 2), "a mirrored quad keeps its direction");
    for (float place : {2.0f, 50.0f, 97.0f}) {  // a scene point in percent, then drawn by the interface as a small quad
      const float x = FromScene(place, wide) / 100.0f;
      auto mark = Vertices({x - 0.01f, x - 0.01f, x + 0.01f, x + 0.01f});
      Check(Narrow(mark.data(), 4, wide) && Near((X(mark, 0) + X(mark, 2)) * 50.0f, place), "a mark stays on its scene point");
    }
    auto other = Vertices({0.2f, 1e20f, 0.3f}); before = other;
    Check(!Narrow(other.data(), 3, wide) && other == before, "anything else is left alone");
  }
  // A page: one rectangle over the whole picture, in any corner order. A strip, a part or a larger list is not one.
  const auto rectangle = [](float left, float top, float right, float bottom) {
    auto v = Vertices({left, right, right, left});
    const float y[4] = {top, top, bottom, bottom};
    for (size_t i = 0; i < 4; ++i) StoreF(&v[i * kVertexBytes + 4], y[i]);
    return v;
  };
  Check(CoversAll(rectangle(0, 0, 1, 1).data(), 4) && CoversAll(rectangle(1, 1, 0, 0).data(), 4) && CoversAll(rectangle(-0.1f, 0, 1, 1.2f).data(), 4), "a page");
  Check(!CoversAll(rectangle(0, 0, 1, 0.1f).data(), 4) && !CoversAll(rectangle(0, 0.9f, 1, 1).data(), 4), "cinematic bars are no page");
  Check(!CoversAll(rectangle(0.1f, 0, 1, 1).data(), 4) && !CoversAll(nullptr, 4) && !CoversAll(rectangle(0, 0, 1, 1).data(), 3), "a part is no page");
  auto same = Vertices({0.1f, 0.2f}); const auto was = same;
  Check(!Narrow(same.data(), 2, 1.0f) && !Narrow(nullptr, 4, 2.0f) && !Narrow(same.data(), 0, 2.0f) && same == was, "16:9: nothing");
  Check(QuadVertices(6) == 4 && QuadVertices(36) == 24 && QuadVertices(5) == 0, "quad list");
  std::printf("R3HD_ULTRAWIDE_TEST %s %d checks, %d failures\n", failures ? "FAIL" : "PASS", checks, failures);
  return failures != 0;
}
