// G6-P272 (D-501): how a picture that is smaller than the window is enlarged. Installed as include/rex/r3hd_upscale.h by
// tools/r3hd_upscale_patch.py.
//
//   R3HD_UPSCALE = smooth | sharp | very_sharp (default smooth: the presenter's bilinear stretch, as before; live).
//       The other two: AMD FidelityFX Super Resolution 1, two passes over one picture, whose shaders the pinned SDK
//       carries but leaves out of its build. EASU enlarges: a 12-texel Lanczos kernel, turned and stretched along the edge
//       it finds, held between the four nearest texels. RCAS then sharpens with the four neighbours, as far as none is
//       passed; its strength is given in halvings: 1 for sharp, 0.2 (the SDK's own) for very_sharp. Measured against a
//       picture drawn at twice the size (G6-P274, D-503): the first is nearer to it than any other tried, the second has
//       more contrast between neighbours than the real one. Only while the picture is really enlarged: a picture that
//       fits the window or is larger is shown as before.
#pragma once
#include <rex/r3hd_live.h>

namespace r3hd_upscale {

// How far RCAS is held back, in halvings; negative: the plain stretch.
inline float Reduction() {
  static r3hd_live::Cached<float> now;
  return now.Get([] {
    const std::string wanted = r3hd_live::Env("R3HD_UPSCALE").text();
    return wanted == "sharp" ? 1.0f : wanted == "very_sharp" ? 0.2f : -1.0f;
  });
}

}  // namespace r3hd_upscale
