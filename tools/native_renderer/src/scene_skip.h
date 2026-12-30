// Skipping scenes that the title plays with its own engine (setting cutscene_skip, off by default).
//
// The scene is not cut out: the title runs through it as fast as the PC can, with the picture dark and the sound off. So
// doors open, characters end up in their places and variables are set as if it had been watched. Movies are not affected.
#pragma once

#include <cstdint>

namespace r3plume::scene_skip {

// What the controller of one player reports, before the title reads it. Returns the buttons that the title gets: during a
// scene without B, which is held to skip.
uint16_t Buttons(uint32_t user, uint16_t buttons);

// The title's thread, once per picture of the title and before it goes to the renderer. False: do not show this one.
bool BeforePresent();

// While this is true the picture is dark, so the draws of the title are not needed.
bool Skipping();

// Hint on the screen, for the final pass.
struct Look {
  float hint = 0;      // opacity
  float progress = 0;  // 0..1, how long the button has been held
  float dark = 0;      // 0..1, the picture is dark
  bool playstation = false;
};
Look Current();

// The rules without the title, for tests.
class Rules {
 public:
  struct Input {
    double now = 0;  // seconds
    bool enabled = false, scene = false, paused = false;
    bool held = false;    // B
    bool pressed = false;  // any button that was up before
  };
  bool Step(const Input& in);  // true: run through the scene
  bool Skipping() const { return skipping_; }
  Look look() const { return look_; }

 private:
  double last_ = 0, sceneAt_ = -1, hintUntil_ = -1, skipAt_ = 0;
  bool skipping_ = false, gaveUp_ = false, wasHeld_ = false, heldFromSkip_ = false;
  Look look_;
};

}  // namespace r3plume::scene_skip
