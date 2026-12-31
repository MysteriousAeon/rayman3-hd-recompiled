// G6-P218 (D-447): play the region the sound banks declare, not the XMA padding around it (Issue #20).
//
// Target-binary facts (5841123F, VERIFIED):
//   * Every XMA wave of the banks (7,496) carries an XMA2 header that declares its real content: LoopBegin = 384 samples,
//     LoopLength = the length of the original PC sound. The encoder's lead-in lies before it and 0..384 samples of
//     padding after it.
//   * The HD release drops that region twice. Its loader (sub_82173DC8) copies the header into an XMA2WAVEFORMATEX field by
//     field but stores 0 for PlayBegin, PlayLength, LoopBegin, LoopLength and LoopCount (0x82174044..0x82174054). Its only
//     submission (sub_82173500, called by sub_82175188) leaves the same fields of the XAUDIO2_BUFFER at 0, "the whole
//     file". So each repetition of a looping sound and each join of a music chain also plays 384..768 samples of padding: 17..35 ms at
//     22 kHz, up to 70 ms at 11 kHz.
//   * The correction changes only the value register of those stores: the loader keeps the bank's LoopBegin / LoopLength and
//     the submission uses them. The title's own XAudio2 and XMA code does the rest; the host writes no guest memory.
//   * It needs the decoder to honour start positions and stream ends (tools/g6p218_xma_stream_end_patch.py).
#pragma once

#include <cstdint>
#include <cstdlib>
#include <cstring>
#if __has_include(<rex/r3hd_live.h>)
#include <rex/r3hd_live.h>  // G6-P221 (D-450)
#else
#include "../r3hd_live.h"   // the standalone test
#endif

namespace r3hd_seamless {

// Absent, empty or unknown: the title's own behaviour.
inline bool ParseEnabled(const char* value) { return value && std::strcmp(value, "seamless") == 0; }
// Asked by the bank loader only. The submission follows what the loader kept in the wave's format (an empty region in a
// bank loaded without the option), so a change while the game runs takes hold with the next bank that is loaded and no
// sound ever mixes the two.
inline bool Enabled() {
  static r3hd_live::Cached<bool> on;
  return on.Get([] { return ParseEnabled(r3hd_live::Env("R3HD_SEAMLESS_LOOPS").c_str()); });
}

inline constexpr uint32_t kCallerReturn = 0x82175210;  // sub_82175188, after `bl 0x82173500`
inline constexpr uint32_t kLeadIn = 384;
inline constexpr uint32_t kRecordLoopBegin = 44, kRecordLoopLength = 48;  // in the bank's record (r31 of sub_82173DC8)

struct Region {
  uint32_t play_begin = 0, play_length = 0, loop_begin = 0, loop_length = 0;
};

inline uint32_t Be16(const uint8_t* p) { return uint32_t(p[0]) << 8 | p[1]; }
inline uint32_t Be32(const uint8_t* p) { return Be16(p) << 16 | Be16(p + 2); }

// `format` is the wave's XMA2WAVEFORMATEX (52 bytes, big-endian). Anything but the banks' own layout gives an empty region,
// which is the original submission.
inline Region DeclaredRegion(const uint8_t* format, bool loop) {
  constexpr uint32_t kXma2 = 0x166, kExtension = 34;
  if (Be16(format) != kXma2 || Be16(format + 16) != kExtension) return {};
  const uint32_t encoded = Be32(format + 24), begin = Be32(format + 40), length = Be32(format + 44);
  if (begin != kLeadIn || !length || length % 128 || encoded < begin || length > encoded - begin) return {};
  return loop ? Region{begin, 0, begin, length} : Region{begin, length, 0, 0};
}

// The wave behind the current submission. sound = r30 of sub_82175188; descriptor = [sound + 0x18], format = [descriptor +
// 0x18], [descriptor + 0x10] = size << 1 | loop flag.
inline Region ForSubmission(const uint8_t* base, uint32_t return_address, uint32_t sound, uint32_t bytes, bool loop) {
  const auto mapped = [](uint32_t a) { return a >= 0x40000000u && a < 0xFFFF0000u && !(a & 3); };
  if (return_address != kCallerReturn || !mapped(sound)) return {};
  const uint32_t descriptor = Be32(base + sound + 0x18);
  if (!mapped(descriptor)) return {};
  const uint32_t size = Be32(base + descriptor + 0x10), format = Be32(base + descriptor + 0x18);
  if (size >> 1 != bytes || bool(size & 1) != loop || !mapped(format)) return {};
  return DeclaredRegion(base + format, loop);
}

}  // namespace r3hd_seamless
