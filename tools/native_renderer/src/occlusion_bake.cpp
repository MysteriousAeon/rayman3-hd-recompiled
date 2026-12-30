// See occlusion_bake.h.
#include "occlusion_bake.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <limits>
#include <thread>
#include <unordered_map>
#include <utility>

namespace r3plume {
namespace {

// How far a surface darkens its surroundings; the effect fades evenly with the distance. Fitted to the picture of the
// real-time effect together with kExponent in baked_occlusion.cpp. With the settings of XeGTAO (3.64 units, full effect up
// to 38 % of it) the shadows were wide and pale: XeGTAO sees only what is on the screen and is darkest close to an edge.
constexpr float kReach = 2.5f;
constexpr int kRays = 128, kFirstRays = 32;
constexpr float kSpacing = 0.45f;  // distance of the sample points; below the voxel size, so that every voxel gets some
constexpr float kPatch = 4.0f;  // size at which a surface is no longer divided to find the parts with neighbors
constexpr float kScenery = 150.0f;  // surfaces longer than this are mountains and sky around the level
constexpr float kLift = 0.02f;  // start of a ray above its surface
constexpr float kOpen = 0.996f;  // bricks that are nowhere darker are not stored

struct Vec {
  float x = 0, y = 0, z = 0;
  float operator[](int i) const { return i == 0 ? x : i == 1 ? y : z; }
};
Vec operator+(Vec a, Vec b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
Vec operator-(Vec a, Vec b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
Vec operator*(Vec a, float s) { return {a.x * s, a.y * s, a.z * s}; }
float Dot(Vec a, Vec b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
Vec Cross(Vec a, Vec b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
float Length(Vec a) { return std::sqrt(Dot(a, a)); }
Vec Min(Vec a, Vec b) { return {std::min(a.x, b.x), std::min(a.y, b.y), std::min(a.z, b.z)}; }
Vec Max(Vec a, Vec b) { return {std::max(a.x, b.x), std::max(a.y, b.y), std::max(a.z, b.z)}; }

struct Box {
  Vec lo{1e30f, 1e30f, 1e30f}, hi{-1e30f, -1e30f, -1e30f};
  void Add(Vec p) {
    lo = Min(lo, p);
    hi = Max(hi, p);
  }
  void Add(const Box& b) {
    lo = Min(lo, b.lo);
    hi = Max(hi, b.hi);
  }
  float Area() const {
    const Vec d = hi - lo;
    return d.x < 0 ? 0.0f : d.x * d.y + d.y * d.z + d.z * d.x;
  }
  bool Overlaps(const Box& b) const {
    return lo.x <= b.hi.x && hi.x >= b.lo.x && lo.y <= b.hi.y && hi.y >= b.lo.y && lo.z <= b.hi.z && hi.z >= b.lo.z;
  }
};

struct Triangle {
  Vec a, e1, e2, n;  // n: unit normal towards the visible side
  bool scenery = false;
};

class Bvh {
 public:
  explicit Bvh(std::vector<Triangle> triangles) : tris_(std::move(triangles)) {
    if (tris_.empty()) return;
    boxes_.resize(tris_.size());
    for (size_t i = 0; i < tris_.size(); ++i) {
      boxes_[i].Add(tris_[i].a);
      boxes_[i].Add(tris_[i].a + tris_[i].e1);
      boxes_[i].Add(tris_[i].a + tris_[i].e2);
    }
    nodes_.reserve(tris_.size());
    nodes_.push_back({});
    Build(0, 0, uint32_t(tris_.size()), 0);
  }

  // Distance to the nearest triangle, or `reach`. *back: it was hit from its invisible side.
  float Trace(Vec o, Vec d, float reach, bool* back) const {
    *back = false;
    if (nodes_.empty()) return reach;
    const Vec inv{1.0f / Safe(d.x), 1.0f / Safe(d.y), 1.0f / Safe(d.z)};
    uint32_t stack[64];
    int top = 0;
    stack[top++] = 0;
    while (top) {
      const Node& node = nodes_[stack[--top]];
      if (!Hit(node.box, o, inv, reach)) continue;
      if (node.count) {
        for (uint32_t i = node.first; i < node.first + node.count; ++i) {
          const Triangle& t = tris_[i];
          const Vec p = Cross(d, t.e2);
          const float det = Dot(t.e1, p);
          if (std::abs(det) < 1e-9f) continue;
          const Vec s = o - t.a;
          const float u = Dot(s, p) / det;
          if (u < 0.0f || u > 1.0f) continue;
          const Vec q = Cross(s, t.e1);
          const float v = Dot(d, q) / det;
          if (v < 0.0f || u + v > 1.0f) continue;
          const float dist = Dot(t.e2, q) / det;
          if (dist > 1e-4f && dist < reach) {
            reach = dist;
            *back = Dot(d, t.n) > 0.0f;
          }
        }
      } else {
        stack[top++] = node.first;
        stack[top++] = node.first + 1;
      }
    }
    return reach;
  }

  // Is anything in the box in front of the plane through p with normal n? For scenery, other scenery does not count: where
  // distant mountains meet, nobody comes close enough to see a shadow, and there is a lot of it.
  bool AnyInFront(const Box& box, Vec p, Vec n, bool scenery) const {
    if (nodes_.empty()) return false;
    uint32_t stack[64];
    int top = 0;
    stack[top++] = 0;
    while (top) {
      const Node& node = nodes_[stack[--top]];
      if (!node.box.Overlaps(box)) continue;
      if (!node.count) {
        stack[top++] = node.first;
        stack[top++] = node.first + 1;
        continue;
      }
      for (uint32_t i = node.first; i < node.first + node.count; ++i) {
        if (!boxes_[i].Overlaps(box)) continue;
        const Triangle& t = tris_[i];
        if (scenery && t.scenery) continue;
        const float d0 = Dot(t.a - p, n), front = std::max({d0, d0 + Dot(t.e1, n), d0 + Dot(t.e2, n)});
        if (front > 0.03f) return true;
      }
    }
    return false;
  }

  // For the graphics card, see OcclusionScene.
  void Flatten(OcclusionScene& out) const {
    out.nodes.clear();
    out.triangles.clear();
    if (nodes_.empty()) return;
    out.nodes.reserve(nodes_.size() * 8);
    Flatten(0, out.nodes);
    out.triangles.reserve(tris_.size() * 12);
    for (const Triangle& t : tris_)
      out.triangles.insert(out.triangles.end(),
                           {t.a.x, t.a.y, t.a.z, t.n.x, t.e1.x, t.e1.y, t.e1.z, t.n.y, t.e2.x, t.e2.y, t.e2.z, t.n.z});
  }

 private:
  void Flatten(uint32_t node, std::vector<uint32_t>& out) const {
    const Node& n = nodes_[node];
    const auto add = [&](uint32_t leaf) {
      const float lo[3] = {n.box.lo.x, n.box.lo.y, n.box.lo.z}, hi[3] = {n.box.hi.x, n.box.hi.y, n.box.hi.z};
      const size_t at = out.size();
      out.resize(at + 8);
      std::memcpy(&out[at], lo, 12);
      out[at + 3] = uint32_t(at / 8 + 1);
      std::memcpy(&out[at + 4], hi, 12);
      out[at + 7] = leaf;
      return at;
    };
    if (n.count) {
      for (uint32_t i = 0; i < n.count; i += 255) add((n.first + i) << 8 | std::min(n.count - i, 255u));
      return;
    }
    const size_t at = add(0);
    Flatten(n.first, out);
    Flatten(n.first + 1, out);
    out[at + 3] = uint32_t(out.size() / 8);
  }

  struct Node {
    Box box;
    uint32_t first = 0, count = 0;  // count = 0: children first and first + 1
  };
  static float Safe(float v) { return std::abs(v) < 1e-12f ? (v < 0 ? -1e-12f : 1e-12f) : v; }
  static bool Hit(const Box& b, Vec o, Vec inv, float reach) {
    float near0 = 0.0f, far0 = reach;
    for (int k = 0; k < 3; ++k) {
      float t0 = (b.lo[k] - o[k]) * inv[k], t1 = (b.hi[k] - o[k]) * inv[k];
      if (t0 > t1) std::swap(t0, t1);
      near0 = std::max(near0, t0);
      far0 = std::min(far0, t1);
    }
    return near0 <= far0;
  }

  void Build(uint32_t node, uint32_t first, uint32_t count, int depth) {
    Box box, centers;
    for (uint32_t i = first; i < first + count; ++i) {
      box.Add(boxes_[i]);
      centers.Add(boxes_[i].lo + boxes_[i].hi);
    }
    nodes_[node].box = box;
    constexpr int kBins = 16;
    float best = float(count) * box.Area();
    int axis = -1, split = 0;
    if (count > 2 && depth < 60) {
      for (int k = 0; k < 3; ++k) {
        const float lo = centers.lo[k], width = centers.hi[k] - lo;
        if (!(width > 1e-6f)) continue;
        Box bins[kBins];
        uint32_t counts[kBins] = {};
        for (uint32_t i = first; i < first + count; ++i) {
          const int b = Bin((boxes_[i].lo + boxes_[i].hi)[k], lo, width, kBins);
          bins[b].Add(boxes_[i]);
          ++counts[b];
        }
        float right[kBins] = {};
        Box acc;
        uint32_t n = 0;
        for (int b = kBins - 1; b > 0; --b) {
          acc.Add(bins[b]);
          n += counts[b];
          right[b] = n ? acc.Area() * float(n) : 0.0f;
        }
        acc = {};
        n = 0;
        for (int b = 1; b < kBins; ++b) {
          acc.Add(bins[b - 1]);
          n += counts[b - 1];
          if (n == 0 || n == count) continue;
          const float cost = acc.Area() * float(n) + right[b] + box.Area() * 0.5f;
          if (cost < best) {
            best = cost;
            axis = k;
            split = b;
          }
        }
      }
    }
    if (axis < 0) {
      nodes_[node].first = first;
      nodes_[node].count = count;
      return;
    }
    const float lo = centers.lo[axis], width = centers.hi[axis] - lo;
    uint32_t mid = first;
    for (uint32_t i = first; i < first + count; ++i) {
      if (Bin((boxes_[i].lo + boxes_[i].hi)[axis], lo, width, kBins) >= split) continue;
      std::swap(boxes_[i], boxes_[mid]);
      std::swap(tris_[i], tris_[mid]);
      ++mid;
    }
    const uint32_t child = uint32_t(nodes_.size());
    nodes_.push_back({});
    nodes_.push_back({});
    nodes_[node].first = child;
    Build(child, first, mid - first, depth + 1);
    Build(child + 1, mid, first + count - mid, depth + 1);
  }
  static int Bin(float c, float lo, float width, int bins) { return std::min(bins - 1, int((c - lo) / width * float(bins))); }

  std::vector<Triangle> tris_;
  std::vector<Box> boxes_;
  std::vector<Node> nodes_;
};

struct Sample {
  Vec p, n;
  float open = 1, area = 0;  // open: negative = not a visible place
};

// The same set of directions for all points (cosine-weighted, Hammersley): what is left of its error is even, not noise.
std::vector<Vec> Directions() {
  std::vector<Vec> d(kRays);
  for (int i = 0; i < kRays; ++i) {
    uint32_t b = uint32_t(i);
    b = (b << 16) | (b >> 16);
    b = ((b & 0x55555555u) << 1) | ((b & 0xAAAAAAAAu) >> 1);
    b = ((b & 0x33333333u) << 2) | ((b & 0xCCCCCCCCu) >> 2);
    b = ((b & 0x0F0F0F0Fu) << 4) | ((b & 0xF0F0F0F0u) >> 4);
    b = ((b & 0x00FF00FFu) << 8) | ((b & 0xFF00FF00u) >> 8);
    const float u = (float(i) + 0.5f) / kRays, a = 6.2831853f * float(b * 2.3283064365386963e-10);
    const float r = std::sqrt(u);
    constexpr int kStep = kRays / kFirstRays;  // the first kFirstRays are spread over the whole hemisphere
    d[size_t(i / kStep + (i % kStep) * kFirstRays)] = {r * std::cos(a), r * std::sin(a), std::sqrt(1.0f - u)};
  }
  return d;
}

class Sampler {
 public:
  Sampler(const Bvh& bvh, const std::atomic<bool>& cancel, std::vector<Sample>& out) : bvh_(bvh), cancel_(cancel), out_(out) {}

  // Points on the surface, without the parts that have nothing in front of them within reach.
  void Surface(Vec a, Vec b, Vec c, Vec n, bool scenery) {
    if (cancel_) return;
    Box box;
    for (const Vec p : {a, b, c}) {
      box.Add(p - Vec{kReach, kReach, kReach});
      box.Add(p + Vec{kReach, kReach, kReach});
    }
    if (!bvh_.AnyInFront(box, a, n, scenery)) return;
    const float ab = Length(b - a), bc = Length(c - b), ca = Length(a - c), longest = std::max({ab, bc, ca});
    if (longest > kPatch) {
      if (longest == ab) {
        const Vec m = (a + b) * 0.5f;
        Surface(a, m, c, n, scenery);
        Surface(m, b, c, n, scenery);
      } else if (longest == bc) {
        const Vec m = (b + c) * 0.5f;
        Surface(a, b, m, n, scenery);
        Surface(a, m, c, n, scenery);
      } else {
        const Vec m = (c + a) * 0.5f;
        Surface(a, b, m, n, scenery);
        Surface(m, b, c, n, scenery);
      }
      return;
    }
    // Rows of points parallel to the longest edge, so that thin triangles do not get more points than others.
    Vec p = a, q = b, top = c;
    if (longest == bc) p = b, q = c, top = a;
    else if (longest == ca) p = c, q = a, top = b;
    const float area = 0.5f * Length(Cross(b - a, c - a));
    const int rows = std::max(1, int(std::ceil(2.0f * area / longest / kSpacing)));
    for (int i = 0; i < rows; ++i) {
      const float h = (float(i) + 0.5f) / float(rows), width = 1.0f - h;
      const int n1 = std::max(1, int(std::ceil(longest * width / kSpacing)));
      const float share = area * 2.0f * width / float(rows) / float(n1);
      for (int j = 0; j < n1; ++j) out_.push_back({p + (top - p) * h + (q - p) * (width * (float(j) + 0.5f) / float(n1)), n, 1, share});
    }
  }

 private:
  const Bvh& bvh_;
  const std::atomic<bool>& cancel_;
  std::vector<Sample>& out_;
};

// The openness of one point. R3Open in shaders/r3_bake_rays.hlsl does the same.
float Openness(const Bvh& bvh, const std::vector<Vec>& directions, Vec p, Vec n) {
  const float sign = n.z < 0 ? -1.0f : 1.0f, f = -1.0f / (sign + n.z), g = n.x * n.y * f;
  const Vec t{1.0f + sign * n.x * n.x * f, sign * g, -sign * n.x}, s{g, sign + n.y * n.y * f, -n.y};
  const Vec o = p + n * kLift;
  float closed = 0;
  int back = 0;
  int traced = 0;
  for (const Vec& d : directions) {
    if (traced++ == kFirstRays && closed == 0.0f) break;  // nothing near in any direction
    bool fromBehind;
    const float dist = bvh.Trace(o, t * d.x + s * d.y + n * d.z, kReach, &fromBehind);
    closed += std::clamp(1.0f - dist / kReach, 0.0f, 1.0f);
    back += fromBehind;
  }
  // A point inside another object (the floor under a crate) is never seen, but would darken the voxels around it.
  return back * 4 > kRays ? -1.0f : 1.0f - closed / kRays;
}

template <class F>
void Parallel(unsigned threads, const std::function<void()>& prepare, F&& f) {
  std::vector<std::thread> pool;
  for (unsigned i = 1; i < threads; ++i)
    pool.emplace_back([&f, &prepare, i] {
      if (prepare) prepare();
      f(i);
    });
  if (prepare) prepare();
  f(0);
  for (auto& t : pool) t.join();
}

int FloorDiv(int a, int b) { return a >= 0 ? a / b : -((b - 1 - a) / b); }

// The voxels of one brick from the samples around it.
bool FillBrick(int bx, int by, int bz, const std::vector<Sample>& samples, const uint32_t* first, const uint32_t* last,
               uint8_t* out) {
  constexpr int kN = kAoBrick;
  static thread_local std::array<float, kN * kN * kN * 6> sum, weight;
  sum.fill(0.0f);
  weight.fill(0.0f);
  for (; first != last; ++first) {
    const Sample& s = samples[*first];
    const Vec g = s.p * (1.0f / kAoVoxel) - Vec{float(bx * kAoCells), float(by * kAoCells), float(bz * kAoCells)};
    const int x0 = int(std::floor(g.x)), y0 = int(std::floor(g.y)), z0 = int(std::floor(g.z));
    for (int c = 0; c < 8; ++c) {
      const int x = x0 + (c & 1), y = y0 + ((c >> 1) & 1), z = z0 + (c >> 2);
      if (unsigned(x) >= unsigned(kN) || unsigned(y) >= unsigned(kN) || unsigned(z) >= unsigned(kN)) continue;
      // Very dark points are mostly hidden ones, in gaps and behind walls: they must not darken a visible surface next to them.
      const float w = s.area * (0.02f + s.open) * (1.0f - std::abs(g.x - float(x))) * (1.0f - std::abs(g.y - float(y))) * (1.0f - std::abs(g.z - float(z)));
      for (int k = 0; k < 3; ++k) {
        const float n = s.n[k];
        const size_t at = size_t(((z * kN + y) * kN + x) * 6 + k + (n < 0 ? 3 : 0));
        sum[at] += w * n * n * s.open;
        weight[at] += w * n * n;
      }
    }
  }
  float darkest = 1.0f;
  for (int z = 0; z < kN; ++z)
    for (int y = 0; y < kN; ++y)
      for (int x = 0; x < kN; ++x)
        for (int k = 0; k < 6; ++k) {
          const size_t at = size_t(((z * kN + y) * kN + x) * 6 + k);
          float v = 1.0f;
          if (weight[at] > 1e-7f) {
            v = sum[at] / weight[at];
          } else {  // no surface here: as the neighbors, so that a surface that ends does not get lighter at its edge
            float s = 0, w = 0;
            for (const auto& o : {std::array{-1, 0, 0}, {1, 0, 0}, {0, -1, 0}, {0, 1, 0}, {0, 0, -1}, {0, 0, 1}}) {
              const int i = x + o[0], j = y + o[1], l = z + o[2];
              if (unsigned(i) >= unsigned(kN) || unsigned(j) >= unsigned(kN) || unsigned(l) >= unsigned(kN)) continue;
              const size_t q = size_t(((l * kN + j) * kN + i) * 6 + k);
              s += sum[q];
              w += weight[q];
            }
            if (w > 1e-7f) v = s / w;
          }
          darkest = std::min(darkest, v);
          const size_t t = size_t(((((k < 3 ? 0 : kN) + z) * kN + y) * kN + x) * 4 + k % 3);
          out[t] = uint8_t(std::clamp(v, 0.0f, 1.0f) * 255.0f + 0.5f);
        }
  return darkest < kOpen;
}

constexpr uint32_t kMagic = 0x4F413352, kVersion = 6;  // "R3AO"; the version changes with the method or the format
struct Header {
  uint32_t magic = kMagic, version = kVersion;
  uint64_t source = 0;
  uint32_t bricks = 0, brickBytes = kAoBrickBytes, objects = 0;
  int32_t origin[3] = {};
};

FILE* Open(const std::filesystem::path& path, bool write) {
#ifdef _WIN32
  return _wfopen(path.c_str(), write ? L"wb" : L"rb");
#else
  return std::fopen(path.c_str(), write ? "wb" : "rb");
#endif
}

}  // namespace

bool BakeOcclusion(const LevelGeometry& level, const std::vector<uint8_t>& moving, unsigned threads,
                   const std::function<void()>& prepare, const std::atomic<bool>& cancel, BakedAo& out,
                   OcclusionTracer* tracer, bool gentle, bool* traced) {
  threads = std::clamp(threads, 1u, 64u);
  if (traced) *traced = false;
  out = {};
  out.moving = moving;
  out.moving.resize(level.objects.size());
  // Objects that move cast nothing, but their own surfaces get a value, as they are in the level file. Otherwise they would
  // show the values of what they cover there: beams under the planks of a bridge are almost black.
  // Things that can be broken take no part at all, and their surfaces stay bright. All their states are in the same place: a
  // snowman stood inside of its own remains and was almost black, and it left a black spot on the ground.
  std::vector<Triangle> surfaces, movers, breakable;
  for (const auto& e : level.elements) {
    for (uint32_t i = e.firstTriangle; i < e.firstTriangle + e.triangles; ++i) {
      const auto& t = level.triangles[i];
      Triangle r;
      r.a = {t[0], t[1], t[2]};
      r.e1 = Vec{t[3], t[4], t[5]} - r.a;
      r.e2 = Vec{t[6], t[7], t[8]} - r.a;
      const Vec n = Cross(r.e1, r.e2);
      const float l = Length(n);
      if (!(l > 1e-8f)) continue;
      r.n = n * (1.0f / l);
      r.scenery = std::max({Length(r.e1), Length(r.e2), Length(r.e2 - r.e1)}) > kScenery;
      if (!level.occluder[i]) continue;
      if (level.objects[e.object].breakable) {
        out.moving[e.object] = 1;
        breakable.push_back(r);
      } else {
        (out.moving[e.object] ? movers : surfaces).push_back(r);
      }
    }
  }
  const std::vector<Vec> directions = Directions();

  // 1. Points on the surfaces, and how open each of them is.
  std::vector<Sample> samples;
  bool onCard = tracer != nullptr;
  const auto measure = [&](const std::vector<Triangle>& from, const std::vector<Triangle>& around, bool bright = false) {
    const Bvh bvh(around);
    std::vector<std::vector<Sample>> parts(threads);
    std::atomic<size_t> next{0};
    Parallel(threads, prepare, [&](unsigned id) {
      Sampler sampler(bvh, cancel, parts[id]);
      for (size_t i; (i = next.fetch_add(16)) < from.size() && !cancel;)
        for (size_t j = i; j < std::min(i + 16, from.size()); ++j)
          sampler.Surface(from[j].a, from[j].a + from[j].e1, from[j].a + from[j].e2, from[j].n, from[j].scenery);
    });
    if (cancel) return false;
    const size_t first = samples.size();
    for (auto& p : parts) {
      samples.insert(samples.end(), p.begin(), p.end());
      p = {};
    }
    const size_t count = samples.size() - first;
    if (!count) return true;
    if (bright) {
      for (size_t i = first; i < samples.size(); ++i) samples[i].open = 1.0f;
      return true;
    }
    if (onCard) {
      OcclusionScene scene;
      bvh.Flatten(scene);
      for (const Vec& d : directions) scene.directions.insert(scene.directions.end(), {d.x, d.y, d.z, 0.0f});
      scene.rays = kRays;
      scene.firstRays = kFirstRays;
      scene.reach = kReach;
      scene.lift = kLift;
      std::vector<OcclusionPoint> points(count);
      for (size_t i = 0; i < count; ++i) {
        const Sample& s = samples[first + i];
        points[i] = {{s.p.x, s.p.y, s.p.z}, {s.n.x, s.n.y, s.n.z}};
      }
      std::vector<float> open;
      onCard = tracer->Trace(scene, points, gentle, cancel, open) && open.size() == count;
      if (cancel) return false;
      if (onCard) {
        for (size_t i = 0; i < count; ++i) samples[first + i].open = open[i];
        if (traced) *traced = true;
        return true;
      }
    }
    next = first;
    Parallel(threads, prepare, [&](unsigned) {
      for (size_t i; (i = next.fetch_add(256)) < samples.size() && !cancel;)
        for (size_t j = i; j < std::min(i + 256, samples.size()); ++j) samples[j].open = Openness(bvh, directions, samples[j].p, samples[j].n);
    });
    return !cancel;
  };
  if (!measure(surfaces, surfaces)) return false;
  if (!movers.empty()) {
    surfaces.insert(surfaces.end(), movers.begin(), movers.end());
    if (!measure(movers, surfaces)) return false;
  }
  if (!breakable.empty() && !measure(breakable, breakable, true)) return false;
  std::erase_if(samples, [](const Sample& s) { return s.open < 0.0f; });

  // 2. Which bricks each point touches. A point counts for its 8 voxels, and a brick shares its last layer with the next.
  // No value of a brick can be darker than its darkest point, so bricks without a dark point are left out here already.
  // They are counted from the middle one of the dark points: a sky far away does not move it.
  for (int k = 0; k < 3; ++k) {
    std::vector<float> dark;
    for (const Sample& s : samples)
      if (s.open < kOpen) dark.push_back(s.p[k]);
    if (dark.empty()) break;
    std::nth_element(dark.begin(), dark.begin() + ptrdiff_t(dark.size() / 2), dark.end());
    out.origin[k] = int(std::floor(dark[dark.size() / 2] / (kAoVoxel * kAoCells)));
  }
  const auto bricksOf = [&](const Sample& s, auto&& f) {
    int lo[3], hi[3];
    for (int k = 0; k < 3; ++k) {
      const int v = int(std::floor(s.p[k] / kAoVoxel));
      lo[k] = FloorDiv(v - 1, kAoCells) - out.origin[k];
      hi[k] = FloorDiv(v + 1, kAoCells) - out.origin[k];
    }
    for (int z = lo[2]; z <= hi[2]; ++z)
      for (int y = lo[1]; y <= hi[1]; ++y)
        for (int x = lo[0]; x <= hi[0]; ++x)
          if (const uint32_t key = AoBrickKey(x, y, z); key != 0xFFFFFFFFu) f(key);
  };
  std::unordered_map<uint32_t, uint32_t> place;  // brick key -> index into `bricks`
  struct Touched {
    uint32_t key, first, count;
  };
  std::vector<Touched> bricks;
  for (const Sample& s : samples)
    if (s.open < kOpen) bricksOf(s, [&](uint32_t key) {
      if (place.try_emplace(key, uint32_t(bricks.size())).second) bricks.push_back({key, 0, 0});
    });
  std::sort(bricks.begin(), bricks.end(), [](const Touched& a, const Touched& b) { return a.key < b.key; });
  for (uint32_t i = 0; i < uint32_t(bricks.size()); ++i) place[bricks[i].key] = i;
  std::vector<std::pair<uint32_t, uint32_t>> found;  // brick, sample
  found.reserve(samples.size());
  for (uint32_t i = 0; i < uint32_t(samples.size()); ++i)
    bricksOf(samples[i], [&](uint32_t key) {
      if (const auto it = place.find(key); it != place.end()) {
        found.push_back({it->second, i});
        ++bricks[it->second].count;
      }
    });
  uint32_t total = 0;
  for (Touched& b : bricks) {
    b.first = total;
    total += b.count;
    b.count = 0;
  }
  std::vector<uint32_t> touch(total);  // the samples of the first brick, of the second one, ...
  for (const auto& [brick, sample] : found) touch[bricks[brick].first + bricks[brick].count++] = sample;
  found = {};

  // 3. The bricks.
  std::vector<uint8_t> all(bricks.size() * kAoBrickBytes, 0), keep(bricks.size(), 0);
  std::atomic<size_t> next{0};
  Parallel(threads, prepare, [&](unsigned) {
    for (size_t i; (i = next.fetch_add(1)) < bricks.size() && !cancel;) {
      const uint32_t key = bricks[i].key, *const first = touch.data() + bricks[i].first;
      keep[i] = FillBrick(int(key & 2047) - kAoSide + out.origin[0], int((key >> 11) & 2047) - kAoSide + out.origin[1],
                          int(key >> 22) - kAoHeight + out.origin[2], samples, first, first + bricks[i].count,
                          all.data() + i * kAoBrickBytes);
    }
  });
  if (cancel) return false;
  for (size_t i = 0; i < bricks.size(); ++i) {
    if (!keep[i]) continue;
    out.keys.push_back(bricks[i].key);
    out.texels.insert(out.texels.end(), all.begin() + ptrdiff_t(i * kAoBrickBytes), all.begin() + ptrdiff_t((i + 1) * kAoBrickBytes));
  }
  return true;
}

bool SaveBakedAo(const std::filesystem::path& file, uint64_t source, const BakedAo& ao) {
  std::error_code ec;
  std::filesystem::create_directories(file.parent_path(), ec);
  std::filesystem::path temp = file;
  temp += ".tmp";  // a broken write never leaves a half file under the real name
  FILE* f = Open(temp, true);
  if (!f) return false;
  Header h;
  h.source = source;
  h.bricks = uint32_t(ao.keys.size());
  h.objects = uint32_t(ao.moving.size());
  std::copy_n(ao.origin, 3, h.origin);
  bool ok = std::fwrite(&h, sizeof h, 1, f) == 1;
  ok = ok && std::fwrite(ao.keys.data(), 4, ao.keys.size(), f) == ao.keys.size();
  ok = ok && std::fwrite(ao.moving.data(), 1, ao.moving.size(), f) == ao.moving.size();
  ok = ok && std::fwrite(ao.texels.data(), 1, ao.texels.size(), f) == ao.texels.size();
  ok = std::fclose(f) == 0 && ok;
  if (ok) std::filesystem::rename(temp, file, ec);
  if (!ok || ec) std::filesystem::remove(temp, ec);
  return ok && !ec;
}

bool LoadBakedAo(const std::filesystem::path& file, uint64_t source, BakedAo& ao) {
  std::error_code ec;
  const uint64_t size = std::filesystem::file_size(file, ec);
  if (ec) return false;
  FILE* f = Open(file, false);
  if (!f) return false;
  Header h, want;
  ao = {};
  bool ok = std::fread(&h, sizeof h, 1, f) == 1 && h.magic == want.magic && h.version == want.version && h.source == source &&
            h.brickBytes == kAoBrickBytes && size == sizeof h + h.objects + uint64_t(h.bricks) * (4 + kAoBrickBytes);
  if (ok) {
    std::copy_n(h.origin, 3, ao.origin);
    ao.keys.resize(h.bricks);
    ao.texels.resize(size_t(h.bricks) * kAoBrickBytes);
    ao.moving.resize(h.objects);
    ok = std::fread(ao.keys.data(), 4, h.bricks, f) == h.bricks &&
         std::fread(ao.moving.data(), 1, h.objects, f) == h.objects &&
         std::fread(ao.texels.data(), 1, ao.texels.size(), f) == ao.texels.size();
  }
  std::fclose(f);
  if (!ok) ao = {};
  return ok;
}

}  // namespace r3plume
