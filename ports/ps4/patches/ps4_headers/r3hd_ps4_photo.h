#pragma once

// Album photos. The title reads the picture back from guest memory, which the native renderer does not fill, and stores a
// photo without a picture. The renderer keeps one 512 x 512 picture here when the title takes the photo; the file
// that the title makes next gets it (header "AAAA\x00\x02\x00\x00", then 131,072 bytes DXT1). Written by SoftwareRat.
//
// Only the photo made in this session is filled (G6-P363). An older empty one has lost its picture for good; it stays as
// it is and is not shown.

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <mutex>
#include <string>
#include <vector>

namespace rex::r3hd_ps4_photo {

inline constexpr uint32_t kPhotoW = 512u;
inline constexpr uint32_t kPhotoH = 512u;
inline constexpr size_t kPhotoPayloadBytes = (kPhotoW / 4u) * (kPhotoH / 4u) * 8u;  // 131,072
inline constexpr size_t kPhotoFileBytes = 8u + kPhotoPayloadBytes;                   // 131,080

struct State {
  std::atomic<bool> capture_requested{false};
  std::atomic<bool> has_snapshot{false};
  std::mutex mu;
  std::vector<uint8_t> picture;  // 512 x 512 x R, G, B, 255
  std::filesystem::path created_file;  // the new photo of the title, until it has its picture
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

// The picture is only made smaller here; it is packed when a photo needs it.
inline void SetSnapshotFromBGRA(const uint8_t* src, uint32_t src_w, uint32_t src_h, uint32_t src_row_pixels) {
  if (!src || src_w == 0 || src_h == 0) return;
  State& st = Get();
  std::lock_guard<std::mutex> lock(st.mu);
  st.picture.resize(size_t(kPhotoW) * kPhotoH * 4u);
  uint8_t* dst = st.picture.data();
  for (uint32_t y = 0; y < kPhotoH; ++y) {
    const uint8_t* row = src + uint64_t(y * src_h / kPhotoH) * src_row_pixels * 4u;
    for (uint32_t x = 0; x < kPhotoW; ++x, dst += 4) {
      const uint8_t* p = row + size_t(x * src_w / kPhotoW) * 4u;
      dst[0] = p[2];
      dst[1] = p[1];
      dst[2] = p[0];
      dst[3] = 255;
    }
  }
  st.has_snapshot.store(true, std::memory_order_release);
}

inline bool CopySnapshot(uint8_t* dst, size_t dst_size) {
  if (!dst || dst_size < kPhotoPayloadBytes || !HasSnapshot()) return false;
  State& st = Get();
  std::lock_guard<std::mutex> lock(st.mu);
  for (uint32_t by = 0; by < kPhotoH; by += 4) {
    for (uint32_t bx = 0; bx < kPhotoW; bx += 4, dst += 8) {
      uint8_t block[16][4];
      for (uint32_t y = 0; y < 4; ++y)
        std::memcpy(block[y * 4], st.picture.data() + (size_t(by + y) * kPhotoW + bx) * 4u, 16);
      EncodeBC1Block(block, dst);
    }
  }
  return true;
}

// The title writes the name with a space in front: " P_RAY150", " P_0".
inline bool IsPhotoName(const std::string& name) {
  const size_t at = name.find_first_not_of(' ');
  return at != std::string::npos && name.compare(at, 2, "P_") == 0;
}

// A photo of the right size with nothing but zeros after its header.
inline bool IsEmptyPhoto(const std::filesystem::path& file) {
  std::FILE* f = std::fopen(file.string().c_str(), "rb");
  if (!f) return false;
  std::vector<uint8_t> bytes(kPhotoFileBytes + 1);
  const size_t n = std::fread(bytes.data(), 1, bytes.size(), f);
  std::fclose(f);
  return n == kPhotoFileBytes && std::all_of(bytes.begin() + 8, bytes.begin() + kPhotoFileBytes, [](uint8_t b) { return b == 0; });
}

inline void NoteCreated(const std::string& name, const std::filesystem::path& file) {
  State& st = Get();
  std::lock_guard<std::mutex> lock(st.mu);
  if (IsPhotoName(name)) st.created_file = file;
}

// When the title closes any save. The name it uses for that is not compared: it may differ in its case from the one it opened
// the photo with. While the photo is not complete yet, it is tried again at the next close.
enum class Fill { kNothing, kLater, kHasPicture, kNoSnapshot, kFailed, kDone };
inline const char* FillName(Fill f) {
  constexpr const char* names[] = {"nothing to do", "not complete yet", "has a picture of its own", "no picture was kept", "could not be written", "picture stored"};
  return names[int(f)];
}
// The photo in `file` gets the picture when it has none.
inline Fill FillFile(const std::filesystem::path& file) {
  std::error_code ec;
  if (std::filesystem::file_size(file, ec) != kPhotoFileBytes || ec) return Fill::kLater;
  if (!IsEmptyPhoto(file)) return Fill::kHasPicture;
  std::vector<uint8_t> payload(kPhotoPayloadBytes);
  if (!CopySnapshot(payload.data(), payload.size())) return Fill::kNoSnapshot;
  std::FILE* f = std::fopen(file.string().c_str(), "r+b");
  bool ok = f && std::fseek(f, 8, SEEK_SET) == 0 && std::fwrite(payload.data(), 1, payload.size(), f) == payload.size();
  if (f) ok = std::fclose(f) == 0 && ok;
  return ok ? Fill::kDone : Fill::kFailed;
}

// The same for content that is still in its staging folder: everything in it is new. Nobody has noted it (NoteCreated).
inline Fill FillStaged(const std::filesystem::path& content) {
  std::error_code ec;
  for (std::filesystem::directory_iterator it(content, ec), end; !ec && it != end; it.increment(ec))
    if (IsPhotoName(it->path().filename().string())) return FillFile(it->path());
  return Fill::kNothing;
}

inline Fill FillCreated() {
  State& st = Get();
  std::filesystem::path file;
  {
    std::lock_guard<std::mutex> lock(st.mu);
    file = st.created_file;
  }
  if (file.empty()) return Fill::kNothing;
  const Fill done = FillFile(file);
  if (done == Fill::kLater) return done;
  std::lock_guard<std::mutex> lock(st.mu);
  if (st.created_file == file) st.created_file.clear();
  return done;
}

}  // namespace rex::r3hd_ps4_photo
