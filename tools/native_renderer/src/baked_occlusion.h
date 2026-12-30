// The baked ambient occlusion in the renderer: reads the level's geometry, bakes it on background threads (or loads an
// earlier result), brings the grid to the GPU and applies it in one pixel pass (r3_baked_ao.hlsl).
// Much cheaper per frame than the real-time effect (ambient_occlusion.h), without shadows of characters and moving things.
#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "gpu_backend.h"
#include "level_geometry.h"
#include "occlusion_bake.h"
#include "occlusion_tracer.h"
#include "plume_render_interface.h"
#include "renderer.h"
#include "title_shaders.h"

namespace r3plume {

class BakedOcclusion {
 public:
  using LogFn = void (*)(const char* text);

  void Setup(plume::RenderDevice* device, ShaderCode vs, ShaderCode ps, ShaderCode rays, plume::RenderFormat colorFormat,
             plume::RenderShaderFormat shaderFormat, const GpuBackend* gpu, LogFn log, std::filesystem::path game,
             std::filesystem::path cache);

  // Once per drawn frame, on or off: frees what the last frames may still have used.
  void NextFrame();
  // Once per frame while the effect is on, also behind a loading screen: starts the work for a new level, takes over
  // finished results and brings them to the GPU. Before the first draw of `list`.
  void Update(const Frame& frame, plume::RenderCommandList* list);
  // The effect was switched off: stops the work and frees the memory.
  void Stop();
  // Before the scene targets are recreated.
  void Release() { set_.reset(); }

  // Rows of view * projection of this frame, from a draw before `end` whose place in the world is known. False: not found.
  bool FindView(const Frame& frame, size_t end, std::array<double, 16>& viewProjection);

  struct View {
    float x = 0, y = 0, w = 0, h = 0;  // picture in the scene target (pixels)
    float fog[3] = {};  // fogParam of the title: on, start, end
  };
  // `depth` is in DEPTH_WRITE and comes back to it; `color` = the scene without depth, in COLOR_WRITE. Changes pipeline,
  // descriptor sets, framebuffer, viewport and scissor. strength 1 = as computed. False: nothing to show yet.
  bool Run(plume::RenderCommandList* list, plume::RenderTexture* depth, const plume::RenderTextureView* depthSrv,
           plume::RenderFramebuffer* color, uint32_t w, uint32_t h, const std::array<double, 16>& viewProjection,
           const View& view, float strength);

 private:
  using Clock = std::chrono::steady_clock;
  static constexpr uint32_t kPerRow = 32, kSlab = kPerRow * kPerRow;  // bricks per row / per layer of the atlas
  static constexpr uint32_t kTableWidth = 1024;

  struct Job {  // shared with its thread, which may outlive the interest in it
    std::string level;
    std::filesystem::path game, cache;
    std::vector<uint8_t> moving;  // empty: as in the saved result
    std::atomic<bool> cancel{false}, geometryReady{false}, done{false};
    std::shared_ptr<const LevelGeometry> geometry;  // written before geometryReady
    std::shared_ptr<GpuOcclusionTracer> tracer;  // null: the processor traces the rays
    bool gentle = false;  // the level is already on the screen
    BakedAo result;  // written before done
    std::string note;
  };
  static void Work(std::shared_ptr<Job> job);
  void Start(const std::string& level, std::shared_ptr<const LevelGeometry> geometry, std::vector<uint8_t> moving);
  void TakeGeometry(std::shared_ptr<const LevelGeometry> geometry);
  void MarkMoving(uint32_t object);

  struct Grid {  // on the GPU
    std::unique_ptr<plume::RenderTexture> atlas, table;
    std::unique_ptr<plume::RenderTextureView> atlasView;
    uint32_t entries = 0, depth = 0;
    int origin[3] = {};  // BakedAo::origin
  };
  bool CreatePipeline();
  void Upload(plume::RenderCommandList* list);  // a part of `incoming_` per frame

  struct Consts {
    float rayX[4], rayY[4], rayZ[4], eye[4], rect[4], depthFog[4], atlas[4];
    uint32_t size[4];
  };
  static_assert(sizeof(Consts) == 128);
  // r = inverse of the rows 0, 1 and 3 of the 3x3 part of vp.
  Consts Constants(const std::array<double, 16>& vp, const double (&r)[9], uint32_t w, uint32_t h, const View& view, float strength) const;

  plume::RenderDevice* device_ = nullptr;
  ShaderCode vsBlob_{}, psBlob_{}, raysBlob_{};
  plume::RenderFormat colorFormat_ = plume::RenderFormat::UNKNOWN;
  plume::RenderShaderFormat shaderFormat_ = plume::RenderShaderFormat::UNKNOWN;
  const GpuBackend* gpu_ = nullptr;
  LogFn log_ = nullptr;
  std::filesystem::path game_, cache_;

  std::string level_;
  std::shared_ptr<Job> job_;
  std::shared_ptr<GpuOcclusionTracer> tracer_;
  bool tracerTried_ = false;
  std::shared_ptr<const LevelGeometry> geometry_;
  std::unordered_map<uint64_t, std::vector<uint32_t>> meshes_;  // MeshKey -> elements
  std::vector<uint8_t> moving_;  // per object: it was seen away from its place in the level file
  std::vector<uint8_t> casts_;  // per object: it has opaque surfaces, so it counts in the result
  bool rebake_ = false;  // the result contains an object that moves
  std::chrono::seconds patience_{};  // time without a new moving object before the level is baked again
  Clock::time_point movingAt_{}, shownAt_{}, startedAt_{};
  bool firstPicture_ = false;  // the level has not been drawn yet since startedAt_

  std::unique_ptr<plume::RenderPipelineLayout> layout_;
  std::unique_ptr<plume::RenderShader> vs_, ps_;
  std::unique_ptr<plume::RenderPipeline> pipe_;
  std::unique_ptr<plume::RenderSampler> sampler_;
  std::unique_ptr<plume::RenderDescriptorSet> set_;
  Grid grid_, next_;
  BakedAo incoming_;
  uint32_t uploaded_ = 0;  // layers of incoming_ that are on the GPU
  bool uploading_ = false, ready_ = false, failed_ = false;
  // Upload buffers and replaced textures, freed when no command list can use them any more.
  struct Retired {
    int frames = 3;
    std::unique_ptr<plume::RenderBuffer> buffer;
    Grid grid;
    std::unique_ptr<plume::RenderDescriptorSet> set;
  };
  std::vector<Retired> retired_;
};

}  // namespace r3plume
