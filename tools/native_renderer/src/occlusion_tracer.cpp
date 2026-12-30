// See occlusion_tracer.h.
#include "occlusion_tracer.h"

#include <algorithm>
#include <chrono>
#include <cstring>
#include <thread>

namespace r3plume {
namespace {

// One submission should take about this long: short enough for the picture of the title on a card that cannot do both at
// once, and far below the 2 seconds after which Windows takes a card for hung.
constexpr double kStepMs = 4.0;
constexpr uint32_t kFirstStep = 8192, kMinStep = 2048, kMaxStep = 1u << 18;  // points

using RangeType = plume::RenderDescriptorRangeType;
const plume::RenderDescriptorRange kRanges[5] = {
    plume::RenderDescriptorRange(RangeType::BYTE_ADDRESS_BUFFER, 0, 1), plume::RenderDescriptorRange(RangeType::BYTE_ADDRESS_BUFFER, 1, 1),
    plume::RenderDescriptorRange(RangeType::BYTE_ADDRESS_BUFFER, 2, 1), plume::RenderDescriptorRange(RangeType::BYTE_ADDRESS_BUFFER, 3, 1),
    plume::RenderDescriptorRange(RangeType::READ_WRITE_BYTE_ADDRESS_BUFFER, 4, 1)};

}  // namespace

std::unique_ptr<GpuOcclusionTracer> GpuOcclusionTracer::Create(plume::RenderDevice* device, ShaderCode shader,
                                                               plume::RenderShaderFormat format, const GpuBackend* gpu) {
  using namespace plume;
  auto t = std::make_unique<GpuOcclusionTracer>();
  t->device_ = device;
  t->gpu_ = gpu;
  RenderDescriptorSetDesc sd(kRanges, 5);
  const RenderPushConstantRange pc(0, 0, 0, sizeof(Consts), RenderShaderStageFlag::COMPUTE);
  RenderPipelineLayoutDesc ld;
  ld.descriptorSetDescs = &sd;
  ld.descriptorSetDescsCount = 1;
  ld.pushConstantRanges = &pc;
  ld.pushConstantRangesCount = 1;
  t->layout_ = device->createPipelineLayout(ld);
  if (!t->layout_) return nullptr;
  t->shader_ = device->createShader(shader.data, shader.size, "TraceCS", format);
  t->pipe_ = device->createComputePipeline(RenderComputePipelineDesc(t->layout_.get(), t->shader_.get(), 64, 1, 1));
  if (!gpu->Valid(t->pipe_.get())) return nullptr;
  t->queue_ = device->createCommandQueue(RenderCommandListType::COMPUTE);
  if (!t->queue_) return nullptr;
  t->list_ = t->queue_->createCommandList();
  t->fence_ = device->createCommandFence();
  return t->list_ && t->fence_ ? std::move(t) : nullptr;
}

bool GpuOcclusionTracer::Trace(const OcclusionScene& scene, const std::vector<OcclusionPoint>& points, bool gentle,
                               const std::atomic<bool>& cancel, std::vector<float>& open) {
  using namespace plume;
  using Clock = std::chrono::steady_clock;
  static_assert(sizeof(OcclusionPoint) == 24);
  const std::scoped_lock lock(mutex_);  // a cancelled work may still be in its last step
  if (failed_ || cancel || scene.nodes.empty()) return false;
  const auto fail = [&] {
    failed_ = true;
    return false;
  };
  const auto submit = [&] {
    list_->end();
    if (gpu_->ListError(list_.get()) != 0) return false;
    queue_->executeCommandLists(list_.get(), fence_.get());
    queue_->waitForCommandFence(fence_.get());
    return true;
  };

  // The tree, the triangles and the directions go to the memory of the card: every ray reads them many times.
  const void* const data[3] = {scene.nodes.data(), scene.triangles.data(), scene.directions.data()};
  const uint64_t bytes[3] = {scene.nodes.size() * 4, scene.triangles.size() * 4, scene.directions.size() * 4};
  std::unique_ptr<RenderBuffer> parts[3], uploads[3];
  list_->begin();
  for (int i = 0; i < 3; ++i) {
    parts[i] = device_->createBuffer(RenderBufferDesc::DefaultBuffer(bytes[i], RenderBufferFlag::STORAGE));
    uploads[i] = device_->createBuffer(RenderBufferDesc::UploadBuffer(bytes[i]));
    void* const to = parts[i] && uploads[i] ? uploads[i]->map() : nullptr;
    if (!to) {
      list_->end();
      return fail();
    }
    std::memcpy(to, data[i], bytes[i]);
    uploads[i]->unmap();
    list_->barriers(RenderBarrierStage::COPY, RenderBufferBarrier(parts[i].get(), RenderBufferAccess::WRITE));
    list_->copyBufferRegion(parts[i]->at(0), uploads[i]->at(0), bytes[i]);
    list_->barriers(RenderBarrierStage::COMPUTE, RenderBufferBarrier(parts[i].get(), RenderBufferAccess::READ));
  }
  if (!submit()) return fail();

  const uint32_t total = uint32_t(points.size()), most = std::min(total, kMaxStep);
  const auto input = device_->createBuffer(RenderBufferDesc::UploadBuffer(uint64_t(most) * 24, RenderBufferFlag::STORAGE));
  const auto result = device_->createBuffer(
      RenderBufferDesc::DefaultBuffer(uint64_t(most) * 4, RenderBufferFlag::STORAGE | RenderBufferFlag::UNORDERED_ACCESS));
  const auto readback = device_->createBuffer(RenderBufferDesc::ReadbackBuffer(uint64_t(most) * 4));
  const auto set = device_->createDescriptorSet(RenderDescriptorSetDesc(kRanges, 5));
  if (!input || !result || !readback || !set) return fail();
  for (uint32_t i = 0; i < 3; ++i) set->setBuffer(i, parts[i].get(), bytes[i]);
  set->setBuffer(3, input.get(), uint64_t(most) * 24);
  set->setBuffer(4, result.get(), uint64_t(most) * 4);

  open.resize(total);
  uint32_t step = kFirstStep;
  for (uint32_t at = 0; at < total;) {
    if (cancel) return false;
    const uint32_t n = std::min({step, total - at, most});
    void* const to = input->map();
    if (!to) return fail();
    std::memcpy(to, &points[at], size_t(n) * 24);
    input->unmap();
    const Consts c{n, uint32_t(scene.nodes.size() / 8), scene.rays, scene.firstRays, scene.reach, scene.lift, {}};
    list_->begin();
    list_->barriers(RenderBarrierStage::COMPUTE, RenderBufferBarrier(result.get(), RenderBufferAccess::WRITE));
    list_->setComputePipelineLayout(layout_.get());
    list_->setPipeline(pipe_.get());
    list_->setComputeDescriptorSet(set.get(), 0);
    list_->setComputePushConstants(0, &c);
    list_->dispatch((n + 63) / 64, 1, 1);
    list_->barriers(RenderBarrierStage::COPY, RenderBufferBarrier(result.get(), RenderBufferAccess::READ));
    list_->barriers(RenderBarrierStage::COPY, RenderBufferBarrier(readback.get(), RenderBufferAccess::WRITE));
    list_->copyBufferRegion(readback->at(0), result->at(0), uint64_t(n) * 4);
    // Direct3D 12 puts buffers back into their common state after every submission.
    list_->barriers(RenderBarrierStage::COMPUTE, RenderBufferBarrier(result.get(), RenderBufferAccess::READ));
    const auto started = Clock::now();
    if (!submit()) return fail();
    const double ms = std::chrono::duration<double, std::milli>(Clock::now() - started).count();
    const void* const from = readback->map();
    if (!from) return fail();
    std::memcpy(&open[at], from, size_t(n) * 4);
    readback->unmap();
    for (uint32_t i = at; i < at + n; ++i)
      if (!(open[i] >= -1.0f && open[i] <= 1.0f)) return fail();  // e.g. a lost device
    at += n;
    step = std::clamp(uint32_t(double(n) * std::clamp(kStepMs / std::max(ms, 0.01), 0.25, 4.0)), kMinStep, kMaxStep);
    if (gentle) std::this_thread::sleep_for(std::chrono::duration<double, std::milli>(2.0 * ms));
  }
  return true;
}

}  // namespace r3plume
