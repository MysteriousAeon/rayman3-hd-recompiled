// PlayStation 4 only: photos of the album. The renderer writes them itself (ports/ps4/patches/ps4_headers/r3hd_ps4_photo.h):
// 512x512 BC1, block after block, little-endian, while the title's own texture header says tiled and big-endian. Such a
// picture is known by its content, so that a real menu picture of the same size keeps its normal way.
// Only the C++ library: tools/g6p363_ps4_host_test.cpp runs it alone.
#pragma once

#include <cstddef>
#include <cstdint>

namespace r3plume {

constexpr uint32_t kAlbumSize = 512;                                              // pixels, both ways
constexpr size_t kAlbumBytes = size_t(kAlbumSize / 4) * (kAlbumSize / 4) * 8;  // BC1

// Our encoder never writes a block whose first colour is the smaller one. In a picture of the title, read the wrong way
// round, about every second block has that.
inline bool IsOwnAlbumPhoto(const uint8_t* data, size_t size) {
  if (!data || size < kAlbumBytes) return false;
  bool any = false;
  for (size_t i = 0; i < kAlbumBytes; i += 8) {
    const unsigned c0 = data[i] | data[i + 1] << 8, c1 = data[i + 2] | data[i + 3] << 8;
    if (c0 < c1) return false;
    any = any || c0 != c1;
  }
  return any;  // one colour in every block (a photo that was never filled): nothing to recognize
}

}  // namespace r3plume
