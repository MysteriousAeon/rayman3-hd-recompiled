"""G6-P215 offline regression for RenderDoc already-loaded-only probing and Vulkan 3:2 host_depth_store.

Checks:
  1. All four SDK files carry the G6-P215 LoadAlreadyLoaded / RTLD_NOLOAD / GetModuleHandleExW hunks.
  2. RenderDocAPI::CreateIfConnected() no longer calls library_.Load(platform::lib_names::kRenderDoc).
  3. g6p215_renderdoc_noload_patch.py is idempotent on the patched tree.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SDK = ROOT / 'external' / 'rexglue-sdk'

sys.path.insert(0, str(ROOT / 'tools'))
import g6p215_renderdoc_noload_patch as rd_patch  # noqa: E402


def main() -> int:
    for rel, edits in rd_patch.EDITS.items():
        p = SDK / rel
        assert p.is_file(), f'missing SDK file: {p}'
        txt = p.read_text(encoding='utf-8').replace('\r\n', '\n')
        for idx, (_before, after) in enumerate(edits):
            assert after in txt, f'{rel}: hunk #{idx} missing'

    rd_txt = (SDK / 'src' / 'ui' / 'renderdoc_api.cpp').read_text(encoding='utf-8')
    assert 'library_.Load(platform::lib_names::kRenderDoc)' not in rd_txt, (
        'renderdoc_api.cpp must not call Load() directly'
    )
    assert 'library_.LoadAlreadyLoaded(platform::lib_names::kRenderDoc)' in rd_txt

    posix_txt = (SDK / 'src' / 'core' / 'dynlib_posix.cpp').read_text(encoding='utf-8')
    assert 'RTLD_NOW | RTLD_NOLOAD' in posix_txt, 'dynlib_posix.cpp missing RTLD_NOLOAD'

    win_txt = (SDK / 'src' / 'core' / 'dynlib_win.cpp').read_text(encoding='utf-8')
    assert 'GetModuleHandleExW(0, path.c_str(), &mod)' in win_txt, 'dynlib_win.cpp missing GetModuleHandleExW'

    # Idempotency check
    assert rd_patch.main() == 0
    print('G6P215_RENDERDOC_REGRESSION_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
