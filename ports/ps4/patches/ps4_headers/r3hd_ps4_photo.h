#pragma once

// One-shot Plume scene snapshot encoded as 512x512 DXT1 (BC1) = 131,072 bytes exact
// for Rayman 3 HD Album photos (P_RAY150, P_COO0, etc.: header "AAAA\x00\x02\x00\x00" + 131,072 B).

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <mutex>

namespace rex::r3hd_ps4_photo {

inline constexpr uint32_t kPhotoW = 512u;
inline constexpr uint32_t kPhotoH = 512u;
inline constexpr size_t kPhotoPayloadBytes = (kPhotoW / 4u) * (kPhotoH / 4u) * 8u;  // 131,072
inline constexpr size_t kPhotoFileBytes = 8u + kPhotoPayloadBytes;                   // 131,080

struct State {
  std::atomic<bool> capture_requested{false};
  std::atomic<bool> has_snapshot{false};
  std::mutex mu;
  std::array<uint8_t, kPhotoPayloadBytes> dxt1{};
};

inline State& Get() {
  static State s;
  return s;
}

inline void RequestCapture() {
  Get().capture_requested.store(true, std::memory_order_release);
}

inline bool TakeCaptureRequest() {
  return Get().capture_requested.exchange(false, std::memory_order_acq_rel);
}

inline bool HasSnapshot() {
  return Get().has_snapshot.load(std::memory_order_acquire);
}

inline uint16_t Pack565(int r, int g, int b) {
  return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | ((b & 0xF8) >> 3));
}

inline void EncodeBC1Block(const uint8_t block_rgba[16][4], uint8_t out[8]) {
  int min_r = 255, min_g = 255, min_b = 255;
  int max_r = 0, max_g = 0, max_b = 0;
  for (int i = 0; i < 16; ++i) {
    const int r = block_rgba[i][0];
    const int g = block_rgba[i][1];
    const int b = block_rgba[i][2];
    if (r < min_r) min_r = r;
    if (g < min_g) min_g = g;
    if (b < min_b) min_b = b;
    if (r > max_r) max_r = r;
    if (g > max_g) max_g = g;
    if (b > max_b) max_b = b;
  }
  uint16_t c0 = Pack565(max_r, max_g, max_b);
  uint16_t c1 = Pack565(min_r, min_g, min_b);
  if (c0 < c1) std::swap(c0, c1);
  if (c0 == c1) {
    // Solid block: emit 4-color mode or identical color index 0.
    std::memcpy(out + 0, &c0, 2);
    std::memcpy(out + 2, &c1, 2);
    out[4] = out[5] = out[6] = out[7] = 0;
    return;
  }

  auto unpack = [](uint16_t c, int& r, int& g, int& b) {
    r = ((c >> 11) & 31) * 255 / 31;
    g = ((c >> 5) & 63) * 255 / 63;
    b = (c & 31) * 255 / 31;
  };
  int p[4][3];
  unpack(c0, p[0][0], p[0][1], p[0][2]);
  unpack(c1, p[1][0], p[1][1], p[1][2]);
  p[2][0] = (2 * p[0][0] + p[1][0]) / 3;
  p[2][1] = (2 * p[0][1] + p[1][1]) / 3;
  p[2][2] = (2 * p[0][2] + p[1][2]) / 3;
  p[3][0] = (p[0][0] + 2 * p[1][0]) / 3;
  p[3][1] = (p[0][1] + 2 * p[1][1]) / 3;
  p[3][2] = (p[0][2] + 2 * p[1][2]) / 3;

  uint32_t indices = 0;
  for (int i = 0; i < 16; ++i) {
    const int r = block_rgba[i][0];
    const int g = block_rgba[i][1];
    const int b = block_rgba[i][2];
    int best_idx = 0;
    int best_dist = 0x7FFFFFFF;
    for (int k = 0; k < 4; ++k) {
      const int dr = r - p[k][0];
      const int dg = g - p[k][1];
      const int db = b - p[k][2];
      const int d = dr * dr + dg * dg + db * db;
      if (d < best_dist) {
        best_dist = d;
        best_idx = k;
      }
    }
    indices |= (static_cast<uint32_t>(best_idx) << (i * 2));
  }
  std::memcpy(out + 0, &c0, 2);
  std::memcpy(out + 2, &c1, 2);
  std::memcpy(out + 4, &indices, 4);
}

inline void SetSnapshotFromBGRA(const uint8_t* src, uint32_t src_w, uint32_t src_h,
                                uint32_t src_row_pixels) {
  if (!src || src_w == 0 || src_h == 0) return;
  auto& st = Get();
  {
    std::lock_guard<std::mutex> lock(st.mu);
    uint8_t* dst = st.dxt1.data();
    for (uint32_t by = 0; by < kPhotoH; by += 4) {
      for (uint32_t bx = 0; bx < kPhotoW; bx += 4) {
        uint8_t blk[16][4];
        for (uint32_t py = 0; py < 4; ++py) {
          const uint32_t sy = ((by + py) * src_h) / kPhotoH;
          const uint8_t* row = src + uint64_t(sy) * src_row_pixels * 4u;
          for (uint32_t px = 0; px < 4; ++px) {
            const uint32_t sx = ((bx + px) * src_w) / kPhotoW;
            const uint8_t* sp = row + sx * 4u;
            // kSwapFormat on Vulkan/PS4 is B8G8R8A8_UNORM -> store R, G, B, 255
            blk[py * 4 + px][0] = sp[2];
            blk[py * 4 + px][1] = sp[1];
            blk[py * 4 + px][2] = sp[0];
            blk[py * 4 + px][3] = 255;
          }
        }
        EncodeBC1Block(blk, dst);
        dst += 8;
      }
    }
  }
  st.has_snapshot.store(true, std::memory_order_release);
}

inline bool CopySnapshot(uint8_t* dst, size_t dst_size) {
  if (!dst || dst_size < kPhotoPayloadBytes || !HasSnapshot()) return false;
  auto& st = Get();
  std::lock_guard<std::mutex> lock(st.mu);
  std::memcpy(dst, st.dxt1.data(), kPhotoPayloadBytes);
  return true;
}

}  // namespace rex::r3hd_ps4_photo
