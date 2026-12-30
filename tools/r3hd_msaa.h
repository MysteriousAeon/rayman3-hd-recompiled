// G6-P242: 4x multisampling of the world. Installed into the SDK by tools/g6p242_msaa_patch.py.
//
// What the title does (VERIFIED, draw records of 22 frames from ten scenes): a frame begins with one clear, drawn as
// rectangles into a surface of half the width with 4 samples (a fast clear, the only multisampled draws there are). Then
// all opaque geometry is drawn with one sample a pixel into 1280 x 720 with depth, and colour and depth are copied out.
// Shadow maps follow in other surfaces, then a full-screen pass that shades the copied colour and writes it back together
// with the copied depth, then everything transparent (depth tested, never written), and the next copy. After that come
// the title's own edge smoothing and the interface, without depth; those keep one sample.
//
// What this does: the opaque and the transparent part are drawn into a pair of host targets with 4 samples. At the end of
// each part colour is averaged and depth is taken from one sample into the renderer's own targets, and what follows is as
// before. The transparent part starts from the shaded picture and keeps the 4-sample depth of the opaque part, so a glow
// behind an edge lights the right share of a pixel. The stencil goes back too: the clear sets it to 0, characters mark
// their pixels with 2, and the full-screen pass reads that mark from the copied depth to keep their own shadow off them.
// The title's alpha test (leaves, grass) becomes coverage of the samples. The game's memory, its registers and the copies
// are untouched; anything that does not fit the description above is drawn with one sample.
//
// Policy: when. Pure, shared by both renderers and by the test.
#pragma once
#include <cstdint>
#include <cstring>
#include <rex/r3hd_live.h>

namespace r3hd_msaa {

inline bool ParseOn(const char* v) { return v && std::strcmp(v, "on") == 0; }
inline bool Enabled() {
  static r3hd_live::Cached<bool> value;
  return value.Get([] { return ParseOn(r3hd_live::Env("R3HD_MSAA").c_str()); });
}

struct Draw {
  uint32_t pitch = 0;         // of the surface, in guest pixels
  uint32_t samples = 1;       // the title's own
  uint32_t color_base = 0, depth_base = 0;
  bool color = false;         // writes colour target 0
  bool other_color = false;   // writes another one
  bool depth_test = false, depth_write = false, depth_always = false;
  // The stencil: not used; writes `mark` wherever the draw is visible and compares nothing; or anything else.
  enum class Stencil : uint8_t { kOff, kMark, kOther } stencil = Stencil::kOff;
  uint8_t mark = 0;
};

// The title's state in the terms above. Functions and operations are the console's numbers (7 always; 0 keep, 2 replace).
inline Draw::Stencil StencilUse(bool enable, bool two_sided, uint32_t func, uint32_t fail, uint32_t zpass, uint32_t zfail,
                                uint32_t write_mask) {
  if (!enable) return Draw::Stencil::kOff;
  return !two_sided && func == 7 && fail == 0 && zpass == 2 && zfail == 0 && (write_mask & 0xFF) == 0xFF
             ? Draw::Stencil::kMark : Draw::Stencil::kOther;
}

class Policy {
 public:
  static constexpr uint32_t kWidth = 1280, kHeight = 720;
  // kWorld: start with the colour and depth of the renderer's targets; kBlend: with their colour, the depth is still there.
  enum class Step { kNone, kWorld, kBlend, kStay };
  bool active() const { return phase_ == Phase::kWorld || phase_ == Phase::kBlend; }
  uint8_t mark() const { return mark_; }  // of the frame's part that is active or has just ended; 0: nothing was marked

  // Before every draw. If a part was active and the answer is kNone, the caller stores the samples first.
  Step OnDraw(const Draw& d, bool enabled) {
    if (d.samples == 4 && d.pitch == kWidth / 2 && d.color && d.depth_test && d.depth_write &&
        d.stencil == Draw::Stencil::kMark && d.mark == 0) {
      phase_ = Phase::kCleared; mark_ = 0; color_base_ = d.color_base; depth_base_ = d.depth_base;
      return Step::kNone;
    }
    if (phase_ == Phase::kIdle) return Step::kNone;
    // The clear's second rectangle, and shadow maps: other surfaces, not the end of anything.
    const bool here = d.samples == 1 && d.pitch == kWidth && d.color_base == color_base_ && d.depth_base == depth_base_;
    if (!here && !active() && (phase_ == Phase::kWorldDone || d.samples == 4)) return Step::kNone;

    const bool fits = enabled && here && !d.other_color && d.depth_test && Markable(d);
    Step step = Step::kNone;
    Phase next = Phase::kIdle;
    switch (phase_) {
      case Phase::kCleared:
        if (fits && d.color && d.depth_write) { next = Phase::kWorld; step = Step::kWorld; }
        break;
      case Phase::kWorld:
        if (fits) { next = Phase::kWorld; step = Step::kStay; }
        break;
      case Phase::kWorldDone:  // the shading pass: it writes the depth it has read
        if (fits && d.color && d.depth_write && d.depth_always && d.stencil == Draw::Stencil::kOff) next = Phase::kShaded;
        break;
      case Phase::kShaded:
        if (fits && d.color && !d.depth_write) { next = Phase::kBlend; step = Step::kBlend; }
        break;
      case Phase::kBlend:
        if (fits && !d.depth_write) { next = Phase::kBlend; step = Step::kStay; }
        break;
      case Phase::kIdle: break;
    }
    phase_ = next;
    if (step != Step::kNone && d.stencil == Draw::Stencil::kMark) mark_ = d.mark;
    return step;
  }
  // Before a copy; the caller has stored the samples if a part was active.
  void OnCopy() {
    phase_ = phase_ == Phase::kWorld || phase_ == Phase::kWorldDone ? Phase::kWorldDone : Phase::kIdle;
  }
  // The targets are gone or were never made: nothing starts before the next clear.
  void Reset() { phase_ = Phase::kIdle; }

 private:
  enum class Phase : uint8_t { kIdle, kCleared, kWorld, kWorldDone, kShaded, kBlend } phase_ = Phase::kIdle;
  // One mark a frame is all the title uses, and all that is brought back.
  bool Markable(const Draw& d) const {
    return d.stencil == Draw::Stencil::kOff || (d.stencil == Draw::Stencil::kMark && d.mark && (!mark_ || mark_ == d.mark));
  }
  uint8_t mark_ = 0;
  uint32_t color_base_ = 0, depth_base_ = 0;
};

}  // namespace r3hd_msaa
