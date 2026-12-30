// G6-P202 (D-428): optional host-side high-resolution texture replacement, CPU core.
// Installed as include/rex/g6p202_texture_replace.h by tools/g6p202_texture_replace_patch.py and used by the
// D3D12 texture cache only (tools/g6p202_texture_replace_d3d12.h). No D3D12 type is used here, so the unit test
// (tools/g6p202_texture_replace_test.cpp) builds it alone.
//
// What it does. tools/r3hd_mods.py compiles the `hires` pictures of the enabled mods into a manifest next to the
// launch plan; play.ps1 names it in R3HD_TEXTURE_REPLACE. Every manifest entry names one guest texture by its
// identity: guest format (DXT1 / DXT3 / DXT5), width, height and the XXH64 (seed 0) of the base level's guest bytes
// exactly as the texture cache uploads them (the bundle's base blob after every same-size mod range). The guest's
// memory, its texture records and its fetch constants are never changed: when the texture cache (re)loads a base
// level whose identity is listed, a larger host texture made from the entry's picture is sampled in its place.
//
// Identity cost. Only base loads are hashed (never per draw), and only when the (format, width, height) triple is one
// some entry lists; the hash is XXH64 (~10 us for a 512 x 512 DXT5 page). A texture reloaded with other bytes (a
// level change reusing the memory, a mod range, a streaming write) is hashed again and gains or loses its picture.
//
// Manifest (UTF-8 text, one record per line, the path is the rest of its line; anything else refuses it whole):
//   R3HD_TEXTURE_REPLACE 2                                       (version 1: no <xform> field, every xform none)
//   budget_mb <64..8192>                                         (optional; default 1024)
//   tex <DXT1|DXT3|DXT5> <w> <h> <xxh64, 16 hex> <scale 2|4|8> <c|u> <xform> <file size> <mod id> <absolute path>
//   end <entry count>
// <xform> (G6-P203, D-429): none | flipv | beam | lockon. The identity is then the one an HD+ read-time correction
// gives the page (M26 orientation, D-219 canister colours, D-221 lock-on colour), and the picture gets the same
// correction once while it is prepared: flipv keeps the picture's rows as authored (the guest page is mirrored), beam
// rotates the colour channels (R, G, B) <- (G, B, R), lockon maps the red intensity I onto the PC blue ramp
// (0.070 I, 0.720 I, 1.520 I). A colour xform needs a PNG or RGBA8 DDS (a block-compressed DDS fails `xform_dds`).
// `c` compresses a PNG to BC1 (DXT1 guests) or BC3 (DXT3 / DXT5 guests) on the worker thread; `u` keeps RGBA8. A DDS
// is used as stored (BC1, BC2, BC3, RGBA8 or BGRA8, UNORM, with or without its mip chain).
//
// Orientation. The title stores texture pages bottom row first (RE_NOTES "M26"); pictures are authored upright, so
// every picture is mirrored top to bottom when it is prepared (exactly, block rows and the rows inside each block, for
// a DDS). The guest's own sampling coordinates then address the same islands at the larger size.
//
// Safety. Every limit below is enforced before memory is allocated for it. A picture that is missing, unreadable,
// of another size or format than its entry says, or larger than the budget is never shown: the guest's own texture
// stays bound (one log line per entry). Nothing here writes to disk or to guest memory.
#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include <xxhash.h>

#ifndef G6P202_NO_STB
#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#define STBI_NO_STDIO
#define STBI_ONLY_PNG
#define STBI_NO_FAILURE_STRINGS
#define STBI_MAX_DIMENSIONS 8192
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunused-function"
#endif
#include <stb_image.h>
#if defined(__clang__)
#pragma clang diagnostic pop
#endif
#endif

namespace r3hd_texrepl {

enum class GuestFormat : uint8_t { kDXT1 = 0, kDXT3 = 1, kDXT5 = 2 };
enum class HostFormat : uint8_t { kRGBA8 = 0, kBC1 = 1, kBC2 = 2, kBC3 = 3 };

constexpr uint32_t kMaxEntries = 4096;
constexpr uint32_t kMaxScaleLog2 = 3;            // 2x, 4x or 8x the guest size
constexpr uint32_t kMaxSide = 8192;              // a replacement side, after scaling
constexpr uint32_t kMaxGuestSide = 2048;
constexpr uint64_t kMaxFileBytes = 256ull << 20;
constexpr uint64_t kDefaultBudgetBytes = 1024ull << 20;
constexpr uint64_t kMinBudgetMb = 64, kMaxBudgetMb = 8192;
// D-478: larger pictures take at most a quarter of what the system gives the game on this card (0 = not known). Only a
// card with less than about 4 GB is affected; the picture that does not fit is shown in the game's own size. No fixed
// minimum: it could be more than a very small card has (D-482).
constexpr uint64_t LimitBudget(uint64_t wanted, uint64_t card) {
  return !card || card / 4 >= wanted ? wanted : card / 4;
}

// D-482: what the pictures may take right now. The system's budget for the game changes while it runs (other programs, a
// larger window, higher settings), so it is asked again about once a second: `budget` for the whole process, `usage` by
// the whole process, `ours` the pictures' part of it. An eighth of what is left stays free. Less room counts at once,
// more room only after ten answers in a row, so pictures are not dropped and prepared again in turns.
class RoomGuard {
 public:
  uint64_t Update(uint64_t limit, uint64_t budget, uint64_t usage, uint64_t ours) {
    uint64_t now = limit;
    if (budget) {
      const uint64_t others = usage > ours ? usage - ours : 0;
      const uint64_t room = budget > others ? budget - others : 0;
      now = std::min(limit, room - room / 8);
    }
    if (!known_ || now <= current_) {
      current_ = now;
      known_ = true;
      better_ = 0;
    } else {
      least_ = better_ ? std::min(least_, now) : now;
      if (++better_ >= 10) {
        current_ = least_;
        better_ = 0;
      }
    }
    return current_;
  }

 private:
  uint64_t current_ = 0, least_ = 0;
  uint32_t better_ = 0;
  bool known_ = false;
};

// Test only, hidden runs: R3HD_TEXREPL_TEST_CARD_MB = "MB" or "MB,seconds,MB" stands for the system's answer (the second
// value from that time on). 0 = not set.
inline uint64_t TestCardBytes(double seconds) {
  static const std::array<uint64_t, 3> v = [] {
    std::array<uint64_t, 3> r{};
    const char* t = std::getenv("R3HD_NONINTRUSIVE") ? std::getenv("R3HD_TEXREPL_TEST_CARD_MB") : nullptr;
    unsigned long long a = 0, s = 0, b = 0;
    const int n = t ? std::sscanf(t, "%llu,%llu,%llu", &a, &s, &b) : 0;
    if (n == 1) r = {a, UINT64_MAX, a};
    if (n == 3) r = {a, s, b};
    return r;
  }();
  return (seconds >= double(v[1]) ? v[2] : v[0]) << 20;
}
constexpr size_t kMaxManifestBytes = 4u << 20;
constexpr size_t kMaxPathBytes = 1024;

inline const char* GuestFormatName(GuestFormat f) {
  switch (f) {
    case GuestFormat::kDXT1: return "DXT1";
    case GuestFormat::kDXT3: return "DXT3";
    default: return "DXT5";
  }
}
inline const char* HostFormatName(HostFormat f) {
  switch (f) {
    case HostFormat::kRGBA8: return "RGBA8";
    case HostFormat::kBC1: return "BC1";
    case HostFormat::kBC2: return "BC2";
    default: return "BC3";
  }
}
inline uint32_t BlockSide(HostFormat f) { return f == HostFormat::kRGBA8 ? 1 : 4; }
inline uint32_t BlockBytes(HostFormat f) {
  switch (f) {
    case HostFormat::kRGBA8: return 4;
    case HostFormat::kBC1: return 8;
    default: return 16;
  }
}

// The identity of a guest base level.
struct Key {
  uint64_t hash = 0;
  uint32_t width = 0, height = 0;
  GuestFormat format = GuestFormat::kDXT1;
  bool operator==(const Key& o) const {
    return hash == o.hash && width == o.width && height == o.height && format == o.format;
  }
};
struct KeyHasher {
  size_t operator()(const Key& k) const {
    return size_t(k.hash ^ (uint64_t(k.width) << 40) ^ (uint64_t(k.height) << 20) ^ uint64_t(k.format));
  }
};
// The prefilter: only base loads of a listed (format, width, height) are hashed.
inline uint64_t ShapeOf(GuestFormat f, uint32_t w, uint32_t h) {
  return (uint64_t(f) << 40) | (uint64_t(w) << 20) | uint64_t(h);
}

inline uint64_t HashGuestBase(const void* data, size_t size) { return XXH64(data, size, 0); }

enum class Xform : uint8_t { kNone = 0, kFlipV = 1, kBeam = 2, kLockon = 3 };

struct Entry {
  Key key;
  Xform xform = Xform::kNone;
  uint32_t scale_log2 = 1;
  bool compress = true;
  uint64_t file_size = 0;
  std::string mod_id;
  std::string path;  // UTF-8
  uint32_t ReplacementWidth() const { return key.width << scale_log2; }
  uint32_t ReplacementHeight() const { return key.height << scale_log2; }
};

struct Manifest {
  uint64_t budget_bytes = kDefaultBudgetBytes;
  std::vector<Entry> entries;
  std::unordered_map<Key, uint32_t, KeyHasher> index;
  std::unordered_set<uint64_t> shapes;
};

// A path from UTF-8 bytes (the manifest is UTF-8; Windows paths may hold any Unicode). C++17 and C++20.
inline std::filesystem::path PathFromUtf8(const std::string& s) {
#if defined(__cpp_char8_t)
  return std::filesystem::path(std::u8string(s.begin(), s.end()));
#else
  return std::filesystem::u8path(s);
#endif
}

namespace detail {
inline bool ParseU64(std::string_view s, uint64_t& out, int base = 10) {
  if (s.empty() || s.size() > 20) return false;
  uint64_t v = 0;
  for (char c : s) {
    uint32_t d;
    if (c >= '0' && c <= '9') d = uint32_t(c - '0');
    else if (base == 16 && c >= 'a' && c <= 'f') d = uint32_t(c - 'a' + 10);
    else return false;
    if (d >= uint32_t(base)) return false;
    if (v > (UINT64_MAX - d) / uint64_t(base)) return false;
    v = v * uint64_t(base) + d;
  }
  out = v;
  return true;
}
// Splits off `count` space-separated fields; `rest` is the remainder of the line (may contain spaces).
inline bool Fields(std::string_view line, size_t count, std::vector<std::string_view>& out, std::string_view* rest) {
  out.clear();
  size_t i = 0;
  for (size_t n = 0; n < count; ++n) {
    if (i >= line.size()) return false;
    size_t j = line.find(' ', i);
    if (j == std::string_view::npos) j = line.size();
    if (j == i) return false;
    out.push_back(line.substr(i, j - i));
    i = j < line.size() ? j + 1 : j;
  }
  if (rest) *rest = i <= line.size() ? line.substr(i) : std::string_view();
  else if (i < line.size()) return false;
  return true;
}
inline bool ModIdOk(std::string_view id) {
  if (id.empty() || id.size() > 64) return false;
  for (char c : id)
    if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-')) return false;
  return true;
}
}  // namespace detail

// Parses and checks a whole manifest. Any problem refuses all of it (`err` names the first one); a partly applied
// pack is never shown.
inline bool ParseManifest(std::string_view text, Manifest& out, std::string& err) {
  out = Manifest();
  if (text.size() > kMaxManifestBytes) return err = "too_large", false;
  std::vector<std::string_view> lines;
  for (size_t i = 0; i < text.size();) {
    size_t j = text.find('\n', i);
    if (j == std::string_view::npos) j = text.size();
    std::string_view l = text.substr(i, j - i);
    if (!l.empty() && l.back() == '\r') l.remove_suffix(1);
    if (!l.empty()) lines.push_back(l);
    i = j + 1;
  }
  if (lines.empty() || (lines.front() != "R3HD_TEXTURE_REPLACE 1" && lines.front() != "R3HD_TEXTURE_REPLACE 2"))
    return err = "bad_header", false;
  const bool v2 = lines.front().back() == '2';
  bool ended = false, budget_seen = false;
  std::vector<std::string_view> f;
  for (size_t n = 1; n < lines.size(); ++n) {
    std::string_view l = lines[n];
    if (ended) return err = "after_end", false;
    if (l.substr(0, 1) == "#") continue;
    if (l.substr(0, 10) == "budget_mb ") {
      uint64_t mb;
      if (budget_seen || !detail::Fields(l, 2, f, nullptr) || !detail::ParseU64(f[1], mb) || mb < kMinBudgetMb ||
          mb > kMaxBudgetMb || !out.entries.empty())
        return err = "bad_budget", false;
      out.budget_bytes = mb << 20;
      budget_seen = true;
    } else if (l.substr(0, 4) == "tex ") {
      std::string_view path;
      if (!detail::Fields(l, v2 ? 10 : 9, f, &path)) return err = "bad_tex", false;
      Entry e;
      if (v2) {  // the xform field sits after the mode; the rest keeps version 1's positions
        std::string_view x = f[7];
        if (x == "none") e.xform = Xform::kNone;
        else if (x == "flipv") e.xform = Xform::kFlipV;
        else if (x == "beam") e.xform = Xform::kBeam;
        else if (x == "lockon") e.xform = Xform::kLockon;
        else return err = "bad_xform", false;
        f.erase(f.begin() + 7);
      }
      if (f[1] == "DXT1") e.key.format = GuestFormat::kDXT1;
      else if (f[1] == "DXT3") e.key.format = GuestFormat::kDXT3;
      else if (f[1] == "DXT5") e.key.format = GuestFormat::kDXT5;
      else return err = "bad_format", false;
      uint64_t w, h, scale, size;
      if (!detail::ParseU64(f[2], w) || !detail::ParseU64(f[3], h) || w < 4 || h < 4 || w > kMaxGuestSide ||
          h > kMaxGuestSide)
        return err = "bad_size", false;
      if (f[4].size() != 16 || !detail::ParseU64(f[4], e.key.hash, 16)) return err = "bad_hash", false;
      if (!detail::ParseU64(f[5], scale) || (scale != 2 && scale != 4 && scale != 8)) return err = "bad_scale", false;
      if (f[6] != "c" && f[6] != "u") return err = "bad_mode", false;
      if (!detail::ParseU64(f[7], size) || size == 0 || size > kMaxFileBytes) return err = "bad_file_size", false;
      if (!detail::ModIdOk(f[8])) return err = "bad_mod_id", false;
      e.key.width = uint32_t(w);
      e.key.height = uint32_t(h);
      e.scale_log2 = scale == 2 ? 1 : scale == 4 ? 2 : 3;
      if (e.ReplacementWidth() > kMaxSide || e.ReplacementHeight() > kMaxSide) return err = "too_large_scaled", false;
      e.compress = f[6] == "c";
      e.file_size = size;
      e.mod_id = std::string(f[8]);
      if (path.empty() || path.size() > kMaxPathBytes) return err = "bad_path", false;
      e.path = std::string(path);
      if (!PathFromUtf8(e.path).is_absolute())
        return err = "relative_path", false;
      if (out.entries.size() >= kMaxEntries) return err = "too_many", false;
      if (!out.index.emplace(e.key, uint32_t(out.entries.size())).second) return err = "duplicate", false;
      out.shapes.insert(ShapeOf(e.key.format, e.key.width, e.key.height));
      out.entries.push_back(std::move(e));
    } else if (l.substr(0, 4) == "end ") {
      uint64_t count;
      if (!detail::Fields(l, 2, f, nullptr) || !detail::ParseU64(f[1], count) || count != out.entries.size())
        return err = "bad_end", false;
      ended = true;
    } else {
      return err = "unknown_record", false;
    }
  }
  if (!ended) return err = "no_end", false;
  return true;
}

// ---------------------------------------------------------------------------------------------------------------
// Prepared pictures: one host format, a mip chain, upside down (guest storage order).

struct Level {
  uint32_t width = 0, height = 0;
  uint32_t row_bytes = 0;  // one row of blocks (texels for RGBA8)
  uint32_t rows = 0;       // rows of blocks
  size_t offset = 0;
  size_t Bytes() const { return size_t(row_bytes) * rows; }
};

struct Image {
  HostFormat format = HostFormat::kRGBA8;
  uint32_t width = 0, height = 0;
  std::vector<Level> levels;
  std::vector<uint8_t> data;
};

inline uint32_t FullChain(uint32_t w, uint32_t h) {
  uint32_t n = 1;
  while (w > 1 || h > 1) {
    w = std::max(1u, w >> 1);
    h = std::max(1u, h >> 1);
    ++n;
  }
  return n;
}

inline Level MakeLevel(HostFormat f, uint32_t w, uint32_t h, size_t offset) {
  Level l;
  l.width = w;
  l.height = h;
  uint32_t b = BlockSide(f);
  l.row_bytes = ((w + b - 1) / b) * BlockBytes(f);
  l.rows = (h + b - 1) / b;
  l.offset = offset;
  return l;
}

// Host memory of a prepared picture once on the GPU (the budget counts this, before anything is created).
inline uint64_t ImageBytes(const Image& img) { return img.data.size(); }

namespace detail {

// One RGBA8 level at half size (clamped odd edges), averaged in the stored space as the title's own chains are.
inline void Downsample(const uint8_t* src, uint32_t sw, uint32_t sh, uint8_t* dst, uint32_t dw, uint32_t dh) {
  for (uint32_t y = 0; y < dh; ++y) {
    uint32_t y0 = std::min(sh - 1, y * 2), y1 = std::min(sh - 1, y * 2 + 1);
    for (uint32_t x = 0; x < dw; ++x) {
      uint32_t x0 = std::min(sw - 1, x * 2), x1 = std::min(sw - 1, x * 2 + 1);
      const uint8_t* a = src + (size_t(y0) * sw + x0) * 4;
      const uint8_t* b = src + (size_t(y0) * sw + x1) * 4;
      const uint8_t* c = src + (size_t(y1) * sw + x0) * 4;
      const uint8_t* d = src + (size_t(y1) * sw + x1) * 4;
      uint8_t* o = dst + (size_t(y) * dw + x) * 4;
      for (int k = 0; k < 4; ++k) o[k] = uint8_t((uint32_t(a[k]) + b[k] + c[k] + d[k] + 2) >> 2);
    }
  }
}

inline uint16_t To565(int r, int g, int b) {
  return uint16_t(((r * 31 + 127) / 255) << 11 | ((g * 63 + 127) / 255) << 5 | ((b * 31 + 127) / 255));
}
inline void From565(uint16_t c, int out[3]) {
  int r = (c >> 11) & 31, g = (c >> 5) & 63, b = c & 31;
  out[0] = (r << 3) | (r >> 2);
  out[1] = (g << 2) | (g >> 4);
  out[2] = (b << 3) | (b >> 2);
}

// BC1 colour block from 16 RGBA texels (row-major). Bounding box, inset by 1/16, diagonal chosen by the signs of the
// covariances with red; nearest palette entry per texel. With `punch`, texels of alpha < 128 become transparent
// (three-colour mode), as the title's DXT1 pages use transparency.
inline void EncodeColour(const uint8_t px[64], uint8_t out[8], bool punch) {
  bool transparent[16];
  bool any_transparent = false;
  int mn[3] = {255, 255, 255}, mx[3] = {0, 0, 0}, n = 0;
  double mean[3] = {0, 0, 0};
  for (int i = 0; i < 16; ++i) {
    transparent[i] = punch && px[i * 4 + 3] < 128;
    any_transparent |= transparent[i];
    if (transparent[i]) continue;
    for (int k = 0; k < 3; ++k) {
      mn[k] = std::min<int>(mn[k], px[i * 4 + k]);
      mx[k] = std::max<int>(mx[k], px[i * 4 + k]);
      mean[k] += px[i * 4 + k];
    }
    ++n;
  }
  if (n == 0) {  // all transparent
    out[0] = 0; out[1] = 0; out[2] = 0; out[3] = 0;  // c0 == c1: three-colour mode
    out[4] = out[5] = out[6] = out[7] = 0xFF;          // index 3 everywhere
    return;
  }
  for (int k = 0; k < 3; ++k) mean[k] /= n;
  double cov_rg = 0, cov_rb = 0;
  for (int i = 0; i < 16; ++i) {
    if (transparent[i]) continue;
    double r = px[i * 4] - mean[0];
    cov_rg += r * (px[i * 4 + 1] - mean[1]);
    cov_rb += r * (px[i * 4 + 2] - mean[2]);
  }
  int lo[3] = {mn[0], mn[1], mn[2]}, hi[3] = {mx[0], mx[1], mx[2]};
  if (cov_rg < 0) std::swap(lo[1], hi[1]);
  if (cov_rb < 0) std::swap(lo[2], hi[2]);
  for (int k = 0; k < 3; ++k) {
    int inset = (hi[k] - lo[k]) / 16;
    lo[k] += inset;
    hi[k] -= inset;
    lo[k] = std::clamp(lo[k], 0, 255);
    hi[k] = std::clamp(hi[k], 0, 255);
  }
  uint16_t c0 = To565(hi[0], hi[1], hi[2]), c1 = To565(lo[0], lo[1], lo[2]);
  bool three = any_transparent;
  if (three) {
    if (c0 > c1) std::swap(c0, c1);  // c0 <= c1: three colours and transparent
  } else {
    if (c0 < c1) std::swap(c0, c1);
    if (c0 == c1) {
      // Four-colour mode needs c0 > c1; a flat block still decodes exactly with every index 0.
      out[0] = uint8_t(c0); out[1] = uint8_t(c0 >> 8); out[2] = uint8_t(c1); out[3] = uint8_t(c1 >> 8);
      out[4] = out[5] = out[6] = out[7] = 0;
      return;
    }
  }
  int p[4][3];
  From565(c0, p[0]);
  From565(c1, p[1]);
  for (int k = 0; k < 3; ++k) {
    if (three) {
      p[2][k] = (p[0][k] + p[1][k]) / 2;
      p[3][k] = 0;
    } else {
      p[2][k] = (2 * p[0][k] + p[1][k]) / 3;
      p[3][k] = (p[0][k] + 2 * p[1][k]) / 3;
    }
  }
  uint32_t idx = 0;
  for (int i = 0; i < 16; ++i) {
    uint32_t best = 0;
    if (transparent[i]) {
      best = 3;
    } else {
      int best_d = INT32_MAX;
      for (uint32_t c = 0; c < (three ? 3u : 4u); ++c) {
        int d = 0;
        for (int k = 0; k < 3; ++k) d += (px[i * 4 + k] - p[c][k]) * (px[i * 4 + k] - p[c][k]);
        if (d < best_d) best_d = d, best = c;
      }
    }
    idx |= best << (i * 2);
  }
  out[0] = uint8_t(c0); out[1] = uint8_t(c0 >> 8); out[2] = uint8_t(c1); out[3] = uint8_t(c1 >> 8);
  out[4] = uint8_t(idx); out[5] = uint8_t(idx >> 8); out[6] = uint8_t(idx >> 16); out[7] = uint8_t(idx >> 24);
}

// BC3 alpha block (eight-value mode, a0 > a1; a flat block stores a0 == a1 with index 0).
inline void EncodeAlpha(const uint8_t px[64], uint8_t out[8]) {
  int mn = 255, mx = 0;
  for (int i = 0; i < 16; ++i) mn = std::min<int>(mn, px[i * 4 + 3]), mx = std::max<int>(mx, px[i * 4 + 3]);
  out[0] = uint8_t(mx);
  out[1] = uint8_t(mn);
  uint64_t bits = 0;
  if (mx != mn) {
    int pal[8];
    pal[0] = mx;
    pal[1] = mn;
    for (int k = 1; k < 7; ++k) pal[k + 1] = ((7 - k) * mx + k * mn) / 7;
    for (int i = 0; i < 16; ++i) {
      int a = px[i * 4 + 3], best = 0, best_d = 1 << 30;
      for (int c = 0; c < 8; ++c) {
        int d = std::abs(a - pal[c]);
        if (d < best_d) best_d = d, best = c;
      }
      bits |= uint64_t(best) << (i * 3);
    }
  }
  for (int k = 0; k < 6; ++k) out[2 + k] = uint8_t(bits >> (8 * k));
}

inline void GatherBlock(const uint8_t* rgba, uint32_t w, uint32_t h, uint32_t bx, uint32_t by, uint8_t px[64]) {
  for (uint32_t y = 0; y < 4; ++y)
    for (uint32_t x = 0; x < 4; ++x) {
      uint32_t sx = std::min(w - 1, bx * 4 + x), sy = std::min(h - 1, by * 4 + y);
      std::memcpy(px + (y * 4 + x) * 4, rgba + (size_t(sy) * w + sx) * 4, 4);
    }
}

// Mirrors the texel rows 0..valid-1 inside one block (valid = 4 for a full block).
inline void FlipBlock(HostFormat f, uint8_t* b, uint32_t valid) {
  auto flip_colour = [valid](uint8_t* c) {
    uint8_t r[4] = {c[4], c[5], c[6], c[7]};
    for (uint32_t i = 0; i < valid; ++i) c[4 + i] = r[valid - 1 - i];
  };
  if (f == HostFormat::kBC1) {
    flip_colour(b);
  } else if (f == HostFormat::kBC2) {
    uint8_t a[8];
    std::memcpy(a, b, 8);
    for (uint32_t i = 0; i < valid; ++i) std::memcpy(b + i * 2, a + (valid - 1 - i) * 2, 2);
    flip_colour(b + 8);
  } else if (f == HostFormat::kBC3) {
    uint64_t bits = 0, outb = 0;
    for (int k = 0; k < 6; ++k) bits |= uint64_t(b[2 + k]) << (8 * k);
    outb = bits;
    for (uint32_t i = 0; i < valid; ++i) {
      uint64_t row = (bits >> (12 * (valid - 1 - i))) & 0xFFF;
      outb &= ~(uint64_t(0xFFF) << (12 * i));
      outb |= row << (12 * i);
    }
    for (int k = 0; k < 6; ++k) b[2 + k] = uint8_t(outb >> (8 * k));
    flip_colour(b + 8);
  }
}

}  // namespace detail

// Compresses (or copies) a stack of upright-flipped RGBA8 levels into `img` in `fmt`.
inline void BuildFromRGBA(std::vector<std::vector<uint8_t>>& rgba_levels, uint32_t w, uint32_t h, HostFormat fmt,
                          bool punch, Image& img) {
  img = Image();
  img.format = fmt;
  img.width = w;
  img.height = h;
  size_t total = 0;
  uint32_t lw = w, lh = h;
  for (size_t i = 0; i < rgba_levels.size(); ++i) {
    img.levels.push_back(MakeLevel(fmt, lw, lh, total));
    total += img.levels.back().Bytes();
    lw = std::max(1u, lw >> 1);
    lh = std::max(1u, lh >> 1);
  }
  img.data.resize(total);
  for (size_t i = 0; i < rgba_levels.size(); ++i) {
    const Level& l = img.levels[i];
    uint8_t* dst = img.data.data() + l.offset;
    const uint8_t* src = rgba_levels[i].data();
    if (fmt == HostFormat::kRGBA8) {
      std::memcpy(dst, src, l.Bytes());
      continue;
    }
    uint32_t bpb = BlockBytes(fmt);
    uint8_t px[64];
    for (uint32_t by = 0; by < l.rows; ++by)
      for (uint32_t bx = 0; bx < l.row_bytes / bpb; ++bx) {
        detail::GatherBlock(src, l.width, l.height, bx, by, px);
        uint8_t* o = dst + size_t(by) * l.row_bytes + size_t(bx) * bpb;
        if (fmt == HostFormat::kBC1) {
          detail::EncodeColour(px, o, punch);
        } else {  // BC3
          detail::EncodeAlpha(px, o);
          detail::EncodeColour(px, o + 8, false);
        }
      }
  }
}

namespace detail {

inline uint32_t Le32(const uint8_t* p) { return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24; }

// G6-P203 (D-429): the HD+ colour corrections of D-219 / D-221, on RGBA8 texels (alpha kept). The reference
// transforms act on DXT1 endpoints (tools/r3hd_beam_color.py, tools/r3hd_lockon_color.py); a channel rotation is
// exact on texels too, the lock-on ramp differs only where an interpolated texel would clamp.
inline uint8_t RampChannel(uint32_t i, uint32_t per_mille) {
  uint32_t v = (i * per_mille + 500) / 1000;
  return uint8_t(v > 255 ? 255 : v);
}
inline void ApplyColourXform(Xform x, uint8_t* px, size_t count) {
  if (x == Xform::kBeam) {
    for (size_t i = 0; i < count; ++i, px += 4) {
      uint8_t r = px[0], g = px[1], b = px[2];
      px[0] = g;
      px[1] = b;
      px[2] = r;
    }
  } else if (x == Xform::kLockon) {
    for (size_t i = 0; i < count; ++i, px += 4) {
      uint32_t intensity = px[0];
      px[0] = RampChannel(intensity, 70);
      px[1] = RampChannel(intensity, 720);
      px[2] = RampChannel(intensity, 1520);
    }
  }
}

inline bool PrepareDds(const std::vector<uint8_t>& file, const Entry& e, Image& img, std::string& err) {
  const uint8_t* d = file.data();
  size_t n = file.size();
  if (n < 128 || Le32(d) != 0x20534444 || Le32(d + 4) != 124) return err = "dds_header", false;
  uint32_t h = Le32(d + 12), w = Le32(d + 16), mips = Le32(d + 28);
  uint32_t pf_flags = Le32(d + 80), fourcc = Le32(d + 84), bits = Le32(d + 88);
  uint32_t rmask = Le32(d + 92), gmask = Le32(d + 96), bmask = Le32(d + 100), amask = Le32(d + 104);
  uint32_t caps2 = Le32(d + 112);
  if (caps2 & 0xFE00) return err = "dds_cube_or_volume", false;
  if (w != e.ReplacementWidth() || h != e.ReplacementHeight()) return err = "dds_size", false;
  size_t data_at = 128;
  HostFormat fmt;
  bool bgra = false;
  auto cc = [](const char* s) { return uint32_t(uint8_t(s[0])) | uint32_t(uint8_t(s[1])) << 8 |
                                       uint32_t(uint8_t(s[2])) << 16 | uint32_t(uint8_t(s[3])) << 24; };
  if ((pf_flags & 0x4) && fourcc == cc("DX10")) {
    if (n < 148) return err = "dds_header", false;
    uint32_t dxgi = Le32(d + 128), dim = Le32(d + 132), misc = Le32(d + 136), array = Le32(d + 140);
    if (dim != 3 || (misc & 0x4) || array > 1) return err = "dds_not_2d", false;
    data_at = 148;
    switch (dxgi) {
      case 71: fmt = HostFormat::kBC1; break;
      case 74: fmt = HostFormat::kBC2; break;
      case 77: fmt = HostFormat::kBC3; break;
      case 28: fmt = HostFormat::kRGBA8; break;
      case 87: fmt = HostFormat::kRGBA8; bgra = true; break;
      case 72: case 75: case 78: case 29: case 91: return err = "dds_srgb", false;
      case 98: case 99: return err = "dds_bc7", false;
      default: return err = "dds_format", false;
    }
  } else if (pf_flags & 0x4) {
    if (fourcc == cc("DXT1")) fmt = HostFormat::kBC1;
    else if (fourcc == cc("DXT2") || fourcc == cc("DXT3")) fmt = HostFormat::kBC2;
    else if (fourcc == cc("DXT4") || fourcc == cc("DXT5")) fmt = HostFormat::kBC3;
    else return err = "dds_format", false;
  } else if ((pf_flags & 0x40) && bits == 32 && amask == 0xFF000000u && gmask == 0x0000FF00u &&
             ((rmask == 0xFFu && bmask == 0xFF0000u) || (rmask == 0xFF0000u && bmask == 0xFFu))) {
    fmt = HostFormat::kRGBA8;
    bgra = rmask == 0xFF0000u;
  } else {
    return err = "dds_format", false;
  }
  if (fmt != HostFormat::kRGBA8 && ((w & 3) || (h & 3))) return err = "dds_bc_size", false;
  if (fmt != HostFormat::kRGBA8 && (e.xform == Xform::kBeam || e.xform == Xform::kLockon))
    return err = "xform_dds", false;
  const bool mirror = e.xform != Xform::kFlipV;  // flipv: the guest page is mirrored, so the picture stays as authored
  uint32_t levels = std::min(std::max(1u, mips), FullChain(w, h));
  img = Image();
  img.format = fmt;
  img.width = w;
  img.height = h;
  size_t total = 0;
  uint32_t lw = w, lh = h;
  for (uint32_t i = 0; i < levels; ++i) {
    // A DDS level whose height is not a whole number of blocks (other than a last, partial block row smaller than
    // one block) cannot be mirrored exactly; the chain stops before it.
    if (fmt != HostFormat::kRGBA8 && lh > 4 && (lh & 3)) break;
    img.levels.push_back(MakeLevel(fmt, lw, lh, total));
    total += img.levels.back().Bytes();
    lw = std::max(1u, lw >> 1);
    lh = std::max(1u, lh >> 1);
  }
  if (data_at + total > n) return err = "dds_short", false;
  img.data.resize(total);
  for (const Level& l : img.levels) {
    const uint8_t* src = d + data_at + l.offset;
    uint8_t* dst = img.data.data() + l.offset;
    for (uint32_t r = 0; r < l.rows; ++r) {  // block rows reversed
      std::memcpy(dst + size_t(r) * l.row_bytes, src + size_t(mirror ? l.rows - 1 - r : r) * l.row_bytes,
                  l.row_bytes);
    }
    if (fmt == HostFormat::kRGBA8) {
      if (bgra)
        for (size_t i = 0; i < l.Bytes(); i += 4) std::swap(dst[i], dst[i + 2]);
      ApplyColourXform(e.xform, dst, l.Bytes() / 4);
      continue;
    }
    if (!mirror) continue;
    uint32_t valid = l.height < 4 ? l.height : 4;
    uint32_t bpb = BlockBytes(fmt);
    for (size_t i = 0; i < l.Bytes(); i += bpb) FlipBlock(fmt, dst + i, valid);
  }
  return true;
}

inline bool PreparePng(const std::vector<uint8_t>& file, const Entry& e, Image& img, std::string& err) {
#ifdef G6P202_NO_STB
  (void)file; (void)e; (void)img;
  return err = "png_unsupported", false;
#else
  static const uint8_t sig[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1A, '\n'};
  if (file.size() < 33 || std::memcmp(file.data(), sig, 8) || std::memcmp(file.data() + 12, "IHDR", 4))
    return err = "png_header", false;
  auto be32 = [&](size_t at) {
    return uint32_t(file[at]) << 24 | uint32_t(file[at + 1]) << 16 | uint32_t(file[at + 2]) << 8 | file[at + 3];
  };
  uint32_t w = be32(16), h = be32(20);
  if (w != e.ReplacementWidth() || h != e.ReplacementHeight()) return err = "png_size", false;
  int pw = 0, ph = 0, ch = 0;
  stbi_uc* px = stbi_load_from_memory(file.data(), int(file.size()), &pw, &ph, &ch, 4);
  if (!px) return err = "png_decode", false;
  if (uint32_t(pw) != w || uint32_t(ph) != h) {
    stbi_image_free(px);
    return err = "png_size", false;
  }
  std::vector<std::vector<uint8_t>> levels;
  levels.emplace_back(size_t(w) * h * 4);
  const bool mirror = e.xform != Xform::kFlipV;  // flipv: the guest page is mirrored, so the picture stays as authored
  for (uint32_t y = 0; y < h; ++y)  // upright picture -> guest storage order (bottom row first)
    std::memcpy(levels[0].data() + size_t(y) * w * 4, px + size_t(mirror ? h - 1 - y : y) * w * 4, size_t(w) * 4);
  stbi_image_free(px);
  ApplyColourXform(e.xform, levels[0].data(), size_t(w) * h);
  uint32_t lw = w, lh = h, count = FullChain(w, h);
  for (uint32_t i = 1; i < count; ++i) {
    uint32_t nw = std::max(1u, lw >> 1), nh = std::max(1u, lh >> 1);
    levels.emplace_back(size_t(nw) * nh * 4);
    Downsample(levels[i - 1].data(), lw, lh, levels[i].data(), nw, nh);
    lw = nw;
    lh = nh;
  }
  HostFormat fmt = HostFormat::kRGBA8;
  if (e.compress && !(w & 3) && !(h & 3))
    fmt = e.key.format == GuestFormat::kDXT1 ? HostFormat::kBC1 : HostFormat::kBC3;
  BuildFromRGBA(levels, w, h, fmt, e.key.format == GuestFormat::kDXT1, img);
  return true;
#endif
}

}  // namespace detail

// The host memory an entry's texture is expected to need, before anything is read (G6-P202 review A): a PNG
// becomes BC1 (half a byte a texel; DXT1 guests) or BC3 (one byte) when compressed and the sides allow it, else
// RGBA8; a DDS is used as stored, so its file size bounds it. Full mip chain (x4/3). Used to refuse a picture that
// cannot fit the budget before it is decoded.
inline uint64_t EstimateHostBytes(const Entry& e) {
  const std::string& p = e.path;
  bool dds = p.size() >= 4 && (p.compare(p.size() - 4, 4, ".dds") == 0 || p.compare(p.size() - 4, 4, ".DDS") == 0);
  if (dds) return e.file_size;
  uint64_t texels = uint64_t(e.ReplacementWidth()) * e.ReplacementHeight();
  bool bc = e.compress && e.ReplacementWidth() % 4 == 0 && e.ReplacementHeight() % 4 == 0;
  uint64_t base = !bc ? texels * 4 : e.key.format == GuestFormat::kDXT1 ? texels / 2 : texels;
  return base + base / 3;
}

// Reads and prepares an entry's picture (worker thread). Bounded: the file must have the manifest's size (at most
// kMaxFileBytes) and the entry's scaled dimensions; anything else fails with a reason and nothing is kept.
inline bool PrepareEntry(const Entry& e, Image& img, std::string& err) {
  std::filesystem::path p = PathFromUtf8(e.path);
  std::error_code ec;
  uint64_t size = std::filesystem::file_size(p, ec);
  if (ec) return err = "missing", false;
  if (size != e.file_size || size > kMaxFileBytes) return err = "file_size_changed", false;
  std::vector<uint8_t> file(static_cast<size_t>(size));
  {
    std::ifstream in(p, std::ios::binary);
    if (!in || !in.read(reinterpret_cast<char*>(file.data()), std::streamsize(size))) return err = "read", false;
  }
  if (size >= 4 && std::memcmp(file.data(), "DDS ", 4) == 0) return detail::PrepareDds(file, e, img, err);
  return detail::PreparePng(file, e, img, err);
}

// Sampler adjustment: the replacement's level `scale_log2` has the guest's base size, so a guest level L is the
// replacement's level L + scale_log2. A guest minimum of 0 lets magnified texels use the larger levels; any other
// minimum moves with the chain. `mip_levels` is how many replacement levels a view exposes for a guest chain of
// `guest_levels` (never more than the picture has).
inline uint32_t ShiftedMinLevel(uint32_t guest_min, uint32_t shift) { return guest_min ? guest_min + shift : 0; }
inline uint32_t ViewLevels(uint32_t guest_levels, uint32_t shift, uint32_t image_levels) {
  return std::max(1u, std::min(guest_levels + shift, image_levels));
}

}  // namespace r3hd_texrepl
