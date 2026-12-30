// G6-P311 (D-540): translates a vertex shader made here (no game content) that picks a constant with c[10 + a0], and
// prints what the renderer would give the driver. Built against the renderer's own objects by the regression.
#include <bit>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>

#include <rex/graphics/pipeline/shader/shader.h>
#include <rex/string/buffer.h>
#ifdef R3HD_TEST_SPIRV
#include <SPIRV/disassemble.h>
#include <rex/graphics/pipeline/shader/spirv_translator.h>
#include <iostream>
#else
#include <d3dcompiler.h>
#include <rex/graphics/pipeline/shader/dxbc_translator.h>
#endif

using namespace rex;
using namespace rex::graphics;

int main(int argc, char** argv) {
  constexpr uint32_t kXXXX = 0x6C, kXYZW = 0;  // swizzles are relative to the component
  const uint32_t alloc[2] = {0, (1u << 9) | (12u << 12)};           // position
  const uint32_t exec[2] = {1u | (2u << 12), 2u << 12};             // two instructions from triplet 1, end
  const uint32_t words[] = {
      alloc[0], alloc[1] | (exec[0] << 16), (exec[0] >> 16) | (exec[1] << 16),
      // maxas r0._, r0.x    the vertex number becomes a0
      23u << 26, kXXXX | (kXXXX << 8) | (kXXXX << 16), (2u << 24) | (7u << 29),
      // max oPos, c[10 + a0], c[10 + a0]
      62u | (1u << 15) | (15u << 16) | (50u << 26), kXYZW | (1u << 29) | (3u << 30), (10u << 8) | (10u << 16) | (2u << 24) | (1u << 29),
  };
  // An argument: a file with another vertex shader's words as the renderer keeps them (big-endian), for a private check of the title's own.
  std::vector<uint32_t> other;
  if (argc > 1) {
    FILE* file = std::fopen(argv[1], "rb");
    for (uint32_t word; file && std::fread(&word, 4, 1, file) == 1;) other.push_back(word);
    if (file) std::fclose(file);
    if (other.empty()) return 4;
  }
  string::StringBuffer text;
#ifdef R3HD_TEST_SPIRV
  SpirvShaderTranslator translator(SpirvShaderTranslator::Features(true), true, true, false);
#else
  DxbcShaderTranslator translator(ui::GraphicsProvider::GpuVendorID::kAMD, true, false);
#endif
  Shader shader(xenos::ShaderType::kVertex, 1, other.empty() ? words : other.data(), other.empty() ? std::size(words) : other.size(),
                other.empty() ? std::endian::native : std::endian::big);
  shader.AnalyzeUcode(text);
  std::printf("%s\n", shader.ucode_disassembly().c_str());
  std::printf("DYNAMIC %d\n", int(shader.constant_register_map().float_dynamic_addressing));
  Shader::Translation* translation = shader.GetOrCreateTranslation(translator.GetDefaultVertexShaderModification(64));
  if (!translator.TranslateAnalyzedShader(*translation) || !translation->is_valid()) return 2;
  const std::vector<uint8_t>& binary = translation->translated_binary();
#ifdef R3HD_TEST_SPIRV
  spv::Disassemble(std::cout, std::vector<unsigned int>(reinterpret_cast<const unsigned int*>(binary.data()),
                                                        reinterpret_cast<const unsigned int*>(binary.data() + binary.size())));
#else
  ID3DBlob* blob = nullptr;
  if (FAILED(D3DDisassemble(binary.data(), binary.size(), 0, nullptr, &blob))) return 3;
  std::printf("%s\n", static_cast<const char*>(blob->GetBufferPointer()));
#endif
  return 0;
}
