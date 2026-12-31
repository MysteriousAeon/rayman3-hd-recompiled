// G6-P363: two proofs with the Vulkan validation layer, on the processor (lavapipe), without a window or a game.
//
//   present MODE       the final pass of the native renderer with two frames in work. MODE:
//                        frame   the code of renderer.cpp (cut out of it by the regression): a set for every pass
//                        shared  the way of pull request 34 before the correction: one set, written again in each frame
//                      Built with R3_PRESENT_TABLE_IN_SET=0, both modes are the root descriptor of all other systems.
//   barrier SRC_ACCESS a compute shader writes a buffer, a second one reads it; SRC_ACCESS is the access mask of the
//                      first (the SDK's GetUsageMasks), for the synchronization validation.
//
// The layer writes its messages to the output; tools/g6p363_ps4_integration_regression.py reads them.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <memory>
#include <string>
#include <vector>

#include "plume_render_interface.h"
#include "plume_vulkan.h"

namespace plume {
extern std::unique_ptr<RenderInterface> CreateVulkanInterface();
}
using namespace plume;

namespace {

std::string g_shaders;

std::vector<char> Spirv(const char* name) {
  std::ifstream f(g_shaders + "/" + name, std::ios::binary);
  std::vector<char> d((std::istreambuf_iterator<char>(f)), {});
  if (d.empty()) std::printf("NO SHADER %s\n", name), std::exit(2);
  return d;
}

constexpr uint32_t kSize = 64;

struct Present {
  RenderDevice* device = nullptr;
  std::unique_ptr<RenderSampler> sceneLinear;
  const RenderSampler* sceneSampler = nullptr;
  std::unique_ptr<RenderCommandList> list;
  struct Frame {
    std::unique_ptr<RenderCommandList> list;
    std::unique_ptr<RenderCommandFence> fence;
    std::unique_ptr<RenderBuffer> lutBuf, readback;
    std::unique_ptr<RenderTexture> target;
    std::unique_ptr<RenderFramebuffer> fb;
    std::vector<std::unique_ptr<RenderDescriptorSet>> frameSets;
    bool busy = false;
    int value = 0;
  } frames[2];
#include "present_ranges.inc"  // kSceneRanges and sceneRanges of renderer.cpp

  RenderDescriptorSet* OwnSet(Frame& f, const RenderTexture* from, RenderDescriptorSet* set) {
    auto& frameSets = f.frameSets;
    auto& lutBuf = f.lutBuf;
    (void)frameSets, (void)lutBuf;
#include "present_set.inc"  // the beginning of PresentPass
    return set;
  }

  int Run(RenderDevice* d, bool shared) {
    device = d;
    auto queue = device->createCommandQueue(RenderCommandListType::DIRECT);
    RenderSamplerDesc lin;
    sceneLinear = device->createSampler(lin);
    sceneSampler = sceneLinear.get();
    auto scene = device->createTexture(RenderTextureDesc::ColorTarget(kSize, kSize, RenderFormat::R8G8B8A8_UNORM));
    const RenderTexture* color = scene.get();
    RenderFramebufferDesc fd;
    fd.colorAttachments = &color;
    fd.colorAttachmentsCount = 1;
    auto sceneFb = device->createFramebuffer(fd);
    RenderDescriptorSetDesc presentSet(sceneRanges, kSceneRanges);
    RenderPipelineLayoutDesc ld;
    ld.descriptorSetDescs = &presentSet;
    ld.descriptorSetDescsCount = 1;
#if !R3_PRESENT_TABLE_IN_SET
    RenderRootDescriptorDesc lutRoot(0, 1, RenderRootDescriptorType::CONSTANT_BUFFER);
    ld.rootDescriptorDescs = &lutRoot;
    ld.rootDescriptorDescsCount = 1;
#endif
    auto layout = device->createPipelineLayout(ld);
    const auto vsCode = Spirv("present_vs.spv"), psCode = Spirv("present_ps.spv");
    auto vs = device->createShader(vsCode.data(), vsCode.size(), "VSMain", RenderShaderFormat::SPIRV);
    auto ps = device->createShader(psCode.data(), psCode.size(), "PSMain", RenderShaderFormat::SPIRV);
    RenderGraphicsPipelineDesc pd;
    pd.pipelineLayout = layout.get();
    pd.vertexShader = vs.get();
    pd.pixelShader = ps.get();
    pd.renderTargetFormat[0] = RenderFormat::R8G8B8A8_UNORM;
    pd.renderTargetBlend[0] = RenderBlendDesc::Copy();
    pd.renderTargetCount = 1;
    pd.primitiveTopology = RenderPrimitiveTopology::TRIANGLE_LIST;
    pd.cullMode = RenderCullMode::NONE;
    auto pipe = device->createGraphicsPipeline(pd);
    auto sceneSet = device->createDescriptorSet(RenderDescriptorSetDesc(sceneRanges, kSceneRanges));
    sceneSet->setTexture(0, scene.get(), RenderTextureLayout::SHADER_READ);
    for (Frame& f : frames) {
      f.list = queue->createCommandList();
      f.fence = device->createCommandFence();
      f.lutBuf = device->createBuffer(RenderBufferDesc::UploadBuffer(256 * 16 + 256, RenderBufferFlag::CONSTANT));
      f.readback = device->createBuffer(RenderBufferDesc::ReadbackBuffer(kSize * kSize * 4));
      f.target = device->createTexture(RenderTextureDesc::ColorTarget(kSize, kSize, RenderFormat::R8G8B8A8_UNORM));
      const RenderTexture* t = f.target.get();
      fd.colorAttachments = &t;
      f.fb = device->createFramebuffer(fd);
    }
    int wrong = 0, seen = 0;
    auto finish = [&](Frame& f) {
      if (!f.busy) return;
      queue->waitForCommandFence(f.fence.get());
      f.busy = false;
      const auto* p = static_cast<const uint8_t*>(f.readback->map());
      const int got = p[(kSize / 2 * kSize + kSize / 2) * 4];
      f.readback->unmap();
      ++seen;
      if (std::abs(got - f.value) > 1) ++wrong, std::printf("PICTURE wrong: %d instead of %d\n", got, f.value);
    };
    for (int i = 0; i < 12; ++i) {
      Frame& f = frames[i & 1];
      finish(f);  // only this one: the other is still in work
      f.frameSets.clear();
      f.value = 15 + i * 20;
      auto* lut = static_cast<float*>(f.lutBuf->map());
      std::fill(lut, lut + 1024, float(f.value) / 255.0f);
      std::memset(lut + 1024, 0, 16 * 4);
      lut[1024] = 1.0f;
      lut[1028] = lut[1029] = 1.0f;
      lut[1034] = lut[1035] = float(kSize);
      f.lutBuf->unmap();
      RenderCommandList* l = f.list.get();
      l->begin();
      const RenderViewport view(0.0f, 0.0f, float(kSize), float(kSize));
      if (!i) {
        l->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::COLOR_WRITE));
        l->setFramebuffer(sceneFb.get());
        l->clearColor(0, RenderColor(0.5f, 0.5f, 0.5f, 1.0f));
        l->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(scene.get(), RenderTextureLayout::SHADER_READ));
      }
      l->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(f.target.get(), RenderTextureLayout::COLOR_WRITE));
      l->setFramebuffer(f.fb.get());
      l->setViewports(view);
      l->setScissors(RenderRect(0, 0, kSize, kSize));
      l->setPipeline(pipe.get());
      l->setGraphicsPipelineLayout(layout.get());
      RenderDescriptorSet* set = sceneSet.get();
#if R3_PRESENT_TABLE_IN_SET
      if (shared) set->setBuffer(1, f.lutBuf.get());
      else set = OwnSet(f, scene.get(), set);
#else
      (void)shared;
      set = OwnSet(f, scene.get(), set);
#endif
      l->setGraphicsDescriptorSet(set, 0);
#if !R3_PRESENT_TABLE_IN_SET
      l->setGraphicsRootDescriptor(RenderBufferReference(f.lutBuf.get()), 0);
#endif
      l->drawInstanced(3, 1, 0, 0);
      l->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(f.target.get(), RenderTextureLayout::COPY_SOURCE));
      l->copyTextureRegion(RenderTextureCopyLocation::PlacedFootprint(f.readback.get(), RenderFormat::R8G8B8A8_UNORM, kSize, kSize, 1, kSize),
                           RenderTextureCopyLocation::Subresource(f.target.get()));
      l->end();
      queue->executeCommandLists(l, f.fence.get());
      f.busy = true;
    }
    for (Frame& f : frames) finish(f);
    std::printf("PRESENT pictures=%d wrong=%d\n", seen, wrong);
    return 0;
  }
};

int Barrier(RenderDevice* rd, VkAccessFlags srcAccess) {
  auto* d = static_cast<VulkanDevice*>(rd);
  auto queue = rd->createCommandQueue(RenderCommandListType::DIRECT);
  RenderDescriptorRange range(RenderDescriptorRangeType::READ_WRITE_BYTE_ADDRESS_BUFFER, 0, 1);
  RenderDescriptorRange ranges[2] = {range, {RenderDescriptorRangeType::READ_WRITE_BYTE_ADDRESS_BUFFER, 1, 1}};
  RenderDescriptorSetDesc sd(ranges, 2);
  RenderPipelineLayoutDesc ld;
  ld.descriptorSetDescs = &sd;
  ld.descriptorSetDescsCount = 1;
  auto layout = rd->createPipelineLayout(ld);
  const auto a = Spirv("write_cs.spv"), b = Spirv("read_cs.spv");
  auto writeCs = rd->createShader(a.data(), a.size(), "WriteCS", RenderShaderFormat::SPIRV);
  auto readCs = rd->createShader(b.data(), b.size(), "ReadCS", RenderShaderFormat::SPIRV);
  RenderComputePipelineDesc pd;
  pd.pipelineLayout = layout.get();
  pd.threadGroupSizeX = 64;
  pd.threadGroupSizeY = pd.threadGroupSizeZ = 1;
  pd.computeShader = writeCs.get();
  auto writePipe = rd->createComputePipeline(pd);
  pd.computeShader = readCs.get();
  auto readPipe = rd->createComputePipeline(pd);
  auto memory = rd->createBuffer(RenderBufferDesc::DefaultBuffer(4096, RenderBufferFlag::UNORDERED_ACCESS | RenderBufferFlag::STORAGE));
  auto result = rd->createBuffer(RenderBufferDesc::DefaultBuffer(4096, RenderBufferFlag::UNORDERED_ACCESS | RenderBufferFlag::STORAGE));
  auto set = rd->createDescriptorSet(sd);
  set->setBuffer(0, memory.get());
  set->setBuffer(1, result.get());
  auto list = queue->createCommandList();
  auto fence = rd->createCommandFence();
  list->begin();
  list->setComputePipelineLayout(layout.get());
  list->setPipeline(writePipe.get());
  list->setComputeDescriptorSet(set.get(), 0);
  list->dispatch(1, 1, 1);
  VkBufferMemoryBarrier m{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
  m.srcAccessMask = srcAccess;
  m.dstAccessMask = VK_ACCESS_INDEX_READ_BIT | VK_ACCESS_SHADER_READ_BIT;
  m.srcQueueFamilyIndex = m.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
  m.buffer = static_cast<VulkanBuffer*>(memory.get())->vk;
  m.size = VK_WHOLE_SIZE;
  if (srcAccess != ~0u)  // the control: no barrier at all, which the layer must report
  vkCmdPipelineBarrier(static_cast<VulkanCommandList*>(list.get())->vk, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                       VK_PIPELINE_STAGE_VERTEX_INPUT_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 1, &m, 0, nullptr);
  list->setPipeline(readPipe.get());
  list->setComputeDescriptorSet(set.get(), 0);
  list->dispatch(1, 1, 1);
  list->end();
  queue->executeCommandLists(list.get(), fence.get());
  queue->waitForCommandFence(fence.get());
  (void)d;
  std::printf("BARRIER src=0x%X\n", srcAccess);
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc < 4) return 2;
  g_shaders = argv[1];
  const std::string what = argv[2], mode = argv[3];
  auto api = CreateVulkanInterface();
  auto device = api ? api->createDevice() : nullptr;
  if (!device) return std::printf("NO DEVICE\n"), 2;
  std::printf("DEVICE %s\n", device->getDescription().name.c_str());
  int rc = what == "present" ? Present().Run(device.get(), mode == "shared") : Barrier(device.get(), std::strtoul(mode.c_str(), nullptr, 0));
  device.reset();
  api.reset();
  std::printf("DONE\n");
  return rc;
}
