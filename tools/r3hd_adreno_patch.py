"""The emulated Direct3D 12 renderer on Qualcomm Adreno: no black picture. Replays after g6p218_xma_stream_end_patch.py.

The vertex fetch of the translated shaders reads the 512 MB of the console's memory as a ByteAddressBuffer. The driver of
the Adreno X1-45 (31.0.187.1) does not read such a view correctly: of a view of 512 MB it returns only zeros, of a smaller
one zeros after the first 256 MB. So every draw was empty and the picture black, without an error of the debug layer.

The driver reads an R32_UINT view of the same 512 MB correctly. Direct3D 12 allows it on every GPU (2^27 elements), and the
texture cache already uses one. On Qualcomm the vertex fetch now declares Buffer<uint> and loads the words one by one. All
other GPUs keep the raw view and get the same shaders as before; --d3d12_typed_vertex_fetch=true turns it on for a test.

Not covered: shaders that write to the memory (memexport) use a raw UAV, which the driver also gets wrong. None of the 67
shaders of this title that were checked does that.
Regression: tools/r3hd_adreno_regression.py.
"""
from __future__ import annotations

from m8_runtime_patch import patch_once

EDITS: dict[str, list[tuple[str, str]]] = {
    'include/rex/graphics/d3d12/shared_memory.h': [
        (
            '  void WriteRawSRVDescriptor(D3D12_CPU_DESCRIPTOR_HANDLE handle);\n',
            '  // Whether the vertex fetch reads the memory as Buffer<uint>, not as ByteAddressBuffer: Qualcomm drivers return zeros for\n'
            '  // what is after the first 256 MB of a raw view, and for all of it if the view has 512 MB.\n'
            '  static bool UseTypedVertexFetch(const ui::d3d12::D3D12Provider& provider);\n'
            '  // The view for the vertex fetch: raw or, with UseTypedVertexFetch, R32_UINT.\n'
            '  void WriteRawSRVDescriptor(D3D12_CPU_DESCRIPTOR_HANDLE handle);\n',
        ),
        (
            '#include <rex/ui/d3d12/d3d12_api.h>\n',
            '#include <rex/ui/d3d12/d3d12_api.h>\n'
            '#include <rex/ui/d3d12/d3d12_provider.h>\n',
        ),
    ],
    'src/graphics/d3d12/shared_memory.cpp': [
        (
            '                    "Use tiled shared memory on D3D12")\n'
            '    .lifecycle(rex::cvar::Lifecycle::kRequiresRestart);\n',
            '                    "Use tiled shared memory on D3D12")\n'
            '    .lifecycle(rex::cvar::Lifecycle::kRequiresRestart);\n'
            'REXCVAR_DEFINE_BOOL(d3d12_typed_vertex_fetch, false, "GPU/D3D12",\n'
            '                    "Read vertices through an R32_UINT view instead of a raw one (always on Qualcomm)")\n'
            '    .lifecycle(rex::cvar::Lifecycle::kRequiresRestart);\n',
        ),
        (
            'void D3D12SharedMemory::WriteRawSRVDescriptor(D3D12_CPU_DESCRIPTOR_HANDLE handle) {\n',
            'bool D3D12SharedMemory::UseTypedVertexFetch(const ui::d3d12::D3D12Provider& provider) {\n'
            '  // DXGI gives Qualcomm as the ACPI name "QCOM", not as the PCI vendor.\n'
            '  constexpr uint32_t kQualcommAcpi = 0x4D4F4351;\n'
            '  const auto vendor = provider.GetAdapterVendorID();\n'
            '  return REXCVAR_GET(d3d12_typed_vertex_fetch) || uint32_t(vendor) == kQualcommAcpi ||\n'
            '         vendor == ui::GraphicsProvider::GpuVendorID::kQualcomm;\n'
            '}\n'
            '\n'
            'void D3D12SharedMemory::WriteRawSRVDescriptor(D3D12_CPU_DESCRIPTOR_HANDLE handle) {\n',
        ),
        (
            '                                    uint32_t(BufferDescriptorIndex::kRawSRV)),\n'
            '      D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);\n',
            '                                    uint32_t(UseTypedVertexFetch(provider)\n'
            '                                                 ? BufferDescriptorIndex::kR32UintSRV\n'
            '                                                 : BufferDescriptorIndex::kRawSRV)),\n'
            '      D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);\n',
        ),
    ],
    'src/graphics/d3d12/pipeline_cache.cpp': [
        (
            '      render_target_cache_.draw_scale().y, provider.GetGraphicsAnalysis() != nullptr);\n'
            '\n'
            '  if (edram_rov_used) {\n',
            '      render_target_cache_.draw_scale().y, provider.GetGraphicsAnalysis() != nullptr);\n'
            '  shader_translator_->SetTypedVertexFetch(D3D12SharedMemory::UseTypedVertexFetch(provider));\n'
            '\n'
            '  if (edram_rov_used) {\n',
        ),
        (
            '          render_target_cache_.draw_scale().y,\n'
            '          provider.GetGraphicsAnalysis() != nullptr);\n',
            '          render_target_cache_.draw_scale().y,\n'
            '          provider.GetGraphicsAnalysis() != nullptr);\n'
            '      translator.SetTypedVertexFetch(D3D12SharedMemory::UseTypedVertexFetch(provider));\n',
        ),
        (
            '#include <rex/graphics/d3d12/render_target_cache.h>\n',
            '#include <rex/graphics/d3d12/render_target_cache.h>\n'
            '#include <rex/graphics/d3d12/shared_memory.h>\n',
        ),
    ],
    'include/rex/graphics/pipeline/shader/dxbc_translator.h': [
        (
            '  ~DxbcShaderTranslator() override;\n',
            '  ~DxbcShaderTranslator() override;\n'
            '\n'
            '  // The vertex fetch reads the shared memory SRV as Buffer<uint>, not as ByteAddressBuffer. Set it before translating.\n'
            '  void SetTypedVertexFetch(bool typed) { typed_vertex_fetch_ = typed; }\n',
        ),
        (
            '  uint32_t srv_index_shared_memory_;\n',
            '  uint32_t srv_index_shared_memory_;\n'
            '  bool typed_vertex_fetch_ = false;\n',
        ),
    ],
    'src/graphics/pipeline/shader/dxbc_translator.cpp': [
        (
            '        srv.type = dxbc::RdefInputType::kByteAddress;\n'
            '        srv.return_type = dxbc::ResourceReturnType::kMixed;\n'
            '        srv.dimension = dxbc::RdefDimension::kSRVBuffer;\n',
            '        srv.type = typed_vertex_fetch_ ? dxbc::RdefInputType::kTexture : dxbc::RdefInputType::kByteAddress;\n'
            '        srv.return_type = typed_vertex_fetch_ ? dxbc::ResourceReturnType::kUInt : dxbc::ResourceReturnType::kMixed;\n'
            '        srv.dimension = dxbc::RdefDimension::kSRVBuffer;\n'
            '        if (typed_vertex_fetch_) {\n'
            '          srv.sample_count = UINT32_MAX;\n'
            '        }\n',
        ),
        (
            '      // Shared memory ByteAddressBuffer.\n'
            '      ao_.OpDclResourceRaw(dxbc::Src::T(dxbc::Src::Dcl, srv_index_shared_memory_,\n'
            '                                        uint32_t(SRVMainRegister::kSharedMemory),\n'
            '                                        uint32_t(SRVMainRegister::kSharedMemory)),\n'
            '                           uint32_t(SRVSpace::kMain));\n',
            '      // Shared memory ByteAddressBuffer or Buffer<uint>.\n'
            '      const dxbc::Src shared_memory_dcl(dxbc::Src::T(dxbc::Src::Dcl, srv_index_shared_memory_,\n'
            '                                                     uint32_t(SRVMainRegister::kSharedMemory),\n'
            '                                                     uint32_t(SRVMainRegister::kSharedMemory)));\n'
            '      if (typed_vertex_fetch_) {\n'
            '        ao_.OpDclResource(dxbc::ResourceDimension::kBuffer,\n'
            '                          dxbc::ResourceReturnTypeX4Token(dxbc::ResourceReturnType::kUInt),\n'
            '                          shared_memory_dcl, uint32_t(SRVSpace::kMain));\n'
            '      } else {\n'
            '        ao_.OpDclResourceRaw(shared_memory_dcl, uint32_t(SRVSpace::kMain));\n'
            '      }\n',
        ),
    ],
    'src/graphics/pipeline/shader/dxbc_translator_fetch.cpp': [
        (
            '      // Can ld_raw either to the first multiple components, or to any scalar\n'
            '      // component.\n',
            '      if (!i && typed_vertex_fetch_) {\n'
            '        // An element of Buffer<uint> is one word, and its index is the address in words.\n'
            '        uint32_t element_temp = PushSystemTemp();\n'
            '        dxbc::Dest element_dest(dxbc::Dest::R(element_temp, 0b0001));\n'
            '        dxbc::Src element_src(dxbc::Src::R(element_temp, dxbc::Src::kXXXX));\n'
            '        a_.OpUShR(element_dest, address_src, dxbc::Src::LU(2));\n'
            '        for (uint32_t j = 0; j < word_count; ++j) {\n'
            '          if (j) {\n'
            '            a_.OpIAdd(element_dest, element_src, dxbc::Src::LU(1));\n'
            '          }\n'
            '          a_.OpLd(dxbc::Dest::R(system_temp_result_, 1 << (word_index + j)), element_src, 0b0001,\n'
            '                  dxbc::Src::T(srv_index_shared_memory_, uint32_t(SRVMainRegister::kSharedMemory),\n'
            '                               dxbc::Src::kXXXX));\n'
            '        }\n'
            '        PopSystemTemp();\n'
            '        continue;\n'
            '      }\n'
            '      // Can ld_raw either to the first multiple components, or to any scalar\n'
            '      // component.\n',
        ),
    ],
}


def main() -> int:
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
