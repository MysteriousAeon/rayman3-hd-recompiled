#pragma once
// G6-P291 (D-521): the renderer's shader storage is complete before the first play.
//
// The renderer keeps every shader and pipeline it has met in <cache>/shaders/shareable and makes them all at the next start. On a
// first play, or in a level never visited, that storage does not know them: the pipeline is made while the game runs, and until
// then what it draws is missing. This adds the shaders and pipelines that are not in the storage yet.
//
// The program ships no shader. r3hd_first_shaders_table.h says where each one lies in the player's own game files (file, place,
// length) and which few words the title's graphics library changes when it binds a vertex format; the pipelines are render states.
// If a file differs from the measured one, nothing is written. What is there is never changed or removed: records are added at the
// end, the way the renderer adds them. The renderer checks each record itself.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <functional>
#include <set>
#include <string>
#include <vector>

namespace r3hd_first {

struct Shader {
  uint64_t hash;      // XXH3 of the microcode, the renderer's name for it
  uint8_t pixel;      // 1: pixel shader
  uint8_t source;     // index into Table::sources
  uint32_t offset;    // bytes into the source
  uint16_t words;
  uint16_t patch, patches;  // range in Table::patches
};
struct Patch {
  uint16_t word;
  uint32_t value;     // as it stands in the file, read little-endian
};
struct Source {
  const char* path;   // below the game's folder; nullptr: the loaded program in the title's memory
  uint32_t offset;    // the title's address, for the loaded program
  uint32_t size;
  uint64_t fnv;       // FNV-1a of the whole range
};
struct Pipelines {
  const char* suffix;       // rtv.d3d12.xpso, fbo.vk.xpso
  uint32_t header[3];       // what the renderer writes and expects at the start of the file
  uint32_t record;          // bytes per record; the first eight are the record's own hash
  const uint8_t* data;
  uint32_t count;
};
struct Table {
  const Source* sources;
  uint32_t source_count;
  const Shader* shaders;
  uint32_t shader_count;
  const Patch* patches;
  const Pipelines* pipelines;
  uint32_t pipelines_count;
};

inline uint64_t Fnv(const uint8_t* p, size_t n) {
  uint64_t h = 0xCBF29CE484222325ull;
  for (size_t i = 0; i < n; ++i) h = (h ^ p[i]) * 0x100000001B3ull;
  return h;
}

inline bool ReadAll(const std::filesystem::path& p, std::vector<uint8_t>& out) {
  std::error_code e;
  const auto size = std::filesystem::file_size(p, e);
  if (e || size > (64u << 20)) return false;
#ifdef _WIN32
  FILE* f = _wfopen(p.c_str(), L"rb");
#else
  FILE* f = std::fopen(p.c_str(), "rb");
#endif
  if (!f) return false;
  out.resize(size_t(size));
  const bool ok = out.empty() || std::fread(out.data(), out.size(), 1, f) == 1;
  std::fclose(f);
  return ok;
}

// The whole new file beside the old one, then exchanged: a start that is stopped halfway leaves the old storage.
inline bool Replace(const std::filesystem::path& p, const std::vector<uint8_t>& data) {
  auto next = p;
  next += ".new";
#ifdef _WIN32
  FILE* f = _wfopen(next.c_str(), L"wb");
#else
  FILE* f = std::fopen(next.c_str(), "wb");
#endif
  if (!f) return false;
  bool ok = std::fwrite(data.data(), data.size(), 1, f) == 1;
  ok = std::fclose(f) == 0 && ok;
  std::error_code e;
  if (ok) std::filesystem::rename(next, p, e);
  if (!ok || e) {
    std::error_code ignored;
    std::filesystem::remove(next, ignored);
    return false;
  }
  return true;
}

template <typename T>
inline void Put(std::vector<uint8_t>& out, const T& v) {
  const auto* p = reinterpret_cast<const uint8_t*>(&v);
  out.insert(out.end(), p, p + sizeof(T));
}

inline constexpr uint32_t kShaderHeader[2] = {0x48534558u, 0x19122020u};  // 'XESH', version 0x20201219 byte-swapped

struct Result {
  int shaders = 0, pipelines = 0;   // added
  const char* note = "ok";
};

// folder: <cache>/shaders/shareable. image: the loaded program's bytes at an address, or nullptr.
inline Result Complete(const Table& t, const std::filesystem::path& folder, const std::string& title, const std::filesystem::path& game,
                       const std::function<const uint8_t*(uint32_t address, uint32_t size)>& image) {
  Result r;
  std::error_code e;
  const auto shader_file = folder / (title + ".xsh");
  std::vector<uint8_t> have;
  std::set<uint64_t> known;
  if (std::filesystem::exists(shader_file, e)) {
    if (!ReadAll(shader_file, have)) return r.note = "storage not readable", r;
    if (have.size() < 8 || std::memcmp(have.data(), kShaderHeader, 8)) return r.note = "storage of another version", r;
    size_t at = 8;
    while (at + 12 <= have.size()) {
      uint64_t hash;
      uint32_t words;
      std::memcpy(&hash, &have[at], 8);
      std::memcpy(&words, &have[at + 8], 4);
      const size_t next = at + 12 + size_t(words & 0x7FFFFFFFu) * 4;
      if (next > have.size()) break;
      known.insert(hash);
      at = next;
    }
    if (at != have.size()) return r.note = "storage ends in the middle", r;  // the renderer cuts it; the next start adds
  } else {
    Put(have, kShaderHeader);
  }

  std::vector<uint8_t> add;
  std::set<uint64_t> usable = known;
  std::vector<std::vector<uint8_t>> files(t.source_count);
  std::vector<int> state(t.source_count, 0);  // 0 not looked at, 1 good, -1 not the measured one
  std::vector<const uint8_t*> bytes(t.source_count, nullptr);
  for (uint32_t i = 0; i < t.shader_count; ++i) {
    const Shader& s = t.shaders[i];
    if (known.count(s.hash) || s.source >= t.source_count) continue;
    const Source& from = t.sources[s.source];
    int& good = state[s.source];
    if (!good) {
      if (from.path) {
        auto& f = files[s.source];
        if (ReadAll(game / from.path, f) && f.size() == from.size) bytes[s.source] = f.data();
      } else if (image) {
        bytes[s.source] = image(from.offset, from.size);
      }
      good = bytes[s.source] && Fnv(bytes[s.source], from.size) == from.fnv ? 1 : -1;
    }
    const uint32_t size = uint32_t(s.words) * 4;
    if (good < 0 || size > from.size || s.offset > from.size - size) continue;
    std::vector<uint8_t> code(bytes[s.source] + s.offset, bytes[s.source] + s.offset + size);
    for (uint32_t k = 0; k < s.patches; ++k) {
      const Patch& p = t.patches[s.patch + k];
      if (p.word < s.words) std::memcpy(&code[size_t(p.word) * 4], &p.value, 4);
    }
    Put(add, s.hash);
    Put(add, uint32_t(s.words) | uint32_t(s.pixel) << 31);
    add.insert(add.end(), code.begin(), code.end());
    usable.insert(s.hash);
    ++r.shaders;
  }
  for (int g : state)
    if (g < 0) r.note = "a game file is not the measured one";
  if (usable.empty()) return r;
  std::filesystem::create_directories(folder, e);
  if (r.shaders) {
    have.insert(have.end(), add.begin(), add.end());
    if (!Replace(shader_file, have)) return r.shaders = 0, r.note = "storage not writable", r;
  }

  for (uint32_t i = 0; i < t.pipelines_count; ++i) {
    const Pipelines& p = t.pipelines[i];
    const auto file = folder / (title + "." + p.suffix);
    std::vector<uint8_t> all;
    std::set<uint64_t> there;
    if (std::filesystem::exists(file, e)) {
      if (!ReadAll(file, all) || all.size() < 12 || std::memcmp(all.data(), p.header, 12) || (all.size() - 12) % p.record) continue;
      for (size_t at = 12; at < all.size(); at += p.record) {
        uint64_t hash;
        std::memcpy(&hash, &all[at], 8);
        there.insert(hash);
      }
    } else {
      Put(all, p.header);
    }
    int added = 0;
    for (uint32_t k = 0; k < p.count; ++k) {
      const uint8_t* record = p.data + size_t(k) * p.record;
      uint64_t own, vertex, pixel;  // the record's hash; then the description: vertex shader, its variant, pixel shader (0: none)
      std::memcpy(&own, record, 8);
      std::memcpy(&vertex, record + 8, 8);
      std::memcpy(&pixel, record + 24, 8);
      if (there.count(own) || !usable.count(vertex) || (pixel && !usable.count(pixel))) continue;
      all.insert(all.end(), record, record + p.record);
      ++added;
    }
    if (added && Replace(file, all)) r.pipelines += added;
  }
  return r;
}

}  // namespace r3hd_first
