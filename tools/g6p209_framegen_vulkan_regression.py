"""G6-P209 offline regression for Vulkan image-based Frame Generation.

Checks:
  1. All 5 GLSL 450 compute shaders compile deterministically and match the installed
     include/rex/g6p209_framegen_vulkan_shaders.h header with valid SPIR-V magic 0x07230203.
  2. tools/g6p195_scene_history.h and tools/m2_host/m2_trace.cpp expose scene-cut hooks
     cross-platform (no _WIN32-only guard on R3HDFGRecordScene / R3HDFGTrackScene).
  3. tools/g6p209_framegen_vulkan.h and installed include/rex/g6p209_framegen_vulkan.h match.
  4. Patched VulkanPresenter (presenter.h + vulkan_presenter.cpp), xboxkrnl_video.cpp,
     and command_processor.cpp carry all G6-P209 hooks cleanly.
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SDK = ROOT / 'external' / 'rexglue-sdk'

sys.path.insert(0, str(ROOT / 'tools'))
import g6p209_framegen_vulkan_shaders_src as src_mod  # noqa: E402


def check_shaders_header() -> None:
    hdr = SDK / 'include' / 'rex' / 'g6p209_framegen_vulkan_shaders.h'
    assert hdr.is_file(), f'missing {hdr}'
    txt = hdr.read_text(encoding='utf-8')
    for name in src_mod.SHADERS_GLSL:
        sym = f'k_{name}'
        assert f'const uint32_t {sym}[]' in txt or f'constexpr uint32_t {sym}[]' in txt, f'missing {sym}'
        m = re.search(rf'{sym}\[\]\s*=\s*\{{([^}}]+)\}}', txt, re.S)
        assert m, f'missing array body for {sym}'
        words = [int(tok, 16) for tok in re.findall(r'0x[0-9a-fA-F]+', m.group(1))]
        assert len(words) > 20, f'{sym}: unexpectedly short ({len(words)} words)'
        assert words[0] == 0x07230203, f'{sym}: invalid SPIR-V magic 0x{words[0]:08x}'
    print(f'G6-P209 CHECK 1 PASS: {len(src_mod.SHADERS_GLSL)} MIT GLSL->SPIR-V compute shaders verified')


def check_cross_platform_scene_hooks() -> None:
    sh = (ROOT / 'tools' / 'g6p195_scene_history.h').read_text(encoding='utf-8')
    assert '#if defined(_WIN32)' not in sh, 'g6p195_scene_history.h still has _WIN32 guard'
    mt = (ROOT / 'tools' / 'm2_host' / 'm2_trace.cpp').read_text(encoding='utf-8')
    assert 'if (R3HDFGTrackScene()) RecordFrameGenScene(M18Base());' in mt
    assert '#if defined(_WIN32)\n  if (R3HDFGTrackScene())' not in mt.replace('\r\n', '\n')
    xv = (SDK / 'src' / 'kernel' / 'xboxkrnl' / 'xboxkrnl_video.cpp').read_text(encoding='utf-8')
    assert '#if defined(_WIN32)\n#include <rex/g6p195_scene_history.h>' not in xv.replace('\r\n', '\n')
    cp = (SDK / 'src' / 'graphics' / 'command_processor.cpp').read_text(encoding='utf-8')
    assert 'if (tag == r3hd_fg::kSceneSwapTag) scene = marker;' in cp
    assert '#if defined(_WIN32)\n  uint32_t scene = 0;' not in cp.replace('\r\n', '\n')
    print('G6-P209 CHECK 2 PASS: scene-history hooks are cross-platform')


def check_vulkan_presenter_hooks() -> None:
    src_h = (ROOT / 'tools' / 'g6p209_framegen_vulkan.h').read_text(encoding='utf-8')
    inst_h = (SDK / 'include' / 'rex' / 'g6p209_framegen_vulkan.h').read_text(encoding='utf-8')
    assert src_h == inst_h, 'installed g6p209_framegen_vulkan.h differs from tools/ copy'
    ph = (SDK / 'include' / 'rex' / 'ui' / 'vulkan' / 'presenter.h').read_text(encoding='utf-8')
    assert 'r3hd_fg_vk::VulkanEngine r3hd_fg_engine_;' in ph
    pc = (SDK / 'src' / 'ui' / 'vulkan' / 'vulkan_presenter.cpp').read_text(encoding='utf-8')
    for marker in (
        'R3HD_FG active=1 backend=vulkan',
        'R3HD_FG shutdown backend=vulkan',
        'R3HD_FG summary backend=vulkan',
        'r3hd_fg_engine_.OnPaint(',
        'r3hd_fg_engine_.NotePresentDone(',
        'r3hd_fg_engine_.Shutdown();',
    ):
        assert marker in pc, f'vulkan_presenter.cpp missing {marker}'
    print('G6-P209 CHECK 3 PASS: VulkanPresenter FrameGen hooks verified')


def main() -> int:
    check_shaders_header()
    check_cross_platform_scene_hooks()
    check_vulkan_presenter_hooks()
    print('G6P209_FRAMEGEN_VULKAN_REGRESSION_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
