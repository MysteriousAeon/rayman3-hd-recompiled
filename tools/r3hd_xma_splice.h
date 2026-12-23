// G6-P228 (D-457): exact start of a queued music segment, the decoder's half. Installed as include/rex/r3hd_xma_splice.h.
//
// The title chains music from one-shot sounds. r3hd_music_splice.h starts the next one while the last samples of the
// previous one still play; its first content sample must then come `delay` samples after its first output. The title's
// XAudio2 can only start a wave on a 128-sample boundary, so the submission starts `head` (a multiple of 128) samples
// before the content and the decoder drops the first `skip` (< 128) samples it would write: delay = head - skip.
// Everything outside the content (the encoder's lead-in and tail) is written as silence. The decoder writes exactly as
// many samples as before; nothing but the values in the output ring of that one stream changes.
#pragma once

#include <array>
#include <cstdint>
#include <cstring>
#include <mutex>

namespace r3hd_splice {

inline constexpr uint32_t kSubframe = 128;

struct Splice {
  uint32_t buffer = 0;  // physical address of the wave's first byte, as in the XMA context
  uint32_t skip = 0;
  uint32_t head = 0;
  uint32_t length = 0;  // content samples
};

inline bool Valid(const Splice& s) {
  return s.buffer && s.skip < kSubframe && s.head % kSubframe == 0 && s.skip <= s.head && s.length;
}

// Requests wait here from the submission until the decoder meets the buffer's first frame.
class Pending {
 public:
  void Put(const Splice& s) {
    if (!Valid(s)) return;
    std::lock_guard lock(mutex_);
    slots_[next_++ % slots_.size()] = s;
  }
  bool Take(uint32_t buffer, Splice* out) {
    if (!buffer) return false;
    std::lock_guard lock(mutex_);
    bool found = false;
    for (Splice& s : slots_) {
      if (s.buffer != buffer) continue;
      *out = s;
      s = {};
      found = true;
    }
    return found;
  }

 private:
  std::mutex mutex_;
  std::array<Splice, 8> slots_{};
  uint32_t next_ = 0;
};

// Writes `bytes` output bytes. raw + offset: what the decoder would write; raw_bytes: size of the raw frame; next: the
// samples that follow it (null: none). position: samples of this stream written so far. unit: bytes per sample frame.
inline void Shift(uint8_t* out, size_t bytes, const uint8_t* raw, size_t offset, size_t raw_bytes, const uint8_t* next,
                  size_t next_bytes, const Splice& s, uint64_t position, size_t unit) {
  for (size_t i = 0; i < bytes; i += unit) {
    const uint64_t at = position + i / unit + s.skip;
    const size_t from = offset + i + s.skip * unit;
    const uint8_t* p = from < raw_bytes                          ? raw + from
                       : next && from - raw_bytes + unit <= next_bytes ? next + (from - raw_bytes)
                                                                 : nullptr;
    if (p && at >= s.head && at < uint64_t(s.head) + s.length) {
      std::memcpy(out + i, p, unit);
    } else {
      std::memset(out + i, 0, unit);
    }
  }
}

}  // namespace r3hd_splice

// Defined by the runtime (xma_context.cpp).
extern "C" void R3HDXmaSplice(uint32_t buffer, uint32_t skip, uint32_t head, uint32_t length);
