"""G6-P272 (D-501): Picture Scaling (tools/r3hd_upscale.h). Replays after r3hd_comfort_patch.py.

1. The presenter's FidelityFX CAS / FSR 1 passes are compiled in. Their shaders and constants are in the pinned SDK; the build
   option it ties them to would also download AMD's whole SDK, which only its temporal modes need. The switch goes into the
   header, because it changes the size of a class that several libraries see.
2. R3HD_UPSCALE=sharp selects FSR 1 for each painted picture, so it can change while the game runs.
3. FSR 1 is used only where the picture is enlarged. The SDK sharpens (CAS) at the same size and when reducing.
Without the setting the presenter chooses the same bilinear pass as before.
"""
from m16_runtime_patch import install
from m8_runtime_patch import patch_once

EDITS = {
    'include/rex/ui/presenter.h': [
        ('#pragma once\n', '#pragma once\n\n#if !defined(REX_HAS_FIDELITYFX_SDK)\n'
         '#define REX_HAS_FIDELITYFX_SDK 1  // G6-P272 (D-501): the CAS and FSR 1 passes only\n#endif\n'),
    ],
    'src/ui/presenter.cpp': [
        ('#include <rex/ui/presenter.h>\n', '#include <rex/ui/presenter.h>\n#include <rex/r3hd_upscale.h>\n'),
        ('    *paint_config_out = guest_output_paint_config_;\n',
         '    *paint_config_out = guest_output_paint_config_;\n'
         '    if (const float r3hd_reduction = r3hd_upscale::Reduction(); r3hd_reduction >= 0.0f) {  // G6-P272 (D-501)\n'
         '      paint_config_out->SetEffect(GuestOutputPaintConfig::Effect::kFsr);\n'
         '      paint_config_out->SetFsrSharpnessReduction(r3hd_reduction);\n'
         '    }\n'),
        ('  if (config.GetEffect() == GuestOutputPaintConfig::Effect::kCas ||\n'
         '      config.GetEffect() == GuestOutputPaintConfig::Effect::kFsr ||\n',
         '  // G6-P272 (D-501): nothing to enlarge, nothing to sharpen.\n'
         '  const bool r3hd_enlarged = output_width_clamped > properties.frontbuffer_width ||\n'
         '                             output_height_clamped > properties.frontbuffer_height;\n'
         '  if (config.GetEffect() == GuestOutputPaintConfig::Effect::kCas ||\n'
         '      (config.GetEffect() == GuestOutputPaintConfig::Effect::kFsr && r3hd_enlarged) ||\n'),
    ],
}


def main() -> None:
    install('r3hd_upscale.h')
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    print('G6P272_UPSCALE_PATCH_OK')


if __name__ == '__main__':
    main()
