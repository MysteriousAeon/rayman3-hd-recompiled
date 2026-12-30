// Baked ambient occlusion: how much of the surroundings each piece of a level's surface sees, computed once with rays and
// kept in a sparse grid in the coordinates of the world. No Direct3D here.
//
// The grid: a voxel has six values, one per axis direction, each the average openness of the surfaces that face this way
// and pass near the voxel. So both sides of a thin wall stay apart. A surface with normal n reads the three directions it
// faces, weighted with n * n. Voxels are stored in bricks of 8 x 8 x 8, whose last layer repeats the first one of the next
// brick, so the GPU can filter inside a brick. Only bricks with some occlusion exist; everywhere else the value is 1.
//
// The rays are more than nine tenths of the work, so the graphics card can trace them (OcclusionTracer, implemented by
// occlusion_tracer.cpp). Everything else runs on the processor in both cases, and so do the rays if the card cannot.
#pragma once

#include <atomic>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <vector>

#include "level_geometry.h"

namespace r3plume {

constexpr float kAoVoxel = 0.5f;  // units of the title (Rayman is about 2 high)
constexpr int kAoBrick = 8, kAoCells = kAoBrick - 1;  // voxels per axis stored / covered by a brick
constexpr uint32_t kAoBrickBytes = kAoBrick * kAoBrick * kAoBrick * 2 * 4;  // RGBA8: +x +y +z, then a second block -x -y -z

struct BakedAo {
  int origin[3] = {};  // in bricks: the middle of the level. Some levels are far away from the origin of the world
  std::vector<uint32_t> keys;  // per brick: AoBrickKey of its position from there
  std::vector<uint8_t> texels;  // per brick: kAoBrickBytes, x fastest, then y, z
  std::vector<uint8_t> moving;  // per object of the level: 1 = it moves or breaks in the game and casts nothing
};

// Position of a brick (in bricks from BakedAo::origin) in 11 bits for x and y, 10 for z: 7168 x 7168 x 3584 units.
// 0xFFFFFFFF = outside of this range.
constexpr int kAoSide = 1024, kAoHeight = 512;  // half of it, in bricks
constexpr uint32_t AoBrickKey(int x, int y, int z) {
  const unsigned a = unsigned(x + kAoSide), b = unsigned(y + kAoSide), c = unsigned(z + kAoHeight);
  return a >= 2 * kAoSide || b >= 2 * kAoSide || c >= 2 * kAoHeight ? 0xFFFFFFFFu : a | (b << 11) | (c << 22);
}

// What a tracer needs, in the layout of shaders/r3_bake_rays.hlsl.
struct OcclusionScene {
  // Bounding volumes in the order of a walk through the tree: a ray that hits one goes on with the next node, a ray that
  // misses it with `skip`. Per node: lowest corner, skip; highest corner, first triangle << 8 | number (0 = no leaf).
  std::vector<uint32_t> nodes;  // 8 words each, the coordinates as float
  std::vector<float> triangles;  // 12 each: corner, n.x; first edge, n.y; second edge, n.z
  std::vector<float> directions;  // 4 each: the rays of a point around the z axis; the first `firstRays` cover all of it
  uint32_t rays = 0, firstRays = 0;
  float reach = 0, lift = 0;
};
struct OcclusionPoint {
  float p[3], n[3];
};
class OcclusionTracer {
 public:
  virtual ~OcclusionTracer() = default;
  // open[i]: 0 to 1, or negative for a point inside of another object. `gentle`: leave time for the picture of the game.
  // False: not possible (then the processor does it) or cancelled.
  virtual bool Trace(const OcclusionScene& scene, const std::vector<OcclusionPoint>& points, bool gentle,
                     const std::atomic<bool>& cancel, std::vector<float>& open) = 0;
};

// `moving`: objects that cast nothing, by index. `prepare` runs first on every thread. `tracer` may be null. False if `cancel`
// was set. *traced: the tracer has done the rays.
bool BakeOcclusion(const LevelGeometry& level, const std::vector<uint8_t>& moving, unsigned threads,
                   const std::function<void()>& prepare, const std::atomic<bool>& cancel, BakedAo& out,
                   OcclusionTracer* tracer = nullptr, bool gentle = false, bool* traced = nullptr);

bool SaveBakedAo(const std::filesystem::path& file, uint64_t source, const BakedAo& ao);
bool LoadBakedAo(const std::filesystem::path& file, uint64_t source, BakedAo& ao);  // false if missing, damaged or of another source

}  // namespace r3plume
