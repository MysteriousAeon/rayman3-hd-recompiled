"""G6-P202 (D-428): optional host-side high-resolution texture replacement in the D3D12 texture cache.

Inert unless R3HD_TEXTURE_REPLACE names a manifest (written by tools/r3hd_mods.py `plan` beside the launch plan) or
R3HD_TEXTURE_REPLACE_LOG=1 asks for the identification log. Guest memory, texture keys, fetch constants and every
guest-visible layout are unchanged: after the cache (re)loads a DXT base level, its bytes are hashed (only for a
listed format and size) and a listed identity samples a larger host texture through its own SRV, with the sampler's
LOD window shifted by log2(scale). See tools/g6p202_texture_replace.h and tools/g6p202_texture_replace_d3d12.h.

Edits (anchored on lines no earlier patch contains; replayed last in tools/build_milestone8.bat):
- pipeline/texture/cache.{h,cpp}: a virtual hook after a committed base load.
- d3d12/texture_cache.h: forward declarations, the SRV-key replacement id, a 3-bit sampler LOD shift, per-texture
  replacement and wait state, the manager.
- d3d12/texture_cache.cpp: init / teardown, the hook (identity + attach), pump (copies + barrier) and collect
  (budget, deferred release), descriptor creation for replacements, SRV-key comparison, sampler LOD window.
- src/graphics/CMakeLists.txt: the vendored stb include directory for rexgpu-xenos (PNG decode).
Installs tools/g6p202_texture_replace.h and tools/g6p202_texture_replace_d3d12.h to include/rex/.
"""
from pathlib import Path
import shutil
import subprocess

from m8_runtime_patch import SDK, patch_once

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ("g6p202_texture_replace.h", "g6p202_texture_replace_d3d12.h")

BASE_H = 'include/rex/graphics/pipeline/texture/cache.h'
BASE_CPP = 'src/graphics/pipeline/texture/cache.cpp'
D3D_H = 'include/rex/graphics/d3d12/texture_cache.h'
D3D_CPP = 'src/graphics/d3d12/texture_cache.cpp'
CMAKE = 'src/graphics/CMakeLists.txt'
SHM_H = 'include/rex/graphics/shared_memory.h'
# The CPU view of guest memory for the base-level hash (SharedMemory keeps memory() protected).
SHM_H_EDITS = [(
    ' protected:\n'
    '  SharedMemory(memory::Memory& memory);\n',
    '  // G6-P202 (D-428): read-only use by the texture replacement hash (guest bytes of a loaded base level).\n'
    '  memory::Memory& g6p202_memory() const { return memory_; }\n'
    '\n'
    ' protected:\n'
    '  SharedMemory(memory::Memory& memory);\n',
)]

BASE_H_EDITS = [(
    '  virtual bool LoadTextureDataFromResidentMemoryImpl(Texture& texture, bool load_base,\n'
    '                                                     bool load_mips) = 0;\n',
    '  virtual bool LoadTextureDataFromResidentMemoryImpl(Texture& texture, bool load_base,\n'
    '                                                     bool load_mips) = 0;\n'
    '  // G6-P202 (D-428): called after a base level was loaded and watched (host-side texture replacement).\n'
    '  virtual void G6P202OnBaseLoaded(Texture& /*texture*/) {}\n',
)]

BASE_CPP_EDITS = [(
    '  texture.MakeUpToDateAndWatch(global_critical_region_.Acquire());\n'
    '  texture.LogAction("Loaded");\n',
    '  texture.MakeUpToDateAndWatch(global_critical_region_.Acquire());\n'
    '  texture.LogAction("Loaded");\n'
    '  if (pending_load.load_base) {\n'
    '    G6P202OnBaseLoaded(texture);  // G6-P202 (D-428)\n'
    '  }\n',
)]

D3D_H_EDITS = [
    ('#include <rex/ui/d3d12/d3d12_provider.h>\n',
     '#include <rex/ui/d3d12/d3d12_provider.h>\n'
     '\n'
     '#include <unordered_set>\n'
     '\n'
     '// G6-P202 (D-428): host-side texture replacement (rex/g6p202_texture_replace_d3d12.h, included by the .cpp).\n'
     'namespace r3hd_texrepl {\n'
     'struct Replacement;\n'
     'class Manager;\n'
     '}  // namespace r3hd_texrepl\n'),
    ('    TextureKey key;\n'
     '    uint32_t host_swizzle;\n'
     '    uint8_t swizzled_signs;\n'
     '  };\n',
     '    TextureKey key;\n'
     '    uint32_t host_swizzle;\n'
     '    uint8_t swizzled_signs;\n'
     '    // G6-P202 (D-428): the bound replacement (0 = the guest texture), so a picture becoming ready or going away\n'
     '    // rewrites the descriptors even though the texture key is the same.\n'
     '    uint32_t g6p202_replacement_id;\n'
     '  };\n'),
    ('      uint32_t mip_base_map : 1;            // 22\n',
     '      uint32_t mip_base_map : 1;            // 22\n'
     '      // G6-P202 (D-428): log2 of a bound replacement\'s scale; moves the LOD window (WriteSampler).\n'
     '      uint32_t g6p202_lod_shift : 3;        // 25\n'),
    ('      srv_descriptors_.emplace(descriptor_key, descriptor_index);\n'
     '    }\n'
     '\n'
     '   private:\n'
     '    Microsoft::WRL::ComPtr<ID3D12Resource> resource_;\n'
     '    D3D12_RESOURCE_STATES resource_state_;\n',
     '      srv_descriptors_.emplace(descriptor_key, descriptor_index);\n'
     '    }\n'
     '\n'
     '    // G6-P202 (D-428): the replacement sampled instead of this texture (its base bytes have a listed identity),\n'
     '    // or the identity whose picture is still being prepared.\n'
     '    std::shared_ptr<r3hd_texrepl::Replacement> g6p202_replacement;\n'
     '    bool g6p202_waiting = false;\n'
     '    uint8_t g6p202_wait_format = 0;\n'
     '    uint32_t g6p202_wait_width = 0, g6p202_wait_height = 0;\n'
     '    uint64_t g6p202_wait_hash = 0;\n'
     '    // G6-P203 (D-429): the wait_* fields also keep a listed identity while no replacement is attached (refused\n'
     '    // for room, or detached while unused); a bound texture asks again once per retry epoch.\n'
     '    bool g6p202_listed = false;\n'
     '    uint32_t g6p202_epoch = 0;\n'
     '\n'
     '   private:\n'
     '    Microsoft::WRL::ComPtr<ID3D12Resource> resource_;\n'
     '    D3D12_RESOURCE_STATES resource_state_;\n'),
    ('  void UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) override;\n'
     '\n'
     ' private:\n',
     '  void UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) override;\n'
     '\n'
     '  void G6P202OnBaseLoaded(Texture& texture) override;  // G6-P202 (D-428)\n'
     '\n'
     ' private:\n'),
    ('  void ReleaseTextureDescriptor(uint32_t descriptor_index);\n'
     '  D3D12_CPU_DESCRIPTOR_HANDLE GetTextureDescriptorCPUHandle(uint32_t descriptor_index) const;\n',
     '  void ReleaseTextureDescriptor(uint32_t descriptor_index);\n'
     '  D3D12_CPU_DESCRIPTOR_HANDLE GetTextureDescriptorCPUHandle(uint32_t descriptor_index) const;\n'
     '\n'
     '  // G6-P202 (D-428): host-side texture replacement.\n'
     '  uint32_t G6P202ReplacementId(const TextureBinding* binding) const;\n'
     '  void G6P202Pump();\n'
     '  std::unique_ptr<r3hd_texrepl::Manager> g6p202_;\n'
     '  std::unordered_set<D3D12Texture*> g6p202_waiting_;\n'
     '  bool g6p202_rebind_ = false;\n'
     '  uint64_t g6p202_frame_ = 0;\n'
     '  // G6-P203 (D-429): textures holding a replacement (stale detach under budget pressure) and retries.\n'
     '  std::unordered_set<D3D12Texture*> g6p202_attached_;\n'
     '  void G6P202Attach(D3D12Texture& texture, std::shared_ptr<r3hd_texrepl::Replacement> replacement);\n'
     '  void G6P202Retry(D3D12Texture& texture);\n'
     '  void G6P202DetachStale();\n'),
]

D3D_CPP_EDITS = [
    ('#include <rex/ui/d3d12/d3d12_upload_buffer_pool.h>\n',
     '#include <rex/ui/d3d12/d3d12_upload_buffer_pool.h>\n'
     '#include <rex/g6p202_texture_replace_d3d12.h>  // G6-P202 (D-428)\n'),
    # Teardown: textures drop their references first, then the replacements return their descriptors.
    ('  // While the texture descriptor cache still exists (referenced by\n'
     '  // ~D3D12Texture), destroy all textures.\n'
     '  DestroyAllTextures(true);\n',
     '  // While the texture descriptor cache still exists (referenced by\n'
     '  // ~D3D12Texture), destroy all textures.\n'
     '  DestroyAllTextures(true);\n'
     '  // G6-P202 (D-428): then every replacement returns its descriptors (the GPU is idle at destruction).\n'
     '  g6p202_waiting_.clear();\n'
     '  if (g6p202_) {\n'
     '    g6p202_->ReleaseAll([this](uint32_t index) { ReleaseTextureDescriptor(index); });\n'
     '    g6p202_.reset();\n'
     '  }\n'),
    ('bool D3D12TextureCache::Initialize() {\n'
     '  const ui::d3d12::D3D12Provider& provider = command_processor_.GetD3D12Provider();\n'
     '  ID3D12Device* device = provider.GetDevice();\n',
     'bool D3D12TextureCache::Initialize() {\n'
     '  const ui::d3d12::D3D12Provider& provider = command_processor_.GetD3D12Provider();\n'
     '  ID3D12Device* device = provider.GetDevice();\n'
     '\n'
     '  // G6-P202 (D-428): off unless R3HD_TEXTURE_REPLACE / R3HD_TEXTURE_REPLACE_LOG; one manifest read here.\n'
     '  g6p202_ = std::make_unique<r3hd_texrepl::Manager>();\n'
     '  g6p202_->Init(device, [](const char* line) { REXGPU_INFO("{}", line); });\n'),
    ('void D3D12TextureCache::ClearCache() {\n'
     '  TextureCache::ClearCache();\n',
     'void D3D12TextureCache::ClearCache() {\n'
     '  TextureCache::ClearCache();\n'
     '  // G6-P202 (D-428): the descriptor cache goes away below; replacements make new views on their next use.\n'
     '  if (g6p202_) {\n'
     '    g6p202_->ForgetDescriptors([this](uint32_t index) { ReleaseTextureDescriptor(index); });\n'
     '  }\n'
     '  g6p202_waiting_.clear();\n'),
    ('  std::memset(unsupported_format_features_used_, 0, sizeof(unsupported_format_features_used_));\n',
     '  std::memset(unsupported_format_features_used_, 0, sizeof(unsupported_format_features_used_));\n'
     '\n'
     '  // G6-P202 (D-428): release finished upload buffers, keep resident replacements inside the budget.\n'
     '  if (g6p202_ && g6p202_->enabled()) {\n'
     '    ++g6p202_frame_;\n'
     '    g6p202_->Collect(command_processor_.GetCompletedSubmission(),\n'
     '                     [this](uint32_t index) { ReleaseTextureDescriptor(index); });\n'
     '    if (g6p202_->TakeDetachRequest()) {  // G6-P203 (D-429)\n'
     '      G6P202DetachStale();\n'
     '    }\n'
     '    g6p202_->MaybeLogStats(g6p202_frame_);\n'
     '  }\n'),
    ('  TextureCache::RequestTextures(used_texture_mask);\n'
     '\n'
     '  // Pre-create 3D-as-2D wrappers before draw setup.',
     '  // G6-P202 (D-428): pictures prepared by the worker are copied in this submission and attached to waiting\n'
     '  // textures (one atomic load per call otherwise).\n'
     '  if (g6p202_ && g6p202_->HasPrepared()) {\n'
     '    G6P202Pump();\n'
     '  }\n'
     '\n'
     '  TextureCache::RequestTextures(used_texture_mask);\n'
     '\n'
     '  // G6-P203 (D-429): a bound texture whose listed identity has no replacement asks again once per retry epoch\n'
     '  // (no hashing; an integer comparison per bound texture otherwise).\n'
     '  if (g6p202_ && g6p202_->active()) {\n'
     '    uint32_t g6p202_epoch = g6p202_->retry_epoch();\n'
     '    uint32_t retry_mask = used_texture_mask, retry_index;\n'
     '    while (rex::bit_scan_forward(retry_mask, &retry_index)) {\n'
     '      retry_mask &= ~(uint32_t(1) << retry_index);\n'
     '      const TextureBinding* retry_binding = GetValidTextureBinding(retry_index);\n'
     '      D3D12Texture* t = retry_binding ? static_cast<D3D12Texture*>(retry_binding->texture) : nullptr;\n'
     '      if (t && t->g6p202_listed && !t->g6p202_replacement && t->g6p202_epoch != g6p202_epoch) {\n'
     '        t->g6p202_epoch = g6p202_epoch;\n'
     '        G6P202Retry(*t);\n'
     '      }\n'
     '    }\n'
     '  }\n'
     '\n'
     '  // G6-P202 (D-428): a load in this request gained or lost a replacement: rewrite the used descriptors.\n'
     '  if (g6p202_rebind_) {\n'
     '    g6p202_rebind_ = false;\n'
     '    UpdateTextureBindingsImpl(used_texture_mask);\n'
     '  }\n'
     '\n'
     '  // Pre-create 3D-as-2D wrappers before draw setup.'),
    ('      // Will be referenced by the command list, so mark as used.\n'
     '      binding_texture->MarkAsUsed();\n',
     '      // Will be referenced by the command list, so mark as used.\n'
     '      binding_texture->MarkAsUsed();\n'
     '      if (binding_texture->g6p202_replacement) {  // G6-P202 (D-428): kept until this submission completes\n'
     '        binding_texture->g6p202_replacement->last_used_submission =\n'
     '            command_processor_.GetCurrentSubmission();\n'
     '        binding_texture->g6p202_replacement->last_used_frame = g6p202_frame_;\n'
     '      }\n'),
    # SRV keys: the replacement id takes part.
    ('    if (key.key != binding->key || key.host_swizzle != binding->host_swizzle ||\n'
     '        key.swizzled_signs != binding->swizzled_signs) {\n'
     '      return false;\n'
     '    }\n',
     '    if (key.key != binding->key || key.host_swizzle != binding->host_swizzle ||\n'
     '        key.swizzled_signs != binding->swizzled_signs ||\n'
     '        key.g6p202_replacement_id != G6P202ReplacementId(binding)) {\n'
     '      return false;\n'
     '    }\n'),
    ('      key.key.MakeInvalid();\n'
     '      key.host_swizzle = xenos::XE_GPU_TEXTURE_SWIZZLE_0000;\n'
     '      key.swizzled_signs = kSwizzledSignsUnsigned;\n'
     '      continue;\n'
     '    }\n'
     '    key.key = binding->key;\n'
     '    key.host_swizzle = binding->host_swizzle;\n'
     '    key.swizzled_signs = binding->swizzled_signs;\n',
     '      key.key.MakeInvalid();\n'
     '      key.host_swizzle = xenos::XE_GPU_TEXTURE_SWIZZLE_0000;\n'
     '      key.swizzled_signs = kSwizzledSignsUnsigned;\n'
     '      key.g6p202_replacement_id = 0;\n'
     '      continue;\n'
     '    }\n'
     '    key.key = binding->key;\n'
     '    key.host_swizzle = binding->host_swizzle;\n'
     '    key.swizzled_signs = binding->swizzled_signs;\n'
     '    key.g6p202_replacement_id = G6P202ReplacementId(binding);\n'),
    # Sampler: the bound replacement's scale moves the LOD window.
    ('  parameters.mip_base_map = mip_base_map;\n'
     '\n'
     '  return parameters;\n',
     '  parameters.mip_base_map = mip_base_map;\n'
     '\n'
     '  // G6-P202 (D-428): a replacement\'s level log2(scale) has the guest base size.\n'
     '  if (g6p202_ && g6p202_->active()) {\n'
     '    const TextureBinding* texture_binding = GetValidTextureBinding(binding.fetch_constant);\n'
     '    const D3D12Texture* bound =\n'
     '        texture_binding ? static_cast<const D3D12Texture*>(texture_binding->texture) : nullptr;\n'
     '    if (bound && bound->g6p202_replacement) {\n'
     '      parameters.g6p202_lod_shift = bound->g6p202_replacement->scale_log2;\n'
     '    }\n'
     '  }\n'
     '\n'
     '  return parameters;\n'),
    ('  ID3D12Device* device = command_processor_.GetD3D12Provider().GetDevice();\n'
     '  device->CreateSampler(&desc, handle);\n',
     '  if (parameters.g6p202_lod_shift) {  // G6-P202 (D-428): guest level L is replacement level L + shift\n'
     '    uint32_t shift = parameters.g6p202_lod_shift;\n'
     '    desc.MinLOD = float(r3hd_texrepl::ShiftedMinLevel(parameters.mip_min_level, shift));\n'
     '    if (parameters.mip_base_map) {\n'
     '      desc.MaxLOD = float(parameters.mip_min_level + shift);\n'
     '      if (parameters.aniso_filter == xenos::AnisoFilter::kDisabled) {\n'
     '        desc.MaxLOD += 0.25f;\n'
     '      }\n'
     '    }\n'
     '  }\n'
     '  ID3D12Device* device = command_processor_.GetD3D12Provider().GetDevice();\n'
     '  device->CreateSampler(&desc, handle);\n'),
    # ~D3D12Texture: leave the waiting set.
    ('D3D12TextureCache::D3D12Texture::~D3D12Texture() {\n'
     '  auto& d3d12_texture_cache = static_cast<D3D12TextureCache&>(texture_cache());\n',
     'D3D12TextureCache::D3D12Texture::~D3D12Texture() {\n'
     '  auto& d3d12_texture_cache = static_cast<D3D12TextureCache&>(texture_cache());\n'
     '  if (g6p202_waiting) {  // G6-P202 (D-428)\n'
     '    d3d12_texture_cache.g6p202_waiting_.erase(this);\n'
     '  }\n'
     '  if (g6p202_replacement) {  // G6-P203 (D-429)\n'
     '    d3d12_texture_cache.g6p202_attached_.erase(this);\n'
     '  }\n'),
    # Descriptors: a replacement has its own views (unsigned 2D only).
    ('  // Try to find an existing descriptor.\n'
     '  uint32_t existing_descriptor_index = texture.GetSRVDescriptorIndex(descriptor_key);\n',
     '  // G6-P202 (D-428): a bound replacement is viewed instead of the guest texture (unsigned 2D only).\n'
     '  r3hd_texrepl::Replacement* g6p202_view = nullptr;\n'
     '  uint32_t g6p202_view_levels = 0, g6p202_view_key = 0;\n'
     '  if (texture.g6p202_replacement && !is_signed && dimension == xenos::DataDimension::k2DOrStacked &&\n'
     '      texture.key().dimension == xenos::DataDimension::k2DOrStacked) {\n'
     '    g6p202_view = texture.g6p202_replacement.get();\n'
     '    g6p202_view_levels = r3hd_texrepl::ViewLevels(texture.key().mip_max_level + 1, g6p202_view->scale_log2,\n'
     '                                                  g6p202_view->image_levels);\n'
     '    g6p202_view_key = (host_swizzle << 4) | g6p202_view_levels;\n'
     '    auto found = g6p202_view->srv.find(g6p202_view_key);\n'
     '    if (found != g6p202_view->srv.end()) {\n'
     '      return found->second;\n'
     '    }\n'
     '  }\n'
     '\n'
     '  // Try to find an existing descriptor.\n'
     '  uint32_t existing_descriptor_index = g6p202_view ? UINT32_MAX : texture.GetSRVDescriptorIndex(descriptor_key);\n'),
    ('  desc.Shader4ComponentMapping =\n'
     '      host_swizzle | D3D12_SHADER_COMPONENT_MAPPING_ALWAYS_SET_BIT_AVOIDING_ZEROMEM_MISTAKES;\n'
     '\n'
     '  ID3D12Device* device = command_processor_.GetD3D12Provider().GetDevice();\n'
     '  uint32_t descriptor_index;\n',
     '  if (g6p202_view) {  // G6-P202 (D-428)\n'
     '    desc.Format = g6p202_view->format;\n'
     '    desc.Texture2DArray.MostDetailedMip = 0;\n'
     '    desc.Texture2DArray.MipLevels = g6p202_view_levels;\n'
     '    desc.Texture2DArray.FirstArraySlice = 0;\n'
     '    desc.Texture2DArray.ArraySize = 1;\n'
     '    resource_for_view = g6p202_view->resource.Get();\n'
     '  }\n'
     '  desc.Shader4ComponentMapping =\n'
     '      host_swizzle | D3D12_SHADER_COMPONENT_MAPPING_ALWAYS_SET_BIT_AVOIDING_ZEROMEM_MISTAKES;\n'
     '\n'
     '  ID3D12Device* device = command_processor_.GetD3D12Provider().GetDevice();\n'
     '  uint32_t descriptor_index;\n'),
    ('  device->CreateShaderResourceView(resource_for_view, &desc,\n'
     '                                   GetTextureDescriptorCPUHandle(descriptor_index));\n'
     '  texture.AddSRVDescriptorIndex(descriptor_key, descriptor_index);\n'
     '  return descriptor_index;\n'
     '}\n',
     '  device->CreateShaderResourceView(resource_for_view, &desc,\n'
     '                                   GetTextureDescriptorCPUHandle(descriptor_index));\n'
     '  if (g6p202_view) {  // G6-P202 (D-428): owned by the replacement, released when it leaves residency\n'
     '    g6p202_view->srv.emplace(g6p202_view_key, descriptor_index);\n'
     '  } else {\n'
     '    texture.AddSRVDescriptorIndex(descriptor_key, descriptor_index);\n'
     '  }\n'
     '  return descriptor_index;\n'
     '}\n'),
    ('void D3D12TextureCache::ReleaseTextureDescriptor(uint32_t descriptor_index) {\n',
     '// G6-P202 (D-428) -------------------------------------------------------------------------------------------\n'
     '\n'
     'uint32_t D3D12TextureCache::G6P202ReplacementId(const TextureBinding* binding) const {\n'
     '  const D3D12Texture* texture = binding ? static_cast<const D3D12Texture*>(binding->texture) : nullptr;\n'
     '  return texture && texture->g6p202_replacement ? texture->g6p202_replacement->id : 0;\n'
     '}\n'
     '\n'
     'void D3D12TextureCache::G6P202OnBaseLoaded(Texture& texture) {\n'
     '  if (!g6p202_ || !g6p202_->enabled()) {\n'
     '    return;\n'
     '  }\n'
     '  auto& d3d12_texture = static_cast<D3D12Texture&>(texture);\n'
     '  // The bytes changed: forget the previous identity.\n'
     '  d3d12_texture.g6p202_listed = false;\n'
     '  if (d3d12_texture.g6p202_replacement) {\n'
     '    d3d12_texture.g6p202_replacement.reset();\n'
     '    g6p202_attached_.erase(&d3d12_texture);\n'
     '    g6p202_rebind_ = true;\n'
     '  }\n'
     '  if (d3d12_texture.g6p202_waiting) {\n'
     '    g6p202_waiting_.erase(&d3d12_texture);\n'
     '    d3d12_texture.g6p202_waiting = false;\n'
     '  }\n'
     '  TextureKey key = texture.key();\n'
     '  r3hd_texrepl::GuestFormat format;\n'
     '  switch (key.format) {\n'
     '    case xenos::TextureFormat::k_DXT1:\n'
     '      format = r3hd_texrepl::GuestFormat::kDXT1;\n'
     '      break;\n'
     '    case xenos::TextureFormat::k_DXT2_3:\n'
     '      format = r3hd_texrepl::GuestFormat::kDXT3;\n'
     '      break;\n'
     '    case xenos::TextureFormat::k_DXT4_5:\n'
     '      format = r3hd_texrepl::GuestFormat::kDXT5;\n'
     '      break;\n'
     '    default:\n'
     '      return;\n'
     '  }\n'
     '  if (key.dimension != xenos::DataDimension::k2DOrStacked || key.GetDepthOrArraySize() != 1 ||\n'
     '      key.scaled_resolve || key.signed_separate) {\n'
     '    return;\n'
     '  }\n'
     '  uint32_t width = key.GetWidth(), height = key.GetHeight();\n'
     '  if (!g6p202_->Wants(format, width, height)) {\n'
     '    return;\n'
     '  }\n'
     '  uint32_t base_size = texture.GetGuestBaseSize();\n'
     '  const uint8_t* base = shared_memory().g6p202_memory().TranslatePhysical<const uint8_t*>(key.base_page << 12);\n'
     '  auto hash_start = std::chrono::steady_clock::now();\n'
     '  r3hd_texrepl::Key identity;\n'
     '  identity.hash = r3hd_texrepl::HashGuestBase(base, base_size);\n'
     '  identity.width = width;\n'
     '  identity.height = height;\n'
     '  identity.format = format;\n'
     '  uint64_t hash_us = uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(\n'
     '                                  std::chrono::steady_clock::now() - hash_start)\n'
     '                                  .count());\n'
     '  char detail[160];\n'
     '  std::snprintf(detail, sizeof(detail), "base_size=%u pitch=%u tiled=%u packed=%u endian=%u", base_size,\n'
     '                uint32_t(key.pitch), uint32_t(key.tiled), uint32_t(key.packed_mips),\n'
     '                uint32_t(key.endianness));\n'
     '  bool pending = false, listed = false;\n'
     '  std::shared_ptr<r3hd_texrepl::Replacement> replacement =\n'
     '      g6p202_->OnBaseLoaded(identity, key.mip_max_level + 1, hash_us, &pending, detail, &listed);\n'
     '  if (listed) {  // G6-P203 (D-429): kept for retries while no replacement is attached\n'
     '    d3d12_texture.g6p202_listed = true;\n'
     '    d3d12_texture.g6p202_epoch = g6p202_->retry_epoch();\n'
     '    d3d12_texture.g6p202_wait_format = uint8_t(format);\n'
     '    d3d12_texture.g6p202_wait_width = width;\n'
     '    d3d12_texture.g6p202_wait_height = height;\n'
     '    d3d12_texture.g6p202_wait_hash = identity.hash;\n'
     '  }\n'
     '  if (replacement) {\n'
     '    G6P202Attach(d3d12_texture, std::move(replacement));\n'
     '  } else if (pending) {\n'
     '    d3d12_texture.g6p202_waiting = true;\n'
     '    g6p202_waiting_.insert(&d3d12_texture);\n'
     '  }\n'
     '}\n'
     '\n'
     '// G6-P203 (D-429): attach (render thread); the attached set lets G6P202DetachStale find held replacements.\n'
     'void D3D12TextureCache::G6P202Attach(D3D12Texture& texture,\n'
     '                                     std::shared_ptr<r3hd_texrepl::Replacement> replacement) {\n'
     '  texture.g6p202_replacement = std::move(replacement);\n'
     '  g6p202_attached_.insert(&texture);\n'
     '  if (texture.g6p202_waiting) {\n'
     '    g6p202_waiting_.erase(&texture);\n'
     '    texture.g6p202_waiting = false;\n'
     '  }\n'
     '  g6p202_rebind_ = true;\n'
     '}\n'
     '\n'
     '// G6-P203 (D-429): a listed identity without a replacement asks again (no hashing).\n'
     'void D3D12TextureCache::G6P202Retry(D3D12Texture& texture) {\n'
     '  r3hd_texrepl::Key identity;\n'
     '  identity.hash = texture.g6p202_wait_hash;\n'
     '  identity.width = texture.g6p202_wait_width;\n'
     '  identity.height = texture.g6p202_wait_height;\n'
     '  identity.format = r3hd_texrepl::GuestFormat(texture.g6p202_wait_format);\n'
     '  bool pending = false;\n'
     '  std::shared_ptr<r3hd_texrepl::Replacement> replacement = g6p202_->Retry(identity, &pending);\n'
     '  if (replacement) {\n'
     '    G6P202Attach(texture, std::move(replacement));\n'
     '  } else if (pending && !texture.g6p202_waiting) {\n'
     '    texture.g6p202_waiting = true;\n'
     '    g6p202_waiting_.insert(&texture);\n'
     '  }\n'
     '}\n'
     '\n'
     '// G6-P203 (D-429): under budget pressure with nothing unheld to evict, textures let go of replacements they\n'
     '// have not drawn for kStaleFrames and the GPU finished with; the next Collect evicts them. A detached texture\n'
     '// keeps its identity and asks again in a later retry epoch when it is drawn.\n'
     'void D3D12TextureCache::G6P202DetachStale() {\n'
     '  uint64_t completed = command_processor_.GetCompletedSubmission();\n'
     '  uint32_t detached = 0;\n'
     '  for (auto it = g6p202_attached_.begin(); it != g6p202_attached_.end();) {\n'
     '    D3D12Texture* texture = *it;\n'
     '    const r3hd_texrepl::Replacement* r = texture->g6p202_replacement.get();\n'
     '    if (!r) {\n'
     '      it = g6p202_attached_.erase(it);\n'
     '      continue;\n'
     '    }\n'
     '    if (r->last_used_frame + r3hd_texrepl::Manager::kStaleFrames <= g6p202_frame_ &&\n'
     '        r->last_used_submission <= completed) {\n'
     '      texture->g6p202_replacement.reset();\n'
     '      texture->g6p202_epoch = g6p202_->retry_epoch();\n'
     '      it = g6p202_attached_.erase(it);\n'
     '      ++detached;\n'
     '    } else {\n'
     '      ++it;\n'
     '    }\n'
     '  }\n'
     '  if (detached) {\n'
     '    g6p202_->NoteDetached(detached);\n'
     '    g6p202_rebind_ = true;\n'
     '  }\n'
     '}\n'
     '\n'
     'void D3D12TextureCache::G6P202Pump() {\n'
     '  DeferredCommandList& command_list = command_processor_.GetDeferredCommandList();\n'
     '  uint32_t ready = g6p202_->Pump(\n'
     '      command_processor_.GetCurrentSubmission(), g6p202_frame_,\n'
     '      [&](ID3D12Resource* texture, ID3D12Resource* upload,\n'
     '          const D3D12_PLACED_SUBRESOURCE_FOOTPRINT* footprints, uint32_t count) {\n'
     '        for (uint32_t i = 0; i < count; ++i) {\n'
     '          D3D12_TEXTURE_COPY_LOCATION dst = {};\n'
     '          dst.pResource = texture;\n'
     '          dst.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;\n'
     '          dst.SubresourceIndex = i;\n'
     '          D3D12_TEXTURE_COPY_LOCATION src = {};\n'
     '          src.pResource = upload;\n'
     '          src.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;\n'
     '          src.PlacedFootprint = footprints[i];\n'
     '          command_list.D3DCopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);\n'
     '        }\n'
     '        command_processor_.PushTransitionBarrier(\n'
     '            texture, D3D12_RESOURCE_STATE_COPY_DEST,\n'
     '            D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE | D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);\n'
     '      });\n'
     '  if (!ready || g6p202_waiting_.empty()) {\n'
     '    return;\n'
     '  }\n'
     '  bool attached = false;\n'
     '  for (auto it = g6p202_waiting_.begin(); it != g6p202_waiting_.end();) {\n'
     '    D3D12Texture* texture = *it;\n'
     '    r3hd_texrepl::Key identity;\n'
     '    identity.hash = texture->g6p202_wait_hash;\n'
     '    identity.width = texture->g6p202_wait_width;\n'
     '    identity.height = texture->g6p202_wait_height;\n'
     '    identity.format = r3hd_texrepl::GuestFormat(texture->g6p202_wait_format);\n'
     '    std::shared_ptr<r3hd_texrepl::Replacement> replacement = g6p202_->FindResident(identity);\n'
     '    if (replacement) {\n'
     '      texture->g6p202_replacement = std::move(replacement);\n'
     '      g6p202_attached_.insert(texture);  // G6-P203 (D-429)\n'
     '      texture->g6p202_waiting = false;\n'
     '      it = g6p202_waiting_.erase(it);\n'
     '      attached = true;\n'
     '    } else {\n'
     '      ++it;\n'
     '    }\n'
     '  }\n'
     '  if (attached) {\n'
     '    ResetTextureBindings();\n'
     '  }\n'
     '}\n'
     '\n'
     'void D3D12TextureCache::ReleaseTextureDescriptor(uint32_t descriptor_index) {\n'),
]

CMAKE_EDITS = [(
    'target_link_libraries(rexgpu-xenos PRIVATE\n'
    '    rexruntime\n'
    '    xxHash::xxhash\n'
    ')\n',
    'target_link_libraries(rexgpu-xenos PRIVATE\n'
    '    rexruntime\n'
    '    xxHash::xxhash\n'
    ')\n'
    '# G6-P202 (D-428): stb_image (vendored) for replacement pictures; compiled privately in texture_cache.cpp.\n'
    'target_include_directories(rexgpu-xenos PRIVATE ${REXGLUE_ROOT}/thirdparty/stb)\n',
)]


def patch_owned(rel, edits):
    """G6-P203 (D-429): a header only this patch edits (shared_memory.h; no reset step restores include/) is rebuilt
    from the pinned SDK file each replay, so a revised insert never meets the previous one; written only when the
    result differs. The texture cache headers and texture_cache.cpp are also edited by g6p89 / m24: patch_once."""
    text = subprocess.check_output(['git', '-C', str(SDK), 'show', 'HEAD:' + rel]).decode().replace('\r\n', '\n')
    for before, after in edits:
        assert text.count(before) == 1, (rel, before[:60], text.count(before))
        text = text.replace(before, after)
    path = SDK / rel
    if path.read_text() != text:
        path.write_text(text)
        print('patched', rel)


def main():
    for name in HEADERS:
        dst = SDK / 'include' / 'rex' / name
        src = ROOT / 'tools' / name
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            shutil.copyfile(src, dst)
            print('installed', dst.relative_to(SDK))
    patch_once(BASE_H, BASE_H_EDITS)
    patch_once(BASE_CPP, BASE_CPP_EDITS)
    patch_once(D3D_H, D3D_H_EDITS)
    patch_once(D3D_CPP, D3D_CPP_EDITS)
    patch_once(CMAKE, CMAKE_EDITS)
    patch_owned(SHM_H, SHM_H_EDITS)


if __name__ == '__main__':
    main()
