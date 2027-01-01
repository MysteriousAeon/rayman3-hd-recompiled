// Hooks in the title's Direct3D code for the native renderer.
//
// The title fills its own D3D device structure and then calls one of a few draw functions. Every hook here wraps one of
// these functions as a whole (REX_HOOK_RAW), reads what the renderer needs from the device structure and from guest
// memory, and hands one complete frame to the renderer at Present. The translated code itself is not changed, so its
// pinned digest stays the same. Without the native renderer every hook only calls the original function.
//
// Offsets in the device structure and the function addresses were found in this executable (5841123F).

#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <map>
#include <tuple>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <mutex>
#include <atomic>
#include <memory>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include <rex/r3hd_live.h>

#include "app_bridge.h"
#include "guest_access.h"
#include "health_bar.h"
#include "level_geometry.h"
#include "platform.h"
#include "renderer.h"
#include "scene_skip.h"
#include "texture_decode.h"
#include "texture_replacement.h"
#include "title_shaders.h"
#if defined(__PS4__)
#include "ps4_album.h"
#include <rex/input/ps4/r3hd_ps4_photo.h>
#endif

// --- Capture of one frame (R3HD_NATIVE_DEBUG=1, then F9) ---------------------------------------------
// Writes the next frame to r3capture/frame_N/. The files contain data of the game: keep them private.
//   plume.bmp          the picture of the renderer
//   draws.txt          every draw call with its arguments
//   draw_NNNN.dev      the whole D3D device structure (16 KB) at the time of the draw
//   obj_XXXXXXXX.hdr   headers of the objects in use (buffers, declarations, shaders, textures), 256 bytes
//   obj_XXXXXXXX_YYYYYYYY.data  contents of a buffer at guest address YYYYYYYY
//   tex_*.rgba         decoded textures of samplers 0-3

namespace platform = r3plume::platform;

namespace {
constexpr unsigned kDevSize = 16384;
constexpr unsigned kOffVS = 13072, kOffPS = 13068, kOffDecl = 12240, kOffIB = 12812;
constexpr unsigned kLevelName = 0x82C06221;  // kLevelNameAddr in tools/m2_host/r3hd_native120.h
constexpr unsigned kOffStream = 12836, kOffTex = 12920;

bool g_capturing = false;
bool g_keyDown = false;
int g_shot = 0;
int g_draw = 0;
std::filesystem::path g_dir;
FILE* g_index = nullptr;
std::set<unsigned> g_dumped;
std::filesystem::path g_liveDir;  // after a capture: where ResolveDraw writes live_*.data

const unsigned char* Ptr(unsigned addr, size_t n);

bool Read(unsigned addr, void* out, size_t n) {
  const unsigned char* p = Ptr(addr, n);
  if (p) std::memcpy(out, p, n);
  return p != nullptr;
}

// Direct pointer to guest memory, without a copy (this is the hot path). Checks every 4 KB page of the range; nullptr
// if one of them cannot be read.
const unsigned char* Ptr(unsigned addr, size_t n) {
  if (!r3host::Ready() || !addr || !n || n > 0x10000000u || addr + unsigned(n - 1) < addr) return nullptr;
  const unsigned char* p = r3host::Translate(addr);
  if (!p) return nullptr;
  const unsigned end = addr + unsigned(n - 1);
  for (unsigned a = (addr & ~0xFFFu) + 0x1000u; a <= end && a > addr; a += 0x1000u) {
    const unsigned char* q = r3host::Translate(a);
    if (q != p + (a - addr)) return nullptr;
  }
  if (r3host::Translate(end) != p + (n - 1)) return nullptr;
  return p;
}

// Copy with a byte swap in every dword (big-endian guest to little-endian host).
void SwapCopy(void* dst, const void* src, size_t bytes) {
  auto* d = static_cast<unsigned char*>(dst);
  auto* s = static_cast<const unsigned char*>(src);
  for (size_t i = 0; i + 4 <= bytes; i += 4) {
    uint32_t v;
    std::memcpy(&v, s + i, 4);
    v = __builtin_bswap32(v);
    std::memcpy(d + i, &v, 4);
  }
}

uint32_t g_memoFrame = 1;  // frame number for caches that are valid until the end of the frame

// The title's D3D device structure: its address never changes, so the pages are checked once.
const unsigned char* DevPtr(unsigned dev) {
  static unsigned lastDev = 0;
  static const unsigned char* lastPtr = nullptr;
  if (dev != lastDev || !lastPtr) {
    lastPtr = Ptr(dev, kDevSize);
    lastDev = dev;
  }
  return lastPtr;
}

unsigned Be32(const unsigned char* p) {
  return (unsigned(p[0]) << 24) | (unsigned(p[1]) << 16) | (unsigned(p[2]) << 8) | p[3];
}

void Save(const std::filesystem::path& p, const void* d, size_t n) {
  if (FILE* f = platform::Open(p, "wb")) {
    std::fwrite(d, 1, n, f);
    std::fclose(f);
  }
}

// Header of an object and, for buffers, the data at the address in +24 with the size in +28.
void DumpObject(unsigned obj, bool with_data) {
  if (!obj || !g_dumped.insert(obj).second) return;
  unsigned char hdr[256] = {};
  // An object at the end of the title's heap: up to the end of its page.
  if (!Read(obj, hdr, sizeof(hdr)) && !Read(obj, hdr, std::min<size_t>(sizeof(hdr), 0x1000u - (obj & 0xFFFu)))) return;
  char name[64];
  std::snprintf(name, sizeof(name), "obj_%08X.hdr", obj);
  Save(g_dir / name, hdr, sizeof(hdr));
  if (!with_data) return;
  unsigned type = Be32(hdr) & 0xFu;  // 1 = vertex buffer, 2 = index buffer
  unsigned base = Be32(hdr + 24) & ~3u, size = Be32(hdr + 28);
  // A vertex buffer keeps its Xenos fetch constant in +24/+28: address | type, and endian:2, size:24 in dwords.
  if (type == 1) size = ((size >> 2) & 0xFFFFFFu) * 4;
  if (!base || !size || size > (8u << 20)) return;
  std::vector<unsigned char> buf(size);
  const unsigned tries[] = {base, base | 0xA0000000u, (base & 0x1FFFFFFFu) | 0xA0000000u,
                            (base & 0x1FFFFFFFu) | 0xC0000000u, (base & 0x1FFFFFFFu) | 0xE0000000u};
  for (unsigned a : tries) {
    if (Read(a, buf.data(), size)) {
      std::snprintf(name, sizeof(name), "obj_%08X_%08X.data", obj, a);
      Save(g_dir / name, buf.data(), size);
      return;
    }
  }
}

void CaptureDraw(PPCContext& c, const char* kind) {
  if (!g_capturing) return;
  unsigned dev = c.r3.u32;
  std::vector<unsigned char> d(kDevSize);
  if (!Read(dev, d.data(), kDevSize)) return;
  char name[64];
  std::snprintf(name, sizeof(name), "draw_%04d.dev", g_draw);
  Save(g_dir / name, d.data(), kDevSize);
  unsigned vs = Be32(&d[kOffVS]), ps = Be32(&d[kOffPS]), decl = Be32(&d[kOffDecl]);
  unsigned ib = Be32(&d[kOffIB]), vb0 = Be32(&d[kOffStream]);
  std::fprintf(g_index,
               "%04d %s r4=%08X r5=%08X r6=%08X r7=%08X r8=%08X r9=%08X r10=%08X vs=%08X ps=%08X "
               "decl=%08X ib=%08X vb0=%08X stride0=%u tex=",
               g_draw, kind, c.r4.u32, c.r5.u32, c.r6.u32, c.r7.u32, c.r8.u32, c.r9.u32, c.r10.u32,
               vs, ps, decl, ib, vb0, d[12904]);
  for (int s = 0; s < 8; ++s) {
    unsigned t = Be32(&d[kOffTex + 4 * s]);
    std::fprintf(g_index, "%s%08X", s ? "," : "", t);
    DumpObject(t, false);
  }
  std::fprintf(g_index, "\n");
  // Decoded textures of samplers 0-3 (RGBA8, the size is in the name).
  for (int s = 0; s < 4; ++s)
  if (unsigned t0 = Be32(&d[kOffTex + 4 * s]); t0 && g_dumped.insert(t0 ^ 0x80000000u).second) {
    unsigned char th[0x1C + 24];
    if (Read(t0, th, sizeof(th))) {
      uint32_t fetch[6];
      for (int i = 0; i < 6; ++i) fetch[i] = Be32(th + 0x1C + 4 * i);
      r3plume::XenosTextureInfo ti = r3plume::ParseTextureFetch(fetch);
      std::vector<uint8_t> rgba;
      auto rd = [](uint32_t a, void* dd, size_t n) { return Read(a, dd, n); };
      std::vector<uint8_t> raw;
      if (r3plume::ReadTexture(ti, rd, raw)) {
        r3plume::DecodeTexture(ti, raw, rgba);
        std::snprintf(name, sizeof(name), "tex_%08X_%ux%u_f%u.rgba", t0, ti.width, ti.height, ti.format);
        Save(g_dir / name, rgba.data(), rgba.size());
      }
    }
  }
  DumpObject(vs, false);
  DumpObject(ps, false);
  DumpObject(decl, false);
  DumpObject(ib, true);
  for (int s = 0; s < 4; ++s) DumpObject(Be32(&d[kOffStream + 4 * s]), true);
  // DrawPrimitiveUP: the vertices are in guest memory at r6 (count r5, stride r7).
  if (std::strcmp(kind, "DrawPrimitiveUP") == 0 && c.r6.u32 && c.r7.u32 < 256) {
    unsigned n = (c.r5.u32 + 2) * c.r7.u32;
    if (n && n < (1u << 20)) {
      std::vector<unsigned char> v(n);
      if (Read(c.r6.u32, v.data(), n)) {
        std::snprintf(name, sizeof(name), "draw_%04d_up.data", g_draw);
        Save(g_dir / name, v.data(), n);
      }
    }
  }
  ++g_draw;
}

void CaptureOnPresent() {
  if (!r3port::DebugMode()) return;
  if (g_capturing) {
    g_capturing = false;
    g_liveDir = g_dir;
    std::fclose(g_index);
    g_index = nullptr;
    REXLOG_INFO("R3PLUME capture: {} draws written to {}", g_draw, g_dir.string());
  }
  bool down = platform::KeyHeld(0x78);  // F9
  if (down && !g_keyDown) {
    g_dir = std::filesystem::path("r3capture") / ("frame_" + std::to_string(++g_shot));
    std::filesystem::create_directories(g_dir);
    g_index = platform::Open(g_dir / "draws.txt", "w");
    if (g_index) {
      g_capturing = true;
      g_draw = 0;
      g_dumped.clear();
      r3plume::RequestScreenshot(g_dir / "plume.bmp");  // the picture of the same frame
      REXLOG_INFO("R3PLUME capture started: {}", g_dir.string());
    }
  }
  g_keyDown = down;
}
}  // namespace

// --- Collecting a frame -------------------------------------------------------------------------------
// For every draw call the renderer gets raw data; the GPU does the rest with the title's own shaders, converted from
// the user's files to shader model 6 (port_game_shaders.py):
//   * vertices of every stream in the declaration, dwords swapped; r3_fetch.hlsli reads the formats,
//   * indices, widened from 16 to 32 bits and relative to the first vertex used,
//   * constants c0-c255 of the vertex shader (device + 1920) and of the pixel shader (device + 6016).
// Shader objects (vertex: device + 13072, pixel: device + 13068) are recognized by their microcode; its address is at
// +0x20 (vertex) or +0x18 (pixel) of the object. Textures are decoded once from their fetch constant (object + 0x1C).
// Stream n: buffer object at 12836 + 4n, stride in dwords in the byte 12904 + n, fetch constant (physical address with
// the offset of SetStreamSource) at 1912 - 8n.
namespace {
constexpr size_t kMaxVertWords = r3plume::kDynamicVertBytes / 4;  // dynamic vertices of one frame (16 MB)

struct DeclEl {
  unsigned stream, offset, fmt, slot;
};
struct DeclInfo {
  bool ok = false;
  std::vector<DeclEl> els;  // only elements with a supported format and semantic
  unsigned streams = 0;  // mask of the streams in use
  std::vector<unsigned char> raw;  // raw bytes of the declaration, to notice that its address was reused
};
std::unordered_map<unsigned, DeclInfo> g_declCache;
std::unordered_set<uint64_t> g_texSent;
std::unordered_set<unsigned> g_badTypes;
// (pixel?, object) -> (signature, shader). The signature covers the microcode address and the start of the microcode:
// on a level change the title frees its objects and creates new ones at the same addresses.
std::unordered_map<uint64_t, std::pair<uint64_t, r3plume::ShaderId>> g_shaders;
r3plume::Frame g_frame;
// Counters and times for the performance log.
struct PerfAcc {
  double drawSec = 0, presentSec = 0, resolveSec = 0;
  uint64_t softDraws = 0;  // soft particle draws (C_NOOV_SOFT.psh)
  uint64_t draws = 0, vertBytes = 0, reusedBytes = 0, psReused = 0, psTotal = 0, hashedBytes = 0, staticUpBytes = 0;
} g_perf;

// --- Draws the renderer cannot reproduce ---------------------------------------------------------------
// Every draw that is dropped, or drawn with a substitute shader or a white texture, is reported here with its reason. A
// new kind (reason + shaders + detail) gives one log line at once; every 10 s there is a summary per frame. Intended
// ones are passes the renderer replaces with its own (the title's MLAA, screen copies).
enum class Miss : uint8_t {
  Primitive, Count, Limit, NoTarget, SkippedVs, Declaration, IndexBuffer, VertexBuffer, NoPosition,
  NoStream, SubstituteVs, SubstitutePs, Texture, PrimUP, IndexedUP, IndexRange, VertexRange,
  Overflow, kN
};
struct MissInfo {
  const char* name;
  bool intended;
};
constexpr MissInfo kMissInfo[] = {
    {"unsupported primitive type", false},
    {"number of vertices or indices out of range", false},
    {"too many draws in one frame", false},
    {"draw to an unknown target (no scene depth buffer)", false},
    {"pass replaced by the renderer (MLAA, copies)", true},
    {"unreadable vertex declaration", false},
    {"index buffer unreadable or too short", false},
    {"vertex buffer offset outside the buffer", false},
    {"no position stream", false},
    {"another stream is missing (default attributes)", false},
    {"vertex shader unknown or not converted (substitute used)", false},
    {"pixel shader unknown or not converted (substitute used)", false},
    {"texture cannot be decoded (white)", false},
    {"DrawPrimitiveUP that is not a movie", false},
    {"DrawIndexedPrimitiveUP: unreadable data", false},
    {"indices unreadable at Present", false},
    {"vertices outside the buffer at Present", false},
    {"vertex buffer of the frame is full", false},
};
static_assert(sizeof(kMissInfo) / sizeof(kMissInfo[0]) == size_t(Miss::kN));

struct MissKind {
  uint64_t total = 0, window = 0;
  std::string text;
};
struct MissState {
  std::map<std::tuple<int, int, int, uint32_t>, MissKind> kinds;  // (reason, vertex shader, pixel shader, detail)
  uint64_t window[size_t(Miss::kN)] = {};
  uint64_t frame = 0;
} g_missed;

std::string Text(const char* f, ...) {
  char buf[256];
  va_list a;
  va_start(a, f);
  std::vsnprintf(buf, sizeof(buf), f, a);
  va_end(a);
  return buf;
}

float AsFloat(uint32_t v) {
  float f;
  std::memcpy(&f, &v, 4);
  return f;
}

const char* MissShader(bool pixel, int idx) { return idx < 0 ? "-" : r3plume::ShaderName(pixel, idx); }

// vs / ps: shader indices (0 = not recognized, -1 = does not apply). detail is part of the key of the kind. text() is
// called only when a kind appears for the first time.
template <class F>
void ReportMiss(Miss r, int vs, int ps, uint32_t detail, F&& text) {
  auto [it, added] = g_missed.kinds.try_emplace({int(r), vs, ps, detail});
  ++it->second.total;
  ++it->second.window;
  ++g_missed.window[size_t(r)];
  if (added) {
    it->second.text = text();
    REXLOG_WARN("R3PLUME missed, new (frame {}): {}{} | VS {} | PS {} | {}", g_missed.frame, kMissInfo[size_t(r)].name,
                kMissInfo[size_t(r)].intended ? " [intended]" : "", MissShader(false, vs), MissShader(true, ps),
                it->second.text);
  }
}

// At Present: counts frames and logs every 10 s what was missed, per frame.
void MissedOnPresent() {
  static auto last = std::chrono::steady_clock::now();
  static uint64_t frames = 0;
  ++g_missed.frame;
  ++frames;
  const auto now = std::chrono::steady_clock::now();
  if (std::chrono::duration<double>(now - last).count() < 10.0) return;
  last = now;
  std::string sum;
  for (size_t r = 0; r < size_t(Miss::kN); ++r)
    if (g_missed.window[r] && !kMissInfo[r].intended)
      sum += Text("%s%s %.1f/frame", sum.empty() ? "" : "; ", kMissInfo[r].name, double(g_missed.window[r]) / frames);
  if (!sum.empty()) {
    REXLOG_WARN("R3PLUME missed in the last 10 s (up to frame {}): {}", g_missed.frame, sum);
    for (auto& [k, v] : g_missed.kinds)
      if (v.window && !kMissInfo[std::get<0>(k)].intended)
        REXLOG_WARN("R3PLUME missed   {:.1f}/frame: {} | VS {} | PS {} | {}", double(v.window) / frames,
                    kMissInfo[std::get<0>(k)].name, MissShader(false, std::get<1>(k)), MissShader(true, std::get<2>(k)),
                    v.text);
  }
  for (auto& [k, v] : g_missed.kinds) v.window = 0;
  for (auto& o : g_missed.window) o = 0;
  frames = 0;
}
// Shaders of the current draw, for reports from TextureFor.
int g_missVs = -1, g_missPs = -1;

// Pixel shader constants: consecutive draws often have the same ones and then share one block (b1).
unsigned char g_lastPs[r3plume::kPsConstBytes];
uint32_t g_lastPsOff = 0xFFFFFFFFu;

uint32_t PixelConsts(const unsigned char* d) {
  ++g_perf.psTotal;
  const unsigned char* src = d + 6016;
  if (g_lastPsOff != 0xFFFFFFFFu && std::memcmp(g_lastPs, src, r3plume::kPsConstBytes) == 0) {
    ++g_perf.psReused;
    return g_lastPsOff;
  }
  const uint32_t off = uint32_t(g_frame.consts.size());
  g_frame.consts.resize(off + r3plume::kPsConstBytes);
  SwapCopy(g_frame.consts.data() + off, src, r3plume::kPsConstBytes);
  std::memcpy(g_lastPs, src, r3plume::kPsConstBytes);
  return g_lastPsOff = off;
}

// Vertex ranges already copied in this frame: (address of vertex 0, stride) -> segments. Everything is read at Present,
// so within one frame the same range always has the same contents and draws from one buffer share a copy.
struct VertSeg {
  unsigned first, last;
  uint32_t byteOff;
};

// Assembly of one frame at Present: indices and vertices from guest memory.
struct ResolveCtx {
  r3plume::Frame frame;
  std::unordered_map<uint64_t, std::vector<VertSeg>> segs;
  uint64_t vertBytes = 0, reusedBytes = 0;
  uint64_t hashedBytes = 0, staticUpBytes = 0;  // static arena: checked by hash / uploaded because new or changed
};

struct ShaderMemo {
  uint64_t key = 0;
  uint32_t frame = 0;
  const unsigned char *head = nullptr, *code = nullptr;
  unsigned char raw[68] = {};
  r3plume::ShaderId id;
};
ShaderMemo g_shaderMemo[256];

// Recognizes a shader object by its microcode (once per object); 0 = use the substitute.
r3plume::ShaderId ShaderFor(bool pixel, unsigned obj) {
  if (!obj) return {};
  const uint64_t key = (uint64_t(pixel) << 32) | obj;
  // Fast path: the same comparison through the pointers found earlier in this frame.
  ShaderMemo& memo = g_shaderMemo[((obj >> 4) ^ (pixel ? 0x55u : 0u)) & 255];
  if (memo.key == key && memo.frame == g_memoFrame && std::memcmp(memo.head, memo.raw, 4) == 0 &&
      std::memcmp(memo.code, memo.raw + 4, 64) == 0)
    return memo.id;
  const unsigned char *memoHead = nullptr, *memoCode = nullptr;
  uint64_t sig = 0;
  if (const unsigned char* hp = Ptr(obj, 0x30)) {
    // Not the rest of the header: the reference count and similar fields change all the time.
    unsigned char buf[4 + 64] = {};
    const unsigned ucAddr = Be32(hp + (pixel ? 0x18 : 0x20));
    std::memcpy(buf, hp + (pixel ? 0x18 : 0x20), 4);
    if (const unsigned char* up = Ptr(ucAddr, 64)) {
      std::memcpy(buf + 4, up, 64);
      memoHead = hp + (pixel ? 0x18 : 0x20);
      memoCode = up;
    }
    sig = r3host::Hash(buf, sizeof(buf));
  }
  if (auto it = g_shaders.find(key); it != g_shaders.end() && it->second.first == sig) {
    if (memoCode) {
      memo = {key, g_memoFrame, memoHead, memoCode, {}, it->second.second};
      std::memcpy(memo.raw, memoHead, 4);
      std::memcpy(memo.raw + 4, memoCode, 64);
    }
    return it->second.second;
  }
  r3plume::ShaderId id;
  unsigned char h[0x30];
  static std::vector<unsigned char> uc(2048);
  bool read = false;
  if (Read(obj, h, sizeof(h))) {
    const unsigned addr = Be32(h + (pixel ? 0x18 : 0x20));
    // Up to 2 KB, or up to the end of the page if the one behind it does not exist.
    for (size_t n : {size_t(2048), std::min<size_t>(2048, 0x1000u - (addr & 0xFFFu))})
      if (Read(addr, uc.data(), n)) {
        id = r3plume::IdentifyShader(pixel, uc.data(), n);
        read = true;
        break;
      }
  }
  REXLOG_INFO("R3PLUME {} {:08X} -> {}{}{}", pixel ? "PS" : "VS", obj, r3plume::ShaderName(pixel, id.index),
              read ? "" : " (microcode unreadable)", id.skip ? " (replaced)" : "");
  g_shaders[key] = {sig, id};
  return id;
}

// Report with the shaders that are set in the device.
template <class F>
void ReportMissDev(Miss r, const unsigned char* d, uint32_t detail, F&& text) {
  const int vs = d ? ShaderFor(false, Be32(d + kOffVS)).index : -1;
  const int ps = d ? ShaderFor(true, Be32(d + kOffPS)).index : -1;
  ReportMiss(r, vs, ps, detail, text);
}

// Type of a declaration element (D3DDECLTYPE of the Xbox 360) -> format code of r3_fetch.hlsli.
unsigned DeclFormat(unsigned t) {
  switch (t) {
    case 0x2C83A4: return 1;   // FLOAT1
    case 0x2C23A5: return 2;   // FLOAT2
    case 0x2A23B9: return 3;   // FLOAT3
    case 0x1A23A6: return 4;   // FLOAT4
    case 0x182886: return 5;   // D3DCOLOR
    case 0x1A2286: return 6;   // UBYTE4
    case 0x1A2086: return 7;   // UBYTE4N
    case 0x2C2359: return 8;   // SHORT2
    case 0x1A235A: return 9;   // SHORT4
    case 0x2C2159: return 10;  // SHORT2N
    case 0x1A215A: return 11;  // SHORT4N
    case 0x2C2059: return 12;  // USHORT2N
    case 0x1A205A: return 13;  // USHORT4N
    case 0x2C235F: return 14;  // FLOAT16_2
    case 0x1A2360: return 15;  // FLOAT16_4
  }
  return 0;
}

// D3DDECLUSAGE + index -> attribute slot (R3_SLOT_* in r3_common.hlsli); -1 = not used.
int DeclSlot(unsigned usage, unsigned idx) {
  switch (usage) {
    case 0: return idx == 0 ? 0 : -1;    // POSITION
    case 1: return idx == 0 ? 13 : -1;   // BLENDWEIGHT
    case 2: return idx == 0 ? 12 : -1;   // BLENDINDICES
    case 3: return idx == 0 ? 1 : -1;    // NORMAL
    case 5: return idx < 8 ? int(4 + idx) : -1;  // TEXCOORD0-7
    case 6: return idx == 0 ? 14 : -1;   // TANGENT
    case 7: return idx == 0 ? 15 : -1;   // BINORMAL
    case 10: return idx < 2 ? int(2 + idx) : -1;  // COLOR0-1
  }
  return -1;
}

// The title creates its declarations again on a level change, often at the same address with a different layout. A
// cache keyed by the address alone kept the old layout and gave wrong colors and coordinates, so the raw bytes are
// compared on every use.
const DeclInfo& DeclLookup(unsigned decl) {
  // Compare the number of elements (0x18) and the elements themselves (from 0x34), not the rest of the header.
  const unsigned char* hp = Ptr(decl, 0x34);
  const unsigned count = hp ? std::min(Be32(hp + 0x18), 17u) : 0;
  const unsigned rawLen = hp ? 4 + 12 * count : 0;
  const unsigned char* elems = count ? Ptr(decl + 0x34, 12 * count) : nullptr;
  unsigned char rawBuf[4 + 12 * 17];
  const unsigned char* raw = nullptr;
  if (hp && (elems || !count)) {
    std::memcpy(rawBuf, hp + 0x18, 4);
    if (count) std::memcpy(rawBuf + 4, elems, 12 * count);
    raw = rawBuf;
  }
  auto it = g_declCache.find(decl);
  if (it != g_declCache.end() && raw && it->second.raw.size() == rawLen &&
      std::memcmp(it->second.raw.data(), raw, rawLen) == 0)
    return it->second;
  if (it != g_declCache.end() && !it->second.raw.empty())
    REXLOG_INFO("R3PLUME declaration {:08X} changed, reading it again", decl);
  DeclInfo di;
  if (raw) di.raw.assign(raw, raw + rawLen);
  // Only the bytes compared above: a declaration can lie at the end of the title's heap, and the page behind it does not
  // exist. Reading a fixed 256 bytes failed there, and everything drawn with that declaration was missing.
  if (raw) {
    for (unsigned i = 0; i < count; ++i) {
      const unsigned char* e = raw + 4 + 12 * i;
      unsigned stream = (e[0] << 8) | e[1];
      if (stream == 0xFF) break;
      unsigned type = Be32(e + 4), fmt = DeclFormat(type);
      int slot = DeclSlot(e[9], e[10]);
      if (slot < 0 || stream >= 8) continue;
      if (!fmt) {
        if (g_badTypes.insert(type).second) REXLOG_WARN("R3PLUME unsupported declaration element type {:06X}", type);
        continue;
      }
      di.els.push_back({stream, unsigned((e[2] << 8) | e[3]), fmt, unsigned(slot)});
      di.streams |= 1u << stream;
      if (slot == 0) di.ok = true;
    }
  }
  return g_declCache[decl] = std::move(di);
}

// Textures already checked (or uploaded) in this frame: each one is checked at most once per frame.
std::unordered_set<uint64_t> g_texChecked;
// Fingerprint of the texture data (samples from 8 places). The key of a texture is address + format + size, but the
// title loads new textures over old ones, or uses a texture before its data has arrived. Without this check the old
// picture stayed.
std::unordered_map<uint64_t, uint64_t> g_texPrint;
int g_texChangedLogs = 0;
std::unordered_map<uint64_t, uint32_t> g_texPicture;  // key -> picture of a mod (texture_replacement.h)

uint64_t TexturePrint(const r3plume::XenosTextureInfo& ti) {
  const uint32_t bytes = r3plume::TextureBytes(ti);
  constexpr uint32_t kSamples = 8, kChunk = 64;
  const uint32_t chunk = bytes < kChunk ? bytes : kChunk;
  uint64_t h = 1469598103934665603ull;
  for (uint32_t i = 0; i < kSamples; ++i) {
    const uint32_t off = bytes > chunk ? uint32_t(uint64_t(bytes - chunk) * i / (kSamples - 1)) : 0;
    const unsigned char* p = Ptr(ti.base + off, chunk);
    if (!p) return 0;
    for (uint32_t k = 0; k < chunk; ++k) h = (h ^ p[k]) * 1099511628211ull;
  }
  return h;
}

// A texture that the title renders into with Resolve (tiled 2D, e.g. the 1280x720 scene copy for mirrors, or the
// 640x360 glow). The renderer keeps these copies under r3plume::ResolvedKey(address).
bool RtTexture(unsigned texObj, r3plume::XenosTextureInfo* out) {
  const unsigned char* h = texObj ? Ptr(texObj, 0x1C + 24) : nullptr;
  if (!h) return false;
  uint32_t fetch[6];
  for (int i = 0; i < 6; ++i) fetch[i] = Be32(h + 0x1C + 4 * i);
  const r3plume::XenosTextureInfo ti = r3plume::ParseTextureFetch(fetch);
  if (!ti.tiled || ti.dimension != 1 || !ti.base) return false;
  if (out) *out = ti;
  return true;
}

struct TexMemo {
  unsigned obj = 0;
  uint32_t frame = 0;
  const unsigned char* h = nullptr;
  unsigned char raw[24] = {};
  uint64_t key = 0;
};
TexMemo g_texMemo[256];

bool g_textureOfHud = false;  // TextureFor is called for a draw of the HUD or of a menu

#if defined(__PS4__)
bool AlbumPhoto(const r3plume::XenosTextureInfo& t) {
  if (t.dimension != 1 || t.format != 18 || t.width != r3plume::kAlbumSize || t.height != r3plume::kAlbumSize) return false;
  const auto* data = Ptr(t.base, r3plume::kAlbumBytes);
  const bool ours = r3plume::IsOwnAlbumPhoto(data, r3plume::kAlbumBytes, t.tiled);
  static std::map<uint32_t, uint64_t> seen;  // one line for a new picture at an address (this runs in the game's thread only)
  if (data && seen.size() < 64) {
    const r3plume::AlbumOrder n = r3plume::OrderOfAlbum(data);
    const uint64_t state = uint64_t(n.ours) << 40 | uint64_t(n.titles) << 20 | n.plain;
    if (auto [at, added] = seen.try_emplace(t.base, state); added || at->second != state) {
      at->second = state;
      REXLOG_INFO("R3PLUME album_photo address={:08X} ours={} wrong_blocks={}/{} plain={} tiled={} endian={} first={:02X}{:02X}{:02X}{:02X}", t.base,
                  ours ? 1 : 0, n.ours, n.titles, n.plain, t.tiled ? 1 : 0, uint32_t(t.endian), data[0], data[1], data[2], data[3]);
    }
  }
  return ours;
}
#endif

uint64_t TextureFor(unsigned texObj, bool dynamic = false) {
  if (!texObj) return 0;
  // The same texture again in this frame: enough that its header did not change.
  TexMemo& memo = g_texMemo[(texObj >> 4) & 255];
  if (!dynamic && memo.obj == texObj && memo.frame == g_memoFrame && std::memcmp(memo.h, memo.raw, 24) == 0)
    return memo.key;
  const unsigned char* h = Ptr(texObj, 0x1C + 24);
  if (!h) return 0;
  uint32_t fetch[6];
  for (int i = 0; i < 6; ++i) fetch[i] = Be32(h + 0x1C + 4 * i);
  r3plume::XenosTextureInfo ti = r3plume::ParseTextureFetch(fetch);
#if defined(__PS4__)
  if (g_textureOfHud && AlbumPhoto(ti)) {
    ti.tiled = false;
    ti.endian = 0;
  }
#endif
  if (!r3plume::CanDecode(ti)) {  // drawn white
    ReportMiss(Miss::Texture, g_missVs, g_missPs,
          ti.format | (uint32_t(ti.tiled) << 8) | (ti.dimension << 9) | (std::min(ti.width, 4095u) << 12),
          [&] {
            return Text("format %u, %ux%u, %s, dimension %u, address %08X", ti.format, ti.width, ti.height,
                       ti.tiled ? "tiled (render target?)" : "linear", ti.dimension, ti.base);
          });
    return 0;
  }
  uint64_t key = (uint64_t(ti.base) << 32) | (uint64_t(ti.format) << 26) | (uint64_t(ti.width - 1) << 13) | (ti.height - 1);
  const bool fresh = g_texSent.insert(key).second;
  const bool first = g_texChecked.insert(key).second;
  uint64_t print = 0;
  bool upload = fresh || (dynamic && first);
  if (!upload && first && !dynamic) {
    print = TexturePrint(ti);
    upload = print != g_texPrint[key];
    if (upload && g_texChangedLogs < 30) {
      ++g_texChangedLogs;
      REXLOG_INFO("R3PLUME texture {:08X} {}x{} f{} changed, uploading it again", ti.base, ti.width, ti.height,
                  ti.format);
    }
  }
  if (upload) {
    r3plume::TextureUpload up;
    up.key = key;
    up.width = ti.width;
    up.height = ti.height;
    up.mips = !dynamic;  // movie frames: no mipmaps (new every frame, drawn 1:1)
    auto rd = [](uint32_t a, void* d, size_t n) {
      const unsigned char* p = Ptr(a, n);
      if (!p) return false;
      std::memcpy(d, p, n);
      return true;
    };
    up.guest = ti;
    if (!r3plume::ReadTexture(ti, rd, up.raw)) {
      if (fresh) {
        g_texSent.erase(key);
        return 0;
      }
      return key;  // keep the previous version
    }
    if (g_textureOfHud && ti.width == 512 && ti.height == 512 && r3plume::IsDXT5(ti)) {  // the health bars, health_bar.h
      std::vector<uint8_t> rgba;
      r3plume::DecodeTexture(ti, up.raw, rgba);
      if (r3plume::ThickenRails(rgba)) {
        up.rgba = std::move(rgba);
        up.raw.clear();
      }
    }
    if (!dynamic) {
      g_texPrint[key] = print ? print : TexturePrint(ti);
      const uint32_t picture = r3plume::FindPicture(ti, [](uint32_t a, size_t n) { return Ptr(a, unsigned(n)); });
      if (picture) g_texPicture[key] = picture;
      else g_texPicture.erase(key);
    }
    g_frame.uploads.push_back(std::move(up));
  }
  if (first && !g_texPicture.empty())
    if (const auto it = g_texPicture.find(key); it != g_texPicture.end()) g_frame.pictures.push_back({key, it->second, ti.swizzle});
  if (!dynamic) {
    memo = {texObj, g_memoFrame, h + 0x1C, {}, key};
    std::memcpy(memo.raw, h + 0x1C, 24);
  }
  return key;
}

// Physical address as SetStreamSource (sub_8230BC28) computes it for the fetch constant.
unsigned PhysAddr(unsigned v) { return (v & 0x1FFFFFFFu) + ((((v >> 20) + 512) & 0x1000u)); }

// Copies [addr, addr + n) from guest memory into the dynamic vertices of the frame (dwords swapped) and returns its
// offset.
bool CopyRange(ResolveCtx& rc, unsigned addr, unsigned n, uint32_t* where) {
  const size_t w0 = rc.frame.verts.size();
  if (w0 + n / 4 > kMaxVertWords) return false;
  const unsigned char* src = Ptr(addr, n);
  if (!src) return false;
  rc.frame.verts.resize(w0 + n / 4);
  SwapCopy(rc.frame.verts.data() + w0, src, n & ~3u);
  rc.vertBytes += n;
  *where = rc.frame.dynamicBase + uint32_t(w0 * 4);
  return true;
}

// A draw call kept until the end of the frame. Vertices and indices are read at Present, not at the draw: on the Xbox
// 360 the GPU runs later than the CPU, and the title (menus, HUD) still writes vertices into a buffer after it has
// called Draw. State (constants, shaders, textures, blending) is taken at the draw.
struct PendingStream {
  unsigned addr = 0, stride = 0, size = 0;  // address of vertex 0 (with the offset), stride, bytes from addr
};
// Copy of a guest buffer made before the title overwrites it in the same frame (FreezeResource).
struct Snapshot {
  unsigned addr = 0;
  std::vector<unsigned char> data;
};
struct PendingDraw {
  std::vector<std::shared_ptr<const Snapshot>> snaps;  // usually empty
  // Data at a guest address from such a copy, or nullptr if there is none (then guest memory is read).
  const unsigned char* Frozen(unsigned addr, size_t n) const {
    for (const auto& s : snaps)
      if (addr >= s->addr && size_t(addr - s->addr) + n <= s->data.size()) return s->data.data() + (addr - s->addr);
    return nullptr;
  }
  r3plume::Batch batch;
  unsigned ibAddr = 0, ibSize = 0, base = 0, start = 0, count = 0;
  PendingStream streams[8];
  unsigned mask = 0;
  int captured = -1;  // draw number in a capture (draw_NNNN), -1 = none
  std::vector<unsigned char> drawTimeVb;  // during a capture: stream 0 as it was at the draw
  std::vector<uint32_t> upVerts;  // DrawPrimitiveUP: vertices copied at the draw (little-endian)
  std::vector<uint32_t> upIndices;  // DrawIndexedPrimitiveUP: indices (relative to upVerts)
  bool autoIndex = false;  // DrawVertices: no index buffer, vertices base .. base + count - 1
  unsigned prim = 4;  // primitive type (4 list, 5 fan, 6 strip, 13 quads)
};
std::vector<PendingDraw> g_pending;

// DrawIndexedPrimitiveUP (sub_82326228): vertices and indices in CPU memory, copied at the draw. r4 type, r5 lowest
// vertex, r6 number of vertices, r7 number of indices, r8 indices, r9 index format (bit 2 = 32-bit), r10 vertices; the
// stride is the 9th argument, on the stack (r1 + 84).
struct UpSrc {
  unsigned verts, stride, minV, numV, indices;
  bool idx32;
};
void LiveDrawCommon(unsigned dev, unsigned prim, unsigned base, unsigned start, unsigned count, bool indexed,
                    const UpSrc* up = nullptr);

// --- Static arena (level geometry is uploaded once) -----------------------------------------------------
// A whole guest vertex buffer goes into an arena on the GPU (r3plume::kStaticArenaBytes); in later frames only its XXH3
// hash is compared. A buffer that changed in two consecutive checks counts as dynamic: then the range in use is copied
// every frame. When the arena is full, it starts again from zero in the next frame.
// A large buffer (32 KB or more) that stayed the same for 8 checks is then checked by 8 samples of 32 bytes, and by the
// full hash every 16 frames. Level geometry is several MB, and hashing all of it every frame would cost nearly as much
// as copying it. A partial change of such a buffer can therefore show up to 16 frames late.
struct StaticEntry {
  uint64_t hash = 0, sample = 0;
  uint8_t stable = 0;  // consecutive checks without a change (up to 255)
  uint32_t offset = 0, bytes = 0;  // place in the arena (bytes = 0: not uploaded yet)
  uint32_t checked = 0;  // frame of the last check
  uint8_t changes = 0;  // consecutive changes
  bool dynamic = false, valid = false;
  uint64_t mesh = 0;  // r3plume::MeshKey of its first triangle
};
std::unordered_map<uint64_t, StaticEntry> g_static;  // (address of vertex 0 << 32) | bytes
uint32_t g_arenaTop = 0;
uint32_t g_resolveFrame = 0;
bool g_arenaFull = false;
constexpr uint32_t kMaxStaticBuffer = 8u << 20;  // larger buffers are treated as dynamic
constexpr uint32_t kSampledMin = 32u << 10;  // from this size a stable buffer is checked by samples

uint64_t SampleHash(const unsigned char* src, uint32_t bytes) {
  unsigned char buf[8 * 32];
  const uint32_t chunk = bytes < 32 ? bytes : 32;
  for (uint32_t i = 0; i < 8; ++i) {
    const uint32_t off = bytes > chunk ? uint32_t(uint64_t(bytes - chunk) * i / 7) : 0;
    std::memcpy(buf + 32 * i, src + off, chunk);
  }
  return r3host::Hash(buf, 8 * chunk);
}

// Offset of vertex 0 of a stream in the GPU buffer (arena), or false if the stream has to take the dynamic path.
bool StaticStream(ResolveCtx& rc, const PendingStream& st, uint32_t* vertex0, uint64_t* mesh) {
  StaticEntry& e = g_static[(uint64_t(st.addr) << 32) | st.size];
  if (e.dynamic) return false;
  if (e.checked == g_resolveFrame) {  // already checked in this frame
    if (!e.valid) return false;
    *vertex0 = e.offset;
    *mesh = e.mesh;
    return true;
  }
  e.checked = g_resolveFrame;
  e.valid = false;
  if (st.size == 0 || st.size > kMaxStaticBuffer) {
    e.dynamic = true;
    return false;
  }
  const unsigned char* src = Ptr(st.addr, st.size);
  if (!src) return false;
  // Small buffers (menus, HUD: a change of text must show at once) always get the full hash.
  if (e.bytes && st.size >= kSampledMin && e.stable >= 8 && ((g_resolveFrame + (e.offset >> 8)) & 15) != 0 &&
      SampleHash(src, st.size) == e.sample) {
    rc.hashedBytes += 256;
    e.valid = true;
    *vertex0 = e.offset;
    *mesh = e.mesh;
    return true;
  }
  const uint64_t h = r3host::Hash(src, st.size);
  rc.hashedBytes += st.size;
  if (e.bytes) {
    if (h == e.hash) {
      e.changes = 0;
      if (e.stable < 255) ++e.stable;
      e.valid = true;
      *vertex0 = e.offset;
      *mesh = e.mesh;
      return true;
    }
    e.stable = 0;
    if (++e.changes >= 2) {
      e.dynamic = true;
      return false;
    }
  }
  if (!e.bytes) {
    if (g_arenaTop + st.size > r3plume::kStaticArenaBytes) {
      g_arenaFull = true;  // start again in the next frame; this one uses the dynamic path
      return false;
    }
    e.offset = g_arenaTop;
    e.bytes = st.size;
    g_arenaTop += (st.size + 255) & ~255u;
  }
  r3plume::StaticWrite w;
  w.offset = e.offset;
  w.data = uint32_t(rc.frame.staticData.size());
  w.words = st.size / 4;
  rc.frame.staticData.resize(w.data + w.words);
  SwapCopy(rc.frame.staticData.data() + w.data, src, st.size);
  rc.frame.statics.push_back(w);
  rc.staticUpBytes += st.size;
  e.hash = h;
  e.sample = SampleHash(src, st.size);
  e.mesh = st.stride >= 12 && st.size >= 3 * st.stride ? r3plume::MeshKey(src, src + st.stride, src + 2 * st.stride) : 0;
  e.valid = true;
  *vertex0 = e.offset;
  *mesh = e.mesh;
  return true;
}

void BeginResolveFrame() {
  ++g_resolveFrame;
  if (g_resolveFrame == 0) ++g_resolveFrame;
  if (g_arenaFull) {
    g_arenaFull = false;
    g_arenaTop = 0;
    g_static.clear();
    REXLOG_WARN("R3PLUME static arena full, starting again");
  }
}

// Vertices [first, last] of a stream: from a copy made earlier in this frame, or a new copy.
bool VertRange(ResolveCtx& rc, const PendingStream& st, unsigned first, unsigned last, uint32_t* where) {
  std::vector<VertSeg>& segs = rc.segs[(uint64_t(st.addr) << 32) | st.stride];
  for (const VertSeg& g : segs)
    if (g.first <= first && last <= g.last) {
      *where = g.byteOff + (first - g.first) * st.stride;
      rc.reusedBytes += uint64_t(last - first + 1) * st.stride;
      return true;
    }
  if (!CopyRange(rc, st.addr + first * st.stride, (last - first + 1) * st.stride, where)) return false;
  if (segs.size() < 64) segs.push_back({first, last, *where});
  return true;
}

// Shadow pass (shadowmap.psh): no geometry, only the title's pixel constants and the noise texture (sampler 3).
void PushShadowApply(const unsigned char* d, PendingDraw& pd) {
  pd.batch.kind = 2;
  pd.batch.tex[3] = TextureFor(Be32(d + kOffTex + 12));
  pd.batch.psOffset = PixelConsts(d);
  pd.count = 0;
  g_pending.push_back(pd);
}

// --- HD+ corrections -------------------------------------------------------------------------------------
// Three HD+ corrections live in the emulated GPU, so the native renderer needs its own version of them. They use the
// same variables (play.ps1 sets them from the preset) and the live table above them (PC Settings, rex/r3hd_live.h);
// without a value the picture is that of the title. All other corrections work in the title's code or at file reads and
// need nothing here.
bool FixOn(const char* name, const char* on) { return r3hd_live::Env(name).text() == on; }
bool g_fixRed = false;     // no full-screen red correction
bool g_fixLitUv = false;   // texture scroll of the charge trail
bool g_fixLayers = false;  // own coordinates for the second layer (haze, clouds)
bool g_hudEdges = false;   // setting hud_position: see HudElement
void FixesOnPresent() {  // the title's thread, between two frames
  static uint32_t seen = 0;
  const uint32_t generation = r3hd_live::Generation();
  if (generation == seen) return;
  seen = generation;
  g_fixRed = FixOn("R3HD_RED_CORRECTION", "bypass");
  g_fixLitUv = FixOn("R3HD_LIT_UV_SCROLL", "applied");
  g_fixLayers = FixOn("R3HD_LAYER_COORDS", "separate");
  g_hudEdges = FixOn("R3HD_HUD_POSITION", "edges");
}
constexpr int kFixLitUv = 4, kFixLayers = 8;  // bits in r3Misc.y (FIXES in port_game_shaders.py)

int ShaderFixes(int vs, int ps) {
  if (!g_fixLitUv && !g_fixLayers) return 0;
  const char* v = r3plume::ShaderName(false, vs);
  if (g_fixLitUv && r3plume::SameName(v, "1t_d_lighting.vsh")) return kFixLitUv;
  if (g_fixLayers && r3plume::SameName(v, "2T_D_SPPT.vsh") && r3plume::SameName(r3plume::ShaderName(true, ps), "TVT_TVT.psh")) return kFixLayers;
  return 0;
}

// 16:10: the projection is widened in the title's code (Aspect1610ProjectionY); 2D elements (2T_2D + C_NOOV: HUD,
// menus, fonts, subtitles) are scaled in y by the same factor. One value for the whole frame.
float g_aspectY = 1.0f;
void AspectOnPresent() {
  const float y = r3port::AspectY();
  if (y != g_aspectY) REXLOG_INFO("R3PLUME aspect ratio: {}", y == 1.0f ? "16:9" : "16:10");
  g_aspectY = y;
}
bool IsUi2d(int vs, int ps) {
  return r3plume::SameName(r3plume::ShaderName(false, vs), "2T_2D.vsh") && r3plume::SameName(r3plume::ShaderName(true, ps), "C_NOOV.psh");
}

// Setting hud_position (off by default): elements of the HUD go to the edges of a picture that is higher than 16:9. The
// scale around the center has moved them inwards by (1 - g_aspectY) of the half height; this way they go back. Only the
// three functions of the title that draw the score with the Combo Meter and the two health bars, so menus, subtitles and
// the lock-on indicator stay in their place.
class HudElement {
 public:
  static constexpr int kTop = 1, kBottom = -1, kByPlace = 2;  // kByPlace: the half in which its first vertex is
  explicit HudElement(int edge) : before_(s_edge) { s_edge = edge; }
  ~HudElement() { s_edge = before_; }
  HudElement(const HudElement&) = delete;
  HudElement& operator=(const HudElement&) = delete;
  // y: address of the y coordinate (0 = top, 1 = bottom) of the first vertex of the draw.
  static float Shift(unsigned y) {
    if (!g_hudEdges || !s_edge) return 0.0f;
    if (s_edge == kByPlace) {
      const unsigned char* p = Ptr(y, 4);
      if (!p) return 0.0f;
      s_edge = AsFloat(Be32(p)) < 0.5f ? kTop : kBottom;
    }
    return float(s_edge) * (1.0f - g_aspectY);
  }

 private:
  static inline int s_edge = 0;  // 0 = no element of the HUD
  const int before_;
};

const char* LevelName() {  // level name (0x82C06221)
  const auto* p = reinterpret_cast<const char*>(Ptr(0x82C06221, 32));
  return p ? p : "";
}

// D3D Clear (sub_82325150): r4 = number of rectangles, r6 = flags (bits 0-3 color targets), r7 = ARGB. The renderer
// clears the scene once per frame. The title's own scene clear (sub_821C3538) decides the color; without it (movies,
// menus) the first clear of the scene surface does. A frame clears that surface more than once: in a level a black clear
// comes before the scene clear, so "the first one" alone lost the color of the HD+ correction sky_clear (G6-P343).
bool g_clearSeen = false;
constexpr uint32_t kSceneClearCall = 0x8210DDC8;  // return address of the title's only call of sub_821C3538, which jumps on into D3D's Clear
void OnClear(PPCContext& c) {
  if (r3port::DebugMode()) {
    static std::set<std::array<uint32_t, 5>> seen;
    const unsigned char* dev = DevPtr(c.r3.u32);
    const std::array<uint32_t, 5> k{c.r4.u32, c.r6.u32, c.r7.u32, dev ? Be32(dev + 10372) : 0, dev ? Be32(dev + 10368) : 0};
    if (seen.size() < 200 && seen.insert(k).second)
      REXLOG_INFO("R3PLUME clear rects={} flags={:X} color={:08X} target={:08X} surface={:08X} first={} caller={:08X} level={}",
                  k[0], k[1], k[2], k[3], k[4], g_clearSeen ? 0 : 1, uint32_t(c.lr), LevelName());
  }
  if ((g_clearSeen && uint32_t(c.lr) != kSceneClearCall) || c.r4.u32 || !(c.r6.u32 & 0xFu)) return;
  const unsigned char* d = DevPtr(c.r3.u32);
  if (!d || (Be32(d + 10372) & 0xFFFu) || (Be32(d + 10368) & 0x3FFFu) != 1280u) return;  // another target than the scene
  g_clearSeen = true;
  g_frame.clearColor = c.r7.u32;
}

// Last pass over the picture in some levels: redcorrection.psh on the whole screen.
void PushRedCorrection(const unsigned char* d) {
  static std::string last;
  if (const char* level = LevelName(); last != level) {
    last = level;
    float x, y;
    const uint32_t a = Be32(d + 6016), b = Be32(d + 6020);
    std::memcpy(&x, &a, 4);
    std::memcpy(&y, &b, 4);
    REXLOG_INFO("R3PLUME red correction: level {}, threshold {:.3f} / {:.3f}, {}", level, x, y,
                g_fixRed ? "off (HD+)" : "as in the title");
  }
  if (g_fixRed) return;
  PendingDraw pd;
  pd.batch.kind = 5;
  pd.batch.psOffset = PixelConsts(d);
  pd.count = 0;
  g_pending.push_back(std::move(pd));
}

const bool& g_plumeOn = r3port::g_plumeOn;

struct HookTimer {
  double& sum;  // g_perf.drawSec or g_perf.presentSec
  std::chrono::steady_clock::time_point t0 = std::chrono::steady_clock::now();
  explicit HookTimer(double& s) : sum(s) {}
  ~HookTimer() { sum += std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count(); }
};

// R3HD_NATIVE_DEBUG=1: every 5 s the frame rate, the cost of the hooks and what one frame contains.
void PerfOnPresent() {
  if (!r3port::DebugMode()) return;
  static auto last = std::chrono::steady_clock::now();
  static int frames = 0;
  ++frames;
  const auto now = std::chrono::steady_clock::now();
  const double el = std::chrono::duration<double>(now - last).count();
  if (el < 5.0) return;
  const PerfAcc pa = g_perf;
  const r3plume::Stats ps = r3plume::GetStats();
  const double n = frames;
  REXLOG_INFO("R3PLUME perf: game {:.1f} fps | hooks {:.2f} ms (draws {:.2f}, Present {:.2f}, of which assembly {:.2f}) | "
              "renderer {:.1f} fps, CPU {:.2f} ms, GPU {:.2f} ms ({:.0f}% busy), {} skipped/s",
              n / el, (pa.drawSec + pa.presentSec) * 1000.0 / n, pa.drawSec * 1000.0 / n, pa.presentSec * 1000.0 / n,
              pa.resolveSec * 1000.0 / n, ps.fps, ps.cpuMs, ps.gpuMs, ps.gpuBusy, ps.skippedPerSec);
  REXLOG_INFO("R3PLUME per frame: {:.0f} draws, vertices {:.0f} KB copied + {:.0f} KB reused (arena: {:.0f} KB checked, "
              "{:.0f} KB uploaded, {:.1f} MB in use), shared pixel constants {:.0f}%, soft particles {:.1f}",
              double(pa.draws) / n, pa.vertBytes / 1024.0 / n, pa.reusedBytes / 1024.0 / n, pa.hashedBytes / 1024.0 / n,
              pa.staticUpBytes / 1024.0 / n, g_arenaTop / 1048576.0, pa.psTotal ? 100.0 * pa.psReused / pa.psTotal : 0.0,
              double(pa.softDraws) / n);
  if (!ps.gpuParts.empty()) REXLOG_INFO("R3PLUME GPU ms per frame: {}", ps.gpuParts);
  frames = 0;
  g_perf = {};
  last = now;
}

// The same with the emulated renderer, which has no such log: only the frame rate, to compare the two.
void PerfOnEmulatedPresent() {
  using Clock = std::chrono::steady_clock;
  if (!r3port::DebugMode()) return;
  static auto last = Clock::now(), previous = last;
  static int frames = 0;
  static double longest = 0;
  const auto now = Clock::now();
  longest = std::max(longest, std::chrono::duration<double, std::milli>(now - previous).count());
  previous = now;
  ++frames;
  const double el = std::chrono::duration<double>(now - last).count();
  if (el < 5.0) return;
  REXLOG_INFO("R3PLUME perf: emulated renderer, game {:.1f} fps, longest frame {:.1f} ms", frames / el, longest);
  frames = 0;
  longest = 0;
  last = now;
}

// Resolve (sub_823283A8, only called by the public D3DDevice_Resolve): r3 device, r4 flags (bits 0-2: 0-3 = color
// target, 4 = depth/stencil), r5 source rectangle, r8 destination texture, f1 clear depth.
// Kept in the order of the draws: when the title copies depth, the renderer copies its own depth at the same point, so
// soft particles (waves on water) are compared with the depth the title gave them and not with that of the finished
// scene.
std::string g_resolveSeq;  // Resolves of the current frame, for the log

void LiveResolve(PPCContext& c) {
  HookTimer timer(g_perf.drawSec);
  const uint32_t flags = c.r4.u32, dest = c.r8.u32;
  r3plume::XenosTextureInfo ti{};
  if (const unsigned char* h = dest ? Ptr(dest, 0x1C + 24) : nullptr) {
    uint32_t fetch[6];
    for (int i = 0; i < 6; ++i) fetch[i] = Be32(h + 0x1C + 4 * i);
    ti = r3plume::ParseTextureFetch(fetch);
  }
  // Scene depth for soft particles: a depth copy to a 1280x720 target. The 1024x1024 one is the shadow map.
  const bool sceneDepth = (flags & 7u) == 4u && ti.width == 1280 && ti.height == 720;
  static std::set<std::pair<uint32_t, uint32_t>> seen;
  if ((seen.size() < 64 && seen.insert({flags, dest}).second) || g_capturing)
    REXLOG_INFO("R3PLUME Resolve: flags {:08X}, target {:08X} ({}x{} f{}{}), draw {} of the frame (capture: {}), clear depth {:.3f}",
                flags, dest, ti.width, ti.height, ti.format, ti.tiled ? " tiled" : "", g_pending.size(),
                g_capturing ? int(g_draw) : -1, c.f1.f64);
  g_resolveSeq += Text(" %zu:%X>%08X", g_pending.size(), flags, dest);
  PendingDraw pd;
  pd.batch.kind = 4;
  pd.batch.resolve = flags | (sceneDepth ? 0x80000000u : 0u);
  if ((flags & 7u) < 4u && ti.tiled && ti.base) {  // color copy to a texture
    pd.batch.resolveKey = uint32_t(r3plume::ResolvedKey(ti.base));
    if (const unsigned char* d = DevPtr(c.r3.u32); d && (Be32(d + 10372) & 0xFFFu))
      pd.batch.resolveSrc = 0x10000u | (Be32(d + 10372) & 0xFFFu);
  }
  pd.count = 0;
  g_pending.push_back(std::move(pd));
}

// R3HD_NATIVE_DEBUG=1: every 600 frames the order of the resolves (draw:flags>target).
void ResolveLogOnPresent() {
  static uint64_t n = 0;
  if (r3port::DebugMode() && ++n % 600 == 0)
    REXLOG_INFO("R3PLUME resolves of a frame ({} draws):{}", g_pending.size(), g_resolveSeq.empty() ? " none" : g_resolveSeq);
  g_resolveSeq.clear();
}

void LiveDrawUP(PPCContext& c) {
  UpSrc up{};
  {
    HookTimer timer(g_perf.drawSec);
      const unsigned char* d = DevPtr(c.r3.u32);
    if (!d) return;
    const r3plume::ShaderId psId = ShaderFor(true, Be32(d + kOffPS));
    if (psId.role == 3) {  // first pass of the title's MLAA: SMAA runs here; only the HUD follows
      PendingDraw pd;
      pd.batch.kind = 3;
      pd.count = 0;
      g_pending.push_back(std::move(pd));
      return;
    }
    if (psId.role == 2) {
      PendingDraw pd;
      PushShadowApply(d, pd);
      return;
    }
    if (psId.role == 6) {
      PushRedCorrection(d);
      return;
    }
    const r3plume::ShaderId vsId = ShaderFor(false, Be32(d + kOffVS));
    if (vsId.skip || psId.skip) {  // further MLAA passes, copies of scene and depth: the renderer has its own
      ReportMiss(Miss::SkippedVs, vsId.index, psId.index, 1, [&] {
        return Text("DrawIndexedPrimitiveUP, type %u, %u indices", c.r4.u32, c.r7.u32);
      });
      return;
    }
    const unsigned char* sp = Ptr(c.r1.u32 + 84, 4);
    if (!sp) return;
    up = {c.r10.u32, Be32(sp), c.r5.u32, c.r6.u32, c.r8.u32, (c.r9.u32 & 4u) != 0};
  }
  LiveDrawCommon(c.r3.u32, c.r4.u32, 0, 0, c.r7.u32, true, &up);
}

// A Bink movie is recognized by its pixel constants: the YUV to RGB matrix (BT.601) in c0-c2, 1.164 for Y.
bool IsBinkDraw(const unsigned char* d) {
  auto f = [d](unsigned reg, unsigned comp) {
    float v;
    const uint32_t r = Be32(d + 6016 + 16 * reg + 4 * comp);
    std::memcpy(&v, &r, 4);
    return v;
  };
  auto approx = [](float a, float b) { return a > b - 0.01f && a < b + 0.01f; };
  return approx(f(0, 0), 1.164f) && approx(f(1, 0), 1.164f) && approx(f(2, 0), 1.164f) && approx(f(0, 1), 1.596f);
}

// DrawPrimitiveUP (sub_82325CA0): r4 = primitive type, r5 = number of vertices, r6 = data, r7 = stride. The title uses
// it only for Bink movies (triangle strip, 4 vertices in screen pixels, r3_bink.hlsl). The data is on the guest stack,
// so it is copied at once.
// The planes of a movie are stored bottom up, so the picture is flipped.

void LiveDrawPrimUP(PPCContext& c) {
  HookTimer timer(g_perf.drawSec);
  const unsigned type = c.r4.u32, n = c.r5.u32, stride = c.r7.u32;
  const unsigned char* d = DevPtr(c.r3.u32);
  if (!d) return;
  if (type != 6 || n < 3 || n > 64 || stride < 20 || stride > 64 || (stride & 3) || !IsBinkDraw(d)) {
    ReportMissDev(Miss::PrimUP, d, type | (stride << 8), [&] {
      return Text("type %u, %u vertices, stride %u", type, n, stride);
    });
    return;
  }
  const unsigned char* src = Ptr(c.r6.u32, size_t(n) * stride);
  if (!src) return;
  static bool logged = false;
  if (!logged) {
    logged = true;
    REXLOG_INFO("R3PLUME Bink movie: DrawPrimitiveUP, {} vertices of {} bytes, textures {:08X} {:08X} {:08X}", n, stride,
                Be32(d + kOffTex), Be32(d + kOffTex + 4), Be32(d + kOffTex + 8));
  }
  PendingDraw pd;
  r3plume::Batch& batch = pd.batch;
  batch.kind = 0;
  for (int i = 0; i < 4; ++i) {
    const uint32_t v = Be32(d + 13024 + 4 * i);
    std::memcpy(&batch.viewport[i], &v, 4);
  }
  batch.shader = r3plume::BinkShader(false);
  batch.pixel = r3plume::BinkShader(true);
  for (unsigned i = 0; i < 3; ++i) batch.tex[i] = TextureFor(Be32(d + kOffTex + 4 * i), true);
  for (unsigned i = 0; i < 4; ++i) {
    const uint32_t f0 = Be32(d + 1152 + 24 * i), f3 = Be32(d + 1152 + 24 * i + 12);
    batch.samp[i] = uint16_t(((f0 >> 10) & 0x3F) | (((f3 >> 19) & 0x1FF) << 6));
  }
  batch.blend = Be32(d + 10552);
  batch.depthCtl = Be32(d + 10548);
  pd.upVerts.resize(size_t(n) * stride / 4);
  SwapCopy(pd.upVerts.data(), src, size_t(n) * stride);
  pd.count = (n - 2) * 3;

  r3plume::DrawHeader hd{};
  hd.slots[0] = 0x80000000u | (3u << 20) | 0u;  // POSITION0: FLOAT3, offset 0
  hd.slots[4] = 0x80000000u | (2u << 20) | 12u;  // TEXCOORD0: FLOAT2, offset 12
  hd.stride[0] = stride;
  hd.misc[0] = -1.0f;
  hd.misc[3] = 0.0f;
  batch.constOffset = uint32_t(g_frame.consts.size());
  g_frame.consts.resize(g_frame.consts.size() + r3plume::kVsConstBytes);
  unsigned char* cb = g_frame.consts.data() + batch.constOffset;
  std::memset(cb, 0, r3plume::kVsConstBytes);
  const float screen[4] = {batch.viewport[2] > 0 ? batch.viewport[2] : 1280.0f,
                           batch.viewport[3] > 0 ? batch.viewport[3] : 720.0f,
#if defined(__PS4__)
                           1.0f,
#else
                           -1.0f,
#endif
                           0.0f};
  std::memcpy(cb, screen, sizeof(screen));
  std::memcpy(cb + r3plume::kHeaderOffset, &hd, sizeof(hd));
  batch.psOffset = PixelConsts(d);
  g_pending.push_back(std::move(pd));
}

// DrawIndexed (sub_823266E0): r4 = type, r5 = base vertex, r6 = first index, r7 = number of indices.
// DrawVertices (sub_823262C8, no indices): r4 = type, r5 = first vertex, r6 = number of vertices.
void LiveDrawCommon(unsigned dev, unsigned prim, unsigned base, unsigned start, unsigned count, bool indexed,
                    const UpSrc* up) {
  ++g_perf.draws;
  HookTimer timer(g_perf.drawSec);
  const unsigned char* d = DevPtr(dev);
  if (!d) return;
  const char* fn = up ? "DrawIndexedPrimitiveUP" : indexed ? "DrawIndexed" : "DrawVertices";
  // Indexed: list, fan, strip (ResolveDraw turns fans and strips into lists).
  if (indexed ? (prim != 4 && prim != 5 && prim != 6) : (prim != 4 && prim != 5 && prim != 6 && prim != 13)) {
    ReportMissDev(Miss::Primitive, d, prim | (indexed << 8), [&] { return Text("%s, type %u, count %u", fn, prim, count); });
    return;
  }
  if (count < 3 || count > (indexed ? (1u << 22) : 65535u)) {
    ReportMissDev(Miss::Count, d, prim | (indexed << 8), [&] { return Text("%s, type %u, count %u", fn, prim, count); });
    return;
  }
  if (g_pending.size() > 20000) {
    ReportMissDev(Miss::Limit, d, 0, [] { return std::string("more than 20000 draws"); });
    return;
  }
  // What kind of draw is it?
  //   0  main scene (device + 12816 = depth surface of the scene)
  //   1  character shadow map: no depth surface there, skinningshadow.vsh, a 1024x1024 target in four
  //      512x512 tiles (viewport as floats at 13024-13036: x, y, width, height)
  //   2  shadow pass: full-screen rectangle with copy.vsh + shadowmap.psh
  // Other draws without a depth surface, and the vertex shaders of MLAA and screen copies, are not drawn.
  const r3plume::ShaderId vsId = ShaderFor(false, Be32(d + kOffVS));
  const r3plume::ShaderId psId = ShaderFor(true, Be32(d + kOffPS));
  unsigned kind = 0;
  if (Be32(d + 12816) == 0) {
    if (vsId.role != 1) {
      ReportMiss(Miss::NoTarget, vsId.index, psId.index, prim | (indexed << 8), [&] {
        return Text("%s, type %u, count %u, viewport %.0fx%.0f", fn, prim, count, AsFloat(Be32(d + 13032)),
                   AsFloat(Be32(d + 13036)));
      });
      return;
    }
    kind = 1;
  } else if (psId.role == 2) {
    kind = 2;
  } else if (vsId.skip) {
    ReportMiss(Miss::SkippedVs, vsId.index, psId.index, 0, [&] { return Text("%s, type %u, count %u", fn, prim, count); });
    return;
  }

  PendingDraw pd;
  pd.batch.kind = kind;
  for (int i = 0; i < 4; ++i) {
    const uint32_t v = Be32(d + 13024 + 4 * i);
    std::memcpy(&pd.batch.viewport[i], &v, 4);
  }
  // Off-screen target: RB_COLOR_INFO (10372) with an EDRAM base other than 0, which is the scene. For example the glow
  // (Glow.vsh + Glow.psh) draws to 640x360 (width 0x280 in RB_SURFACE_INFO, 10368).
  if (kind == 0) {
    const uint32_t colorInfo = Be32(d + 10372);
    if (colorInfo & 0xFFFu) {
      pd.batch.offscreen = 0x10000u | (colorInfo & 0xFFFu);
      pd.batch.offW = uint16_t(std::clamp<uint32_t>(Be32(d + 10368) & 0x3FFFu, 1u, 4096u));
      pd.batch.offH = uint16_t(std::clamp(pd.batch.viewport[1] + pd.batch.viewport[3], 1.0f, 4096.0f));
    }
  }
  if (kind == 2) {  // no vertices: the shader works from scene depth and shadow map
    PushShadowApply(d, pd);
    return;
  }
  const DeclInfo& di = DeclLookup(Be32(d + kOffDecl));
  if (!di.ok) {
    ReportMiss(Miss::Declaration, vsId.index, psId.index, Be32(d + kOffDecl), [&] {
      return Text("%s, declaration %08X", fn, Be32(d + kOffDecl));
    });
    return;
  }

  pd.base = base;
  pd.start = start;
  pd.count = count;
  pd.prim = prim;
  pd.autoIndex = !indexed;
  if (up) {
    const unsigned isz = up->idx32 ? 4u : 2u;
    const unsigned char* vs = up->stride >= 4 && up->stride <= 256 && !(up->stride & 3) && up->numV && up->numV <= 65536
                                  ? Ptr(up->verts + up->minV * up->stride, size_t(up->numV) * up->stride)
                                  : nullptr;
    const unsigned char* is = Ptr(up->indices, size_t(count) * isz);
    if (!vs || !is) {
      ReportMiss(Miss::IndexedUP, vsId.index, psId.index, 0, [&] {
        return Text("unreadable data: vertices %08X (%u x %u bytes from %u), indices %08X", up->verts, up->numV,
                   up->stride, up->minV, up->indices);
      });
      return;
    }
    pd.upVerts.resize(size_t(up->numV) * up->stride / 4);
    SwapCopy(pd.upVerts.data(), vs, size_t(up->numV) * up->stride);
    pd.upIndices.resize(count);
    for (unsigned i = 0; i < count; ++i) {
      const uint32_t x = up->idx32 ? Be32(is + 4 * i) : uint32_t((is[2 * i] << 8) | is[2 * i + 1]);
      pd.upIndices[i] = x >= up->minV && x - up->minV < up->numV ? x - up->minV : 0;
    }
  } else if (indexed) {
    const unsigned char* ibh = Ptr(Be32(d + kOffIB), 32);
    pd.ibAddr = ibh ? Be32(ibh + 24) & ~3u : 0;
    pd.ibSize = ibh ? Be32(ibh + 28) : 0;
    if (!ibh || (start + count) * 2 > pd.ibSize) {
      ReportMiss(Miss::IndexBuffer, vsId.index, psId.index, 0, [&] {
        return Text("object %08X, start %u + %u, size %u bytes", Be32(d + kOffIB), start, count, pd.ibSize);
      });
      return;
    }
  }

  r3plume::DrawHeader hd{};
  unsigned missing = 0;  // streams without data: their attributes get the default (0, 0, 0, 1)
  if (up) {  // stream 0 comes from CPU memory (upVerts); the other streams of the device are stale
    missing = di.streams & ~1u;
    hd.stride[0] = up->stride;
  }
  for (unsigned s = 0; s < 8 && !up; ++s) {
    if (!(di.streams & (1u << s))) continue;
    const unsigned stride = d[12904 + s] * 4u;
    const uint32_t f0 = Be32(d + 1912 - 8 * s), f1 = Be32(d + 1916 - 8 * s);  // fetch constant of the stream
    const unsigned char* vbh = stride ? Ptr(Be32(d + kOffStream + 4 * s), 32) : nullptr;
    if (vbh) {
      const unsigned field = Be32(vbh + 24);
      const unsigned offset = (f0 & ~3u) - (PhysAddr(field) & ~3u);  // from SetStreamSource
      const unsigned vbSize = ((Be32(vbh + 28) >> 2) & 0xFFFFFFu) * 4;
      if (offset > vbSize) {
        ReportMiss(Miss::VertexBuffer, vsId.index, psId.index, s, [&] {
          return Text("stream %u, offset %u > size %u", s, offset, vbSize);
        });
        return;
      }
      pd.streams[s] = {(field & ~3u) + offset, stride, vbSize - offset};
    } else if (stride && (f0 & 3u) == 3u) {
      // No buffer object, but a fetch constant (e.g. the morph streams 1-5 of chromeSkinning.hlsl, used by the power-up
      // cans): look for its physical address in the guest's physical windows.
      const unsigned phys = f0 & 0x1FFFFFFCu, size = ((f1 >> 2) & 0xFFFFFFu) * 4;
      unsigned addr = 0;
      for (const unsigned cand : {0xE0000000u + phys - 0x1000u, 0xA0000000u + phys, 0xC0000000u + phys})
        if (size && Ptr(cand, size)) {
          addr = cand;
          break;
        }
      if (!addr) {
        missing |= 1u << s;
        continue;
      }
      pd.streams[s] = {addr, stride, size};
    } else {
      missing |= 1u << s;
      continue;
    }
    pd.mask |= 1u << s;
    hd.stride[s] = stride;
  }
  if (missing & 1u) {  // without stream 0 (position) there is nothing to draw
    ReportMiss(Miss::NoPosition, vsId.index, psId.index, di.streams, [&] {
      return Text("streams of the declaration %02X, missing %02X", di.streams, missing);
    });
    return;
  }
  if (missing)
    ReportMiss(Miss::NoStream, vsId.index, psId.index, missing, [&] {
      return Text("streams of the declaration %02X, missing %02X (default values used)", di.streams, missing);
    });
  if (up && (!r3plume::ShaderPorted(false, vsId.index) || !r3plume::ShaderPorted(true, psId.index))) {
    // Not with a substitute shader: a full-screen pass could cover the whole picture.
    ReportMiss(Miss::SubstituteVs, vsId.index, psId.index, 0xFFFF, [&] {
      return Text("DrawIndexedPrimitiveUP dropped: %s not converted", r3plume::ShaderPorted(false, vsId.index) ? "PS" : "VS");
    });
    return;
  }
  if (!r3plume::ShaderPorted(false, vsId.index))
    ReportMiss(Miss::SubstituteVs, vsId.index, psId.index, vsId.index ? 0 : Be32(d + kOffVS), [&] {
      return Text("%s, vertex shader object %08X", vsId.index ? "not converted" : "unknown", Be32(d + kOffVS));
    });
  if (kind == 0 && !r3plume::ShaderPorted(true, psId.index))
    ReportMiss(Miss::SubstitutePs, vsId.index, psId.index, psId.index ? 0 : Be32(d + kOffPS), [&] {
      return Text("%s, pixel shader object %08X", psId.index ? "not converted" : "unknown", Be32(d + kOffPS));
    });
  for (const DeclEl& e : di.els)
    if (!(missing & (1u << e.stream))) hd.slots[e.slot] = 0x80000000u | (e.fmt << 20) | (e.stream << 16) | e.offset;
  if (g_capturing) {  // CaptureDraw has written draw_NNNN and counted it
    pd.captured = g_draw - 1;
    const PendingStream& st = pd.streams[0];
    pd.drawTimeVb.resize(size_t(st.stride) * 4);
    if (!Read(st.addr + (base + 0) * st.stride, pd.drawTimeVb.data(), pd.drawTimeVb.size())) pd.drawTimeVb.clear();
  }

  r3plume::Batch& batch = pd.batch;
  batch.shader = uint32_t(vsId.index);
  batch.pixel = uint32_t(psId.index);
  batch.hud = vsId.role == 4;
  g_missVs = vsId.index;
  g_missPs = psId.index;
  g_textureOfHud = batch.hud;
  for (unsigned i = 0; i < 4 && kind == 0; ++i)
    if ((psId.samplers & (1u << i)) && !(psId.role == 5 && i == 1)) {  // soft particles: scene depth in slot 1 (below)
      const unsigned obj = Be32(d + kOffTex + 4 * i);
      r3plume::XenosTextureInfo rt;
      bool copied = RtTexture(obj, &rt);
#if defined(__PS4__)
      if (copied && batch.hud && AlbumPhoto(rt)) copied = false;  // the address held a render target before
#endif
      if (copied) {  // a render target used as a texture: our copy from its Resolve
        batch.tex[i] = r3plume::ResolvedKey(rt.base);
        if (rt.width == 1280 && rt.height == 720) batch.sceneColor = true;  // copy of the scene (mirrors)
      } else {
        batch.tex[i] = TextureFor(obj);
      }
    }
  g_missVs = g_missPs = -1;
  g_textureOfHud = false;
  // Sampler state from the fetch constants in the device (SetSamplerState changes them): dword 0 bits 10-12 / 13-15 =
  // addressing x / y, dword 3 bits 19-20 / 21-22 / 23-24 = mag / min / mip filter, 25-27 = anisotropy.
  for (unsigned i = 0; i < 4; ++i) {
    const uint32_t f0 = Be32(d + 1152 + 24 * i), f3 = Be32(d + 1152 + 24 * i + 12);
    batch.samp[i] = uint16_t(((f0 >> 10) & 0x3F) | (((f3 >> 19) & 0x1FF) << 6));
  }
  if (psId.role == 5) {  // soft particles: a copy of the scene depth in sampler 1
    batch.tex[1] = r3plume::kSceneDepthTexKey;
    batch.samp[1] = 0x12 | (2u << 10);  // clamp x/y, nearest texel, level 0 only
    batch.softDepth = true;
    ++g_perf.softDraws;
  }
  batch.blend = Be32(d + 10552);  // RB_BLENDCONTROL0 (register shadow in the device)
  // Mirrors (e.g. Glow.vsh + Mirrors.psh): the title draws the scene with a mirrored camera, copies it to a texture,
  // clears EDRAM, puts that texture back on the whole screen (no blending, no depth test) and then draws the real
  // scene. The clear happens inside the Resolve and is not seen here; without it the depth of the reflection hid the
  // real scene. So such a full-screen copy means: clear the depth.
  if (batch.sceneColor && batch.blend == 0x00010001u && !(Be32(d + 10548) & 2u)) batch.clearDepth = true;
  // States from the register shadows in the device (layout as in rex/xenos/register.h):
  //   10556 = RB_COLORCONTROL: bits 0-2 alpha test function, bit 3 alpha test on (sub_82309660)
  //   10548 = RB_DEPTHCONTROL: bit 0 stencil (sub_82309E48), 1 depth test (sub_82309DA0),
  //           2 depth write (sub_82309DE0), 4-6 depth function, 8+ stencil operations
  //   10500 = alpha reference (float, sub_82309B38)
  {
    float ref;
    const uint32_t r = Be32(d + 10500);
    std::memcpy(&ref, &r, 4);
    const uint32_t cc = Be32(d + 10556), func = cc & 7;
    float t = -1.0f;
    if (cc & 8) {
      if (func == 6) t = ref;  // GREATEREQUAL (practically the only one in the title)
      else if (func == 4) t = ref + 1.0f / 512.0f;     // GREATER
      else if (func == 0) t = 2.0f;  // NEVER; no test for the others
    }
    hd.misc[0] = t;
  }
  batch.depthCtl = Be32(d + 10548);
  hd.misc[1] = 2.0f;  // substitute pixel shader: color x 2
  if (kind == 0 && r3plume::ShaderPorted(true, psId.index)) hd.misc[1] += float(ShaderFixes(vsId.index, psId.index));
  if (g_aspectY != 1.0f && IsUi2d(vsId.index, psId.index)) {
    hd.misc[2] = g_aspectY;
    hd.misc[1] = HudElement::Shift(pd.streams[0].addr + base * pd.streams[0].stride + 4);
  }
  // Slots for which the title asks for point sampling when magnifying (R3Tex in the shaders). Soft particles have their
  // own point sampler in slot 1, so it does not matter there.
  uint32_t pointMask = 0;
  for (unsigned i = 0; i < 4; ++i)
    if (((batch.samp[i] >> 6) & 3) == 0) pointMask |= 1u << i;
  // Glowing overlays (additive blending, destination ONE): mip level as on the Xbox 360 in 720p, no anisotropy (R3Tex).
  // Not for the HUD and not for samplers that use level 0 only.
  if (((batch.blend >> 8) & 31) == 1 && batch.blend != 0x00010001u && !batch.hud && ((batch.samp[0] >> 10) & 3) != 2)
    pointMask |= std::clamp(uint32_t(r3plume::SceneScale() * 16.0f + 0.5f), 1u, 255u) << 4;
  hd.misc[3] = float(pointMask);

  // Constant blocks: b0 = c0-c255 of the vertex shader plus our header, b1 = c0-c255 of the pixel shader. ResolveDraw
  // fills in r3Base (start of the streams) at Present.
  batch.constOffset = uint32_t(g_frame.consts.size());
  g_frame.consts.resize(g_frame.consts.size() + r3plume::kVsConstBytes);
  unsigned char* cb = g_frame.consts.data() + batch.constOffset;
  SwapCopy(cb, d + 1920, r3plume::kHeaderOffset);
  std::memset(cb + r3plume::kHeaderOffset, 0, r3plume::kVsConstBytes - r3plume::kHeaderOffset);
  std::memcpy(cb + r3plume::kHeaderOffset, &hd, sizeof(hd));
  batch.psOffset = PixelConsts(d);
  g_pending.push_back(std::move(pd));
}

// Indices of a fan or strip -> triangle list (4 = already a list). 0xFFFF starts a new one; degenerate triangles are
// left out.
void ToList(unsigned prim, const uint32_t* in, size_t n, std::vector<uint32_t>& out) {
  out.clear();
  if (prim == 4) {
    out.assign(in, in + n - n % 3);
    return;
  }
  size_t i = 0;
  while (i < n) {
    size_t e = i;
    while (e < n && in[e] != 0xFFFFu) ++e;
    const uint32_t* v = in + i;
    const size_t m = e - i;
    for (size_t k = 0; k + 2 < m; ++k) {
      uint32_t a, b, c;
      if (prim == 5) {
        a = v[0], b = v[k + 1], c = v[k + 2];
      } else {
        a = (k & 1) ? v[k + 1] : v[k];
        b = (k & 1) ? v[k] : v[k + 1];
        c = v[k + 2];
      }
      if (a == b || b == c || a == c) continue;
      out.push_back(a);
      out.push_back(b);
      out.push_back(c);
    }
    i = e + 1;
  }
}

// Batch::glass of a rectangle that is blended but writes depth: a reflecting floor. `consts` begins with matMVP.
void FindGlass(const PendingDraw& pd, const std::vector<unsigned short>& indices, const unsigned char* consts, float (&glass)[3]) {
  const PendingStream& st = pd.streams[0];
  if (!(pd.mask & 1u) || st.stride < 12) return;
  float m[16];
  std::memcpy(m, consts, sizeof(m));
  double clip[6][4];
  for (int i = 0; i < 6; ++i) {
    const unsigned addr = st.addr + (pd.base + indices[i]) * st.stride;
    const unsigned char* v = pd.Frozen(addr, 12);
    if (!v && !(v = Ptr(addr, 12))) return;
    double p[4] = {0, 0, 0, 1};
    for (int c = 0; c < 3; ++c) p[c] = std::bit_cast<float>(Be32(v + 4 * c));
    for (int r = 0; r < 4; ++r) clip[i][r] = m[4 * r] * p[0] + m[4 * r + 1] * p[1] + m[4 * r + 2] * p[2] + m[4 * r + 3];
  }
  // The plane n through the first triangle, n * (x, y, z, w) = 0. All of it is made in clip space, so corners behind the
  // camera are no problem.
  const auto minor = [&](int a, int b, int c) {
    const auto &p = clip[0], &q = clip[1], &r = clip[2];
    return p[a] * (q[b] * r[c] - q[c] * r[b]) - p[b] * (q[a] * r[c] - q[c] * r[a]) + p[c] * (q[a] * r[b] - q[b] * r[a]);
  };
  const double n[4] = {minor(1, 2, 3), -minor(0, 2, 3), minor(0, 1, 3), -minor(0, 1, 2)};
  if (std::abs(n[2]) < 1e-9 * (std::abs(n[0]) + std::abs(n[1]) + std::abs(n[3]))) return;  // seen from the side
  for (int i = 3; i < 6; ++i) {  // the second triangle has to lie in it
    double sum = 0, size = 0;
    for (int c = 0; c < 4; ++c) sum += n[c] * clip[i][c], size += std::abs(n[c] * clip[i][c]);
    if (std::abs(sum) > 1e-5 * size) return;
  }
  glass[0] = float(-n[0] / n[2]);
  glass[1] = float(-n[1] / n[2]);
  glass[2] = float(-n[3] / n[2]);
}

void ResolveDraw(ResolveCtx& rc, const PendingDraw& pd) {
  if (pd.batch.kind >= 2) {  // shadow pass, place of the anti-aliasing, Resolve: no geometry
    rc.frame.batches.push_back(pd.batch);
    return;
  }
  if (!pd.upVerts.empty()) {  // DrawPrimitiveUP: strip of the vertices copied at the draw
    if (rc.frame.verts.size() + pd.upVerts.size() > kMaxVertWords) {
      ReportMiss(Miss::Overflow, int(pd.batch.shader), int(pd.batch.pixel), 1, [] { return std::string("movie"); });
      return;
    }
    const uint32_t vbase = rc.frame.dynamicBase + uint32_t(rc.frame.verts.size() * 4);
    rc.frame.verts.insert(rc.frame.verts.end(), pd.upVerts.begin(), pd.upVerts.end());
    unsigned char* cb = rc.frame.consts.data() + pd.batch.constOffset;
    std::memcpy(cb + r3plume::kHeaderOffset + offsetof(r3plume::DrawHeader, base), &vbase, 4);
    r3plume::Batch batch = pd.batch;
    batch.firstIndex = uint32_t(rc.frame.indices.size());
    batch.indexCount = pd.count;
    if (!pd.upIndices.empty()) {  // DrawIndexedPrimitiveUP
      static std::vector<uint32_t> li;
      ToList(pd.prim, pd.upIndices.data(), pd.upIndices.size(), li);
      rc.frame.indices.insert(rc.frame.indices.end(), li.begin(), li.end());
      batch.indexCount = uint32_t(li.size());
    } else {
      for (uint32_t t = 0; t < pd.count / 3; ++t) {
        const bool odd = t & 1;
        rc.frame.indices.push_back(odd ? t + 1 : t);
        rc.frame.indices.push_back(odd ? t : t + 1);
        rc.frame.indices.push_back(t + 2);
      }
    }
    rc.frame.batches.push_back(batch);
    return;
  }
  static std::vector<unsigned short> ind;
  unsigned lo = 0xFFFFFFFFu, hi = 0;
  if (pd.autoIndex) {  // DrawVertices: triangles of the vertices 0 .. count - 1 (from base)
    ind.clear();
    const unsigned n = pd.count;
    auto tri = [](unsigned a, unsigned b, unsigned c) {
      ind.push_back((unsigned short)a);
      ind.push_back((unsigned short)b);
      ind.push_back((unsigned short)c);
    };
    if (pd.prim == 4) {
      for (unsigned i = 0; i + 2 < n; i += 3) tri(i, i + 1, i + 2);
    } else if (pd.prim == 5) {
      for (unsigned i = 1; i + 1 < n; ++i) tri(0, i, i + 1);
    } else if (pd.prim == 6) {
      for (unsigned i = 0; i + 2 < n; ++i) (i & 1) ? tri(i + 1, i, i + 2) : tri(i, i + 1, i + 2);
    } else if (pd.prim == 13) {
      for (unsigned i = 0; i + 3 < n; i += 4) {
        tri(i, i + 1, i + 2);
        tri(i, i + 2, i + 3);
      }
    }
    if (ind.empty()) {
      ReportMiss(Miss::Primitive, int(pd.batch.shader), int(pd.batch.pixel), pd.prim, [&] {
        return Text("DrawVertices, type %u, count %u: no triangles", pd.prim, pd.count);
      });
      return;
    }
    lo = 0;
    hi = n - 1;
  } else {
    static std::vector<uint32_t> raw, li;
    const unsigned char* ip = pd.Frozen(pd.ibAddr + pd.start * 2, size_t(pd.count) * 2);
    if (!ip) ip = Ptr(pd.ibAddr + pd.start * 2, size_t(pd.count) * 2);
    if (!ip) {
      ReportMiss(Miss::IndexRange, int(pd.batch.shader), int(pd.batch.pixel), 0, [&] {
        return Text("address %08X + %u", pd.ibAddr, pd.start * 2);
      });
      return;
    }
    if (pd.prim == 4 && pd.count >= 3) {  // lists (nearly everything): byte swap and range in one pass
      const size_t n = pd.count - pd.count % 3;
      ind.resize(n);
      unsigned short* const dst = ind.data();
      unsigned short mn = 0xFFFF, mx = 0;
      for (size_t i = 0; i < n; ++i) {
        unsigned short x;
        std::memcpy(&x, ip + 2 * i, 2);
        x = static_cast<unsigned short>((x >> 8) | (x << 8));
        dst[i] = x;
        mn = x < mn ? x : mn;
        mx = x > mx ? x : mx;
      }
      lo = mn;
      hi = mx;
    } else {
      raw.resize(pd.count);
      for (unsigned i = 0; i < pd.count; ++i) raw[i] = uint32_t((ip[2 * i] << 8) | ip[2 * i + 1]);
      ToList(pd.prim, raw.data(), raw.size(), li);
      if (li.empty()) {
        ReportMiss(Miss::Primitive, int(pd.batch.shader), int(pd.batch.pixel), pd.prim | 0x100, [&] {
          return Text("DrawIndexed, type %u, count %u: no triangles", pd.prim, pd.count);
        });
        return;
      }
      ind.resize(li.size());
      for (size_t i = 0; i < li.size(); ++i) {
        const unsigned short x = static_cast<unsigned short>(li[i]);
        ind[i] = x;
        lo = x < lo ? x : lo;
        hi = x > hi ? x : hi;
      }
    }
  }
  const unsigned first = pd.base + lo, last = pd.base + hi;
  uint32_t bases[8] = {};
  uint64_t meshKey = 0;
  for (unsigned s = 0; s < 8; ++s) {
    if (!(pd.mask & (1u << s))) continue;
    const PendingStream& st = pd.streams[s];
    if ((last + 1) * st.stride > st.size) {
      ReportMiss(Miss::VertexRange, int(pd.batch.shader), int(pd.batch.pixel), s, [&] {
        return Text("stream %u: vertices %u-%u x %u bytes > %u bytes", s, first, last, st.stride, st.size);
      });
      if (s == 0) return;
      // Additional streams (morphing in chromeSkinning.hlsl) can be left over from an earlier, smaller model. The Xbox
      // 360 GPU draws on; dropping the draw made objects vanish. Missing vertices are zeros, not the memory behind the
      // buffer: 0 x NaN is NaN on a PC but 0 on the Xenos.
      const size_t w0 = rc.frame.verts.size(), n = size_t(last - first + 1) * st.stride;
      if (w0 + n / 4 + 1 > kMaxVertWords) return;
      rc.frame.verts.resize(w0 + (n + 3) / 4, 0u);
      const size_t from = size_t(first) * st.stride;
      const size_t have = st.size > from ? std::min<size_t>(st.size - from, n) & ~size_t(3) : 0;
      const unsigned char* frozen = have ? pd.Frozen(unsigned(st.addr + from), have) : nullptr;
      if (have)
        if (const unsigned char* src = frozen ? frozen : Ptr(unsigned(st.addr + from), have)) SwapCopy(rc.frame.verts.data() + w0, src, have);
      rc.vertBytes += n;
      bases[s] = rc.frame.dynamicBase + uint32_t(w0 * 4);
      continue;
    }
    uint32_t v0;
    uint64_t mesh = 0;
    const size_t bytes = size_t(last - first + 1) * st.stride;
    // Quads of the HUD are always copied: the health bars get a correction (health_bar.h).
    const bool hudQuads = s == 0 && pd.batch.hud && st.stride == sizeof(r3plume::HudVertex) && last - first < 256;
    if (const unsigned char* frozen = pd.Frozen(st.addr + first * st.stride, bytes)) {
      const size_t w0 = rc.frame.verts.size();
      if (w0 + bytes / 4 + 1 > kMaxVertWords) return;
      rc.frame.verts.resize(w0 + (bytes + 3) / 4, 0u);
      SwapCopy(rc.frame.verts.data() + w0, frozen, bytes & ~size_t(3));
      rc.vertBytes += bytes;
      bases[s] = rc.frame.dynamicBase + uint32_t(w0 * 4);
    } else if (!hudQuads && StaticStream(rc, st, &v0, &mesh)) {
      if (s == 0) meshKey = mesh;
      bases[s] = v0 + first * st.stride;
      rc.reusedBytes += uint64_t(last - first + 1) * st.stride;
    } else if (!VertRange(rc, st, first, last, &bases[s])) {
      ReportMiss(Miss::Overflow, int(pd.batch.shader), int(pd.batch.pixel), 0, [&] {
        return Text("%u bytes of vertices did not fit", (last - first + 1) * st.stride);
      });
      return;
    }
    if (hudQuads)
      r3plume::FixHealthBar(reinterpret_cast<r3plume::HudVertex*>(rc.frame.verts.data() + (bases[s] - rc.frame.dynamicBase) / 4),
                            last - first + 1);
  }
  unsigned char* cb = rc.frame.consts.data() + pd.batch.constOffset;
  std::memcpy(cb + r3plume::kHeaderOffset + offsetof(r3plume::DrawHeader, base), bases, sizeof(bases));
  // Capture: live_NNNN.data = [4 vertices of stream 0 at the draw][the same at Present], as in guest memory.
  if (!g_liveDir.empty() && pd.captured >= 0 && !pd.drawTimeVb.empty()) {
    std::vector<unsigned char> now(pd.drawTimeVb.size());
    if (Read(pd.streams[0].addr + pd.base * pd.streams[0].stride, now.data(), now.size())) {
      std::vector<unsigned char> both(pd.drawTimeVb);
      both.insert(both.end(), now.begin(), now.end());
      char name[64];
      std::snprintf(name, sizeof(name), "live_%04d.data", pd.captured);
      Save(g_liveDir / name, both.data(), both.size());
    }
  }
  r3plume::Batch batch = pd.batch;
  if (ind.size() == 6 && batch.kind == 0 && !batch.hud && batch.blend != 0x00010001u && (batch.depthCtl & 6) == 6)
    FindGlass(pd, ind, cb, batch.glass);
  batch.firstIndex = uint32_t(rc.frame.indices.size());
  batch.indexCount = uint32_t(ind.size());
  batch.mesh = pd.base == 0 ? meshKey : 0;
  const size_t i0 = rc.frame.indices.size();
  rc.frame.indices.resize(i0 + ind.size());
  uint32_t* io = rc.frame.indices.data() + i0;
  for (size_t i = 0; i < ind.size(); ++i) io[i] = pd.base + ind[i] - first;
  rc.frame.batches.push_back(batch);
}

// True once the renderer draws into the game window. Nothing else does then: the null GPU backend has no presenter.
std::atomic<bool> g_plumeOwnsWindow{false};

void LivePresentImpl() {
  static void* const target = r3port::GameWindow();
  g_plumeOwnsWindow.store(target != nullptr);
  r3plume::Start(target);
  g_frame.aspectY = g_aspectY;
  g_frame.aspectWide = r3port::AspectWide();
  AspectOnPresent();  // for the next frame
  const auto t0 = std::chrono::steady_clock::now();
  ResolveCtx rc;
  rc.frame = std::move(g_frame);
  g_texChecked.clear();
  g_lastPsOff = 0xFFFFFFFFu;
  BeginResolveFrame();
  for (const PendingDraw& pd : g_pending) ResolveDraw(rc, pd);
  g_pending.clear();
  g_perf.hashedBytes += rc.hashedBytes;
  g_perf.staticUpBytes += rc.staticUpBytes;
  g_perf.vertBytes += rc.vertBytes;
  g_perf.reusedBytes += rc.reusedBytes;
  g_perf.resolveSec += std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
  if (!Read(kLevelName, rc.frame.level, sizeof(rc.frame.level) - 1)) rc.frame.level[0] = 0;
  static uint32_t clearLogged = 0;  // what the frame really starts with, after all its clears
  if (g_clearSeen && (rc.frame.clearColor & 0xFFFFFFu) != clearLogged) {
    clearLogged = rc.frame.clearColor & 0xFFFFFFu;
    REXLOG_INFO("R3PLUME scene clear color {:08X} (level {})", rc.frame.clearColor, rc.frame.level);
  }
  r3plume::SubmitFrame(std::move(rc.frame));
  g_liveDir.clear();
  g_frame = r3plume::TakeFrame();
  g_clearSeen = false;
}

void LivePresent() {
  MissedOnPresent();
  ResolveLogOnPresent();
  {
    HookTimer timer(g_perf.presentSec);
    LivePresentImpl();
  }
  PerfOnPresent();
}
}  // namespace

// --- Gamma curve of the title ------------------------------------------------------------------------------
// D3D loads a gamma ramp into the display output (registers DC_LUT_*) with two functions:
//   sub_82333010(dev, D3DPWLGAMMA*)   3 x 128 pairs (base, delta) of u16
//   sub_82332F20(dev, D3DGAMMARAMP*)  3 x 256 values of u16
// r4 = 0 means the default. The ramp goes to the renderer (r3_present.hlsl).
namespace {
void OnGammaRamp(unsigned ramp, bool pwl) {
  if (!ramp) {
    r3plume::SetGammaRamp(pwl, nullptr);
    REXLOG_INFO("R3PLUME gamma ramp {}: default", pwl ? "PWL" : "256");
    return;
  }
  uint16_t v[768];
  if (!Read(ramp, v, sizeof(v))) return;
  for (auto& x : v) x = static_cast<uint16_t>((x >> 8) | (x << 8));
  r3plume::SetGammaRamp(pwl, v);
  REXLOG_INFO("R3PLUME gamma ramp {}: R[0..3] {:04X} {:04X} {:04X} {:04X}, R[last] {:04X}", pwl ? "PWL" : "256",
              v[0], v[1], v[2], v[3], v[pwl ? 254 : 255]);
}
}  // namespace

void LiveDraw(PPCContext& c) { LiveDrawCommon(c.r3.u32, c.r4.u32, c.r5.u32, c.r6.u32, c.r7.u32, true); }
void LiveDrawVertices(PPCContext& c) { LiveDrawCommon(c.r3.u32, c.r4.u32, c.r5.u32, 0, c.r6.u32, false); }

void HookGammaPwl(PPCContext& ctx) { OnGammaRamp(ctx.r4.u32, true); }
void HookGamma256(PPCContext& ctx) { OnGammaRamp(ctx.r4.u32, false); }

// --- Work the title does only for a real GPU ---------------------------------------------------------------
// 1) sub_8232A0A8(device, fence): D3D spins until the GPU has passed the fence of a resource (Lock of the HUD vertex
// buffer); this was 9% of a frame. With the native renderer nothing reads the buffers after Present, because they are
// copied there. So a resource whose fence is older than the first draw of the current frame can be overwritten at once.
// Device + 11036 is the current fence.
std::atomic<uint64_t> g_frameFence{0};  // bit 32 = something was drawn in this frame, bits 0-31 = fence

void NoteDrawFence(uint32_t dev) {
  if (g_frameFence.load(std::memory_order_relaxed)) return;
  if (const unsigned char* p = DevPtr(dev)) g_frameFence.store((1ull << 32) | Be32(p + 11036), std::memory_order_release);
}

// A buffer that was used in this frame and that the title wants to overwrite already (e.g. two HUD buffers in turn, but
// more flushes than that in one frame). Waiting would not help: our draws never reach the GPU queue (3 below), so the
// fence would not pass and the title would hang for 500 ms. The pending draws get a copy of the buffer instead.
// Textures are decoded at the draw and need nothing.
// Resource: word 0 bits 0-3 type (1 vertices, 2 indices), +24 address, +28 size.
void FreezeResource(uint32_t res) {
  const unsigned char* h = Ptr(res, 32);
  const uint32_t type = h ? Be32(h) & 15u : 0;
  if (type != 1 && type != 2) return;
  const uint32_t addr = Be32(h + 24) & ~3u;
  const uint32_t size = type == 1 ? ((Be32(h + 28) >> 2) & 0xFFFFFFu) * 4 : Be32(h + 28);
  const unsigned char* src = size && size <= (64u << 20) ? Ptr(addr, size) : nullptr;
  if (!src) return;
  std::shared_ptr<const Snapshot> snap;
  int draws = 0;
  for (PendingDraw& pd : g_pending) {
    auto uses = [&](unsigned a) { return a >= addr && a - addr < size && !pd.Frozen(a, 1); };
    bool hit = !pd.autoIndex && pd.ibAddr && uses(pd.ibAddr);
    for (unsigned s = 0; s < 8 && !hit; ++s) hit = (pd.mask & (1u << s)) && uses(pd.streams[s].addr);
    if (!hit) continue;
    if (!snap) {
      auto n = std::make_shared<Snapshot>();
      n->addr = addr;
      n->data.assign(src, src + size);
      snap = std::move(n);
    }
    pd.snaps.push_back(snap);
    ++draws;
  }
  static int logs = 0;
  if (draws && logs < 20) {
    ++logs;
    REXLOG_INFO("R3PLUME buffer {:08X} ({} KB) reused within one frame, copied for {} draws", addr, size / 1024, draws);
  }
}
bool SkipXenosDraw();

REX_EXTERN(__imp__sub_8232A0A8);
REX_HOOK_RAW(sub_8232A0A8) {
  if (g_plumeOwnsWindow.load(std::memory_order_relaxed)) {
    if (const unsigned char* p = Ptr(ctx.r3.u32 + 11036, 4)) {
      const uint32_t now = Be32(p), fence = ctx.r4.u32;
      const uint64_t first = g_frameFence.load(std::memory_order_acquire);
      if (first == 0 || now - fence > now - uint32_t(first)) return;
      if (fence && ctx.r6.u32 && !(ctx.r7.u32 & 0xFF) && SkipXenosDraw()) {  // r6 = resource, r7 = 0: not the command buffer
        FreezeResource(ctx.r6.u32);
        return;
      }
    }
  }
  __imp__sub_8232A0A8(ctx, base);
}

// 2) Controller: every XamInputGetState / XamInputSetState of the runtime wakes the window thread and waits for it (11%
// of a frame together). XInputSetState with the same value as before is skipped (refreshed every 50 ms while vibrating,
// else every 500 ms). A result of XInputGetState is valid for 4 ms, so up to 250 FPS every frame still reads the
// controller; "no controller" is valid for 500 ms.
struct PadCache {
  std::chrono::steady_clock::time_point readAt{}, writeAt{};
  unsigned char state[16] = {};
  uint32_t readResult = 0, writeResult = 0, vibration = 0;
  bool readValid = false, writeValid = false;
};
PadCache g_pads[4];
std::mutex g_padMu;

REX_EXTERN(__imp__sub_822FF648);
REX_HOOK_RAW(sub_822FF648) {  // XInputGetState(r3 user, r4 XINPUT_STATE: 16 bytes)
  const uint32_t user = ctx.r3.u32, addr = ctx.r4.u32;
  unsigned char* out = r3port::g_plumeOn && user < 4 ? const_cast<unsigned char*>(Ptr(addr, 16)) : nullptr;
  if (!out) {
    __imp__sub_822FF648(ctx, base);
    return;
  }
  const auto now = std::chrono::steady_clock::now();
  {
    std::lock_guard<std::mutex> l(g_padMu);
    const PadCache& c = g_pads[user];
    if (c.readValid && now - c.readAt < std::chrono::milliseconds(c.readResult == 0 ? 4 : 500)) {
      if (c.readResult == 0) std::memcpy(out, c.state, 16);
      ctx.r3.u64 = c.readResult;
      return;
    }
  }
  __imp__sub_822FF648(ctx, base);
  std::lock_guard<std::mutex> l(g_padMu);
  PadCache& c = g_pads[user];
  c.readResult = ctx.r3.u32;
  if (c.readResult == 0) {
    const uint16_t buttons = r3plume::scene_skip::Buttons(user, uint16_t(out[4] << 8 | out[5]));
    out[4] = uint8_t(buttons >> 8);
    out[5] = uint8_t(buttons);
  }
  if (c.readResult == 0) std::memcpy(c.state, out, 16);
  c.readAt = now;
  c.readValid = true;
}

REX_EXTERN(__imp__sub_822FF658);
REX_HOOK_RAW(sub_822FF658) {  // XInputSetState(r3 user, r4 XINPUT_VIBRATION: 2 x u16)
  const uint32_t user = ctx.r3.u32;
  const unsigned char* in = r3port::g_plumeOn && user < 4 ? Ptr(ctx.r4.u32, 4) : nullptr;
  if (!in) {
    __imp__sub_822FF658(ctx, base);
    return;
  }
  const uint32_t value = Be32(in);
  const auto now = std::chrono::steady_clock::now();
  {
    std::lock_guard<std::mutex> l(g_padMu);
    const PadCache& c = g_pads[user];
    if (c.writeValid && c.vibration == value && now - c.writeAt < std::chrono::milliseconds(value ? 50 : 500)) {
      ctx.r3.u64 = c.writeResult;
      return;
    }
  }
  __imp__sub_822FF658(ctx, base);
  std::lock_guard<std::mutex> l(g_padMu);
  PadCache& c = g_pads[user];
  c.vibration = value;
  c.writeResult = ctx.r3.u32;
  c.writeAt = now;
  c.writeValid = true;
}

void HookPresent(PPCContext&) {
  CaptureOnPresent();
  LivePresent();
  g_frameFence.store(0, std::memory_order_release);  // everything of this frame has been copied
  ++g_memoFrame;
  FixesOnPresent();
  r3host::NextFrame();
}
// The title runs through a scene (scene_skip.h): this picture is not drawn. New textures stay for the next one. Without the
// title's own Present it does not wait for the display either.
void LeaveOutFrame() {
  g_pending.clear();
  g_frame.consts.clear();
  g_lastPsOff = 0xFFFFFFFFu;
  g_texChecked.clear();
  g_clearSeen = false;
  g_resolveSeq.clear();
  g_frameFence.store(0, std::memory_order_release);
  ++g_memoFrame;
  r3host::NextFrame();
}
// Four functions of the title for particles (821D3DB8, 821D4098, 821D4808, 821D4AA8: e.g. the falling snow of mount_50)
// set no vertex shader and no declaration, unlike their sibling 821D3A50. They draw with what the draw before has left
// behind. After a character this is skinning.hlsl, which takes the coordinates of the next flakes for bone numbers and
// weights: dark streaks across the whole picture. Here they get what 821D3A50 sets, for the time of the draw.
class ParticleShader {
 public:
  explicit ParticleShader(uint32_t dev) {
    constexpr uint32_t kVs = 0x829A3ED4, kDecl = 0x829A42D4;  // the title's 1t_d.vsh and position, color, uv (24 bytes)
    auto* d = const_cast<unsigned char*>(DevPtr(dev));
    if (!d || d[12904] * 4 != 24) return;
    const DeclInfo& now = DeclLookup(Be32(d + kOffDecl));
    if (std::none_of(now.els.begin(), now.els.end(), [](const DeclEl& e) { return e.stream == 0 && e.offset >= 24; })) return;
    const unsigned char *vs = Ptr(kVs, 4), *decl = Ptr(kDecl, 4);
    if (!vs || !decl || !Be32(vs) || !DeclLookup(Be32(decl)).ok) return;
    d_ = d;
    std::memcpy(vs_, d + kOffVS, 4);
    std::memcpy(decl_, d + kOffDecl, 4);
    std::memcpy(uv_, d + kUvOffset, 16);
    std::memcpy(d + kOffVS, vs, 4);
    std::memcpy(d + kOffDecl, decl, 4);
    std::memset(d + kUvOffset, 0, 16);
  }
  ~ParticleShader() {
    if (!d_) return;
    std::memcpy(d_ + kOffVS, vs_, 4);
    std::memcpy(d_ + kOffDecl, decl_, 4);
    std::memcpy(d_ + kUvOffset, uv_, 16);
  }
  ParticleShader(const ParticleShader&) = delete;
  ParticleShader& operator=(const ParticleShader&) = delete;

 private:
  static constexpr unsigned kUvOffset = 1920 + 10 * 16;  // c10 of the vertex shader: added to the coordinates
  unsigned char* d_ = nullptr;
  unsigned char vs_[4], decl_[4], uv_[16];
};

void HookDrawIndexed(PPCContext& ctx) {
  NoteDrawFence(ctx.r3.u32);
  const ParticleShader particles(ctx.r3.u32);
  CaptureDraw(ctx, "DrawIndexed");
  LiveDraw(ctx);
}
void HookDrawVertices(PPCContext& ctx) {
  NoteDrawFence(ctx.r3.u32);
  CaptureDraw(ctx, "DrawVertices");
  LiveDrawVertices(ctx);
}
void HookDrawUP(PPCContext& ctx) {
  NoteDrawFence(ctx.r3.u32);
  CaptureDraw(ctx, "DrawPrimitiveUP");
  LiveDrawPrimUP(ctx);
}
void HookDrawIndexedUP(PPCContext& ctx) {
  NoteDrawFence(ctx.r3.u32);
  CaptureDraw(ctx, "DrawIndexedPrimitiveUP");
  LiveDrawUP(ctx);
}

// 3) sub_823266E0 / sub_823262C8 turn the state into Xenos commands (9% of a frame) that the null GPU backend would
// only skip, and the title waits for room in that queue. The hooks read the device before this stage, so it is left
// out. The fields it writes (10528-10536, 10560, 10580, 11069-11072, 12256-12272, 13076, the command buffer, the format
// in 10372) are not used here. Clear, Resolve, the UP draws and Present stay as they are.
bool SkipXenosDraw() { return g_plumeOwnsWindow.load(std::memory_order_relaxed); }

extern void R3hdUltrawideBefore823266E0(PPCContext& ctx);
extern void R3hdUltrawideBefore823262C8(PPCContext& ctx);
REX_EXTERN(__imp__sub_823266E0);
REX_HOOK_RAW(sub_823266E0) {
  R3hdUltrawideBefore823266E0(ctx);
  if (g_plumeOn) HookDrawIndexed(ctx);
  if (!SkipXenosDraw()) __imp__sub_823266E0(ctx, base);
}
REX_EXTERN(__imp__sub_823262C8);
REX_HOOK_RAW(sub_823262C8) {
  R3hdUltrawideBefore823262C8(ctx);
  if (g_plumeOn) HookDrawVertices(ctx);
  if (!SkipXenosDraw()) __imp__sub_823262C8(ctx, base);
}

REX_EXTERN(__imp__sub_82325150);
REX_HOOK_RAW(sub_82325150) {
  if (g_plumeOn) OnClear(ctx);
  __imp__sub_82325150(ctx, base);
}

// Elements of the HUD, see HudElement.
#define R3_HUD_ELEMENT(sub, edge)    \
  REX_EXTERN(__imp__##sub);          \
  REX_HOOK_RAW(sub) {                \
    const HudElement element(edge);  \
    __imp__##sub(ctx, base);         \
  }
R3_HUD_ELEMENT(sub_821A0128, HudElement::kTop)      // score and Combo Meter
R3_HUD_ELEMENT(sub_821E4F10, HudElement::kBottom)   // Rayman's health
R3_HUD_ELEMENT(sub_821E5C20, HudElement::kByPlace)  // health of a boss

// The other hooks read their arguments and then call the original function.
#define R3_HOOK_ENTRY(sub, hook)   \
  REX_EXTERN(__imp__##sub);        \
  REX_HOOK_RAW(sub) {              \
    if (g_plumeOn) hook(ctx);      \
    __imp__##sub(ctx, base);       \
  }
REX_EXTERN(__imp__sub_82323978);
REX_HOOK_RAW(sub_82323978) {
  if (g_plumeOn) {
    if (!r3plume::scene_skip::BeforePresent()) {
      LeaveOutFrame();
      return;
    }
    if (r3plume::scene_skip::Skipping()) g_pending.clear();  // dark, only with the hint
    HookPresent(ctx);
  } else {
    PerfOnEmulatedPresent();
  }
  __imp__sub_82323978(ctx, base);
}
extern bool R3hdSkipNoSmoothingDraw();
#if defined(__PS4__)
// Event 862 of the title is the photo for the album (Cross, then "Yes"): the next picture is the one to keep.
REX_EXTERN(__imp__sub_82241BC8);
REX_HOOK_RAW(sub_82241BC8) {
  uint32_t event = 0;
  std::memcpy(&event, base + uint32_t(ctx.r4.u32 - 8), 4);
  if (__builtin_bswap32(event) == 862) rex::r3hd_ps4_photo::RequestCapture();
  __imp__sub_82241BC8(ctx, base);
}
#endif
R3_HOOK_ENTRY(sub_82333010, HookGammaPwl)
R3_HOOK_ENTRY(sub_82332F20, HookGamma256)
R3_HOOK_ENTRY(sub_82325CA0, HookDrawUP)
REX_EXTERN(__imp__sub_82326228);
REX_HOOK_RAW(sub_82326228) {
  if (g_plumeOn) {
    HookDrawIndexedUP(ctx);
    __imp__sub_82326228(ctx, base);
  } else if (!R3hdSkipNoSmoothingDraw()) {
    __imp__sub_82326228(ctx, base);
  }
}
R3_HOOK_ENTRY(sub_823283A8, LiveResolve)
