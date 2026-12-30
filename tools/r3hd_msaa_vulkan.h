// G6-P242: the Vulkan part of the multisampled world (what and when: rex/r3hd_msaa.h). Included by
// src/graphics/vulkan/render_target_cache.cpp only, inside its namespace. A friend of the cache: it borrows the cache's
// own way of making targets, render passes and descriptors.
#pragma once

struct R3HDMsaaVulkan {
  using Cache = VulkanRenderTargetCache;
  using Target = Cache::VulkanRenderTarget;
  using Key = Cache::RenderPassKey;

  r3hd_msaa::Policy policy;
  bool making = false;                       // CreateRenderTarget: this one is 1280 x 720, not the console's memory layout
  Cache::RenderTarget* bound[1 + xenos::kMaxColorRenderTargets] = {};  // instead of the renderer's own two

  // After the renderer has bound its two targets for a draw. False: nothing changed, the frame goes on with one sample.
  bool Begin(Cache& cache, bool blend, Key key, const Cache::Framebuffer* framebuffer, Cache::RenderTarget* const* targets) {
    if (failed_ || (blend && !color_) || key.depth_and_color_used != 0b11) return false;
    Key ms_key = key;
    ms_key.msaa_samples = xenos::MsaaSamples::k4X;
    if (!color_ || ms_key != ms_key_) {
      if (color_) return false;  // another format in the same renderer: this title has none
      if (!Create(cache, key, ms_key)) {
        failed_ = true;
        Destroy(cache);
        REXGPU_WARN("R3HD msaa: no memory or no support for 4 samples, the world keeps one");
        return false;
      }
      ms_key_ = ms_key;
      REXGPU_INFO("R3HD msaa=4x world target {}x{} ready, {:.0f} MiB", framebuffer_.host_extent.width,
                  framebuffer_.host_extent.height,
                  double(framebuffer_.host_extent.width) * framebuffer_.host_extent.height * 32 / 1048576);
    }
    key_ = key; source_framebuffer_ = framebuffer;
    source_[0] = static_cast<Target*>(targets[0]); source_[1] = static_cast<Target*>(targets[1]);
    Copy(cache, blend ? blend_ : load_, source_, ms_, ms_key_, &framebuffer_, false);
    return true;
  }
  void End(Cache& cache) {
    Copy(cache, store_, ms_, source_, key_, source_framebuffer_, policy.mark() != 0);
    bound[0] = bound[1] = nullptr;
  }
  Key ms_key() const { return ms_key_; }
  const Cache::Framebuffer* framebuffer() const { return &framebuffer_; }
  bool ready() const { return color_ != nullptr; }

  void Used(Cache& cache) { last_use_ = cache.command_processor_.GetCurrentSubmission(); }
  void ReleaseWhenIdle(Cache& cache) {
    if ((!ready() && !failed_) || policy.active() || cache.command_processor_.GetCompletedSubmission() < last_use_) return;
    Release(cache);
    REXGPU_INFO("R3HD msaa=off world target released");
  }
  // Only when the GPU has finished with them.
  void Release(Cache& cache) { Destroy(cache); policy.Reset(); failed_ = false; bound[0] = bound[1] = nullptr; }

 private:
  bool Create(Cache& cache, Key key, Key ms_key) {
    Cache::RenderTargetKey rt;
    rt.pitch_tiles_at_32bpp = r3hd_msaa::Policy::kWidth * 2 / xenos::kEdramTileWidthSamples;
    rt.msaa_samples = xenos::MsaaSamples::k4X;
    making = true;
    rt.is_depth = 1; rt.resource_format = uint32_t(key.depth_format);
    depth_.reset(static_cast<Target*>(cache.CreateRenderTarget(rt)));
    rt.is_depth = 0; rt.resource_format = uint32_t(key.color_0_view_format);
    if (depth_) color_.reset(static_cast<Target*>(cache.CreateRenderTarget(rt)));
    making = false;
    if (!depth_ || !color_) return false;
    ms_[0] = depth_.get(); ms_[1] = color_.get();

    const ui::vulkan::VulkanDevice* const vulkan_device = cache.command_processor_.GetVulkanDevice();
    const ui::vulkan::VulkanDevice::Functions& dfn = vulkan_device->functions();
    const VkDevice device = vulkan_device->device();
    const VkRenderPass ms_pass = cache.GetHostRenderTargetsRenderPass(ms_key), pass = cache.GetHostRenderTargetsRenderPass(key);
    if (ms_pass == VK_NULL_HANDLE || pass == VK_NULL_HANDLE) return false;
    framebuffer_.host_extent = {cache.draw_scale().X(r3hd_msaa::Policy::kWidth), cache.draw_scale().Y(r3hd_msaa::Policy::kHeight)};
    const VkImageView views[] = {depth_->view_depth_stencil(), color_->view_depth_color()};
    VkFramebufferCreateInfo framebuffer_info = {VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO};
    framebuffer_info.renderPass = ms_pass; framebuffer_info.attachmentCount = 2; framebuffer_info.pAttachments = views;
    framebuffer_info.width = framebuffer_.host_extent.width; framebuffer_info.height = framebuffer_.host_extent.height;
    framebuffer_info.layers = 1;
    if (dfn.vkCreateFramebuffer(device, &framebuffer_info, nullptr, &framebuffer_.framebuffer) != VK_SUCCESS) return false;

    const VkDescriptorSetLayout sets[] = {cache.descriptor_set_layout_sampled_image_, cache.descriptor_set_layout_sampled_image_x2_};
    VkPipelineLayoutCreateInfo layout_info = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    layout_info.setLayoutCount = 2; layout_info.pSetLayouts = sets;
    if (dfn.vkCreatePipelineLayout(device, &layout_info, nullptr, &layout_) != VK_SUCCESS) return false;
    using r3hd_msaa::kVkBlend; using r3hd_msaa::kVkLoad; using r3hd_msaa::kVkMark; using r3hd_msaa::kVkStore; using r3hd_msaa::kVkVertex;
    const VkShaderModule vertex = ui::vulkan::util::CreateShaderModule(vulkan_device, kVkVertex, sizeof(kVkVertex));
    const VkShaderModule load = ui::vulkan::util::CreateShaderModule(vulkan_device, kVkLoad, sizeof(kVkLoad));
    const VkShaderModule store = ui::vulkan::util::CreateShaderModule(vulkan_device, kVkStore, sizeof(kVkStore));
    const VkShaderModule mark = ui::vulkan::util::CreateShaderModule(vulkan_device, kVkMark, sizeof(kVkMark));
    const VkShaderModule blend = ui::vulkan::util::CreateShaderModule(vulkan_device, kVkBlend, sizeof(kVkBlend));
    const bool made = vertex && load && store && mark && blend &&
                      Pipeline(cache, vertex, load, key, ms_pass, VK_SAMPLE_COUNT_4_BIT, Writes::kAll, load_) &&
                      Pipeline(cache, vertex, store, key, pass, VK_SAMPLE_COUNT_1_BIT, Writes::kAll, store_) &&
                      Pipeline(cache, vertex, mark, key, pass, VK_SAMPLE_COUNT_1_BIT, Writes::kStencil, mark_) &&
                      Pipeline(cache, vertex, blend, key, ms_pass, VK_SAMPLE_COUNT_4_BIT, Writes::kColor, blend_);
    for (VkShaderModule module : {vertex, load, store, mark, blend})
      if (module != VK_NULL_HANDLE) dfn.vkDestroyShaderModule(device, module, nullptr);
    return made;
  }

  enum class Writes { kAll, kColor, kStencil };
  bool Pipeline(Cache& cache, VkShaderModule vertex, VkShaderModule fragment, Key key, VkRenderPass pass,
                VkSampleCountFlagBits samples, Writes writes, VkPipeline& out) {
    const ui::vulkan::VulkanDevice* const vulkan_device = cache.command_processor_.GetVulkanDevice();
    const bool dynamic_rendering = REXCVAR_GET(vulkan_dynamic_rendering) && vulkan_device->properties().dynamicRendering;
    VkPipelineShaderStageCreateInfo stages[2] = {};
    for (uint32_t i = 0; i < 2; ++i) {
      stages[i].sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
      stages[i].stage = i ? VK_SHADER_STAGE_FRAGMENT_BIT : VK_SHADER_STAGE_VERTEX_BIT;
      stages[i].module = i ? fragment : vertex;
      stages[i].pName = "main";
    }
    VkPipelineVertexInputStateCreateInfo vertex_input = {VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo assembly = {VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
    assembly.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineViewportStateCreateInfo viewport = {VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
    viewport.viewportCount = 1; viewport.scissorCount = 1;
    VkPipelineRasterizationStateCreateInfo raster = {VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    raster.polygonMode = VK_POLYGON_MODE_FILL; raster.cullMode = VK_CULL_MODE_NONE; raster.lineWidth = 1.0f;
    VkPipelineMultisampleStateCreateInfo multisample = {VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    multisample.rasterizationSamples = samples;
    // Both copies write stencil 0, as the title's clear has done; the mark's own value is dynamic.
    VkPipelineDepthStencilStateCreateInfo depth = {VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO};
    depth.depthTestEnable = writes == Writes::kAll; depth.depthWriteEnable = writes == Writes::kAll; depth.depthCompareOp = VK_COMPARE_OP_ALWAYS;
    depth.stencilTestEnable = writes != Writes::kColor;
    depth.front.failOp = VK_STENCIL_OP_KEEP; depth.front.depthFailOp = VK_STENCIL_OP_KEEP; depth.front.passOp = VK_STENCIL_OP_REPLACE;
    depth.front.compareOp = VK_COMPARE_OP_ALWAYS; depth.front.compareMask = 0xFF; depth.front.writeMask = 0xFF;
    depth.back = depth.front;
    VkPipelineColorBlendAttachmentState attachment = {};
    attachment.colorWriteMask = writes == Writes::kStencil ? 0 : 0xF;
    VkPipelineColorBlendStateCreateInfo blend = {VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    blend.attachmentCount = 1; blend.pAttachments = &attachment;
    const VkDynamicState states[] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR, VK_DYNAMIC_STATE_STENCIL_REFERENCE};
    VkPipelineDynamicStateCreateInfo dynamic = {VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};
    dynamic.dynamicStateCount = 3; dynamic.pDynamicStates = states;
    const VkFormat color_format = cache.GetColorVulkanFormat(key.color_0_view_format), depth_format = cache.GetDepthVulkanFormat(key.depth_format);
    VkPipelineRenderingCreateInfo rendering = {VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO};
    rendering.colorAttachmentCount = 1; rendering.pColorAttachmentFormats = &color_format;
    rendering.depthAttachmentFormat = depth_format; rendering.stencilAttachmentFormat = depth_format;
    VkGraphicsPipelineCreateInfo info = {VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
    info.pNext = dynamic_rendering ? &rendering : nullptr;
    info.stageCount = 2; info.pStages = stages; info.pVertexInputState = &vertex_input; info.pInputAssemblyState = &assembly;
    info.pViewportState = &viewport; info.pRasterizationState = &raster; info.pMultisampleState = &multisample;
    info.pDepthStencilState = &depth; info.pColorBlendState = &blend; info.pDynamicState = &dynamic; info.layout = layout_;
    info.renderPass = dynamic_rendering ? VK_NULL_HANDLE : pass; info.basePipelineIndex = -1;
    return vulkan_device->functions().vkCreateGraphicsPipelines(vulkan_device->device(), VK_NULL_HANDLE, 1, &info, nullptr, &out) ==
           VK_SUCCESS;
  }

  static void Use(Cache& cache, Target& target, bool read) {
    VkPipelineStageFlags stage = VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT;
    VkAccessFlags access = VK_ACCESS_SHADER_READ_BIT;
    VkImageLayout layout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
    if (!read) target.GetDrawUsage(&stage, &access, &layout);
    cache.command_processor_.PushImageMemoryBarrier(
        target.image(),
        ui::vulkan::util::InitializeSubresourceRange(target.key().is_depth ? VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT
                                                                           : VK_IMAGE_ASPECT_COLOR_BIT),
        target.current_stage_mask() ? target.current_stage_mask() : VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, stage,
        target.current_access_mask(), access, target.current_layout(), layout);
    target.SetUsage(stage, access, layout);
  }

  void Copy(Cache& cache, VkPipeline pipeline, Target* const* from, Target* const* to, Key to_key,
            const Cache::Framebuffer* framebuffer, bool mark) {
    VulkanCommandProcessor& processor = cache.command_processor_;
    for (uint32_t i = 0; i < 2; ++i) { Use(cache, *from[i], true); Use(cache, *to[i], false); bound[i] = to[i]; }
    processor.SubmitBarriersAndEnterRenderTargetCacheRenderPass(cache.GetHostRenderTargetsRenderPass(to_key), framebuffer);
    DeferredCommandBuffer& commands = processor.deferred_command_buffer();
    const float width = float(framebuffer_.host_extent.width), height = float(framebuffer_.host_extent.height);
    processor.SetViewport({0.0f, 0.0f, width, height, 0.0f, 1.0f});
    processor.SetScissor({{0, 0}, framebuffer_.host_extent});
    processor.BindExternalGraphicsPipeline(pipeline);
    const VkDescriptorSet sets[] = {from[1]->GetDescriptorSetTransferSource(), from[0]->GetDescriptorSetTransferSource()};
    commands.CmdVkBindDescriptorSets(VK_PIPELINE_BIND_POINT_GRAPHICS, layout_, 0, 2, sets, 0, nullptr);
    commands.CmdVkSetStencilReference(VK_STENCIL_FACE_FRONT_AND_BACK, 0);
    commands.CmdVkDraw(3, 1, 0, 0);
    if (!mark) return;
    processor.BindExternalGraphicsPipeline(mark_);
    commands.CmdVkSetStencilReference(VK_STENCIL_FACE_FRONT_AND_BACK, policy.mark());
    commands.CmdVkDraw(3, 1, 0, 0);
  }

  void Destroy(Cache& cache) {
    const ui::vulkan::VulkanDevice* const vulkan_device = cache.command_processor_.GetVulkanDevice();
    const ui::vulkan::VulkanDevice::Functions& dfn = vulkan_device->functions();
    const VkDevice device = vulkan_device->device();
    for (VkPipeline* pipeline : {&load_, &store_, &mark_, &blend_}) {
      if (*pipeline != VK_NULL_HANDLE) dfn.vkDestroyPipeline(device, *pipeline, nullptr);
      *pipeline = VK_NULL_HANDLE;
    }
    if (layout_ != VK_NULL_HANDLE) dfn.vkDestroyPipelineLayout(device, layout_, nullptr);
    layout_ = VK_NULL_HANDLE;
    if (framebuffer_.framebuffer != VK_NULL_HANDLE) dfn.vkDestroyFramebuffer(device, framebuffer_.framebuffer, nullptr);
    framebuffer_ = {};
    color_.reset(); depth_.reset();
    ms_[0] = ms_[1] = nullptr;
  }

  std::unique_ptr<Target> color_, depth_;
  Target* ms_[2] = {};      // depth, colour
  Target* source_[2] = {};
  Key key_, ms_key_;
  const Cache::Framebuffer* source_framebuffer_ = nullptr;
  Cache::Framebuffer framebuffer_;
  VkPipelineLayout layout_ = VK_NULL_HANDLE;
  VkPipeline load_ = VK_NULL_HANDLE, store_ = VK_NULL_HANDLE, mark_ = VK_NULL_HANDLE, blend_ = VK_NULL_HANDLE;
  uint64_t last_use_ = 0;
  bool failed_ = false;
};
