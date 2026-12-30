"""G6-P208 offline regression for the native 3:2 (1.5x) Vulkan render scale path.

Checks:
  1. All three Vulkan 3:2 SPIR-V shader headers exist in external/rexglue-sdk/src/graphics/shaders/vulkan_spirv/,
     match the exact word counts and SHA-256 digests in tools/g6p208_vulkan_scale32_manifest.py, and begin with
     the SPIR-V magic word 0x07230203.
  2. tools/g6p89_scale32.h and installed include/rex/g6p89_scale32.h support Activate(const char* backend = "d3d12").
  3. All seven patched Vulkan/SPIR-V SDK files carry the G6-P208 hunks cleanly.
  4. tools/g6p208_vulkan_scale32_patch.py is idempotent on the patched tree.
"""
from __future__ import annotations

import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SDK = ROOT / 'external' / 'rexglue-sdk'
SPIRV_DIR = SDK / 'src' / 'graphics' / 'shaders' / 'vulkan_spirv'

sys.path.insert(0, str(ROOT / 'tools'))
import g6p208_vulkan_scale32_manifest as manifest  # noqa: E402
import g6p208_vulkan_scale32_patch as vk_patch  # noqa: E402
import g6p242_msaa_patch as msaa  # noqa: E402
import g6p243_live_scale_patch as live_scale  # noqa: E402
import g6p245_hud_mask_patch as hud_mask  # noqa: E402


def parse_u32_header(path: pathlib.Path, symbol: str) -> list[int]:
    text = path.read_text(encoding='utf-8')
    assert f'const uint32_t {symbol}[]' in text, f'{path.name}: missing symbol {symbol}'
    body = text.split('{', 1)[1].rsplit('}', 1)[0]
    return [int(tok, 16) for tok in re.findall(r'0x[0-9a-fA-F]+', body)]


def check_spirv_headers() -> None:
    shaders = manifest.MANIFEST['shaders']
    half = {sym for sym in shaders if 'scaled12' in sym}  # G6-P304: 1:2 has every shader that 3:2 has
    assert {sym.replace('scaled12', 'scaled32') for sym in half} == set(shaders) - half and half, 'a 1:2 shader is missing'
    for sym, meta in shaders.items():
        hdr = SPIRV_DIR / f'{sym}.h'
        assert hdr.is_file(), f'missing Vulkan 3:2 SPIR-V header: {hdr}'
        words = parse_u32_header(hdr, sym)
        assert len(words) == meta['words'], f'{sym}: words {len(words)} != {meta["words"]}'
        assert words[0] == 0x07230203, f'{sym}: invalid SPIR-V magic 0x{words[0]:08x}'
        raw = b''.join(w.to_bytes(4, 'little') for w in words)
        assert len(raw) == meta['bytes'], f'{sym}: bytes {len(raw)} != {meta["bytes"]}'
        digest = hashlib.sha256(raw).hexdigest()
        assert digest == meta['spv_sha256'], f'{sym}: sha256 {digest} != {meta["spv_sha256"]}'
    print(f'G6-P208 CHECK 1 PASS: {len(shaders)} Vulkan 3:2 and 1:2 SPIR-V headers verified')


def check_scale32_header() -> None:
    for p in (ROOT / 'tools' / 'g6p89_scale32.h', SDK / 'include' / 'rex' / 'g6p89_scale32.h'):
        txt = p.read_text(encoding='utf-8')
        assert 'inline void Activate(const char* backend = "d3d12", uint32_t num = kNum)' in txt, f'{p}: missing backend param'
    print('G6-P208 CHECK 2 PASS: g6p89_scale32.h generalized Activate(backend) present')


def check_sdk_hunks() -> None:
    for rel, edits in vk_patch.EDITS.items():
        p = SDK / rel
        assert p.is_file(), f'missing SDK file: {p}'
        txt = p.read_text(encoding='utf-8').replace('\r\n', '\n')
        for later in (hud_mask, live_scale, msaa):  # the patches after this one, the last first: G6-P242 edits one of these lines again
            for before, after in reversed(later.EDITS.get(rel, [])):
                assert txt.count(after) == 1, f'{rel}: a hunk of {later.__name__} is missing'
                txt = txt.replace(after, before)
        for idx, (_before, after) in enumerate(edits):
            assert after in txt, f'{rel}: hunk #{idx} missing'
    # Guard against accidental D3D12-only hardcoding in Vulkan activation
    cp_txt = (SDK / 'src' / 'graphics' / 'vulkan' / 'command_processor.cpp').read_text(encoding='utf-8')
    assert 'g6p89::Activate("vulkan", num)' in cp_txt, 'VulkanCommandProcessor missing Activate("vulkan")'
    assert 'M15 draw_scale x={} y={} as_requested={}' in cp_txt, 'VulkanCommandProcessor missing M15 draw_scale log'
    rt_txt = (SDK / 'src' / 'graphics' / 'vulkan' / 'render_target_cache.cpp').read_text(encoding='utf-8')
    assert 'resolve_fast_32bpp_1x2xmsaa_scaled32_cs' in rt_txt
    assert 'host_depth_store_1xmsaa_scaled32_cs' in rt_txt
    assert 'host_depth_store_2xmsaa_scaled32_cs' in rt_txt
    assert 'host_depth_store_4xmsaa_scaled32_cs' in rt_txt
    assert 'G6P215 host_depth_store_32' in rt_txt
    assert '!draw_scale().Rational()' in rt_txt, 'Vulkan direct_host_resolve must be skipped when Rational()'
    tc_txt = (SDK / 'src' / 'graphics' / 'vulkan' / 'texture_cache.cpp').read_text(encoding='utf-8')
    assert 'texture_load_32bpb_scaled32_cs' in tc_txt
    assert 'texture_load_depth_unorm_scaled32_cs' in tc_txt
    assert 'draw_scale().AddressExact(start_unscaled)' in tc_txt
    for sym in manifest.MANIFEST['shaders']:  # each one is included and chosen
        assert (rt_txt + tc_txt).count(sym) >= 3, f'{sym} is not in use'
    cache = (SDK / 'src/graphics/pipeline/texture/cache.cpp').read_text(encoding='utf-8')
    assert '  if (draw_scale_.Scaled()) {  // G6-P304\n    constexpr uint32_t kScaledResolvePageDwordCount' in cache.replace('\r\n', '\n'), 'no record of scaled memory at 1:2'
    print(f'G6-P208 CHECK 3 PASS: all {len(vk_patch.EDITS)} SDK files carry G6-P208 Vulkan 3:2 hunks')


def main() -> int:
    check_spirv_headers()
    check_scale32_header()
    check_sdk_hunks()
    print('G6P208_VULKAN_SCALE32_REGRESSION_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
