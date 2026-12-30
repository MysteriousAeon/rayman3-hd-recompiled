// Compresses RGBA8 pictures to BC1 (color) and BC3 (color and smooth alpha), fast enough for the loading of a level.
#pragma once

#include <cstdint>

namespace r3plume {

constexpr uint32_t BlockBytesOf(bool alpha) { return alpha ? 16 : 8; }  // BC3 : BC1

// Compresses the rows of blocks [firstRow, lastRow) of a picture with tightly packed rows. `out` is the first row of blocks of
// the whole result, with `outPitch` bytes from one row of blocks to the next. Texels beyond an edge repeat the last one.
// Without `alpha` the alpha of the picture is ignored.
void CompressBlocks(const uint8_t* rgba, uint32_t width, uint32_t height, bool alpha, uint8_t* out, uint32_t outPitch,
                    uint32_t firstRow, uint32_t lastRow);

}  // namespace r3plume
