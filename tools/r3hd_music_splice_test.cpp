// Unit test of the music joins (G6-P228, D-457): the timing policy and the decoder's sample shift. No game, no assets.
#include <cstdint>
#include <cstdio>
#include <vector>

#include "m2_host/r3hd_music_splice_policy.h"
#include "r3hd_xma_splice.h"

static int checks = 0, failures = 0;
#define CHECK(x) do { ++checks; if (!(x)) { ++failures; std::printf("FAIL %d: %s\n", __LINE__, #x); } } while (0)

namespace p = r3hd_music_splice;

// The decoder's own frame loop: raw frames of 512 samples, the first 320 samples of the next one already known.
static std::vector<int16_t> Decode(const std::vector<int16_t>& wave, uint32_t begin, uint32_t length, int channels,
                                   const r3hd_splice::Splice& s) {
  std::vector<int16_t> out;
  const size_t unit = 2 * channels;
  for (uint32_t at = begin; at < begin + length; at += 128) {
    const uint32_t frame = at / 512 * 512;
    const bool more = (frame + 512) * channels < wave.size();
    std::vector<int16_t> block(128 * channels);
    r3hd_splice::Shift(reinterpret_cast<uint8_t*>(block.data()), 128 * unit,
                       reinterpret_cast<const uint8_t*>(wave.data() + frame * channels), (at - frame) * unit, 512 * unit,
                       more ? reinterpret_cast<const uint8_t*>(wave.data() + (frame + 512) * channels) : nullptr, 320 * unit, s,
                       at - begin, unit);
    out.insert(out.end(), block.begin(), block.end());
  }
  return out;
}

int main() {
  // Every delay the lead-in allows gives a valid start.
  for (uint32_t d = 0; d <= p::kLeadIn; ++d) {
    const auto s = p::StartFor(d);
    CHECK(s.head % 128 == 0 && s.head <= p::kLeadIn && s.skip < 128 && s.head - s.skip == d);
  }
  // Output samples left -> delay at the successor's rate. One pass is needed to start.
  CHECK(p::Delay(255.9, 22050) == -1);
  CHECK(p::Delay(256, 22050) == 1);  // the look-ahead, rounded
  CHECK(p::Delay(256 + 480, 48000) == -1 && p::Delay(256 + 383, 48000) == 384);
  CHECK(p::Delay(256 + 480, 22050) == 221);
  CHECK(p::Delay(1000, 0) == -1);
  CHECK(!p::Due(5000, 22050) && !p::Due(100, 22050) && p::Due(800, 22050));
  CHECK(p::OutputLeft(100, 100, 22050) == 0 && p::OutputLeft(100, 120, 22050) == 0 && p::OutputLeft(22050, 0, 22050) == 48000);
  CHECK(p::OutputLeft(5, 0, 0) == 0);
  CHECK(p::Physical(0xF88FB000u) == 0x188FC000u && p::Physical(0xB88FC000u) == 0x188FC000u && p::Physical(0x82000000u) == 0);

  // The shift: content exactly after `delay` samples, silence elsewhere, same amount of data, mono and stereo.
  for (int channels = 1; channels <= 2; ++channels) {
    for (uint32_t length : {128u, 640u, 4096u}) {
      std::vector<int16_t> wave(((384 + length + 512 + 511) / 512 * 512) * channels);
      for (size_t i = 0; i < wave.size(); ++i) wave[i] = int16_t(i % 30000 + 1);
      for (uint32_t d = 0; d <= p::kLeadIn; d += 1 + d % 7) {
        const auto start = p::StartFor(d);
        const auto out = Decode(wave, 384 - start.head, start.head + length, channels, {1, start.skip, start.head, length});
        CHECK(out.size() == (start.head + length) * channels);
        bool exact = true;
        for (size_t i = 0; i < out.size(); ++i) {
          const size_t at = i / channels;
          const int16_t want = at >= d && at < d + length ? wave[(384 + at - d) * channels + i % channels] : int16_t(0);
          exact &= out[i] == want;
        }
        CHECK(exact);
      }
    }
  }
  // A stop during the last milliseconds: ignored only while the sound really plays out (E-735).
  using r3hd_music_splice::OnStop;
  using r3hd_music_splice::Stop;
  for (bool cut : {false, true})
    for (bool paused : {false, true}) CHECK(OnStop(false, cut, paused) == Stop::kTitle);
  CHECK(OnStop(true, false, false) == Stop::kIgnore);
  CHECK(OnStop(true, false, true) == Stop::kStop);
  CHECK(OnStop(true, true, false) == Stop::kStopCalled && OnStop(true, true, true) == Stop::kStopCalled);
  // Requests: taken once, by address, the latest wins, invalid ones are ignored.
  r3hd_splice::Pending pending;
  r3hd_splice::Splice got;
  CHECK(!pending.Take(5, &got));
  pending.Put({5, 1, 128, 10});
  pending.Put({6, 2, 128, 10});
  pending.Put({5, 3, 128, 10});
  CHECK(pending.Take(5, &got) && got.skip == 3 && !pending.Take(5, &got));
  CHECK(pending.Take(6, &got) && got.skip == 2);
  pending.Put({0, 1, 128, 10});
  pending.Put({7, 128, 128, 10});
  pending.Put({7, 1, 100, 10});
  pending.Put({7, 1, 0, 10});
  pending.Put({7, 1, 128, 0});
  CHECK(!pending.Take(7, &got) && !pending.Take(0, &got));
  std::printf("%s checks=%d failures=%d\n", failures ? "FAIL" : "PASS", checks, failures);
  return failures != 0;
}
