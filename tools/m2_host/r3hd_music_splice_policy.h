// G6-P228 (D-457): when the next one-shot segment of a chain may start, and where. No guest access here; tested by
// tools/r3hd_music_splice_test.cpp. See r3hd_music_splice.cpp for the title's side.
#pragma once

#include <cstdint>

namespace r3hd_music_splice {

inline constexpr uint32_t kMixRate = 48000, kPass = 256;  // the title's XAudio2 mixes 256 samples per pass
// A voice started between two passes is silent in the first one (its decoder starts there) and heard in the second.
inline constexpr uint32_t kStartPasses = 1;
inline constexpr uint32_t kSubframe = 128, kLeadIn = 384;

// Output samples a voice still has, from source samples.
inline double OutputLeft(uint32_t end, uint32_t played, uint32_t rate) {
  return played >= end || !rate ? 0.0 : double(end - played) * kMixRate / rate;
}

// The voice's count of played samples includes the one its resampler already looked at, so slightly more is left than it
// says: without this the successors came 0.73 +- 0.1 samples early on average (E-732, 9 captured joins).
inline constexpr double kLookAhead = 0.75;

// The delay in source samples of the successor (its own rate) that makes it follow exactly; negative: not possible.
inline int32_t Delay(double output_left, uint32_t rate) {
  const double late = output_left - double(kStartPasses * kPass);
  if (late < 0 || rate < 8000) return -1;
  const int32_t delay = int32_t(late * rate / kMixRate + kLookAhead + 0.5);
  return delay <= int32_t(kLeadIn) ? delay : -1;
}

// The successor may be asked for now: the start is still ahead and within reach of the encoder's lead-in.
inline bool Due(double output_left, uint32_t rate) { return Delay(output_left, rate) >= 0; }

struct Start {
  uint32_t head = 0;  // samples before the content at which the submission starts (a multiple of 128)
  uint32_t skip = 0;  // samples of them the decoder drops
};
inline Start StartFor(uint32_t delay) {
  const uint32_t head = (delay + kSubframe - 1) / kSubframe * kSubframe;
  return {head, head - delay};
}

// What a stop request means for a sound that may be `draining`: its finish callback was called early, and it plays out by
// itself. kIgnore: let it. kStop: it is paused and would stay for ever (E-735). kStopCalled: also paused, but already without
// a voice (cut); the title's stop then calls the finish callback, which must not happen twice.
enum class Stop { kTitle, kIgnore, kStop, kStopCalled };
inline Stop OnStop(bool draining, bool cut, bool paused) {
  if (!draining) return Stop::kTitle;
  if (cut) return Stop::kStopCalled;
  return paused ? Stop::kStop : Stop::kIgnore;
}

// Physical address behind a guest virtual one, as the XMA context holds it (the 0xE0000000 view is offset by a page).
inline uint32_t Physical(uint32_t address) {
  if (address < 0xA0000000u) return 0;
  return (address & 0x1FFFFFFFu) + (address >= 0xE0000000u ? 0x1000u : 0u);
}

}  // namespace r3hd_music_splice
