// The native renderer: draws the frames that guest_hooks.cpp collects, with Direct3D 12 or Vulkan through Plume.
//
// Vertices and pixels are computed by the title's own shaders, converted from the user's files to shader model 6
// (port_game_shaders.py). Per draw: guest vertices in r3Verts (root SRV t8), constants in b0 (vertex) and b1 (pixel),
// textures of samplers 0-3. Depth is D32 with an ordinary LESS_EQUAL test, because the title uses normal depth (near =
// small z/w).
//
// All of this runs on one thread of its own (ThreadMain). It waits for the GPU after every frame, so upload buffers can
// be reused without further bookkeeping.

#include "ambient_occlusion.h"
#include "scene_skip.h"
#include "shadow_area.h"
#include "texture_replacement.h"
#include "baked_occlusion.h"
#include "block_compression.h"
#include "frame_generation.h"
#include "gpu_backend.h"
#include "own_shaders.h"
#include "platform.h"
#include "renderer.h"
#include "title_shaders.h"
#include "worker_pool.h"

#include "app_bridge.h"

#include <algorithm>

#include <atomic>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <string>
#include <memory>
#include <mutex>
#include <thread>
#include <array>
#include <unordered_map>
#include <utility>
#include <vector>

#include <rex/logging.h>

#include "plume_render_interface.h"
#include "smaa/Textures/AreaTex.h"
#include "smaa/Textures/SearchTex.h"

// 1: the gamma table of the final pass is a constant buffer in the set of the picture (r3_present.hlsl, with the same
// define). PlayStation 4 only, where the root descriptor of that pass does not work; 1 on another system is for tests.
#ifndef R3_PRESENT_TABLE_IN_SET
#ifdef __PS4__
#define R3_PRESENT_TABLE_IN_SET 1
#else
#define R3_PRESENT_TABLE_IN_SET 0
#endif
#endif

#ifdef __PS4__
#include <rex/input/ps4/r3hd_ps4_photo.h>
#endif

namespace r3plume {
namespace {

using namespace plume;

// What took time in the current frame of the renderer thread (hitch log in Draw).
struct FrameCost {
  double pipeMs = 0, uploadMs = 0, decodeMs = 0;  // decodeMs: the part of uploadMs on the worker threads
  int pipes = 0, uploads = 0;
  uint32_t largestW = 0, largestH = 0;  // the largest texture of the frame
} g_cost;
double MsSince(std::chrono::steady_clock::time_point t) {
  return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t).count();
}

#ifdef __SWITCH__
extern "C" __attribute__((weak)) void RexSwitchPerfCount(unsigned id);
extern "C" __attribute__((weak)) void RexSwitchPerfResolution(unsigned ancho, unsigned alto);
#endif

std::atomic<uint32_t> g_osdFpsX10{0};
std::atomic<uint32_t> g_osdInternalW{1280};
std::atomic<uint32_t> g_osdInternalH{720};
std::atomic<bool> g_lastSoftDepthCopy{false};

bool PlumeOsdEnabled() {
  static const bool on = [] {
    const char* v = std::getenv("R3HD_PLUME_OSD");
    return v && (std::strcmp(v, "1") == 0 || std::strcmp(v, "on") == 0 || std::strcmp(v, "true") == 0);
  }();
  return on;
}

// Lightweight optional built-in FPS + internal-resolution OSD (R3HD_PLUME_OSD=1, disabled by default).
// Renders crisp 5x7 bitmap digits using imWhite solid quads via RenderHostOverlay (zero textures/shaders).
r3port::OverlayFrame BuildPlumeOsd(uint32_t outW, uint32_t outH) {
  r3port::OverlayFrame f;
  f.width = float(outW);
  f.height = float(outH);
  f.pixelW = outW;
  f.pixelH = outH;
  if (!outW || !outH) return f;
  const uint32_t fps10 = g_osdFpsX10.load(std::memory_order_relaxed);
  const uint32_t iw = g_osdInternalW.load(std::memory_order_relaxed);
  const uint32_t ih = g_osdInternalH.load(std::memory_order_relaxed);
  char text[48];
  std::snprintf(text, sizeof(text), "%u.%u FPS %ux%u", fps10 / 10u, fps10 % 10u, iw, ih);
  static auto glyph = [](char c, uint8_t rows[7]) {
    static const uint8_t kDig[10][7] = {
        {0x0E,0x11,0x13,0x15,0x19,0x11,0x0E}, {0x04,0x0C,0x04,0x04,0x04,0x04,0x0E},
        {0x0E,0x11,0x01,0x02,0x04,0x08,0x1F}, {0x1E,0x01,0x01,0x0E,0x01,0x01,0x1E},
        {0x02,0x06,0x0A,0x12,0x1F,0x02,0x02}, {0x1F,0x10,0x1E,0x01,0x01,0x11,0x0E},
        {0x0E,0x10,0x1E,0x11,0x11,0x11,0x0E}, {0x1F,0x01,0x02,0x04,0x08,0x08,0x08},
        {0x0E,0x11,0x11,0x0E,0x11,0x11,0x0E}, {0x0E,0x11,0x11,0x0F,0x01,0x02,0x0C}};
    std::memset(rows, 0, 7);
    if (c >= '0' && c <= '9') { std::memcpy(rows, kDig[c - '0'], 7); return; }
    if (c == '.') { rows[5] = 0x04; rows[6] = 0x04; return; }
    if (c == 'F') { const uint8_t g[7]={0x1F,0x10,0x10,0x1E,0x10,0x10,0x10}; std::memcpy(rows, g, 7); return; }
    if (c == 'P') { const uint8_t g[7]={0x1E,0x11,0x11,0x1E,0x10,0x10,0x10}; std::memcpy(rows, g, 7); return; }
    if (c == 'S') { const uint8_t g[7]={0x0F,0x10,0x10,0x0E,0x01,0x01,0x1E}; std::memcpy(rows, g, 7); return; }
    if (c == 'x' || c == 'X') { const uint8_t g[7]={0x00,0x11,0x0A,0x04,0x0A,0x11,0x00}; std::memcpy(rows, g, 7); return; }
  };
  auto quad = [&](float x0, float y0, float x1, float y1, uint32_t col) {
    const uint32_t base = uint32_t(f.vertices.size());
    f.vertices.push_back({x0, y0, 0.f, 0.f, col});
    f.vertices.push_back({x1, y0, 1.f, 0.f, col});
    f.vertices.push_back({x1, y1, 1.f, 1.f, col});
    f.vertices.push_back({x0, y1, 0.f, 1.f, col});
    f.indices.insert(f.indices.end(), {base, base + 1, base + 2, base, base + 2, base + 3});
  };
  const float s = std::max(2.0f, std::floor(float(outH) / 360.0f));
  const size_t len = std::strlen(text);
  const float pad = 4.0f * s, ox = 10.0f, oy = 10.0f;
  const float bw = float(len) * 6.0f * s + pad * 2.0f;
  const float bh = 7.0f * s + pad * 2.0f;
  quad(ox, oy, ox + bw, oy + bh, 0xB8000000u);  // translucent dark pill
  float cx = ox + pad;
  const float cy = oy + pad;
  for (size_t i = 0; i < len; ++i) {
    uint8_t rows[7];
    glyph(text[i], rows);
    for (int r = 0; r < 7; ++r) {
      for (int b = 0; b < 5; ++b) {
        if (rows[r] & (1u << (4 - b))) {
          quad(cx + b * s, cy + r * s, cx + (b + 1) * s, cy + (r + 1) * s, 0xFFF2F2F2u);
        }
      }
    }
    cx += 6.0f * s;
  }
  r3port::OverlayItem item;
  item.firstIndex = 0;
  item.indexCount = uint32_t(f.indices.size());
  item.clip[0] = 0; item.clip[1] = 0; item.clip[2] = int32_t(outW); item.clip[3] = int32_t(outH);
  f.items.push_back(item);
  return f;
}

void NotePresentedFrame(uint32_t internalW, uint32_t internalH, uint32_t outputW, uint32_t outputH, GpuBackend* gpu, bool presentOk) {
  using Clock = std::chrono::steady_clock;
  static uint64_t totalPresented = 0;
  static uint64_t presentFailures = 0;
  static Clock::time_point lastPresent{};
  static Clock::time_point windowStart{};
  static Clock::time_point osdStart{};
  static uint32_t osdFrames = 0;
  static std::array<double, 300> intervals{};
  static size_t intervalCount = 0;

  if (!presentOk) {
    ++presentFailures;
    if (presentFailures == 1 || (presentFailures % 60) == 0) {
      REXLOG_ERROR("R3PLUME present_failed count={} output={}x{}", presentFailures, outputW, outputH);
      r3port::FlushPlumeLog();
    }
    return;
  }

  // G6-P336: Source Switch perf/SaltyNX telemetry directly from Plume's actual presented frames
  // and actual internal rendering resolution (instead of bypassed Xenos presenter).
  g_osdInternalW.store(internalW, std::memory_order_relaxed);
  g_osdInternalH.store(internalH, std::memory_order_relaxed);
#ifdef __SWITCH__
  if (RexSwitchPerfResolution) RexSwitchPerfResolution(internalW, internalH);
  if (RexSwitchPerfCount) RexSwitchPerfCount(0);
#endif

  const auto now = Clock::now();
  if (totalPresented == 0) {
    const GpuBackend::Memory mem = gpu ? gpu->MemoryUse() : GpuBackend::Memory{};
    REXLOG_INFO("R3PLUME first_frame_presented internal={}x{} output={}x{} gpu_mb={:.1f} sys_mb={:.1f} pixel_check=pending",
                internalW, internalH, outputW, outputH, mem.used, mem.systemUsed);
    r3port::FlushPlumeLog();
    lastPresent = now;
    windowStart = now;
    osdStart = now;
    osdFrames = 0;
    totalPresented = 1;
    return;
  }

  const double dtMs = std::chrono::duration<double, std::milli>(now - lastPresent).count();
  lastPresent = now;
  ++totalPresented;
  ++osdFrames;
  const double osdSec = std::chrono::duration<double>(now - osdStart).count();
  if (osdSec >= 0.5) {
    g_osdFpsX10.store(uint32_t((double(osdFrames) / osdSec) * 10.0 + 0.5), std::memory_order_relaxed);
    osdFrames = 0;
    osdStart = now;
  }
  if (intervalCount < intervals.size()) {
    intervals[intervalCount++] = dtMs;
  }
  const double windowS = std::chrono::duration<double>(now - windowStart).count();
  if (intervalCount >= intervals.size() || (windowS >= 5.0 && intervalCount >= 30)) {
    std::array<double, 300> sorted = intervals;
    std::sort(sorted.begin(), sorted.begin() + intervalCount);
    auto pct = [&](double p) -> double {
      const size_t idx = std::min(intervalCount - 1, static_cast<size_t>(p * double(intervalCount - 1) + 0.5));
      return sorted[idx];
    };
    const double fps = windowS > 0.0 ? double(intervalCount) / windowS : 0.0;
    const GpuBackend::Memory mem = gpu ? gpu->MemoryUse() : GpuBackend::Memory{};
    REXLOG_INFO("R3PLUME stats frames={} fps={:.1f} p50_ms={:.2f} p95_ms={:.2f} p99_ms={:.2f} "
                "internal={}x{} output={}x{} gpu_mb={:.1f} sys_mb={:.1f} soft_copy={}",
                totalPresented, fps, pct(0.50), pct(0.95), pct(0.99),
                internalW, internalH, outputW, outputH, mem.used, mem.systemUsed,
                g_lastSoftDepthCopy.load(std::memory_order_relaxed) ? 1 : 0);
    intervalCount = 0;
    windowStart = now;
  }
}

// Pipelines this player has used that are not in pipelines.h. The list is in cache/ of the game home and can be deleted.
std::filesystem::path PipelineListPath() {
  return platform::CacheFolder() / "native_renderer_pipelines.txt";
}

FILE* DebugLog() {
  static FILE* f = platform::Open("native_renderer.log", "w");
  return f;
}

#include "pipelines.h"

ShaderId MakeId(bool pixel, int entry) {
  const TitleShaderSet& t = TitleShaders();
  ShaderId id;
  id.index = entry + 1;
  if (pixel) {
    id.samplers = t.ps[entry].code.data ? t.ps[entry].extra : 1u;
    if (SameName(t.ps[entry].name, "shadowmap.psh")) id.role = 2;
    if (SameName(t.ps[entry].name, "mlaa_edge.psh")) id.role = 3;
    if (SameName(t.ps[entry].name, "c_noov_soft.psh")) id.role = 5;
    if (SameName(t.ps[entry].name, "redcorrection.psh")) id.role = 6;
    for (const char* replaced : {"mlaa_weight.psh", "mlaa_blend.psh", "copy.psh", "copy_depth.psh", "copysceneanddepth.psh"})
      if (SameName(t.ps[entry].name, replaced)) id.skip = true;
  } else {
    id.skip = t.vs[entry].extra != 0;
    const char* n = t.vs[entry].name;
    if (SameName(n, "skinningshadow.vsh")) id.role = 1;
    if (SameName(n, "2T_2D.vsh") || SameName(n, "sprite2dt4.vsh") || SameName(n, "2dLine.vsh")) id.role = 4;
  }
  return id;
}

constexpr uint32_t kShadowSize = 1024;  // the title's shadow map: 1024x1024, four tiles of 512x512

#if defined(__ANDROID__)
constexpr RenderFormat kSwapFormat = RenderFormat::R8G8B8A8_UNORM;
#else
constexpr RenderFormat kSwapFormat = RenderFormat::B8G8R8A8_UNORM;
#endif
constexpr RenderFormat kDepthFormat = RenderFormat::D32_FLOAT;  // shadow map
// Scene depth with stencil: the title marks the characters in the stencil and the shadow pass leaves them out.
constexpr RenderFormat kSceneDepthFormat = RenderFormat::D32_FLOAT_S8_UINT;
constexpr RenderFormat kSmaaMaskFormat = RenderFormat::D16_UNORM;

// Comparison function of the Xenos (0 NEVER, 1 LESS, 2 EQUAL, 3 LEQUAL, 4 GREATER, 5 NOTEQUAL, 6 GEQUAL, 7 ALWAYS).
RenderComparisonFunction XenosCompare(uint32_t f) {
  switch (f & 7) {
    case 0: return RenderComparisonFunction::NEVER;
    case 1: return RenderComparisonFunction::LESS;
    case 2: return RenderComparisonFunction::EQUAL;
    case 3: return RenderComparisonFunction::LESS_EQUAL;
    case 4: return RenderComparisonFunction::GREATER;
    case 5: return RenderComparisonFunction::NOT_EQUAL;
    case 6: return RenderComparisonFunction::GREATER_EQUAL;
  }
  return RenderComparisonFunction::ALWAYS;
}
constexpr uint32_t kStamps = 64;  // time stamps per frame at most
// Parts of a frame for the performance log. A time stamp stands where one part ends and the next begins.
enum GpuPart : uint8_t { kUpload, kShadowMap, kScene, kShadows, kOcclusion, kCopies, kSmaa, kScale, kRed, kHud, kFinal, kIdle, kGpuParts };
constexpr const char* kGpuPartNames[kGpuParts] = {"upload", "shadow map", "scene", "shadows", "occlusion", "copies", "SMAA", "scaling", "red correction", "HUD", "final pass", ""};
#if defined(__ANDROID__) || defined(__SWITCH__)
constexpr double kWarmLimitMs = 2500.0;  // mobile/console: prewarm only kSeenPipelines quickly before the first movie
#else
constexpr double kWarmLimitMs = 10000.0;  // the game waits at most this long for its pipelines
#endif

std::once_flag g_once;
std::mutex g_mu;
std::condition_variable g_cv;
Frame g_pending;

// Pool of frame buffers (guarded by g_mu): frames that were drawn or replaced come back here and TakeFrame reuses them
// without new allocations.
std::vector<Frame> g_framePool;

void RecycleLocked(Frame&& f) {
  if (g_framePool.size() >= 4) return;
  f.verts.clear();
  f.staticData.clear();
  f.statics.clear();
  f.indices.clear();
  f.consts.clear();
  f.batches.clear();
  f.uploads.clear();
  f.pictures.clear();
  f.clearColor = 0;
  f.aspectY = 1.0f;
  f.aspectWide = 1.0f;
  f.submitted = {};
  f.started = {};
  g_framePool.push_back(std::move(f));
}

// Adds to `newer` the textures of an older frame that was never drawn, unless the newer frame uploads them again (a
// movie uploads the same texture every frame).
void MergeOlderUploads(std::vector<TextureUpload>& newer, std::vector<TextureUpload>& older) {
  for (auto& u : older) {
    bool dup = false;
    for (const auto& n : newer) dup = dup || n.key == u.key;
    if (!dup) newer.push_back(std::move(u));
  }
}
// Arena writes of an older frame that was never drawn have to come before those of the newer one.
void MergeOlderStatics(Frame& newer, Frame& older) {
  if (older.statics.empty()) return;
  const uint32_t shift = uint32_t(older.staticData.size());
  for (StaticWrite& w : newer.statics) w.data += shift;
  older.staticData.insert(older.staticData.end(), newer.staticData.begin(), newer.staticData.end());
  older.statics.insert(older.statics.end(), newer.statics.begin(), newer.statics.end());
  newer.staticData.swap(older.staticData);
  newer.statics.swap(older.statics);
  older.staticData.clear();
  older.statics.clear();
}

bool g_hasPending = false;
bool g_started = false;  // the renderer is ready, or could not start; guarded by g_mu
// Short queue, with V-Sync or when the GPU is the slowest part (g_gpuBound). If the game starts its next frame right after
// submitting one, that frame then waits for its turn while its controller input gets old. So SubmitFrame lets the game go on only when
// the renderer takes its frame or, with frame generation, when the intermediate frame has been shown.
std::atomic<bool> g_lowLatency{true};
uint64_t g_submitSeq = 0, g_releasedSeq = 0;  // guarded by g_mu
void ReleaseGame(uint64_t seq) {
  {
    std::lock_guard<std::mutex> l(g_mu);
    if (g_releasedSeq >= seq) return;
    g_releasedSeq = seq;
  }
  g_cv.notify_all();
}
// Two frames in work without V-Sync: this thread records a frame while the GPU still draws the previous one. Waiting for
// it instead left the GPU without work during the recording. With V-Sync the screen sets the pace, and the renderer waits,
// so that the queue stays short. Frame generation has a pace of its own.
std::atomic<bool> g_twoFrames{true};
std::atomic<bool> g_texturePictures{true};  // larger textures of mods; Ctrl+P compares with those of the title
// Without V-Sync: this thread had to wait for the GPU (BeginFrame).
std::atomic<bool> g_gpuBound{false};
std::atomic<bool> g_resized{false};
std::atomic<bool> g_surfaceNew{false};  // Android gave the app another window: show the last picture there at once
// Scene resolution: 1280x720 times this value, 0 = size of the window.
std::atomic<int> g_resScale{1};
std::atomic<bool> g_res15{false};  // PC Settings "1080p (1.5x)": 1920x1080 (only with g_resScale == 1)
std::atomic<bool> g_resAuto{false};  // PC Settings "Auto": g_resScale follows the size of the window (AutoResScale)
std::atomic<int> g_resPercent{100};  // PC Settings "Resolution Scale": of the resolution that the three above give
std::atomic<bool> g_sceneChanged{false};
// The smallest scale whose picture covers the 16:9 area of the window, at most 3. Same rule as Get-AutoRenderScale in
// tools/play.ps1.
int AutoResScale(uint32_t w, uint32_t h) { return std::clamp(int(std::min((w + 1279) / 1280, (h + 719) / 720)), 1, 3); }
int ResPixels(int n) { return g_resScale == 1 && g_res15 ? n * 3 / 2 : n * g_resScale; }
// Soft particles (a copy of the scene depth for C_NOOV_SOFT.psh).
std::atomic<bool> g_softOn{true};
// Anti-aliasing with SMAA 1x (r3_smaa.hlsl).
std::atomic<bool> g_aaOn{true};
std::filesystem::path g_shotPath;  // guarded by g_mu
// Frame generation: the setting "Frame Generation" (play.ps1 sets R3HD_EXP_FRAMEGEN to 1 or hybrid; while the game runs
// it comes through r3port::ApplyPresentation).
bool FrameGenFromEnv() {
  const char* v = std::getenv("R3HD_EXP_FRAMEGEN");
  return v && (!std::strcmp(v, "1") || !std::strcmp(v, "hybrid"));
}
std::atomic<bool> g_frameGen{FrameGenFromEnv()};

// Gamma curve of the title as a table of 256 RGB values. Guarded by g_mu; g_gammaKind: 0 = none (identity), 1 = 256
// entries, 2 = piecewise linear.
float g_gammaLut[256][4];
int g_gammaKind = 0;
std::atomic<bool> g_gammaOn{true};
// Texture filtering as in the title (nearest texel, no anisotropy), or sharp (linear + anisotropic, with hard pixels
// close up, see R3Tex in r3_common.hlsli). The HUD always uses the title's filtering.
std::atomic<bool> g_gameFiltering{false};
std::atomic<float> g_sceneScaleY{1.0f};  // height of the scene target / 720 (SceneScale)
std::atomic<int> g_aniso{16};  // anisotropic filtering of the sharp mode (1 = off)
// Character shadows.
std::atomic<bool> g_shadowsOn{true};
std::atomic<int> g_ao{0};  // ambient occlusion: 0 = off, 1 and 2 = medium and high in real time, 3 = baked
constexpr int kAoBaked = 3;
constexpr int kAoStrengthNormal = 55;  // also in app_bridge.cpp (kAoNormal)
std::atomic<int> g_aoStrength{kAoStrengthNormal};  // percent of the exponent of the real-time effect; for the baked one Normal = 1
std::atomic<bool> g_aoCharacters{false};  // real-time only: darken the characters too

// --- Statistics ------------------------------------------------------------------------------------------
// Frames per second, CPU time to record a frame, time the GPU works on it, and game frames that were replaced before they
// were drawn. Averages of the last second.
std::atomic<bool> g_vsync{true};
// Pictures of the window. Without V-Sync three: the screen shows one until the next is flipped in, and with two the GPU
// had to wait for it between two frames. With V-Sync a third one would only make the queue longer.
uint32_t BufferCount() {
  static const char* const v = std::getenv("R3HD_NATIVE_BUFFERS");  // to compare
  if (v && (*v == '2' || *v == '3')) return uint32_t(*v - '0');
  return !g_vsync && g_twoFrames ? 3 : 2;
}

// R3HD_NATIVE_BENCH=30, to measure: only 30 frames per second go to the window, the others end in a texture. Some drivers let
// the screen limit the frame rate even without V-Sync (Adreno: 60 Hz times the number of pictures), and then neither the
// frame rate nor the time of the final pass says what the graphics card can do. 0 = off.
int Bench() {
  static const int shown = [] {
    const char* v = std::getenv("R3HD_NATIVE_BENCH");
    return v ? std::clamp(std::atoi(v), 0, 1000) : 0;
  }();
  return g_vsync || g_frameGen ? 0 : shown;
}

// A shortcut goes through the setting, so that the settings overlay shows the same value.
void SetOption(const char* setting, int v) {
  if (!r3port::SetSetting(setting, v)) SetHostOption(setting, v);
}
struct StatAcc {
  int frames = 0, skipped = 0;
  double cpu = 0, gpu = 0;
  std::array<double, kGpuParts> parts{};
};
StatAcc g_acc;  // renderer thread (skipped: guarded by g_mu)
Stats g_stats;  // guarded by g_mu

void HandleKey(char key) {
  if (FILE* f = DebugLog()) std::fprintf(f, "shortcut Ctrl+%c\n", key), std::fflush(f);
  switch (key) {
    case 'G': SetOption("plume_gamma", !g_gammaOn); break;
    case 'V': SetOption("plume_vsync", !g_vsync); break;
    case 'F': SetOption("plume_game_filtering", !g_gameFiltering); break;
    case 'C': SetOption("plume_shadows", !g_shadowsOn); break;
    case 'S': SetOption("plume_soft_particles", !g_softOn); break;
    case 'A': SetOption("plume_aa", !g_aaOn); break;
    case 'O': SetOption("plume_ao", g_ao ? 0 : 2); break;
    case 'B': SetOption("plume_ao", g_ao == kAoBaked ? 2 : kAoBaked); break;
    case 'L': g_lowLatency = !g_lowLatency; break;
    case 'P': g_texturePictures = !g_texturePictures; break;
    case 'T': g_twoFrames = !g_twoFrames; break;
    case 'K': g_frameGen = !g_frameGen; break;
    case 'R': {
      const int s = g_resScale;
      g_res15 = false;
      g_resAuto = false;
      SetOption("plume_resolution_scale", s == 0 ? 1 : (s >= 4 ? 0 : s + 1));
      g_sceneChanged = true;
      break;
    }
  }
}

// R3HD_NATIVE_DEBUG=1: Ctrl + letter switches parts of the renderer while the game window is active.
void PollGameWindowKeys() {
  if (!r3port::DebugMode()) return;
  static bool down[256] = {};
  const bool active = platform::KeyHeld(0x11);  // Ctrl
  for (const char k : {'G', 'V', 'F', 'C', 'S', 'A', 'O', 'B', 'R', 'K', 'L', 'P', 'T'}) {
    const bool now = active && platform::KeyHeld(k);
    if (now && !down[uint8_t(k)]) HandleKey(k);
    down[uint8_t(k)] = now;
  }
}

void WriteBmp(const std::filesystem::path& path, const unsigned char* bgra, uint32_t w, uint32_t h, uint32_t pitch) {
  FILE* f = platform::Open(path, "wb");
  if (!f) return;
  const uint32_t row = w * 4, size = 54 + row * h;
  unsigned char hdr[54] = {'B', 'M'};
  auto put = [&](int o, uint32_t v) { std::memcpy(hdr + o, &v, 4); };
  put(2, size); put(10, 54); put(14, 40); put(18, w); put(22, uint32_t(-int32_t(h)));  // top down
  hdr[26] = 1; hdr[28] = 32; put(34, row * h);
  std::fwrite(hdr, 1, 54, f);
  for (uint32_t y = 0; y < h; ++y) std::fwrite(bgra + size_t(y) * pitch, 1, row, f);
  std::fclose(f);
}

// R3HD_NATIVE_GPU: a part of the name of the graphics card, upper or lower case ("780M"). Empty: Plume takes the one with
// the most memory of its own (Direct3D 12) or a dedicated one (Vulkan).
std::string ChosenCard(const std::vector<std::string>& names) {
  const char* v = std::getenv("R3HD_NATIVE_GPU");
  if (!v || !*v) return {};
  auto lower = [](std::string s) {
    for (char& c : s) c = char(std::tolower(static_cast<unsigned char>(c)));
    return s;
  };
  for (const std::string& name : names)
    if (lower(name).find(lower(v)) != std::string::npos) return name;
  if (FILE* f = DebugLog()) std::fprintf(f, "R3HD_NATIVE_GPU: there is no \"%s\"\n", v), std::fflush(f);
  return {};
}

// What the CPU writes while it records a frame and the GPU reads while it draws it. There are two, so that one can be
// filled while the GPU reads the other. Targets and textures exist once: the GPU draws the frames one after another.
struct FrameResources {
  std::unique_ptr<RenderCommandList> list, list2;  // list2: second half of a frame with V-Sync (Draw)
  std::unique_ptr<RenderCommandFence> fence;
  bool busy = false;  // submitted, and nobody has waited for `fence` yet
  std::unique_ptr<RenderCommandSemaphore> acquire;
  std::unique_ptr<RenderQueryPool> stamps;  // kStamps, only with R3HD_NATIVE_DEBUG=1
  std::array<GpuPart, kStamps> stampPart{};  // what begins at each stamp
  uint32_t stampCount = 0;
  std::chrono::steady_clock::time_point submitted;
  std::chrono::steady_clock::time_point gameFrame{};  // Frame::started, if the latency log still waits for this frame
  std::unique_ptr<RenderBuffer> lutBuf, applyBuf, scaleBuf, smaaBuf;  // constants of single passes
  std::unique_ptr<RenderBuffer> ibuf, cbuf;
  size_t ibufSize = 0, cbufSize = 0;
  uint32_t dynamicBase = 0;  // Frame::dynamicBase of the vertices in use, 0 = none
  bool usesStaging = false;  // reads Renderer::staging
  // Overlays.
  std::unique_ptr<RenderBuffer> imVbuf, imIbuf, imCbuf;
  size_t imVcap = 0, imIcap = 0;
  std::vector<std::unique_ptr<RenderBuffer>> imStaging;
  // Replaced or needed only once while this frame was recorded; freed when the GPU has finished it.
  std::vector<std::unique_ptr<RenderDescriptorSet>> frameSets;
  std::vector<std::unique_ptr<RenderTexture>> frameTextures;
  std::vector<std::unique_ptr<RenderFramebuffer>> frameFbs;
  std::vector<std::unique_ptr<RenderTextureView>> frameViews;
  std::vector<std::unique_ptr<RenderBuffer>> frameBuffers;
};

struct Renderer final : FrameResources {
  FrameResources other;  // the previous frame, which the GPU may still draw (BeginFrame)
  std::unique_ptr<GpuBackend> gpu = CreateBackend();
  std::unique_ptr<RenderInterface> api;
  std::unique_ptr<RenderDevice> device;
  std::unique_ptr<RenderCommandQueue> queue;
  std::unique_ptr<RenderSwapChain> swap;
  std::vector<std::unique_ptr<RenderCommandSemaphore>> release;
  std::vector<std::unique_ptr<RenderFramebuffer>> framebuffers;
  std::unique_ptr<RenderTexture> benchTarget;  // Bench(): in place of a picture of the window
  std::unique_ptr<RenderFramebuffer> benchFb;
  std::chrono::steady_clock::time_point benchShown{};
  std::unique_ptr<RenderTexture> depth;
  // The depth buffers are typeless (R32), because shaders read them too: a D32 view to draw, an R32_FLOAT view to read.
  // A D32_FLOAT resource with an R32_FLOAT view is an error in D3D12 and lost the device.
  std::unique_ptr<RenderTextureView> depthSrv, shadowDsv, shadowSrv;
  // The scene has its own target and reaches the window through the gamma curve (r3_present.hlsl).
  std::unique_ptr<RenderTexture> scene;
  std::unique_ptr<RenderFramebuffer> sceneFb;
  std::unique_ptr<RenderDescriptorSet> sceneSet;
  std::unique_ptr<RenderPipelineLayout> presentLayout;
  std::unique_ptr<RenderPipeline> presentPipe;
  std::unique_ptr<RenderShader> presentVs, presentPs;
  // Character shadows: shadow map (depth) and the pass that applies it (converted from shadowmap.psh).
  std::unique_ptr<RenderTexture> shadowDepth;
  std::unique_ptr<RenderFramebuffer> shadowFb, sceneFbRO;
  std::unique_ptr<RenderPipelineLayout> applyLayout;
  std::unique_ptr<RenderPipeline> applyPipe;
  std::unique_ptr<RenderShader> applyPs;
  // Off-screen targets (draws with another RB_COLOR_INFO than the scene, e.g. the 640x360 glow).
  struct OffTarget {
    std::unique_ptr<RenderTexture> color, depth;
    std::unique_ptr<RenderFramebuffer> fb;
    uint32_t w = 0, h = 0;
    uint64_t frame = 0;  // frame of the last clear
  };
  std::unordered_map<uint32_t, OffTarget> offs;
  uint64_t drawFrame = 0;
  // One range per register: a range of several is an array in Vulkan, but the shaders declare single textures.
  RenderDescriptorRange applyRanges[3] = {{RenderDescriptorRangeType::TEXTURE, 0, 1},
                                          {RenderDescriptorRangeType::TEXTURE, 1, 1},
                                          {RenderDescriptorRangeType::TEXTURE, 2, 1}};
  std::unordered_map<uint64_t, std::pair<uint32_t, uint32_t>> texSizes;
  std::unordered_map<uint64_t, uint32_t> texLevels;  // number of mip levels
  std::unordered_map<uint64_t, RenderFormat> texFormats;  // of the uploaded ones
  RenderFormat FormatOf(uint64_t key) const {
    const auto it = texFormats.find(key);
    return it == texFormats.end() ? RenderFormat::R8G8B8A8_UNORM : it->second;
  }
  // Final pass: texture t0, and s4 as a fixed part of the layout, so that the sets need no place in the sampler heap.
  std::unique_ptr<RenderSampler> sceneLinear;
  const RenderSampler* sceneSampler = nullptr;
#if R3_PRESENT_TABLE_IN_SET
  static constexpr uint32_t kSceneRanges = 3;
  RenderDescriptorRange sceneRanges[kSceneRanges] = {{RenderDescriptorRangeType::TEXTURE, 0, 1},
                                                     {RenderDescriptorRangeType::CONSTANT_BUFFER, 1, 1},
                                                     {RenderDescriptorRangeType::SAMPLER, 4, 1, &sceneSampler}};
#else
  static constexpr uint32_t kSceneRanges = 2;
  RenderDescriptorRange sceneRanges[kSceneRanges] = {{RenderDescriptorRangeType::TEXTURE, 0, 1},
                                                     {RenderDescriptorRangeType::SAMPLER, 4, 1, &sceneSampler}};
#endif

  // SMAA: textures t0-t2, samplers s4 (linear) and s5 (nearest), root CBV b0 = metrics of the target.
  static constexpr uint64_t kAreaTexKey = 1, kSearchTexKey = 2;  // keys in `textures` (those of the title are address << 32)
  RenderDescriptorRange smaaRanges[5] = {{RenderDescriptorRangeType::TEXTURE, 0, 1},
                                         {RenderDescriptorRangeType::TEXTURE, 1, 1},
                                         {RenderDescriptorRangeType::TEXTURE, 2, 1},
                                         {RenderDescriptorRangeType::SAMPLER, 4, 1},
                                         {RenderDescriptorRangeType::SAMPLER, 5, 1}};
  std::unique_ptr<RenderPipelineLayout> smaaLayout;
  std::unique_ptr<RenderShader> smaaShaders[6];
  std::unique_ptr<RenderPipeline> smaaEdgePipe, smaaWeightPipe, smaaBlendPipe;
  // Frame generation: the current frame waits in `real` while `scene` gets the intermediate one, with the HUD of the
  // current frame.
  FrameGen fg;
  AmbientOcclusion ao;
  BakedOcclusion baked;
  bool aoLogged = false;
  std::unique_ptr<RenderTexture> real;
  std::unique_ptr<RenderDescriptorSet> realSet;
  std::unique_ptr<RenderFramebuffer> sceneColorFb;  // scene without depth (to compose the intermediate frame)
  bool realPending = false;  // PresentReal() still has to show the real frame
  bool vsyncNow = true;
  uint32_t buffers = 0;  // BufferCount() of the swap chain
  double workMs = 0;  // frame generation: CPU + GPU work on the scene and the intermediate frame, without the wait for the screen
  std::unique_ptr<RenderShader> redPs;
  std::unique_ptr<RenderPipeline> redPipe;  // red correction of the title (converted from redcorrection.psh); layout and targets of SMAA
  // "Resolution Scale" other than 100 %: a second set of targets in the unscaled size. At the place of the title's MLAA the
  // finished scene is scaled into it (ToHudTargets), and the HUD is drawn there, so the scale does not change the HUD.
  // SwapTargets() exchanges it with the members of the same meaning; Draw() begins with the scaled ones.
  struct Targets {
    std::unique_ptr<RenderFramebuffer> fb, colorFb, workFb;
    std::unique_ptr<RenderDescriptorSet> set, workSet;
    std::unique_ptr<RenderTexture> color, depth, work;  // work: smaaOut, which the red correction needs
    uint32_t w = 0, h = 0;
  } hudTargets;
  bool onHudTargets = false;
  std::unique_ptr<RenderDescriptorSet> scaleSet;
  std::unique_ptr<RenderShader> scalePs, scaleColorPs;  // with the depth, only the color
  std::unique_ptr<RenderPipeline> scalePipe, scaleColorPipe;
  std::unique_ptr<RenderSampler> smaaLinear, smaaPoint;
  std::unique_ptr<RenderTexture> smaaEdges, smaaWeights, smaaOut;
  std::unique_ptr<RenderTexture> smaaMask;  // depth: 0 = pixel with an edge, 1 = without
  std::unique_ptr<RenderFramebuffer> smaaEdgesFb, smaaWeightsFb, smaaOutFb;
  std::unique_ptr<RenderDescriptorSet> smaaEdgeSet, smaaWeightSet, smaaBlendSet, smaaPresentSet;
  // The same for smaaOut as the scene and the scene as smaaOut (SwapPicture).
  std::unique_ptr<RenderFramebuffer> otherSceneFb, otherSceneFbRO;
  std::unique_ptr<RenderDescriptorSet> otherEdgeSet, otherBlendSet, otherScaleSet;

  // Copies of the picture that the title made and nothing has read so far (ResolveLater).
  struct LateResolve {
    RenderTexture* src;  // still has the picture until the next frame begins; nullptr: only `color`
    uint32_t w, h;
    RenderColor color;
    bool smaa = false;  // the picture is the one of `src` after SMAA
    bool copy = false;  // `src` is the texture of another copy with the same picture
  };
  std::unordered_map<uint64_t, LateResolve> lateResolves;
  RenderTexture* lastCopy = nullptr;  // the last copy of the scene made in this frame, and the place in the frame
  size_t lastCopyAt = 0;

  // Copy of the scene depth for soft particles (r3_depth_copy.hlsl): in `textures` under kSceneDepthCopyTexKey, with the
  // layout of the final pass (t0 + root CBV b0).
  std::unique_ptr<RenderShader> depthCopyVs, depthCopyPs;
  std::unique_ptr<RenderPipeline> depthCopyPipe;
  std::unique_ptr<RenderFramebuffer> depthCopyFb;
  std::unique_ptr<RenderDescriptorSet> depthCopySet;
  std::unique_ptr<RenderPipelineLayout> layout;
  // key: (vertex shader << 48) | (pixel shader << 32) | RB_BLENDCONTROL
  std::unordered_map<uint64_t, std::unique_ptr<RenderPipeline>> pipelines;
  // Created on background threads (Prewarm); the renderer thread takes them over (TakeReady).
  struct WarmItem {
    uint32_t shader, pixel, bc, dc, kind;
    bool keep;  // false: only for the cache of the driver, released at once
  };
  std::mutex warmMu;
  std::vector<std::pair<uint64_t, std::unique_ptr<RenderPipeline>>> warmReady;
  std::atomic<int> warmLeft{0};
  int warmTotal = 0;
  WorkerPool workers;
  std::unique_ptr<RenderBuffer> staging;  // texture uploads (Upload)
  uint64_t stagingSize = 0;
  static constexpr uint64_t kStagingBytes = 64u << 20;  // made at the start; a larger one is dropped after its use
  std::vector<uint8_t> largeDecoded;                // scratch memory for large textures (Upload)
  std::vector<std::vector<uint8_t>> largeMips;
  std::vector<std::unique_ptr<RenderShader>> vs;  // 0 = substitute, 1.. = TitleShaders().vs (nullptr = none)
  std::vector<std::unique_ptr<RenderShader>> ps;  // 0 = substitute, 1.. = TitleShaders().ps (nullptr = none)
  std::unique_ptr<RenderSampler> sampler;
  std::unique_ptr<RenderBuffer> vbuf;  // static arena, then two places for dynamic vertices
  uint32_t arenaTop = 0;  // the arena was written up to here
  std::unique_ptr<RenderBuffer> readback;
  // Textures t0-t3 and samplers s4-s7 (sampler sN of the title -> tN / s(N+4)).
  RenderDescriptorRange ranges[8] = {{RenderDescriptorRangeType::TEXTURE, 0, 1}, {RenderDescriptorRangeType::TEXTURE, 1, 1},
                                     {RenderDescriptorRangeType::TEXTURE, 2, 1}, {RenderDescriptorRangeType::TEXTURE, 3, 1},
                                     {RenderDescriptorRangeType::SAMPLER, 4, 1}, {RenderDescriptorRangeType::SAMPLER, 5, 1},
                                     {RenderDescriptorRangeType::SAMPLER, 6, 1}, {RenderDescriptorRangeType::SAMPLER, 7, 1}};
  std::unordered_map<uint64_t, std::unique_ptr<RenderTexture>> textures;  // key 0 = white 1x1
  struct SetKeyHash {
    size_t operator()(const std::array<uint64_t, 8>& k) const {
      uint64_t h = 1469598103934665603ull;
      for (uint64_t v : k) h = (h ^ v) * 1099511628211ull;
      return size_t(h);
    }
  };
  std::unordered_map<std::array<uint64_t, 8>, std::unique_ptr<RenderDescriptorSet>, SetKeyHash> sets;
  std::unordered_map<uint32_t, std::unique_ptr<RenderSampler>> samplers;

  // Sampler from the title's state (Batch::samp: addressing, filters, anisotropy from the Xenos fetch constant), or
  // with sharp filtering (linear + anisotropic) and the title's addressing.
  // base = use level 0 only (HUD). Mipmaps are made here for every texture, but HUD textures have none on the Xbox 360,
  // and minified thin lines (the power-up ring) would run together.
  RenderSampler* Sampler(uint32_t key, bool game, bool base = false) {
    const int af = std::clamp(g_aniso.load(), 1, 16);  // anisotropy of the sharp mode (setting plume_anisotropy)
    if (!game) key |= 0x80000000u | (uint32_t(af) << 16);
    if (base) key |= 0x40000000u;
    auto it = samplers.find(key);
    if (it != samplers.end()) return it->second.get();
    auto addr = [](uint32_t c) {
      switch (c & 7) {
        case 0: return RenderTextureAddressMode::WRAP;
        case 1: return RenderTextureAddressMode::MIRROR;
        case 3: case 5: case 7: return RenderTextureAddressMode::MIRROR_ONCE;
        case 6: return RenderTextureAddressMode::BORDER;
      }
      return RenderTextureAddressMode::CLAMP;  // 2 (to the last texel), 4 (halfway)
    };
    RenderSamplerDesc sd;
    sd.addressU = addr(key);
    sd.addressV = addr(key >> 3);
    sd.addressW = RenderTextureAddressMode::CLAMP;
    sd.borderColor = RenderBorderColor::TRANSPARENT_BLACK;
    const uint32_t mag = (key >> 6) & 3, mn = (key >> 8) & 3, mip = (key >> 10) & 3, aniso = (key >> 12) & 7;
    if (key & 0x80000000u) {
      sd.minFilter = sd.magFilter = RenderFilter::LINEAR;
      sd.mipmapMode = RenderMipmapMode::LINEAR;
      sd.anisotropyEnabled = af > 1;
      sd.maxAnisotropy = uint32_t(af);
    } else {
      sd.magFilter = mag == 0 ? RenderFilter::NEAREST : RenderFilter::LINEAR;
      sd.minFilter = mn == 0 ? RenderFilter::NEAREST : RenderFilter::LINEAR;
      sd.mipmapMode = mip == 0 ? RenderMipmapMode::NEAREST : RenderMipmapMode::LINEAR;
      if (mip == 2) sd.maxLOD = 0.0f;  // base map: the title samples level 0 only (HUD and others)
      if (aniso >= 1 && aniso <= 5) {
        sd.anisotropyEnabled = true;
        sd.maxAnisotropy = 1u << (aniso - 1);
      }
    }
    if (key & 0x40000000u) {
      sd.maxLOD = 0.0f;
      sd.mipmapMode = RenderMipmapMode::NEAREST;
    }
    auto smp = device->createSampler(sd);
    RenderSampler* raw = smp.get();
    samplers[key] = std::move(smp);
    return raw;
  }

  void CreateFrameResources(FrameResources& f) {
    auto constants = [&](uint64_t size) { return device->createBuffer(RenderBufferDesc::UploadBuffer(size, RenderBufferFlag::CONSTANT)); };
    f.list = queue->createCommandList();
    f.list2 = queue->createCommandList();
    f.fence = device->createCommandFence();
    f.acquire = device->createCommandSemaphore();
    f.lutBuf = constants(256 * 16 + 256);
    for (auto* b : {&f.applyBuf, &f.scaleBuf, &f.smaaBuf, &f.imCbuf}) *b = constants(256);
    if (r3port::DebugMode()) f.stamps = device->createQueryPool(kStamps);
  }

  void WaitFor(FrameResources& f) {
    if (!f.busy) return;
    using Clock = std::chrono::steady_clock;
    const auto asked = Clock::now();
    queue->waitForCommandFence(f.fence.get());
    f.busy = false;
    f.dynamicBase = 0;
    f.usesStaging = false;
    if (!f.stamps) return;
    f.stamps->queryResults();
    const uint64_t* t = f.stamps->getResults();
    double gpuMs = 0;
    for (uint32_t i = 0; i + 1 < f.stampCount; ++i) {
      if (f.stampPart[i] == kIdle || t[i + 1] < t[i]) continue;
      const double ms = double(t[i + 1] - t[i]) * 1e-6;
      g_acc.parts[f.stampPart[i]] += ms;
      gpuMs += ms;
    }
    g_acc.gpu += gpuMs;
    // The GPU was ready now, or, if there was nothing to wait for, after its work on this frame.
    auto done = Clock::now();
    if (done - asked < std::chrono::microseconds(50))
      done = std::min(done, std::max(gpuDone, f.submitted) +
                                std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double, std::milli>(gpuMs)));
    gpuDone = done;
    if (f.gameFrame != Clock::time_point{}) latencies.push_back(std::chrono::duration<double, std::milli>(done - f.gameFrame).count());
    f.gameFrame = {};
  }
  std::chrono::steady_clock::time_point gpuDone{};
  std::vector<double> latencies;  // ms, for the latency log

  // Afterwards the GPU uses nothing any more. Before a shared object is destroyed or overwritten by the CPU.
  void WaitIdle() {
    WaitFor(other);
    WaitFor(*this);
  }

  // Makes the resources of the next frame free. If the last one was submitted without waiting for it, that is the older
  // one of the two. ThreadMain calls it before it takes a frame of the game: time spent here does not age the frame.
  void BeginFrame() {
    if (!busy) return;
    const auto t = std::chrono::steady_clock::now();
    std::swap(static_cast<FrameResources&>(*this), other);
    WaitFor(*this);
    const double ms = MsSince(t);
    waitMs += ms;
    const auto now = std::chrono::steady_clock::now();
    g_gpuBound = ms > 0.2 * std::chrono::duration<double, std::milli>(now - lastBegin).count();
    lastBegin = now;
  }
  double waitMs = 0;  // since the last frame drawn
  std::chrono::steady_clock::time_point lastBegin{};

  // Time stamps. BeginStamps after begin(), EndStamps before the last end() of the frame. kIdle: between two lists.
  GpuPart part = kIdle;  // now
  void BeginStamps(GpuPart first) {
    stampCount = 0;
    if (stamps) list->resetQueryPool(stamps.get(), 0, kStamps);
    Mark(first);
  }
  void Mark(GpuPart next) {
    part = next;
    if (!stamps || stampCount >= kStamps - 1) return;  // the last one is for EndStamps
    stampPart[stampCount] = next;
    list->writeTimestamp(stamps.get(), stampCount++);
  }
  void EndStamps() {
    part = kIdle;
    if (!stamps) return;
    stampPart[stampCount] = kIdle;
    list->writeTimestamp(stamps.get(), stampCount++);
    if (UseVulkan())  // it gives no results at all while one is missing
      for (uint32_t i = stampCount; i < kStamps; ++i) list->writeTimestamp(stamps.get(), i);
  }
  // A pass in the middle of another part.
  struct Section {
    Renderer& r;
    const GpuPart before;
    Section(Renderer& renderer, GpuPart now) : r(renderer), before(renderer.part) { r.Mark(now); }
    ~Section() { r.Mark(before); }
    Section(const Section&) = delete;
  };

  // Like DropSets, but the GPU may still use the sets, for this frame or the previous one (frameSets).
  void DropSetsLater(uint64_t texKey) {
    for (auto it = sets.begin(); it != sets.end();) {
      const auto& k = it->first;
      if (k[0] == texKey || k[1] == texKey || k[2] == texKey || k[3] == texKey) {
        frameSets.push_back(std::move(it->second));
        it = sets.erase(it);
      } else {
        ++it;
      }
    }
  }

  // Larger pictures of mods in place of textures of the title (texture_replacement.h).
  struct ShownPicture {
    uint32_t picture = 0;
    const RenderTexture* texture = nullptr;
    std::unique_ptr<RenderTextureView> view;  // only if the title changes the order of the channels
  };
  PictureStore pictures;
  std::unordered_map<uint64_t, ShownPicture> shown;  // by TextureUpload::key

  void HidePicture(uint64_t texKey) {
    const auto it = shown.find(texKey);
    if (it == shown.end()) return;
    DropSetsLater(texKey);
    if (it->second.view) frameViews.push_back(std::move(it->second.view));
    shown.erase(it);
  }

  void ShowPictures(const std::vector<PictureUse>& uses) {
    pictures.Update(list.get(), frameBuffers, [this](uint32_t picture) {
      std::vector<uint64_t> keys;
      for (const auto& [key, s] : shown)
        if (s.picture == picture) keys.push_back(key);
      for (const uint64_t key : keys) HidePicture(key);
    });
    for (const PictureUse& use : uses) {
      const RenderTexture* texture = g_texturePictures ? pictures.Use(use.picture) : nullptr;
      const auto it = shown.find(use.key);
      if (it != shown.end() ? it->second.texture == texture : !texture) continue;
      HidePicture(use.key);
      if (!texture) continue;
      DropSetsLater(use.key);
      ShownPicture s{use.picture, texture, nullptr};
      if (use.swizzle != 0x688) {  // 3 bits per channel: 0-3 = component, 4 = 0, 5 = 1
        auto channel = [&](int c) {
          switch ((use.swizzle >> (3 * c)) & 7) {
            case 0: return RenderSwizzle::R;
            case 1: return RenderSwizzle::G;
            case 2: return RenderSwizzle::B;
            case 3: return RenderSwizzle::A;
            case 4: return RenderSwizzle::ZERO;
            default: return RenderSwizzle::ONE;
          }
        };
        RenderTextureViewDesc desc = RenderTextureViewDesc::Texture2D(pictures.Format(use.picture));
        desc.componentMapping = {channel(0), channel(1), channel(2), channel(3)};
        s.view = texture->createTextureView(desc);
      }
      shown.emplace(use.key, std::move(s));
    }
  }

  // Off-screen target of the title's size gw x gh, scaled like the scene; created at first use.
  OffTarget* Off(uint32_t id, uint32_t gw, uint32_t gh) {
    const uint32_t w = std::max(1u, uint32_t(gw * float(sceneW) / 1280.0f + 0.5f));
    const uint32_t h = std::max(1u, uint32_t(gh * float(sceneH) / 720.0f + 0.5f));
    OffTarget& o = offs[id];
    if (!o.color || o.w != w || o.h != h) {
      if (o.color) frameTextures.push_back(std::move(o.color));
      if (o.depth) frameTextures.push_back(std::move(o.depth));
      if (o.fb) frameFbs.push_back(std::move(o.fb));
      o.color = device->createTexture(RenderTextureDesc::ColorTarget(w, h, kSwapFormat));
      o.depth = device->createTexture(RenderTextureDesc::DepthTarget(w, h, kSceneDepthFormat));
      const RenderTexture* c = o.color.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &c;
      desc.colorAttachmentsCount = 1;
      desc.depthAttachment = o.depth.get();
      o.fb = device->createFramebuffer(desc);
      o.w = w;
      o.h = h;
      o.frame = 0;
    }
    return &o;
  }

  // Resolve of the title (color copy): src -> texture `key` of the same size (created or replaced here).
  RenderTexture* ResolveTarget(uint64_t key, uint32_t w, uint32_t h) {
    auto it = textures.find(key);
    auto sz = texSizes.find(key);
    if (it == textures.end() || sz == texSizes.end() || sz->second != std::make_pair(w, h)) {
      if (it != textures.end()) {
        DropSetsLater(key);
        frameTextures.push_back(std::move(it->second));
      }
      textures[key] = device->createTexture(RenderTextureDesc::ColorTarget(w, h, kSwapFormat));
      texSizes[key] = {w, h};
      texLevels[key] = 1;
    }
    return textures[key].get();
  }
  void ResolveInto(uint64_t key, RenderTexture* src, uint32_t w, uint32_t h) {
    const Section time(*this, kCopies);
    RenderTexture* dst = ResolveTarget(key, w, h);
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(src, RenderTextureLayout::COPY_SOURCE));
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(dst, RenderTextureLayout::COPY_DEST));
    list->copyTexture(dst, src);
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(dst, RenderTextureLayout::SHADER_READ));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(src, RenderTextureLayout::COLOR_WRITE));
  }

  void DropSets(uint64_t texKey) {
    for (auto it = sets.begin(); it != sets.end();) {
      const auto& k = it->first;
      if (k[0] == texKey || k[1] == texKey || k[2] == texKey || k[3] == texKey) it = sets.erase(it);
      else ++it;
    }
  }

  // Descriptor set for four textures (missing ones are white) and their samplers.
  // The sampler heap of D3D12 has 2048 places, i.e. about 500 such sets, and this cache would grow without limit (new
  // levels; every change of filtering needs new sets). Therefore:
  //   - a change of filtering, or more than kSetTrim sets, empties the cache at the start of a frame
  //     (after waiting for the GPU),
  //   - within a frame kSetLimit is a hard limit: above it a substitute set is used.
  static constexpr size_t kSetTrim = 256, kSetLimit = 440;
  uint32_t setFilterGen = 0;
  bool setLimitLogged = false;

  void TrimSets() {
    const uint32_t gen = (g_gameFiltering ? 0x100u : 0u) | uint32_t(std::clamp(g_aniso.load(), 1, 16));
    if (gen != setFilterGen || sets.size() > kSetTrim) {
      WaitIdle();  // freeing them later instead would need room for both in the sampler heap
      setFilterGen = gen;
      sets.clear();
      samplers.clear();
    }
  }

  RenderDescriptorSet* Set(const uint64_t (&tex)[4], const uint16_t (&samp)[4], bool hud = false) {
    const bool game = g_gameFiltering || hud;
    std::array<uint64_t, 8> key;
    bool slotGame[4];
    for (int i = 0; i < 4; ++i) {
      key[i] = tex[i] == kSceneDepthTexKey || textures.count(tex[i]) ? tex[i] : 0;
      // Depth is not filtered; EDRAM copies (Resolve) are sampled as in the title, without anisotropy.
      slotGame[i] = game || key[i] == kSceneDepthTexKey || key[i] == kSceneDepthCopyTexKey || IsResolvedKey(key[i]);
      key[4 + i] = uint64_t(samp[i]) | (slotGame[i] ? 0 : (0x10000 | (uint64_t(g_aniso.load()) << 20))) |
                   (hud ? 0x8000000000ull : 0);
    }
    auto it = sets.find(key);
    if (it != sets.end()) return it->second.get();
    if (sets.size() >= kSetLimit) {  // heap nearly full: a wrong set for one draw is better than a crash
      if (!setLimitLogged) {
        setLimitLogged = true;
        if (FILE* f = DebugLog()) {
          std::fprintf(f, "descriptor set limit (%zu) reached within one frame, substitute used\n", sets.size());
          std::fflush(f);
        }
      }
      return sets.begin()->second.get();
    }
    auto set = device->createDescriptorSet(RenderDescriptorSetDesc(ranges, 8));
    for (uint32_t i = 0; i < 4; ++i) {
      if (key[i] == kSceneDepthTexKey) set->setTexture(i, depth.get(), RenderTextureLayout::DEPTH_READ, depthSrv.get());
      else if (auto s = shown.find(key[i]); s != shown.end())
        set->setTexture(i, s->second.texture, RenderTextureLayout::SHADER_READ, s->second.view.get());
      else set->setTexture(i, textures[key[i]].get(), RenderTextureLayout::SHADER_READ);
      set->setSampler(4 + i, Sampler(samp[i], slotGame[i], hud));
    }
    RenderDescriptorSet* raw = set.get();
    sets[key] = std::move(set);
    return raw;
  }

  // Every 10 s: number and size of the textures and the memory of the graphics card. Textures are not
  // freed yet.
  void LogMemory() {
    static auto last = std::chrono::steady_clock::now();
    const auto now = std::chrono::steady_clock::now();
    if (std::chrono::duration<double>(now - last).count() < 10.0) return;
    last = now;
    double texMb = 0;
    for (const auto& [key, sz] : texSizes) {
      const auto lv = texLevels.find(key);
      const RenderFormat format = FormatOf(key);
      const double texel = double(RenderFormatSize(format)) / (RenderFormatBlockWidth(format) * RenderFormatBlockWidth(format));
      texMb += double(sz.first) * sz.second * texel * ((lv != texLevels.end() && lv->second > 1) ? 4.0 / 3.0 : 1.0);
    }
    texMb /= 1048576.0;
    const GpuBackend::Memory m = gpu->MemoryUse();
    if (FILE* f = DebugLog()) {
      std::fprintf(f, "memory: %zu textures (%.0f MB), %zu of mods (%.0f MB), %zu sets, VRAM %.0f / %.0f MB, system %.0f / %.0f MB\n",
                   texSizes.size(), texMb, pictures.Count(), pictures.UsedMb(), sets.size(), m.used, m.budget, m.systemUsed, m.systemBudget);
      std::fflush(f);
    }
  }

  // Plume does not report a pipeline that the driver has refused: the object exists but is empty, and using it loses the
  // device. So it is checked and logged here.
  bool Valid(std::unique_ptr<RenderPipeline>& p, const char* what) {
    if (gpu->Valid(p.get())) return true;
    if (FILE* f = DebugLog()) {
      std::fprintf(f, "PIPELINE FAILED: %s\n", what);
      std::fflush(f);
    }
    DrainDebug(what);
    p.reset();
    return false;
  }

  // Messages of the validation layer and the state after a lost device.
  void DrainDebug(const char* where) { gpu->Diagnose(where, DebugLog()); }

  // Xenos blend factor -> Plume (kZero = 0, kOne = 1, kSrcColor = 4 ... kSrcAlphaSaturate = 16).
  static RenderBlend XenosBlend(uint32_t f) {
    switch (f) {
      case 0: return RenderBlend::ZERO;
      case 1: return RenderBlend::ONE;
      case 4: return RenderBlend::SRC_COLOR;
      case 5: return RenderBlend::INV_SRC_COLOR;
      case 6: return RenderBlend::SRC_ALPHA;
      case 7: return RenderBlend::INV_SRC_ALPHA;
      case 8: return RenderBlend::DEST_COLOR;
      case 9: return RenderBlend::INV_DEST_COLOR;
      case 10: return RenderBlend::DEST_ALPHA;
      case 11: return RenderBlend::INV_DEST_ALPHA;
      case 12: case 14: return RenderBlend::BLEND_FACTOR;
      case 13: case 15: return RenderBlend::INV_BLEND_FACTOR;
      case 16: return RenderBlend::SRC_ALPHA_SAT;
    }
    return RenderBlend::ONE;
  }
  static RenderBlendOperation XenosOp(uint32_t f) {
    switch (f) {
      case 1: return RenderBlendOperation::SUBTRACT;
      case 2: return RenderBlendOperation::MIN;
      case 3: return RenderBlendOperation::MAX;
      case 4: return RenderBlendOperation::REV_SUBTRACT;
    }
    return RenderBlendOperation::ADD;
  }

  // Pipeline for shaders, RB_BLENDCONTROL and RB_DEPTHCONTROL of the title (created at first use). RB_DEPTHCONTROL
  // (device + 10548): bit 0 stencil, 1 depth test, 2 depth write, 4-6 depth function. The stencil is reduced to "mark"
  // (always, replace with 1), because only the shadows need it.
  RenderPipeline* Pipeline(uint32_t shader, uint32_t pixel, uint32_t bc, uint32_t dc, uint32_t kind = 0) {
    if (shader >= vs.size() || !vs[shader]) shader = 0;
    if (pixel >= ps.size() || !ps[pixel]) pixel = 0;
    if (kind == 1) pixel = 0, bc = 0x00010001, dc = 0x36;  // shadow map: depth test LEQUAL + write
    dc &= 0x77;
    const uint64_t key = Key(shader, pixel, bc, dc, kind);
    auto it = pipelines.find(key);
    if (it != pipelines.end()) return it->second.get();
    if (warmTotal && TakeReady() && (it = pipelines.find(key)) != pipelines.end()) return it->second.get();
    const auto t0 = std::chrono::steady_clock::now();
    auto p = MakePipeline(shader, pixel, bc, dc, kind);
    g_cost.pipeMs += MsSince(t0);
    ++g_cost.pipes;
    char what[96];
    std::snprintf(what, sizeof(what), "scene vs=%u ps=%u blend=%08X dc=%02X kind=%u", shader, pixel, bc, dc, kind);
    if (Valid(p, what)) Remember(shader, pixel, bc, dc, kind);
    RenderPipeline* raw = p.get();
    pipelines[key] = std::move(p);
    return raw;
  }

  static const char* EntryName(bool pixelShader, uint32_t i) {
    const uint32_t n = uint32_t(pixelShader ? TitleShaders().ps.size() : TitleShaders().vs.size());
    return i == 0 ? "-" : i <= n ? (pixelShader ? TitleShaders().ps : TitleShaders().vs)[i - 1].name : "bink";
  }

  // Adds a pipeline to the list, with shader names, because the numbers can change with a new build.
  void Remember(uint32_t shader, uint32_t pixel, uint32_t bc, uint32_t dc, uint32_t kind) {
    if (shader == 0 && pixel == 0) return;  // the test pipeline of Init
    if (FILE* f = platform::Open(PipelineListPath(), "a")) {
      std::fprintf(f, "%u %s %s %08X %02X\n", kind, EntryName(false, shader), EntryName(true, pixel), bc, dc);
      std::fclose(f);
    }
  }

  bool TakeReady() {
    std::vector<std::pair<uint64_t, std::unique_ptr<RenderPipeline>>> got;
    {
      std::lock_guard<std::mutex> l(warmMu);
      got.swap(warmReady);
    }
    for (auto& [key, p] : got)
      if (gpu->Valid(p.get())) pipelines.try_emplace(key, std::move(p));
    if (warmLeft.load() == 0 && got.empty()) warmTotal = 0;
    return !got.empty();
  }

  static std::filesystem::path WarmedPath() {
    return PipelineListPath().replace_filename("native_renderer_driver_cache.txt");
  }
  // Graphics card, driver version and table: when one of them changes, the driver has to compile everything again.
  std::string DriverId() const {
    const size_t table = std::size(kSeenPipelines) + std::size(kLikelyPipelines) + std::size(kBlendModes) + vs.size() * ps.size();
    return gpu->DriverId() + ' ' + std::to_string(table);
  }

  // Creates all known pipelines before the first frame, so that none has to be compiled in the middle of the game. The
  // first start with a driver version also compiles the likely ones, those with every blend mode of the title, and then
  // each vertex shader with each pixel shader: a new depth or blend state costs little once the driver knows the
  // shaders. Later starts find the results in the cache of the driver. The game waits for this at its first Present
  // (SubmitFrame).
  void Prewarm() {
    const auto start = std::chrono::steady_clock::now();
    auto items = std::make_shared<std::vector<WarmItem>>();
    std::unordered_map<std::string, uint32_t> vsBy, psBy;
    for (uint32_t i = 0; i < vs.size(); ++i) vsBy.emplace(EntryName(false, i), i);
    for (uint32_t i = 0; i < ps.size(); ++i) psBy.emplace(EntryName(true, i), i);
    std::unordered_map<uint64_t, bool> known;
    auto add = [&](uint32_t kind, const char* v, const char* p, uint32_t bc, uint32_t dc, bool keep) {
      const auto a = vsBy.find(v), b = psBy.find(p);
      if (kind > 1 || a == vsBy.end() || b == psBy.end() || !vs[a->second] || !ps[b->second]) return;
      dc &= 0x77;
      if (known.emplace(Key(a->second, b->second, bc, dc, kind), true).second)
        items->push_back({a->second, b->second, bc, dc, kind, keep});
    };
    for (const PipelineEntry& e : kSeenPipelines) add(e.kind, e.vs, e.ps, e.blend, e.depth, true);
    if (FILE* f = platform::Open(PipelineListPath(), "r")) {
      unsigned kind, bc, dc;
      char v[128], p[128];
      while (items->size() < 4096 && std::fscanf(f, "%u %127s %127s %x %x", &kind, v, p, &bc, &dc) == 5)
        add(kind, v, p, bc, dc, true);
      std::fclose(f);
    }
    const std::string driver = DriverId();
    char last[96] = {};
    if (FILE* f = platform::Open(WarmedPath(), "r")) {
      if (!std::fgets(last, sizeof(last), f)) last[0] = 0;
      std::fclose(f);
    }
    const bool first = driver != last;
#if !defined(__ANDROID__) && !defined(__SWITCH__)
    if (first) {
      for (const PipelineEntry& e : kLikelyPipelines) add(e.kind, e.vs, e.ps, e.blend, e.depth, false);
      const size_t pairs = items->size();
      for (size_t i = 0; i < pairs; ++i) {
        const WarmItem e = (*items)[i];
        if (e.kind != 0) continue;
        const char *v = EntryName(false, e.shader), *p = EntryName(true, e.pixel);
        for (uint32_t bc : kBlendModes) add(0, v, p, bc, bc == 0x00010001 ? 0x36 : 0x32, false);
      }
      const uint32_t vsCount = uint32_t(TitleShaders().vs.size()), psCount = uint32_t(TitleShaders().ps.size());
      for (uint32_t v = 0; v <= vsCount; ++v) {
        add(1, EntryName(false, v), "-", 0x00010001, 0x36, false);
        for (uint32_t p = 0; p <= psCount; ++p) add(0, EntryName(false, v), EntryName(true, p), 0x00010001, 0x36, false);
      }
    }
#endif

#if defined(__PS4__)
    // Avoid spawning multiple concurrent Mesa/ACO shader-compiler threads on PS4.
    warmTotal = int(items->size());
    warmLeft = 0;
    return;
#endif
    warmTotal = int(items->size());
    warmLeft = warmTotal;
    auto next = std::make_shared<std::atomic<size_t>>(0);
#if defined(__ANDROID__) || defined(__SWITCH__)
    const unsigned n = std::clamp(std::thread::hardware_concurrency() / 2, 1u, 2u);
#else
    const unsigned n = std::clamp(std::thread::hardware_concurrency() / 2, 1u, 8u);
#endif
    static auto* warmThreads = new std::vector<std::thread>();  // avoid std::thread::detach() (throws on Switch/libnx)
    for (unsigned t = 0; t < n; ++t)
      warmThreads->emplace_back([this, items, next] {  // the Renderer lives until the end of the process (ThreadMain)
        platform::SetThreadPriority(platform::Priority::kBelowNormal);
        for (size_t i; (i = next->fetch_add(1)) < items->size();) {
          const WarmItem& e = (*items)[i];
          auto p = MakePipeline(e.shader, e.pixel, e.bc, e.dc, e.kind);
          if (e.keep) {
            std::lock_guard<std::mutex> l(warmMu);
            warmReady.emplace_back(Key(e.shader, e.pixel, e.bc, e.dc, e.kind), std::move(p));
          }
          --warmLeft;
        }
      });
#if !defined(__ANDROID__) && !defined(__SWITCH__)
    while (warmLeft.load() > 0 && MsSince(start) < kWarmLimitMs) std::this_thread::sleep_for(std::chrono::milliseconds(2));
#endif
    const int left = warmLeft.load();  // mobile/console: warm asynchronously during Ubisoft FMV for faster startup
    TakeReady();
    if (first && left == 0)
      if (FILE* f = platform::Open(WarmedPath(), "w")) {
        std::fputs(driver.c_str(), f);
        std::fclose(f);
      }
    if (FILE* f = DebugLog()) {
      std::fprintf(f, "pipelines: %d of %zu ready after %.0f ms (%s)\n", int(items->size()) - left, items->size(), MsSince(start),
                   first ? "first start with this driver" : "driver cache");
      std::fflush(f);
    }
  }

  static uint64_t Key(uint32_t shader, uint32_t pixel, uint32_t bc, uint32_t dc, uint32_t kind) {
    const uint64_t bkey = (bc & 0x1FFF) | (((bc >> 16) & 0x1FFF) << 13);
    return (uint64_t(kind) << 60) | (uint64_t(shader & 0x3FF) << 50) | (uint64_t(pixel & 0x3FF) << 40) |
           (uint64_t(dc) << 26) | bkey;
  }

  // Only creates it (any thread).
  std::unique_ptr<RenderPipeline> MakePipeline(uint32_t shader, uint32_t pixel, uint32_t bc, uint32_t dc, uint32_t kind) {
    const bool blend = bc != 0x00010001;
    RenderBlendDesc bd;
    bd.blendEnabled = blend;
    bd.srcBlend = XenosBlend(bc & 31);
    bd.blendOp = XenosOp((bc >> 5) & 7);
    bd.dstBlend = XenosBlend((bc >> 8) & 31);
    // D3D12 does not allow color factors for the alpha channel (e.g. multiplying with DEST_COLOR in both, blend
    // 00080008 of soft smoke): the pipeline was not created and the draw was lost. For alpha they become the matching
    // alpha factors, which is what the hardware does anyway.
    auto alphaOnly = [](RenderBlend f) {
      switch (f) {
        case RenderBlend::SRC_COLOR: return RenderBlend::SRC_ALPHA;
        case RenderBlend::INV_SRC_COLOR: return RenderBlend::INV_SRC_ALPHA;
        case RenderBlend::DEST_COLOR: return RenderBlend::DEST_ALPHA;
        case RenderBlend::INV_DEST_COLOR: return RenderBlend::INV_DEST_ALPHA;
        default: return f;
      }
    };
    bd.srcBlendAlpha = alphaOnly(XenosBlend((bc >> 16) & 31));
    bd.blendOpAlpha = XenosOp((bc >> 21) & 7);
    bd.dstBlendAlpha = alphaOnly(XenosBlend((bc >> 24) & 31));
    RenderGraphicsPipelineDesc desc;
    desc.pipelineLayout = layout.get();
    desc.vertexShader = vs[shader].get();
    desc.pixelShader = kind == 1 ? nullptr : ps[pixel].get();
    desc.renderTargetFormat[0] = kSwapFormat;
    desc.renderTargetBlend[0] = bd;
    desc.renderTargetCount = kind == 1 ? 0 : 1;  // shadow map: depth only
    desc.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
    desc.cullMode = RenderCullMode::NONE;
    desc.depthEnabled = (dc & 2) != 0;
    desc.depthWriteEnabled = (dc & 4) != 0;
    desc.depthFunction = XenosCompare(dc >> 4);
    desc.depthTargetFormat = kind == 1 ? kDepthFormat : kSceneDepthFormat;
    if (kind != 1 && (dc & 1)) {
      desc.stencilEnabled = true;
      desc.stencilReadMask = desc.stencilWriteMask = 0xFF;
      desc.stencilReference = 1;
      desc.stencilFrontFace.passOp = RenderStencilOp::REPLACE;
      desc.stencilFrontFace.compareFunction = RenderComparisonFunction::ALWAYS;
      desc.stencilBackFace = desc.stencilFrontFace;
    }
    return device->createGraphicsPipeline(desc);
  }

  uint32_t sceneW = 0, sceneH = 0;  // size of the scene target (CreateFramebuffers)
  int sceneScale = 1;  // scale it was created with (0 = size of the window)

  // SMAA targets in the size of the scene, and descriptor sets (after AreaTex / SearchTex were uploaded in Init).
  void CreateSmaaTargets(uint32_t w, uint32_t h) {
    if (!smaaLinear || !textures.count(kAreaTexKey) || !textures.count(kSearchTexKey)) return;
    smaaMask = device->createTexture(RenderTextureDesc::DepthTarget(w, h, kSmaaMaskFormat));
    auto target = [&](std::unique_ptr<RenderTexture>& tex, std::unique_ptr<RenderFramebuffer>& fb, RenderFormat fmt, bool mask) {
      tex = device->createTexture(RenderTextureDesc::ColorTarget(w, h, fmt));
      const RenderTexture* color = tex.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      if (mask) desc.depthAttachment = smaaMask.get();
      fb = device->createFramebuffer(desc);
    };
    target(smaaEdges, smaaEdgesFb, RenderFormat::R8G8_UNORM, true);
    target(smaaWeights, smaaWeightsFb, RenderFormat::R8G8B8A8_UNORM, true);
    target(smaaOut, smaaOutFb, kSwapFormat, false);
    auto set = [&](std::unique_ptr<RenderDescriptorSet>& s, std::initializer_list<const RenderTexture*> tex) {
      s = device->createDescriptorSet(RenderDescriptorSetDesc(smaaRanges, 5));
      uint32_t i = 0;
      for (const RenderTexture* t : tex) s->setTexture(i++, const_cast<RenderTexture*>(t), RenderTextureLayout::SHADER_READ);
      for (; i < 3; ++i) s->setTexture(i, textures[0].get(), RenderTextureLayout::SHADER_READ);
      s->setSampler(3, smaaLinear.get());
      s->setSampler(4, smaaPoint.get());
    };
    set(smaaEdgeSet, {scene.get()});
    set(smaaWeightSet, {smaaEdges.get(), textures[kAreaTexKey].get(), textures[kSearchTexKey].get()});
    set(smaaBlendSet, {scene.get(), smaaWeights.get()});
    smaaPresentSet = device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges));
    smaaPresentSet->setTexture(0, smaaOut.get(), RenderTextureLayout::SHADER_READ);
    {
      const RenderTexture* color = smaaOut.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      desc.depthAttachment = depth.get();
      otherSceneFb = device->createFramebuffer(desc);
      desc.depthAttachmentReadOnly = true;
      otherSceneFbRO = device->createFramebuffer(desc);
    }
    set(otherEdgeSet, {smaaOut.get()});
    set(otherBlendSet, {smaaOut.get(), smaaWeights.get()});
    if (sceneScale > 0 && g_resPercent != 100) {
      Targets& t = hudTargets;
      t.w = uint32_t(ResPixels(1280));
      t.h = uint32_t(float(ResPixels(720)) / r3port::SurfaceAspectY(swap->getWidth(), swap->getHeight()) + 0.5f);
      t.color = device->createTexture(RenderTextureDesc::ColorTarget(t.w, t.h, kSwapFormat));
      t.depth = device->createTexture(RenderTextureDesc::DepthTarget(t.w, t.h, kSceneDepthFormat));
      t.work = device->createTexture(RenderTextureDesc::ColorTarget(t.w, t.h, kSwapFormat));
      const RenderTexture* color = t.color.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      t.colorFb = device->createFramebuffer(desc);
      desc.depthAttachment = t.depth.get();
      t.fb = device->createFramebuffer(desc);
      const RenderTexture* work = t.work.get();
      desc.colorAttachments = &work;
      desc.depthAttachment = nullptr;
      t.workFb = device->createFramebuffer(desc);
      t.set = device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges));
      t.set->setTexture(0, t.color.get(), RenderTextureLayout::SHADER_READ);
      set(t.workSet, {t.color.get()});
      set(scaleSet, {scene.get()});
      scaleSet->setTexture(1, depth.get(), RenderTextureLayout::DEPTH_READ, depthSrv.get());
      set(otherScaleSet, {smaaOut.get()});
      otherScaleSet->setTexture(1, depth.get(), RenderTextureLayout::DEPTH_READ, depthSrv.get());
    }
  }

  // After a pass from the scene to smaaOut: smaaOut becomes the scene, which saves the copy back. The old picture stays
  // where it was until the next pass of this kind or the next frame. Not on the HUD targets.
  void SwapPicture() {
    std::swap(scene, smaaOut);
    std::swap(sceneFb, otherSceneFb);
    std::swap(sceneFbRO, otherSceneFbRO);
    std::swap(sceneColorFb, smaaOutFb);
    std::swap(sceneSet, smaaPresentSet);
    std::swap(smaaEdgeSet, otherEdgeSet);
    std::swap(smaaBlendSet, otherBlendSet);
    std::swap(scaleSet, otherScaleSet);
  }

  void SwapTargets() {
    Targets& t = hudTargets;
    std::swap(sceneFb, t.fb);
    std::swap(sceneColorFb, t.colorFb);
    std::swap(smaaOutFb, t.workFb);
    std::swap(sceneSet, t.set);
    std::swap(smaaEdgeSet, t.workSet);
    std::swap(scene, t.color);
    std::swap(depth, t.depth);
    std::swap(smaaOut, t.work);
    std::swap(sceneW, t.w);
    std::swap(sceneH, t.h);
    onHudTargets = !onHudTargets;
  }

  // The scene and its depth into the unscaled targets, which are the current ones afterwards. from, to: rectangle of the
  // picture in both (x, y, width, height).
  bool ToHudTargets(const std::array<float, 4>& from, const std::array<float, 4>& to, bool withDepth) {
    const Section time(*this, kScale);
    Targets& t = hudTargets;
    if (onHudTargets || !t.color || !scaleSet || !gpu->Valid(scalePipe.get()) || !gpu->Valid(scaleColorPipe.get())) return false;
    auto* m = static_cast<float*>(scaleBuf->map());
    m[0] = from[2] / to[2];
    m[1] = from[3] / to[3];
    m[2] = from[0] - to[0] * m[0];
    m[3] = from[1] - to[1] * m[1];
    scaleBuf->unmap();
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
    if (withDepth) list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_READ));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(t.color.get(), RenderTextureLayout::COLOR_WRITE));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(t.depth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(t.fb.get());
    list->setViewports(RenderViewport(0.0f, 0.0f, float(t.w), float(t.h)));
    list->setScissors(RenderRect(0, 0, t.w, t.h));
    list->clearDepthStencil(true, true, 1.0f, 0);
    list->setPipeline(withDepth ? scalePipe.get() : scaleColorPipe.get());
    list->setGraphicsPipelineLayout(smaaLayout.get());
    list->setGraphicsDescriptorSet(scaleSet.get(), 0);
    list->setGraphicsRootDescriptor(RenderBufferReference(scaleBuf.get()), 0);
    list->drawInstanced(3, 1, 0, 0);
    SwapTargets();
    return true;
  }

  bool SmaaReady() const { return smaaPresentSet && smaaEdgePipe && smaaWeightPipe && smaaBlendPipe; }
  // SMAA 1x on the scene -> smaaOut.
  bool RunSmaa() {
    if (!SmaaReady()) return false;
    auto* m = static_cast<float*>(smaaBuf->map());
    m[0] = 1.0f / float(sceneW);
    m[1] = 1.0f / float(sceneH);
    m[2] = float(sceneW);
    m[3] = float(sceneH);
    smaaBuf->unmap();
    list->setViewports(RenderViewport(0.0f, 0.0f, float(sceneW), float(sceneH)));
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
    list->setGraphicsPipelineLayout(smaaLayout.get());
    struct Pass {
      RenderTexture* out;
      RenderFramebuffer* fb;
      RenderPipeline* pipe;
      RenderDescriptorSet* set;
    } passes[3] = {{smaaEdges.get(), smaaEdgesFb.get(), smaaEdgePipe.get(), smaaEdgeSet.get()},
                   {smaaWeights.get(), smaaWeightsFb.get(), smaaWeightPipe.get(), smaaWeightSet.get()},
                   {smaaOut.get(), smaaOutFb.get(), smaaBlendPipe.get(), smaaBlendSet.get()}};
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(smaaMask.get(), RenderTextureLayout::DEPTH_WRITE));
    for (const Pass& p : passes) {
      list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(p.out, RenderTextureLayout::COLOR_WRITE));
      list->setFramebuffer(p.fb);
      list->clearColor(0, RenderColor(0.0f, 0.0f, 0.0f, 0.0f));
      if (p.out == smaaEdges.get()) list->clearDepth(true, 1.0f);
      list->setPipeline(p.pipe);
      list->setGraphicsPipelineLayout(smaaLayout.get());
      list->setGraphicsDescriptorSet(p.set, 0);
      list->setGraphicsRootDescriptor(RenderBufferReference(smaaBuf.get()), 0);
      list->drawInstanced(3, 1, 0, 0);
      list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(p.out, RenderTextureLayout::SHADER_READ));
    }
    return true;
  }

  // --- Overlays of the runtime (Dear ImGui) ------------------------------------------------------------------
  // The GPU backend normally draws them. With the null backend app_bridge.cpp records them on the UI thread and they
  // are drawn here (r3_imgui.hlsl).
  std::unique_ptr<RenderPipelineLayout> imLayout;
  std::unique_ptr<RenderShader> imVs, imPs;
  std::unique_ptr<RenderPipeline> imPipe;
  std::unique_ptr<RenderSampler> imSampler;
  RenderDescriptorRange imRanges[2] = {RenderDescriptorRange(RenderDescriptorRangeType::TEXTURE, 0, 1),
                                       RenderDescriptorRange(RenderDescriptorRangeType::SAMPLER, 1, 1)};
  struct ImTex {
    std::unique_ptr<RenderTexture> tex;
    std::unique_ptr<RenderDescriptorSet> set;
  };
  struct HostImTex {
    ImTex im;
    std::weak_ptr<const r3port::OverlayTexture> source;
  };
  std::unordered_map<uint64_t, HostImTex> imTextures;  // OverlayTexture::id
  std::vector<uint32_t> imIdx;

  // Texture of an overlay on the GPU (uploaded at first use).
  RenderDescriptorSet* ImTexture(const std::shared_ptr<const r3port::OverlayTexture>& t) {
    if (auto it = imTextures.find(t->id); it != imTextures.end()) return it->second.im.set.get();
    const uint32_t w = t->width, h = t->height, row = (w + 63) & ~63u;
    auto staging = device->createBuffer(RenderBufferDesc::UploadBuffer(uint64_t(row) * 4 * h));
    auto* dst = static_cast<uint8_t*>(staging->map());
    for (uint32_t y = 0; y < h; ++y)
      std::memcpy(dst + size_t(y) * row * 4, t->rgba.data() + size_t(y) * w * 4, size_t(w) * 4);
    staging->unmap();
    HostImTex e;
    e.source = t;
    e.im.tex = device->createTexture(RenderTextureDesc::Texture2D(w, h, 1, RenderFormat::R8G8B8A8_UNORM));
    e.im.set = device->createDescriptorSet(RenderDescriptorSetDesc(imRanges, 2));
    e.im.set->setTexture(0, e.im.tex.get(), RenderTextureLayout::SHADER_READ);
    e.im.set->setSampler(1, imSampler.get());
    RenderTexture* tex = e.im.tex.get();
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(tex, RenderTextureLayout::COPY_DEST));
    list->copyTextureRegion(RenderTextureCopyLocation::Subresource(tex),
                            RenderTextureCopyLocation::PlacedFootprint(staging.get(), RenderFormat::R8G8B8A8_UNORM, w, h,
                                                                       1, row, 0));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(tex, RenderTextureLayout::SHADER_READ));
    imStaging.push_back(std::move(staging));
    return (imTextures[t->id] = std::move(e)).im.set.get();
  }

  // Overlays from the UI thread (r3port::Overlay) on top of the picture, while the command list is being recorded.
  void RenderHostOverlay(const r3port::OverlayFrame& f) {
    if (!imPipe || f.items.empty() || f.vertices.empty() || f.width <= 0 || f.height <= 0) return;
    for (auto it = imTextures.begin(); it != imTextures.end();) {
      if (it->second.source.expired()) {
        frameTextures.push_back(std::move(it->second.im.tex));
        frameSets.push_back(std::move(it->second.im.set));
        it = imTextures.erase(it);
      } else {
        ++it;
      }
    }
    if (!imWhite) {
      imWhite = std::make_shared<r3port::OverlayTexture>();
      imWhite->width = imWhite->height = 1;  // id 0: the overlays count from 1
      imWhite->rgba.assign(4, 255);
    }
    auto fill = [&](std::unique_ptr<RenderBuffer>& buf, size_t& cap, const void* data, size_t n, RenderBufferDesc desc) {
      if (n > cap) {
        cap = n + n / 2 + 65536;
        desc.size = cap;
        buf = device->createBuffer(desc);
      }
      std::memcpy(buf->map(), data, n);
      buf->unmap();
    };
    const size_t ibytes = f.indices.size() * 4;
    fill(imVbuf, imVcap, f.vertices.data(), f.vertices.size() * sizeof(r3port::OverlayVertex), RenderBufferDesc::UploadBuffer(0, RenderBufferFlag::STORAGE));
    fill(imIbuf, imIcap, f.indices.data(), ibytes, RenderBufferDesc::IndexBuffer(0, RenderHeapType::UPLOAD));
    auto* c = static_cast<float*>(imCbuf->map());
    c[0] = 2.0f / f.width;
    c[1] = -2.0f / f.height;
    c[2] = -1.0f;
    c[3] = 1.0f;
    imCbuf->unmap();
    std::vector<RenderDescriptorSet*> itemSets;
    for (const auto& it : f.items) itemSets.push_back(ImTexture(it.texture ? it.texture : imWhite));
    list->setViewports(RenderViewport(0.0f, 0.0f, float(f.pixelW), float(f.pixelH)));
    list->setPipeline(imPipe.get());
    list->setGraphicsPipelineLayout(imLayout.get());
    list->setGraphicsRootDescriptor(RenderBufferReference(imCbuf.get()), 0);
    list->setGraphicsRootDescriptor(RenderBufferReference(imVbuf.get()), 1);
    RenderIndexBufferView iview(imIbuf.get(), uint32_t(ibytes), RenderFormat::R32_UINT);
    list->setIndexBuffer(&iview);
    for (size_t i = 0; i < f.items.size(); ++i) {
      const auto& it = f.items[i];
      list->setGraphicsDescriptorSet(itemSets[i], 0);
      list->setScissors(RenderRect(it.clip[0], it.clip[1], it.clip[2], it.clip[3]));
      list->drawIndexedInstanced(it.indexCount, 1, it.firstIndex, 0, 0);
    }
  }
  std::shared_ptr<r3port::OverlayTexture> imWhite;

  bool InitOverlays() {
    RenderDescriptorSetDesc sd(imRanges, 2);
    RenderRootDescriptorDesc roots[2] = {RenderRootDescriptorDesc(0, 1, RenderRootDescriptorType::CONSTANT_BUFFER),
                                         RenderRootDescriptorDesc(1, 1, RenderRootDescriptorType::SHADER_RESOURCE)};
    RenderPipelineLayoutDesc ld;
    ld.descriptorSetDescs = &sd;
    ld.descriptorSetDescsCount = 1;
    ld.rootDescriptorDescs = roots;
    ld.rootDescriptorDescsCount = 2;
    imLayout = device->createPipelineLayout(ld);
    imVs = Shader(R3_SHADER(r3ImguiVs), "VSMain");
    imPs = Shader(R3_SHADER(r3ImguiPs), "PSMain");
    RenderBlendDesc bd;
    bd.blendEnabled = true;
    bd.srcBlend = RenderBlend::SRC_ALPHA;
    bd.dstBlend = RenderBlend::INV_SRC_ALPHA;
    bd.blendOp = RenderBlendOperation::ADD;
    bd.srcBlendAlpha = RenderBlend::ONE;
    bd.dstBlendAlpha = RenderBlend::INV_SRC_ALPHA;
    bd.blendOpAlpha = RenderBlendOperation::ADD;
    RenderGraphicsPipelineDesc pd;
    pd.pipelineLayout = imLayout.get();
    pd.vertexShader = imVs.get();
    pd.pixelShader = imPs.get();
    pd.renderTargetFormat[0] = kSwapFormat;
    pd.renderTargetBlend[0] = bd;
    pd.renderTargetCount = 1;
    pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
    pd.cullMode = RenderCullMode::NONE;
    imPipe = device->createGraphicsPipeline(pd);
    if (!Valid(imPipe, "overlays")) {
      imPipe.reset();
      return false;
    }
    RenderSamplerDesc smp;
    smp.minFilter = smp.magFilter = RenderFilter::LINEAR;
    smp.mipmapMode = RenderMipmapMode::NEAREST;
    smp.addressU = smp.addressV = smp.addressW = RenderTextureAddressMode::CLAMP;
    imSampler = device->createSampler(smp);
    return true;
  }

  // Without anti-aliasing the title's copies before and after its MLAA are the same picture, so the second one can take
  // the first later.
  bool SameCopy(const Frame& fr, size_t at, size_t occlusionAt, bool aaSwaps) {
    if (!lastCopy || (occlusionAt > lastCopyAt && occlusionAt <= at)) return false;
    for (size_t i = lastCopyAt + 1; i < at; ++i) {
      const Batch& c = fr.batches[i];
      if ((c.kind == 0 && !c.offscreen) || c.kind == 2 || c.kind == 5 || (c.kind == 3 && aaSwaps)) return false;
    }
    lateResolves[fr.batches[at].resolveKey] = {lastCopy, sceneW, sceneH, {}, false, true};
    return true;
  }

  // Copy of the scene color (kSceneColorTexKey) at the draw that uses it.
  // The title copies the whole picture up to five times per frame, mostly for its MLAA, which is replaced here, and then
  // nobody reads the copies. So a copy that nothing later in the frame reads waits. It is made at the beginning of the
  // next frame, unless that frame makes a new one first: the title may stop drawing and go on using the last picture, for
  // example behind a menu. False: copy now.
  bool ResolveLater(const Frame& fr, size_t at, size_t occlusionAt, bool aaSwaps) {
    const Batch& b = fr.batches[at];
    auto draws = [](const Batch& c) { return (c.kind == 0 && !c.offscreen) || c.kind == 2 || c.kind == 5; };
    bool kept = true, leaves = false;  // the source keeps this picture; later draws go to another texture
    bool changes = false;              // another pass from the scene to smaaOut follows
    for (size_t i = at + 1; i < fr.batches.size(); ++i) {
      const Batch& c = fr.batches[i];
      if (c.kind == 4 && c.resolveKey == b.resolveKey) return true;  // replaced before anything could read it
      if (Reads(c, b.resolveKey)) return false;
      if (c.kind == 5 || c.kind == 3) changes = true;
      if (c.kind == 5 || (!leaves && (draws(c) || i == occlusionAt))) kept = false;
      if (c.kind == 3 && aaSwaps) {
        if (leaves) kept = false;
        leaves = true;
      }
    }
    if (b.resolveSrc) return false;
    bool empty = !occlusionAt || occlusionAt > at;  // nothing drawn yet: only the color of the clear
    for (size_t i = 0; i < at && empty; ++i) empty = !draws(fr.batches[i]) && fr.batches[i].kind != 3;
    if (!empty && !kept) {  // with the HUD on top soon: is it the picture right after the title's MLAA?
      size_t i = at;
      while (i > 0 && fr.batches[i].kind != 3 && !draws(fr.batches[i])) --i;
      if (fr.batches[i].kind != 3 || (occlusionAt && occlusionAt > i)) return SameCopy(fr, at, occlusionAt, aaSwaps);
      if (onHudTargets) {  // the scene in its own size is still there
        lateResolves[b.resolveKey] = {hudTargets.color.get(), hudTargets.w, hudTargets.h, {}};
        return true;
      }
      if (!aaSwaps || changes) return SameCopy(fr, at, occlusionAt, aaSwaps);
      lateResolves[b.resolveKey] = {smaaOut.get(), sceneW, sceneH, {}, true};  // the scene before SMAA
      return true;
    }
    if (!empty && !leaves && occlusionAt == fr.batches.size()) return false;
    lateResolves[b.resolveKey] = {empty ? nullptr : scene.get(), sceneW, sceneH, ClearColor(fr)};
    return true;
  }
  // Does a draw from `at` on test the depth or stencil that is there now?
  static bool NeedsDepth(const Frame& fr, size_t at) {
    for (size_t i = at; i < fr.batches.size(); ++i) {
      const Batch& b = fr.batches[i];
      if (b.kind == 0 && b.offscreen) continue;
      if (b.clearDepth) return false;
      if (b.kind == 0 && (b.softDepth || (b.depthCtl & 3))) return true;
    }
    return false;
  }
  static bool WritesDepth(const Batch& b) { return (b.depthCtl & 5) != 0; }  // depth write or stencil
  static bool Reads(const Batch& b, uint64_t key) {
    return b.kind != 4 && (b.tex[0] == key || b.tex[1] == key || b.tex[2] == key || b.tex[3] == key);
  }
  static RenderColor ClearColor(const Frame& fr) {  // as in the title; it shows through gaps in the sky
    const uint32_t c = fr.clearColor;
    return RenderColor(((c >> 16) & 255) / 255.0f, ((c >> 8) & 255) / 255.0f, (c & 255) / 255.0f, 1.0f);
  }
  // At the beginning of a frame, before the targets are cleared.
  void MakeLateResolves(const Frame& fr) {
    bool smaaDone = false;
    for (const bool smaa : {false, true}) {  // those with SMAA last, because it writes to the other texture
      for (const auto& [key, late] : lateResolves) {
        if (late.smaa != smaa) continue;
        bool needed = std::any_of(fr.batches.begin(), fr.batches.end(), [&, k = key](const Batch& b) { return b.kind == 1 && Reads(b, k); });
        if (!needed) {
          const auto first = std::find_if(fr.batches.begin(), fr.batches.end(), [&, k = key](const Batch& b) {
            return Reads(b, k) || (b.kind == 4 && b.resolveKey == k);
          });
          needed = first == fr.batches.end() || first->kind != 4;
        }
        if (!needed) continue;
        if (static int logged = 0; logged < 40) {
          ++logged;
          if (FILE* f = DebugLog()) std::fprintf(f, "copy of the last picture made late: %llX\n", static_cast<unsigned long long>(key)), std::fflush(f);
        }
        if (late.smaa && !smaaDone && late.src == smaaOut.get() && !onHudTargets && SmaaReady()) {
          SwapPicture();
          SmaaIntoScene();
          smaaDone = true;
        }
        if (late.src) {
          ResolveInto(key, smaaDone && !late.copy ? scene.get() : late.src, late.w, late.h);
          if (late.copy) list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(late.src, RenderTextureLayout::SHADER_READ));
          continue;
        }
        RenderTexture* dst = ResolveTarget(key, late.w, late.h);
        const RenderTexture* color = dst;
        RenderFramebufferDesc desc;
        desc.colorAttachments = &color;
        desc.colorAttachmentsCount = 1;
        frameFbs.push_back(device->createFramebuffer(desc));
        list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(dst, RenderTextureLayout::COLOR_WRITE));
        list->setFramebuffer(frameFbs.back().get());
        list->clearColor(0, late.color);
        list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(dst, RenderTextureLayout::SHADER_READ));
      }
    }
    lateResolves.clear();
  }

  void CopySceneColor() {
    const Section time(*this, kCopies);
    ResolveInto(kSceneColorTexKey, scene.get(), sceneW, sceneH);
    list->setFramebuffer(sceneFb.get());
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
  }

  // Copy of the scene depth to an 8:8:8:8 texture in the title's layout, before the first soft particles of a frame.
  void CopySceneDepth() {
    const Section time(*this, kCopies);
    RenderTexture* dc = textures[kSceneDepthCopyTexKey].get();
    if (!dc || !depthCopyPipe || !depthCopySet || onHudTargets) return;
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_READ));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(dc, RenderTextureLayout::COLOR_WRITE));
    list->setFramebuffer(depthCopyFb.get());
    list->setViewports(RenderViewport(0.0f, 0.0f, float(sceneW), float(sceneH)));
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
    list->setPipeline(depthCopyPipe.get());
    list->setGraphicsPipelineLayout(presentLayout.get());
    list->setGraphicsDescriptorSet(depthCopySet.get(), 0);
    list->drawInstanced(3, 1, 0, 0);
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(dc, RenderTextureLayout::SHADER_READ));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(sceneFb.get());
  }

  // SMAA at the place of the title's MLAA: scene (without HUD) -> smaaOut, which becomes the scene; the HUD is drawn after
  // it. Leaves the scene target set for further draws (the caller sets the viewport).
  bool SmaaIntoScene() {
    const Section time(*this, kSmaa);
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
    const bool ok = RunSmaa();
    if (ok) SwapPicture();
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::COLOR_WRITE));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(sceneFb.get());
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
    return true;
  }

  // Red correction of the title (last pass over the picture): scene -> smaaOut, which becomes the scene.
  void RedIntoScene(uint32_t constOffset) {
    const Section time(*this, kRed);
    if (!redPipe || !smaaEdgeSet || !smaaOutFb || !smaaPresentSet) return;
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(smaaOut.get(), RenderTextureLayout::COLOR_WRITE));
    list->setFramebuffer(smaaOutFb.get());
    list->setViewports(RenderViewport(0.0f, 0.0f, float(sceneW), float(sceneH)));
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
    list->setPipeline(redPipe.get());
    list->setGraphicsPipelineLayout(smaaLayout.get());
    list->setGraphicsDescriptorSet(smaaEdgeSet.get(), 0);
    list->setGraphicsRootDescriptor(RenderBufferReference(cbuf.get(), constOffset), 0);
    list->drawInstanced(3, 1, 0, 0);
    if (onHudTargets) {
      list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(smaaOut.get(), RenderTextureLayout::COPY_SOURCE));
      list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(scene.get(), RenderTextureLayout::COPY_DEST));
      list->copyTexture(scene.get(), smaaOut.get());
    } else {
      SwapPicture();
    }
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::COLOR_WRITE));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(sceneFb.get());
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
  }

  void CreateFramebuffers() {
    WaitIdle();
    framebuffers.clear();
    if (onHudTargets) SwapTargets();
    hudTargets = {};
    lateResolves.clear();
    otherSceneFb.reset();
    otherSceneFbRO.reset();
    otherEdgeSet.reset();
    otherBlendSet.reset();
    otherScaleSet.reset();
    scaleSet.reset();
    for (auto& [id, o] : offs) {  // the size depends on the scene; they come back at their next use
      if (o.color) frameTextures.push_back(std::move(o.color));
      if (o.depth) frameTextures.push_back(std::move(o.depth));
      if (o.fb) frameFbs.push_back(std::move(o.fb));
    }
    offs.clear();
    depthCopySet.reset();
    depthCopyFb.reset();
    DropSets(kSceneDepthTexKey);
    if (textures.count(kSceneDepthCopyTexKey)) {
      DropSets(kSceneDepthCopyTexKey);
      textures.erase(kSceneDepthCopyTexKey);
    }
    if (textures.count(kSceneColorTexKey)) {
      DropSets(kSceneColorTexKey);
      textures.erase(kSceneColorTexKey);
    }
    smaaEdgeSet.reset();
    smaaWeightSet.reset();
    smaaBlendSet.reset();
    smaaPresentSet.reset();
    smaaEdgesFb.reset();
    smaaWeightsFb.reset();
    smaaOutFb.reset();
    smaaEdges.reset();
    smaaWeights.reset();
    smaaOut.reset();
    fg.Release();
    ao.Release();
    baked.Release();
    realSet.reset();
    real.reset();
    sceneColorFb.reset();
    realPending = false;
    sceneFb.reset();
    sceneFbRO.reset();
    sceneSet.reset();
    scene.reset();
    depthSrv.reset();
    depth.reset();
    if (swap->isEmpty()) return;
    if (g_resAuto) {
      g_res15 = false;
      g_resScale = AutoResScale(swap->getWidth(), swap->getHeight());
    }
    const int scale = g_resScale;
    sceneScale = scale;
    const int percent = g_resPercent;
    sceneW = scale > 0 ? uint32_t((ResPixels(1280) * percent + 50) / 100) : swap->getWidth();
    sceneH = scale > 0 ? uint32_t((ResPixels(720) * percent + 50) / 100) : swap->getHeight();
#ifdef __SWITCH__
    // G6-P339: Independent handheld & docked internal rendering resolution settings:
    //   R3HD_PLUME_HANDHELD_RES=720p|900p|1080p (default 720p; 900p/1080p supersample to 1280x720 output)
    //   R3HD_PLUME_DOCKED_RES=720p|900p|1080p   (default 720p)
    // Applied strictly on swapchain create/resize (dock/undock); zero mid-gameplay RT rebuilds, zero clock changes.
    if (scale == 1 && percent == 100) {
      auto parseMode = [](const char* v) -> int {
        if (!v || !*v) return 720;
        if (std::strcmp(v, "900p") == 0 || std::strcmp(v, "900") == 0) return 900;
        if (std::strcmp(v, "1080p") == 0 || std::strcmp(v, "1080") == 0) return 1080;
        return 720;
      };
      static const int handheldMode = parseMode(std::getenv("R3HD_PLUME_HANDHELD_RES"));
      static const int dockedMode = parseMode(std::getenv("R3HD_PLUME_DOCKED_RES"));
      const bool docked = swap->getWidth() >= 1920;
      const int mode = docked ? dockedMode : handheldMode;
      if (mode == 900) { sceneW = 1600; sceneH = 900; }
      else if (mode == 1080) { sceneW = 1920; sceneH = 1080; }
      else { sceneW = 1280; sceneH = 720; }
      const bool supersample = !docked && sceneW > swap->getWidth();
      REXLOG_INFO("R3PLUME switch_res mode={} setting={}p internal={}x{} output={}x{} supersample={}",
                  docked ? "docked" : "handheld", mode, sceneW, sceneH,
                  swap->getWidth(), swap->getHeight(), supersample ? 1 : 0);
    }
#endif
    r3port::SetSurface(swap->getWidth(), swap->getHeight());
    if (scale > 0)  // 16:10 window: 1280x800 times the scale, with the same pixel width
      sceneH = uint32_t(float(sceneH) / r3port::SurfaceAspectY(swap->getWidth(), swap->getHeight()) + 0.5f);
    g_sceneScaleY = std::min(float(sceneW) / 1280.0f, float(sceneH) / 720.0f);
    const uint32_t w = sceneW, h = sceneH;
    // D32_FLOAT_S8_UINT: Plume creates an R32G8X24_TYPELESS resource with depth views to write and to read.
    depth = device->createTexture(RenderTextureDesc::DepthTarget(w, h, kSceneDepthFormat));
    // The view to read it in a shader has to be explicit. Without one, setTexture makes an SRV with the format of the
    // resource (R32G8X24_TYPELESS), which is invalid: the GPU read from address 0 and lost the device. Plume turns
    // D32S8 into R32_FLOAT_X8X24_TYPELESS.
    depthSrv = depth->createTextureView(RenderTextureViewDesc::Texture2D(kSceneDepthFormat));
    scene = device->createTexture(RenderTextureDesc::ColorTarget(w, h, kSwapFormat));
    {
      const RenderTexture* color = scene.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      desc.depthAttachment = depth.get();
      sceneFb = device->createFramebuffer(desc);
      desc.depthAttachmentReadOnly = true;  // the shadow pass reads the scene depth
      sceneFbRO = device->createFramebuffer(desc);
    }
    sceneSet = device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges));
    sceneSet->setTexture(0, scene.get(), RenderTextureLayout::SHADER_READ);
    {
      const RenderTexture* color = scene.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      sceneColorFb = device->createFramebuffer(desc);
    }
    {
      auto dc = device->createTexture(RenderTextureDesc::ColorTarget(w, h, RenderFormat::R32_FLOAT));
      const RenderTexture* color = dc.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      depthCopyFb = device->createFramebuffer(desc);
      depthCopySet = device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges));
      depthCopySet->setTexture(0, depth.get(), RenderTextureLayout::DEPTH_READ, depthSrv.get());
      textures[kSceneDepthCopyTexKey] = std::move(dc);
      texSizes[kSceneDepthCopyTexKey] = {w, h};
      texLevels[kSceneDepthCopyTexKey] = 1;
    }
    textures[kSceneColorTexKey] = device->createTexture(RenderTextureDesc::ColorTarget(w, h, kSwapFormat));
    texSizes[kSceneColorTexKey] = {w, h};
    texLevels[kSceneColorTexKey] = 1;
    CreateSmaaTargets(w, h);
    CreateWindowFramebuffers();
    benchFb.reset();
    benchTarget.reset();
    if (Bench()) {
      benchTarget = device->createTexture(RenderTextureDesc::ColorTarget(swap->getWidth(), swap->getHeight(), kSwapFormat));
      const RenderTexture* color = benchTarget.get();
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      benchFb = device->createFramebuffer(desc);
    }
  }

  void CreateWindowFramebuffers() {
    framebuffers.clear();
    for (uint32_t i = 0; i < swap->getTextureCount(); i++) {
      const RenderTexture* color = swap->getTexture(i);
      RenderFramebufferDesc desc;
      desc.colorAttachments = &color;
      desc.colorAttachmentsCount = 1;
      framebuffers.push_back(device->createFramebuffer(desc));
    }
  }

  bool surfaceBad = false;  // the window refused a picture
#ifdef __ANDROID__
  void* surface = nullptr;  // the ANativeWindow of `swap`, with a reference (r3port::AcquireSurface)
  uint32_t surfaceCount = 0, surfaceW = 0, surfaceH = 0;
  std::chrono::steady_clock::time_point surfaceChecked{};

  void DropSurface() {
    if (swap) {
      WaitIdle();
      gpu->WaitForPresents();
      framebuffers.clear();
      release.clear();
      if (!swap->isEmpty()) surfaceW = swap->getWidth(), surfaceH = swap->getHeight();
      swap.reset();
      // One of these can have been signalled by a picture that was never drawn.
      acquire = device->createCommandSemaphore();
      other.acquire = device->createCommandSemaphore();
    }
    r3port::ReleaseSurface(surface);
    surface = nullptr;
  }

  bool TakeSurface(void* window) {  // owns the reference from here on
    surface = window;
    swap = queue->createSwapChain(RenderSwapChainDesc(platform::SwapChainWindow(window), kSwapFormat, buffers = BufferCount()));
    if (swap) swap->setVsyncEnabled(vsyncNow);
    if (!swap || !swap->resize() || swap->isEmpty() || !swap->getTextureCount()) {
      DropSurface();
      return false;
    }
    // The targets of the scene do not belong to the window: with the same size the last picture and all copies stay.
    if (swap->getWidth() == surfaceW && swap->getHeight() == surfaceH && scene) CreateWindowFramebuffers();
    else CreateFramebuffers();
    surfaceBad = false;
    REXLOG_INFO("R3PLUME surface_taken count={} size={}x{} images={} scene_kept={}", ++surfaceCount, swap->getWidth(), swap->getHeight(),
                swap->getTextureCount(), swap->getWidth() == surfaceW && swap->getHeight() == surfaceH ? 1 : 0);
    r3port::FlushPlumeLog();
    g_surfaceNew = true;
    return true;
  }

  // Before every turn of the renderer thread. False: there is no window now, nothing can be drawn.
  bool KeepSurface() {
    if (r3port::Away()) {
      DropSurface();
      r3port::SurfaceGivenBack();
      REXLOG_INFO("R3PLUME surface_given_back");
      r3port::WaitWhileAway();
      return false;
    }
    const auto now = std::chrono::steady_clock::now();
    if (swap && !surfaceBad && !g_resized && now - surfaceChecked < std::chrono::milliseconds(250)) return true;
    surfaceChecked = now;
    void* window = r3port::AcquireSurface();
    if (swap && window == surface && !surfaceBad) {
      r3port::ReleaseSurface(window);
      return true;
    }
    if (swap) REXLOG_INFO("R3PLUME surface_replaced other_window={} refused={}", window != surface ? 1 : 0, surfaceBad ? 1 : 0);
    DropSurface();
    if (window && TakeSurface(window)) return true;
    std::this_thread::sleep_for(std::chrono::milliseconds(window ? 50 : 10));
    return false;
  }
#else
  bool KeepSurface() { return true; }
#endif

  // Decodes the textures of the list on the worker threads, creates them and records their upload at the start of the
  // command list. The upload buffer is kept, because a new one costs page faults. There is only one:
  // after two frames with uploads this waits for the GPU.
  void Upload(const std::vector<TextureUpload>& ups) {
    if (ups.empty()) return;
    const auto start = std::chrono::steady_clock::now();
    struct Level {
      uint32_t w, h;
      uint32_t rows, rowTexels, rowBytes;  // rows of texels or of blocks
      uint64_t offset;
    };
    std::vector<std::vector<Level>> levels(ups.size());
    // Most textures of the title are DXT1 or DXT5. They stay compressed (BC1, BC3), which is 1/8 or 1/4 of RGBA8 in memory
    // and for every read: level 0 as it is, the mipmaps are compressed here.
    std::vector<RenderFormat> formats(ups.size(), RenderFormat::R8G8B8A8_UNORM);
    static const bool keep = [] {
      const char* v = std::getenv("R3HD_NATIVE_TEXTURES");
      return !v || std::strcmp(v, "rgba") != 0;
    }();
    const bool useBC = keep && gpu->SupportsBC();
    const bool tightPack = gpu->ShaderFormat() == RenderShaderFormat::SPIRV;
    static bool loggedTexMode = false;
    if (!loggedTexMode) {
      loggedTexMode = true;
      REXLOG_INFO("R3PLUME tex_mode={} pack={}", useBC ? "bc" : "rgba", tightPack ? "tight_vk" : "d3d12_256");
    }
    if (useBC)
      workers.For(ups.size(), [&](size_t i) {
        const TextureUpload& u = ups[i];
        if (!u.raw.empty() && u.mips && KeepsBlocks(u.guest, u.raw))
          formats[i] = IsDXT5(u.guest) ? RenderFormat::BC3_UNORM : RenderFormat::BC1_UNORM;
      });
    uint64_t total = 0;
    for (size_t i = 0; i < ups.size(); ++i) {
      uint32_t w = ups[i].width, h = ups[i].height;
      const uint32_t block = RenderFormatBlockWidth(formats[i]), bytes = RenderFormatSize(formats[i]);
      for (;;) {
        if (tightPack) {
          total = (total + 15) & ~uint64_t(15);  // Vulkan optimalBufferCopyOffsetAlignment (multiple of block bytes <= 16)
          const uint32_t rowBytes = ((w + block - 1) / block) * bytes;
          levels[i].push_back({w, h, (h + block - 1) / block, w, rowBytes, total});
          total += uint64_t(rowBytes) * levels[i].back().rows;
        } else {
          total = (total + 511) & ~uint64_t(511);  // offsets are aligned to 512 bytes (Direct3D 12)
          const uint32_t rowBytes = ((w + block - 1) / block * bytes + 255) & ~255u;  // and rows to 256
          levels[i].push_back({w, h, (h + block - 1) / block, rowBytes / bytes * block, rowBytes, total});
          total += uint64_t(rowBytes) * levels[i].back().rows;
        }
        if (!ups[i].mips || (w == 1 && h == 1)) break;
        w = std::max(w / 2, 1u);
        h = std::max(h / 2, 1u);
      }
    }
    if (other.usesStaging) WaitFor(other);
    usesStaging = true;
    if (total > stagingSize || stagingSize > kStagingBytes) {
      stagingSize = std::max(total, kStagingBytes);
      staging = device->createBuffer(RenderBufferDesc::UploadBuffer(stagingSize));
    }
    auto* dst = static_cast<uint8_t*>(staging->map());
    // Decodes one texture, makes its mipmaps and copies all levels to the upload buffer.
    auto prepare = [&](size_t i, std::vector<uint8_t>& decoded, std::vector<std::vector<uint8_t>>& mips,
                       const RowLoop& loop) {
      const TextureUpload& u = ups[i];
      if (!u.raw.empty()) DecodeTexture(u.guest, u.raw, decoded, loop);
      const std::vector<uint8_t>& rgba = u.raw.empty() ? u.rgba : decoded;
      if (u.mips) BuildMips(u.width, u.height, rgba, mips, loop);
      for (size_t m = 0; m < levels[i].size(); ++m) {
        const Level& l = levels[i][m];
        const uint8_t* px = m ? mips[m - 1].data() : rgba.data();
        loop(l.rows, [&](uint32_t first, uint32_t last) {
          if (formats[i] != RenderFormat::R8G8B8A8_UNORM) {
            if (m) CompressBlocks(px, l.w, l.h, IsDXT5(u.guest), dst + l.offset, l.rowBytes, first, last);
            else CopyBlocks(u.guest, u.raw, dst + l.offset, l.rowBytes, first, last);
            return;
          }
          for (uint32_t y = first; y < last; ++y)
            std::memcpy(dst + l.offset + size_t(y) * l.rowBytes, px + size_t(y) * l.w * 4, size_t(l.w) * 4);
        });
      }
    };
    // Large textures one after another with their rows spread over the threads: one of them on a single thread took as
    // long as all others together. The small ones side by side, a whole texture per thread.
    const RowLoop bands = [&](uint32_t rows, const std::function<void(uint32_t, uint32_t)>& fn) {
      constexpr uint32_t kBand = 32;
      if (rows <= 2 * kBand) return fn(0, rows);
      workers.For((rows + kBand - 1) / kBand, [&](size_t band) {
        const uint32_t first = uint32_t(band) * kBand;
        fn(first, std::min(first + kBand, rows));
      });
    };
    std::vector<size_t> others;
    uint32_t largestW = 0, largestH = 0;
    for (size_t i = 0; i < ups.size(); ++i) {
      if (uint64_t(ups[i].width) * ups[i].height > uint64_t(largestW) * largestH) {
        largestW = ups[i].width;
        largestH = ups[i].height;
      }
      if (uint64_t(ups[i].width) * ups[i].height >= 1024 * 1024) prepare(i, largeDecoded, largeMips, bands);
      else others.push_back(i);
    }
    workers.For(others.size(), [&](size_t k) {
      static thread_local std::vector<uint8_t> decoded;
      static thread_local std::vector<std::vector<uint8_t>> mips;
      prepare(others[k], decoded, mips, AllRows);
    });
    staging->unmap();
    g_cost.decodeMs = MsSince(start);
    g_cost.largestW = largestW;
    g_cost.largestH = largestH;
    for (size_t i = 0; i < ups.size(); ++i) {
      const auto& u = ups[i];
      HidePicture(u.key);  // other contents: another picture, or none
      const uint32_t count = uint32_t(levels[i].size());
      // The same texture with the same size and number of levels (movie frames, changed contents): overwrite it, so
      // that descriptor sets still point to a living resource.
      RenderTexture* tex = nullptr;
      auto old = textures.find(u.key);
      auto oldSize = texSizes.find(u.key);
      auto oldLevels = texLevels.find(u.key);
      if (old != textures.end() && oldSize != texSizes.end() && oldSize->second.first == u.width &&
          oldSize->second.second == u.height && oldLevels != texLevels.end() && oldLevels->second == count &&
          FormatOf(u.key) == formats[i]) {
        tex = old->second.get();
      } else {
        if (old != textures.end()) {
          DropSetsLater(u.key);
          frameTextures.push_back(std::move(old->second));
        }
        auto created =
            device->createTexture(RenderTextureDesc::Texture2D(u.width, u.height, count, formats[i]));
        tex = created.get();
        if (!gpu->Valid(tex)) {  // e.g. out of memory
          if (FILE* f = DebugLog()) {
            std::fprintf(f, "TEXTURE NOT CREATED %ux%u (%u levels), textures: %zu\n", u.width, u.height, count,
                         textures.size());
            std::fflush(f);
          }
        }
        textures[u.key] = std::move(created);
        texSizes[u.key] = {u.width, u.height};
        texLevels[u.key] = count;
        texFormats[u.key] = formats[i];
      }
      list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(tex, RenderTextureLayout::COPY_DEST));
      for (uint32_t m = 0; m < count; ++m) {
        const Level& l = levels[i][m];
        list->copyTextureRegion(RenderTextureCopyLocation::Subresource(tex, m),
                                RenderTextureCopyLocation::PlacedFootprint(staging.get(), formats[i], l.w, l.h, 1,
                                                                           l.rowTexels, l.offset));
      }
      list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(tex, RenderTextureLayout::SHADER_READ));
    }
  }

  std::string error;  // why Init failed

  // Shader of this renderer or of the title, for the API in use.
  std::unique_ptr<RenderShader> Shader(ShaderCode code, const char* entry) {
    return code.data ? device->createShader(code.data, code.size, entry, gpu->ShaderFormat()) : nullptr;
  }

  bool Init(void* window) {
    REXLOG_INFO("R3PLUME init_stage=shaders_load");
    r3port::FlushPlumeLog();
    const TitleShaderSet& title = TitleShaders();
    if (!title.error.empty()) {
      error = title.error;
      return false;
    }
    REXLOG_INFO("R3PLUME init_stage=interface_create vs={} ps={}", title.vs.size(), title.ps.size());
    r3port::FlushPlumeLog();
    api = gpu->CreateInterface();
    REXLOG_INFO("R3PLUME init_stage=device_create api_ok={} devices={}", api ? 1 : 0, api ? api->getDeviceNames().size() : 0);
    r3port::FlushPlumeLog();
    if (api) device = api->createDevice(ChosenCard(api->getDeviceNames()));
    error = device ? gpu->Attach(device.get(), DebugLog()) : std::string("no usable graphics card");
    if (!error.empty()) return false;
    if (FILE* f = DebugLog()) {
      std::fprintf(f, "graphics card: %s, out of:", device->getDescription().name.c_str());
      for (const std::string& name : api->getDeviceNames()) std::fprintf(f, " [%s]", name.c_str());
      std::fprintf(f, "\n");
      std::fflush(f);
    }
    vbuf = device->createBuffer(RenderBufferDesc::UploadBuffer(uint64_t(kStaticArenaBytes) + 2 * uint64_t(kDynamicVertBytes), RenderBufferFlag::STORAGE));
    queue = device->createCommandQueue(RenderCommandListType::DIRECT);
    REXLOG_INFO("R3PLUME init_stage=swapchain_create fmt={}", static_cast<int>(kSwapFormat));
    r3port::FlushPlumeLog();
    swap = queue->createSwapChain(RenderSwapChainDesc(platform::SwapChainWindow(window), kSwapFormat, buffers = BufferCount()));
    if (!swap) {
      error = "swapchain creation failed (surface or format unsupported)";
      return false;
    }
    const bool resized = swap->resize();
    REXLOG_INFO("R3PLUME swapchain_created resized={} size={}x{} images={} fmt={}",
                resized ? 1 : 0, swap->getWidth(), swap->getHeight(), swap->getTextureCount(), static_cast<int>(kSwapFormat));
    r3port::FlushPlumeLog();
    if (!resized || swap->getTextureCount() == 0) {
      error = "swapchain resize failed";
      return false;
    }
    CreateFrameResources(*this);
    CreateFrameResources(other);
    {
      RenderSamplerDesc lin;
      lin.minFilter = lin.magFilter = RenderFilter::LINEAR;
      lin.mipmapMode = RenderMipmapMode::NEAREST;
      lin.addressU = lin.addressV = lin.addressW = RenderTextureAddressMode::CLAMP;
      sceneLinear = device->createSampler(lin);
      sceneSampler = sceneLinear.get();
    }
    CreateFramebuffers();

    RenderSamplerDesc sd;  // LINEAR + WRAP by default
    sd.anisotropyEnabled = true;
    sd.maxAnisotropy = 16;
    sampler = device->createSampler(sd);

    // Layout: set 0 = textures and samplers; in space1 (shaders/r3_gpu.hlsli) root CBVs b0 / b1 = constants of the draw, root SRV t8 = guest vertices
    // (ByteAddressBuffer). No input layout: the shaders fetch the vertices themselves.
    RenderDescriptorSetDesc setDesc(ranges, 8);
    RenderRootDescriptorDesc roots[3] = {RenderRootDescriptorDesc(0, 1, RenderRootDescriptorType::CONSTANT_BUFFER),
                                         RenderRootDescriptorDesc(8, 1, RenderRootDescriptorType::SHADER_RESOURCE),
                                         RenderRootDescriptorDesc(1, 1, RenderRootDescriptorType::CONSTANT_BUFFER)};
    RenderPipelineLayoutDesc layoutDesc;
    layoutDesc.descriptorSetDescs = &setDesc;
    layoutDesc.descriptorSetDescsCount = 1;
    layoutDesc.rootDescriptorDescs = roots;
    layoutDesc.rootDescriptorDescsCount = 3;
    layout = device->createPipelineLayout(layoutDesc);

    vs.push_back(Shader(R3_SHADER(r3vsFallback), "R3VSMain"));
    for (const TitleShader& g : title.vs) vs.push_back(Shader(g.code, "R3VSMain"));
    ps.push_back(Shader(R3_SHADER(r3psGeneric), "PSMain"));
    for (const TitleShader& g : title.ps) ps.push_back(Shader(g.code, "R3PSMain"));
    // Bink movie: right after the shaders of the title (BinkShader).
    vs.push_back(Shader(R3_SHADER(r3BinkVs), "R3VSMain"));
    ps.push_back(Shader(R3_SHADER(r3BinkPs), "PSMain"));
    if (!Pipeline(0, 0, 0x00010001, 0x36)) return false;
    Prewarm();

    // Final pass: scene -> window through the gamma curve (t0 = scene, b0 = table).
    {
      RenderDescriptorSetDesc presentSet(sceneRanges, kSceneRanges);
      RenderPipelineLayoutDesc ld;
      ld.descriptorSetDescs = &presentSet;
      ld.descriptorSetDescsCount = 1;
#if !R3_PRESENT_TABLE_IN_SET
      RenderRootDescriptorDesc lutRoot(0, 1, RenderRootDescriptorType::CONSTANT_BUFFER);
      ld.rootDescriptorDescs = &lutRoot;
      ld.rootDescriptorDescsCount = 1;
#endif
      presentLayout = device->createPipelineLayout(ld);
      presentVs = Shader(R3_SHADER(r3PresentVert), "VSMain");
      presentPs = Shader(R3_SHADER(r3PresentFrag), "PSMain");
      RenderGraphicsPipelineDesc pd;
      pd.pipelineLayout = presentLayout.get();
      pd.vertexShader = presentVs.get();
      pd.pixelShader = presentPs.get();
      pd.renderTargetFormat[0] = kSwapFormat;
      pd.renderTargetBlend[0] = RenderBlendDesc::Copy();
      pd.renderTargetCount = 1;
      pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
      pd.cullMode = RenderCullMode::NONE;
      presentPipe = device->createGraphicsPipeline(pd);
      if (!Valid(presentPipe, "final pass")) return false;
      // Depth copy for soft particles: the same layout (t0; b0 is not used).
      depthCopyVs = Shader(R3_SHADER(r3DepthCopyVs), "VSMain");
      depthCopyPs = Shader(R3_SHADER(r3DepthCopyPs), "PSMain");
      pd.vertexShader = depthCopyVs.get();
      pd.pixelShader = depthCopyPs.get();
      pd.renderTargetFormat[0] = RenderFormat::R32_FLOAT;
      depthCopyPipe = device->createGraphicsPipeline(pd);
      Valid(depthCopyPipe, "depth copy");
    }

    // Character shadows: 1024x1024 shadow map (depth) and the pass that applies it to the scene.
    {
      shadowDepth = device->createTexture(RenderTextureDesc::DepthTarget(kShadowSize, kShadowSize, gpu->ShadowMapFormat()));
      shadowDsv = shadowDepth->createTextureView(RenderTextureViewDesc::Texture2D(kDepthFormat));
      shadowSrv = shadowDepth->createTextureView(RenderTextureViewDesc::Texture2D(gpu->ShadowReadFormat()));
      RenderFramebufferDesc fd;
      fd.depthAttachment = shadowDepth.get();
      fd.depthAttachmentView = shadowDsv.get();
      shadowFb = device->createFramebuffer(fd);

      RenderDescriptorSetDesc applySetDesc(applyRanges, 3);
      RenderRootDescriptorDesc roots2[2] = {RenderRootDescriptorDesc(0, 1, RenderRootDescriptorType::CONSTANT_BUFFER),
                                            RenderRootDescriptorDesc(1, 1, RenderRootDescriptorType::CONSTANT_BUFFER)};
      RenderPipelineLayoutDesc ld;
      ld.descriptorSetDescs = &applySetDesc;
      ld.descriptorSetDescsCount = 1;
      ld.rootDescriptorDescs = roots2;
      ld.rootDescriptorDescsCount = 2;
      applyLayout = device->createPipelineLayout(ld);
      applyPs = Shader(title.shadowApply, "PSMain");
      RenderBlendDesc bd;  // result x scene color (the title multiplies a copy of the scene in the shader)
      bd.blendEnabled = true;
      bd.srcBlend = RenderBlend::DEST_COLOR;
      bd.dstBlend = RenderBlend::ZERO;
      bd.blendOp = RenderBlendOperation::ADD;
      bd.srcBlendAlpha = RenderBlend::ZERO;
      bd.dstBlendAlpha = RenderBlend::ONE;
      bd.blendOpAlpha = RenderBlendOperation::ADD;
      RenderGraphicsPipelineDesc pd;
      pd.pipelineLayout = applyLayout.get();
      pd.vertexShader = presentVs.get();
      pd.pixelShader = applyPs.get();
      pd.renderTargetFormat[0] = kSwapFormat;
      pd.renderTargetBlend[0] = bd;
      pd.renderTargetCount = 1;
      pd.depthTargetFormat = kSceneDepthFormat;  // scene depth is bound read-only
      // As in the title: shadows only where the stencil is 0 (not on the characters that cast them).
      pd.stencilEnabled = true;
      pd.stencilReadMask = 0xFF;
      pd.stencilWriteMask = 0;
      pd.stencilReference = 0;
      pd.stencilFrontFace.compareFunction = RenderComparisonFunction::EQUAL;
      pd.stencilBackFace = pd.stencilFrontFace;
      pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
      pd.cullMode = RenderCullMode::NONE;
      applyPipe = device->createGraphicsPipeline(pd);
      Valid(applyPipe, "shadow pass");
    }

    // SMAA: layout, shaders, pipelines, samplers (linear and nearest, clamp).
    {
      RenderDescriptorSetDesc sd2(smaaRanges, 5);
      RenderRootDescriptorDesc root(0, 1, RenderRootDescriptorType::CONSTANT_BUFFER);
      RenderPipelineLayoutDesc ld;
      ld.descriptorSetDescs = &sd2;
      ld.descriptorSetDescsCount = 1;
      ld.rootDescriptorDescs = &root;
      ld.rootDescriptorDescsCount = 1;
      smaaLayout = device->createPipelineLayout(ld);
      const std::pair<ShaderCode, const char*> smaa[6] = {
          {R3_SHADER(r3SmaaEdgeVs), "EdgeVS"},     {R3_SHADER(r3SmaaEdgePs), "EdgePS"},   {R3_SHADER(r3SmaaWeightVs), "WeightVS"},
          {R3_SHADER(r3SmaaWeightPs), "WeightPS"}, {R3_SHADER(r3SmaaBlendVs), "BlendVS"}, {R3_SHADER(r3SmaaBlendPs), "BlendPS"}};
      for (int i = 0; i < 6; ++i) smaaShaders[i] = Shader(smaa[i].first, smaa[i].second);
      auto pipe = [&](int vs, RenderFormat fmt, const char* what) {
        RenderGraphicsPipelineDesc pd;
        pd.pipelineLayout = smaaLayout.get();
        pd.vertexShader = smaaShaders[vs].get();
        pd.pixelShader = smaaShaders[vs + 1].get();
        pd.renderTargetFormat[0] = fmt;
        pd.renderTargetBlend[0] = RenderBlendDesc::Copy();
        pd.renderTargetCount = 1;
        pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
        pd.cullMode = RenderCullMode::NONE;
        if (vs < 4) {  // the edge pass marks its pixels in the depth, and the weight pass only runs there
          pd.depthTargetFormat = kSmaaMaskFormat;
          pd.depthEnabled = true;
          pd.depthWriteEnabled = vs == 0;
          pd.depthFunction = vs == 0 ? RenderComparisonFunction::ALWAYS : RenderComparisonFunction::GREATER;
        }
        auto p = device->createGraphicsPipeline(pd);
        Valid(p, what);
        return p;
      };
      smaaEdgePipe = pipe(0, RenderFormat::R8G8_UNORM, "SMAA edges");
      smaaWeightPipe = pipe(2, RenderFormat::R8G8B8A8_UNORM, "SMAA weights");
      smaaBlendPipe = pipe(4, kSwapFormat, "SMAA blend");
      redPs = Shader(title.red, "PSMain");
      {
        RenderGraphicsPipelineDesc pd;
        pd.pipelineLayout = smaaLayout.get();
        pd.vertexShader = presentVs.get();
        pd.pixelShader = redPs.get();
        pd.renderTargetFormat[0] = kSwapFormat;
        pd.renderTargetBlend[0] = RenderBlendDesc::Copy();
        pd.renderTargetCount = 1;
        pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
        pd.cullMode = RenderCullMode::NONE;
        redPipe = device->createGraphicsPipeline(pd);
        Valid(redPipe, "red correction");
      }
      scalePs = Shader(R3_SHADER(r3ScaleScenePs), "PSMain");
      {
        RenderGraphicsPipelineDesc pd;
        pd.pipelineLayout = smaaLayout.get();
        pd.vertexShader = presentVs.get();
        pd.pixelShader = scalePs.get();
        pd.renderTargetFormat[0] = kSwapFormat;
        pd.renderTargetBlend[0] = RenderBlendDesc::Copy();
        pd.renderTargetCount = 1;
        pd.depthTargetFormat = kSceneDepthFormat;
        pd.depthEnabled = true;
        pd.depthWriteEnabled = true;
        pd.depthFunction = RenderComparisonFunction::ALWAYS;
        pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
        pd.cullMode = RenderCullMode::NONE;
        scalePipe = device->createGraphicsPipeline(pd);
        Valid(scalePipe, "resolution scale");
        scaleColorPs = Shader(R3_SHADER(r3ScaleColorPs), "PSColor");
        pd.pixelShader = scaleColorPs.get();
        pd.depthEnabled = pd.depthWriteEnabled = false;
        scaleColorPipe = device->createGraphicsPipeline(pd);
        Valid(scaleColorPipe, "resolution scale without depth");
      }
      const ShaderCode fgPs[FrameGen::kPassCount] = {R3_SHADER(r3FgLumaPs), R3_SHADER(r3FgDownPs), R3_SHADER(r3FgCutPs),
                                                         R3_SHADER(r3FgCutSumPs), R3_SHADER(r3FgMatchPs), R3_SHADER(r3FgSmoothPs),
                                                         R3_SHADER(r3FgSynthPs)};
      if (!fg.Init(device.get(), R3_SHADER(r3FgFullVs), fgPs, kSwapFormat, gpu->ShaderFormat()))
        if (FILE* f = DebugLog()) std::fprintf(f, "frame generation not available (pipeline)\n"), std::fflush(f);
      ao.Setup(device.get(),
               {{R3_SHADER(r3GtaoDepthCs), R3_SHADER(r3GtaoMainMediumCs), R3_SHADER(r3GtaoMainHighCs),
                 R3_SHADER(r3GtaoBlur0Cs), R3_SHADER(r3GtaoBlur1Cs), R3_SHADER(r3GtaoBlur2Cs), R3_SHADER(r3GtaoBlur3Cs)},
                R3_SHADER(r3GtaoApplyVs),
                R3_SHADER(r3GtaoApplyPs)},
               kSwapFormat, kSceneDepthFormat, gpu->ShaderFormat(), gpu.get());
      baked.Setup(device.get(), R3_SHADER(r3BakedAoVs), R3_SHADER(r3BakedAoPs), R3_SHADER(r3BakeRaysCs),
                  kSwapFormat, gpu->ShaderFormat(), gpu.get(),
                  [](const char* text) {
                    if (FILE* f = DebugLog()) std::fprintf(f, "%s\n", text), std::fflush(f);
                  },
                  r3port::GameFolder(), PipelineListPath().replace_filename("native_renderer_ao"));
      RenderSamplerDesc lin;
      lin.minFilter = lin.magFilter = RenderFilter::LINEAR;
      lin.mipmapMode = RenderMipmapMode::NEAREST;
      lin.addressU = lin.addressV = lin.addressW = RenderTextureAddressMode::CLAMP;
      smaaLinear = device->createSampler(lin);
      RenderSamplerDesc pt = lin;
      pt.minFilter = pt.magFilter = RenderFilter::NEAREST;
      smaaPoint = device->createSampler(pt);
    }

    // White 1x1 texture for draws without one; the SMAA tables (AreaTex RG8, SearchTex R8) as RGBA8.
    list->begin();
    TextureUpload white{0, 1, 1, {255, 255, 255, 255}, false};
    TextureUpload area{kAreaTexKey, AREATEX_WIDTH, AREATEX_HEIGHT, {}, false};
    area.rgba.resize(size_t(AREATEX_WIDTH) * AREATEX_HEIGHT * 4, 0);
    for (size_t i = 0; i < size_t(AREATEX_WIDTH) * AREATEX_HEIGHT; ++i) {
      area.rgba[4 * i] = areaTexBytes[2 * i];
      area.rgba[4 * i + 1] = areaTexBytes[2 * i + 1];
    }
    TextureUpload search{kSearchTexKey, SEARCHTEX_WIDTH, SEARCHTEX_HEIGHT, {}, false};
    search.rgba.resize(size_t(SEARCHTEX_WIDTH) * SEARCHTEX_HEIGHT * 4, 0);
    for (size_t i = 0; i < size_t(SEARCHTEX_WIDTH) * SEARCHTEX_HEIGHT; ++i) search.rgba[4 * i] = searchTexBytes[i];
    Upload({white, area, search});
    pictures.Start(device.get(), gpu.get(), DebugLog());
    // Touch the upload buffer now: the first level load would pay for the page faults otherwise.
    auto* bytes = static_cast<uint8_t*>(staging->map());
    constexpr size_t kPart = 1u << 20;
    workers.For(size_t(stagingSize) / kPart, [&](size_t i) { if (i) std::memset(bytes + i * kPart, 0, kPart); });
    staging->unmap();
    list->end();
    const RenderCommandList* cmd = list.get();
    queue->executeCommandLists(&cmd, 1, nullptr, 0, nullptr, 0, fence.get());
    queue->waitForCommandFence(fence.get());
    usesStaging = false;
    CreateSmaaTargets(sceneW, sceneH);  // now that AreaTex / SearchTex exist
    InitOverlays();
    DrainDebug("init");
    return true;
  }

  // Shadow pass (the title's draw with shadowmap.psh): scene depth read-only, shadow map and noise as textures, pixel
  // constants of the title (b1) from the draw; the result is multiplied with the scene color.
  // Ambient occlusion belongs between the opaque world with its characters and everything blended on top (glow, particles,
  // fog layers, HUD). Returns the index of the first draw behind the last opaque one, 0 = no 3D scene in this frame. The
  // camera is the one that most of these draws share (majority vote), `lens` one of them, for viewport and fog. `glass` is the
  // reflecting floor, if there is one (Batch::glass).
  static size_t FindOcclusionPlace(const Frame& fr, SceneCamera& camera, const Batch*& lens, float (&fog)[3],
                                   float (&glass)[3]) {
    size_t place = 0;
    int votes = 0;
    lens = nullptr;
    auto scan = [&](auto&& use) {
      for (size_t i = 0; i < fr.batches.size(); ++i) {
        const Batch& b = fr.batches[i];
        if (b.kind == 3) break;
        if (b.kind != 0 || b.offscreen || b.hud || b.blend != 0x00010001u || (b.depthCtl & 6) != 6) continue;
        float m[20];  // matMVP and fogParam (c0-c4)
        std::memcpy(m, fr.consts.data() + b.constOffset, sizeof(m));
        SceneCamera c;
        const bool ok = c.FromMvp(m);
        use(i, b, c, ok, m + 16);
      }
    };
    scan([&](size_t i, const Batch& b, const SceneCamera& c, bool ok, const float*) {
      place = i + 1;
      if (!ok) return;
      if (votes == 0) {
        camera = c;
        lens = &b;
      }
      votes += camera.Matches(c) ? 1 : -1;
    });
    if (!lens) return 0;
    fog[0] = 0.0f;
    scan([&](size_t, const Batch&, const SceneCamera& c, bool ok, const float* f) {
      if (ok && fog[0] <= 0.0f && f[0] > 0.0f && camera.Matches(c)) std::memcpy(fog, f, sizeof(fog));
    });
    for (size_t i = 0; i < place; ++i)
      if (const Batch& b = fr.batches[i]; b.kind == 0 && !b.offscreen && b.glass[2] != 0.0f)
        std::memcpy(glass, b.glass, sizeof(glass));
    return place;
  }

  void ApplyShadows(const Batch& b, const Frame& fr, float ox, float oy, float vw, float vh) {
    unsigned slices = 0;  // the shadow map has 2x2 tiles, one for each slice
    for (const Batch& c : fr.batches) {
      if (c.kind != 1) continue;
      const bool right = c.viewport[0] + c.viewport[2] * 0.5f >= kShadowSize * 0.5f;
      const bool lower = c.viewport[1] + c.viewport[3] * 0.5f >= kShadowSize * 0.5f;
      const bool tile = c.viewport[2] <= kShadowSize * 0.5f && c.viewport[3] <= kShadowSize * 0.5f;
      slices |= tile ? 1u << (int(right) + 2 * int(lower)) : 15u;
    }
    const ShadowArea area = FindShadowArea(reinterpret_cast<const float*>(fr.consts.data() + b.psOffset), slices);
    if (area.Empty()) return;
    auto pixel = [](double v, uint32_t size) { return int32_t(std::clamp(v, 0.0, double(size))); };
    const RenderRect rect(pixel(ox + (area.x0 * 0.5 + 0.5) * vw - 1.0, sceneW), pixel(oy + (0.5 - area.y1 * 0.5) * vh - 1.0, sceneH),
                          pixel(ox + (area.x1 * 0.5 + 0.5) * vw + 2.0, sceneW), pixel(oy + (0.5 - area.y0 * 0.5) * vh + 2.0, sceneH));
    const Section time(*this, kShadows);
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_READ));
    list->setFramebuffer(sceneFbRO.get());
    uint32_t nw = 0, nh = 0;
    const RenderTexture* noise = textures[0].get();
    if (auto it = textures.find(b.tex[3]); b.tex[3] && it != textures.end()) {
      noise = it->second.get();
      nw = texSizes[b.tex[3]].first;
      nh = texSizes[b.tex[3]].second;
    }
    auto* p = static_cast<float*>(applyBuf->map());
    p[0] = ox; p[1] = oy; p[2] = 1.0f / vw; p[3] = 1.0f / vh;
    p[4] = float(nw); p[5] = float(nh); p[6] = p[7] = 0.0f;
    applyBuf->unmap();
    frameSets.push_back(device->createDescriptorSet(RenderDescriptorSetDesc(applyRanges, 3)));
    RenderDescriptorSet* applySet = frameSets.back().get();
    applySet->setTexture(0, depth.get(), RenderTextureLayout::DEPTH_READ, depthSrv.get());
    applySet->setTexture(1, shadowDepth.get(), RenderTextureLayout::SHADER_READ, shadowSrv.get());
    applySet->setTexture(2, noise, RenderTextureLayout::SHADER_READ);
    list->setViewports(RenderViewport(0.0f, 0.0f, float(sceneW), float(sceneH)));
    list->setScissors(rect);
    list->setPipeline(applyPipe.get());
    list->setGraphicsPipelineLayout(applyLayout.get());
    list->setGraphicsDescriptorSet(applySet, 0);
    list->setGraphicsRootDescriptor(RenderBufferReference(applyBuf.get()), 0);
    list->setGraphicsRootDescriptor(RenderBufferReference(cbuf.get(), b.psOffset), 1);
    list->drawInstanced(3, 1, 0, 0);
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(sceneFb.get());
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
    list->setViewports(RenderViewport(ox, oy, vw, vh));
  }

  // Writes to the static arena, before a new frame is drawn. A new buffer goes behind all others, where the GPU does not
  // read yet; for a changed one, or after the arena has started again, it has to finish first.
  void ApplyStatics(Frame& fr) {
    if (fr.statics.empty() || !vbuf) return;
    const uint32_t top = arenaTop;
    bool used = false;
    for (const StaticWrite& w : fr.statics) {
      used = used || w.offset < top;
      arenaTop = std::max(arenaTop, w.offset + w.words * 4);
    }
    if (used) WaitIdle();
    auto* dst = static_cast<uint8_t*>(vbuf->map());
    for (const StaticWrite& w : fr.statics)
      if (uint64_t(w.offset) + uint64_t(w.words) * 4 <= kStaticArenaBytes)
        std::memcpy(dst + w.offset, fr.staticData.data() + w.data, size_t(w.words) * 4);
    vbuf->unmap();
    fr.statics.clear();
    fr.staticData.clear();
  }

  // A picture (`from`, with its set: the scene or a kept frame) through the gamma curve into the window, with the overlays
  // on top. Table and scaling: lutBuf.
  void PresentPass(RenderTexture* tex, const RenderFramebuffer* fb, uint32_t w, uint32_t h, const RenderTexture* from,
                   RenderDescriptorSet* set) {
#if R3_PRESENT_TABLE_IN_SET
    // The table is part of the set, and each frame has a table of its own. The chip may still read the set of the frame
    // before, so a set is never written twice: every pass gets a new one, which lives as long as this frame (frameSets).
    frameSets.push_back(device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges)));
    set = frameSets.back().get();
    set->setTexture(0, from, RenderTextureLayout::SHADER_READ);
    set->setBuffer(1, lutBuf.get());
#else
    (void)from;
#endif
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(tex, RenderTextureLayout::COLOR_WRITE));
    list->setFramebuffer(fb);
    list->setViewports(RenderViewport(0.0f, 0.0f, float(w), float(h)));
    list->setScissors(RenderRect(0, 0, w, h));
    list->setPipeline(presentPipe.get());
    list->setGraphicsPipelineLayout(presentLayout.get());
    list->setGraphicsDescriptorSet(set, 0);
#if !R3_PRESENT_TABLE_IN_SET
    list->setGraphicsRootDescriptor(RenderBufferReference(lutBuf.get()), 0);
#endif
    list->drawInstanced(3, 1, 0, 0);
    // Overlays of the runtime (settings, console, notifications) + optional built-in FPS/res OSD.
    {
      if (const auto overlay = r3port::Overlay()) RenderHostOverlay(*overlay);
      if (PlumeOsdEnabled()) {
        const auto osd = BuildPlumeOsd(w, h);
        RenderHostOverlay(osd);
      }
    }
  }

  // Second half of a frame with frame generation: the real picture that Draw() kept.
  bool PresentReal() {
    if (!realPending || !real) return false;
    realPending = false;
    const auto t0 = std::chrono::steady_clock::now();
    uint32_t image = 0;
    if (swap->isEmpty()) return false;
    if (!swap->acquireTexture(acquire.get(), &image)) {
      surfaceBad = true;
      return false;
    }
    imStaging.clear();
    list->begin();
    BeginStamps(kFinal);
    RenderTexture* tex = swap->getTexture(image);
    PresentPass(tex, framebuffers[image].get(), swap->getWidth(), swap->getHeight(), real.get(), realSet.get());
    list->barriers(RenderBarrierStage::NONE, RenderTextureBarrier(tex, RenderTextureLayout::PRESENT));
    EndStamps();
    list->end();
    if (gpu->ListError(list.get())) return false;
    while (release.size() < swap->getTextureCount()) release.push_back(device->createCommandSemaphore());
    const RenderCommandList* cmd = list.get();
    RenderCommandSemaphore* wait = acquire.get();
    RenderCommandSemaphore* signal = release[image].get();
    const auto t1 = std::chrono::steady_clock::now();
    queue->executeCommandLists(&cmd, 1, &wait, 1, &signal, 1, fence.get());
    busy = true;
    submitted = t1;
    const bool okPresent = swap->present(image, &signal, 1);
    if (!okPresent) surfaceBad = true;
    NotePresentedFrame(1280, 720, swap->getWidth(), swap->getHeight(), gpu.get(), okPresent);
    WaitFor(*this);
    g_acc.frames++;
    g_acc.cpu += std::chrono::duration<double, std::milli>(t1 - t0).count();
    return true;
  }

  // capture: keep the picture without the HUD; generate: show the intermediate frame and leave the real one to
  // PresentReal(). Returns true if the frame, with its texture uploads, went to the GPU.
  bool Draw(const Frame& fr, bool capture = false, bool generate = false) {
    BeginFrame();
    const auto t0 = std::chrono::steady_clock::now();
    realPending = false;
    if (generate) {  // a capture gets the real frame, not the intermediate one
      std::lock_guard<std::mutex> l(g_mu);
      if (!g_shotPath.empty()) generate = false;
    }
    if (swap->isVsyncEnabled() != vsyncNow) swap->setVsyncEnabled(vsyncNow);
    if (UseVulkan() && swap->needsResize()) g_resized = true;  // another V-Sync mode needs a new swap chain
    if (const uint32_t n = BufferCount(); n != buffers && !swap->isEmpty()) {
      WaitIdle();
      framebuffers.clear();
      gpu->SetBufferCount(swap.get(), n);
      buffers = n;
      g_resized = true;
    }
    if (g_resized.exchange(false)) {
      WaitIdle();
      framebuffers.clear();
      if (!swap->resize()) {  // e.g. the window is closing: try again at the next draw
        g_resized = true;
        return false;
      }
      CreateFramebuffers();
    }
    if (g_sceneChanged.exchange(false)) CreateFramebuffers();
    if (onHudTargets) SwapTargets();
    if (hudTargets.color) {  // a movie or a loading screen, without a scene: all of it in the unscaled size
      const bool flat = std::none_of(fr.batches.begin(), fr.batches.end(), [](const Batch& b) {
        return (b.kind >= 1 && b.kind <= 3) || (b.kind == 4 && (b.resolve & 0x80000000u)) || b.offscreen || b.softDepth ||
               b.sceneColor;
      });
      if (flat) SwapTargets();
    }
    if (swap->isEmpty() || !depth || !scene) return false;  // minimized window

    // Table of the gamma curve for the final pass.
    {
      auto* lut = static_cast<float*>(lutBuf->map());
      std::lock_guard<std::mutex> l(g_mu);
      if (g_gammaKind) {
        std::memcpy(lut, g_gammaLut, sizeof(g_gammaLut));
      } else {
        for (int i = 0; i < 256; ++i) lut[4 * i] = lut[4 * i + 1] = lut[4 * i + 2] = lut[4 * i + 3] = i / 255.0f;
      }
      lut[1024] = (g_gammaOn && g_gammaKind) ? 1.0f : 0.0f;
      lut[1025] = lut[1026] = lut[1027] = 0.0f;
      lutBuf->unmap();
    }
    // Scaling of the scene to the window (r3_present.hlsl): r3Map and r3Rect, filled in below when the window size is
    // known.

    // Buffers of the frame (upload heap; BeginFrame has waited for them).
    auto fill = [&](std::unique_ptr<RenderBuffer>& buf, size_t& cap, const void* src, size_t n, RenderBufferDesc desc) {
      if (n > cap) {
        cap = n + n / 2 + 65536;
        desc.size = cap;
        buf = device->createBuffer(desc);
      }
      if (n) {
        std::memcpy(buf->map(), src, n);
        buf->unmap();
      }
    };
    const size_t vbytes = fr.verts.size() * 4, ibytes = fr.indices.size() * 4;
    const bool any = ibytes && !fr.consts.empty() && vbuf;  // all vertices may be in the arena
    if (any) {
      if (vbytes && vbytes <= kDynamicVertBytes) {
        if (other.dynamicBase == fr.dynamicBase) WaitFor(other);  // the same frame once more, or one between was left out
        dynamicBase = fr.dynamicBase;
        auto* dst = static_cast<uint8_t*>(vbuf->map());
        std::memcpy(dst + fr.dynamicBase, fr.verts.data(), vbytes);
        vbuf->unmap();
      }
      fill(ibuf, ibufSize, fr.indices.data(), ibytes, RenderBufferDesc::IndexBuffer(0, RenderHeapType::UPLOAD));
      fill(cbuf, cbufSize, fr.consts.data(), fr.consts.size(), RenderBufferDesc::UploadBuffer(0, RenderBufferFlag::CONSTANT));
    }

    bool hidden = false;
    if (const int shown = Bench(); shown && benchTarget && !capture && !generate) {
      const auto now = std::chrono::steady_clock::now();
      std::lock_guard<std::mutex> l(g_mu);
      hidden = g_shotPath.empty() && now - benchShown < std::chrono::microseconds(1000000 / shown);
      if (!hidden) benchShown = now;
    }
    uint32_t image = 0;
    if (!hidden && !swap->acquireTexture(acquire.get(), &image)) {
      if (UseVulkan()) g_resized = true;  // the swap chain does not fit the window any more
      surfaceBad = true;
      return false;
    }
    frameSets.clear();
    frameTextures.clear();
    frameFbs.clear();
    frameViews.clear();
    frameBuffers.clear();
    ++drawFrame;
    imStaging.clear();
    TrimSets();
    list->begin();
    BeginStamps(kUpload);
    MakeLateResolves(fr);
    lastCopy = nullptr;
    if (warmTotal) TakeReady();
    g_cost = FrameCost{};
    const auto tu = std::chrono::steady_clock::now();
    Upload(fr.uploads);
    ShowPictures(fr.pictures);
    g_cost.uploadMs = MsSince(tu);
    g_cost.uploads = int(fr.uploads.size());
    RenderTexture* tex = hidden ? benchTarget.get() : swap->getTexture(image);
    const uint32_t w = swap->getWidth(), h = swap->getHeight();
    // The title renders 16:9 (16:10 in a 16:10 window, or G6-P232 ultrawide >16:9 when active, except for movies/painted pages);
    // other shapes get black bars instead of a stretched picture.
    const uint32_t binkPs = BinkShader(true);
    bool hasBink = false;
    for (const Batch& b : fr.batches) {
      if (b.kind == 0 && b.pixel == binkPs) { hasBink = true; break; }
    }
    const float baseAspect = 16.0f / 9.0f * fr.aspectY;
    const float wide = (!hasBink && fr.aspectWide > 1.0f) ? fr.aspectWide : 1.0f;
    const float aspect = baseAspect * wide;
    float wvw = float(w), wvh = float(h);
    if (wvw > wvh * aspect) wvw = wvh * aspect; else wvh = wvw / aspect;
    const float wox = (float(w) - wvw) * 0.5f, woy = (float(h) - wvh) * 0.5f;
    {
      static int lastWox = -1, lastWoy = -1, lastWvw = -1, lastWvh = -1, lastBink = -1;
      static float lastWide = -1.0f;
      const int iwox = int(std::lround(wox)), iwoy = int(std::lround(woy));
      const int iwvw = int(std::lround(wvw)), iwvh = int(std::lround(wvh));
      if (iwox != lastWox || iwoy != lastWoy || iwvw != lastWvw || iwvh != lastWvh ||
          std::fabs(wide - lastWide) > 0.001f || int(hasBink) != lastBink) {
        lastWox = iwox; lastWoy = iwoy; lastWvw = iwvw; lastWvh = iwvh;
        lastWide = wide; lastBink = int(hasBink);
        REXLOG_INFO("R3PLUME present_rect=({},{},{},{}) out={}x{} scene={}x{} wide={:.4f} aspectY={:.4f} bink={}",
                    iwox, iwoy, iwvw, iwvh, w, h, sceneW, sceneH, wide, fr.aspectY, hasBink ? 1 : 0);
      }
    }
    // The picture inside the scene target: all of it at a fixed resolution (matching Xenos anamorphic 1280x720 in ultrawide),
    // or as in the window at window size.
    const bool fixedRes = sceneScale > 0;
    auto pictureIn = [&](uint32_t tw, uint32_t th) -> std::array<float, 4> {
      if (!fixedRes) return {wox, woy, wvw, wvh};
      const float ph = std::min(float(th), std::round(float(tw) / baseAspect));
      return {0.0f, std::floor((float(th) - ph) * 0.5f), float(tw), ph};
    };
    auto [ox, oy, vw, vh] = pictureIn(sceneW, sceneH);
    // Viewport of the title (1280x720) -> rectangle of the picture inside the scene target.
    auto sceneViewport = [&](const Batch& b) {
      const float sx = vw / 1280.0f, sy = vh / 720.0f;
      return RenderViewport(ox + b.viewport[0] * sx, oy + b.viewport[1] * sy, b.viewport[2] * sx, b.viewport[3] * sy);
    };

    Mark(kShadowMap);
    // 1. Shadow map: the characters into the 1024x1024 depth buffer, each in its tile (viewport of the title).
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(shadowDepth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(shadowFb.get());
    list->setScissors(RenderRect(0, 0, kShadowSize, kShadowSize));
    list->clearDepth(true, 1.0f);
    bool anyShadow = false, anyApply = false, anyAo = false;
    if (any) {
      list->setGraphicsPipelineLayout(layout.get());
      list->setGraphicsRootDescriptor(RenderBufferReference(vbuf.get()), 1);
      RenderIndexBufferView iview(ibuf.get(), uint32_t(ibytes), RenderFormat::R32_UINT);
      list->setIndexBuffer(&iview);
      for (const Batch& b : fr.batches) {
        if (b.kind != 1) continue;
        RenderPipeline* pipe = Pipeline(b.shader, 0, 0x00010001, 0x36, 1);
        if (!pipe) continue;
        anyShadow = true;
        list->setPipeline(pipe);
        list->setGraphicsDescriptorSet(Set(b.tex, b.samp), 0);
        list->setViewports(RenderViewport(b.viewport[0], b.viewport[1], b.viewport[2], b.viewport[3]));
        list->setGraphicsRootDescriptor(RenderBufferReference(cbuf.get(), b.constOffset), 0);
        list->setGraphicsRootDescriptor(RenderBufferReference(cbuf.get(), b.psOffset), 2);
        list->drawIndexedInstanced(b.indexCount, 1, b.firstIndex, 0, 0);
      }
    }
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(shadowDepth.get(), RenderTextureLayout::SHADER_READ));

    Mark(kScene);
    // 2. The scene in the order of the title; the shadow pass (kind 2) interrupts it for a moment.
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::COLOR_WRITE));
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(depth.get(), RenderTextureLayout::DEPTH_WRITE));
    list->setFramebuffer(sceneFb.get());
    list->setViewports(RenderViewport(ox, oy, vw, vh));
    list->setScissors(RenderRect(0, 0, sceneW, sceneH));
    list->clearColor(0, ClearColor(fr));
    list->clearDepthStencil(true, true, 1.0f, 0);
    if (any) {
      RenderIndexBufferView iview(ibuf.get(), uint32_t(ibytes), RenderFormat::R32_UINT);
      auto bindScene = [&] {
        list->setGraphicsPipelineLayout(layout.get());
        list->setGraphicsRootDescriptor(RenderBufferReference(vbuf.get()), 1);
        list->setIndexBuffer(&iview);
      };
      bindScene();
      const RenderDescriptorSet* bound = nullptr;
      RenderPipeline* boundPipe = nullptr;
      bool afterAa = false;  // after the title's MLAA only the HUD is drawn
      uint64_t softDepth = kSceneDepthTexKey;  // what soft particles read: the depth itself or a copy of it
      bool depthReading = false;               // the depth is bound to be read, not written
      bool sceneDirty = true;  // something was drawn since the last copy of the scene color
      uint32_t curOff = 0;  // current target: 0 = scene, otherwise off-screen
      OffTarget* curT = nullptr;
      auto bindTarget = [&] {
        if (curT) {
          list->setFramebuffer(curT->fb.get());
          list->setScissors(RenderRect(0, 0, curT->w, curT->h));
        } else {
          list->setFramebuffer(sceneFb.get());
          list->setScissors(RenderRect(0, 0, sceneW, sceneH));
        }
      };
      auto readDepth = [&](bool on) {
        if (on == depthReading) return;
        depthReading = on;
        list->barriers(RenderBarrierStage::GRAPHICS,
                       RenderTextureBarrier(depth.get(), on ? RenderTextureLayout::DEPTH_READ : RenderTextureLayout::DEPTH_WRITE));
        if (!curT) list->setFramebuffer(on ? sceneFbRO.get() : sceneFb.get());
      };
      auto copyDepth = [&] {
        readDepth(false);
        CopySceneDepth();
        softDepth = kSceneDepthCopyTexKey;
        bindTarget();
        bindScene();
        bound = nullptr;
        boundPipe = nullptr;
      };
      auto useTarget = [&](uint32_t id, uint32_t gw, uint32_t gh) {
        if (id == curOff) return;
        curOff = id;
        curT = id ? Off(id, gw, gh) : nullptr;
        if (curT) {
          list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(curT->color.get(), RenderTextureLayout::COLOR_WRITE));
          list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(curT->depth.get(), RenderTextureLayout::DEPTH_WRITE));
        }
        bindTarget();
        if (curT && curT->frame != drawFrame) {  // first time in this frame
          curT->frame = drawFrame;
          list->clearColor(0, RenderColor(0.0f, 0.0f, 0.0f, 0.0f));
          list->clearDepthStencil(true, true, 1.0f, 0);
        }
      };
      AmbientOcclusion::View aoView;
      const Batch* aoLens = nullptr;
      // The music levels (sk8_*) are glowing tunnels in the dark: nothing to shade, so no effect and no baking there.
      const bool musicLevel = std::tolower(static_cast<unsigned char>(fr.level[0])) == 's' &&
                              std::tolower(static_cast<unsigned char>(fr.level[1])) == 'k' && fr.level[2] == '8' && fr.level[3] == '_';
      const int aoMode = musicLevel ? 0 : int(g_ao);
      baked.NextFrame();
      std::array<double, 16> aoWorldView{};
      size_t aoAt = aoMode > 0 ? FindOcclusionPlace(fr, aoView.camera, aoLens, aoView.fog, aoView.glass) : 0;
      if (aoMode == kAoBaked) {
        baked.Update(fr, list.get());
        if (!baked.FindView(fr, aoAt, aoWorldView)) aoAt = 0;
      } else {
        baked.Stop();
      }
      auto applyOcclusion = [&] {
        const Section time(*this, kOcclusion);
        useTarget(0, 0, 0);
        const RenderViewport p = sceneViewport(*aoLens);
        aoView.x = p.x;
        aoView.y = p.y;
        aoView.w = p.width;
        aoView.h = p.height;
        if (aoMode == kAoBaked)
          anyAo = baked.Run(list.get(), depth.get(), depthSrv.get(), sceneColorFb.get(), sceneW, sceneH, aoWorldView,
                            {aoView.x, aoView.y, aoView.w, aoView.h, {aoView.fog[0], aoView.fog[1], aoView.fog[2]}},
                            float(g_aoStrength) / float(kAoStrengthNormal));
        else
          anyAo = ao.Run(list.get(), depth.get(), depthSrv.get(), g_aoCharacters ? sceneColorFb.get() : sceneFbRO.get(), sceneW,
                         sceneH, aoView, aoMode, float(g_aoStrength) / 100.0f, g_aoCharacters);
        if (!aoLogged && aoMode != kAoBaked) {
          aoLogged = true;
          if (FILE* f = DebugLog())
            std::fprintf(f, "ambient occlusion: %s, picture %.0fx%.0f of %ux%u, projection %.4f %.4f, near %.4f, fog %.0f %.0f-%.0f\n",
                         anyAo ? "on" : "NOT AVAILABLE", aoView.w, aoView.h, sceneW, sceneH, aoView.camera.px, aoView.camera.py,
                         -aoView.camera.zb, aoView.fog[0], aoView.fog[1], aoView.fog[2]),
                std::fflush(f);
        }
        bindTarget();
        list->setViewports(RenderViewport(ox, oy, vw, vh));
        bindScene();
        bound = nullptr;
        boundPipe = nullptr;
        sceneDirty = true;
      };
      size_t hudFrom = 0;  // first draw after the title's MLAA (only the HUD from there), 0 = none
      auto drawBatches = [&](size_t from, bool hudOnly) {
      for (size_t bi = from; bi < fr.batches.size(); ++bi) {
        const Batch& b = fr.batches[bi];
        if (b.kind != 0 || !b.softDepth || (aoAt && bi == aoAt)) readDepth(false);
        if (aoAt && bi == aoAt && !hudOnly) applyOcclusion();
        if (b.kind == 1) continue;
        if (hudOnly && b.kind != 5 && (b.kind != 0 || b.offscreen)) continue;
        // Color resolve: copy of the current contents of a target to a texture (e.g. scene -> glow, glow -> AutoGlow).
        if (b.kind == 4 && b.resolveKey) {
          // The scene changes its texture at the title's MLAA if SMAA runs (SwapPicture) or the HUD has its own targets.
          const bool aaSwaps = (g_aaOn && SmaaReady()) || (hudTargets.color && scaleSet && gpu->Valid(scalePipe.get()));
          if (!capture && !generate && ResolveLater(fr, bi, aoAt, aaSwaps)) continue;
          RenderTexture* src = scene.get();
          uint32_t sw = sceneW, sh = sceneH;
          if (b.resolveSrc) {
            auto it = offs.find(b.resolveSrc);
            if (it == offs.end() || !it->second.color) continue;
            src = it->second.color.get();
            sw = it->second.w;
            sh = it->second.h;
          }
          ResolveInto(b.resolveKey, src, sw, sh);
          if (!b.resolveSrc) lastCopy = textures[b.resolveKey].get(), lastCopyAt = bi;
          bindTarget();
          bindScene();
          bound = nullptr;
          boundPipe = nullptr;
          continue;
        }
        if (b.kind != 0 || !b.offscreen) useTarget(0, 0, 0);  // our own passes (depth, shadows, SMAA) work on the scene
        if (b.kind == 0 && b.offscreen) {
          useTarget(b.offscreen, b.offW, b.offH);
          bindScene();
          bound = nullptr;
          boundPipe = nullptr;
        }
        if (b.sceneColor && sceneDirty && (b.tex[0] == kSceneColorTexKey || b.tex[1] == kSceneColorTexKey ||
                                           b.tex[2] == kSceneColorTexKey || b.tex[3] == kSceneColorTexKey)) {
          CopySceneColor();
          sceneDirty = false;
          bindScene();
          bound = nullptr;
          boundPipe = nullptr;
        }
        if (b.clearDepth) list->clearDepthStencil(true, true, 1.0f, 0);
        if (b.kind == 4) {  // Resolve of the title: copy the depth at the same moment
          // Here the title copies its depth for soft particles. They can read the depth itself, unless something changes
          // it before the last of them.
          if (b.resolve & 0x80000000u) {
            bool changed = false, copy = false;
            for (size_t i = bi + 1; i < fr.batches.size(); ++i) {
              const Batch& c = fr.batches[i];
              if (c.kind == 4 && (c.resolve & 0x80000000u)) break;
              if (c.kind != 0 || c.offscreen) continue;
              if (c.softDepth) copy = changed;
              if (WritesDepth(c)) changed = true;
            }
            softDepth = kSceneDepthTexKey;
            if (copy && g_softOn) copyDepth();
          }
          continue;
        }
        if (b.kind == 3) {
          afterAa = true;
          bool changed = g_aaOn && !onHudTargets && SmaaIntoScene();
          if (const auto to = pictureIn(hudTargets.w, hudTargets.h); ToHudTargets({ox, oy, vw, vh}, to, NeedsDepth(fr, bi + 1))) {
            ox = to[0], oy = to[1], vw = to[2], vh = to[3];
            changed = sceneDirty = true;
          }
          if (capture && !hudFrom) {
            hudFrom = bi + 1;
            fg.Capture(list.get(), scene.get(), sceneW, sceneH);
            changed = true;
          }
          Mark(kHud);
          if (changed) {
            bindTarget();
            list->setViewports(RenderViewport(ox, oy, vw, vh));
            bindScene();
            bound = nullptr;
            boundPipe = nullptr;
          }
          continue;
        }
        if (b.kind == 5) {
          RedIntoScene(b.psOffset);
          list->setViewports(RenderViewport(ox, oy, vw, vh));
          bindScene();
          bound = nullptr;
          boundPipe = nullptr;
          sceneDirty = true;
          continue;
        }
        if (b.kind == 2) {
          if (anyShadow && g_shadowsOn && applyPipe && !onHudTargets) {
            ApplyShadows(b, fr, ox, oy, vw, vh);
            anyApply = true;
          }
          bindScene();
          bound = nullptr;
          boundPipe = nullptr;
          continue;
        }
        RenderPipeline* pipe = Pipeline(b.shader, b.pixel, b.blend, b.depthCtl);
        if (!pipe) continue;
        if (pipe != boundPipe) {
          boundPipe = pipe;
          list->setPipeline(pipe);
        }
        uint64_t tex4[4] = {b.tex[0], b.tex[1], b.tex[2], b.tex[3]};
        if (b.softDepth) {
          static const bool forceDepthCopy = [] {
            const char* v = std::getenv("R3HD_NATIVE_SOFT_DEPTH_COPY");
#if defined(__ANDROID__)
            // G6-P336: Default to R32_FLOAT depth copy on Android (Adreno TBDR/UBWC) to avoid
            // simultaneous D32_S8 read-only attachment + SRV sampling hazards; allow =0 override.
            const bool on = !(v && std::strcmp(v, "0") == 0);
#else
            const bool on = v && std::strcmp(v, "1") == 0;
#endif
            g_lastSoftDepthCopy.store(on, std::memory_order_relaxed);
            REXLOG_INFO("R3PLUME soft_depth={} env={}", on ? "copy" : "direct", (v && *v) ? v : "default");
            return on;
          }();
          if (softDepth == kSceneDepthTexKey && (forceDepthCopy || WritesDepth(b))) {  // cannot read it at the same time
            copyDepth();
            boundPipe = pipe;
            list->setPipeline(pipe);
          }
          // Off, or no depth of this size: 0 = far away, particles without softening.
          tex4[1] = g_softOn && !curT && !onHudTargets ? softDepth : 0;
          readDepth(tex4[1] == kSceneDepthTexKey);
          static std::unordered_set<uint64_t> loggedSoftTex;
          if (loggedSoftTex.size() < 16 && tex4[0] != 0 && loggedSoftTex.insert(tex4[0]).second) {
            const auto sz = texSizes.count(tex4[0]) ? texSizes[tex4[0]] : std::pair<uint32_t, uint32_t>{0, 0};
            const auto lv = texLevels.count(tex4[0]) ? texLevels[tex4[0]] : 0u;
            REXLOG_INFO("R3PLUME soft_tex key={:016X} size={}x{} mips={} gpu_fmt={} blend={:08X} depth_copy={}",
                        tex4[0], sz.first, sz.second, lv, int(FormatOf(tex4[0])), b.blend,
                        tex4[1] == kSceneDepthCopyTexKey ? 1 : 0);
          }
        }
        RenderDescriptorSet* set = Set(tex4, b.samp, b.hud || afterAa);
        if (set != bound) {
          bound = set;
          list->setGraphicsDescriptorSet(set, 0);
        }
        // Overlays without depth write (LESS / LEQUAL, blended) often lie in the same plane as the geometry below them
        // but use other vertices, e.g. the glowing stripes of the board stage. With large world coordinates the
        // rounding of mul(pos, MVP) puts them some 10 LSB (24-bit) behind it, and the test drops them. A slightly
        // narrower depth range of the viewport moves depths of about 0.9-1 forward by 64 LSB. The depth bias of the
        // pipeline does not work here: for triangles that cross the near plane it can be huge, and overlays appeared in
        // front of Rayman.
        const uint32_t dcz = b.depthCtl;
        const bool overlay = (dcz & 2) && !(dcz & 4) && b.blend != 0x00010001u &&
                             (((dcz >> 4) & 7) == 1 || ((dcz >> 4) & 7) == 3);
        RenderViewport vp;
        if (curT) {  // off-screen target: viewport of the title scaled to it (without the offset of the scene in the window)
          const float sx = float(curT->w) / float(b.offW ? b.offW : 1280), sy = float(curT->h) / float(b.offH ? b.offH : 720);
          vp = RenderViewport(b.viewport[0] * sx, b.viewport[1] * sy, b.viewport[2] * sx, b.viewport[3] * sy);
        } else {
          vp = sceneViewport(b);
        }
        if (overlay) vp.maxDepth = 1.0f - 64.0f / 16777216.0f;
        list->setViewports(vp);
        list->setGraphicsRootDescriptor(RenderBufferReference(cbuf.get(), b.constOffset), 0);
        list->setGraphicsRootDescriptor(RenderBufferReference(cbuf.get(), b.psOffset), 2);
        list->drawIndexedInstanced(b.indexCount, 1, b.firstIndex, 0, 0);
        sceneDirty = true;
      }
      readDepth(false);
      };
      drawBatches(0, false);
      if (aoAt && aoAt == fr.batches.size()) applyOcclusion();
      useTarget(0, 0, 0);
      if (capture && !hudFrom) fg.Reset();  // a movie or a screen without a scene: nothing to interpolate
      if (generate && hudFrom && fg.Ready() && sceneColorFb) {
        // The real frame waits in `real`; the scene gets the intermediate one, and the HUD of this frame once more on
        // top.
        if (!real) {
          real = device->createTexture(RenderTextureDesc::ColorTarget(sceneW, sceneH, kSwapFormat));
          realSet = device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges));
          realSet->setTexture(0, real.get(), RenderTextureLayout::SHADER_READ);
        }
        list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(scene.get(), RenderTextureLayout::COPY_SOURCE));
        list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(real.get(), RenderTextureLayout::COPY_DEST));
        list->copyTexture(real.get(), scene.get());
        list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(real.get(), RenderTextureLayout::SHADER_READ));
        list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::COLOR_WRITE));
        fg.Synth(list.get(), sceneColorFb.get());
        bindTarget();
        bindScene();
        bound = nullptr;
        boundPipe = nullptr;
        drawBatches(hudFrom, true);
        realPending = true;
      }
      if (hudFrom) fg.Advance();
    } else if (capture) {
      fg.Reset();
    }
    // Final pass: the scene through the gamma curve to the window (scaled to the picture area).
    {
      auto* lut = static_cast<float*>(lutBuf->map());
      const float sx = vw / wvw, sy = vh / wvh;
      lut[1028] = sx;
      lut[1029] = sy;
      lut[1030] = ox - wox * sx;
      lut[1031] = oy - woy * sy;
      lut[1032] = wox;
      lut[1033] = woy;
      lut[1034] = wox + wvw;
      lut[1035] = woy + wvh;
      const scene_skip::Look skip = scene_skip::Current();
      lut[1036] = skip.hint;
      lut[1037] = skip.progress;
      lut[1038] = skip.dark;
      lut[1039] = skip.playstation ? 1.0f : 0.0f;
      lutBuf->unmap();
    }
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
    Mark(kIdle);
    if (realPending) {
      // Frame generation: scene and intermediate frame go in a list of their own that does not use the back buffer. A
      // list that uses it waits on the GPU until the screen releases it, and its time looked like an overloaded card.
      list->end();
      if (gpu->ListError(list.get())) {
        realPending = false;
        g_frameGen = false;
        if (anyAo) g_ao = 0;
        if (FILE* f = DebugLog()) std::fprintf(f, "frame generation off: command list rejected\n"), std::fflush(f);
        WaitIdle();
        return false;
      }
      queue->executeCommandLists(list.get(), fence.get());
      queue->waitForCommandFence(fence.get());
      workMs = MsSince(t0);
      list->begin();
#if !defined(__PS4__)
    } else if (vsyncNow && list2) {
      // V-Sync with two back buffers: work that uses a back buffer starts only when the screen has released it. So the
      // scene goes in a separate list and runs during that time, and only the final pass is left afterwards. Together
      // they did not always fit into 7 ms (144 Hz), which cost a few frames per second.
      list->end();
      if (gpu->ListError(list.get())) {
        if (anyApply) g_shadowsOn = false;
        if (anyAo) g_ao = 0;
        WaitIdle();
        return false;
      }
      queue->executeCommandLists(list.get(), nullptr);
      std::swap(list, list2);
      list->begin();
#endif
    }
    Mark(kFinal);
    PresentPass(tex, hidden ? benchFb.get() : framebuffers[image].get(), w, h, scene.get(), sceneSet.get());

    std::filesystem::path shot;
    {
      std::lock_guard<std::mutex> l(g_mu);
      if (!hidden) shot.swap(g_shotPath);
    }
    static bool pixelVerified = false;
    static bool pixelCheckFailed = false;
    static uint32_t drawnFrames = 0;
    bool runPixelProbe = false;
    std::unique_ptr<RenderBuffer> probeReadback;
    std::unique_ptr<RenderBuffer> photoReadback;
    const uint32_t sceneRowPixels = (sceneW + 63) & ~63u;
#if defined(__PS4__)
    const bool runPhotoCapture = !hidden && shot.empty() && !fr.batches.empty() && scene && sceneW && sceneH &&
                                 rex::r3hd_ps4_photo::TakeCaptureRequest();
    if (runPhotoCapture) {
      photoReadback = device->createBuffer(RenderBufferDesc::ReadbackBuffer(uint64_t(sceneRowPixels) * 4 * sceneH));
      list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(scene.get(), RenderTextureLayout::COPY_SOURCE));
      list->copyTextureRegion(RenderTextureCopyLocation::PlacedFootprint(photoReadback.get(), kSwapFormat, sceneW, sceneH, 1, sceneRowPixels),
                              RenderTextureCopyLocation::Subresource(scene.get()));
      list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
    }
#else
    constexpr bool runPhotoCapture = false;
#endif
    if (!hidden && shot.empty() && !pixelVerified && !pixelCheckFailed && !fr.batches.empty() && scene && sceneW && sceneH && !runPhotoCapture) {
      ++drawnFrames;
      if (drawnFrames == 1 || drawnFrames == 30 || drawnFrames == 60 || drawnFrames == 120) {
        runPixelProbe = true;
        probeReadback = device->createBuffer(RenderBufferDesc::ReadbackBuffer(uint64_t(sceneRowPixels) * 4 * sceneH));
        list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(scene.get(), RenderTextureLayout::COPY_SOURCE));
        list->copyTextureRegion(RenderTextureCopyLocation::PlacedFootprint(probeReadback.get(), kSwapFormat, sceneW, sceneH, 1, sceneRowPixels),
                                RenderTextureCopyLocation::Subresource(scene.get()));
        list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
      }
    }
    const uint32_t rowPixels = (w + 63) & ~63u;  // rows are aligned to 256 bytes (Direct3D 12)
    if (!shot.empty()) {
      readback = device->createBuffer(RenderBufferDesc::ReadbackBuffer(uint64_t(rowPixels) * 4 * h));
      list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(tex, RenderTextureLayout::COPY_SOURCE));
      list->copyTextureRegion(RenderTextureCopyLocation::PlacedFootprint(readback.get(), kSwapFormat, w, h, 1, rowPixels),
                              RenderTextureCopyLocation::Subresource(tex));
    }
    if (hidden) list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(tex, RenderTextureLayout::SHADER_READ));
    else list->barriers(RenderBarrierStage::NONE, RenderTextureBarrier(tex, RenderTextureLayout::PRESENT));
    EndStamps();
    list->end();

    // Executing a list with an invalid call (Close != S_OK) loses the device. It is dropped and logged, and the
    // shadows, the most complex pass, are turned off.
    if (const long hr = gpu->ListError(list.get())) {
      if (FILE* f = DebugLog()) {
        std::fprintf(f, "COMMAND LIST REJECTED (Close = 0x%08lX), shadows in this frame: %s; shadows turned off\n",
                     static_cast<unsigned long>(hr), anyApply ? "yes" : "no");
        std::fflush(f);
      }
      if (anyApply) g_shadowsOn = false;
      if (anyAo) g_ao = 0;
      WaitIdle();
      return false;
    }
    while (release.size() < swap->getTextureCount()) release.push_back(device->createCommandSemaphore());
    const RenderCommandList* cmd = list.get();
    RenderCommandSemaphore* wait = acquire.get();
    RenderCommandSemaphore* signal = release[image].get();
    DrainDebug("recording");
    const auto t1 = std::chrono::steady_clock::now();
    if (hidden) queue->executeCommandLists(cmd, fence.get());
    else queue->executeCommandLists(&cmd, 1, &wait, 1, &signal, 1, fence.get());
    busy = true;
    submitted = t1;
    if (!hidden) {
      const bool okPresent = swap->present(image, &signal, 1);
      if (!okPresent) surfaceBad = true;
      NotePresentedFrame(sceneW, sceneH, swap->getWidth(), swap->getHeight(), gpu.get(), okPresent);
    }
    if (!g_twoFrames || vsyncNow || capture || generate || !shot.empty() || runPixelProbe || runPhotoCapture) {
      WaitFor(*this);
      g_gpuBound = false;
    }
#if defined(__PS4__)
    if (runPhotoCapture && photoReadback) {
      if (const auto* p = static_cast<const unsigned char*>(photoReadback->map())) {
        rex::r3hd_ps4_photo::SetSnapshotFromBGRA(p, sceneW, sceneH, sceneRowPixels);
        uint64_t sum = 0, n = 0;  // a white or black photo: taken like that, or lost on the way?
        for (uint32_t y = 0; y < sceneH; y += 16)
          for (uint32_t x = 0; x < sceneW; x += 16, ++n) sum += p[(size_t(y) * sceneRowPixels + x) * 4 + 1];
        REXLOG_INFO("R3PLUME album_capture scene={}x{} mean_green={}", sceneW, sceneH, n ? sum / n : 0);
        photoReadback->unmap();
      }
      photoReadback.reset();
    }
#endif
    if (runPixelProbe && probeReadback) {
      if (const auto* p = static_cast<const unsigned char*>(probeReadback->map())) {
        uint64_t sampled = 0, nonzero = 0;
        for (uint32_t y = 0; y < sceneH; y += 2) {
          const unsigned char* row = p + uint64_t(y) * sceneRowPixels * 4;
          for (uint32_t x = 0; x < sceneW; x += 2) {
            ++sampled;
            if (row[x * 4] || row[x * 4 + 1] || row[x * 4 + 2]) ++nonzero;
          }
        }
        const unsigned char* mid = p + (uint64_t(sceneH / 2) * sceneRowPixels + sceneW / 2) * 4;
        if (nonzero > 0) {
          pixelVerified = true;
          r3port::MarkPlumePresented();
          REXLOG_INFO("R3PLUME first_nonblack_frame drawn_frames={} batches={} nonzero_rgb={}/{} center_px=({},{},{},{})",
                      drawnFrames, fr.batches.size(), nonzero, sampled, mid[0], mid[1], mid[2], mid[3]);
          r3port::FlushPlumeLog();
        } else if (drawnFrames >= 120) {
          pixelCheckFailed = true;
          REXLOG_ERROR("R3PLUME render_check_failed reason=\"all_black_scene\" drawn_frames={} batches={} sampled={}",
                       drawnFrames, fr.batches.size(), sampled);
#if !defined(__PS4__)
          r3port::RecordPlumeFailure("all_black_output");
#endif
        }
        probeReadback->unmap();
      }
      probeReadback.reset();
    }
    const auto t2 = std::chrono::steady_clock::now();
    // Hitch log: a frame that kept this thread busy for longer than one refresh at 60 Hz.
    static int slowLogs = 0;
    const double cpuMs = std::chrono::duration<double, std::milli>(t1 - t0).count();
    const double gpuMs = std::chrono::duration<double, std::milli>(t2 - t1).count() + std::exchange(waitMs, 0.0);
    if (cpuMs + gpuMs > 20.0 && slowLogs < 400) {
      if (FILE* f = DebugLog()) {
        ++slowLogs;
        int hour, minute, second, ms;
        platform::LocalTime(hour, minute, second, ms);
        std::fprintf(f, "%02d:%02d:%02d.%03d hitch: CPU %.1f ms (pipelines %d: %.1f ms, textures %d: %.1f ms, of which decoding %.1f ms, largest %ux%u), GPU and screen %.1f ms\n",
                     hour, minute, second, ms, cpuMs, g_cost.pipes, g_cost.pipeMs, g_cost.uploads,
                     g_cost.uploadMs, g_cost.decodeMs, g_cost.largestW, g_cost.largestH, gpuMs);
        std::fflush(f);
      }
    }
    g_acc.frames++;
    g_acc.cpu += std::chrono::duration<double, std::milli>(t1 - t0).count();
    DrainDebug("after the frame");
    if (!shot.empty() && readback) {
      if (auto* p = static_cast<const unsigned char*>(readback->map())) {
        WriteBmp(shot, p, w, h, rowPixels * 4);
        readback->unmap();
      }
      readback.reset();
    }
    return true;
  }
};

// Pacing of frame generation. A game frame arrives every `ema` ms: the intermediate one (between the previous frame and
// this one) is shown at once and the real one half an interval later. The picture is therefore half a game frame later
// than without it, as in the emulated renderer.
struct FgPacer {
  using Clock = std::chrono::steady_clock;
  static constexpr int kSteady = 8;
  Clock::time_point prev{};
  double ema = 1000.0 / 60.0;
  int streak = 0, late = 0, cooldown = 0;
  double refresh = 60.0;
  Clock::time_point refreshAt{};
  // for the log
  int mids = 0, reals = 0, plain = 0, lateSum = 0;
  double midMs = 0, gapMs = 0, gapWorst = 0, work = 0;
  Clock::time_point logAt = Clock::now();

  static double Ms(Clock::duration d) { return std::chrono::duration<double, std::milli>(d).count(); }

  // A new game frame; true = the pace is steady and an intermediate frame can be shown.
  bool Arrive(Clock::time_point t, bool on, bool* broken) {
    const double dt = Ms(t - prev);
    const bool first = prev == Clock::time_point{};
    prev = t;
    *broken = first || dt > ema * 1.7 || dt < ema * 0.4;
    if (first || dt < 2.7 || dt > 22.5) {
      streak = 0;
      if (dt >= 2.7 && dt < 100.0) ema = dt;
      return false;
    }
    if (dt < ema * 0.55 || dt > ema * 1.6) {  // above 60 FPS single frames are moved by a fraction of the interval (guest vblank clock)
      streak = 0;
      ema += (dt - ema) * 0.5;
      return false;
    }
    ema += (dt - ema) * 0.125;
    streak = std::min(streak + 1, kSteady);
    if (cooldown > 0) --cooldown;
    return on && streak >= kSteady && !cooldown;
  }

  void Refresh(void* window) {
    if (Clock::now() - refreshAt < std::chrono::seconds(2)) return;
    refreshAt = Clock::now();
    if (const double hz = platform::RefreshRate(window); hz > 1) refresh = hz;
  }

  // V-Sync would slow the game down if the screen cannot show two pictures per game frame.
  double Ratio() const { return refresh * ema / 1000.0; }  // screen refreshes per game frame
  bool VsyncOk() const { return Ratio() >= 1.88; }
  // The screen shows exactly two pictures per game frame: V-Sync keeps the distance, no timer needed.
  bool Locked() const { return Ratio() >= 1.88 && Ratio() <= 2.12; }

  void Done(Clock::time_point arrived, Clock::time_point mid, Clock::time_point realAt, double workMs) {
    ++mids;
    midMs += Ms(mid - arrived);
    const double gap = Ms(realAt - mid);
    gapMs += gap;
    gapWorst = std::max(gapWorst, std::abs(gap - ema * 0.5));
    work += workMs;
    // The card is too slow: the work on both frames does not fit into the interval. Pause for about 5 s, then try
    // again.
    late = workMs > ema * 0.7 ? late + 1 : 0;
    if (late) ++lateSum;
    if (late >= 8) {
      late = 0;
      cooldown = int(5000.0 / ema);
    }
  }

  // Time from the start of a game frame (just before it reads the controller) until its picture is presented.
  int lagN = 0;
  double lagSum = 0, lagMax = 0;
  Clock::time_point lagAt = Clock::now();
  void Latency(Clock::time_point started) {
    if (started != Clock::time_point{}) Latency(Ms(Clock::now() - started));
  }
  void Latency(double ms) {
    ++lagN;
    lagSum += ms;
    lagMax = std::max(lagMax, ms);
  }
  void LogLatency(bool vsync) {
    if (!r3port::DebugMode()) return;
    if (Clock::now() - lagAt < std::chrono::seconds(5)) return;
    lagAt = Clock::now();
    if (FILE* f = DebugLog(); f && lagN) {
      std::fprintf(f, "latency game -> screen: average %.1f ms, max %.1f ms, %.1f game frames/s, %s queue, V-Sync %s, %s\n",
                   lagSum / lagN, lagMax, lagN / 5.0, g_lowLatency ? "short" : "normal", vsync ? "on" : "off",
                   g_twoFrames && !vsync ? "two frames in work" : "one frame in work");
      std::fflush(f);
    }
    lagN = 0;
    lagSum = lagMax = 0;
  }

  void Log(bool on, bool vsync) {
    if (!r3port::DebugMode()) return;
    if (Clock::now() - logAt < std::chrono::seconds(5)) return;
    if (FILE* f = DebugLog(); f && on) {
      std::fprintf(f, "frame generation: game %.1f fps, screen %.0f Hz, V-Sync %s, %d intermediate, %d without, work %.2f ms, "
                   "intermediate after %.2f ms, distance %.2f ms (half %.2f, worst +/- %.2f), late %d%s\n",
                   1000.0 / ema, refresh, vsync ? "on" : "off", mids, plain, mids ? work / mids : 0.0, mids ? midMs / mids : 0.0,
                   mids ? gapMs / mids : 0.0, ema * 0.5, gapWorst, lateSum, cooldown ? ", PAUSED (card too slow)" : "");
      std::fflush(f);
    }
    mids = plain = lateSum = 0;
    midMs = gapMs = gapWorst = work = 0;
    logAt = Clock::now();
  }
};

void ThreadMain(void* window) {
  int lastW = 0, lastH = 0;
  platform::WindowSize(window, lastW, lastH);

  r3port::ArmPlumeInitLatch();
  REXLOG_INFO("R3PLUME init_start build_rev=" R3HD_NATIVE_BUILD_REV " window={} size={}x{}", window != nullptr ? 1 : 0, lastW, lastH);
  r3port::FlushPlumeLog();

  Renderer& r = *new Renderer;  // never destroyed: its threads live until the end of the process
#ifdef __ANDROID__
  while (!(window = r3port::AcquireSurface())) {  // left before the first picture
    if (r3port::Away()) r3port::WaitWhileAway();
    else std::this_thread::sleep_for(std::chrono::milliseconds(20));
  }
  r.surface = window;
#endif
  const bool ok = r.Init(window);
  {
    std::lock_guard<std::mutex> l(g_mu);
    g_started = true;
  }
  g_cv.notify_all();
  if (!ok) {
    const std::string reason = std::string(r.gpu->Name()) + (r.error.empty() ? ": init_failed" : ": " + r.error);
    r3port::RecordPlumeFailure(reason.c_str());
#ifdef __ANDROID__
    r3port::SurfaceGivenBack();
#endif
    REXLOG_ERROR("R3PLUME init_failed reason=\"{}\" next_launch_fallback=xenos", reason);
    const std::string text = std::string("The native renderer could not start (") + r.gpu->Name() +
                             (r.error.empty() ? "" : ": " + r.error) + "). Choose the renderer \"Emulated\" in PC Settings.";
    if (FILE* f = DebugLog()) std::fprintf(f, "%s\n", text.c_str()), std::fflush(f);
    platform::ErrorBox(window, text.c_str());
    return;
  }

  Frame frame;
  FgPacer pacer;
  for (;;) {
    platform::PumpMessages();
    // The window belongs to the UI thread of the runtime, so its size and the keys are polled here.
    // On exit the runtime destroys the window. Nothing may be drawn after that, so this thread only waits for the end of
    // the process.
    int width = 0, height = 0;
    if (!platform::WindowSize(window, width, height)) {
      for (;;) std::this_thread::sleep_for(std::chrono::seconds(1));
    }
    if (width != lastW || height != lastH) {
      lastW = width;
      lastH = height;
      g_resized = true;
    }
    PollGameWindowKeys();
    if (!r.KeepSurface()) continue;
    r.BeginFrame();
    bool fresh = false;
    {
      std::unique_lock<std::mutex> l(g_mu);
      g_cv.wait_for(l, std::chrono::milliseconds(33), [] { return g_hasPending; });
      if (g_hasPending) {
        MergeOlderUploads(g_pending.uploads, frame.uploads);  // not uploaded yet
        Frame old = std::move(frame);
        frame = std::move(g_pending);
        g_pending = Frame{};
        RecycleLocked(std::move(old));
        g_hasPending = false;
        fresh = true;
      }
    }
    if (fresh) g_cv.notify_all();  // the game waits in SubmitFrame for the free place
    if (fresh) r.ApplyStatics(frame);
    // The same frame is drawn again only if the game gives no new one for a while (loading) or the size has changed.
    static auto lastDraw = std::chrono::steady_clock::now();
    const auto nowDraw = std::chrono::steady_clock::now();
    const bool redraw = g_resized || g_sceneChanged || g_surfaceNew.exchange(false) || nowDraw - lastDraw > std::chrono::milliseconds(100);
    if (fresh || redraw) {
      lastDraw = nowDraw;
      const bool fgOn = g_frameGen && r.fg.Ok();
      bool generate = false, broken = false;
      if (fresh) generate = pacer.Arrive(frame.submitted, fgOn, &broken);
      if (fgOn) pacer.Refresh(window);
      if (fresh && !generate) ReleaseGame(frame.seq);
      if (broken || !fgOn) r.fg.Reset();
      r.vsyncNow = g_vsync && (!generate || pacer.VsyncOk());
      if (r.Draw(frame, fgOn && fresh, generate) && fresh) frame.uploads.clear();  // textures are uploaded only once
      if (fresh) ReleaseGame(frame.seq);
      // Minimized: nothing is drawn, so nothing holds the game back, and it ran at 1,800 frames per second for nobody.
      // Not with Bench(): that is the speed of the title alone, without any drawing.
      if (r.swap->isEmpty() && !Bench()) std::this_thread::sleep_for(std::chrono::milliseconds(16));
      if (fresh && !r.realPending) {
        if (r.busy) r.gameFrame = frame.started;
        else pacer.Latency(frame.started);
      }
      for (double ms : r.latencies) pacer.Latency(ms);
      r.latencies.clear();
      if (r.realPending) {
        const auto mid = std::chrono::steady_clock::now();
        const auto half = std::chrono::duration_cast<std::chrono::steady_clock::duration>(
            std::chrono::duration<double, std::milli>(pacer.ema * 0.5));
        if (!(r.vsyncNow && pacer.Locked())) platform::WaitUntil(mid + half);
        r.PresentReal();
        pacer.Latency(frame.started);
        pacer.Done(frame.submitted, mid, std::chrono::steady_clock::now(), r.workMs);
      } else if (fresh) {
        ++pacer.plain;
      }
      pacer.LogLatency(r.vsyncNow);
      pacer.Log(fgOn, r.vsyncNow);
    }
    // Once per second: averages for GetStats.
    static auto last = std::chrono::steady_clock::now();
    const auto now = std::chrono::steady_clock::now();
    const double el = std::chrono::duration<double>(now - last).count();
    if (el >= 1.0) {
      std::lock_guard<std::mutex> l(g_mu);
      g_stats.fps = g_acc.frames / el;
      g_stats.cpuMs = g_acc.frames ? g_acc.cpu / g_acc.frames : 0;
      g_stats.gpuMs = g_acc.frames ? g_acc.gpu / g_acc.frames : 0;
      g_stats.gpuBusy = g_acc.gpu / el / 10.0;
      g_stats.skippedPerSec = int(g_acc.skipped / el + 0.5);
      g_stats.gpuParts.clear();
      for (int i = 0; i < kIdle && g_acc.frames; ++i) {
        char text[64];
        if (g_acc.parts[i] <= 0) continue;
        std::snprintf(text, sizeof text, "%s%s %.3f", g_stats.gpuParts.empty() ? "" : ", ", kGpuPartNames[i], g_acc.parts[i] / g_acc.frames);
        g_stats.gpuParts += text;
      }
      g_acc = StatAcc{};
      last = now;
    }
    r.LogMemory();
  }
}

}  // namespace

uint32_t BinkShader(bool pixel) { return 1 + uint32_t(pixel ? TitleShaders().ps.size() : TitleShaders().vs.size()); }

ShaderId IdentifyShader(bool pixel, const uint8_t* ucode, size_t size) {
  const std::vector<TitleShader>& tab = pixel ? TitleShaders().ps : TitleShaders().vs;
  int best = -1;
  for (size_t i = 0; i < tab.size(); ++i) {
    const TitleShader& g = tab[i];
    if (g.ucodeSize > size || std::memcmp(ucode, g.ucode, g.ucodeSize) != 0) continue;
    if (best < 0 || g.ucodeSize > tab[best].ucodeSize) best = int(i);  // the longest match
  }
  return best < 0 ? ShaderId{} : MakeId(pixel, best);
}

const char* ShaderName(bool pixel, int index) {
  if (index <= 0) return "(substitute)";
  return (pixel ? TitleShaders().ps : TitleShaders().vs)[index - 1].name;
}

float SceneScale() { return g_sceneScaleY.load(); }

bool ShaderPorted(bool pixel, int index) {
  if (index <= 0) return false;
  return (pixel ? TitleShaders().ps : TitleShaders().vs)[index - 1].code.data != nullptr;
}

void Start(void* gameWindow) {
  // Store the persistent renderer thread without calling std::thread::detach(), which throws std::system_error
  // and triggers std::terminate() on Nintendo Switch (devkitA64/libnx).
  static std::thread* renderThread = nullptr;
  std::call_once(g_once, [gameWindow] { renderThread = new std::thread(ThreadMain, gameWindow); });
}

void SetGammaRamp(bool pwl, const uint16_t* v) {
  // v: 3 channels (R, G, B) of 256 values (table) or of 128 pairs (base, delta) (piecewise linear), 16-bit, of which
  // bits 6-15 are used. The display output of the Xbox 360 converts an 8-bit color like this:
  //   table: out = tab[v]
  //   piecewise linear: v10 = 10-bit input, i = v10 >> 3, f = v10 & 7, out = base[i] + delta[i] * f / 8
  //   (DC_LUTA_CONTROL = 3: steps of 8 for 128 entries)
  float lut[256][4];
  for (int i = 0; i < 256; ++i) {
    for (int ch = 0; ch < 3; ++ch) {
      float out = i / 255.0f;
      if (v && pwl) {
        const int v10 = (i << 2) | (i >> 6);
        const int idx = v10 >> 3, f = v10 & 7;
        const int b = v[ch * 256 + idx * 2] >> 6, dl = v[ch * 256 + idx * 2 + 1] >> 6;
        out = float(b + ((dl * f) >> 3)) / 1023.0f;
      } else if (v) {
        out = float(v[ch * 256 + i] >> 6) / 1023.0f;
      }
      lut[i][ch] = out < 0 ? 0 : out > 1 ? 1 : out;
    }
    lut[i][3] = 1.0f;
  }
  std::lock_guard<std::mutex> l(g_mu);
  std::memcpy(g_gammaLut, lut, sizeof(lut));
  g_gammaKind = v ? (pwl ? 2 : 1) : 0;
}

Stats GetStats() {
  std::lock_guard<std::mutex> l(g_mu);
  return g_stats;
}

void RequestScreenshot(const std::filesystem::path& bmp) {
  std::lock_guard<std::mutex> l(g_mu);
  g_shotPath = bmp;
}

Frame TakeFrame() {
  static bool second = false;  // game thread only
  second = !second;
  const uint32_t base = kStaticArenaBytes + (second ? kDynamicVertBytes : 0);
  {
    std::lock_guard<std::mutex> l(g_mu);
    if (!g_framePool.empty()) {
      Frame f = std::move(g_framePool.back());
      g_framePool.pop_back();
      f.dynamicBase = base;
      return f;
    }
  }
  Frame f;
  f.dynamicBase = base;
  f.verts.reserve(4u << 20);
  f.indices.reserve(1u << 20);
  f.consts.reserve(300u * (kVsConstBytes + kPsConstBytes));
  f.batches.reserve(1024);
  return f;
}

void SubmitFrame(Frame&& frame) {
#ifdef __ANDROID__
  r3port::WaitWhileAway();  // the game stands still here, between two pictures, as with the emulated renderer
#endif
  {
    std::unique_lock<std::mutex> l(g_mu);
    // The first frame waits for the pipelines (Prewarm), before the title starts its first movie.
    g_cv.wait_for(l, std::chrono::duration<double, std::milli>(kWarmLimitMs + 15000.0), [] { return g_started; });
    // Like a swap chain with one frame in the queue: wait until the renderer has taken the previous one (with V-Sync
    // the game then runs at the refresh rate). At most 100 ms, so that a minimized window does not stop the game.
    if (g_hasPending)
      g_cv.wait_for(l, std::chrono::milliseconds(100), [] { return !g_hasPending; });
    // If the previous frame was never drawn, keep its uploads.
    if (g_hasPending) {
      MergeOlderUploads(frame.uploads, g_pending.uploads);
      MergeOlderStatics(frame, g_pending);
      g_acc.skipped++;
      RecycleLocked(std::move(g_pending));
    }
    g_pending = std::move(frame);
    g_pending.submitted = std::chrono::steady_clock::now();
    static std::chrono::steady_clock::time_point started{};
    g_pending.started = started;
    const uint64_t seq = g_pending.seq = ++g_submitSeq;
    g_hasPending = true;
    if (g_lowLatency && (g_vsync || g_gpuBound)) {
      g_cv.notify_all();
      g_cv.wait_for(l, std::chrono::milliseconds(100), [seq] { return g_releasedSeq >= seq; });
    }
    started = std::chrono::steady_clock::now();
  }
  g_cv.notify_all();
}

void SetHostOption(std::string_view name, int v) {
  if (name == "plume_aa") g_aaOn = v != 0;
  else if (name == "plume_anisotropy") g_aniso = std::clamp(v, 1, 16);
  else if (name == "plume_game_filtering") g_gameFiltering = v != 0;
  else if (name == "plume_soft_particles") g_softOn = v != 0;
  else if (name == "plume_shadows") g_shadowsOn = v != 0;
  else if (name == "plume_ao") g_ao = std::clamp(v, 0, kAoBaked);
  else if (name == "plume_ao_strength") g_aoStrength = std::clamp(v, 0, 200);
  else if (name == "plume_ao_characters") g_aoCharacters = v != 0;
  else if (name == "plume_gamma") g_gammaOn = v != 0;
  else if (name == "plume_vsync") g_vsync = v != 0;
  else if (name == "plume_frame_generation") g_frameGen = v != 0;
  else if (name == "plume_resolution_scale") {
    g_resAuto = false;
    g_resScale = std::clamp(v, 0, 8);
    g_sceneChanged = true;
  } else if (name == "plume_resolution_auto") {
    g_resAuto = v != 0;
    g_sceneChanged = true;
  } else if (name == "plume_resolution_percent") {
    g_resPercent = std::clamp(v, 50, 200);
    g_sceneChanged = true;
  } else if (name == "plume_resolution_1080") {
    g_res15 = v != 0;
    g_sceneChanged = true;
  }
}

}  // namespace r3plume
