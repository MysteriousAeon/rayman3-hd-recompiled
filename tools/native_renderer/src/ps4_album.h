// PlayStation 4 only: photos of the album. The renderer writes them itself (ports/ps4/patches/ps4_headers/r3hd_ps4_photo.h):
// 512x512 BC1, block after block, little-endian, while the title's own texture header says tiled and big-endian. Such a
// linear picture is known by its content, so that a real menu picture of the same size keeps its normal way.
// No render target can have this format, so a copy of one never belongs to such a texture.
// Only the C++ library: tools/g6p363_ps4_host_test.cpp runs it alone.
#pragma once

#include <cstddef>
#include <cstdint>

namespace r3plume {

constexpr uint32_t kAlbumSize = 512;                                              // pixels, both ways
constexpr size_t kAlbumBytes = size_t(kAlbumSize / 4) * (kAlbumSize / 4) * 8;  // BC1

// Blocks whose first colour is the smaller one, read as ours (little-endian) and as the title's (big-endian). An encoder of
// opaque pictures never writes such a block; read the wrong way round, about every second block is one.
struct AlbumOrder {
  uint32_t ours = 0, titles = 0, plain = 0;  // plain: blocks of one colour, which say nothing
};
inline AlbumOrder OrderOfAlbum(const uint8_t* data) {
  AlbumOrder n;
  for (size_t i = 0; i < kAlbumBytes; i += 8) {
    const unsigned a = data[i], b = data[i + 1], c = data[i + 2], d = data[i + 3];
    n.ours += (a | b << 8) < (c | d << 8);
    n.titles += (b | a << 8) < (d | c << 8);
    n.plain += a == c && b == d;
  }
  return n;
}
// `tiled`: the title's header says so. Such a picture is always ours: this renderer cannot read a tiled texture and draws it
// white, which is what a photo without a picture (all zeros) did on a console (2026-12-31). For a linear one the more likely
// order decides, not a single block.
inline bool IsOwnAlbumPhoto(const uint8_t* data, size_t size, bool tiled) {
  if (!data || size < kAlbumBytes) return false;
  if (tiled) return true;
  const AlbumOrder n = OrderOfAlbum(data);
  return n.ours <= n.titles;
}

}  // namespace r3plume
