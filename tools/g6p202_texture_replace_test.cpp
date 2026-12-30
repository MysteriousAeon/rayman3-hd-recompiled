// G6-P202 (D-428): unit test of the texture replacement CPU core (tools/g6p202_texture_replace.h).
// Built and run by tools/g6p202_texture_replace_regression.py with the pinned SDK's vendored xxHash and stb_image.
// Synthetic data only: no game data is read.
#define XXH_INLINE_ALL
#include "g6p202_texture_replace.h"
#include <chrono>

#include <cmath>
#include <cstdio>
#include <random>

using namespace r3hd_texrepl;

static int g_pass = 0, g_fail = 0;
#define CHECK(cond, what)                                   \
  do {                                                      \
    if (cond) {                                             \
      ++g_pass;                                             \
    } else {                                                \
      ++g_fail;                                             \
      std::printf("FAIL %s (line %d)\n", what, __LINE__);   \
    }                                                       \
  } while (0)

// ---- small reference decoders (test only) ----
static void Decode565(uint16_t c, int o[3]) { detail::From565(c, o); }
static void DecodeBC1(const uint8_t* b, uint8_t out[64], bool bc1_alpha) {
  uint16_t c0 = uint16_t(b[0] | b[1] << 8), c1 = uint16_t(b[2] | b[3] << 8);
  int p[4][4];
  Decode565(c0, p[0]);
  Decode565(c1, p[1]);
  p[0][3] = p[1][3] = 255;
  if (c0 > c1 || !bc1_alpha) {
    for (int k = 0; k < 3; ++k) p[2][k] = (2 * p[0][k] + p[1][k]) / 3, p[3][k] = (p[0][k] + 2 * p[1][k]) / 3;
    p[2][3] = p[3][3] = 255;
  } else {
    for (int k = 0; k < 3; ++k) p[2][k] = (p[0][k] + p[1][k]) / 2, p[3][k] = 0;
    p[2][3] = 255;
    p[3][3] = 0;
  }
  uint32_t idx = uint32_t(b[4]) | uint32_t(b[5]) << 8 | uint32_t(b[6]) << 16 | uint32_t(b[7]) << 24;
  for (int i = 0; i < 16; ++i)
    for (int k = 0; k < 4; ++k) out[i * 4 + k] = uint8_t(p[(idx >> (2 * i)) & 3][k]);
}
static void DecodeBC3(const uint8_t* b, uint8_t out[64]) {
  DecodeBC1(b + 8, out, false);
  int a0 = b[0], a1 = b[1], pal[8] = {a0, a1};
  if (a0 > a1)
    for (int k = 1; k < 7; ++k) pal[k + 1] = ((7 - k) * a0 + k * a1) / 7;
  else {
    for (int k = 1; k < 5; ++k) pal[k + 1] = ((5 - k) * a0 + k * a1) / 5;
    pal[6] = 0;
    pal[7] = 255;
  }
  uint64_t bits = 0;
  for (int k = 0; k < 6; ++k) bits |= uint64_t(b[2 + k]) << (8 * k);
  for (int i = 0; i < 16; ++i) out[i * 4 + 3] = uint8_t(pal[(bits >> (3 * i)) & 7]);
}

static std::vector<uint8_t> Le32v(uint32_t v) { return {uint8_t(v), uint8_t(v >> 8), uint8_t(v >> 16), uint8_t(v >> 24)}; }

// A DDS file: legacy FourCC (or 0 for RGBA8 masks) with `levels` levels of the given payload.
static std::vector<uint8_t> MakeDds(uint32_t w, uint32_t h, const char* fourcc, uint32_t levels,
                                    const std::vector<uint8_t>& payload, bool bgra = false) {
  std::vector<uint8_t> d(128, 0);
  std::memcpy(d.data(), "DDS ", 4);
  auto put = [&](size_t at, uint32_t v) { auto b = Le32v(v); std::memcpy(d.data() + at, b.data(), 4); };
  put(4, 124);
  put(8, 0x1007 | (levels > 1 ? 0x20000 : 0));
  put(12, h);
  put(16, w);
  put(28, levels);
  put(76, 32);
  if (fourcc) {
    put(80, 0x4);
    std::memcpy(d.data() + 84, fourcc, 4);
  } else {
    put(80, 0x41);
    put(88, 32);
    put(92, bgra ? 0xFF0000u : 0xFFu);
    put(96, 0xFF00u);
    put(100, bgra ? 0xFFu : 0xFF0000u);
    put(104, 0xFF000000u);
  }
  put(108, 0x1000);
  d.insert(d.end(), payload.begin(), payload.end());
  return d;
}

// ---- PNG writer (stored deflate) for the PNG path ----
static uint32_t Crc(const uint8_t* p, size_t n, uint32_t c = 0xFFFFFFFFu) {
  for (size_t i = 0; i < n; ++i) {
    c ^= p[i];
    for (int k = 0; k < 8; ++k) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1)));
  }
  return c;
}
static void Chunk(std::vector<uint8_t>& out, const char* type, const std::vector<uint8_t>& body) {
  uint32_t n = uint32_t(body.size());
  uint8_t len[4] = {uint8_t(n >> 24), uint8_t(n >> 16), uint8_t(n >> 8), uint8_t(n)};
  out.insert(out.end(), len, len + 4);
  std::vector<uint8_t> tb(type, type + 4);
  tb.insert(tb.end(), body.begin(), body.end());
  out.insert(out.end(), tb.begin(), tb.end());
  uint32_t c = Crc(tb.data(), tb.size()) ^ 0xFFFFFFFFu;
  uint8_t cb[4] = {uint8_t(c >> 24), uint8_t(c >> 16), uint8_t(c >> 8), uint8_t(c)};
  out.insert(out.end(), cb, cb + 4);
}
static std::vector<uint8_t> MakePng(uint32_t w, uint32_t h, const std::vector<uint8_t>& rgba) {
  std::vector<uint8_t> raw;
  for (uint32_t y = 0; y < h; ++y) {
    raw.push_back(0);
    raw.insert(raw.end(), rgba.begin() + size_t(y) * w * 4, rgba.begin() + size_t(y + 1) * w * 4);
  }
  std::vector<uint8_t> z = {0x78, 0x01};
  uint32_t a = 1, b = 0;
  for (uint8_t v : raw) a = (a + v) % 65521, b = (b + a) % 65521;
  for (size_t i = 0; i < raw.size();) {
    size_t n = std::min<size_t>(65535, raw.size() - i);
    z.push_back(i + n == raw.size() ? 1 : 0);
    z.push_back(uint8_t(n));
    z.push_back(uint8_t(n >> 8));
    z.push_back(uint8_t(~n));
    z.push_back(uint8_t(~n >> 8));
    z.insert(z.end(), raw.begin() + i, raw.begin() + i + n);
    i += n;
  }
  uint32_t ad = b << 16 | a;
  z.push_back(uint8_t(ad >> 24)); z.push_back(uint8_t(ad >> 16)); z.push_back(uint8_t(ad >> 8)); z.push_back(uint8_t(ad));
  std::vector<uint8_t> png = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1A, '\n'};
  std::vector<uint8_t> ihdr = {uint8_t(w >> 24), uint8_t(w >> 16), uint8_t(w >> 8), uint8_t(w),
                               uint8_t(h >> 24), uint8_t(h >> 16), uint8_t(h >> 8), uint8_t(h), 8, 6, 0, 0, 0};
  Chunk(png, "IHDR", ihdr);
  Chunk(png, "IDAT", z);
  Chunk(png, "IEND", {});
  return png;
}

static std::string TempFile(const char* name, const std::vector<uint8_t>& data) {
  std::filesystem::path p = std::filesystem::temp_directory_path() / name;
  std::ofstream(p, std::ios::binary).write(reinterpret_cast<const char*>(data.data()), std::streamsize(data.size()));
  auto u8 = std::filesystem::absolute(p).u8string();
  return std::string(u8.begin(), u8.end());
}

// `encode IN.png OUT.bin DXT1|DXT5 [u]` (G6-P203 quality study): the runtime's own preparation of a picture (stb
// decode, storage order, box-filtered chain, BC1 / BC3 encoder) as a DXT1 / DXT5 guest's 2x replacement; writes
// "W H FORMAT LEVELS" then every level's bytes (storage order, bottom row first) and prints the preparation time.
static int Encode(const char* in, const char* out, const char* guest, bool rgba) {
  Entry e;
  e.key.format = std::string(guest) == "DXT1" ? GuestFormat::kDXT1 : GuestFormat::kDXT5;
  std::ifstream f(in, std::ios::binary);
  std::vector<uint8_t> file((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
  if (file.size() < 24) return 2;
  uint32_t w = uint32_t(file[16]) << 24 | uint32_t(file[17]) << 16 | uint32_t(file[18]) << 8 | file[19];
  uint32_t h = uint32_t(file[20]) << 24 | uint32_t(file[21]) << 16 | uint32_t(file[22]) << 8 | file[23];
  e.key.width = w >> 1;
  e.key.height = h >> 1;
  e.scale_log2 = 1;
  e.compress = !rgba;
  e.file_size = file.size();
  auto u8 = std::filesystem::absolute(in).u8string();
  e.path = std::string(u8.begin(), u8.end());
  Image img;
  std::string err;
  auto t0 = std::chrono::steady_clock::now();
  bool ok = PrepareEntry(e, img, err);
  double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
  if (!ok) {
    std::printf("G6P202_ENCODE fail %s\n", err.c_str());
    return 1;
  }
  std::ofstream o(out, std::ios::binary);
  std::string head = std::to_string(img.width) + " " + std::to_string(img.height) + " " +
                     std::to_string(int(img.format)) + " " + std::to_string(img.levels.size()) + "\n";
  o.write(head.data(), std::streamsize(head.size()));
  o.write(reinterpret_cast<const char*>(img.data.data()), std::streamsize(img.data.size()));
  std::printf("G6P202_ENCODE ok %ux%u format=%d levels=%zu prep_ms=%.1f\n", img.width, img.height, int(img.format),
              img.levels.size(), ms);
  return 0;
}

int main(int argc, char** argv) {
  if ((argc == 5 || argc == 6) && std::string(argv[1]) == "encode")
    return Encode(argv[2], argv[3], argv[4], argc == 6 && std::string(argv[5]) == "u");
  // `parse FILE`: the manifest as tools/r3hd_mods.py wrote it, parsed by the runtime's parser (cross-language check).
  if (argc == 3 && std::string(argv[1]) == "parse") {
    std::ifstream in(argv[2], std::ios::binary);
    std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    Manifest m;
    std::string err;
    if (!ParseManifest(text, m, err)) {
      std::printf("G6P202_PARSE fail %s\n", err.c_str());
      return 1;
    }
    std::printf("G6P202_PARSE ok entries=%zu budget_mb=%llu\n", m.entries.size(),
                (unsigned long long)(m.budget_bytes >> 20));
    for (const Entry& e : m.entries)
      std::printf("G6P202_ENTRY %u %u %016llx %u %c x%d %llu %s\n", e.key.width, e.key.height,
                  (unsigned long long)e.key.hash, 1u << e.scale_log2, e.compress ? 'c' : 'u', int(e.xform),
                  (unsigned long long)e.file_size, e.mod_id.c_str());
    return 0;
  }
  // ---- XXH64: the vendored xxHash, cross-checked with tools/r3hd_mods.py xxh64 ----
  CHECK(HashGuestBase("", 0) == 0xEF46DB3751D8E999ull, "xxh64 empty");
  CHECK(HashGuestBase("abc", 3) == 0x44BC2CF5AD770999ull, "xxh64 abc");
  {
    std::vector<uint8_t> v;
    for (int r = 0; r < 5; ++r)
      for (int i = 0; i < 256; ++i) v.push_back(uint8_t(i));
    CHECK(HashGuestBase(v.data(), v.size()) == 0xafc184ad7938a354ull, "xxh64 = python port (1280 bytes)");
  }

  // ---- Manifest ----
  std::string abs = TempFile("g6p202_dummy.png", {1});
  auto line = [&](const char* fmt, const char* w, const char* h, const char* hash, const char* s, const char* mode) {
    return std::string("tex ") + fmt + " " + w + " " + h + " " + hash + " " + s + " " + mode + " 1 my.mod " + abs + "\n";
  };
  {
    Manifest m;
    std::string err;
    std::string ok = "R3HD_TEXTURE_REPLACE 1\nbudget_mb 256\n" +
                     line("DXT5", "512", "512", "0123456789abcdef", "4", "c") +
                     line("DXT1", "256", "64", "fedcba9876543210", "2", "u") + "end 2\n";
    CHECK(ParseManifest(ok, m, err) && m.entries.size() == 2 && m.budget_bytes == (256ull << 20), "manifest ok");
    constexpr uint64_t kMB = 1ull << 20;
    CHECK(LimitBudget(1024 * kMB, 0) == 1024 * kMB && LimitBudget(1024 * kMB, 11000 * kMB) == 1024 * kMB &&
              LimitBudget(1024 * kMB, 4096 * kMB) == 1024 * kMB && LimitBudget(1024 * kMB, 1600 * kMB) == 400 * kMB &&
              LimitBudget(1024 * kMB, 100 * kMB) == 25 * kMB && LimitBudget(256 * kMB, 2000 * kMB) == 256 * kMB,
          "a small card gives larger pictures a quarter of its memory");
    {
      RoomGuard g;  // limit 1024 MB; the process may use 4000 MB, of which other things take 1000 MB
      CHECK(g.Update(1024 * kMB, 4000 * kMB, 1500 * kMB, 500 * kMB) == 1024 * kMB, "room: enough, the limit stays");
      CHECK(g.Update(1024 * kMB, 1400 * kMB, 1500 * kMB, 500 * kMB) == 350 * kMB, "room: less counts at once, an eighth stays free");
      bool held = true;
      for (int i = 0; i < 9; ++i) held &= g.Update(1024 * kMB, 4000 * kMB, 1350 * kMB, 350 * kMB) == 350 * kMB;
      CHECK(held && g.Update(1024 * kMB, 1800 * kMB, 1350 * kMB, 350 * kMB) == 700 * kMB,
            "room: more only after ten answers, and then the least of them");
      for (int i = 0; i < 9; ++i) g.Update(1024 * kMB, 4000 * kMB, 1000 * kMB, 0);
      CHECK(g.Update(1024 * kMB, 1400 * kMB, 1000 * kMB, 0) == 350 * kMB && g.Update(1024 * kMB, 4000 * kMB, 1000 * kMB, 0) == 350 * kMB,
            "room: a bad answer starts the count again");
      CHECK(g.Update(1024 * kMB, 500 * kMB, 900 * kMB, 0) == 0, "room: none when the rest already takes too much");
      RoomGuard u;
      CHECK(u.Update(256 * kMB, 0, 0, 0) == 256 * kMB, "room: a system that does not answer changes nothing");
      CHECK(TestCardBytes(0) == 0, "the test value is not set in a normal run");
    }
    CHECK(m.entries.size() == 2 && m.entries[0].scale_log2 == 2 && m.entries[0].compress &&
              m.entries[1].scale_log2 == 1 && !m.entries[1].compress,
          "manifest fields");
    CHECK(m.shapes.count(ShapeOf(GuestFormat::kDXT5, 512, 512)) && !m.shapes.count(ShapeOf(GuestFormat::kDXT1, 512, 512)),
          "manifest shapes prefilter");
    Key k;
    k.hash = 0x0123456789abcdefull;
    k.width = k.height = 512;
    k.format = GuestFormat::kDXT5;
    CHECK(m.index.count(k) == 1, "manifest index");
    std::string crlf = ok;
    for (size_t p = 0; (p = crlf.find('\n', p)) != std::string::npos; p += 2) crlf.insert(p, "\r");
    CHECK(ParseManifest(crlf, m, err), "manifest CRLF");
    // G6-P203 (D-429): version 2 carries an xform after the mode; version 1 lines mean none.
    std::string v2 = "R3HD_TEXTURE_REPLACE 2\n"
                     "tex DXT5 512 512 0123456789abcdef 4 c none 1 my.mod " + abs + "\n"
                     "tex DXT5 512 512 1123456789abcdef 4 c flipv 1 my.mod " + abs + "\n"
                     "tex DXT1 256 256 2123456789abcdef 2 u beam 1 my.mod " + abs + "\n"
                     "tex DXT1 64 64 3123456789abcdef 2 c lockon 7 my.mod " + abs + "\nend 4\n";
    CHECK(ParseManifest(v2, m, err) && m.entries.size() == 4 && m.entries[0].xform == Xform::kNone &&
              m.entries[1].xform == Xform::kFlipV && m.entries[2].xform == Xform::kBeam &&
              m.entries[3].xform == Xform::kLockon && m.entries[3].file_size == 7 && m.entries[2].scale_log2 == 1 &&
              !m.entries[2].compress && m.entries[3].path == abs,
          ("manifest version 2 xforms " + err).c_str());
    CHECK(ParseManifest(ok, m, err) && m.entries[0].xform == Xform::kNone, "manifest version 1 means xform none");
    struct Bad { std::string text; const char* why; } bad[] = {
        {"R3HD_TEXTURE_REPLACE 3\nend 0\n", "bad_header"},
        {"R3HD_TEXTURE_REPLACE 2\ntex DXT5 512 512 0123456789abcdef 2 c spin 1 my.mod " + abs + "\nend 1\n",
         "bad_xform"},
        {"R3HD_TEXTURE_REPLACE 2\ntex DXT5 512 512 0123456789abcdef 2 c 1 my.mod\nend 1\n", "bad_tex"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("DXT5", "512", "512", "0123456789abcdef", "4", "c"), "no_end"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("DXT5", "512", "512", "0123456789abcdef", "4", "c") + "end 2\n", "bad_end"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("DXT5", "512", "512", "0123456789abcdef", "3", "c") + "end 1\n", "bad_scale"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("BC7", "512", "512", "0123456789abcdef", "2", "c") + "end 1\n", "bad_format"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("DXT5", "512", "512", "0123456789ABCDEF", "2", "c") + "end 1\n", "bad_hash"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("DXT5", "2048", "2048", "0123456789abcdef", "8", "c") + "end 1\n",
         "too_large_scaled"},
        {"R3HD_TEXTURE_REPLACE 1\n" + line("DXT5", "512", "512", "0123456789abcdef", "2", "c") +
             line("DXT5", "512", "512", "0123456789abcdef", "4", "c") + "end 2\n",
         "duplicate"},
        {"R3HD_TEXTURE_REPLACE 1\ntex DXT5 512 512 0123456789abcdef 2 c 1 my.mod relative/x.png\nend 1\n",
         "relative_path"},
        {"R3HD_TEXTURE_REPLACE 1\nbudget_mb 1\nend 0\n", "bad_budget"},
        {"R3HD_TEXTURE_REPLACE 1\nend 0\nend 0\n", "after_end"},
        {"R3HD_TEXTURE_REPLACE 1\nwhat 1\nend 0\n", "unknown_record"},
        {"R3HD_TEXTURE_REPLACE 1\ntex DXT5 512 512 0123456789abcdef 2 c 1 Bad!Id " + abs + "\nend 1\n", "bad_mod_id"},
    };
    for (auto& b : bad) {
      bool r = ParseManifest(b.text, m, err);
      CHECK(!r && err == b.why, (std::string("manifest refuses ") + b.why + " (got " + err + ")").c_str());
      CHECK(m.entries.empty() || !r, "manifest refused entirely");
    }
  }

  // ---- BC1 / BC3 encoders: bounded error, punch-through alpha ----
  {
    std::mt19937 rng(202);
    double worst_bc1 = 0, worst_bc3 = 0;
    int alpha_mismatch = 0;
    for (int trial = 0; trial < 2000; ++trial) {
      uint8_t px[64];
      int base[3] = {int(rng() % 256), int(rng() % 256), int(rng() % 256)};
      for (int i = 0; i < 16; ++i) {
        for (int k = 0; k < 3; ++k) px[i * 4 + k] = uint8_t(std::clamp(base[k] + int(rng() % 41) - 20, 0, 255));
        px[i * 4 + 3] = uint8_t(rng() % 256);
      }
      uint8_t b1[8], b3[16], d1[64], d3[64];
      detail::EncodeColour(px, b1, false);
      DecodeBC1(b1, d1, false);
      detail::EncodeAlpha(px, b3);
      detail::EncodeColour(px, b3 + 8, false);
      DecodeBC3(b3, d3);
      double e1 = 0, e3 = 0;
      for (int i = 0; i < 16; ++i) {
        for (int k = 0; k < 3; ++k) e1 += std::abs(int(px[i * 4 + k]) - int(d1[i * 4 + k]));
        e3 += std::abs(int(px[i * 4 + 3]) - int(d3[i * 4 + 3]));
      }
      worst_bc1 = std::max(worst_bc1, e1 / 48);
      worst_bc3 = std::max(worst_bc3, e3 / 16);
      // punch-through
      uint8_t bp[8], dp[64];
      detail::EncodeColour(px, bp, true);
      DecodeBC1(bp, dp, true);
      for (int i = 0; i < 16; ++i) alpha_mismatch += (px[i * 4 + 3] < 128) != (dp[i * 4 + 3] == 0);
    }
    std::printf("bc1 worst mean abs error %.2f, bc3 alpha worst %.2f\n", worst_bc1, worst_bc3);
    CHECK(worst_bc1 < 12.0, "BC1 colour error bounded on noisy blocks");
    CHECK(worst_bc3 < 20.0, "BC3 alpha error bounded on random alpha");
    CHECK(alpha_mismatch == 0, "BC1 punch-through keeps on/off transparency");
    uint8_t flat[64];
    for (int i = 0; i < 16; ++i) flat[i * 4] = 10, flat[i * 4 + 1] = 200, flat[i * 4 + 2] = 30, flat[i * 4 + 3] = 255;
    uint8_t fb[8], fd[64];
    detail::EncodeColour(flat, fb, false);
    DecodeBC1(fb, fd, false);
    int fe = 0;
    for (int i = 0; i < 16; ++i)
      for (int k = 0; k < 3; ++k) fe = std::max(fe, std::abs(int(fd[i * 4 + k]) - int(flat[i * 4 + k])));
    CHECK(fe <= 4, "BC1 flat block within 565 quantization");
  }

  // ---- Block flips: decode(flip(block)) == vertical mirror of decode(block), and involution ----
  {
    std::mt19937 rng(7);
    int bad1 = 0, bad3 = 0, bad2 = 0, invol = 0, partial = 0;
    for (int t = 0; t < 500; ++t) {
      uint8_t b[16];
      for (auto& x : b) x = uint8_t(rng());
      // BC1
      uint8_t f[16];
      std::memcpy(f, b, 16);
      detail::FlipBlock(HostFormat::kBC1, f, 4);
      uint8_t d0[64], d1[64];
      DecodeBC1(b, d0, true);
      DecodeBC1(f, d1, true);
      for (int y = 0; y < 4; ++y) bad1 += std::memcmp(d0 + y * 16, d1 + (3 - y) * 16, 16) != 0;
      detail::FlipBlock(HostFormat::kBC1, f, 4);
      invol += std::memcmp(f, b, 8) != 0;
      // BC3
      std::memcpy(f, b, 16);
      detail::FlipBlock(HostFormat::kBC3, f, 4);
      DecodeBC3(b, d0);
      DecodeBC3(f, d1);
      for (int y = 0; y < 4; ++y) bad3 += std::memcmp(d0 + y * 16, d1 + (3 - y) * 16, 16) != 0;
      detail::FlipBlock(HostFormat::kBC3, f, 4);
      invol += std::memcmp(f, b, 16) != 0;
      // BC2 alpha rows
      std::memcpy(f, b, 16);
      detail::FlipBlock(HostFormat::kBC2, f, 4);
      for (int y = 0; y < 4; ++y) bad2 += std::memcmp(b + y * 2, f + (3 - y) * 2, 2) != 0;
      // a level two texels high: rows 0..1 swap, rows 2..3 untouched
      std::memcpy(f, b, 16);
      detail::FlipBlock(HostFormat::kBC1, f, 2);
      partial += !(f[4] == b[5] && f[5] == b[4] && f[6] == b[6] && f[7] == b[7]);
    }
    CHECK(bad1 == 0, "BC1 flip mirrors decoded rows");
    CHECK(bad3 == 0, "BC3 flip mirrors decoded rows (alpha and colour)");
    CHECK(bad2 == 0, "BC2 flip mirrors alpha rows");
    CHECK(invol == 0, "flip is its own inverse");
    CHECK(partial == 0, "partial-height block flips only its valid rows");
  }

  // ---- DDS preparation (BC1 with a chain, RGBA8 / BGRA8, refusals) ----
  {
    Entry e;
    e.key.format = GuestFormat::kDXT1;
    e.key.width = 8;
    e.key.height = 8;
    e.scale_log2 = 1;  // 16 x 16
    // BC1 16x16: levels 16 (4x4 blocks), 8 (2x2), 4 (1), 2 (1), 1 (1)
    std::vector<uint8_t> payload;
    uint32_t sizes[] = {16 * 8, 4 * 8, 8, 8, 8};
    for (uint32_t l = 0; l < 5; ++l)
      for (uint32_t i = 0; i < sizes[l]; ++i) payload.push_back(uint8_t(l * 50 + i));
    auto dds = MakeDds(16, 16, "DXT1", 5, payload);
    e.path = TempFile("g6p202_bc1.dds", dds);
    e.file_size = dds.size();
    Image img;
    std::string err;
    CHECK(PrepareEntry(e, img, err) && img.format == HostFormat::kBC1 && img.levels.size() == 5,
          ("DDS BC1 with chain prepared " + err).c_str());
    if (img.levels.size() == 5) {
      // base: block row 0 of the result = block row 3 of the file, each block flipped
      uint8_t want[8];
      std::memcpy(want, payload.data() + 3 * 32, 8);
      detail::FlipBlock(HostFormat::kBC1, want, 4);
      CHECK(std::memcmp(img.data.data(), want, 8) == 0, "DDS BC1 base mirrored exactly");
      CHECK(img.levels[4].height == 1 && img.levels[3].height == 2, "DDS chain sizes");
    }
    e.file_size = dds.size() + 1;
    CHECK(!PrepareEntry(e, img, err) && err == "file_size_changed", "DDS file size must match the manifest");
    auto wrong = MakeDds(32, 32, "DXT1", 1, std::vector<uint8_t>(512, 0));
    e.path = TempFile("g6p202_wrong.dds", wrong);
    e.file_size = wrong.size();
    CHECK(!PrepareEntry(e, img, err) && err == "dds_size", "DDS of another size refused");
    // RGBA8 / BGRA8
    std::vector<uint8_t> px(16 * 16 * 4);
    for (size_t i = 0; i < px.size(); i += 4) px[i] = 1, px[i + 1] = 2, px[i + 2] = 3, px[i + 3] = uint8_t(i / 64);
    auto bgra = MakeDds(16, 16, nullptr, 1, px, true);
    e.path = TempFile("g6p202_bgra.dds", bgra);
    e.file_size = bgra.size();
    CHECK(PrepareEntry(e, img, err) && img.format == HostFormat::kRGBA8 && img.data[0] == 3 && img.data[2] == 1 &&
              img.data[3] == 15,
          "DDS BGRA8 swapped to RGBA and mirrored");
    // G6-P203: flipv keeps the DDS rows as authored; a colour xform needs RGBA8, and on RGBA8 it is applied.
    e.xform = Xform::kFlipV;
    CHECK(PrepareEntry(e, img, err) && img.data[0] == 3 && img.data[3] == 0, "DDS flipv keeps the authored rows");
    e.xform = Xform::kBeam;
    CHECK(PrepareEntry(e, img, err) && img.data[0] == 2 && img.data[1] == 1 && img.data[2] == 3,
          "DDS RGBA8 beam rotation (R, G, B) <- (G, B, R)");
    e.xform = Xform::kNone;
    e.path = TempFile("g6p202_bc1.dds", dds);
    e.file_size = dds.size();
    e.xform = Xform::kFlipV;
    CHECK(PrepareEntry(e, img, err) && std::memcmp(img.data.data(), payload.data(), 8) == 0,
          "DDS BC1 flipv copies blocks as stored");
    e.xform = Xform::kLockon;
    CHECK(!PrepareEntry(e, img, err) && err == "xform_dds", "colour xform on a block-compressed DDS refused");
    e.xform = Xform::kNone;
    e.path = TempFile("g6p202_missing_never_written.dds", {});
    std::filesystem::remove(PathFromUtf8(e.path));
    CHECK(!PrepareEntry(e, img, err) && err == "missing", "missing picture refused");
  }

  // ---- PNG preparation: upright -> bottom row first, chain, BC compression and RGBA mode ----
  {
    const uint32_t w = 32, h = 16;
    std::vector<uint8_t> px(size_t(w) * h * 4);
    for (uint32_t y = 0; y < h; ++y)
      for (uint32_t x = 0; x < w; ++x) {
        uint8_t* p = px.data() + (size_t(y) * w + x) * 4;
        p[0] = uint8_t(y * 16);  // red encodes the upright row
        p[1] = uint8_t(x * 8);
        p[2] = 77;
        p[3] = 255;
      }
    auto png = MakePng(w, h, px);
    Entry e;
    e.key.format = GuestFormat::kDXT5;
    e.key.width = 8;
    e.key.height = 4;
    e.scale_log2 = 2;
    e.path = TempFile("g6p202.png", png);
    e.file_size = png.size();
    e.compress = false;
    Image img;
    std::string err;
    CHECK(PrepareEntry(e, img, err) && img.format == HostFormat::kRGBA8 && img.width == 32 && img.height == 16,
          ("PNG RGBA8 prepared " + err).c_str());
    CHECK(img.levels.size() == FullChain(32, 16) && img.levels.size() == 6, "PNG full chain");
    if (!img.data.empty()) {
      CHECK(img.data[0] == uint8_t(15 * 16), "PNG first stored row is the picture's bottom row");
      const Level& l1 = img.levels[1];  // 16 x 8, first row averages upright rows 15 and 14
      CHECK(img.data[l1.offset] == uint8_t((240 + 224 + 240 + 224 + 2) / 4), "PNG mip 1 box filter");
    }
    e.xform = Xform::kFlipV;
    CHECK(PrepareEntry(e, img, err) && img.data[0] == 0 && img.data[(size_t(h) - 1) * w * 4] == uint8_t(15 * 16),
          "PNG flipv keeps the authored row order");
    e.xform = Xform::kBeam;  // row 15 bottom: (240, 0, 77) -> (0, 77, 240)
    CHECK(PrepareEntry(e, img, err) && img.data[0] == 0 && img.data[1] == 77 && img.data[2] == 240 &&
              img.data[3] == 255,
          "PNG beam rotation (R, G, B) <- (G, B, R)");
    e.xform = Xform::kLockon;  // I = 240 -> (17, 173, 255 clamped)
    CHECK(PrepareEntry(e, img, err) && img.data[0] == 17 && img.data[1] == 173 && img.data[2] == 255 &&
              img.data[3] == 255,
          "PNG lock-on ramp (0.070 I, 0.720 I, 1.520 I)");
    e.xform = Xform::kNone;
    e.compress = true;
    CHECK(PrepareEntry(e, img, err) && img.format == HostFormat::kBC3 && img.levels[0].row_bytes == 8 * 16,
          "PNG compressed to BC3 for a DXT5 guest");
    e.key.format = GuestFormat::kDXT1;
    CHECK(PrepareEntry(e, img, err) && img.format == HostFormat::kBC1, "PNG compressed to BC1 for a DXT1 guest");
    e.scale_log2 = 1;
    CHECK(!PrepareEntry(e, img, err) && err == "png_size", "PNG of another size refused");
    std::vector<uint8_t> broken = png;
    broken.resize(60);
    e.scale_log2 = 2;
    e.path = TempFile("g6p202_broken.png", broken);
    e.file_size = broken.size();
    CHECK(!PrepareEntry(e, img, err) && err == "png_decode", "truncated PNG refused");
  }

  // ---- Sampler window ----
  CHECK(ShiftedMinLevel(0, 2) == 0 && ShiftedMinLevel(1, 2) == 3, "LOD min shift");
  CHECK(ViewLevels(10, 2, 12) == 12 && ViewLevels(1, 2, 12) == 3 && ViewLevels(10, 3, 5) == 5, "view levels");

  std::printf("G6P202_TEXTURE_REPLACE_TEST %s pass=%d fail=%d\n", g_fail ? "FAIL" : "PASS", g_pass, g_fail);
  return g_fail ? 1 : 0;
}
