#pragma once
// G6-P245 (D-468): which pixels of the finished picture are the title's HUD, for Frame Generation.
//
// The title draws the world, smooths its edges in three full-screen passes and then draws everything that lies over the
// picture: score, combo, health, subtitles, prompts, panels, the pause menu. The last smoothing pass replaces every pixel;
// what follows is blended with "source alpha, one minus source alpha" for colour and alpha alike. So when that one pass
// leaves 0 in the alpha channel (which nothing reads), the finished picture's alpha says how much was drawn over a pixel.
//
// Only while Frame Generation is on: the pass is drawn with the alpha blend "zero, zero" instead of "one, zero", and the
// pass that applies the display's gamma ramp writes the mask into the two alpha bits of the output (0 none, 1/3 lightly
// over the world, 2/3 strongly, 1 HUD only), where it writes 1 everywhere otherwise. A picture without that smoothing pass (movies, some menus) keeps 1 everywhere;
// the generator takes a picture that is mostly 1 as "not known". Colours are never changed.
#include <cstdint>
#include <cstdlib>
#include <cstring>

#include <rex/r3hd_live.h>

namespace r3hd_hud_mask {

inline constexpr uint64_t kLastSmoothingPass = 0xF796F61CF51A9F47;
// Some levels end with one more full-screen pass that draws the finished picture, HUD included, over itself and would set
// alpha to 1. The HUD's alpha is still there at that moment.
inline constexpr uint64_t kFinalPass = 0xDB19DF80422CD907;
inline constexpr uint32_t kBlendControl0 = 0x2201, kColorMask = 0x2104;
inline constexpr uint32_t kReplace = 0x00010001;           // colour and alpha: one, zero
inline constexpr uint32_t kReplaceClearAlpha = 0x00000001;  // colour: one, zero; alpha: zero, zero

inline bool Wanted() {
  static r3hd_live::Cached<bool> value;
  return value.Get([] {
    const char* off = std::getenv("R3HD_HUD_MASK");  // private test: "off" compares with the generator alone
    return !(off && std::strcmp(off, "off") == 0) && r3hd_live::Env("R3HD_EXP_FRAMEGEN").c_str() != nullptr;
  });
}

// The Vulkan renderer's gamma ramp pass (256 entries) with the mask, compiled by the renderer like its other small
// shaders; the Direct3D 12 one is g6p245_hud_mask.hlsl.
inline constexpr const char* kVkGammaTableSource = R"(#version 450
#extension GL_EXT_samplerless_texture_functions : require
layout(local_size_x = 16, local_size_y = 8, local_size_z = 1) in;
layout(push_constant) uniform Constants { uvec2 size; };
layout(set = 0, binding = 0) uniform textureBuffer ramp;
layout(set = 1, binding = 0) uniform texture2D source;
layout(set = 2, binding = 0, rgb10_a2) writeonly uniform image2D dest;

float mask(float a) { return a < 1.5 / 255.0 ? 0.0 : a < 0.5 ? 1.0 / 3.0 : a < 0.95 ? 2.0 / 3.0 : 1.0; }

void main() {
  ivec2 pixel = ivec2(gl_GlobalInvocationID.xy);
  if (any(greaterThanEqual(uvec2(pixel), size))) return;
  vec4 colour = texelFetch(source, pixel, 0);
  uvec3 i = uvec3(colour.rgb * 255.0 + vec3(0.5));
  imageStore(dest, pixel, vec4(texelFetch(ramp, int(i.r)).b, texelFetch(ramp, int(i.g)).g, texelFetch(ramp, int(i.b)).r,
                               mask(colour.a)));
}
)";

// One per command processor; used by its thread only.
class Frame {
 public:
  // While it lives: the last smoothing pass clears alpha, and a final pass over the finished picture leaves alpha alone.
  // Any other draw, and one of these in a form not expected: unchanged.
  class Draw {
   public:
    Draw(Frame& frame, uint32_t* registers, bool has_shader, uint64_t shader) {
      if (!has_shader || (shader != kLastSmoothingPass && !(frame.known_ && shader == kFinalPass)) || !Wanted() ||
          registers[kBlendControl0] != kReplace || (registers[kColorMask] & 0xF) != 0xF)
        return;
      const bool smoothing = shader == kLastSmoothingPass;
      changed_ = &registers[smoothing ? kBlendControl0 : kColorMask];
      before_ = *changed_;
      *changed_ = smoothing ? kReplaceClearAlpha : before_ & ~8u;
      frame.known_ = true;
    }
    ~Draw() {
      if (changed_) *changed_ = before_;
    }
    Draw(const Draw&) = delete;
    Draw& operator=(const Draw&) = delete;

   private:
    uint32_t* changed_ = nullptr;
    uint32_t before_ = 0;
  };

  // Once at every swap: does the picture's alpha hold the mask?
  bool Take() {
    const bool known = known_;
    known_ = false;
    return known;
  }

 private:
  bool known_ = false;
};

}  // namespace r3hd_hud_mask
