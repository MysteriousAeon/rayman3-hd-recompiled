// See title_shaders.h.
#include "title_shaders.h"

#include <cstdlib>
#include <cstring>

#include "gpu_backend.h"
#include "platform.h"

#ifdef R3NR_EMBED_TITLE_SHADERS
#include "game_blobs.inc"
#include "shaders/r3RedPs.hlsl.dxil.h"
#include "shaders/r3ShadowApply.hlsl.dxil.h"
#endif

namespace r3plume {
namespace {

std::filesystem::path g_packPath;

#ifdef R3NR_EMBED_TITLE_SHADERS
#define R3_UCODE
#include "game_shaders.inc"
#undef R3_UCODE
// tools/r3hd_release_audit.py looks for this text: a program with the title's shaders in it is for its builder alone.
const volatile char kEmbeddedMark[] = "R3PLUME private build: shaders of the title are built in";

TitleShaderSet BuiltIn() {
  TitleShaderSet s;
  if (!kEmbeddedMark[0]) return s;  // keeps the text in the program
#define R3VS(n, uc, ucs, blob, bs, skip) TitleShader{n, uc, ucs, {blob, bs}, skip}
  s.vs = {
#include "game_shaders.inc"
  };
#undef R3VS
#define R3PS(n, uc, ucs, blob, bs, mask) TitleShader{n, uc, ucs, {blob, bs}, mask}
  s.ps = {
#include "game_shaders.inc"
  };
#undef R3PS
  s.shadowApply = {r3ShadowApplyBlobDXIL, sizeof(r3ShadowApplyBlobDXIL)};
  s.red = {r3RedPsBlobDXIL, sizeof(r3RedPsBlobDXIL)};
  return s;
}
#endif

TitleShaderSet FromPack() {
  TitleShaderSet s;
  const ShaderPack& pack = Pack();
  if (!pack.problem.empty()) {
    s.error = std::string(PackAdvice(pack.problem)) + ": " + g_packPath.string();
    return s;
  }
  for (const PackShader& p : pack.shaders) {
    const ShaderCode c{p.code, p.codeSize};
    if (p.kind == 0) s.vs.push_back({p.name, p.ucode, p.ucodeSize, c, p.extra});
    else if (p.kind == 1) s.ps.push_back({p.name, p.ucode, p.ucodeSize, c, p.extra});
    else if (!std::strcmp(p.name, "r3_shadow_apply")) s.shadowApply = c;
    else if (!std::strcmp(p.name, "r3_red")) s.red = c;
  }
  return s;
}

}  // namespace

void SetPackPath(const std::filesystem::path& path) { g_packPath = path; }

const ShaderPack& Pack() {
  static const ShaderPack pack = [] {
    if (g_packPath.empty()) g_packPath = platform::CacheFolder() / "native_renderer_shaders.bin";
    return ReadShaderPack(platform::Open(g_packPath, "rb"));
  }();
  return pack;
}

const TitleShaderSet& TitleShaders() {
#ifdef R3NR_EMBED_TITLE_SHADERS
  static const TitleShaderSet set = UseVulkan() ? FromPack() : BuiltIn();
#else
  static const TitleShaderSet set = FromPack();
#endif
  return set;
}

}  // namespace r3plume
