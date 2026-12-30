"""G6-P242 (D-466): 4x multisampling of the world, the renderers' side. Replays last, after g6p221_live_settings_patch.py.

What is multisampled, when, and what the title does itself: tools/r3hd_msaa.h. Installs that header, the Direct3D 12 and
the Vulkan part (r3hd_msaa_d3d12.h, r3hd_msaa_vulkan.h) and their compiled shaders (r3hd_msaa_shaders.h, made by
g6p242_msaa_shader_build.py), and calls them from five places in each renderer:

1. before a draw: is this draw part of the world? Samples are stored into the renderer's own targets when it is not;
2. after the renderer has bound its targets: start a part, or bind the 4-sample pair instead;
3. before a copy, a cache clear and the end;
4. the pipeline gets 4 samples (Vulkan takes that from the render pass);
5. the title's alpha test becomes coverage of the samples: a constant for the shader, and the code for it.

With the option off no branch here changes a draw; the shaders carry one more test of a constant."""
from __future__ import annotations

from m16_runtime_patch import install
from m8_runtime_patch import patch_once

HEADERS = ("r3hd_msaa.h", "r3hd_msaa_shaders.h", "r3hd_msaa_d3d12.h", "r3hd_msaa_vulkan.h")
EDITS: dict[str, list[tuple[str, str]]] = {}

ALPHA_TEST = '''  // G6-P242: with four samples a cut-out edge is worth more than yes or no (rex/r3hd_msaa.h).
  const bool r3hd_alpha_coverage = R3HDMsaaWorldDraw() && (alpha_test_function == xenos::CompareFunction::kGreaterEqual ||
                                                           alpha_test_function == xenos::CompareFunction::kGreater);
  if (r3hd_alpha_coverage) alpha_test_function = xenos::CompareFunction::kAlways;
'''
DXBC_COVERAGE = '''  if (!edram_rov_used_) {
    // G6-P242 (bit 9): instead of the title's test "alpha >= reference", how far this pixel is inside the cut-out, in
    // pixels, from the alpha's change to the neighbours; a sample is covered when that is over its threshold.
    a_.OpAnd(temp_x_dest, alpha_to_mask_constant_src, dxbc::Src::LU(1 << 9));
    a_.OpIf(true, temp_x_src);
    {
      const dxbc::Src alpha(dxbc::Src::R(system_temps_color_[0], dxbc::Src::kWWWW));
      const dxbc::Src temp_y_src(dxbc::Src::R(temp, dxbc::Src::kYYYY));
      const dxbc::Dest temp_y_dest(dxbc::Dest::R(temp, 0b0010));
      a_.OpDerivRTXCoarse(temp_x_dest, alpha);
      a_.OpDerivRTYCoarse(temp_y_dest, alpha);
      a_.OpAdd(temp_x_dest, temp_x_src.Abs(), temp_y_src.Abs());
      a_.OpMax(temp_x_dest, temp_x_src, dxbc::Src::LF(1.0f / 1024.0f));
      a_.OpAdd(temp_y_dest, alpha,
               -LoadSystemConstant(SystemConstants::Index::kAlphaTestReference,
                                   offsetof(SystemConstants, alpha_test_reference), dxbc::Src::kXXXX));
      a_.OpDiv(temp_x_dest, temp_y_src, temp_x_src);
      a_.OpAdd(temp_x_dest, temp_x_src, dxbc::Src::LF(0.5f));
      a_.OpGE(dxbc::Dest::R(temp), temp_x_src, dxbc::Src::LF(0.625f, 0.125f, 0.375f, 0.875f));
      a_.OpAnd(dxbc::Dest::R(temp), dxbc::Src::R(temp), dxbc::Src::LU(1, 2, 4, 8));
      a_.OpOr(dxbc::Dest::R(temp, 0b0011), dxbc::Src::R(temp), dxbc::Src::R(temp, 0b1110));
      a_.OpOr(temp_x_dest, temp_x_src, temp_y_src);
      a_.OpDiscard(false, temp_x_src);
      a_.OpMov(dxbc::Dest::OMask(), temp_x_src);
    }
    a_.OpElse();
  }

'''
SPIRV_COVERAGE = '''        if (!edram_fragment_shader_interlock_) {
          // G6-P242 (bit 9), as in dxbc_translator_om.cpp: how far this pixel is inside the cut-out, in pixels. The dither
          // of the constant is level then, so the four thresholds below are 1/8, 3/8, 5/8 and 7/8.
          spv::Id r3hd_sharp = builder_->createBinOp(
              spv::OpINotEqual, type_bool_,
              builder_->createBinOp(spv::OpBitwiseAnd, type_uint_, alpha_to_mask, builder_->makeUintConstant(1 << 9)),
              const_uint_0_);
          id_vector_temp_.clear();
          id_vector_temp_.push_back(builder_->makeIntConstant(kSystemConstantAlphaTestReference));
          spv::Id r3hd_reference = builder_->createLoad(
              builder_->createAccessChain(spv::StorageClassUniform, uniform_system_constants_, id_vector_temp_),
              spv::NoPrecision);
          spv::Id r3hd_inside = builder_->createBinOp(
              spv::OpFAdd, type_float_,
              builder_->createBinOp(
                  spv::OpFDiv, type_float_,
                  builder_->createBinOp(spv::OpFSub, type_float_, alpha_to_coverage_alpha, r3hd_reference),
                  builder_->createBinBuiltinCall(
                      type_float_, ext_inst_glsl_std_450_, GLSLstd450NMax,
                      builder_->createUnaryOp(spv::OpFwidth, type_float_, alpha_to_coverage_alpha),
                      builder_->makeFloatConstant(1.0f / 1024.0f))),
              builder_->makeFloatConstant(0.5f));
          alpha_to_coverage_alpha = builder_->createTriOp(spv::OpSelect, type_float_, r3hd_sharp, r3hd_inside,
                                                          alpha_to_coverage_alpha);
          msaa_samples = builder_->createTriOp(
              spv::OpSelect, type_uint_, r3hd_sharp,
              builder_->makeUintConstant(uint32_t(xenos::MsaaSamples::k4X)), msaa_samples);
        }
'''


def draw_function(cache: str) -> str:
    """The same in both renderers: this draw in the policy's terms."""
    return '''static r3hd_msaa::Draw R3HDMsaaDraw(const RegisterFile& regs, reg::RB_DEPTHCONTROL depth_control, uint32_t color_mask) {
  const auto surface = regs.Get<reg::RB_SURFACE_INFO>();
  const auto stencil = regs.Get<reg::RB_STENCILREFMASK>();
  r3hd_msaa::Draw d;
  d.pitch = surface.surface_pitch;
  d.samples = 1u << uint32_t(surface.msaa_samples);
  d.color_base = regs.Get<reg::RB_COLOR_INFO>().color_base;
  d.depth_base = regs.Get<reg::RB_DEPTH_INFO>().depth_base;
  d.color = (color_mask & 0xF) != 0;
  d.other_color = (color_mask & ~0xFu) != 0;
  d.depth_test = depth_control.z_enable;
  d.depth_write = depth_control.z_enable && depth_control.z_write_enable;
  d.depth_always = depth_control.zfunc == xenos::CompareFunction::kAlways;
  d.stencil = r3hd_msaa::StencilUse(depth_control.stencil_enable, depth_control.backface_enable,
                                    uint32_t(depth_control.stencilfunc), uint32_t(depth_control.stencilfail),
                                    uint32_t(depth_control.stencilzpass), uint32_t(depth_control.stencilzfail),
                                    stencil.stencilwritemask);
  d.mark = uint8_t(stencil.stencilref);
  return d;
}

''' + f"bool {cache}::Update("


RT = "src/graphics/d3d12/render_target_cache.cpp"
PIPE = "src/graphics/d3d12/pipeline_cache.cpp"
VK_RT = "src/graphics/vulkan/render_target_cache.cpp"
VK_CP = "src/graphics/vulkan/command_processor.cpp"
VK_H = "include/rex/graphics/vulkan/render_target_cache.h"

f = EDITS.setdefault(RT, [])
f.append(('#include <rex/ui/d3d12/d3d12_util.h>\n', '#include <rex/ui/d3d12/d3d12_util.h>\n#include <rex/r3hd_msaa_d3d12.h>  // G6-P242\n'))
f.append(("bool D3D12RenderTargetCache::Initialize() {\n", '''// G6-P242: the world with four samples (rex/r3hd_msaa.h). The object belongs to the renderer and is emptied in Shutdown.
static r3hd_msaa::D3D12Pass g_r3hd_msaa;

bool D3D12RenderTargetCache::Initialize() {
'''))
f.append(('''bool D3D12RenderTargetCache::Update(bool is_rasterization_done,
                                    reg::RB_DEPTHCONTROL normalized_depth_control,
                                    uint32_t normalized_color_mask, const Shader& vertex_shader) {
''', '''bool R3HDMsaaWorldDraw() { return g_r3hd_msaa.policy.active(); }  // pipeline_cache.cpp: this draw's pipeline has 4 samples
''' + draw_function("D3D12RenderTargetCache") + '''bool is_rasterization_done,
                                    reg::RB_DEPTHCONTROL normalized_depth_control,
                                    uint32_t normalized_color_mask, const Shader& vertex_shader) {
  // G6-P242: when the world is finished, its samples go into the targets below before anything reads those.
  auto msaa_step = r3hd_msaa::Policy::Step::kNone;
  if (GetPath() == Path::kHostRenderTargets) {
    const bool msaa_was_active = g_r3hd_msaa.policy.active(), msaa_on = r3hd_msaa::Enabled();
    msaa_step = g_r3hd_msaa.policy.OnDraw(
        R3HDMsaaDraw(register_file(), normalized_depth_control, normalized_color_mask), msaa_on);
    if (msaa_was_active && msaa_step == r3hd_msaa::Policy::Step::kNone) {
      if (!g_r3hd_msaa.End(command_processor_)) return false;
      InvalidateCommandListRenderTargets();
    }
    if (!msaa_on) g_r3hd_msaa.ReleaseWhenIdle(command_processor_);
  }
'''))
f.append(('''                                       depth_and_color_render_targets, last_update_transfers());
      SetCommandListRenderTargets(depth_and_color_render_targets);
    } break;
''', '''                                       depth_and_color_render_targets, last_update_transfers());
      if (msaa_step == r3hd_msaa::Policy::Step::kWorld || msaa_step == r3hd_msaa::Policy::Step::kBlend) {  // G6-P242
        SetCommandListRenderTargets(depth_and_color_render_targets);  // puts both into their drawing states
        const auto target = [&](RenderTarget* rt) {
          auto& d3d12_rt = *static_cast<D3D12RenderTarget*>(rt);
          const RenderTargetKey key = d3d12_rt.key();
          return key.is_depth
                     ? r3hd_msaa::D3D12Pass::Target{d3d12_rt.resource(), D3D12_RESOURCE_STATE_DEPTH_WRITE,
                                                    d3d12_rt.descriptor_draw().GetHandle(),
                                                    GetDepthDSVDXGIFormat(key.GetDepthFormat()),
                                                    GetDepthSRVDepthDXGIFormat(key.GetDepthFormat()),
                                                    GetDepthSRVStencilDXGIFormat(key.GetDepthFormat())}
                     : r3hd_msaa::D3D12Pass::Target{d3d12_rt.resource(), D3D12_RESOURCE_STATE_RENDER_TARGET,
                                                    d3d12_rt.descriptor_draw().GetHandle(),
                                                    GetColorDrawDXGIFormat(key.GetColorFormat()),
                                                    GetColorDrawDXGIFormat(key.GetColorFormat())};
        };
        if (!depth_and_color_render_targets[0] || !depth_and_color_render_targets[1] ||
            !g_r3hd_msaa.Begin(command_processor_, msaa_step == r3hd_msaa::Policy::Step::kBlend,
                               target(depth_and_color_render_targets[1]),
                               target(depth_and_color_render_targets[0]),
                               uint32_t(draw_scale().X(r3hd_msaa::Policy::kWidth)),
                               uint32_t(draw_scale().Y(r3hd_msaa::Policy::kHeight)))) {
          g_r3hd_msaa.policy.Reset();
          msaa_step = r3hd_msaa::Policy::Step::kNone;
        }
        InvalidateCommandListRenderTargets();
      }
      if (msaa_step != r3hd_msaa::Policy::Step::kNone) {
        if (!are_current_command_list_render_targets_valid_) {
          const D3D12_CPU_DESCRIPTOR_HANDLE color = g_r3hd_msaa.color_view(), depth = g_r3hd_msaa.depth_view();
          command_processor_.GetDeferredCommandList().D3DOMSetRenderTargets(1, &color, FALSE, &depth);
          are_current_command_list_render_targets_valid_ = true;
        }
        g_r3hd_msaa.Used(command_processor_);
        break;
      }
      SetCommandListRenderTargets(depth_and_color_render_targets);
    } break;
'''))
f.append(('''  written_address_out = 0;
  written_length_out = 0;

  bool draw_resolution_scaled = IsDrawResolutionScaled();
''', '''  written_address_out = 0;
  written_length_out = 0;
  if (g_r3hd_msaa.policy.active()) {  // G6-P242: the copy reads the targets below
    if (!g_r3hd_msaa.End(command_processor_)) return false;
    InvalidateCommandListRenderTargets();
  }
  g_r3hd_msaa.policy.OnCopy();

  bool draw_resolution_scaled = IsDrawResolutionScaled();
'''))
f.append(('''void D3D12RenderTargetCache::Shutdown(bool from_destructor) {
''', '''void D3D12RenderTargetCache::Shutdown(bool from_destructor) {
  g_r3hd_msaa.Shutdown();  // G6-P242
'''))
p = EDITS.setdefault(PIPE, [])
p.append(("  description_out.host_msaa_samples = host_msaa_samples;\n",
       "  if (R3HDMsaaWorldDraw()) host_msaa_samples = xenos::MsaaSamples::k4X;  // G6-P242: render_target_cache.cpp\n"
       "  description_out.host_msaa_samples = host_msaa_samples;\n"))
p.append(("namespace rex::graphics::d3d12 {\n", "namespace rex::graphics::d3d12 {\n\nbool R3HDMsaaWorldDraw();  // G6-P242: render_target_cache.cpp\n"))
# Cut-out surfaces (leaves, grass, fences): the title's alpha test becomes coverage of the four samples.
c = EDITS.setdefault("src/graphics/d3d12/command_processor.cpp", [])
c.append(("  flags |= uint32_t(alpha_test_function) << DxbcShaderTranslator::kSysFlag_AlphaPassIfLess_Shift;\n", ALPHA_TEST +
       "  flags |= uint32_t(alpha_test_function) << DxbcShaderTranslator::kSysFlag_AlphaPassIfLess_Shift;\n"))
c.append(("      rb_colorcontrol.alpha_to_mask_enable ? (rb_colorcontrol.value >> 24) | (1 << 8) : 0;\n",
       "      r3hd_alpha_coverage ? 1 << 9 :  // G6-P242\n"
       "      rb_colorcontrol.alpha_to_mask_enable ? (rb_colorcontrol.value >> 24) | (1 << 8) : 0;\n"))
c.append(("namespace rex::graphics::d3d12 {\n", "namespace rex::graphics::d3d12 {\n\nbool R3HDMsaaWorldDraw();  // G6-P242: render_target_cache.cpp\n"))
t = EDITS.setdefault("src/graphics/pipeline/shader/dxbc_translator_om.cpp", [])
t.append(('''  // Get the dithering threshold offset index for the pixel, Y - low bit of
  // offset index, X - high bit, and extract the offset and convert it to
''', DXBC_COVERAGE + '''  // Get the dithering threshold offset index for the pixel, Y - low bit of
  // offset index, X - high bit, and extract the offset and convert it to
'''))
t.append(('''    a_.OpDiscard(false, coverage_src);
    a_.OpMov(dxbc::Dest::OMask(), coverage_src);
  }

  // Release temp.
''', '''    a_.OpDiscard(false, coverage_src);
    a_.OpMov(dxbc::Dest::OMask(), coverage_src);
    a_.OpEndIf();  // G6-P242
  }

  // Release temp.
'''))

h = EDITS.setdefault(VK_H, [])
h.append(("class VulkanRenderTargetCache final : public RenderTargetCache {\n public:\n",
       "class VulkanRenderTargetCache final : public RenderTargetCache {\n  friend struct R3HDMsaaVulkan;  // G6-P242\n public:\n"))
f = EDITS.setdefault(VK_RT, [])
f.append(("#include <rex/ui/vulkan/util.h>\n", "#include <rex/ui/vulkan/util.h>\n#include <rex/r3hd_msaa.h>  // G6-P242\n#include <rex/r3hd_msaa_shaders.h>\n"))
f.append(("VulkanRenderTargetCache::VulkanRenderTargetCache(const RegisterFile& register_file,\n", """// G6-P242: the world with four samples (rex/r3hd_msaa.h). The object belongs to the renderer and is emptied in Shutdown.
#include <rex/r3hd_msaa_vulkan.h>
static R3HDMsaaVulkan g_r3hd_msaa;
bool R3HDMsaaWorldDraw() { return g_r3hd_msaa.policy.active(); }  // command_processor.cpp

VulkanRenderTargetCache::VulkanRenderTargetCache(const RegisterFile& register_file,
"""))
f.append(("""void VulkanRenderTargetCache::Shutdown(bool from_destructor) {
""", """void VulkanRenderTargetCache::Shutdown(bool from_destructor) {
  g_r3hd_msaa.Release(*this);  // G6-P242
"""))
f.append(("""void VulkanRenderTargetCache::ClearCache() {
""", """void VulkanRenderTargetCache::ClearCache() {
  g_r3hd_msaa.Release(*this);  // G6-P242
"""))
f.append(("""  written_address_out = 0;
  written_length_out = 0;

  bool draw_resolution_scaled = IsDrawResolutionScaled();
""", """  written_address_out = 0;
  written_length_out = 0;
  if (g_r3hd_msaa.policy.active()) g_r3hd_msaa.End(*this);  // G6-P242: the copy reads the targets below
  g_r3hd_msaa.policy.OnCopy();

  bool draw_resolution_scaled = IsDrawResolutionScaled();
"""))
f.append(("bool VulkanRenderTargetCache::Update(", draw_function("VulkanRenderTargetCache")))
f.append(("""                                     uint32_t normalized_color_mask, const Shader& vertex_shader) {
  if (!RenderTargetCache::Update(""", """                                     uint32_t normalized_color_mask, const Shader& vertex_shader) {
  // G6-P242: when the world is finished, its samples go into the targets below before anything reads those.
  auto msaa_step = r3hd_msaa::Policy::Step::kNone;
  if (GetPath() == Path::kHostRenderTargets) {
    const bool msaa_was_active = g_r3hd_msaa.policy.active(), msaa_on = r3hd_msaa::Enabled();
    msaa_step = g_r3hd_msaa.policy.OnDraw(
        R3HDMsaaDraw(register_file(), normalized_depth_control, normalized_color_mask), msaa_on);
    if (msaa_was_active && msaa_step == r3hd_msaa::Policy::Step::kNone) g_r3hd_msaa.End(*this);
    if (!msaa_on) g_r3hd_msaa.ReleaseWhenIdle(*this);
  }
  if (!RenderTargetCache::Update("""))
f.append(("""        vulkan_rt.SetUsage(rt_dst_stage_mask, rt_dst_access_mask, rt_new_layout);
      }
    } break;

    case Path::kPixelShaderInterlock: {
""", """        vulkan_rt.SetUsage(rt_dst_stage_mask, rt_dst_access_mask, rt_new_layout);
      }
      // G6-P242
      if ((msaa_step == r3hd_msaa::Policy::Step::kWorld || msaa_step == r3hd_msaa::Policy::Step::kBlend) &&
          !g_r3hd_msaa.Begin(*this, msaa_step == r3hd_msaa::Policy::Step::kBlend, render_pass_key, framebuffer, depth_and_color_render_targets)) {
        g_r3hd_msaa.policy.Reset();
        msaa_step = r3hd_msaa::Policy::Step::kNone;
      }
      if (msaa_step != r3hd_msaa::Policy::Step::kNone) {
        last_update_render_pass_key_ = g_r3hd_msaa.ms_key();
        last_update_render_pass_ = GetHostRenderTargetsRenderPass(last_update_render_pass_key_);
        last_update_framebuffer_ = g_r3hd_msaa.framebuffer();
        g_r3hd_msaa.Used(*this);
      }
    } break;

    case Path::kPixelShaderInterlock: {
"""))
f.append(("""  RenderTarget* const* rts = last_update_accumulated_render_targets();

  std::memset(depth_attachment,""", """  RenderTarget* const* rts = last_update_accumulated_render_targets();
  if (g_r3hd_msaa.bound[0]) {  // G6-P242: the multisampled pair, or one of the copies around it
    rts = g_r3hd_msaa.bound;
    key.depth_and_color_used = 0b11;
  }

  std::memset(depth_attachment,"""))
f.append(("""  image_create_info.extent.height =
      draw_scale().Y(GetRenderTargetHeight(key.pitch_tiles_at_32bpp, key.msaa_samples));
""", """  image_create_info.extent.height =
      draw_scale().Y(g_r3hd_msaa.making ? r3hd_msaa::Policy::kHeight  // G6-P242
                                        : GetRenderTargetHeight(key.pitch_tiles_at_32bpp, key.msaa_samples));
"""))
c = EDITS.setdefault(VK_CP, [])
flag = "  flags |= uint32_t(alpha_test_function) << SpirvShaderTranslator::kSysFlag_AlphaPassIfLess_Shift;\n"
c.append((flag, ALPHA_TEST + flag))
c.append(("      rb_colorcontrol.alpha_to_mask_enable ? (rb_colorcontrol.value >> 24) | (UINT32_C(1) << 8) : 0;\n",
       "      r3hd_alpha_coverage ? (UINT32_C(1) << 9) | 0xAA :  // G6-P242: 0xAA is a level dither\n"
       "      rb_colorcontrol.alpha_to_mask_enable ? (rb_colorcontrol.value >> 24) | (UINT32_C(1) << 8) : 0;\n"))
c.append(("namespace rex::graphics::vulkan {\n", "namespace rex::graphics::vulkan {\n\nbool R3HDMsaaWorldDraw();  // G6-P242: render_target_cache.cpp\n"))
s = EDITS.setdefault("src/graphics/pipeline/shader/spirv_translator_rb.cpp", [])
s.append(("        auto alpha_to_coverage_apply_sample = [&](", SPIRV_COVERAGE + "        auto alpha_to_coverage_apply_sample = [&]("))


def main() -> int:
    for name in HEADERS:
        install(name)
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
