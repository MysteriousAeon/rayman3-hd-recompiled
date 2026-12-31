// The shader pack of make_shader_pack.py (the format is described there), checked and taken apart. Only the C++ library, so
// that tools/g6p338_shader_pack_test.cpp runs it alone. The program asks before it gives up the emulated renderer
// (app_bridge.cpp) and again when the renderer loads the shaders (title_shaders.cpp).
#pragma once

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace r3plume {

constexpr uint32_t kPackVersion = 2;
// make_shader_pack.py --recipe: the conversion and the headers in shaders/ that this program was built with.
#if !defined(__PS4__)
constexpr char kPackRecipe[] = "22f55997b0a1b58e40419faadfbe15a4";
#else  // --recipe --target ps4: other headers, so the two kinds of pack refuse each other
constexpr char kPackRecipe[] = "fc7105dc026b6688dd84289cee4a5363";
#endif
constexpr size_t kPackMost = 64u << 20;  // bytes; a real one has 1.1 MB

struct PackShader {
  uint32_t kind, extra;  // kind: 0 = vertex, 1 = pixel, 2 = pass
  const char* name;
  const uint8_t *ucode, *code;  // code: nullptr = not converted
  uint32_t ucodeSize, codeSize;
};

struct ShaderPack {
  std::string problem = "missing";  // empty = usable; missing, damaged, version or recipe
  std::string id;                   // which pack this is, for the mark of a failed start
  std::vector<uint32_t> words;      // the entries point into it
  std::vector<PackShader> shaders;
};

inline uint32_t PackCrc32(const uint8_t* data, size_t size) {
  static const std::array<uint32_t, 256> table = [] {
    std::array<uint32_t, 256> t{};
    for (uint32_t i = 0; i < 256; ++i) {
      uint32_t c = i;
      for (int k = 0; k < 8; ++k) c = c & 1 ? 0xEDB88320u ^ (c >> 1) : c >> 1;
      t[i] = c;
    }
    return t;
  }();
  uint32_t c = 0xFFFFFFFFu;
  for (size_t i = 0; i < size; ++i) c = table[(c ^ data[i]) & 0xFF] ^ (c >> 8);
  return ~c;
}

inline std::string PackHex(const uint8_t* data, size_t size) {
  std::string s;
  for (size_t i = 0; i < size; ++i) s += "0123456789abcdef"[data[i] >> 4], s += "0123456789abcdef"[data[i] & 15];
  return s;
}

// file: open for reading in binary form, or nullptr. It is closed here.
inline ShaderPack ReadShaderPack(std::FILE* file) {
  ShaderPack p;
  if (!file) return p;
  p.problem = "damaged";
  size_t size = 0;
  for (size_t n = 1; n && size <= kPackMost; size += n) {
    p.words.resize((size + (512u << 10)) / 4);
    n = std::fread(reinterpret_cast<uint8_t*>(p.words.data()) + size, 1, p.words.size() * 4 - size, file);
  }
  const bool failed = std::ferror(file) != 0;
  std::fclose(file);
  if (failed || size > kPackMost || size < 8 || std::memcmp(p.words.data(), "R3SP", 4) != 0) return p;
  if (p.words[1] != kPackVersion) {
    p.problem = "version";
    return p;
  }
  constexpr size_t kHead = 64;
  if (size < kHead || size % 4 || p.words[3] != size) return p;
  p.words.resize(size / 4);
  const auto* bytes = reinterpret_cast<const uint8_t*>(p.words.data());
  if (PackCrc32(bytes + kHead, size - kHead) != p.words[12]) return p;
  size_t at = kHead / 4, vs = 0, ps = 0;
  bool shadow = false, red = false;
  const auto take = [&](uint32_t n) -> const uint8_t* {
    const size_t count = (size_t(n) + 3) / 4;
    if (count > p.words.size() - at) return nullptr;
    const auto* from = reinterpret_cast<const uint8_t*>(p.words.data() + at);
    at += count;
    return from;
  };
  for (uint32_t i = 0; i < p.words[2]; ++i) {
    if (p.words.size() - at < 5) return p;
    const uint32_t* row = p.words.data() + at;
    at += 5;
    const uint8_t *name = take(row[2]), *ucode = name ? take(row[3]) : nullptr, *code = ucode ? take(row[4]) : nullptr;
    if (!code || row[0] > 2 || !row[2] || name[row[2] - 1] != 0) return p;
    const uint8_t spirv[4] = {0x03, 0x02, 0x23, 0x07};
    if (row[4] && (row[4] % 4 || std::memcmp(code, spirv, 4) != 0)) return p;
    p.shaders.push_back({row[0], row[1], reinterpret_cast<const char*>(name), ucode, row[4] ? code : nullptr, row[3], row[4]});
    vs += row[0] == 0;
    ps += row[0] == 1;
    if (row[0] == 2 && row[4]) {
      shadow |= !std::strcmp(p.shaders.back().name, "r3_shadow_apply");
      red |= !std::strcmp(p.shaders.back().name, "r3_red");
    }
  }
  if (at != p.words.size() || !vs || !ps || !shadow || !red) return p;
  p.id = PackHex(bytes + 16, 16) + "-" + PackHex(bytes + 48, 4);
  p.problem = PackHex(bytes + 32, 16) == kPackRecipe ? "" : "recipe";
  return p;
}

// What to tell the person who has set it up, for the log.
inline const char* PackAdvice(const std::string& problem) {
  if (problem == "missing") return "there is no graphics file; make it with the setup on the computer";
  if (problem == "damaged") return "the graphics file is damaged or not complete; make it again";
  return "the graphics file belongs to another version of this program; make it again with this version's setup";
}

// --- the mark of a start that failed (plume_failed.flag): three lines, reason, pack=ID, build=REVISION ---

inline std::string FailureMark(const std::string& reason, const std::string& pack, const std::string& build) {
  std::string line = reason.empty() ? "init_failed" : reason;
  for (char& c : line)
    if (c == '\n' || c == '\r') c = ' ';
  return line.substr(0, 400) + "\npack=" + pack + "\nbuild=" + build + "\n";
}

// Does the mark speak about this pack and this program? A repaired pack or a new version gets a try of its own.
// An empty mark was cut off while it was written, by a console that stood still: it applies.
inline bool FailureMarkApplies(const std::string& mark, const std::string& pack, const std::string& build) {
  if (mark.empty()) return true;
  const size_t end = mark.find('\n');
  return end != std::string::npos && mark.compare(end, std::string::npos, "\npack=" + pack + "\nbuild=" + build + "\n") == 0;
}

}  // namespace r3plume
