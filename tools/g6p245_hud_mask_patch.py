"""G6-P245 (D-468): the title's HUD as a mask in the finished picture's alpha, for Frame Generation; the renderers' side.
Replays last, after g6p243_live_scale_patch.py.

How it works and what it relies on: tools/r3hd_hud_mask.h. Installs that header and the compiled Direct3D 12 shader
(r3hd_hud_mask_shaders.h, made by g6p245_hud_mask_shader_build.py) and adds to each renderer:

1. around a draw: the last smoothing pass clears the alpha it leaves behind;
2. at the swap: did this frame have that pass?
3. a second form of the gamma ramp pass, used for such a frame, which writes the mask into the output's alpha.

Nothing changes while Frame Generation is off. The generator's side is in its shaders."""
from __future__ import annotations

from m16_runtime_patch import install
from m8_runtime_patch import patch_once

HEADERS = ("r3hd_hud_mask.h", "r3hd_hud_mask_shaders.h")
EDITS: dict[str, list[tuple[str, str]]] = {}

D3D = "src/graphics/d3d12/command_processor.cpp"
VK = "src/graphics/vulkan/command_processor.cpp"
# In front of the block that r3hd_vulkan_parity_patch.py copies from the Direct3D 12 file, so the copy does not contain it.
D3D_BLOCK = "  // Lit UV scroll (E-353, D-157): optional (off unless R3HD_LIT_UV_SCROLL=applied; rex/uvs_lit_scroll.h). The\n"
VK_BLOCK = "  // LX-3 (E-374): the D3D12 IssueDraw block of the HD+ shader corrections UVS and M23, copied verbatim by\n"
DRAW = '''  r3hd_hud_mask::Frame::Draw r3hd_hud_mask_draw(r3hd_hud_mask_, register_file_->values, pixel_shader != nullptr,
                                                pixel_shader ? pixel_shader->ucode_data_hash() : 0);  // G6-P245
'''
TAKE = "  const bool r3hd_hud_mask_known = r3hd_hud_mask_.Take();  // G6-P245: once per swap\n"
SWAP = '''::IssueSwap(uint32_t frontbuffer_ptr, uint32_t frontbuffer_width,
{indent}uint32_t frontbuffer_height) {{
  SCOPE_profile_cpu_f("gpu");
'''


def swap(indent: int) -> tuple[str, str]:
    text = SWAP.format(indent=" " * indent)
    return text, text + TAKE


EDITS[D3D] = [
    ("#include <rex/r3hd_live.h>\n",
     "#include <rex/r3hd_live.h>\n#include <rex/r3hd_hud_mask.h>\n#include <rex/r3hd_hud_mask_shaders.h>\n"),
    (D3D_BLOCK, DRAW + D3D_BLOCK),
    ("  *(apply_gamma_table_fxaa_luma_pipeline_.ReleaseAndGetAddressOf()) =\n",
     """  *(r3hd_gamma_hud_mask_pipeline_.ReleaseAndGetAddressOf()) = ui::d3d12::util::CreateComputePipeline(  // G6-P245
      device, r3hd_hud_mask::kGammaTableCs, sizeof(r3hd_hud_mask::kGammaTableCs), apply_gamma_root_signature_.Get());
  if (!r3hd_gamma_hud_mask_pipeline_) REXGPU_WARN("R3HD HUD mask: no pipeline; Frame Generation works without it");
  *(apply_gamma_table_fxaa_luma_pipeline_.ReleaseAndGetAddressOf()) =
"""),
    ("  apply_gamma_table_pipeline_.Reset();\n", "  apply_gamma_table_pipeline_.Reset();\n  r3hd_gamma_hud_mask_pipeline_.Reset();\n"),
    swap(38),
    ("""  if (!swap_texture_resource) {
    // Dump texture fetch constant 0 for debugging
""", """  if (r3hd_hud_mask_known) {  // G6-P245: the title presents its picture as "no alpha", so 1 would be read
    swap_texture_srv_desc.Shader4ComponentMapping =
        (swap_texture_srv_desc.Shader4ComponentMapping & ~(7u << 9)) | (D3D12_SHADER_COMPONENT_MAPPING_FROM_MEMORY_COMPONENT_3 << 9);
  }
  if (!swap_texture_resource) {
    // Dump texture fetch constant 0 for debugging
"""),
    ("[this, &swap_texture_srv_desc, frontbuffer_format,", "[this, &swap_texture_srv_desc, r3hd_hud_mask_known, frontbuffer_format,"),
    ("""                                          : apply_gamma_table_pipeline_.Get();
        }
""", """                                          : apply_gamma_table_pipeline_.Get();
          if (r3hd_hud_mask_known && !use_fxaa && r3hd_gamma_hud_mask_pipeline_)  // G6-P245
            apply_gamma_pipeline = r3hd_gamma_hud_mask_pipeline_.Get();
        }
"""),
]
EDITS["include/rex/graphics/d3d12/command_processor.h"] = [
    ("  Microsoft::WRL::ComPtr<ID3D12PipelineState> apply_gamma_table_pipeline_;\n",
     """  Microsoft::WRL::ComPtr<ID3D12PipelineState> apply_gamma_table_pipeline_;
  Microsoft::WRL::ComPtr<ID3D12PipelineState> r3hd_gamma_hud_mask_pipeline_;  // G6-P245
  r3hd_hud_mask::Frame r3hd_hud_mask_;
"""),
    ("namespace rex::graphics::d3d12 {\n", "#include <rex/r3hd_hud_mask.h>\n\nnamespace rex::graphics::d3d12 {\n"),
]
EDITS[VK] = [
    (VK_BLOCK, DRAW + VK_BLOCK),
    ("  swap_apply_gamma_compute_256_entry_table_fxaa_luma_pipeline_ =\n",
     """  {  // G6-P245
    std::vector<uint32_t> r3hd_spirv;
    std::string r3hd_error;
    if (CompileGlslToSpirv(VK_SHADER_STAGE_COMPUTE_BIT, r3hd_hud_mask::kVkGammaTableSource, r3hd_spirv, r3hd_error)) {
      r3hd_gamma_hud_mask_pipeline_ = ui::vulkan::util::CreateComputePipeline(
          vulkan_device, swap_apply_gamma_compute_pipeline_layout_, r3hd_spirv.data(), sizeof(uint32_t) * r3hd_spirv.size());
    }
    if (r3hd_gamma_hud_mask_pipeline_ == VK_NULL_HANDLE)
      REXGPU_WARN("R3HD HUD mask: no pipeline; Frame Generation works without it {}", r3hd_error);
  }
  swap_apply_gamma_compute_256_entry_table_fxaa_luma_pipeline_ =
"""),
    ("""  ui::vulkan::util::DestroyAndNullHandle(dfn.vkDestroyPipeline, device,
                                         swap_apply_gamma_compute_256_entry_table_pipeline_);
""", """  ui::vulkan::util::DestroyAndNullHandle(dfn.vkDestroyPipeline, device,
                                         swap_apply_gamma_compute_256_entry_table_pipeline_);
  ui::vulkan::util::DestroyAndNullHandle(dfn.vkDestroyPipeline, device, r3hd_gamma_hud_mask_pipeline_);  // G6-P245
"""),
    swap(39),
    ("""              select_swap_apply_gamma_compute_pipeline(use_pwl_gamma_ramp, false);
        }
""", """              select_swap_apply_gamma_compute_pipeline(use_pwl_gamma_ramp, false);
          if (r3hd_hud_mask_known && !use_pwl_gamma_ramp && !swap_source_requires_compute_rb_swap &&  // G6-P245
              r3hd_gamma_hud_mask_pipeline_ != VK_NULL_HANDLE)
            swap_apply_gamma_compute_pipeline = r3hd_gamma_hud_mask_pipeline_;
        }
"""),
]
EDITS[VK].append((
    "      &frontbuffer_width_unscaled, &frontbuffer_height_unscaled, &swap_source_needs_rb_swap);\n",
    """      &frontbuffer_width_unscaled, &frontbuffer_height_unscaled, &swap_source_needs_rb_swap,
      r3hd_hud_mask_known && GetVulkanDevice()->properties().imageViewFormatSwizzle);  // G6-P245
"""))
EDITS[VK].append(("       swap_source_needs_rb_swap](ui::Presenter::GuestOutputRefreshContext& context) -> bool {\n",
                  "       swap_source_needs_rb_swap, r3hd_hud_mask_known](ui::Presenter::GuestOutputRefreshContext& context) -> bool {\n"))
EDITS["src/graphics/vulkan/texture_cache.cpp"] = [
    ("""                                                   bool* swap_source_needs_rb_swap_out) {
""", """                                                   bool* swap_source_needs_rb_swap_out, bool r3hd_alpha) {
"""),
    ("""  uint32_t host_swizzle = GuestToHostSwizzle(fetch.swizzle, GetHostFormatSwizzle(key));
  if (swap_source_needs_rb_swap_out) {
""", """  uint32_t host_swizzle = GuestToHostSwizzle(fetch.swizzle, GetHostFormatSwizzle(key));
  if (r3hd_alpha)  // G6-P245: the title presents its picture as "no alpha", so 1 would be read
    host_swizzle = (host_swizzle & ~(UINT32_C(7) << 9)) | (uint32_t(xenos::XE_GPU_TEXTURE_SWIZZLE_A) << 9);
  if (swap_source_needs_rb_swap_out) {
"""),
]
EDITS["include/rex/graphics/vulkan/texture_cache.h"] = [
    ("                                 bool* swap_source_needs_rb_swap_out = nullptr);\n",
     "                                 bool* swap_source_needs_rb_swap_out = nullptr, bool r3hd_alpha = false);  // G6-P245\n"),
]
EDITS["include/rex/graphics/vulkan/command_processor.h"] = [
    ("  VkPipeline swap_apply_gamma_compute_256_entry_table_pipeline_ = VK_NULL_HANDLE;\n",
     """  VkPipeline swap_apply_gamma_compute_256_entry_table_pipeline_ = VK_NULL_HANDLE;
  VkPipeline r3hd_gamma_hud_mask_pipeline_ = VK_NULL_HANDLE;  // G6-P245
  r3hd_hud_mask::Frame r3hd_hud_mask_;
"""),
    ("namespace rex::graphics::vulkan {\n", "#include <rex/r3hd_hud_mask.h>\n\nnamespace rex::graphics::vulkan {\n"),
]


def main() -> int:
    for name in HEADERS:
        install(name)
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
