// The native renderer (renderer.cpp) as guest_hooks.cpp and app_bridge.cpp see it.
//
// Every frame the hooks hand over raw draws: vertices from guest buffers, indices, shader constants and the layout of
// the vertex declaration. The title's own shaders, converted to shader model 6, do the rest on the GPU: skinning,
// morphing, texture animation, multi-texturing, fog.
#pragma once

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <new>
#include <string_view>
#include <utility>
#include <string>
#include <vector>

#include "texture_decode.h"

namespace r3plume {

// Constant blocks of one draw (layout: r3_common.hlsli), multiples of 256 bytes as D3D12 requires.
//   b0 (kVsConstBytes): c0-c255 of the vertex shader, then our header R3_HEADER from c256
//   b1 (kPsConstBytes): c0-c255 of the pixel shader; draws with the same constants share it (Batch::psOffset)
constexpr uint32_t kHeaderOffset = 256 * 16;  // c256: r3Slots, r3Base, r3Stride, r3Misc
constexpr uint32_t kVsConstBytes = 4352;
constexpr uint32_t kPsConstBytes = 4096;

// Texture key of the scene depth (soft particles, C_NOOV_SOFT.psh, sampler 1), and of a copy of it (CopySceneDepth). Keys of
// guest textures are address << 32, so small numbers are free (0 = white, 1-2 = SMAA tables).
constexpr uint64_t kSceneDepthTexKey = 3;
constexpr uint64_t kSceneDepthCopyTexKey = 5;
// Copy of the scene color (a 1280x720 render target of the title used as a texture, e.g. Glow + Mirrors): made just
// before the draw that uses it.
constexpr uint64_t kSceneColorTexKey = 4;
// Textures made by a Resolve of the title (EDRAM -> texture): key from the address of the destination. Keys of guest
// textures have non-zero upper 32 bits, so this range (< 2^32) cannot collide.
constexpr uint64_t ResolvedKey(uint32_t base) { return 0x10000000ull | (base >> 12); }
constexpr bool IsResolvedKey(uint64_t key) { return (key >> 28) == 1; }

// Vertex buffer on the GPU (root SRV t8): [static arena | dynamic vertices of the frame]. The arena keeps guest buffers
// that do not change (level geometry); they are uploaded once and then only compared by hash.
// All of it stays within 128 MB, the largest storage buffer that every Vulkan driver has to support.
constexpr uint32_t kStaticArenaBytes = 96u << 20;
constexpr uint32_t kDynamicVertBytes = 16u << 20;

// Write to the static arena: `words` dwords from Frame::staticData[data] to byte `offset`.
struct StaticWrite {
  uint32_t offset = 0, data = 0, words = 0;
};

// Allocator that does not clear on resize (the buffers of a frame are overwritten at once).
template <class T>
struct NoInitAlloc : std::allocator<T> {
  using std::allocator<T>::allocator;
  template <class U>
  struct rebind {
    using other = NoInitAlloc<U>;
  };
  template <class U>
  void construct(U* p) noexcept {
    ::new (static_cast<void*>(p)) U;
  }
  template <class U, class... A>
  void construct(U* p, A&&... a) {
    ::new (static_cast<void*>(p)) U(std::forward<A>(a)...);
  }
};
template <class T>
using FrameVec = std::vector<T, NoInitAlloc<T>>;

struct DrawHeader {
  uint32_t slots[16];  // attributes (0 = none)
  uint32_t base[8];  // start of the stream in Frame::verts (bytes)
  uint32_t stride[8];  // vertex stride of the stream (bytes)
  float misc[4];  // alpha threshold; color factor + HD+ bits; y scale of 2D in 16:10; mask of point-sampled slots
};

struct Batch {
  uint32_t firstIndex = 0, indexCount = 0;
  uint32_t constOffset = 0;  // bytes in Frame::consts: block b0
  uint32_t psOffset = 0;  // bytes in Frame::consts: block b1
  uint32_t shader = 0;  // vertex shader: 0 = substitute, 1.. = entry of game_shaders.inc
  uint32_t pixel = 0;  // pixel shader: 0 = substitute, 1.. = entry of game_shaders.inc
  uint64_t tex[4] = {};  // textures of samplers 0-3 (0 = white)
  // State of samplers 0-3 from the Xenos fetch constants (device + 1152 + 24n): bits 0-2 / 3-5 addressing u / v, 6-7
  // mag filter, 8-9 min filter, 10-11 mip filter, 12-14 anisotropy.
  uint16_t samp[4] = {};
  uint32_t blend = 0x00010001;  // RB_BLENDCONTROL0 (device + 10552); 0x00010001 = no blending
  uint32_t depthCtl = 0x36;  // RB_DEPTHCONTROL (device + 10548): stencil, depth test / write / function
  // 0 = scene, 1 = shadow map (1024x1024 depth), 2 = shadow pass (shadowmap.psh),
  // 3 = place of the title's MLAA (mlaa_edge.psh): SMAA here, only the HUD follows,
  // 4 = Resolve of the title (EDRAM -> texture), flags in `resolve`,
  // 5 = red correction of the whole picture (redcorrection.psh, constants in psOffset)
  uint32_t kind = 0;
  bool hud = false;  // 2D draw (2T_2D, sprite2dt4, 2dLine): always sampled as in the title
  bool sceneColor = false;  // uses kSceneColorTexKey: copy the scene first (if it changed)
  bool clearDepth = false;  // clear depth and stencil first (on the Xbox 360 the Resolve does it)
  uint32_t resolve = 0;  // kind 4: flags of the Resolve (bits 0-2: target, 4 = depth); bit 31 = scene depth
  uint32_t resolveKey = 0;  // kind 4, color copy: key of the destination (ResolvedKey), 0 = none
  uint32_t resolveSrc = 0;  // kind 4: source target (0 = scene, otherwise the id of an off-screen target)
  uint32_t offscreen = 0;  // draw to an off-screen target (EDRAM outside the scene, e.g. the 640x360 glow)
  uint16_t offW = 0, offH = 0;  // size of that target in the title's pixels (at 1280x720)
  bool softDepth = false;  // soft particles: they read the scene depth
  // A flat surface that is blended but writes depth, as the reflecting floors of the title. Its depth is
  // glass[0] * x + glass[1] * y + glass[2], x and y in clip space (-1..1). All 0 = none.
  float glass[3] = {};
  uint64_t mesh = 0;  // static vertex buffer: MeshKey of its first triangle (level_geometry.h), 0 = none
  float viewport[4] = {0, 0, 1280, 720};  // viewport of the title (x, y, width, height), device + 13024-13036
};

// Texture to upload: either RGBA8 (rows of width * 4 bytes), or guest bytes that the renderer decodes on its worker threads.
struct TextureUpload {
  uint64_t key = 0;
  uint32_t width = 0, height = 0;
  std::vector<uint8_t> rgba;
  bool mips = true;  // make a mip chain (not for movie frames and helper tables)
  XenosTextureInfo guest;    // format of `raw`
  std::vector<uint8_t> raw;  // from ReadTexture; empty: rgba is ready
};

// A texture of the title that this frame draws with a picture of a mod.
struct PictureUse {
  uint64_t key = 0;  // TextureUpload::key
  uint32_t picture = 0;  // from FindPicture (texture_replacement.h)
  uint32_t swizzle = 0;  // of the title's texture (XenosTextureInfo::swizzle)
};

struct Frame {
  FrameVec<uint32_t> verts;  // dynamic vertices (behind the arena), dwords already little-endian
  FrameVec<uint32_t> staticData;  // data of new or changed static buffers
  std::vector<StaticWrite> statics;  // where they go in the arena
  FrameVec<uint32_t> indices;  // indices relative to the first vertex of the draw
  FrameVec<uint8_t> consts;  // constant blocks b0 / b1
  std::vector<Batch> batches;
  std::vector<TextureUpload> uploads;
  std::vector<PictureUse> pictures;  // textures of this frame that a mod replaces
  uint32_t dynamicBase = kStaticArenaBytes;  // where `verts` go: two places in turn, because the GPU may still read the last frame
  float aspectY = 1.0f;  // 1 = 16:9; 16:10: (window width / height) / (16/9), i.e. 0.9 (R3HDAspectProjectionYScale)
  float aspectWide = 1.0f;  // 1 = 16:9/16:10; >1 = G6-P232 ultrawide factor (R3HDAspectWide)
  std::chrono::steady_clock::time_point started{};  // when the game started this frame (return of the previous SubmitFrame)
  uint64_t seq = 0;  // number given by SubmitFrame
  char level[32] = {};  // name of the level that the title has loaded
  std::chrono::steady_clock::time_point submitted{};  // when it was submitted (pace of the game for frame generation)
  uint32_t clearColor = 0;  // clear color of the scene (ARGB): black, or the background color with HD+ sky_clear
};

// An empty frame to fill, with buffers of frames already drawn (capacity kept). Fresh buffers cost about 0.5 ms per
// frame in page faults alone.
Frame TakeFrame();

// Shader indices of the Bink movie (r3_bink.hlsl) in Batch::shader / Batch::pixel.
uint32_t BinkShader(bool pixel);

// Recognizes a shader of the title by its microcode (table made by port_game_shaders.py).
struct ShaderId {
  int index = 0;  // 0 = unknown (substitute), 1.. = table entry
  bool skip = false;  // shader of a pass that is not drawn (MLAA, copies)
  uint32_t samplers = 1;  // pixel shader: mask of the samplers 0-3 in use
  // 1 = vertex shader that casts a shadow (skinningshadow.vsh), 2 = shadow pass (shadowmap.psh),
  // 3 = first pass of the MLAA (mlaa_edge.psh), 4 = 2D vertex shader (HUD, menus),
  // 5 = soft particles (c_noov_soft.psh, scene depth in sampler 1), 6 = red correction (redcorrection.psh)
  int role = 0;
};
ShaderId IdentifyShader(bool pixel, const uint8_t* ucode, size_t size);
const char* ShaderName(bool pixel, int index);
// Whether the shader was converted (false: a substitute is used).
bool ShaderPorted(bool pixel, int index);
// Height of the scene target / 720 (resolution scale).
float SceneScale();

// Starts the renderer thread (once). gameWindow = HWND of the game window.
void Start(void* gameWindow = nullptr);

// Value of a plume_* setting; app_bridge.cpp owns the settings.
void SetHostOption(std::string_view name, int value);

// Hands over one frame. Waits until the previous one was taken, so the game runs at the pace of the window.
void SubmitFrame(Frame&& frame);

// Gamma ramp that D3D loads into the display output (sub_82333010: piecewise linear, 3 x 128 pairs base/delta;
// sub_82332F20: table of 3 x 256). v = nullptr: no curve. Values in host byte order.
void SetGammaRamp(bool pwl, const uint16_t* v);

// Averages of the last second.
struct Stats {
  double fps = 0;  // frames drawn by the renderer
  double cpuMs = 0;  // CPU time to record one frame
  double gpuMs = 0;  // work of the GPU on one frame, from its own clock (only with R3HD_NATIVE_DEBUG=1)
  double gpuBusy = 0;  // the same in percent of the time
  int skippedPerSec = 0;  // game frames replaced before they were drawn
  std::string gpuParts;  // where the time of the GPU goes, ms per frame
};
Stats GetStats();
// Writes the next drawn frame to a BMP file (part of a capture).
void RequestScreenshot(const std::filesystem::path& bmp);

}  // namespace r3plume
