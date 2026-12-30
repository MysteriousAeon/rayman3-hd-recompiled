#!/usr/bin/env python3
"""Changes to the unpacked Mesa source before it is built for the console (G6-P315, D-546).   nvk_fixes.py SOURCE

1. The unit of GPU time stamps. The chip's timer ticks 31.25 million times a second by design, but the console feeds it with 19.2 MHz
   and nothing corrects the value: one tick is 625/384 ns, not 1 ns. The driver itself says "FIXME: Is timestamp period actually 1?".
2. The descriptor of a compute pass. The driver describes passes for this chip in the layout of the generation before it, which has no
   switch for caching storage buffers (SM_GLOBAL_CACHING_ENABLE), so every read of one goes past the cache. The chip's own layout (1.7)
   has it; the driver itself sets it from the next generation on, and deko3d uses 1.7 with caching and 48 KB on this very chip.
   R3HD_GPU_OLD_DESCRIPTOR=1 brings the old one back, for comparison.
3. Two switches that only print, both off: R3HD_GPU_SHADERS=1 (one line for every compiled shader, 2: also its code) and
   R3HD_GPU_PASSES=N (one line for every compute pass, render pass, draw and barrier, during one second in N).
Every place must be there exactly once, otherwise nothing is written.
"""
import pathlib
import sys

LOG = '''
/* R3HD: prints only when asked, see nvk_fixes.py of the Rayman 3 HD Recompiled port */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
static inline int r3hd_level(const char *name, int *known)
{
   if (*known < 0) {
      const char *v = getenv(name);
      *known = v ? atoi(v) : 0;
   }
   return *known;
}
#define R3HD_PASS(...) do { static int known = -1; const int n = r3hd_level("R3HD_GPU_PASSES", &known); if (n && time(NULL) % n == 0) fprintf(stderr, "GPUPASS " __VA_ARGS__); } while (0)
'''

EDITS = {
    'src/nouveau/vulkan/nvk_debug.h': [('LAST_ENDIF', None)],
    'src/nouveau/vulkan/nvk_physical_device.c': [
        ('      .timestampPeriod = 1.0f,\n',
         '#ifdef HAVE_SWITCH_PLATFORM\n      .timestampPeriod = 625.0f / 384.0f,  /* R3HD: 31.25 MHz ticks from a 19.2 MHz clock */\n'
         '#else\n      .timestampPeriod = 1.0f,\n#endif\n')],
    'src/nouveau/vulkan/nvk_shader.c': [
        ('   shader->info = shader->nak->info;\n   shader->asm_str = shader->nak->asm_str;\n',
         '   shader->info = shader->nak->info;\n   shader->asm_str = shader->nak->asm_str;\n'
         '   {\n      static int known = -1;\n      const int level = r3hd_level("R3HD_GPU_SHADERS", &known);\n'
         '      if (level) {\n'
         '         const bool cs = shader->info.stage == MESA_SHADER_COMPUTE;\n'
         '         fprintf(stderr, "GPUSHADER %p stage=%d instrs=%u cycles=%llu gprs=%u warps=%u spills=%u fills=%u slm=%u crs=%u smem=%u local=%ux%ux%u\\n",\n'
         '                 (void *)shader, (int)shader->info.stage, shader->info.num_instrs, (unsigned long long)shader->info.num_static_cycles,\n'
         '                 shader->info.num_gprs, shader->info.max_warps_per_sm, shader->info.num_spills_to_mem, shader->info.num_fills_from_mem,\n'
         '                 shader->info.slm_size, shader->info.crs_size, cs ? shader->info.cs.smem_size : 0,\n'
         '                 cs ? shader->info.cs.local_size[0] : 0, cs ? shader->info.cs.local_size[1] : 0, cs ? shader->info.cs.local_size[2] : 0);\n'
         '         if (level > 1 && shader->nak->asm_str) fprintf(stderr, "GPUCODE %p\\n%s\\nGPUEND\\n", (void *)shader, shader->nak->asm_str);\n'
         '      }\n   }\n'),
        ('   const bool dump_asm =\n      shader_flags & VK_SHADER_CREATE_CAPTURE_INTERNAL_REPRESENTATIONS_BIT_MESA;\n',
         '   static int r3hd_known = -1;\n   const bool dump_asm =\n'
         '      (shader_flags & VK_SHADER_CREATE_CAPTURE_INTERNAL_REPRESENTATIONS_BIT_MESA) ||\n'
         '      r3hd_level("R3HD_GPU_SHADERS", &r3hd_known) > 1;\n')],
    'src/nouveau/vulkan/nvk_cmd_dispatch.c': [
        ('   uint32_t base_workgroup[3] = { baseGroupX, baseGroupY, baseGroupZ };\n',
         '   R3HD_PASS("dispatch %p groups=%ux%ux%u\\n", (void *)cmd->state.cs.shader, groupCountX, groupCountY, groupCountZ);\n'
         '   uint32_t base_workgroup[3] = { baseGroupX, baseGroupY, baseGroupZ };\n'),
        ('      nak_fill_qmd(&pdev->info, &shader->info, &qmd_info, qmd, qmd_size_B);\n',
         '      nak_fill_qmd(&pdev->info, &shader->info, &qmd_info, qmd, qmd_size_B);\n'
         '      static int r3hd_known = -1;\n'
         '      if (pdev->info.cls_compute == MAXWELL_COMPUTE_B && !r3hd_level("R3HD_GPU_OLD_DESCRIPTOR", &r3hd_known)) {\n'
         '         /* R3HD: the layout of this class (NVB1C0_QMDV01_07); every field it shares with 00_06 is in the same place */\n'
         '         qmd[18] = (qmd[18] & ~0xffu) | 0x17;  /* QMD_VERSION 7, QMD_MAJOR_VERSION 1 */\n'
         '         qmd[6] |= 1u << 6;                    /* SM_GLOBAL_CACHING_ENABLE, bit 198 */\n'
         '         qmd[20] |= 3u << 29;                  /* L1_CONFIGURATION 48KB, bits 671:669 */\n'
         '      }\n')],
    'src/nouveau/vulkan/nvk_cmd_buffer.c': [
        ('   nvk_cmd_flush_wait_dep(cmd, pDependencyInfo, true);\n   nvk_cmd_image_layout_transition(cmd, pDependencyInfo);\n',
         '   R3HD_PASS("barrier buffers=%u images=%u\\n", pDependencyInfo->bufferMemoryBarrierCount, pDependencyInfo->imageMemoryBarrierCount);\n'
         '   nvk_cmd_flush_wait_dep(cmd, pDependencyInfo, true);\n   nvk_cmd_image_layout_transition(cmd, pDependencyInfo);\n')],
    'src/nouveau/vulkan/nvk_cmd_draw.c': [
        ('   render->linear = nvk_rendering_linear(render);\n\n   const VkRenderingAttachmentLocationInfoKHR',
         '   render->linear = nvk_rendering_linear(render);\n'
         '   R3HD_PASS("render area=%ux%u colors=%u f0=%d depth=%d linear=%d\\n", render->area.extent.width, render->area.extent.height,\n'
         '             render->color_att_count, render->color_att_count ? (int)render->color_att[0].vk_format : 0, (int)render->depth_att.vk_format, (int)render->linear);\n\n'
         '   const VkRenderingAttachmentLocationInfoKHR'),
        ('   P_1INC(p, NV9097, CALL_MME_MACRO(NVK_MME_DRAW));\n   P_INLINE_DATA(p, 0 /* draw_index */);\n   P_INLINE_DATA(p, vertexCount);\n   P_INLINE_DATA(p, instanceCount);\n   P_INLINE_DATA(p, firstVertex);\n   P_INLINE_DATA(p, firstInstance);\n}\n',
         '   R3HD_PASS("draw vs=%p ps=%p vertices=%u scissor=%ux%u samples=%u\\n", (void *)cmd->state.gfx.shaders[MESA_SHADER_VERTEX],\n'
         '             (void *)cmd->state.gfx.shaders[MESA_SHADER_FRAGMENT], vertexCount, cmd->vk.dynamic_graphics_state.vp.scissors[0].extent.width,\n'
         '             cmd->vk.dynamic_graphics_state.vp.scissors[0].extent.height, (unsigned)cmd->state.gfx.render.samples);\n'
         '   P_1INC(p, NV9097, CALL_MME_MACRO(NVK_MME_DRAW));\n   P_INLINE_DATA(p, 0 /* draw_index */);\n   P_INLINE_DATA(p, vertexCount);\n   P_INLINE_DATA(p, instanceCount);\n   P_INLINE_DATA(p, firstVertex);\n   P_INLINE_DATA(p, firstInstance);\n}\n'),
        ('   P_1INC(p, NV9097, CALL_MME_MACRO(NVK_MME_DRAW_INDEXED));\n   P_INLINE_DATA(p, 0 /* draw_index */);\n   P_INLINE_DATA(p, indexCount);\n   P_INLINE_DATA(p, instanceCount);\n   P_INLINE_DATA(p, firstIndex);\n   P_INLINE_DATA(p, vertexOffset);\n   P_INLINE_DATA(p, firstInstance);\n}\n',
         '   R3HD_PASS("draw vs=%p ps=%p indices=%u scissor=%ux%u samples=%u\\n", (void *)cmd->state.gfx.shaders[MESA_SHADER_VERTEX],\n'
         '             (void *)cmd->state.gfx.shaders[MESA_SHADER_FRAGMENT], indexCount, cmd->vk.dynamic_graphics_state.vp.scissors[0].extent.width,\n'
         '             cmd->vk.dynamic_graphics_state.vp.scissors[0].extent.height, (unsigned)cmd->state.gfx.render.samples);\n'
         '   P_1INC(p, NV9097, CALL_MME_MACRO(NVK_MME_DRAW_INDEXED));\n   P_INLINE_DATA(p, 0 /* draw_index */);\n   P_INLINE_DATA(p, indexCount);\n   P_INLINE_DATA(p, instanceCount);\n   P_INLINE_DATA(p, firstIndex);\n   P_INLINE_DATA(p, vertexOffset);\n   P_INLINE_DATA(p, firstInstance);\n}\n')],
}
USES = ['nvk_shader.c', 'nvk_cmd_dispatch.c', 'nvk_cmd_buffer.c', 'nvk_cmd_draw.c']


def changed(name, text):
    """The new text of one file; an exception when a place is missing or not alone."""
    if name.endswith('nvk_debug.h'):
        at = text.rindex('#endif')
        return text[:at] + LOG + '\n' + text[at:]
    for old, new in EDITS[name]:
        if text.count(old) != 1:
            raise SystemExit(f'nvk_fixes: {name}: {text.count(old)} places for {old.splitlines()[0]!r}')
        text = text.replace(old, new)
    if pathlib.PurePosixPath(name).name in USES:
        at = text.index('#include "')
        text = text[:at] + '#include "nvk_debug.h"\n' + text[at:]
    return text


def main(root):
    root = pathlib.Path(root)
    done = {root / n: changed(n, (root / n).read_text(encoding='utf-8')) for n in EDITS}
    for path, text in done.items():
        path.write_text(text, encoding='utf-8', newline='\n')
    print(f'nvk_fixes: {len(done)} files')


if __name__ == '__main__':
    main(sys.argv[1])
