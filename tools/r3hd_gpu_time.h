// G6-P274 (D-503): how long the graphics card worked on one frame of the game.
//
// Both renderers record everything of one submission into one command list. A time stamp before and after it gives the
// card's time for that submission; a frame is the sum of its submissions. The window's own work (scaling, generated
// frames, waiting for the screen) is not in it. Read back without waiting, some frames later. A frame whose numbers are
// not complete is left out. r3hd_rescale.h uses it: for Lower Resolution When Slow and for one line in the log every ten
// seconds (G6-P283).
//
// Everything here belongs to the renderer's own thread.
#pragma once
#include <array>
#include <cstdint>

namespace r3hd_gpu_time {

// Which stamps belong to which frame. Knows no graphics interface.
class Frames {
 public:
  static constexpr uint32_t kSlots = 128;  // submissions remembered; a frame has a handful
  static uint32_t Slot(uint64_t submission) { return uint32_t(submission % kSlots); }
  void Recorded(uint64_t submission) { slots_[Slot(submission)] = submission; }
  void FrameEnd(uint64_t last) {
    if (first_ && last >= first_) waiting_[(head_ + count_) % kWaiting] = {first_, last}, count_ += count_ < kWaiting;
    first_ = last + 1;
  }
  // The newest frame that is complete, in microseconds; 0: none since the last call.
  // read(slot, begin, end): the two stamps in ticks.
  template <typename Read>
  uint32_t Take(uint64_t completed, double us_per_tick, Read read) {
    uint32_t newest = 0;
    while (count_ && waiting_[head_].last <= completed) {
      const Range frame = waiting_[head_];
      head_ = (head_ + 1) % kWaiting, --count_;
      double sum = 0;
      bool whole = frame.last - frame.first < kSlots;
      for (uint64_t s = frame.first; whole && s <= frame.last; ++s) {
        uint64_t begin = 0, end = 0;
        whole = slots_[Slot(s)] == s && read(Slot(s), begin, end) && end >= begin;
        sum += double(end - begin) * us_per_tick;
      }
      if (whole && sum > 0 && sum < 10e6) newest = uint32_t(sum) + 1;
    }
    return newest;
  }

 private:
  static constexpr uint32_t kWaiting = 8;
  struct Range {
    uint64_t first = 0, last = 0;
  };
  std::array<uint64_t, kSlots> slots_{};
  std::array<Range, kWaiting> waiting_{};
  uint32_t head_ = 0, count_ = 0;
  uint64_t first_ = 0;
};

}  // namespace r3hd_gpu_time
