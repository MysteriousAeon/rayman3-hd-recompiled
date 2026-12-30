// What the renderer needs from the graphics API beside Plume's common interface: diagnosis of objects that the driver has
// rejected, memory, the identity of the driver. Direct3D 12 (gpu_d3d12.cpp) is the API on Windows, Vulkan
// (gpu_vulkan.cpp) the one on Linux; R3HD_NATIVE_API=vulkan chooses it on Windows as well, to test it there.
#pragma once

#include <cstdio>
#include <memory>
#include <string>

#include "plume_render_interface.h"

namespace r3plume {

class GpuBackend {
 public:
  struct Memory {  // MB
    double used = 0, budget = 0;  // of the graphics card
    double systemUsed = 0, systemBudget = 0;
  };

  virtual ~GpuBackend() = default;
  virtual const char* Name() const = 0;
  virtual plume::RenderShaderFormat ShaderFormat() const = 0;
  virtual std::unique_ptr<plume::RenderInterface> CreateInterface() = 0;
  // After the device was created. log: native_renderer.log, or nullptr. Returns what is missing (empty = usable).
  virtual std::string Attach(plume::RenderDevice* device, FILE* log) = 0;

  // Plume returns an object even when the driver has refused it.
  virtual bool Valid(const plume::RenderPipeline* pipeline) const = 0;
  virtual bool Valid(const plume::RenderTexture* texture) const = 0;
  // Result of the last end(); 0 = good. A bad list must not be executed.
  virtual long ListError(const plume::RenderCommandList* list) const = 0;

  // Another number of pictures for the window. Only while the GPU is idle, and before RenderSwapChain::resize(), which
  // creates them. A refused change leaves the old number.
  virtual void SetBufferCount(plume::RenderSwapChain* swap, uint32_t count) const = 0;

  // Until nothing of the device is in use, the pictures handed to the window included. Before a swap chain is destroyed.
  virtual void WaitForPresents() const {}

  virtual Memory MemoryUse() const = 0;
  // Graphics card and driver version: with another one the driver compiles every pipeline again.
  virtual std::string DriverId() const = 0;
  // Writes messages of the validation layer and the reason of a lost device to the log.
  virtual void Diagnose(const char* where, FILE* log) = 0;

  // Format of the shadow map. Direct3D 12 wants a typeless texture for two kinds of views.
  virtual plume::RenderFormat ShadowMapFormat() const = 0;
  virtual plume::RenderFormat ShadowReadFormat() const = 0;
  // Whether hardware BC1/BC3 texture compression is supported by the device.
  virtual bool SupportsBC() const { return true; }
};

bool UseVulkan();
std::unique_ptr<GpuBackend> CreateBackend();

}  // namespace r3plume
