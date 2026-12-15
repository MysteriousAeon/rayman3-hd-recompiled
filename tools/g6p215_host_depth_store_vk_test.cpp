// G6-P216: Deterministic headless Vulkan GPU numerical verification for all 3 G6-P215
// 3:2 (1.5x) host_depth_store compute shaders:
//   - host_depth_store_1xmsaa_scaled32_cs
//   - host_depth_store_2xmsaa_scaled32_cs (both msaa_2x_supported=1 and msaa_2x_supported=0)
//   - host_depth_store_4xmsaa_scaled32_cs
//
// Populates a real VK_FORMAT_D32_SFLOAT_S8_UINT depth attachment using a sample-rate fragment
// shader with distinct deterministic float32 depth values (including boundary values 0.0, 1.0,
// 0.5, 1/0xFFFFFF, and per-(x,y,sample) patterns), dispatches the actual compiled SPIR-V compute
// shaders into an EDRAM SSBO pre-filled with sentinel 0xDEADBEEF, reads back to CPU, and verifies
// 100% bit-exact agreement with the 120x24 3:2 tile layout read by VulkanRenderTargetCache's
// transfer fragment shader (host_depth_source_buffer), plus zero sentinel corruption.
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static void* LoadVkLib() { return reinterpret_cast<void*>(LoadLibraryA("vulkan-1.dll")); }
static void* GetVkSym(void* lib, const char* name) {
  return reinterpret_cast<void*>(GetProcAddress(reinterpret_cast<HMODULE>(lib), name));
}
#else
#include <dlfcn.h>
static void* LoadVkLib() { return dlopen("libvulkan.so.1", RTLD_NOW); }
static void* GetVkSym(void* lib, const char* name) { return dlsym(lib, name); }
#endif

#define VK_GLOBAL_FUNCS(X) \
  X(vkCreateInstance)
#define VK_INST_FUNCS(X) \
  X(vkDestroyInstance) X(vkEnumeratePhysicalDevices) X(vkGetPhysicalDeviceProperties) \
  X(vkGetPhysicalDeviceMemoryProperties) X(vkGetPhysicalDeviceQueueFamilyProperties) \
  X(vkCreateDevice) X(vkGetDeviceProcAddr)
#define VK_DEV_FUNCS(X) \
  X(vkDestroyDevice) X(vkGetDeviceQueue) X(vkQueueSubmit) X(vkQueueWaitIdle) \
  X(vkCreateCommandPool) X(vkDestroyCommandPool) X(vkAllocateCommandBuffers) \
  X(vkFreeCommandBuffers) X(vkResetCommandBuffer) X(vkBeginCommandBuffer) X(vkEndCommandBuffer) \
  X(vkCreateImage) X(vkDestroyImage) X(vkGetImageMemoryRequirements) X(vkBindImageMemory) \
  X(vkCreateImageView) X(vkDestroyImageView) X(vkAllocateMemory) X(vkFreeMemory) \
  X(vkMapMemory) X(vkUnmapMemory) X(vkCreateBuffer) X(vkDestroyBuffer) \
  X(vkGetBufferMemoryRequirements) X(vkBindBufferMemory) X(vkCreateRenderPass) \
  X(vkDestroyRenderPass) X(vkCreateFramebuffer) X(vkDestroyFramebuffer) \
  X(vkCreateShaderModule) X(vkDestroyShaderModule) X(vkCreateDescriptorSetLayout) \
  X(vkDestroyDescriptorSetLayout) X(vkCreatePipelineLayout) X(vkDestroyPipelineLayout) \
  X(vkCreateGraphicsPipelines) X(vkCreateComputePipelines) X(vkDestroyPipeline) \
  X(vkCreateDescriptorPool) X(vkDestroyDescriptorPool) X(vkAllocateDescriptorSets) \
  X(vkUpdateDescriptorSets) X(vkCmdBeginRenderPass) X(vkCmdEndRenderPass) \
  X(vkCmdBindPipeline) X(vkCmdBindDescriptorSets) X(vkCmdPushConstants) \
  X(vkCmdDraw) X(vkCmdDispatch)

static PFN_vkGetInstanceProcAddr pfn_vkGetInstanceProcAddr = nullptr;
#define DECL_FN(n) static PFN_##n n = nullptr;
VK_GLOBAL_FUNCS(DECL_FN)
VK_INST_FUNCS(DECL_FN)
VK_DEV_FUNCS(DECL_FN)
#undef DECL_FN

static void LoadGlobalVulkan() {
  void* lib = LoadVkLib();
  if (!lib) { std::fprintf(stderr, "Failed to load Vulkan loader\n"); std::exit(1); }
  pfn_vkGetInstanceProcAddr = reinterpret_cast<PFN_vkGetInstanceProcAddr>(GetVkSym(lib, "vkGetInstanceProcAddr"));
  if (!pfn_vkGetInstanceProcAddr) { std::fprintf(stderr, "Missing vkGetInstanceProcAddr\n"); std::exit(1); }
#define LOAD_G(n) n = reinterpret_cast<PFN_##n>(pfn_vkGetInstanceProcAddr(nullptr, #n));
  VK_GLOBAL_FUNCS(LOAD_G)
#undef LOAD_G
}
static void LoadInstanceVulkan(VkInstance inst) {
#define LOAD_I(n) n = reinterpret_cast<PFN_##n>(pfn_vkGetInstanceProcAddr(inst, #n));
  VK_INST_FUNCS(LOAD_I)
#undef LOAD_I
}
static void LoadDeviceVulkan(VkDevice dev) {
#define LOAD_D(n) n = reinterpret_cast<PFN_##n>(vkGetDeviceProcAddr(dev, #n));
  VK_DEV_FUNCS(LOAD_D)
#undef LOAD_D
}

#include "host_depth_store_1xmsaa_scaled32_cs.h"
#include "host_depth_store_2xmsaa_scaled32_cs.h"
#include "host_depth_store_4xmsaa_scaled32_cs.h"
#include "g6p215_test_fill_vs.h"
#include "g6p215_test_fill_fs.h"

#define VK_CHECK(expr)                                                                  \
  do {                                                                                  \
    VkResult _r = (expr);                                                               \
    if (_r != VK_SUCCESS) {                                                             \
      std::fprintf(stderr, "VK_CHECK FAIL %s -> %d (line %d)\n", #expr, int(_r), __LINE__); \
      std::exit(1);                                                                     \
    }                                                                                   \
  } while (0)

namespace {

constexpr uint32_t kSentinel = 0xDEADBEEFu;

// Deterministic depth value written by g6p215_test_fill_fs at (x, y, sample_id).
// Must match the GLSL formula in the fragment shader exactly (exact float32 arithmetic).
float ExpectedDepth(uint32_t x, uint32_t y, uint32_t sample_id) {
  if (x == 0 && y == 0 && sample_id == 0) return 0.0f;
  if (x == 1 && y == 0 && sample_id == 0) return 1.0f;
  if (x == 2 && y == 0 && sample_id == 0) return 0.5f;
  if (x == 3 && y == 0 && sample_id == 0) return 1.0f / 16777216.0f;  // exact 2^-24
  uint32_t code = ((x * 73u + y * 151u + sample_id * 19u) & 0xFFFEu) + 1u;
  return float(code) / 65536.0f;  // exact IEEE-754 dyadic float32
}

uint32_t FloatToBits(float f) {
  uint32_t u = 0;
  std::memcpy(&u, &f, sizeof(u));
  return u;
}

uint32_t FindMemoryType(const VkPhysicalDeviceMemoryProperties& props, uint32_t type_bits,
                        VkMemoryPropertyFlags req) {
  for (uint32_t i = 0; i < props.memoryTypeCount; ++i) {
    if ((type_bits & (1u << i)) && (props.memoryTypes[i].propertyFlags & req) == req) {
      return i;
    }
  }
  std::fprintf(stderr, "No matching Vulkan memory type\n");
  std::exit(1);
}

struct Rect {
  uint32_t x_guest;
  uint32_t y_guest;
  uint32_t w_guest;
  uint32_t h_guest;
  const char* label;
};

struct Context {
  VkInstance instance = VK_NULL_HANDLE;
  VkPhysicalDevice phys = VK_NULL_HANDLE;
  VkDevice device = VK_NULL_HANDLE;
  VkQueue queue = VK_NULL_HANDLE;
  uint32_t queue_family = 0;
  VkCommandPool cmd_pool = VK_NULL_HANDLE;
  VkPhysicalDeviceMemoryProperties mem_props = {};
  VkShaderModule fill_vs = VK_NULL_HANDLE;
  VkShaderModule fill_fs = VK_NULL_HANDLE;
};

VkShaderModule MakeShader(VkDevice dev, const uint32_t* code, size_t bytes) {
  VkShaderModuleCreateInfo ci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
  ci.codeSize = bytes;
  ci.pCode = code;
  VkShaderModule mod = VK_NULL_HANDLE;
  VK_CHECK(vkCreateShaderModule(dev, &ci, nullptr, &mod));
  return mod;
}

void RunVariant(const Context& ctx, const char* name, uint32_t guest_msaa_enum,
                VkSampleCountFlagBits host_samples, bool msaa_2x_supported,
                const uint32_t* spv_code, size_t spv_bytes, uint32_t pitch_tiles,
                uint32_t img_w_host, uint32_t img_h_host, const std::vector<Rect>& rects) {
  // 1. Create D32_SFLOAT_S8_UINT depth image + views (attachment view + depth-only sampled view).
  VkImageCreateInfo ici{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
  ici.imageType = VK_IMAGE_TYPE_2D;
  ici.format = VK_FORMAT_D32_SFLOAT_S8_UINT;
  ici.extent = {img_w_host, img_h_host, 1};
  ici.mipLevels = 1;
  ici.arrayLayers = 1;
  ici.samples = host_samples;
  ici.tiling = VK_IMAGE_TILING_OPTIMAL;
  ici.usage = VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
  ici.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
  ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
  VkImage img = VK_NULL_HANDLE;
  VK_CHECK(vkCreateImage(ctx.device, &ici, nullptr, &img));
  VkMemoryRequirements img_req{};
  vkGetImageMemoryRequirements(ctx.device, img, &img_req);
  VkMemoryAllocateInfo img_ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
  img_ai.allocationSize = img_req.size;
  img_ai.memoryTypeIndex = FindMemoryType(ctx.mem_props, img_req.memoryTypeBits,
                                          VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
  VkDeviceMemory img_mem = VK_NULL_HANDLE;
  VK_CHECK(vkAllocateMemory(ctx.device, &img_ai, nullptr, &img_mem));
  VK_CHECK(vkBindImageMemory(ctx.device, img, img_mem, 0));

  VkImageViewCreateInfo ivci{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
  ivci.image = img;
  ivci.viewType = VK_IMAGE_VIEW_TYPE_2D;
  ivci.format = VK_FORMAT_D32_SFLOAT_S8_UINT;
  ivci.subresourceRange = {VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT, 0, 1, 0, 1};
  VkImageView att_view = VK_NULL_HANDLE;
  VK_CHECK(vkCreateImageView(ctx.device, &ivci, nullptr, &att_view));

  ivci.subresourceRange.aspectMask = VK_IMAGE_ASPECT_DEPTH_BIT;
  VkImageView sampled_view = VK_NULL_HANDLE;
  VK_CHECK(vkCreateImageView(ctx.device, &ivci, nullptr, &sampled_view));

  // 2. RenderPass + Framebuffer + Graphics Pipeline to fill D32_SFLOAT_S8_UINT per sample.
  VkAttachmentDescription att{};
  att.format = VK_FORMAT_D32_SFLOAT_S8_UINT;
  att.samples = host_samples;
  att.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
  att.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
  att.stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE;
  att.stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
  att.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
  att.finalLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
  VkAttachmentReference dref{0, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL};
  VkSubpassDescription sp{};
  sp.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS;
  sp.pDepthStencilAttachment = &dref;
  VkRenderPassCreateInfo rpci{VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO};
  rpci.attachmentCount = 1;
  rpci.pAttachments = &att;
  rpci.subpassCount = 1;
  rpci.pSubpasses = &sp;
  VkRenderPass rp = VK_NULL_HANDLE;
  VK_CHECK(vkCreateRenderPass(ctx.device, &rpci, nullptr, &rp));

  VkFramebufferCreateInfo fbci{VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO};
  fbci.renderPass = rp;
  fbci.attachmentCount = 1;
  fbci.pAttachments = &att_view;
  fbci.width = img_w_host;
  fbci.height = img_h_host;
  fbci.layers = 1;
  VkFramebuffer fb = VK_NULL_HANDLE;
  VK_CHECK(vkCreateFramebuffer(ctx.device, &fbci, nullptr, &fb));

  VkPipelineLayoutCreateInfo gplci{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
  VkPipelineLayout gpl = VK_NULL_HANDLE;
  VK_CHECK(vkCreatePipelineLayout(ctx.device, &gplci, nullptr, &gpl));

  VkPipelineShaderStageCreateInfo stages[2]{};
  stages[0].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
  stages[0].stage = VK_SHADER_STAGE_VERTEX_BIT;
  stages[0].module = ctx.fill_vs;
  stages[0].pName = "main";
  stages[1].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
  stages[1].stage = VK_SHADER_STAGE_FRAGMENT_BIT;
  stages[1].module = ctx.fill_fs;
  stages[1].pName = "main";

  VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
  VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
  ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
  VkViewport vp{0.0f, 0.0f, float(img_w_host), float(img_h_host), 0.0f, 1.0f};
  VkRect2D sc{{0, 0}, {img_w_host, img_h_host}};
  VkPipelineViewportStateCreateInfo vps{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
  vps.viewportCount = 1;
  vps.pViewports = &vp;
  vps.scissorCount = 1;
  vps.pScissors = &sc;
  VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
  rs.polygonMode = VK_POLYGON_MODE_FILL;
  rs.cullMode = VK_CULL_MODE_NONE;
  rs.lineWidth = 1.0f;
  VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
  ms.rasterizationSamples = host_samples;
  ms.sampleShadingEnable = (host_samples != VK_SAMPLE_COUNT_1_BIT) ? VK_TRUE : VK_FALSE;
  ms.minSampleShading = 1.0f;
  VkPipelineDepthStencilStateCreateInfo ds{VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO};
  ds.depthTestEnable = VK_TRUE;
  ds.depthWriteEnable = VK_TRUE;
  ds.depthCompareOp = VK_COMPARE_OP_ALWAYS;
  VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};

  VkGraphicsPipelineCreateInfo gpci{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
  gpci.stageCount = 2;
  gpci.pStages = stages;
  gpci.pVertexInputState = &vi;
  gpci.pInputAssemblyState = &ia;
  gpci.pViewportState = &vps;
  gpci.pRasterizationState = &rs;
  gpci.pMultisampleState = &ms;
  gpci.pDepthStencilState = &ds;
  gpci.pColorBlendState = &cb;
  gpci.layout = gpl;
  gpci.renderPass = rp;
  VkPipeline gfx_pipe = VK_NULL_HANDLE;
  VK_CHECK(vkCreateGraphicsPipelines(ctx.device, VK_NULL_HANDLE, 1, &gpci, nullptr, &gfx_pipe));

  // 3. Create Compute Pipeline for host_depth_store_*_scaled32_cs.
  VkDescriptorSetLayoutBinding b0{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
  VkDescriptorSetLayoutCreateInfo dsl0ci{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
  dsl0ci.bindingCount = 1;
  dsl0ci.pBindings = &b0;
  VkDescriptorSetLayout dsl0 = VK_NULL_HANDLE;
  VK_CHECK(vkCreateDescriptorSetLayout(ctx.device, &dsl0ci, nullptr, &dsl0));

  VkDescriptorSetLayoutBinding b1{0, VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
  VkDescriptorSetLayoutCreateInfo dsl1ci{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
  dsl1ci.bindingCount = 1;
  dsl1ci.pBindings = &b1;
  VkDescriptorSetLayout dsl1 = VK_NULL_HANDLE;
  VK_CHECK(vkCreateDescriptorSetLayout(ctx.device, &dsl1ci, nullptr, &dsl1));

  VkDescriptorSetLayout dsls[2] = {dsl0, dsl1};
  VkPushConstantRange pcr{VK_SHADER_STAGE_COMPUTE_BIT, 0, 8};
  VkPipelineLayoutCreateInfo cplci{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
  cplci.setLayoutCount = 2;
  cplci.pSetLayouts = dsls;
  cplci.pushConstantRangeCount = 1;
  cplci.pPushConstantRanges = &pcr;
  VkPipelineLayout cpl = VK_NULL_HANDLE;
  VK_CHECK(vkCreatePipelineLayout(ctx.device, &cplci, nullptr, &cpl));

  VkShaderModule cs_mod = MakeShader(ctx.device, spv_code, spv_bytes);
  VkComputePipelineCreateInfo cpci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
  cpci.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
  cpci.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
  cpci.stage.module = cs_mod;
  cpci.stage.pName = "main";
  cpci.layout = cpl;
  VkPipeline cs_pipe = VK_NULL_HANDLE;
  VK_CHECK(vkCreateComputePipelines(ctx.device, VK_NULL_HANDLE, 1, &cpci, nullptr, &cs_pipe));

  // 4. Create host-visible SSBO (with generous sentinel margin).
  const uint32_t tile_w_px = 120u >> (guest_msaa_enum >= 2u ? 1u : 0u);
  const uint32_t tile_h_px = 24u >> (guest_msaa_enum >= 1u ? 1u : 0u);
  const uint32_t tile_rows = (img_h_host + tile_h_px - 1u) / tile_h_px + 2u;
  const uint32_t total_tiles = pitch_tiles * tile_rows;
  const uint32_t total_dwords = total_tiles * 120u * 24u;
  const VkDeviceSize buf_bytes = VkDeviceSize(total_dwords) * sizeof(uint32_t);

  VkBufferCreateInfo bci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
  bci.size = buf_bytes;
  bci.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
  bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
  VkBuffer buf = VK_NULL_HANDLE;
  VK_CHECK(vkCreateBuffer(ctx.device, &bci, nullptr, &buf));
  VkMemoryRequirements buf_req{};
  vkGetBufferMemoryRequirements(ctx.device, buf, &buf_req);
  VkMemoryAllocateInfo buf_ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
  buf_ai.allocationSize = buf_req.size;
  buf_ai.memoryTypeIndex = FindMemoryType(
      ctx.mem_props, buf_req.memoryTypeBits,
      VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
  VkDeviceMemory buf_mem = VK_NULL_HANDLE;
  VK_CHECK(vkAllocateMemory(ctx.device, &buf_ai, nullptr, &buf_mem));
  VK_CHECK(vkBindBufferMemory(ctx.device, buf, buf_mem, 0));

  void* mapped_ptr = nullptr;
  VK_CHECK(vkMapMemory(ctx.device, buf_mem, 0, buf_bytes, 0, &mapped_ptr));
  auto* edram_words = static_cast<uint32_t*>(mapped_ptr);

  // Descriptor pool & sets
  VkDescriptorPoolSize psizes[2] = {
      {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1},
      {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, 1},
  };
  VkDescriptorPoolCreateInfo dpci{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
  dpci.maxSets = 2;
  dpci.poolSizeCount = 2;
  dpci.pPoolSizes = psizes;
  VkDescriptorPool dpool = VK_NULL_HANDLE;
  VK_CHECK(vkCreateDescriptorPool(ctx.device, &dpci, nullptr, &dpool));
  VkDescriptorSetAllocateInfo dsai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
  dsai.descriptorPool = dpool;
  dsai.descriptorSetCount = 2;
  dsai.pSetLayouts = dsls;
  VkDescriptorSet dsets[2]{};
  VK_CHECK(vkAllocateDescriptorSets(ctx.device, &dsai, dsets));

  VkDescriptorBufferInfo dbi{buf, 0, buf_bytes};
  VkDescriptorImageInfo dii{VK_NULL_HANDLE, sampled_view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
  VkWriteDescriptorSet writes[2]{};
  writes[0].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
  writes[0].dstSet = dsets[0];
  writes[0].dstBinding = 0;
  writes[0].descriptorCount = 1;
  writes[0].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
  writes[0].pBufferInfo = &dbi;
  writes[1].sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
  writes[1].dstSet = dsets[1];
  writes[1].dstBinding = 0;
  writes[1].descriptorCount = 1;
  writes[1].descriptorType = VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
  writes[1].pImageInfo = &dii;
  vkUpdateDescriptorSets(ctx.device, 2, writes, 0, nullptr);

  // 5. Run graphics fill pass once.
  VkCommandBufferAllocateInfo cbai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
  cbai.commandPool = ctx.cmd_pool;
  cbai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
  cbai.commandBufferCount = 1;
  VkCommandBuffer cmd = VK_NULL_HANDLE;
  VK_CHECK(vkAllocateCommandBuffers(ctx.device, &cbai, &cmd));

  auto SubmitAndWait = [&]() {
    VK_CHECK(vkEndCommandBuffer(cmd));
    VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    si.commandBufferCount = 1;
    si.pCommandBuffers = &cmd;
    VK_CHECK(vkQueueSubmit(ctx.queue, 1, &si, VK_NULL_HANDLE));
    VK_CHECK(vkQueueWaitIdle(ctx.queue));
  };

  VkCommandBufferBeginInfo cbbi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
  VK_CHECK(vkBeginCommandBuffer(cmd, &cbbi));
  VkClearValue cv{};
  cv.depthStencil = {0.0f, 0};
  VkRenderPassBeginInfo rpbi{VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO};
  rpbi.renderPass = rp;
  rpbi.framebuffer = fb;
  rpbi.renderArea = {{0, 0}, {img_w_host, img_h_host}};
  rpbi.clearValueCount = 1;
  rpbi.pClearValues = &cv;
  vkCmdBeginRenderPass(cmd, &rpbi, VK_SUBPASS_CONTENTS_INLINE);
  vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, gfx_pipe);
  vkCmdDraw(cmd, 3, 1, 0, 0);
  vkCmdEndRenderPass(cmd);
  SubmitAndWait();

  // 6. Test each rectangle against CPU reference (matching VulkanRenderTargetCache::GetTransferShader).
  for (const Rect& r : rects) {
    for (uint32_t i = 0; i < total_dwords; ++i) edram_words[i] = kSentinel;

    uint32_t rect_const = (r.x_guest >> 3) | ((r.y_guest >> 3) << 10) | (((r.w_guest >> 3) - 1u) << 20);
    uint32_t rt_const = (pitch_tiles & 0x3FFu) | (uint32_t(msaa_2x_supported) << 16);
    uint32_t push[2] = {rect_const, rt_const};

    uint32_t w_host = (r.w_guest * 3u) / 2u;
    uint32_t h_host = (r.h_guest * 3u) / 2u;
    uint32_t w_samples = w_host << (guest_msaa_enum >= 2u ? 1u : 0u);
    uint32_t h_samples = h_host << (guest_msaa_enum >= 1u ? 1u : 0u);
    uint32_t gx = (w_samples + 63u) >> 6;
    uint32_t gy = h_samples >> 2;

    VK_CHECK(vkResetCommandBuffer(cmd, 0));
    VK_CHECK(vkBeginCommandBuffer(cmd, &cbbi));
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, cs_pipe);
    vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, cpl, 0, 2, dsets, 0, nullptr);
    vkCmdPushConstants(cmd, cpl, VK_SHADER_STAGE_COMPUTE_BIT, 0, 8, push);
    vkCmdDispatch(cmd, gx, gy, 1);
    SubmitAndWait();

    // Build expected buffer using the exact transfer-shader readback formula (render_target_cache.cpp:4098-4132).
    std::vector<uint32_t> expected(total_dwords, kSentinel);
    uint32_t ox_host = (r.x_guest * 3u) / 2u;
    uint32_t oy_host = (r.y_guest * 3u) / 2u;
    uint32_t num_dest_samples = 1u << guest_msaa_enum;
    uint32_t checked_samples = 0;

    for (uint32_t py = oy_host; py < oy_host + h_host; ++py) {
      for (uint32_t px = ox_host; px < ox_host + w_host; ++px) {
        uint32_t tx = px / tile_w_px;
        uint32_t tpx = px % tile_w_px;
        uint32_t ty = py / tile_h_px;
        uint32_t tpy = py % tile_h_px;
        uint32_t tile_idx = ty * pitch_tiles + tx;

        for (uint32_t s = 0; s < num_dest_samples; ++s) {
          uint32_t host_sample_id = 0;
          uint32_t tsx = tpx;
          uint32_t tsy = tpy;
          if (guest_msaa_enum == 0) {
            host_sample_id = 0;
          } else if (guest_msaa_enum == 1) {
            // dest_sample_index = s (0=top, 1=bottom); Vulkan 2x: top=1, bottom=0; 2x-as-4x: top=0, bottom=3.
            host_sample_id = msaa_2x_supported ? (s ? 0u : 1u) : (s ? 3u : 0u);
            tsy = (tpy << 1) | s;
          } else {
            // 4x MSAA: s bit 0 = horiz, bit 1 = vert (matches Vulkan standard sample locations).
            host_sample_id = s;
            tsx = (tpx << 1) | (s & 1u);
            tsy = (tpy << 1) | ((s >> 1) & 1u);
          }
          uint32_t offset = tile_idx * (120u * 24u) + tsy * 120u + tsx;
          expected[offset] = FloatToBits(ExpectedDepth(px, py, host_sample_id));
          ++checked_samples;
        }
      }
    }

    uint32_t mismatches = 0;
    uint32_t sentinel_corrupt = 0;
    for (uint32_t i = 0; i < total_dwords; ++i) {
      if (edram_words[i] != expected[i]) {
        if (expected[i] == kSentinel) {
          ++sentinel_corrupt;
        }
        if (mismatches < 8) {
          std::fprintf(stderr, "MISMATCH [%s / %s] dword=%u got=0x%08X exp=0x%08X\n",
                       name, r.label, i, edram_words[i], expected[i]);
        }
        ++mismatches;
      }
    }
    if (mismatches != 0) {
      std::fprintf(stderr, "FAIL [%s / %s]: mismatches=%u sentinel_corrupt=%u\n",
                   name, r.label, mismatches, sentinel_corrupt);
      std::exit(1);
    }
    std::printf("  PASS %-16s rect=%-12s guest=%ux%u@(%u,%u) groups=%ux%u samples=%u bit_exact=true sentinel_ok=true\n",
                name, r.label, r.w_guest, r.h_guest, r.x_guest, r.y_guest, gx, gy, checked_samples);
  }

  vkUnmapMemory(ctx.device, buf_mem);
  vkFreeCommandBuffers(ctx.device, ctx.cmd_pool, 1, &cmd);
  vkDestroyDescriptorPool(ctx.device, dpool, nullptr);
  vkDestroyBuffer(ctx.device, buf, nullptr);
  vkFreeMemory(ctx.device, buf_mem, nullptr);
  vkDestroyPipeline(ctx.device, cs_pipe, nullptr);
  vkDestroyShaderModule(ctx.device, cs_mod, nullptr);
  vkDestroyPipelineLayout(ctx.device, cpl, nullptr);
  vkDestroyDescriptorSetLayout(ctx.device, dsl1, nullptr);
  vkDestroyDescriptorSetLayout(ctx.device, dsl0, nullptr);
  vkDestroyPipeline(ctx.device, gfx_pipe, nullptr);
  vkDestroyPipelineLayout(ctx.device, gpl, nullptr);
  vkDestroyFramebuffer(ctx.device, fb, nullptr);
  vkDestroyRenderPass(ctx.device, rp, nullptr);
  vkDestroyImageView(ctx.device, sampled_view, nullptr);
  vkDestroyImageView(ctx.device, att_view, nullptr);
  vkDestroyImage(ctx.device, img, nullptr);
  vkFreeMemory(ctx.device, img_mem, nullptr);
}

void CheckD24S8Quantization() {
  // Verify float32 roundEven(host_depth32 * float(0xFFFFFF)) matches VulkanRenderTargetCache::GetTransferShader (line 4162).
  auto to_d24 = [](float d) -> uint32_t {
    return uint32_t(std::nearbyintf(d * float(0xFFFFFFu)));
  };
  if (to_d24(0.0f) != 0u || to_d24(1.0f) != 0xFFFFFFu ||
      to_d24(0.5f) != 0x800000u || to_d24(1.0f / float(0xFFFFFFu)) != 1u ||
      to_d24(0.5f / float(0xFFFFFFu)) != 0u || to_d24(1.5f / float(0xFFFFFFu)) != 2u) {
    std::fprintf(stderr, "FAIL D24S8 roundEven quantization boundary check\n");
    std::exit(1);
  }
  std::printf("  PASS d24s8_quantization boundary_values=6/6\n");
}

}  // namespace

int main() {
  LoadGlobalVulkan();
  Context ctx{};
  VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
  app.pApplicationName = "g6p215_host_depth_store_vk_test";
  app.apiVersion = VK_API_VERSION_1_0;
  VkInstanceCreateInfo ici{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
  ici.pApplicationInfo = &app;
  VK_CHECK(vkCreateInstance(&ici, nullptr, &ctx.instance));
  LoadInstanceVulkan(ctx.instance);

  uint32_t count = 0;
  VK_CHECK(vkEnumeratePhysicalDevices(ctx.instance, &count, nullptr));
  if (count == 0) {
    std::fprintf(stderr, "No Vulkan physical devices found\n");
    return 1;
  }
  std::vector<VkPhysicalDevice> devs(count);
  VK_CHECK(vkEnumeratePhysicalDevices(ctx.instance, &count, devs.data()));
  ctx.phys = devs[0];
  VkPhysicalDeviceProperties props{};
  vkGetPhysicalDeviceProperties(ctx.phys, &props);
  std::printf("Vulkan GPU: %s (API %u.%u.%u)\n", props.deviceName,
              VK_VERSION_MAJOR(props.apiVersion), VK_VERSION_MINOR(props.apiVersion),
              VK_VERSION_PATCH(props.apiVersion));
  vkGetPhysicalDeviceMemoryProperties(ctx.phys, &ctx.mem_props);

  uint32_t qcount = 0;
  vkGetPhysicalDeviceQueueFamilyProperties(ctx.phys, &qcount, nullptr);
  std::vector<VkQueueFamilyProperties> qprops(qcount);
  vkGetPhysicalDeviceQueueFamilyProperties(ctx.phys, &qcount, qprops.data());
  bool found_q = false;
  for (uint32_t i = 0; i < qcount; ++i) {
    if ((qprops[i].queueFlags & (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT)) ==
        (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT)) {
      ctx.queue_family = i;
      found_q = true;
      break;
    }
  }
  if (!found_q) {
    std::fprintf(stderr, "No graphics+compute queue family\n");
    return 1;
  }

  float prio = 1.0f;
  VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
  qci.queueFamilyIndex = ctx.queue_family;
  qci.queueCount = 1;
  qci.pQueuePriorities = &prio;
  VkPhysicalDeviceFeatures feats{};
  feats.sampleRateShading = VK_TRUE;
  VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
  dci.queueCreateInfoCount = 1;
  dci.pQueueCreateInfos = &qci;
  dci.pEnabledFeatures = &feats;
  VK_CHECK(vkCreateDevice(ctx.phys, &dci, nullptr, &ctx.device));
  LoadDeviceVulkan(ctx.device);
  vkGetDeviceQueue(ctx.device, ctx.queue_family, 0, &ctx.queue);

  VkCommandPoolCreateInfo cpci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
  cpci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
  cpci.queueFamilyIndex = ctx.queue_family;
  VK_CHECK(vkCreateCommandPool(ctx.device, &cpci, nullptr, &ctx.cmd_pool));

  ctx.fill_vs = MakeShader(ctx.device, g6p215_test_fill_vs, sizeof(g6p215_test_fill_vs));
  ctx.fill_fs = MakeShader(ctx.device, g6p215_test_fill_fs, sizeof(g6p215_test_fill_fs));

  const std::vector<Rect> rects = {
      {0, 0, 160, 32, "full_2x2"},
      {8, 8, 24, 16, "partial_mid"},
      {80, 16, 8, 8, "edge_8x8"},
      {0, 0, 160, 48, "full_2x3"},
  };

  // 1x MSAA: guest 160x48 -> host 240x72 (2 tiles wide at 120px/tile, 3 tiles tall at 24px/tile)
  RunVariant(ctx, "1xmsaa", 0, VK_SAMPLE_COUNT_1_BIT, true,
             host_depth_store_1xmsaa_scaled32_cs, sizeof(host_depth_store_1xmsaa_scaled32_cs),
             4, 240, 72, rects);
  // 2x MSAA (native 2x): guest 160x48 -> host 240x72 (2 tiles wide at 120px, 6 tiles tall at 12px)
  RunVariant(ctx, "2xmsaa_native", 1, VK_SAMPLE_COUNT_2_BIT, true,
             host_depth_store_2xmsaa_scaled32_cs, sizeof(host_depth_store_2xmsaa_scaled32_cs),
             4, 240, 72, rects);
  // 2x MSAA (emulated as 4x): msaa_2x_supported=0, host VK_SAMPLE_COUNT_4_BIT
  RunVariant(ctx, "2xmsaa_as_4x", 1, VK_SAMPLE_COUNT_4_BIT, false,
             host_depth_store_2xmsaa_scaled32_cs, sizeof(host_depth_store_2xmsaa_scaled32_cs),
             4, 240, 72, rects);
  // 4x MSAA: guest 160x48 -> host 240x72 (4 tiles wide at 60px, 6 tiles tall at 12px)
  RunVariant(ctx, "4xmsaa", 2, VK_SAMPLE_COUNT_4_BIT, true,
             host_depth_store_4xmsaa_scaled32_cs, sizeof(host_depth_store_4xmsaa_scaled32_cs),
             8, 240, 72, rects);
  // Realistic Rayman 3 HD Steam Deck case: pitch_tiles=16, 4x MSAA, 640x360 guest -> 960x540 host
  RunVariant(ctx, "4xmsaa_r3hd", 2, VK_SAMPLE_COUNT_4_BIT, true,
             host_depth_store_4xmsaa_scaled32_cs, sizeof(host_depth_store_4xmsaa_scaled32_cs),
             16, 960, 540, {{0, 0, 640, 360, "r3hd_640x360"}, {16, 24, 128, 72, "r3hd_sub"}});

  CheckD24S8Quantization();

  vkDestroyShaderModule(ctx.device, ctx.fill_fs, nullptr);
  vkDestroyShaderModule(ctx.device, ctx.fill_vs, nullptr);
  vkDestroyCommandPool(ctx.device, ctx.cmd_pool, nullptr);
  vkDestroyDevice(ctx.device, nullptr);
  vkDestroyInstance(ctx.instance, nullptr);
  std::printf("G6P215_HOST_DEPTH_STORE_VK_NUMERICAL_TEST PASS\n");
  return 0;
}
