// Static geometry of a level, read from the player's own level files (.lvl / .ptr), for the baked ambient occlusion.
// A port of the walk in tools/r3hd_level_scene.py (Scene._walk, Scene._object); that file describes the layouts.
#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace r3plume {

// A static vertex buffer of the title begins with the first triangle of its element, byte for byte as in the level file.
// v = the three positions (12 bytes each, big-endian floats).
inline uint64_t MeshKey(const uint8_t* v0, const uint8_t* v1, const uint8_t* v2) {
  uint64_t h = 14695981039346656037ull;  // FNV-1a
  for (const uint8_t* v : {v0, v1, v2})
    for (int i = 0; i < 12; ++i) h = (h ^ v[i]) * 1099511628211ull;
  return h ? h : 1;  // 0 = no key
}

struct LevelObject {
  std::array<float, 12> world{};  // three rows: rotation / scale and translation
  bool identity = false;  // its vertices are world coordinates, so the title draws it with matMVP = view * projection
  // Things that Rayman can break are in the level file once per state (whole, damaged, remains), all in the same place, and
  // the title shows one of them.
  bool breakable = false;
};

struct LevelGeometry {
  struct Element {  // one draw of the title
    uint32_t object = 0;
    uint32_t firstTriangle = 0, triangles = 0;
    uint64_t key = 0;  // MeshKey of its first triangle
    std::array<float, 9> first{};  // this triangle in the coordinates of the object
  };
  std::vector<LevelObject> objects;
  std::vector<Element> elements;
  std::vector<std::array<float, 9>> triangles;  // world coordinates, counterclockwise seen from the visible side
  std::vector<uint8_t> occluder;  // per triangle: 1 = opaque; 0 = with holes (alpha test), blended or additive
  uint64_t source = 0;  // fingerprint of the files
};

// False if the level is not found or does not decode. `level` as the title writes it, any case.
bool ReadLevelGeometry(const std::filesystem::path& game, const std::string& level, LevelGeometry& out);

}  // namespace r3plume
