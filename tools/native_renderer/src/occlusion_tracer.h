// The rays of the baked ambient occlusion on the graphics card (r3_bake_rays.hlsl). It has a command queue of its own and
// is used from the thread that bakes, so it does not wait for the frames of the title, which stop while a level loads.
#pragma once

#include <memory>
#include <mutex>
#include <string>

#include "gpu_backend.h"
#include "occlusion_bake.h"
#include "plume_render_interface.h"
#include "title_shaders.h"

namespace r3plume {

class GpuOcclusionTracer final : public OcclusionTracer {
 public:
  // On the thread of the renderer. Nullptr if the card cannot do it.
  static std::unique_ptr<GpuOcclusionTracer> Create(plume::RenderDevice* device, ShaderCode shader,
                                                    plume::RenderShaderFormat format, const GpuBackend* gpu);

  // On any thread, one at a time.
  bool Trace(const OcclusionScene& scene, const std::vector<OcclusionPoint>& points, bool gentle,
             const std::atomic<bool>& cancel, std::vector<float>& open) override;

 private:
  struct Consts {
    uint32_t points, nodes, rays, firstRays;
    float reach, lift, pad[2];
  };
  static_assert(sizeof(Consts) == 32);

  plume::RenderDevice* device_ = nullptr;
  const GpuBackend* gpu_ = nullptr;
  std::mutex mutex_;
  bool failed_ = false;
  std::unique_ptr<plume::RenderCommandQueue> queue_;
  std::unique_ptr<plume::RenderCommandList> list_;
  std::unique_ptr<plume::RenderCommandFence> fence_;
  std::unique_ptr<plume::RenderPipelineLayout> layout_;
  std::unique_ptr<plume::RenderShader> shader_;
  std::unique_ptr<plume::RenderPipeline> pipe_;
};

}  // namespace r3plume
