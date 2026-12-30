// Decodes Xenos textures from guest memory to RGBA8.
#pragma once

#include <cstdint>
#include <functional>
#include <vector>

namespace r3plume {

// Reads guest memory: (address, destination, length) -> success.
using GuestRead = std::function<bool(uint32_t, void*, size_t)>;

struct XenosTextureInfo {
  uint32_t format = 0, endian = 0, width = 0, height = 0, pitch = 0;  // pitch in texels
  uint32_t base = 0, swizzle = 0x688;
  bool tiled = false;
  uint32_t dimension = 0;
  bool packedMips = false;  // d5 bit 11: small levels packed into one 32x32 tile
};

// Reads the 6 dwords of a texture fetch constant (host byte order).
XenosTextureInfo ParseTextureFetch(const uint32_t fetch[6]);

// Whether this format and layout is supported (linear 2D: DXT1/3/5, 8888, 8_8, 8, 565, 4444).
bool CanDecode(const XenosTextureInfo& t);

// Bytes of level 0 in guest memory (rows of `pitch`).
uint32_t TextureBytes(const XenosTextureInfo& t);

// Copies the bytes of level 0 from guest memory. Has to happen at the draw; decoding them can wait.
bool ReadTexture(const XenosTextureInfo& t, const GuestRead& read, std::vector<uint8_t>& raw);

// Runs fn(first, last) over all rows, in one go or in bands on several threads.
using RowLoop = std::function<void(uint32_t rows, const std::function<void(uint32_t first, uint32_t last)>& fn)>;
inline void AllRows(uint32_t rows, const std::function<void(uint32_t, uint32_t)>& fn) { fn(0, rows); }

// Decodes what ReadTexture returned to RGBA8 (rows of width * 4 bytes, no padding). Any thread. The vectors can be used
// again for the next texture, which saves the page faults of new ones; the same for BuildMips.
void DecodeTexture(const XenosTextureInfo& t, const std::vector<uint8_t>& raw, std::vector<uint8_t>& rgba,
                   const RowLoop& loop = AllRows);

// Whether the graphics card can use level 0 as it is (BC1 or BC3): DXT1 or DXT5 with sides of whole blocks and the usual
// order of the channels. A DXT1 texture with transparent texels cannot: its mipmaps need smooth alpha, which BC1 does not have.
bool KeepsBlocks(const XenosTextureInfo& t, const std::vector<uint8_t>& raw);
inline bool IsDXT5(const XenosTextureInfo& t) { return t.format == 20; }

// Copies the rows of blocks [first, last) of level 0 for the graphics card, `pitch` bytes from one to the next.
void CopyBlocks(const XenosTextureInfo& t, const std::vector<uint8_t>& raw, uint8_t* out, size_t pitch, uint32_t first,
                uint32_t last);

// Mip chain (levels 1..n) from level 0 in RGBA8. Any thread.
void BuildMips(uint32_t width, uint32_t height, const std::vector<uint8_t>& rgba, std::vector<std::vector<uint8_t>>& levels,
               const RowLoop& loop = AllRows);

}  // namespace r3plume
