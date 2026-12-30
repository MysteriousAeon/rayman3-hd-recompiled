"""G6-P311 (D-540, issue 26): a constant that a shader picks outside c0..c255 reads as zero, on Direct3D 12 and Vulkan;
the graphics card's own fault records after a start that lost the card.

Replays after r3hd_upscale_patch.py at the same pinned ReXGlue SDK.

1. The title's skinning vertex shader picks its bone rows with c[n + a0]. For two frames at a time the title draws an
   effect (position, colour, texture coordinate) with that shader, which then takes texture coordinates for bone numbers
   and asks for c[-250]..c[325]. The console limits such an index; the SDK's own ShaderInterpreter::GetFloatConstant
   returns zero. The translators passed the index on. On Direct3D 12 the constants are a root constant buffer view, an
   address without a size, so the card read other memory or memory that does not exist. Vulkan binds them with their
   size and robustBufferAccess; it gets the same rule, so that every platform draws the same.
   The defect was described first by Yar4e in rexglue/rexglue-sdk pull request 632, which clamps the index to 0..255 in
   the DXBC translator. This is a separate implementation with another result outside the range (zero, not c0 / c255).
2. D3D12 "device removed extended data" was enabled only with the debug layer, so no player's log ever said which
   command the card stopped at or which address it could not read. R3HD_GPU_RECORDS=1 enables it without the layer.
   The launcher sets it for a week after a start that lost the card (tools/r3hd_settings.py, gpu_records).
3. The wait for queue work outside a submission never asked for its event, because a bracket stood in the wrong place
   (Signal's S_OK is 0, so && skipped SetEventOnCompletion). Rare, and it stops the program, not the card.
"""
from __future__ import annotations

from m8_runtime_patch import patch_once

EDITS: dict[str, list[tuple[str, str]]] = {
    'src/graphics/pipeline/shader/dxbc_translator.cpp': [
        ('        assert_true(constant_register_map.float_dynamic_addressing);\n'
         '      }\n'
         '      src = dxbc::Src::CB(cbuffer_index_float_constants_,\n'
         '                          uint32_t(CbufferRegister::kFloatConstants), index);\n',
         '        assert_true(constant_register_map.float_dynamic_addressing);\n'
         '        // G6-P311 (D-540): the buffer is bound without a size, so an index outside c0..c255 must not reach it.\n'
         '        // temp.x = index if it is in the range, otherwise 0; temp.y = whether it is.\n'
         '        const uint32_t r3hd_temp = PushSystemTemp();\n'
         '        temp_pushed_out = true;\n'
         '        const dxbc::Src r3hd_relative =\n'
         '            operand.storage_addressing_mode == InstructionStorageAddressingMode::kLoopRelative\n'
         '                ? dxbc::Src::R(system_temp_aL_, dxbc::Src::kXXXX)\n'
         '                : dxbc::Src::R(system_temp_ps_pc_p0_a0_, dxbc::Src::kWWWW);\n'
         '        a_.OpIAdd(dxbc::Dest::R(r3hd_temp, 0b0001), r3hd_relative,\n'
         '                  dxbc::Src::LI(int32_t(operand.storage_index)));\n'
         '        a_.OpULT(dxbc::Dest::R(r3hd_temp, 0b0010), dxbc::Src::R(r3hd_temp, dxbc::Src::kXXXX),\n'
         '                 dxbc::Src::LU(256));\n'
         '        a_.OpAnd(dxbc::Dest::R(r3hd_temp, 0b0001), dxbc::Src::R(r3hd_temp, dxbc::Src::kXXXX),\n'
         '                 dxbc::Src::R(r3hd_temp, dxbc::Src::kYYYY));\n'
         '        a_.OpMovC(dxbc::Dest::R(r3hd_temp), dxbc::Src::R(r3hd_temp, dxbc::Src::kYYYY),\n'
         '                  dxbc::Src::CB(cbuffer_index_float_constants_,\n'
         '                                uint32_t(CbufferRegister::kFloatConstants),\n'
         '                                dxbc::Index(r3hd_temp, 0)),\n'
         '                  dxbc::Src::LF(0.0f));\n'
         '        src = dxbc::Src::R(r3hd_temp);\n'
         '        break;\n'
         '      }\n'
         '      src = dxbc::Src::CB(cbuffer_index_float_constants_,\n'
         '                          uint32_t(CbufferRegister::kFloatConstants), index);\n'),
    ],
    'src/graphics/pipeline/shader/spirv_translator.cpp': [
        ('      assert_true(uniform_float_constants_ != spv::NoResult);\n'
         '      id_vector_temp_util_.clear();\n'
         '      // The first and the only structure member.\n',
         '      assert_true(uniform_float_constants_ != spv::NoResult);\n'
         '      if (operand.storage_addressing_mode != InstructionStorageAddressingMode::kAbsolute) {\n'
         '        // G6-P311 (D-540): an index outside c0..c255 reads as zero, as in the DXBC translator.\n'
         '        r3hd_in_range = builder_->createBinOp(\n'
         '            spv::OpULessThan, type_bool_,\n'
         '            builder_->createUnaryOp(spv::OpBitcast, type_uint_, index),\n'
         '            builder_->makeUintConstant(256));\n'
         '        index = builder_->createTriOp(spv::OpSelect, type_int_, r3hd_in_range, index, const_int_0_);\n'
         '      }\n'
         '      id_vector_temp_util_.clear();\n'
         '      // The first and the only structure member.\n'),
        ('  spv::Id vec4_pointer = spv::NoResult;\n'
         '  switch (operand.storage_source) {\n',
         '  spv::Id vec4_pointer = spv::NoResult;\n'
         '  spv::Id r3hd_in_range = spv::NoResult;  // G6-P311 (D-540)\n'
         '  switch (operand.storage_source) {\n'),
        ('  assert_true(vec4_pointer != spv::NoResult);\n'
         '  return builder_->createLoad(vec4_pointer, spv::NoPrecision);\n',
         '  assert_true(vec4_pointer != spv::NoResult);\n'
         '  if (r3hd_in_range != spv::NoResult) {\n'
         '    return builder_->createTriOp(\n'
         '        spv::OpSelect, type_float4_,\n'
         '        builder_->smearScalar(spv::NoPrecision, r3hd_in_range, type_bool4_),\n'
         '        builder_->createLoad(vec4_pointer, spv::NoPrecision), const_float4_0_);\n'
         '  }\n'
         '  return builder_->createLoad(vec4_pointer, spv::NoPrecision);\n'),
    ],
    'src/ui/d3d12/d3d12_provider.cpp': [
        ('      REXLOG_WARN("Failed to enable the Direct3D 12 debug layer");\n'
         '      debug = false;\n'
         '    }\n'
         '\n'
         '    // Enable DRED (Device Removed Extended Data) for diagnosing GPU crashes.\n'
         '    {\n',
         '      REXLOG_WARN("Failed to enable the Direct3D 12 debug layer");\n'
         '      debug = false;\n'
         '    }\n'
         '  }\n'
         '  // G6-P311 (D-540): also without the debug layer, for the starts after one that lost the graphics card.\n'
         '  const char* r3hd_gpu_records = std::getenv("R3HD_GPU_RECORDS");\n'
         '  if (debug || (r3hd_gpu_records && r3hd_gpu_records[0] == \'1\')) {\n'
         '    // Enable DRED (Device Removed Extended Data) for diagnosing GPU crashes.\n'
         '    {\n'),
    ],
    'src/graphics/d3d12/command_processor.cpp': [
        ('      if (SUCCEEDED(direct_queue->Signal(queue_operations_since_submission_fence_, fence_value) &&\n'
         '                    SUCCEEDED(queue_operations_since_submission_fence_->SetEventOnCompletion(\n'
         '                        fence_value, fence_completion_event_)))) {\n',
         '      // G6-P311 (D-540): the brackets skipped the second call, and the wait below had no end.\n'
         '      if (SUCCEEDED(direct_queue->Signal(queue_operations_since_submission_fence_, fence_value)) &&\n'
         '          SUCCEEDED(queue_operations_since_submission_fence_->SetEventOnCompletion(\n'
         '              fence_value, fence_completion_event_))) {\n'),
        ('  if (SUCCEEDED(dred->GetPageFaultAllocationOutput(&page_fault)) && page_fault.PageFaultVA != 0) {\n'
         '    REXGPU_ERROR("DRED page fault at VA 0x{:016X}", page_fault.PageFaultVA);\n',
         '  if (SUCCEEDED(dred->GetPageFaultAllocationOutput(&page_fault)) && page_fault.PageFaultVA != 0) {\n'
         '    REXGPU_ERROR("DRED page fault at VA 0x{:016X}", page_fault.PageFaultVA);\n'
         '    // G6-P311 (D-540): what the current draw\'s constants are, to tell a read beside them from any other.\n'
         '    REXGPU_ERROR("DRED constants: vertex 0x{:016X} pixel 0x{:016X} system 0x{:016X} fetch 0x{:016X}; freed "\n'
         '                 "allocations at the address: {}, living: {}",\n'
         '                 cbuffer_binding_float_vertex_.address, cbuffer_binding_float_pixel_.address,\n'
         '                 cbuffer_binding_system_.address, cbuffer_binding_fetch_.address,\n'
         '                 page_fault.pHeadRecentFreedAllocationNode ? "yes" : "no",\n'
         '                 page_fault.pHeadExistingAllocationNode ? "yes" : "no");\n'),
    ],
}


def main() -> None:
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    print('G6P311_GPU_SAFETY_PATCH_OK')


if __name__ == '__main__':
    main()
