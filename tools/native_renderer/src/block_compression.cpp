// See block_compression.h.
#include "block_compression.h"

#include <algorithm>
#include <cmath>
#include <cstring>

// The order of additions does not matter here, so sums may use vector instructions too.
#pragma clang fp reassociate(on) contract(fast)

namespace r3plume {
namespace {

// A block as three planes: the loops over 16 texels become a few vector instructions.
struct Colors {
  float c[3][16];
};

uint16_t To565(const float* v) {
  auto part = [](float x, float most) { return uint32_t(std::clamp(x * most / 255.0f + 0.5f, 0.0f, most)); };
  return uint16_t(part(v[0], 31.0f) << 11 | part(v[1], 63.0f) << 5 | part(v[2], 31.0f));
}

void From565(uint16_t c, float* v) {
  const uint32_t r = c >> 11, g = (c >> 5) & 63, b = c & 31;
  v[0] = float(r << 3 | r >> 2);
  v[1] = float(g << 2 | g >> 4);
  v[2] = float(b << 3 | b >> 2);
}

// Steps 0-3 from color `from` to color `to` for every texel, and the squared error.
float Fit(const Colors& px, uint16_t from, uint16_t to, float steps[16]) {
  float a[3], b[3], d[3];
  From565(from, a);
  From565(to, b);
  float length = 0.0f;
  for (int k = 0; k < 3; ++k) {
    d[k] = b[k] - a[k];
    length += d[k] * d[k];
  }
  const float scale = length > 0.0f ? 3.0f / length : 0.0f;
  float error = 0.0f;
  for (int i = 0; i < 16; ++i) {
    const float t = ((px.c[0][i] - a[0]) * d[0] + (px.c[1][i] - a[1]) * d[1] + (px.c[2][i] - a[2]) * d[2]) * scale;
    steps[i] = float(int(std::min(std::max(t, 0.0f), 3.0f) + 0.5f));
  }
  for (int k = 0; k < 3; ++k) {
    float sum = 0.0f;
    for (int i = 0; i < 16; ++i) {
      const float e = px.c[k][i] - (a[k] + d[k] * steps[i] * (1.0f / 3.0f));
      sum += e * e;
    }
    error += sum;
  }
  return error;
}

// Both ends for given steps with the least squared error.
bool Refine(const Colors& px, const float steps[16], uint16_t& from, uint16_t& to) {
  float aa = 0, ab = 0, bb = 0, ax[3], bx[3];
  for (int i = 0; i < 16; ++i) {
    const float b = steps[i] * (1.0f / 3.0f), a = 1.0f - b;
    aa += a * a;
    ab += a * b;
    bb += b * b;
  }
  for (int k = 0; k < 3; ++k) {
    float all = 0, part = 0;
    for (int i = 0; i < 16; ++i) {
      all += px.c[k][i];
      part += px.c[k][i] * steps[i];
    }
    bx[k] = part * (1.0f / 3.0f);
    ax[k] = all - bx[k];
  }
  const float det = aa * bb - ab * ab;
  if (std::abs(det) < 1e-3f) return false;
  float p[3], q[3];
  for (int k = 0; k < 3; ++k) {
    p[k] = (ax[k] * bb - bx[k] * ab) / det;
    q[k] = (bx[k] * aa - ax[k] * ab) / det;
  }
  from = To565(p);
  to = To565(q);
  return true;
}

void ColorBlock(const Colors& px, uint8_t out[8]) {
  float mean[3], lo[3], hi[3];
  for (int k = 0; k < 3; ++k) {
    float sum = 0, least = 255.0f, most = 0.0f;
    for (int i = 0; i < 16; ++i) {
      sum += px.c[k][i];
      least = std::min(least, px.c[k][i]);
      most = std::max(most, px.c[k][i]);
    }
    mean[k] = sum * (1.0f / 16.0f);
    lo[k] = least;
    hi[k] = most;
  }
  uint16_t from, to;
  float steps[16] = {};
  if (lo[0] == hi[0] && lo[1] == hi[1] && lo[2] == hi[2]) {
    from = to = To565(lo);
  } else {
    // Diagonal of the bounding box in the direction in which the colors change together, a little shorter.
    int main = 0;
    for (int k = 1; k < 3; ++k)
      if (hi[k] - lo[k] > hi[main] - lo[main]) main = k;
    for (int k = 0; k < 3; ++k) {
      float together = 0;
      for (int i = 0; i < 16; ++i) together += (px.c[k][i] - mean[k]) * (px.c[main][i] - mean[main]);
      const float inset = (hi[k] - lo[k]) * (1.0f / 16.0f);
      lo[k] += inset;
      hi[k] -= inset;
      if (together < 0) std::swap(lo[k], hi[k]);
    }
    from = To565(hi);
    to = To565(lo);
    const float error = Fit(px, from, to, steps);
    uint16_t from2, to2;
    float steps2[16];
    // One round, and only from 3 of 255 per channel on: more brought 2 % less error for a third more time.
    if (error > 48.0f * 3.0f * 3.0f && Refine(px, steps, from2, to2) && (from2 != from || to2 != to) &&
        Fit(px, from2, to2, steps2) < error) {
      from = from2;
      to = to2;
      std::memcpy(steps, steps2, sizeof(steps));
    }
  }
  // The first color has to be the greater number: otherwise a block has only three colors, and black. Equal ones: step 0.
  const bool swap = from < to;
  if (swap) std::swap(from, to);
  static constexpr uint8_t kIndex[4] = {0, 2, 3, 1};  // of the steps from the first color to the second
  uint32_t bits = 0;
  if (from != to)
    for (int i = 0; i < 16; ++i) {
      const int step = int(steps[i]);
      bits |= uint32_t(kIndex[swap ? 3 - step : step]) << (2 * i);
    }
  std::memcpy(out, &from, 2);
  std::memcpy(out + 2, &to, 2);
  std::memcpy(out + 4, &bits, 4);
}

void AlphaBlock(const uint8_t alpha[16], uint8_t out[8]) {
  uint32_t lo = 255, hi = 0;
  for (int i = 0; i < 16; ++i) {
    lo = std::min<uint32_t>(lo, alpha[i]);
    hi = std::max<uint32_t>(hi, alpha[i]);
  }
  uint64_t bits = 0;
  if (hi > lo) {
    static constexpr uint8_t kIndex[8] = {1, 7, 6, 5, 4, 3, 2, 0};  // of the steps from the least alpha to the most
    const uint32_t range = hi - lo;
    for (int i = 0; i < 16; ++i) bits |= uint64_t(kIndex[((alpha[i] - lo) * 14 + range) / (2 * range)]) << (3 * i);
  }
  out[0] = uint8_t(hi);
  out[1] = uint8_t(lo);
  std::memcpy(out + 2, &bits, 6);
}

}  // namespace

void CompressBlocks(const uint8_t* rgba, uint32_t width, uint32_t height, bool alpha, uint8_t* out, uint32_t outPitch,
                    uint32_t firstRow, uint32_t lastRow) {
  const uint32_t blockBytes = BlockBytesOf(alpha);
  for (uint32_t by = firstRow; by < lastRow; ++by) {
    uint8_t* o = out + size_t(by) * outPitch;
    for (uint32_t bx = 0; bx < (width + 3) / 4; ++bx, o += blockBytes) {
      uint8_t block[64];
      for (uint32_t y = 0; y < 4; ++y) {
        const uint8_t* row = rgba + size_t(std::min(by * 4 + y, height - 1)) * width * 4;
        if (bx * 4 + 4 <= width) std::memcpy(block + 16 * y, row + size_t(bx) * 16, 16);
        else
          for (uint32_t x = 0; x < 4; ++x) std::memcpy(block + 16 * y + 4 * x, row + size_t(std::min(bx * 4 + x, width - 1)) * 4, 4);
      }
      Colors px;
      for (int k = 0; k < 3; ++k)
        for (int i = 0; i < 16; ++i) px.c[k][i] = float(block[4 * i + k]);
      if (alpha) {
        uint8_t a[16];
        for (int i = 0; i < 16; ++i) a[i] = block[4 * i + 3];
        AlphaBlock(a, o);
      }
      ColorBlock(px, alpha ? o + 8 : o);
    }
  }
}

}  // namespace r3plume
