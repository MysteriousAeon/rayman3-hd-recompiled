// Decodes Xenos textures from guest memory to RGBA8.
//
// Texture fetch constant (xe_gpu_texture_fetch_t, fields from the lowest bit):
//   d0: type:2 sign:8 clamp:9 rf:1 dim:2 pitch:9 (x32 texels) tiled:1
//   d1: format:6 endian:2 request:2 stacked:1 clamp_policy:1 base:20 (x4 KB)
//   d2: (2D) width-1:13 height-1:13
//   d3: num_format:1 swizzle:12 exp_adjust:6 mag:2 min:2 mip:2 aniso:3 ...
//   d5: border:2 ... dimension:2 (bits 9-10) packed_mips:1 mip_address:20
// The data is big-endian and also swapped according to `endian` (1 = 8in16, 2 = 8in32, 3 = 16in32).

#include "texture_decode.h"

#include <algorithm>
#include <cstring>
#include <mutex>

namespace r3plume {
namespace {

constexpr uint32_t kFmt8 = 2, kFmt1555 = 3, kFmt565 = 4, kFmt8888 = 6, kFmt88 = 10, kFmt4444 = 15;
constexpr uint32_t kFmtDXT1 = 18, kFmtDXT3 = 19, kFmtDXT5 = 20;

uint32_t Bits(uint32_t v, int lo, int n) { return (v >> lo) & ((1u << n) - 1u); }

void Swap(uint8_t* p, size_t n, uint32_t endian) {
  if (endian == 1) {
    for (size_t i = 0; i + 1 < n; i += 2) std::swap(p[i], p[i + 1]);
  } else if (endian == 2) {
    for (size_t i = 0; i + 3 < n; i += 4) {
      std::swap(p[i], p[i + 3]);
      std::swap(p[i + 1], p[i + 2]);
    }
  } else if (endian == 3) {
    for (size_t i = 0; i + 3 < n; i += 4) {
      std::swap(p[i], p[i + 2]);
      std::swap(p[i + 1], p[i + 3]);
    }
  }
}

void Rgb565(uint16_t c, uint8_t out[3]) {
  out[0] = uint8_t(((c >> 11) & 31) * 255 / 31);
  out[1] = uint8_t(((c >> 5) & 63) * 255 / 63);
  out[2] = uint8_t((c & 31) * 255 / 31);
}

// Colors of a DXT block (after the swap: little-endian as on a PC).
void ColorBlock(const uint8_t* b, uint8_t px[16][4], bool dxt1) {
  uint16_t c0 = uint16_t(b[0] | (b[1] << 8)), c1 = uint16_t(b[2] | (b[3] << 8));
  uint8_t pal[4][4];
  Rgb565(c0, pal[0]);
  Rgb565(c1, pal[1]);
  pal[0][3] = pal[1][3] = 255;
  if (!dxt1 || c0 > c1) {
    for (int k = 0; k < 3; ++k) {
      pal[2][k] = uint8_t((2 * pal[0][k] + pal[1][k]) / 3);
      pal[3][k] = uint8_t((pal[0][k] + 2 * pal[1][k]) / 3);
    }
    pal[2][3] = pal[3][3] = 255;
  } else {
    for (int k = 0; k < 3; ++k) {
      pal[2][k] = uint8_t((pal[0][k] + pal[1][k]) / 2);
      pal[3][k] = 0;
    }
    pal[2][3] = 255;
    pal[3][3] = 0;
  }
  uint32_t idx = uint32_t(b[4]) | (uint32_t(b[5]) << 8) | (uint32_t(b[6]) << 16) | (uint32_t(b[7]) << 24);
  for (int i = 0; i < 16; ++i) std::memcpy(px[i], pal[(idx >> (2 * i)) & 3], 4);
}

void AlphaDXT5(const uint8_t* b, uint8_t px[16][4]) {
  uint8_t a[8] = {b[0], b[1]};
  if (a[0] > a[1]) {
    for (int i = 1; i < 7; ++i) a[i + 1] = uint8_t(((7 - i) * a[0] + i * a[1]) / 7);
  } else {
    for (int i = 1; i < 5; ++i) a[i + 1] = uint8_t(((5 - i) * a[0] + i * a[1]) / 5);
    a[6] = 0;
    a[7] = 255;
  }
  uint64_t bits = 0;
  for (int i = 0; i < 6; ++i) bits |= uint64_t(b[2 + i]) << (8 * i);
  for (int i = 0; i < 16; ++i) px[i][3] = a[(bits >> (3 * i)) & 7];
}

void AlphaDXT3(const uint8_t* b, uint8_t px[16][4]) {
  for (int i = 0; i < 16; ++i) {
    uint8_t v = uint8_t((b[i / 2] >> ((i & 1) * 4)) & 15);
    px[i][3] = uint8_t(v * 17);
  }
}

// Textures with packed mips whose shorter side has 16 texels or less keep even level 0 in the 32x32 tile of the mip
// tail: not at (0, 0) but beside it, 16 rows down if wider than high, otherwise 16 columns to the right (as
// GetPackedMipOffset in Xenia, level 0). Reading from (0, 0) gave the smaller levels, e.g. garbage alpha on the 16x16
// planks of the board stage.
void BaseOffset(const XenosTextureInfo& t, uint32_t& ox, uint32_t& oy) {
  ox = oy = 0;
  if (!t.packedMips) return;
  auto log2c = [](uint32_t v) { uint32_t l = 0; while ((1u << l) < v) ++l; return l; };
  const uint32_t lw = log2c(t.width), lh = log2c(t.height);
  if (std::min(lw, lh) > 4) return;
  if (lw > lh) oy = 16; else ox = 16;
}

}  // namespace

XenosTextureInfo ParseTextureFetch(const uint32_t f[6]) {
  XenosTextureInfo t;
  t.pitch = Bits(f[0], 22, 9) * 32;
  t.tiled = Bits(f[0], 31, 1) != 0;
  t.format = Bits(f[1], 0, 6);
  t.endian = Bits(f[1], 6, 2);
  t.base = Bits(f[1], 12, 20) << 12;
  t.width = Bits(f[2], 0, 13) + 1;
  t.height = Bits(f[2], 13, 13) + 1;
  t.swizzle = Bits(f[3], 1, 12);
  t.dimension = Bits(f[5], 9, 2);
  t.packedMips = Bits(f[5], 11, 1) != 0;
  return t;
}

bool CanDecode(const XenosTextureInfo& t) {
  if (t.tiled || t.dimension != 1 || !t.base || t.width > 4096 || t.height > 4096) return false;
  switch (t.format) {
    case kFmt8: case kFmt1555: case kFmt565: case kFmt8888: case kFmt88: case kFmt4444:
    case kFmtDXT1: case kFmtDXT3: case kFmtDXT5:
      return true;
  }
  return false;
}

uint32_t TextureBytes(const XenosTextureInfo& t) {
  const bool dxt = t.format == kFmtDXT1 || t.format == kFmtDXT3 || t.format == kFmtDXT5;
  const uint32_t blockW = dxt ? 4 : 1;
  const uint32_t blockBytes = t.format == kFmtDXT1 ? 8 : dxt ? 16
                              : (t.format == kFmt8888 ? 4 : (t.format == kFmt8 ? 1 : 2));
  const uint32_t pitch = t.pitch ? t.pitch : t.width;
  uint32_t ox, oy;
  BaseOffset(t, ox, oy);
  return (pitch / blockW) * blockBytes * ((t.height + oy + blockW - 1) / blockW);
}

namespace {
struct Layout {
  bool dxt;
  uint32_t blockW, blockBytes, rowBytes, rows;
};
Layout LayoutOf(const XenosTextureInfo& t) {
  Layout l;
  l.dxt = t.format == kFmtDXT1 || t.format == kFmtDXT3 || t.format == kFmtDXT5;
  l.blockW = l.dxt ? 4 : 1;
  l.blockBytes = t.format == kFmtDXT1 ? 8 : l.dxt ? 16 : (t.format == kFmt8888 ? 4 : (t.format == kFmt8 ? 1 : 2));
  l.rowBytes = ((t.pitch ? t.pitch : t.width) / l.blockW) * l.blockBytes;
  l.rows = (t.height + l.blockW - 1) / l.blockW;
  return l;
}
}  // namespace

bool ReadTexture(const XenosTextureInfo& t, const GuestRead& read, std::vector<uint8_t>& raw) {
  if (!CanDecode(t)) return false;
  const Layout l = LayoutOf(t);
  uint32_t ox, oy;
  BaseOffset(t, ox, oy);
  if (ox + t.width > (t.pitch ? t.pitch : t.width)) ox = 0;  // should not happen
  const size_t skip = size_t(oy / l.blockW) * l.rowBytes + size_t(ox / l.blockW) * l.blockBytes;
  raw.resize(size_t(l.rowBytes) * l.rows);
  return !raw.empty() && read(t.base + uint32_t(skip), raw.data(), raw.size());
}

// Decodes the rows of blocks [first, last) into rgba, which already has its full size.
static void DecodeRows(const XenosTextureInfo& t, const std::vector<uint8_t>& raw, std::vector<uint8_t>& rgba,
                       uint32_t first, uint32_t last) {
  const auto [dxt, blockW, blockBytes, rowBytes, rows] = LayoutOf(t);
  // k_8: every component is the value; swizzle at once (component 0-3 -> value, 4 -> 0, 5 -> 255).
  uint32_t k8Mask = 0, k8Or = 0;
  for (int c = 0; c < 4; ++c) {
    const uint32_t s = (t.swizzle >> (3 * c)) & 7;
    if (s < 4) k8Mask |= 0xFFu << (8 * c);
    else if (s == 5) k8Or |= 0xFFu << (8 * c);
  }
  uint8_t comp[4];
  std::vector<uint8_t> swapped(rowBytes);
  for (uint32_t by = first; by < last; ++by) {
    std::memcpy(swapped.data(), raw.data() + size_t(by) * rowBytes, rowBytes);
    Swap(swapped.data(), rowBytes, t.endian);
    const uint8_t* row = swapped.data();
    if (dxt) {
      for (uint32_t bx = 0; bx < (t.width + 3) / 4; ++bx) {
        const uint8_t* b = row + bx * blockBytes;
        uint8_t px[16][4];
        if (t.format == kFmtDXT1) {
          ColorBlock(b, px, true);
        } else {
          ColorBlock(b + 8, px, false);
          if (t.format == kFmtDXT5) AlphaDXT5(b, px); else AlphaDXT3(b, px);
        }
        for (int i = 0; i < 16; ++i) {
          uint32_t x = bx * 4 + (i & 3), y = by * 4 + (i >> 2);
          if (x < t.width && y < t.height) std::memcpy(&rgba[(size_t(y) * t.width + x) * 4], px[i], 4);
        }
      }
      continue;
    }
    if (t.format == kFmt8) {  // fast path (planes of Bink movies: about 1.4 million texels per frame)
      uint8_t* o = &rgba[size_t(by) * t.width * 4];
      for (uint32_t x = 0; x < t.width; ++x) {
        const uint32_t v = (row[x] * 0x01010101u & k8Mask) | k8Or;
        std::memcpy(o + 4 * x, &v, 4);
      }
      continue;
    }
    for (uint32_t x = 0; x < t.width; ++x) {
      const uint8_t* p = row + x * blockBytes;
      uint16_t v16 = uint16_t(p[0] | (blockBytes > 1 ? p[1] << 8 : 0));
      switch (t.format) {
        case kFmt8888: comp[0] = p[0]; comp[1] = p[1]; comp[2] = p[2]; comp[3] = p[3]; break;
        case kFmt88: comp[0] = p[0]; comp[1] = p[1]; comp[2] = 0; comp[3] = 255; break;
        case kFmt8: comp[0] = comp[1] = comp[2] = comp[3] = p[0]; break;
        case kFmt565: { uint8_t c[3]; Rgb565(v16, c); comp[0] = c[2]; comp[1] = c[1]; comp[2] = c[0]; comp[3] = 255; break; }
        case kFmt1555: comp[0] = uint8_t((v16 & 31) * 255 / 31); comp[1] = uint8_t(((v16 >> 5) & 31) * 255 / 31);
                       comp[2] = uint8_t(((v16 >> 10) & 31) * 255 / 31); comp[3] = (v16 >> 15) ? 255 : 0; break;
        default:  // 4444
          comp[0] = uint8_t((v16 & 15) * 17); comp[1] = uint8_t(((v16 >> 4) & 15) * 17);
          comp[2] = uint8_t(((v16 >> 8) & 15) * 17); comp[3] = uint8_t(((v16 >> 12) & 15) * 17);
      }
      uint8_t* o = &rgba[(size_t(by) * t.width + x) * 4];
      std::memcpy(o, comp, 4);
    }
  }
  // Swizzle of the channels (3 bits each for x, y, z, w: 0-3 = component, 4 = 0, 5 = 1). DXT textures usually have
  // 0x688 (no change); for 8888 the order depends on it.
  if (t.swizzle != 0x688 && t.format != kFmt8) {
    const uint32_t blockH = dxt ? 4 : 1;
    const size_t end = size_t(std::min(last * blockH, t.height)) * t.width * 4;
    for (size_t i = size_t(first) * blockH * t.width * 4; i < end; i += 4) {
      uint8_t src[4] = {rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]};
      for (int c = 0; c < 4; ++c) {
        uint32_t s = (t.swizzle >> (3 * c)) & 7;
        rgba[i + c] = s < 4 ? src[s] : (s == 4 ? 0 : 255);
      }
    }
  }
}

bool KeepsBlocks(const XenosTextureInfo& t, const std::vector<uint8_t>& raw) {
  if ((t.format != kFmtDXT1 && t.format != kFmtDXT5) || t.swizzle != 0x688 || t.width % 4 || t.height % 4) return false;
  if (t.format == kFmtDXT5) return true;
  const Layout l = LayoutOf(t);
  std::vector<uint8_t> row(size_t(t.width / 4) * l.blockBytes);
  for (uint32_t y = 0; y < l.rows; ++y) {
    std::memcpy(row.data(), raw.data() + size_t(y) * l.rowBytes, row.size());
    Swap(row.data(), row.size(), t.endian);
    for (size_t i = 0; i < row.size(); i += 8) {
      uint16_t c0, c1;
      uint32_t steps;
      std::memcpy(&c0, &row[i], 2);
      std::memcpy(&c1, &row[i + 2], 2);
      std::memcpy(&steps, &row[i + 4], 4);
      if (c0 <= c1 && (steps & (steps >> 1) & 0x55555555u)) return false;  // step 3 of three colors is transparent
    }
  }
  return true;
}

void CopyBlocks(const XenosTextureInfo& t, const std::vector<uint8_t>& raw, uint8_t* out, size_t pitch, uint32_t first,
                uint32_t last) {
  const Layout l = LayoutOf(t);
  std::vector<uint8_t> row(size_t(t.width / 4) * l.blockBytes);  // `out` is slow to read, so not swapped in place
  for (uint32_t y = first; y < last; ++y) {
    std::memcpy(row.data(), raw.data() + size_t(y) * l.rowBytes, row.size());
    Swap(row.data(), row.size(), t.endian);
    if (t.format == kFmtDXT5) {
      // Normalize BC3 color blocks so c0 > c1 (or c0 == c1 with all index 0).
      // Bit-exact under the 4-color BC3 spec, and avoids mobile GPU hardware quirks
      // (e.g. Adreno 740) that decode c0 <= c1 index 3 as black (0,0,0) with BC3 alpha.
      for (size_t i = 0; i + 16 <= row.size(); i += 16) {
        uint8_t* cb = &row[i + 8];
        uint16_t c0, c1;
        uint32_t bits;
        std::memcpy(&c0, cb, 2);
        std::memcpy(&c1, cb + 2, 2);
        std::memcpy(&bits, cb + 4, 4);
        if (c0 < c1) {
          std::swap(c0, c1);
          bits ^= 0x55555555u;
          std::memcpy(cb, &c0, 2);
          std::memcpy(cb + 2, &c1, 2);
          std::memcpy(cb + 4, &bits, 4);
        } else if (c0 == c1 && bits != 0) {
          bits = 0;
          std::memcpy(cb + 4, &bits, 4);
        }
      }
    }
    std::memcpy(out + y * pitch, row.data(), row.size());
  }
}

void DecodeTexture(const XenosTextureInfo& t, const std::vector<uint8_t>& raw, std::vector<uint8_t>& rgba,
                   const RowLoop& loop) {
  rgba.resize(size_t(t.width) * t.height * 4);
  loop(LayoutOf(t).rows, [&](uint32_t first, uint32_t last) { DecodeRows(t, raw, rgba, first, last); });
}

namespace {

// Textures that are cut out by the alpha test (leaves, grass, grates): averaging alpha makes them thinner with distance
// until they vanish. For textures with nearly binary alpha (90% of the texels < 16 or > 239) the alpha of every level is
// scaled so that the share of texels with alpha >= 0.5 stays that of level 0 (coverage preserving, after Castano). Smooth
// alpha (smoke, particles) is left alone.
void PreserveAlphaCoverage(const std::vector<uint8_t>& rgba, uint32_t height,
                                  std::vector<std::vector<uint8_t>>& levels, const RowLoop& loop) {
  const size_t n0 = rgba.size() / 4;
  if (levels.empty() || n0 == 0) return;
  auto histogram = [](const std::vector<uint8_t>& px, size_t (&count)[256]) {
    for (size_t i = 3; i < px.size(); i += 4) ++count[px[i]];
  };
  size_t count0[256] = {}, binary = 0, covered = 0;
  std::mutex mu;
  const size_t rowBytes = rgba.size() / height;
  loop(height, [&](uint32_t first, uint32_t last) {
    size_t part[256] = {};
    for (size_t i = first * rowBytes + 3; i < last * rowBytes; i += 4) ++part[rgba[i]];
    std::lock_guard<std::mutex> l(mu);
    for (int a = 0; a < 256; ++a) count0[a] += part[a];
  });
  for (int a = 0; a < 256; ++a) {
    if (a < 16 || a > 239) binary += count0[a];
    if (a >= 128) covered += count0[a];
  }
  if (binary * 10 < n0 * 9 || covered == 0 || covered == n0) return;
  const double target = double(covered) / double(n0);
  for (auto& level : levels) {
    size_t count[256] = {};
    histogram(level, count);
    const double n = double(level.size() / 4);
    double lo = 0.0, hi = 8.0;
    for (int it = 0; it < 12; ++it) {
      const double mid = 0.5 * (lo + hi);
      size_t c = 0;
      for (int a = 0; a < 256; ++a)
        if (a * mid >= 127.5) c += count[a];
      if (double(c) / n < target) lo = mid; else hi = mid;
    }
    uint8_t scaled[256];
    for (int a = 0; a < 256; ++a) scaled[a] = uint8_t(std::min(255.0, a * hi + 0.5));
    for (size_t i = 3; i < level.size(); i += 4) level[i] = scaled[level[i]];
  }
}

}  // namespace

// Average of 2x2 texels; with an odd size the last column / row counts twice. Only level 0 of a guest texture is decoded,
// because its mipmaps have another, partly packed layout. Without mipmaps the distance flickered.
void BuildMips(uint32_t width, uint32_t height, const std::vector<uint8_t>& rgba, std::vector<std::vector<uint8_t>>& levels,
               const RowLoop& loop) {
  uint32_t pw = width, ph = height;
  const uint8_t* prev = rgba.data();
  size_t count = 0;
  while (pw > 1 || ph > 1) {
    const uint32_t w = pw > 1 ? pw / 2 : 1, h = ph > 1 ? ph / 2 : 1;
    if (levels.size() <= count) levels.emplace_back();
    std::vector<uint8_t>& level = levels[count++];
    level.resize(size_t(w) * h * 4);
    const uint32_t right = pw > 1 ? 4 : 0;  // pw / 2 pairs never reach the odd last column, so only a width of 1 repeats
    loop(h, [&](uint32_t first, uint32_t last) {
      for (uint32_t y = first; y < last; ++y) {
        const uint8_t* top = prev + size_t(std::min(2 * y, ph - 1)) * pw * 4;
        const uint8_t* bottom = prev + size_t(std::min(2 * y + 1, ph - 1)) * pw * 4;
        uint8_t* out = level.data() + size_t(y) * w * 4;
        for (uint32_t x = 0; x < w; ++x) {
          uint32_t a, b, c, d;
          std::memcpy(&a, top + 8 * size_t(x), 4);
          std::memcpy(&b, top + 8 * size_t(x) + right, 4);
          std::memcpy(&c, bottom + 8 * size_t(x), 4);
          std::memcpy(&d, bottom + 8 * size_t(x) + right, 4);
          // Two channels at a time in 16-bit halves: (a + b + c + d + 2) / 4 cannot overflow into the next one.
          constexpr uint32_t kMask = 0x00FF00FFu, kRound = 0x00020002u;
          const uint32_t even = (((a & kMask) + (b & kMask) + (c & kMask) + (d & kMask) + kRound) >> 2) & kMask;
          const uint32_t odd =
              ((((a >> 8) & kMask) + ((b >> 8) & kMask) + ((c >> 8) & kMask) + ((d >> 8) & kMask) + kRound) >> 2) & kMask;
          const uint32_t v = even | (odd << 8);
          std::memcpy(out + 4 * size_t(x), &v, 4);
        }
      }
    });
    prev = level.data();
    pw = w;
    ph = h;
  }
  levels.resize(count);
  PreserveAlphaCoverage(rgba, height, levels, loop);
}

}  // namespace r3plume
