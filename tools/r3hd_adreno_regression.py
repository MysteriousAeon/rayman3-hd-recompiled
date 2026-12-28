"""Offline regression of tools/r3hd_adreno_patch.py.

  1. Every edit is in the SDK tree exactly once, and the patch may run again.
  2. The shader and the view go together: with the typed vertex fetch the shader declares Buffer<uint> and the descriptor is
     R32_UINT, without it both are raw.
  3. The switch is on for both vendor numbers of Qualcomm and off by default for all others.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SDK = ROOT / 'external' / 'rexglue-sdk'

sys.path.insert(0, str(ROOT / 'tools'))
import r3hd_adreno_patch as patch  # noqa: E402


def text(rel: str) -> str:
    return (SDK / rel).read_text(encoding='utf-8').replace('\r\n', '\n')


def main() -> int:
    for rel, edits in patch.EDITS.items():
        for index, (_before, after) in enumerate(edits):
            assert text(rel).count(after) == 1, f'{rel}: edit {index} is missing or doubled'

    memory = text('src/graphics/d3d12/shared_memory.cpp')
    assert 'REXCVAR_DEFINE_BOOL(d3d12_typed_vertex_fetch, false,' in memory
    assert 'kQualcommAcpi = 0x4D4F4351' in memory and 'GpuVendorID::kQualcomm' in memory
    assert '? BufferDescriptorIndex::kR32UintSRV' in memory

    pipelines = text('src/graphics/d3d12/pipeline_cache.cpp')
    translators = pipelines.count('DxbcShaderTranslator>(') + pipelines.count('DxbcShaderTranslator translator(')
    assert translators == pipelines.count('SetTypedVertexFetch(D3D12SharedMemory::UseTypedVertexFetch(provider))') == 2, (
        'every shader translator has to know the kind of view')

    fetch = text('src/graphics/pipeline/shader/dxbc_translator_fetch.cpp')
    assert fetch.index('if (!i && typed_vertex_fetch_) {') < fetch.index('a_.OpLdRaw(words_result_dest'), 'typed loads come first'

    assert patch.main() == 0
    print('R3HD_ADRENO_REGRESSION_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
