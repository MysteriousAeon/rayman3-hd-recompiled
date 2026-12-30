"""G6-P208: Native 3:2 (1.5x, 1920x1080) draw resolution scale for the Vulkan backend.

Replays after g6p206_vulkan_modern_patch.py at the same pinned ReXGlue SDK.
Nothing changes unless R3HD_RENDER_SCALE_3_2=1 is set and the Vulkan device
supports scaled resolve memory (buffer >= 1,152 MiB). Inactive, every edited
expression reduces to the SDK's exact integer scale (den == 1), leaving 1x/2x/3x
and D3D12 completely unchanged.

Steps:
  1. Ensure the three Vulkan 3:2 SPIR-V compute shaders via
     tools/g6p208_vulkan_scale32_shaders.py (checked against
     tools/g6p208_vulkan_scale32_manifest.py, installed into
     src/graphics/shaders/vulkan_spirv/).
  2. Patch SpirvShaderTranslator, VulkanPipelineCache, VulkanCommandProcessor,
     VulkanRenderTargetCache, and VulkanTextureCache to use g6p89::Scale
     (matching D3D12 G6-P89/G6-P92 fail-closed invariants).
"""
from __future__ import annotations

import pathlib
import sys

from m8_runtime_patch import patch_once
from m16_runtime_patch import install
import g6p208_vulkan_scale32_shaders as vk_shaders

TAG = 'G6-P208'

EDITS: dict[str, list[tuple[str, str]]] = {
    'include/rex/graphics/pipeline/shader/spirv_translator.h': [
        (
            '#include <rex/graphics/pipeline/shader/spirv_builder.h>\n'
            '#include <rex/graphics/pipeline/shader/translator.h>\n',
            '#include <rex/g6p89_scale32.h>  // G6-P208\n'
            '#include <rex/graphics/pipeline/shader/spirv_builder.h>\n'
            '#include <rex/graphics/pipeline/shader/translator.h>\n',
        ),
        (
            '  bool edram_fragment_shader_interlock_;\n'
            '  uint32_t draw_resolution_scale_x_;\n'
            '  uint32_t draw_resolution_scale_y_;\n',
            '  bool edram_fragment_shader_interlock_;\n'
            '  uint32_t draw_resolution_scale_x_;\n'
            '  uint32_t draw_resolution_scale_y_;\n'
            '  // G6-P208: denominator of the draw resolution scale (2 while 3:2 is active, else 1).\n'
            '  uint32_t draw_resolution_scale_den_ = g6p89::Active() ? g6p89::kDen : 1;\n'
            '  float DrawScaleXF() const { return float(draw_resolution_scale_x_) / float(draw_resolution_scale_den_); }\n'
            '  float DrawScaleYF() const { return float(draw_resolution_scale_y_) / float(draw_resolution_scale_den_); }\n'
            '  float DrawScaleInvXF() const { return float(draw_resolution_scale_den_) / float(draw_resolution_scale_x_); }\n'
            '  float DrawScaleInvYF() const { return float(draw_resolution_scale_den_) / float(draw_resolution_scale_y_); }\n',
        ),
    ],
    'src/graphics/pipeline/shader/spirv_translator.cpp': [
        (
            '    if (draw_resolution_scale_x_ > 1) {\n'
            '      param_gen_x = builder_->createNoContractionBinOp(\n'
            '          spv::OpFMul, type_float_, param_gen_x,\n'
            '          builder_->makeFloatConstant(1.0f / float(draw_resolution_scale_x_)));\n'
            '    }\n',
            '    if (draw_resolution_scale_x_ != draw_resolution_scale_den_) {\n'
            '      param_gen_x = builder_->createNoContractionBinOp(\n'
            '          spv::OpFMul, type_float_, param_gen_x,\n'
            '          builder_->makeFloatConstant(DrawScaleInvXF()));\n'
            '    }\n',
        ),
        (
            '    if (draw_resolution_scale_y_ > 1) {\n'
            '      param_gen_y = builder_->createNoContractionBinOp(\n'
            '          spv::OpFMul, type_float_, param_gen_y,\n'
            '          builder_->makeFloatConstant(1.0f / float(draw_resolution_scale_y_)));\n'
            '    }\n',
            '    if (draw_resolution_scale_y_ != draw_resolution_scale_den_) {\n'
            '      param_gen_y = builder_->createNoContractionBinOp(\n'
            '          spv::OpFMul, type_float_, param_gen_y,\n'
            '          builder_->makeFloatConstant(DrawScaleInvYF()));\n'
            '    }\n',
        ),
    ],
    'src/graphics/pipeline/shader/spirv_translator_fetch.cpp': [
        (
            '      if (revert_resolution_scale_axes & 0b001) {\n'
            '        const_texture_resolution_scale[0] =\n'
            '            builder_->makeFloatConstant(float(draw_resolution_scale_x_));\n'
            '        const_texture_resolution_scale_reciprocal[0] =\n'
            '            builder_->makeFloatConstant(1.0f / float(draw_resolution_scale_x_));\n'
            '      }\n'
            '      if (revert_resolution_scale_axes & 0b010) {\n'
            '        const_texture_resolution_scale[1] =\n'
            '            builder_->makeFloatConstant(float(draw_resolution_scale_y_));\n'
            '        const_texture_resolution_scale_reciprocal[1] =\n'
            '            builder_->makeFloatConstant(1.0f / float(draw_resolution_scale_y_));\n'
            '      }\n',
            '      if (revert_resolution_scale_axes & 0b001) {\n'
            '        const_texture_resolution_scale[0] =\n'
            '            builder_->makeFloatConstant(DrawScaleXF());\n'
            '        const_texture_resolution_scale_reciprocal[0] =\n'
            '            builder_->makeFloatConstant(DrawScaleInvXF());\n'
            '      }\n'
            '      if (revert_resolution_scale_axes & 0b010) {\n'
            '        const_texture_resolution_scale[1] =\n'
            '            builder_->makeFloatConstant(DrawScaleYF());\n'
            '        const_texture_resolution_scale_reciprocal[1] =\n'
            '            builder_->makeFloatConstant(DrawScaleInvYF());\n'
            '      }\n',
        ),
    ],
    'src/graphics/vulkan/pipeline_cache.cpp': [
        (
            '      render_target_cache_.msaa_2x_no_attachments_supported(), edram_fragment_shader_interlock,\n'
            '      render_target_cache_.draw_resolution_scale_x(),\n'
            '      render_target_cache_.draw_resolution_scale_y());\n',
            '      render_target_cache_.msaa_2x_no_attachments_supported(), edram_fragment_shader_interlock,\n'
            '      render_target_cache_.draw_scale().x,\n'
            '      render_target_cache_.draw_scale().y);\n',
        ),
    ],
    'src/graphics/vulkan/command_processor.cpp': [
        (
            '    uint32_t draw_resolution_scale_x =\n'
            '        texture_cache_ ? texture_cache_->draw_resolution_scale_x() : 1;\n'
            '    uint32_t draw_resolution_scale_y =\n'
            '        texture_cache_ ? texture_cache_->draw_resolution_scale_y() : 1;\n'
            '    if (draw_resolution_scale_x > 1 || draw_resolution_scale_y > 1) {\n'
            "      title << ' ' << draw_resolution_scale_x << 'x' << draw_resolution_scale_y;\n"
            '    }\n',
            '    g6p89::Scale g6p89_title_scale = texture_cache_ ? texture_cache_->draw_scale() : g6p89::Scale{};\n'
            '    if (g6p89_title_scale.Rational()) {\n'
            "      title << ' ' << g6p89_title_scale.x << '/' << g6p89_title_scale.den;\n"
            '    } else if (g6p89_title_scale.Scaled()) {\n'
            "      title << ' ' << g6p89_title_scale.x << 'x' << g6p89_title_scale.y;\n"
            '    }\n',
        ),
        (
            '  if (draw_resolution_scale_x > 1 || draw_resolution_scale_y > 1) {\n'
            '    REXGPU_WARN(\n'
            '        "Vulkan draw resolution scaling is experimental and may not affect all "\n'
            '        "titles correctly");\n'
            '  }\n',
            '  // G6-P208: native 3:2 (1.5x) draw resolution scale on Vulkan requires explicit opt-in.\n'
            '  if (const uint32_t num = g6p89::RequestedNum()) {  // G6-P304: 3 (3:2) or 1 (1:2)\n'
            '    g6p89::Activate("vulkan", num);\n'
            '    draw_resolution_scale_x = num;\n'
            '    draw_resolution_scale_y = num;\n'
            '    draw_resolution_scale_not_clamped = true;\n'
            '  }\n'
            '  REXGPU_INFO("M15 draw_scale x={} y={} as_requested={}", draw_resolution_scale_x,\n'
            '              draw_resolution_scale_y, draw_resolution_scale_not_clamped ? "true" : "false");\n'
            '  if (draw_resolution_scale_x > 1 || draw_resolution_scale_y > 1) {\n'
            '    REXGPU_WARN(\n'
            '        "Vulkan draw resolution scaling is experimental and may not affect all "\n'
            '        "titles correctly");\n'
            '  }\n',
        ),
        (
            '  if (texture_cache_->IsDrawResolutionScaled()) {\n'
            '    static bool draw_scale_cache_mismatch_logged = false;\n'
            '    uint32_t texture_scale_x = texture_cache_->draw_resolution_scale_x();\n'
            '    uint32_t texture_scale_y = texture_cache_->draw_resolution_scale_y();\n'
            '    uint32_t rt_scale_x =\n'
            '        render_target_cache_ ? render_target_cache_->draw_resolution_scale_x() : texture_scale_x;\n'
            '    uint32_t rt_scale_y =\n'
            '        render_target_cache_ ? render_target_cache_->draw_resolution_scale_y() : texture_scale_y;\n'
            '    if (!draw_scale_cache_mismatch_logged &&\n'
            '        (texture_scale_x != rt_scale_x || texture_scale_y != rt_scale_y)) {\n',
            '  g6p89::NoteSwap(frontbuffer_width_scaled, frontbuffer_height_scaled);  // G6-P208\n'
            '  if (texture_cache_->IsDrawResolutionScaled()) {\n'
            '    static bool draw_scale_cache_mismatch_logged = false;\n'
            '    const g6p89::Scale& texture_scale = texture_cache_->draw_scale();\n'
            '    const g6p89::Scale& rt_scale =\n'
            '        render_target_cache_ ? render_target_cache_->draw_scale() : texture_scale;\n'
            '    uint32_t texture_scale_x = texture_scale.x;\n'
            '    uint32_t texture_scale_y = texture_scale.y;\n'
            '    uint32_t rt_scale_x = rt_scale.x;\n'
            '    uint32_t rt_scale_y = rt_scale.y;\n'
            '    if (!draw_scale_cache_mismatch_logged &&\n'
            '        (texture_scale_x != rt_scale_x || texture_scale_y != rt_scale_y ||\n'
            '         texture_scale.den != rt_scale.den)) {\n',
        ),
        (
            '  bool memexport_used_pixel = pixel_shader && (pixel_shader->memexport_eM_written() != 0);\n'
            '  if (memexport_used_pixel) {\n',
            '  bool memexport_used_pixel = pixel_shader && (pixel_shader->memexport_eM_written() != 0);\n'
            '  if ((memexport_used_vertex || memexport_used_pixel) && g6p89::Active()) {\n'
            '    g6p89::Refuse(g6p89::kMemExport, uint32_t(memexport_used_vertex), uint32_t(memexport_used_pixel));\n'
            '  }\n'
            '  if (memexport_used_pixel) {\n',
        ),
        (
            '  bool host_render_targets_used =\n'
            '      render_target_cache_->GetPath() == RenderTargetCache::Path::kHostRenderTargets;\n'
            '  uint32_t draw_resolution_scale_x = texture_cache_->draw_resolution_scale_x();\n'
            '  uint32_t draw_resolution_scale_y = texture_cache_->draw_resolution_scale_y();\n'
            '\n'
            '  // Get dynamic rasterizer state.\n'
            '  draw_util::ViewportInfo viewport_info;\n',
            '  bool host_render_targets_used =\n'
            '      render_target_cache_->GetPath() == RenderTargetCache::Path::kHostRenderTargets;\n'
            '  const g6p89::Scale& draw_scale = texture_cache_->draw_scale();\n'
            '  g6p89::NoteDraw();\n'
            '\n'
            '  // Get dynamic rasterizer state.\n'
            '  draw_util::ViewportInfo viewport_info;\n',
        ),
        (
            '  draw_util::GetHostViewportInfo(\n'
            '      regs, draw_resolution_scale_x, draw_resolution_scale_y, false,\n',
            '  draw_util::GetHostViewportInfo(\n'
            '      regs, draw_scale, false,\n',
        ),
        (
            'uint64_t VulkanCommandProcessor::NormalizeOcclusionSamples(uint64_t samples) const {\n'
            '  if (samples == 0 || !texture_cache_) {\n'
            '    return samples;\n'
            '  }\n'
            '  uint64_t scale_x = texture_cache_->draw_resolution_scale_x();\n'
            '  uint64_t scale_y = texture_cache_->draw_resolution_scale_y();\n',
            'uint64_t VulkanCommandProcessor::NormalizeOcclusionSamples(uint64_t samples) const {\n'
            '  if (samples == 0 || !texture_cache_) {\n'
            '    return samples;\n'
            '  }\n'
            '  const g6p89::Scale& g6p89_scale = texture_cache_->draw_scale();\n'
            '  if (g6p89_scale.Rational()) {\n'
            '    uint64_t g6p89_num = uint64_t(g6p89_scale.x) * g6p89_scale.y;\n'
            '    uint64_t g6p89_den2 = uint64_t(g6p89_scale.den) * g6p89_scale.den;\n'
            '    return (samples * g6p89_den2 + (g6p89_num >> 1)) / g6p89_num;\n'
            '  }\n'
            '  uint64_t scale_x = texture_cache_->draw_resolution_scale_x();\n'
            '  uint64_t scale_y = texture_cache_->draw_resolution_scale_y();\n',
        ),
        (
            '  const RegisterFile& regs = *register_file_;\n'
            '  uint32_t draw_resolution_scale_x = texture_cache_ ? texture_cache_->draw_resolution_scale_x() : 1;\n'
            '  uint32_t draw_resolution_scale_y = texture_cache_ ? texture_cache_->draw_resolution_scale_y() : 1;\n',
            '  const RegisterFile& regs = *register_file_;\n'
            '  g6p89::Scale draw_scale = texture_cache_ ? texture_cache_->draw_scale() : g6p89::Scale{};\n',
        ),
        (
            '  // Scissor.\n'
            '  draw_util::Scissor scissor;\n'
            '  draw_util::GetScissor(regs, scissor);\n'
            '  scissor.offset[0] *= draw_resolution_scale_x;\n'
            '  scissor.offset[1] *= draw_resolution_scale_y;\n'
            '  scissor.extent[0] *= draw_resolution_scale_x;\n'
            '  scissor.extent[1] *= draw_resolution_scale_y;\n',
            '  // Scissor.\n'
            '  draw_util::Scissor scissor;\n'
            '  draw_util::GetScissor(regs, scissor);\n'
            '  if (draw_scale.Rational() &&\n'
            '      ((scissor.offset[0] | scissor.offset[1] | scissor.extent[0] | scissor.extent[1]) & 1)) {\n'
            '    g6p89::Refuse(g6p89::kScissor, (uint64_t(scissor.offset[0]) << 32) | scissor.offset[1],\n'
            '                  (uint64_t(scissor.extent[0]) << 32) | scissor.extent[1]);\n'
            '  }\n'
            '  scissor.offset[0] = draw_scale.X(scissor.offset[0]);\n'
            '  scissor.offset[1] = draw_scale.Y(scissor.offset[1]);\n'
            '  scissor.extent[0] = draw_scale.X(scissor.extent[0]);\n'
            '  scissor.extent[1] = draw_scale.Y(scissor.extent[1]);\n',
        ),
        (
            '    depth_bias_slope_factor *= xenos::kPolygonOffsetScaleSubpixelUnit *\n'
            '                               float(std::max(draw_resolution_scale_x, draw_resolution_scale_y));\n',
            '    depth_bias_slope_factor *= xenos::kPolygonOffsetScaleSubpixelUnit * draw_scale.MaxF();\n',
        ),
        (
            '  bool edram_fragment_shader_interlock =\n'
            '      render_target_cache_->GetPath() == RenderTargetCache::Path::kPixelShaderInterlock;\n'
            '  uint32_t draw_resolution_scale_x = texture_cache_->draw_resolution_scale_x();\n'
            '  uint32_t draw_resolution_scale_y = texture_cache_->draw_resolution_scale_y();\n',
            '  bool edram_fragment_shader_interlock =\n'
            '      render_target_cache_->GetPath() == RenderTargetCache::Path::kPixelShaderInterlock;\n'
            '  const g6p89::Scale& g6p89_scale = texture_cache_->draw_scale();\n',
        ),
        (
            '    float point_screen_diameter_to_ndc_radius_x =\n'
            '        (/* 0.5f * 2.0f * */ float(draw_resolution_scale_x)) /\n'
            '        std::max(viewport_info.xy_extent[0], uint32_t(1));\n'
            '    float point_screen_diameter_to_ndc_radius_y =\n'
            '        (/* 0.5f * 2.0f * */ float(draw_resolution_scale_y)) /\n'
            '        std::max(viewport_info.xy_extent[1], uint32_t(1));\n',
            '    float point_screen_diameter_to_ndc_radius_x =\n'
            '        (/* 0.5f * 2.0f * */ g6p89_scale.Xf()) /\n'
            '        std::max(viewport_info.xy_extent[0], uint32_t(1));\n'
            '    float point_screen_diameter_to_ndc_radius_y =\n'
            '        (/* 0.5f * 2.0f * */ g6p89_scale.Yf()) /\n'
            '        std::max(viewport_info.xy_extent[1], uint32_t(1));\n',
        ),
        (
            '  uint32_t edram_tile_dwords_scaled = xenos::kEdramTileWidthSamples *\n'
            '                                      xenos::kEdramTileHeightSamples *\n'
            '                                      (draw_resolution_scale_x * draw_resolution_scale_y);\n',
            '  uint32_t edram_tile_dwords_scaled = uint32_t(g6p89_scale.AreaBytes(\n'
            '      xenos::kEdramTileWidthSamples * xenos::kEdramTileHeightSamples));\n',
        ),
        (
            '    float poly_offset_scale_factor = xenos::kPolygonOffsetScaleSubpixelUnit *\n'
            '                                     std::max(draw_resolution_scale_x, draw_resolution_scale_y);\n',
            '    float poly_offset_scale_factor = xenos::kPolygonOffsetScaleSubpixelUnit * g6p89_scale.MaxF();\n',
        ),
    ],
    'src/graphics/vulkan/render_target_cache.cpp': [
        (
            '#include "../shaders/vulkan_spirv/resolve_fast_32bpp_1x2xmsaa_cs.h"\n'
            '#include "../shaders/vulkan_spirv/resolve_fast_32bpp_1x2xmsaa_scaled_cs.h"\n',
            '#include "../shaders/vulkan_spirv/resolve_fast_32bpp_1x2xmsaa_cs.h"\n'
            '#include "../shaders/vulkan_spirv/resolve_fast_32bpp_1x2xmsaa_scaled_cs.h"\n'
            '#include "../shaders/vulkan_spirv/resolve_fast_32bpp_1x2xmsaa_scaled32_cs.h"  // G6-P208\n'
            '#include "../shaders/vulkan_spirv/resolve_fast_32bpp_1x2xmsaa_scaled12_cs.h"  // G6-P304\n'
            '#include "../shaders/vulkan_spirv/host_depth_store_1xmsaa_scaled12_cs.h"  // G6-P304\n'
            '#include "../shaders/vulkan_spirv/host_depth_store_2xmsaa_scaled12_cs.h"  // G6-P304\n'
            '#include "../shaders/vulkan_spirv/host_depth_store_4xmsaa_scaled12_cs.h"  // G6-P304\n'
            '#include "../shaders/vulkan_spirv/host_depth_store_1xmsaa_scaled32_cs.h"  // G6-P215\n'
            '#include "../shaders/vulkan_spirv/host_depth_store_2xmsaa_scaled32_cs.h"  // G6-P215\n'
            '#include "../shaders/vulkan_spirv/host_depth_store_4xmsaa_scaled32_cs.h"  // G6-P215\n',
        ),
        (
            '  if (path_ == Path::kPixelShaderInterlock) {\n'
            '    // Interlocking between fragments with common sample coverage is enough, but\n',
            '  if (draw_scale().Rational()) {\n'
            '    // G6-P208: 3:2 uses host render targets only (no FSI output-merger variant).\n'
            '    path_ = Path::kHostRenderTargets;\n'
            '  }\n'
            '  if (path_ == Path::kPixelShaderInterlock) {\n'
            '    // Interlocking between fragments with common sample coverage is enough, but\n',
        ),
        (
            '  depth_unorm24_vulkan_format_supported_ = (depth_unorm24_properties.optimalTilingFeatures &\n'
            '                                            kUsedDepthFormatFeatures) == kUsedDepthFormatFeatures;\n',
            '  depth_unorm24_vulkan_format_supported_ = (depth_unorm24_properties.optimalTilingFeatures &\n'
            '                                            kUsedDepthFormatFeatures) == kUsedDepthFormatFeatures;\n'
            '  if (std::getenv("R3HD_NONINTRUSIVE") && std::getenv("R3HD_TEST_VK_NO_D24S8") &&\n'
            '      std::strcmp(std::getenv("R3HD_TEST_VK_NO_D24S8"), "1") == 0) {\n'
            '    // G6-P215: hidden-test-only capability override to exercise !D24_UNORM_S8_UINT (RADV) path.\n'
            '    depth_unorm24_vulkan_format_supported_ = false;\n'
            '    REXGPU_INFO("G6P215 test_override vk_no_d24s8=1 depth_unorm24=false");\n'
            '  }\n',
        ),
        (
            '    const std::pair<const uint32_t*, size_t> host_depth_store_shaders[] = {\n'
            '        {shaders::host_depth_store_1xmsaa_cs, sizeof(shaders::host_depth_store_1xmsaa_cs)},\n'
            '        {shaders::host_depth_store_2xmsaa_cs, sizeof(shaders::host_depth_store_2xmsaa_cs)},\n'
            '        {shaders::host_depth_store_4xmsaa_cs, sizeof(shaders::host_depth_store_4xmsaa_cs)},\n'
            '    };\n',
            '    const std::pair<const uint32_t*, size_t> host_depth_store_shaders[] = {\n'
            '        draw_scale().x == 1 && draw_scale().Rational()\n'
            '            ? std::make_pair(shaders::host_depth_store_1xmsaa_scaled12_cs,\n'
            '                             sizeof(shaders::host_depth_store_1xmsaa_scaled12_cs))\n'
            '        : draw_scale().Rational()\n'
            '            ? std::make_pair(shaders::host_depth_store_1xmsaa_scaled32_cs,\n'
            '                             sizeof(shaders::host_depth_store_1xmsaa_scaled32_cs))\n'
            '            : std::make_pair(shaders::host_depth_store_1xmsaa_cs,\n'
            '                             sizeof(shaders::host_depth_store_1xmsaa_cs)),\n'
            '        draw_scale().x == 1 && draw_scale().Rational()\n'
            '            ? std::make_pair(shaders::host_depth_store_2xmsaa_scaled12_cs,\n'
            '                             sizeof(shaders::host_depth_store_2xmsaa_scaled12_cs))\n'
            '        : draw_scale().Rational()\n'
            '            ? std::make_pair(shaders::host_depth_store_2xmsaa_scaled32_cs,\n'
            '                             sizeof(shaders::host_depth_store_2xmsaa_scaled32_cs))\n'
            '            : std::make_pair(shaders::host_depth_store_2xmsaa_cs,\n'
            '                             sizeof(shaders::host_depth_store_2xmsaa_cs)),\n'
            '        draw_scale().x == 1 && draw_scale().Rational()\n'
            '            ? std::make_pair(shaders::host_depth_store_4xmsaa_scaled12_cs,\n'
            '                             sizeof(shaders::host_depth_store_4xmsaa_scaled12_cs))\n'
            '        : draw_scale().Rational()\n'
            '            ? std::make_pair(shaders::host_depth_store_4xmsaa_scaled32_cs,\n'
            '                             sizeof(shaders::host_depth_store_4xmsaa_scaled32_cs))\n'
            '            : std::make_pair(shaders::host_depth_store_4xmsaa_cs,\n'
            '                             sizeof(shaders::host_depth_store_4xmsaa_cs)),\n'
            '    };\n',
        ),
        (
            '        // Render target constant.\n'
            '        HostDepthStoreRenderTargetConstant host_depth_store_render_target_constant =\n'
            '            GetHostDepthStoreRenderTargetConstant(dest_rt_key.pitch_tiles_at_32bpp,\n'
            '                                                  msaa_2x_attachments_supported_);\n',
            '        // Render target constant.\n'
            '        HostDepthStoreRenderTargetConstant host_depth_store_render_target_constant;\n'
            '        if (draw_scale().Rational()) {\n'
            '          // G6-P215: 3:2 Vulkan host_depth_store shaders hardcode 120x24 tiles; sentinel 0 scale.\n'
            '          host_depth_store_render_target_constant.pitch_tiles = dest_rt_key.pitch_tiles_at_32bpp;\n'
            '          host_depth_store_render_target_constant.resolution_scale_x = 0;\n'
            '          host_depth_store_render_target_constant.resolution_scale_y = 0;\n'
            '          host_depth_store_render_target_constant.msaa_2x_supported =\n'
            '              uint32_t(msaa_2x_attachments_supported_);\n'
            '        } else {\n'
            '          host_depth_store_render_target_constant =\n'
            '              GetHostDepthStoreRenderTargetConstant(dest_rt_key.pitch_tiles_at_32bpp,\n'
            '                                                    msaa_2x_attachments_supported_);\n'
            '        }\n',
        ),
        (
            '        uint32_t group_count_x, group_count_y;\n'
            '        GetHostDepthStoreRectangleInfo(transfer_rectangles[j], dest_rt_key.msaa_samples,\n'
            '                                       host_depth_store_rectangle_constant, group_count_x,\n'
            '                                       group_count_y);\n',
            '        uint32_t group_count_x, group_count_y;\n'
            '        if (draw_scale().Rational()) {\n'
            '          // G6-P215: 3:2 host_depth_store (16x4 workgroup = 64x4 host samples; 8 guest px = 12 host px).\n'
            '          const Transfer::Rectangle& g6p215_r = transfer_rectangles[j];\n'
            '          if ((g6p215_r.x_pixels | g6p215_r.y_pixels | g6p215_r.width_pixels | g6p215_r.height_pixels) & 7 ||\n'
            '              !g6p215_r.width_pixels || !g6p215_r.height_pixels) {\n'
            '            g6p89::Refuse(g6p89::kHostDepthStore, g6p215_r.width_pixels, g6p215_r.height_pixels);\n'
            '          }\n'
            '          host_depth_store_rectangle_constant = {};\n'
            '          host_depth_store_rectangle_constant.x_pixels_div_8 = g6p215_r.x_pixels >> 3;\n'
            '          host_depth_store_rectangle_constant.y_pixels_div_8 = g6p215_r.y_pixels >> 3;\n'
            '          host_depth_store_rectangle_constant.width_pixels_div_8_minus_1 =\n'
            '              (g6p215_r.width_pixels >> 3) - 1;\n'
            '          uint32_t g6p215_w_samples = draw_scale().X(g6p215_r.width_pixels) <<\n'
            '                                      uint32_t(dest_rt_key.msaa_samples >= xenos::MsaaSamples::k4X);\n'
            '          uint32_t g6p215_h_samples = draw_scale().Y(g6p215_r.height_pixels) <<\n'
            '                                      uint32_t(dest_rt_key.msaa_samples >= xenos::MsaaSamples::k2X);\n'
            '          group_count_x = (g6p215_w_samples + 63) >> 6;\n'
            '          group_count_y = g6p215_h_samples >> 2;\n'
            '          static bool g6p215_hds_logged = false;\n'
            '          if (!g6p215_hds_logged) {\n'
            '            g6p215_hds_logged = true;\n'
            '            REXGPU_INFO("G6P215 host_depth_store_32 pitch_tiles={} msaa={} rect={}x{} groups={}x{}",\n'
            '                        uint32_t(dest_rt_key.pitch_tiles_at_32bpp), uint32_t(dest_rt_key.msaa_samples),\n'
            '                        g6p215_r.width_pixels, g6p215_r.height_pixels, group_count_x, group_count_y);\n'
            '          }\n'
            '        } else {\n'
            '          GetHostDepthStoreRectangleInfo(transfer_rectangles[j], dest_rt_key.msaa_samples,\n'
            '                                         host_depth_store_rectangle_constant, group_count_x,\n'
            '                                         group_count_y);\n'
            '        }\n',
        ),
        (
            '  if (!ui::vulkan::util::CreateDedicatedAllocationBuffer(\n'
            '          vulkan_device,\n'
            '          VkDeviceSize(xenos::kEdramSizeBytes *\n'
            '                       (draw_resolution_scale_x() * draw_resolution_scale_y())),\n',
            '  if (!ui::vulkan::util::CreateDedicatedAllocationBuffer(\n'
            '          vulkan_device,\n'
            '          VkDeviceSize(draw_scale().AreaBytes(xenos::kEdramSizeBytes)),\n',
        ),
        (
            '    VkPipeline resolve_copy_pipeline = ui::vulkan::util::CreateComputePipeline(\n'
            '        vulkan_device, resolve_copy_pipeline_layout_,\n'
            '        draw_resolution_scaled ? resolve_copy_shader_code.scaled\n'
            '                               : resolve_copy_shader_code.unscaled,\n'
            '        draw_resolution_scaled ? resolve_copy_shader_code.scaled_size_bytes\n'
            '                               : resolve_copy_shader_code.unscaled_size_bytes);\n',
            '    const uint32_t* g6p208_code = draw_resolution_scaled ? resolve_copy_shader_code.scaled\n'
            '                                                         : resolve_copy_shader_code.unscaled;\n'
            '    size_t g6p208_code_size = draw_resolution_scaled ? resolve_copy_shader_code.scaled_size_bytes\n'
            '                                                     : resolve_copy_shader_code.unscaled_size_bytes;\n'
            '    if (draw_scale().Rational()) {\n'
            '      // G6-P208: only fast 32bpp 1x/2x MSAA has a 3:2 variant; GetCopyShader refuses all others.\n'
            '      if (i != size_t(draw_util::ResolveCopyShaderIndex::kFast32bpp1x2xMSAA)) {\n'
            '        resolve_copy_pipelines_[i] = VK_NULL_HANDLE;\n'
            '        continue;\n'
            '      }\n'
            '      g6p208_code = shaders::resolve_fast_32bpp_1x2xmsaa_scaled32_cs;\n'
            '      g6p208_code_size = sizeof(shaders::resolve_fast_32bpp_1x2xmsaa_scaled32_cs);\n'
            '      if (draw_scale().x == 1) {  // G6-P304\n'
            '        g6p208_code = shaders::resolve_fast_32bpp_1x2xmsaa_scaled12_cs;\n'
            '        g6p208_code_size = sizeof(shaders::resolve_fast_32bpp_1x2xmsaa_scaled12_cs);\n'
            '      }\n'
            '    }\n'
            '    VkPipeline resolve_copy_pipeline = ui::vulkan::util::CreateComputePipeline(\n'
            '        vulkan_device, resolve_copy_pipeline_layout_, g6p208_code, g6p208_code_size);\n',
        ),
        (
            '  draw_util::ResolveInfo resolve_info;\n'
            '  if (!draw_util::GetResolveInfo(register_file(), memory, draw_resolution_scale_x(),\n'
            '                                 draw_resolution_scale_y(), IsFixedRG16TruncatedToMinus1To1(),\n'
            '                                 IsFixedRGBA16TruncatedToMinus1To1(), resolve_info)) {\n',
            '  draw_util::ResolveInfo resolve_info;\n'
            '  if (!draw_util::GetResolveInfo(register_file(), memory, draw_scale(),\n'
            '                                 IsFixedRG16TruncatedToMinus1To1(),\n'
            '                                 IsFixedRGBA16TruncatedToMinus1To1(), resolve_info)) {\n',
        ),
        (
            '    draw_util::ResolveCopyShaderIndex copy_shader =\n'
            '        resolve_info.GetCopyShader(draw_resolution_scale_x(), draw_resolution_scale_y(),\n'
            '                                   copy_shader_constants, copy_group_count_x, copy_group_count_y);\n',
            '    draw_util::ResolveCopyShaderIndex copy_shader =\n'
            '        resolve_info.GetCopyShader(draw_scale(),\n'
            '                                   copy_shader_constants, copy_group_count_x, copy_group_count_y);\n',
        ),
        (
            '      if (GetPath() == Path::kHostRenderTargets) {\n'
            '        if (REXCVAR_GET(direct_host_resolve)) {\n',
            '      if (GetPath() == Path::kHostRenderTargets) {\n'
            '        if (REXCVAR_GET(direct_host_resolve) && !draw_scale().Rational()) {\n',
        ),
        (
            '          // Invalidate textures and mark the range as scaled if needed.\n'
            '          texture_cache.MarkRangeAsResolved(resolve_info.copy_dest_extent_start,\n'
            '                                            resolve_info.copy_dest_extent_length);\n'
            '          written_address_out = resolve_info.copy_dest_extent_start;\n',
            '          // Invalidate textures and mark the range as scaled if needed.\n'
            '          texture_cache.MarkRangeAsResolved(resolve_info.copy_dest_extent_start,\n'
            '                                            resolve_info.copy_dest_extent_length);\n'
            '          if (draw_scale().Rational()) {  // G6-P208: bounded 9/4 scaled-memory evidence\n'
            '            uint64_t g6p89_first, g6p89_end;\n'
            '            g6p89::Scale::RationalRange(resolve_info.copy_dest_extent_start,\n'
            '                                        resolve_info.copy_dest_extent_length, g6p89_first, g6p89_end);\n'
            '            uint32_t g6p89_w = uint32_t(resolve_info.coordinate_info.width_div_8) * 8u;\n'
            '            uint32_t g6p89_h = resolve_info.height_div_8 * 8u;\n'
            '            g6p89::NoteResolve(resolve_info.copy_dest_base, resolve_info.copy_dest_extent_start,\n'
            '                               resolve_info.copy_dest_extent_length, g6p89_w, g6p89_h,\n'
            '                               draw_scale().X(g6p89_w), draw_scale().Y(g6p89_h), g6p89_first, g6p89_end);\n'
            '          }\n'
            '          written_address_out = resolve_info.copy_dest_extent_start;\n',
        ),
        (
            '  image_create_info.extent.width = key.GetWidth() * draw_resolution_scale_x();\n'
            '  image_create_info.extent.height =\n'
            '      GetRenderTargetHeight(key.pitch_tiles_at_32bpp, key.msaa_samples) * draw_resolution_scale_y();\n',
            '  image_create_info.extent.width = draw_scale().X(key.GetWidth());\n'
            '  image_create_info.extent.height =\n'
            '      draw_scale().Y(GetRenderTargetHeight(key.pitch_tiles_at_32bpp, key.msaa_samples));\n'
            '  g6p89::NoteRenderTarget(key.base_tiles, key.pitch_tiles_at_32bpp, uint32_t(key.msaa_samples),\n'
            '                          uint32_t(key.is_depth), uint32_t(key.resource_format), key.GetWidth(),\n'
            '                          GetRenderTargetHeight(key.pitch_tiles_at_32bpp, key.msaa_samples),\n'
            '                          image_create_info.extent.width, image_create_info.extent.height);\n',
        ),
        (
            '  host_extent.width = std::min(host_extent.width * draw_resolution_scale_x(),\n'
            '                               device_properties.maxFramebufferWidth);\n'
            '  host_extent.height = std::min(host_extent.height * draw_resolution_scale_y(),\n'
            '                                device_properties.maxFramebufferHeight);\n',
            '  host_extent.width = std::min(draw_scale().X(host_extent.width),\n'
            '                               device_properties.maxFramebufferWidth);\n'
            '  host_extent.height = std::min(draw_scale().Y(host_extent.height),\n'
            '                                device_properties.maxFramebufferHeight);\n',
        ),
        (
            '  uint32_t tile_width_samples = xenos::kEdramTileWidthSamples * draw_resolution_scale_x();\n'
            '  uint32_t tile_height_samples = xenos::kEdramTileHeightSamples * draw_resolution_scale_y();\n',
            '  uint32_t tile_width_samples = draw_scale().TileWidthSamples();\n'
            '  uint32_t tile_height_samples = draw_scale().TileHeightSamples();\n',
        ),
        (
            '  bool resolve_clear_needed = render_target_resolve_clear_values && resolve_clear_rectangle;\n'
            '  VkClearRect resolve_clear_rect;\n'
            '  if (resolve_clear_needed) {\n'
            '    // Assuming the rectangle is already clamped by the setup function from the\n'
            '    // common render target cache.\n'
            '    resolve_clear_rect.rect.offset.x =\n'
            '        int32_t(resolve_clear_rectangle->x_pixels * draw_resolution_scale_x());\n'
            '    resolve_clear_rect.rect.offset.y =\n'
            '        int32_t(resolve_clear_rectangle->y_pixels * draw_resolution_scale_y());\n'
            '    resolve_clear_rect.rect.extent.width =\n'
            '        resolve_clear_rectangle->width_pixels * draw_resolution_scale_x();\n'
            '    resolve_clear_rect.rect.extent.height =\n'
            '        resolve_clear_rectangle->height_pixels * draw_resolution_scale_y();\n',
            '  if (g6p89::Active() && render_target_transfers) {\n'
            '    uint64_t g6p89_transfers = 0;\n'
            '    for (uint32_t g6p89_i = 0; g6p89_i < render_target_count; ++g6p89_i) {\n'
            '      g6p89_transfers += render_target_transfers[g6p89_i].size();\n'
            '    }\n'
            '    g6p89::NoteTransfers(g6p89_transfers);\n'
            '  }\n'
            '  bool resolve_clear_needed = render_target_resolve_clear_values && resolve_clear_rectangle;\n'
            '  VkClearRect resolve_clear_rect;\n'
            '  if (resolve_clear_needed) {\n'
            '    // Assuming the rectangle is already clamped by the setup function from the\n'
            '    // common render target cache.\n'
            '    resolve_clear_rect.rect.offset.x =\n'
            '        int32_t(draw_scale().X(resolve_clear_rectangle->x_pixels));\n'
            '    resolve_clear_rect.rect.offset.y =\n'
            '        int32_t(draw_scale().Y(resolve_clear_rectangle->y_pixels));\n'
            '    resolve_clear_rect.rect.extent.width =\n'
            '        draw_scale().X(resolve_clear_rectangle->width_pixels);\n'
            '    resolve_clear_rect.rect.extent.height =\n'
            '        draw_scale().Y(resolve_clear_rectangle->height_pixels);\n',
        ),
        (
            '            stencil_clear_rect_write_ptr->rect.offset.x =\n'
            '                int32_t(stencil_clear_rectangle.x_pixels * draw_resolution_scale_x());\n'
            '            stencil_clear_rect_write_ptr->rect.offset.y =\n'
            '                int32_t(stencil_clear_rectangle.y_pixels * draw_resolution_scale_y());\n'
            '            stencil_clear_rect_write_ptr->rect.extent.width =\n'
            '                stencil_clear_rectangle.width_pixels * draw_resolution_scale_x();\n'
            '            stencil_clear_rect_write_ptr->rect.extent.height =\n'
            '                stencil_clear_rectangle.height_pixels * draw_resolution_scale_y();\n',
            '            stencil_clear_rect_write_ptr->rect.offset.x =\n'
            '                int32_t(draw_scale().X(stencil_clear_rectangle.x_pixels));\n'
            '            stencil_clear_rect_write_ptr->rect.offset.y =\n'
            '                int32_t(draw_scale().Y(stencil_clear_rectangle.y_pixels));\n'
            '            stencil_clear_rect_write_ptr->rect.extent.width =\n'
            '                draw_scale().X(stencil_clear_rectangle.width_pixels);\n'
            '            stencil_clear_rect_write_ptr->rect.extent.height =\n'
            '                draw_scale().Y(stencil_clear_rectangle.height_pixels);\n',
        ),
        (
            '      float pixels_to_ndc_x = (2.0f / transfer_viewport.width) * float(draw_resolution_scale_x());\n'
            '      float pixels_to_ndc_y = (2.0f / transfer_viewport.height) * float(draw_resolution_scale_y());\n',
            '      float pixels_to_ndc_x = (2.0f / transfer_viewport.width) * draw_scale().Xf();\n'
            '      float pixels_to_ndc_y = (2.0f / transfer_viewport.height) * draw_scale().Yf();\n',
        ),
        (
            '  uint32_t tile_width =\n'
            '      (xenos::kEdramTileWidthSamples >> uint32_t(format_is_64bpp)) * draw_resolution_scale_x();\n',
            '  uint32_t tile_width =\n'
            '      draw_scale().TileWidthSamples() >> uint32_t(format_is_64bpp);\n',
        ),
        (
            '  uint32_t tile_height = xenos::kEdramTileHeightSamples * draw_resolution_scale_y();\n',
            '  uint32_t tile_height = draw_scale().TileHeightSamples();\n',
        ),
        (
            '      command_buffer.CmdVkDispatch(\n'
            '          (draw_resolution_scale_x() *\n'
            '               (xenos::kEdramTileWidthSamples >> uint32_t(rt_key.Is64bpp())) *\n'
            '               dispatch.width_tiles +\n'
            '           (kDumpSamplesPerGroupX - 1)) /\n'
            '              kDumpSamplesPerGroupX,\n'
            '          (draw_resolution_scale_y() * xenos::kEdramTileHeightSamples * dispatch.height_tiles +\n'
            '           (kDumpSamplesPerGroupY - 1)) /\n'
            '              kDumpSamplesPerGroupY,\n'
            '          1);\n',
            '      command_buffer.CmdVkDispatch(\n'
            '          ((draw_scale().TileWidthSamples() >> uint32_t(rt_key.Is64bpp())) *\n'
            '               dispatch.width_tiles +\n'
            '           (kDumpSamplesPerGroupX - 1)) /\n'
            '              kDumpSamplesPerGroupX,\n'
            '          (draw_scale().TileHeightSamples() * dispatch.height_tiles +\n'
            '           (kDumpSamplesPerGroupY - 1)) /\n'
            '              kDumpSamplesPerGroupY,\n'
            '          1);\n',
        ),
    ],
    'src/graphics/vulkan/texture_cache.cpp': [
        (
            '#include "../shaders/vulkan_spirv/texture_load_32bpb_cs.h"\n'
            '#include "../shaders/vulkan_spirv/texture_load_32bpb_scaled_cs.h"\n',
            '#include "../shaders/vulkan_spirv/texture_load_32bpb_cs.h"\n'
            '#include "../shaders/vulkan_spirv/texture_load_32bpb_scaled_cs.h"\n'
            '#include "../shaders/vulkan_spirv/texture_load_32bpb_scaled32_cs.h"  // G6-P208\n'
            '#include "../shaders/vulkan_spirv/texture_load_32bpb_scaled12_cs.h"  // G6-P304\n',
        ),
        (
            '#include "../shaders/vulkan_spirv/texture_load_depth_unorm_cs.h"\n'
            '#include "../shaders/vulkan_spirv/texture_load_depth_unorm_scaled_cs.h"\n',
            '#include "../shaders/vulkan_spirv/texture_load_depth_unorm_cs.h"\n'
            '#include "../shaders/vulkan_spirv/texture_load_depth_unorm_scaled_cs.h"\n'
            '#include "../shaders/vulkan_spirv/texture_load_depth_unorm_scaled32_cs.h"  // G6-P208\n'
            '#include "../shaders/vulkan_spirv/texture_load_depth_unorm_scaled12_cs.h"  // G6-P304\n',
        ),
        (
            '  width_scaled_out = key.GetWidth() * (key.scaled_resolve ? draw_resolution_scale_x() : 1);\n'
            '  height_scaled_out = key.GetHeight() * (key.scaled_resolve ? draw_resolution_scale_y() : 1);\n',
            '  width_scaled_out = key.scaled_resolve ? draw_scale().X(key.GetWidth()) : key.GetWidth();\n'
            '  height_scaled_out = key.scaled_resolve ? draw_scale().Y(key.GetHeight()) : key.GetHeight();\n',
        ),
        (
            '  if (key.scaled_resolve) {\n'
            '    image_create_info.extent.width *= draw_resolution_scale_x();\n'
            '    image_create_info.extent.height *= draw_resolution_scale_y();\n'
            '  }\n',
            '  if (key.scaled_resolve) {\n'
            '    image_create_info.extent.width = draw_scale().X(image_create_info.extent.width);\n'
            '    image_create_info.extent.height = draw_scale().Y(image_create_info.extent.height);\n'
            '  }\n',
        ),
        (
            '  uint32_t texture_resolution_scale_x = texture_key.scaled_resolve ? draw_resolution_scale_x() : 1;\n'
            '  uint32_t texture_resolution_scale_y = texture_key.scaled_resolve ? draw_resolution_scale_y() : 1;\n',
            '  g6p89::Scale texture_scale = texture_key.scaled_resolve ? draw_scale() : g6p89::Scale{1, 1, 1};\n'
            '  uint32_t texture_resolution_scale_x =\n'
            '      texture_key.scaled_resolve && !texture_scale.Rational() ? draw_resolution_scale_x() : 1;\n'
            '  uint32_t texture_resolution_scale_y =\n'
            '      texture_key.scaled_resolve && !texture_scale.Rational() ? draw_resolution_scale_y() : 1;\n'
            '  if (texture_scale.Rational()) {\n'
            '    if (!load_base || load_mips || texture_key.mip_max_level != 0 || is_3d || array_size != 1 ||\n'
            '        level_packed == 0 || block_width != 1 || block_height != 1 || bytes_per_block != 4 ||\n'
            '        !texture_key.tiled || (width & 1) || (height & 1)) {\n'
            '      g6p89::Refuse(g6p89::kTextureLayout, (uint64_t(width) << 16) | height,\n'
            '                    (uint64_t(uint32_t(guest_format)) << 8) | texture_key.mip_max_level);\n'
            '    }\n'
            '    g6p89::NoteScaledLoad();\n'
            '  }\n',
        ),
        (
            '    level_host_layout.x_pitch_blocks =\n'
            '        rex::round_up((level_guest_x_extent_texels_unscaled * texture_resolution_scale_x +\n'
            '                       (host_block_width - 1)) /\n'
            '                          host_block_width,\n'
            '                      host_x_blocks_per_thread);\n'
            '    level_host_layout.y_pitch_blocks =\n'
            '        (level_guest_y_extent_texels_unscaled * texture_resolution_scale_y +\n'
            '         (host_block_height - 1)) /\n'
            '        host_block_height;\n',
            '    level_host_layout.x_pitch_blocks =\n'
            '        rex::round_up((texture_scale.X(level_guest_x_extent_texels_unscaled) +\n'
            '                       (host_block_width - 1)) /\n'
            '                          host_block_width,\n'
            '                      host_x_blocks_per_thread);\n'
            '    level_host_layout.y_pitch_blocks =\n'
            '        (texture_scale.Y(level_guest_y_extent_texels_unscaled) +\n'
            '         (host_block_height - 1)) /\n'
            '        host_block_height;\n',
        ),
        (
            '  load_constants.is_tiled_3d_endian_scale =\n'
            '      uint32_t(texture_key.tiled) | (uint32_t(is_3d_tiling) << 1) |\n'
            '      (uint32_t(texture_key.endianness) << 2) | (texture_resolution_scale_x << 4) |\n'
            '      (texture_resolution_scale_y << 7);\n',
            '  uint32_t g6p89_packed_scale_x = texture_scale.Rational() ? 0 : texture_scale.x;\n'
            '  uint32_t g6p89_packed_scale_y = texture_scale.Rational() ? 0 : texture_scale.y;\n'
            '  load_constants.is_tiled_3d_endian_scale =\n'
            '      uint32_t(texture_key.tiled) | (uint32_t(is_3d_tiling) << 1) |\n'
            '      (uint32_t(texture_key.endianness) << 2) | (g6p89_packed_scale_x << 4) |\n'
            '      (g6p89_packed_scale_y << 7);\n',
        ),
        (
            '    if (!is_base) {\n'
            '      load_constants.guest_offset += guest_layout.mip_offsets_bytes[level] *\n'
            '                                     (texture_resolution_scale_x * texture_resolution_scale_y);\n'
            '    }\n',
            '    if (!is_base) {\n'
            '      load_constants.guest_offset +=\n'
            '          uint32_t(texture_scale.AreaBytes(guest_layout.mip_offsets_bytes[level]));\n'
            '    }\n',
        ),
        (
            '    load_constants.size_blocks[0] =\n'
            '        (level_width + (block_width - 1)) / block_width * texture_resolution_scale_x;\n'
            '    load_constants.size_blocks[1] =\n'
            '        (level_height + (block_height - 1)) / block_height * texture_resolution_scale_y;\n',
            '    load_constants.size_blocks[0] =\n'
            '        texture_scale.X((level_width + (block_width - 1)) / block_width);\n'
            '    load_constants.size_blocks[1] =\n'
            '        texture_scale.Y((level_height + (block_height - 1)) / block_height);\n',
        ),
        (
            '    uint32_t level_array_slice_stride_bytes_scaled =\n'
            '        level_guest_layout.array_slice_stride_bytes *\n'
            '        (texture_resolution_scale_x * texture_resolution_scale_y);\n',
            '    uint32_t level_array_slice_stride_bytes_scaled =\n'
            '        array_size > 1 ? uint32_t(texture_scale.AreaBytes(level_guest_layout.array_slice_stride_bytes))\n'
            '                       : 0;\n',
        ),
        (
            '      uint32_t level_offset_host_blocks_x = texture_resolution_scale_x * level_offset_blocks_x;\n'
            '      uint32_t level_offset_host_blocks_y = texture_resolution_scale_y * level_offset_blocks_y;\n',
            '      uint32_t level_offset_host_blocks_x = texture_scale.X(level_offset_blocks_x);\n'
            '      uint32_t level_offset_host_blocks_y = texture_scale.Y(level_offset_blocks_y);\n',
        ),
        (
            '    copy_region.imageExtent.width =\n'
            '        std::max((width * texture_resolution_scale_x) >> level, UINT32_C(1));\n'
            '    copy_region.imageExtent.height =\n'
            '        std::max((height * texture_resolution_scale_y) >> level, UINT32_C(1));\n',
            '    copy_region.imageExtent.width =\n'
            '        std::max(texture_scale.X(width) >> level, UINT32_C(1));\n'
            '    copy_region.imageExtent.height =\n'
            '        std::max(texture_scale.Y(height) >> level, UINT32_C(1));\n',
        ),
        (
            '  uint64_t scale_area = uint64_t(draw_resolution_scale_x()) * uint64_t(draw_resolution_scale_y());\n'
            '  scaled_resolve_buffer_size_ = uint64_t(SharedMemory::kBufferSize) * scale_area;\n',
            '  scaled_resolve_buffer_size_ = draw_scale().AreaBytes(SharedMemory::kBufferSize);\n',
        ),
        (
            '  uint64_t scale_area = uint64_t(draw_resolution_scale_x()) * uint64_t(draw_resolution_scale_y());\n'
            '  uint64_t start_scaled = uint64_t(start_unscaled) * scale_area;\n'
            '  uint64_t length_scaled = uint64_t(length_unscaled) * scale_area;\n'
            '  uint64_t alignment = uint64_t(1) << length_scaled_alignment_log2;\n'
            '  length_scaled = rex::align(length_scaled, alignment);\n',
            '  uint64_t start_scaled, length_scaled;\n'
            '  uint64_t alignment = uint64_t(1) << length_scaled_alignment_log2;\n'
            '  if (draw_scale().Rational()) {\n'
            '    // G6-P208: start is the shader relative-addressing origin (exact 64B group boundary).\n'
            '    start_scaled = draw_scale().AddressExact(start_unscaled);\n'
            '    uint64_t g6p89_first, g6p89_end;\n'
            '    g6p89::Scale::RationalRange(start_unscaled, length_unscaled, g6p89_first, g6p89_end);\n'
            '    length_scaled = rex::align(g6p89_end - start_scaled, alignment);\n'
            '  } else {\n'
            '    uint64_t scale_area = uint64_t(draw_resolution_scale_x()) * uint64_t(draw_resolution_scale_y());\n'
            '    start_scaled = uint64_t(start_unscaled) * scale_area;\n'
            '    length_scaled = rex::align(uint64_t(length_unscaled) * scale_area, alignment);\n'
            '  }\n',
        ),
        (
            '    load_shader_code_scaled[kLoadShaderIndexDepthFloat] =\n'
            '        std::make_pair(shaders::texture_load_depth_float_scaled_cs,\n'
            '                       sizeof(shaders::texture_load_depth_float_scaled_cs));\n'
            '  }\n',
            '    load_shader_code_scaled[kLoadShaderIndexDepthFloat] =\n'
            '        std::make_pair(shaders::texture_load_depth_float_scaled_cs,\n'
            '                       sizeof(shaders::texture_load_depth_float_scaled_cs));\n'
            '  }\n'
            '  if (draw_scale().Rational()) {\n'
            '    // G6-P208: only the two load shaders observed for resolve targets have 3:2 SPIR-V variants.\n'
            '    for (auto& g6p208_code : load_shader_code_scaled) {\n'
            '      g6p208_code = std::make_pair(nullptr, size_t(0));\n'
            '    }\n'
            '    load_shader_code_scaled[kLoadShaderIndex32bpb] = std::make_pair(\n'
            '        shaders::texture_load_32bpb_scaled32_cs,\n'
            '        sizeof(shaders::texture_load_32bpb_scaled32_cs));\n'
            '    load_shader_code_scaled[kLoadShaderIndexDepthUnorm] = std::make_pair(\n'
            '        shaders::texture_load_depth_unorm_scaled32_cs,\n'
            '        sizeof(shaders::texture_load_depth_unorm_scaled32_cs));\n'
            '    if (draw_scale().x == 1) {  // G6-P304\n'
            '      load_shader_code_scaled[kLoadShaderIndex32bpb] = std::make_pair(\n'
            '          shaders::texture_load_32bpb_scaled12_cs, sizeof(shaders::texture_load_32bpb_scaled12_cs));\n'
            '      load_shader_code_scaled[kLoadShaderIndexDepthUnorm] = std::make_pair(\n'
            '          shaders::texture_load_depth_unorm_scaled12_cs, sizeof(shaders::texture_load_depth_unorm_scaled12_cs));\n'
            '    }\n'
            '  }\n',
        ),
    ],
}


def main() -> int:
    # Refresh installed g6p89_scale32.h (now accepts optional backend name).
    install('g6p89_scale32.h')
    # Ensure the three Vulkan 3:2 SPIR-V compute shaders are present and verified.
    changed = vk_shaders.ensure(
        vk_shaders.DEFAULT_SRC,
        vk_shaders.DEFAULT_SDK,
        vk_shaders.DEFAULT_GLSLANG,
    )
    if changed:
        print('installed', ', '.join(changed))
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
