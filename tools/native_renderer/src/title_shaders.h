// The shaders of the title, converted by port_game_shaders.py, with the microcode by which they are recognized.
//
// They are made from the game's data, so a program for other people must not contain them. There are two ways:
//   * built in (Direct3D 12, R3NR_EMBED_TITLE_SHADERS): the program is for the owner of the game who has built it,
//   * a pack in the cache folder (Vulkan): make_shader_pack.py makes it on the player's computer from the player's game.
#pragma once

#include <algorithm>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <string>
#include <string_view>
#include <vector>

#include "shader_pack.h"

namespace r3plume {

struct ShaderCode {
  const void* data = nullptr;  // nullptr = not converted (a substitute is used)
  size_t size = 0;
};

struct TitleShader {
  const char* name;
  const uint8_t* ucode;
  size_t ucodeSize;
  ShaderCode code;
  uint32_t extra;  // vertex: 1 = skipped; pixel: mask of samplers
};

struct TitleShaderSet {
  std::vector<TitleShader> vs, ps;
  ShaderCode shadowApply, red;  // the two full-screen passes
  std::string error;  // why there are none
};

void SetPackPath(const std::filesystem::path& path);  // before the first call of the next two
const ShaderPack& Pack();  // read and checked once; lives as long as the program
const TitleShaderSet& TitleShaders();  // loaded at the first call, any thread

// The same letters, whatever their case.
inline bool SameName(std::string_view a, std::string_view b) {
  return std::equal(a.begin(), a.end(), b.begin(), b.end(), [](char x, char y) { return std::tolower(uint8_t(x)) == std::tolower(uint8_t(y)); });
}

}  // namespace r3plume
