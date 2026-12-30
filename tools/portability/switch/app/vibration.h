// G6-P318 (D-548): what the console's controllers are asked to do when the title wants vibration. No libnx here: tools/g6p318_switch_controls_regression.py
// runs it on a computer.
//
// Off unless R3HD_VIBRATION is a number from 1 to 100. An Xbox pad's motors turn a weight; full speed is what its maker allowed. A Joy-Con has
// a linear actuator that is loudest at just the two frequencies used here (160 and 320 Hz), and amplitude 1.0 on both bands is more than the
// console's own games send. The title's full strength was passed on as 1.0 on both bands of both sides, and it lasted until the next call,
// which a loading level makes late (E-847). So: a low ceiling, one band for a side, and an end that needs no call.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdlib>

namespace r3hd_vibration {

inline constexpr float kMostLow = 0.30f, kMostHigh = 0.20f;  // the ceiling at 100 %
inline constexpr uint64_t kSilentMs = 400;    // the title has not asked again for this long: stop
inline constexpr uint64_t kLongestMs = 3000;  // no unbroken vibration is longer
inline constexpr uint64_t kRestMs = 1000;     // and after that one there is a rest

inline bool Wanted(const char* setting) {
  if (!setting || *setting < '1' || *setting > '9') return false;
  char* end = nullptr;
  const long percent = std::strtol(setting, &end, 10);
  return end && !*end && percent >= 1 && percent <= 100;
}

struct Amplitude {
  float low = 0, high = 0;
  bool operator==(const Amplitude&) const = default;
};
struct Sides {
  Amplitude left, right;  // a single Joy-Con gets `both`
  Amplitude both;
};
// The motor speeds are already lowered by R3HD_VIBRATION. Left is the heavy motor, right the light one.
inline Sides From(uint16_t left_motor, uint16_t right_motor) {
  const float low = kMostLow * float(left_motor) / 65535.0f, high = kMostHigh * float(right_motor) / 65535.0f;
  return {{low, 0}, {0, high}, {low, high}};
}

// When one pad has to be silent. Times are milliseconds of any steady clock.
class Watch {
 public:
  // The title asks. True: the pad may vibrate now.
  bool Ask(bool on, uint64_t now) {
    if (!on) {
      running_ = false;
      return false;
    }
    if (now < rest_until_) return false;
    if (!running_) since_ = now;
    running_ = true;
    asked_ = now;
    return !Due(now);
  }
  // Must the pad be stopped now, without the title's help?
  bool Due(uint64_t now) {
    if (!running_) return false;
    if (now - since_ >= kLongestMs) {
      running_ = false;
      rest_until_ = now + kRestMs;
      return true;
    }
    if (now - asked_ < kSilentMs) return false;
    running_ = false;
    return true;
  }
  void Stop() { running_ = false; }

 private:
  bool running_ = false;
  uint64_t since_ = 0, asked_ = 0, rest_until_ = 0;
};

}  // namespace r3hd_vibration
