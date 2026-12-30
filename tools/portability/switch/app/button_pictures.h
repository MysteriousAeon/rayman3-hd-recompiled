// G6-P318 (D-548): the console's own button names in the title's pictures. button_pictures.bin holds only our drawings: for each block of
// 4x4 texels its place in fix.btf, a check number of the block that belongs there, and 16 texels with how much of each is ours. The title's
// block is unpacked, our share laid over it and packed again while the title reads the file. The file on the card stays as it is.
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace r3hd_buttons {

using Texel = std::array<int, 4>;

struct Record {  // little endian, as button_pictures.py writes it
  uint64_t offset;
  uint32_t check;
  uint32_t size;          // 8 DXT1, 16 DXT5
  uint8_t texel[16][5];   // red, green, blue, alpha, share of ours
};
static_assert(sizeof(Record) == 96);

inline uint32_t Check(const uint8_t* p, size_t n) {
  uint32_t h = 2166136261u;
  for (size_t i = 0; i < n; ++i) h = (h ^ p[i]) * 16777619u;
  return h;
}
inline Texel From565(uint32_t c) {
  const int r = c >> 11 & 31, g = c >> 5 & 63, b = c & 31;
  return {(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2), 255};
}
inline uint32_t To565(const Texel& c) {
  return uint32_t((c[0] * 31 + 127) / 255) << 11 | uint32_t((c[1] * 63 + 127) / 255) << 5 | uint32_t((c[2] * 31 + 127) / 255);
}
inline int Distance(const Texel& a, const Texel& b) {
  int d = 0;
  for (int c = 0; c < 3; ++c) d += (a[c] - b[c]) * (a[c] - b[c]);
  return d;
}
inline std::array<Texel, 4> Colours(uint32_t a, uint32_t b, bool four) {
  std::array<Texel, 4> t = {From565(a), From565(b), {}, {}};
  for (int c = 0; c < 3; ++c) {
    t[2][c] = four ? (2 * t[0][c] + t[1][c]) / 3 : (t[0][c] + t[1][c]) / 2;
    t[3][c] = four ? (t[0][c] + 2 * t[1][c]) / 3 : 0;
  }
  t[2][3] = 255;
  t[3][3] = four ? 255 : 0;
  return t;
}
inline std::array<int, 8> Alphas(int a, int b) {
  std::array<int, 8> t = {a, b};
  if (a > b) for (int i = 1; i < 7; ++i) t[i + 1] = ((7 - i) * a + i * b) / 7;
  else { for (int i = 1; i < 5; ++i) t[i + 1] = ((5 - i) * a + i * b) / 5; t[6] = 0; t[7] = 255; }
  return t;
}
inline uint32_t Word(const uint8_t* p, int n) {
  uint32_t v = 0;
  for (int i = 0; i < n; ++i) v |= uint32_t(p[i]) << 8 * i;
  return v;
}
inline void Put(uint8_t* p, uint32_t v, int n) { for (int i = 0; i < n; ++i) p[i] = uint8_t(v >> 8 * i); }

// `p` in the usual byte order (the title's file has each pair of bytes exchanged)
inline std::array<Texel, 16> Unpack(const uint8_t* p, size_t size) {
  std::array<Texel, 16> out;
  const uint8_t* colour = p + size - 8;
  const uint32_t a = Word(colour, 2), b = Word(colour + 2, 2), index = Word(colour + 4, 4);
  const auto t = Colours(a, b, size == 16 || a > b);
  for (int i = 0; i < 16; ++i) out[i] = t[index >> 2 * i & 3];
  if (size == 16) {
    const auto alpha = Alphas(p[0], p[1]);
    const uint64_t bits = uint64_t(Word(p + 2, 4)) | uint64_t(Word(p + 6, 2)) << 32;
    for (int i = 0; i < 16; ++i) out[i][3] = alpha[bits >> 3 * i & 7];
  }
  return out;
}
inline void Pack(const std::array<Texel, 16>& in, uint8_t* p, size_t size) {
  int far = -1, x = 0, y = 0;  // the two most different texels are the ends of the block's colours
  for (int i = 0; i < 16; ++i)
    for (int j = i + 1; j < 16; ++j)
      if (const int d = Distance(in[i], in[j]); d > far && (size == 8 || (in[i][3] && in[j][3]))) far = d, x = i, y = j;
  uint32_t a = To565(in[x]), b = To565(in[y]), index = 0;
  if (a < b) std::swap(a, b);
  const auto t = Colours(a, b, true);
  if (a != b) {
    for (int i = 0; i < 16; ++i) {
      int best = 0;
      for (int k = 1; k < 4; ++k) if (Distance(in[i], t[k]) < Distance(in[i], t[best])) best = k;
      index |= uint32_t(best) << 2 * i;
    }
  }  // equal ends: index 0 everywhere, right in both readings of a DXT1 block
  uint8_t* colour = p + size - 8;
  Put(colour, a, 2), Put(colour + 2, b, 2), Put(colour + 4, index, 4);
  if (size != 16) return;
  int low = 255, high = 0;
  for (const auto& c : in) low = std::min(low, c[3]), high = std::max(high, c[3]);
  uint64_t bits = 0;
  if (high > low) {
    const auto alpha = Alphas(high, low);
    for (int i = 0; i < 16; ++i) {
      int best = 0;
      for (int k = 1; k < 8; ++k) if (std::abs(in[i][3] - alpha[k]) < std::abs(in[i][3] - alpha[best])) best = k;
      bits |= uint64_t(best) << 3 * i;
    }
  }
  p[0] = uint8_t(high), p[1] = uint8_t(low);
  Put(p + 2, uint32_t(bits), 4), Put(p + 6, uint32_t(bits >> 32), 2);
}
inline void Exchange(uint8_t* p, size_t n) { for (size_t i = 0; i < n; i += 2) std::swap(p[i], p[i + 1]); }

inline bool Lay(const Record& r, uint8_t* p) {
  if (Check(p, r.size) != r.check) return false;
  uint8_t block[16];
  std::memcpy(block, p, r.size);
  Exchange(block, r.size);
  auto t = Unpack(block, r.size);
  for (int i = 0; i < 16; ++i)
    for (int c = 0; c < 4; ++c) t[i][c] = (t[i][c] * (255 - r.texel[i][4]) + r.texel[i][c] * r.texel[i][4] + 127) / 255;
  Pack(t, block, r.size);
  Exchange(block, r.size);
  std::memcpy(p, block, r.size);
  return true;
}

inline std::vector<Record> Parse(const std::string& file) {
  static constexpr char kName[] = "R3HDBTN1";
  uint32_t count = 0;
  if (file.size() < 12 || std::memcmp(file.data(), kName, 8)) return {};
  std::memcpy(&count, file.data() + 8, 4);
  if (count > 65536 || file.size() != 12 + size_t(count) * sizeof(Record)) return {};
  std::vector<Record> out(count);
  if (count) std::memcpy(out.data(), file.data() + 12, count * sizeof(Record));
  for (size_t i = 0; i < out.size(); ++i)
    if ((out[i].size != 8 && out[i].size != 16) || (i && out[i].offset < out[i - 1].offset + out[i - 1].size)) return {};
  return out;
}
struct Counts { size_t laid = 0, other = 0, split = 0; };  // blocks: done; not the title's own; cut by the end of a read
inline Counts After(const std::vector<Record>& all, uint64_t offset, uint8_t* data, size_t length) {
  Counts n;
  auto r = std::lower_bound(all.begin(), all.end(), offset, [](const Record& a, uint64_t at) { return a.offset + a.size <= at; });
  for (; r != all.end() && r->offset < offset + length; ++r) {
    if (r->offset < offset || r->offset + r->size > offset + length) ++n.split;
    else if (Lay(*r, data + (r->offset - offset))) ++n.laid;
    else ++n.other;
  }
  return n;
}

}  // namespace r3hd_buttons
