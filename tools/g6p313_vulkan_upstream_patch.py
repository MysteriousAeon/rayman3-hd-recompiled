"""G6-P313 (D-544): two Vulkan corrections that later official versions have and the pinned ReXGlue SDK lacks.

Replays after g6p311_gpu_safety_patch.py at the same pinned ReXGlue SDK.

1. The presenter remembers for which image format it made the pipeline that draws the finished picture to the window, and
   makes it again when the format changes. The pinned version never writes the format down, so it waited for the last
   picture, destroyed the pipeline and made it again for every picture. As in ReXGlue v0.15.0 (2026-12-13, BSD-3-Clause).
2. The barrier after a copy to the console's memory by a compute shader named reads, not the shader's writes, so a card was
   allowed to read old data afterwards. As in xenia-canary a716dc6f (Herman S., 2025-12-03, BSD-3-Clause) and ReXGlue
   main since 2026-12-18.

SoftwareRat's PlayStation 4 port (https://github.com/SoftwareRat/rayman3-hd-ps4) lists both faults; that list is why they
were looked for here. Nothing is taken from that repository: the two changes follow the official projects above.
"""
from __future__ import annotations

EDITS: dict[str, list[tuple[str, str]]] = {
    'src/ui/vulkan/vulkan_presenter.cpp': [
        ('                swapchain_effect, paint_context_.swapchain_render_pass);\n'
         '            if (swapchain_effect_pipeline.swapchain_pipeline == VK_NULL_HANDLE) {\n'
         '              guest_output_flow.effect_count = 0;\n'
         '            }\n',
         '                swapchain_effect, paint_context_.swapchain_render_pass);\n'
         '            if (swapchain_effect_pipeline.swapchain_pipeline == VK_NULL_HANDLE) {\n'
         '              guest_output_flow.effect_count = 0;\n'
         '            } else {  // G6-P313 (D-544): without it, made again for every picture\n'
         '              swapchain_effect_pipeline.swapchain_format =\n'
         '                  paint_context_.swapchain_render_pass_format;\n'
         '            }\n'),
    ],
    'src/graphics/vulkan/shared_memory.cpp': [
        ('      stage_mask = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;\n'
         '      access_mask = VK_ACCESS_SHADER_READ_BIT;\n'
         '      return;\n',
         '      stage_mask = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;\n'
         '      access_mask = VK_ACCESS_SHADER_WRITE_BIT;  // G6-P313 (D-544): it writes; READ made nothing visible\n'
         '      return;\n'),
    ],
}


def main() -> None:
    from m8_runtime_patch import patch_once  # here: importing it asks for the SDK folder, which the test may not have
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    print('G6P313_VULKAN_UPSTREAM_PATCH_OK')


if __name__ == '__main__':
    main()
