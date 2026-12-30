// G6-P263 (D-490): Brightness and Vibration Strength without a game, a renderer or a controller. tools/build_comfort_test.bat.
#include "r3hd_comfort.h"
#include "r3hd_ds_state.h"

#include <cstdio>
#include <cstring>

namespace c = r3hd_comfort;
static int failed = 0, checks = 0;
static void Check(const char* what, bool ok) {
  ++checks;
  failed += !ok;
  std::printf("%s %s\n", ok ? "ok  " : "FAIL", what);
}

int main() {
  uint32_t table[256], pieces[384], out[384];
  for (uint32_t i = 0; i < 256; ++i) table[i] = 0x40000000u | (i * 1023 / 255) * 0x00100401u;  // SDK's start table, one pad bit set
  for (uint32_t i = 0; i < 128; ++i)
    for (uint32_t k = 0; k < 3; ++k) pieces[i * 3 + k] = ((i * 0xFFFF / 0x7F) & 0xFFC0u) | (i < 127 ? 0x200u : 0u) << 16;

  Check("a missing value, nonsense, a fraction and out-of-range values mean the default",
        c::Percent(nullptr, 50, 150, 100) == 100 && c::Percent("", 50, 150, 100) == 100 && c::Percent("bright", 50, 150, 100) == 100 &&
            c::Percent("99.5", 50, 150, 100) == 100 && c::Percent("49", 50, 150, 100) == 100 && c::Percent("151", 50, 150, 100) == 100 &&
            c::Percent("50", 50, 150, 100) == 50 && c::Percent("0", 0, 100, 100) == 0);
  Check("100 percent: the renderer gets the table itself", c::Ramp(table, false) == table && c::Ramp(pieces, true) == pieces);

  for (int percent : {50, 80, 120, 150}) {
    c::Table256(table, out, percent);
    bool order = true, side = true;
    for (int i = 0; i < 256; ++i)
      for (int shift = 0; shift < 30; shift += 10) {
        const uint32_t before = table[i] >> shift & 1023, now = out[i] >> shift & 1023;
        if (i) order &= now >= (out[i - 1] >> shift & 1023);
        side &= percent > 100 ? now >= before : now <= before;
      }
    char name[128];
    std::snprintf(name, sizeof(name), "%d percent: black, white and the unused bits stay, the order of the tones too, all move one way", percent);
    Check(name, order && side && out[0] == table[0] && out[255] == table[255] && out[128] != table[128]);
    c::TablePieces(pieces, out, percent);
    bool joined = true;
    for (int i = 0; i < 126 * 3; ++i) {
      const uint32_t end = (out[i] & 0xFFFF) + (out[i] >> 16), next = out[i + 3] & 0xFFFF;
      const uint32_t was = (pieces[i] & 0xFFFF) + (pieces[i] >> 16), then = pieces[i + 3] & 0xFFFF;
      joined &= !(out[i] & 0x003F003Fu) && (was == then ? end == next : end <= next + 0x40 * 40);
    }
    std::snprintf(name, sizeof(name), "%d percent: the other table's pieces still meet, black and white stay", percent);
    Check(name, joined && (out[0] & 0xFFFF) == 0 && (out[381] & 0xFFFF) == (pieces[381] & 0xFFFF));
  }

  r3hd_live::Change({{"R3HD_BRIGHTNESS", "150"}});
  Check("a live change is reported once", c::BrightnessMoved() && !c::BrightnessMoved());
  const void* own = c::Ramp(table, false);
  c::Table256(table, out, 150);
  Check("the table to upload is the lighter one, the game's stays", own != table && !std::memcmp(own, out, 1024) && table[128] >> 20 != 0);
  r3hd_live::Change({{"R3HD_VIBRATION", "40"}});
  Check("another setting's change is none of brightness", !c::BrightnessMoved());
  Check("vibration: 40 percent now", c::VibrationPercent() == 40);
  r3hd_live::Change({{"R3HD_BRIGHTNESS", ""}, {"R3HD_VIBRATION", ""}});
  Check("both back: the game's own table and full strength", c::BrightnessMoved() && c::Ramp(table, false) == table && c::VibrationPercent() == 100);
  Check("motors: 0 is off, 100 is unchanged, half is half, no overflow",
        c::Vibration(65535, 0) == 0 && c::Vibration(65535, 100) == 65535 && c::Vibration(12345, 100) == 12345 && c::Vibration(65535, 50) == 32768 &&
            c::Vibration(0, 77) == 0);
  // The DualSense's adaptive triggers are a setting of their own: neither moves the other.
  namespace ds = r3hd_ds;
  const auto force = [](const char* on, const char* strength, const char* vibration) {
    r3hd_live::Change({{"R3HD_DS_TRIGGER", on}, {"R3HD_DS_TRIGGER_STRENGTH", strength}, {"R3HD_VIBRATION", vibration}});
    const ds::Settings s = ds::state::Configured();
    return s.trigger ? int(ds::TriggerForce(s)) : -1;
  };
  const int full = force("on", "70", "100");
  Check("vibration off or weak: the triggers keep their own strength",
        full > 0 && force("on", "70", "0") == full && c::VibrationPercent() == 0 && force("on", "70", "35") == full);
  Check("triggers off, or at another strength: vibration stays as it was set",
        force("off", "70", "35") == -1 && c::VibrationPercent() == 35 && force("on", "20", "35") < full && c::VibrationPercent() == 35);
  uint8_t block[47];
  ds::EffectBlock(ds::Trigger{}, false, block);
  Check("a trigger request carries no motor bit and no motor strength", !(block[0] & 0x03) && !block[2] && !block[3]);
  // G6-P269: Mono Sound and Sound in the Background
  float s[256 * 6], was[256 * 6];
  const auto fill = [&](int channels) { for (int i = 0; i < 256 * channels; ++i) s[i] = was[i] = float((i * 37) % 201 - 100) / 100.0f; };
  const auto same = [&](int channels) { return !std::memcmp(s, was, sizeof(float) * 256 * channels); };
  r3hd_live::Change({{"R3HD_SOUND_MONO", ""}, {"R3HD_SOUND_BACKGROUND", ""}});
  R3HDLiveTable()->away = 1;
  bool untouched = true;
  for (int channels : {2, 6}) { fill(channels); c::Finish(s, 256, channels); untouched &= same(channels); }
  Check("sound: the defaults change no bit, also in the background", untouched);
  r3hd_live::Change({{"R3HD_SOUND_MONO", "on"}});
  fill(2); c::Finish(s, 256, 2);
  bool ok = true;
  for (int i = 0; i < 256; ++i) ok &= s[2 * i] == s[2 * i + 1] && std::fabs(s[2 * i] - (was[2 * i] + was[2 * i + 1]) / 2) < 1e-6f;
  Check("mono: both sides carry the mean", ok);
  fill(6); c::Finish(s, 256, 6);
  ok = true;
  for (int i = 0; i < 256; ++i) ok &= s[6 * i] == s[6 * i + 1] && s[6 * i + 4] == s[6 * i + 5] && s[6 * i + 2] == was[6 * i + 2] && s[6 * i + 3] == was[6 * i + 3];
  Check("mono, six channels: front and back pairs each, centre and bass stay", ok);
  for (float& x : s) x = 0.5f;
  c::Finish(s, 256, 2);
  Check("mono: a sound in the middle keeps its strength", s[0] == 0.5f && s[511] == 0.5f);
  r3hd_live::Change({{"R3HD_SOUND_MONO", "off"}, {"R3HD_SOUND_BACKGROUND", "off"}});
  const auto blocks = [&](bool falling) {   // a constant sound: every step small and in one direction
    float last = falling ? 1.0f : 0.0f;
    int n = 0;
    for (bool moving = true; moving && n < 50; ++n) {
      for (int i = 0; i < 512; ++i) s[i] = 1.0f;
      c::Finish(s, 256, 2);
      for (int i = 0; i < 256; ++i) {
        ok &= s[2 * i] == s[2 * i + 1] && (falling ? s[2 * i] <= last : s[2 * i] >= last) && std::fabs(s[2 * i] - last) < 0.001f;
        last = s[2 * i];
      }
      moving = falling ? last > 0.0f : last < 1.0f;
    }
    return n;
  };
  ok = true;
  const int down = blocks(true);
  fill(2); c::Finish(s, 256, 2);
  Check("background off: silent after a short fade without a jump", ok && down >= 8 && down <= 12 && std::all_of(s, s + 512, [](float x) { return x == 0.0f; }));
  R3HDLiveTable()->away = 0;
  const int up = blocks(false);
  fill(2); c::Finish(s, 256, 2);
  Check("in front again: back the same way, then no bit changed", ok && up >= 8 && up <= 12 && same(2));
  // G6-P287: Pause
  const auto stands = [&](const char* choice, uint32_t away) {   // how many times it asked whether the game is ending, at most 3
    r3hd_live::Change({{"R3HD_SOUND_BACKGROUND", choice}});
    R3HDLiveTable()->away = away;
    int asked = 0;
    c::StandStill([&] { return ++asked < 3; });
    return asked;
  };
  Check("pause: only with this choice and only in the background", !stands("on", 1) && !stands("off", 1) && !stands("", 1) && !stands("pause", 0));
  Check("pause: it stands, and a game that is ending goes on", stands("pause", 1) == 3);
  int asked = 0;
  c::StandStill([&] { if (++asked == 2) R3HDLiveTable()->away = 0; return true; });
  Check("pause: in front again it goes on", asked == 2);
  R3HDLiveTable()->away = 1;
  Check("pause: the last sounds fade out", !c::Sound().background && blocks(true) >= 8);
  R3HDLiveTable()->away = 0;
  blocks(false);
  r3hd_live::Change({{"R3HD_SOUND_BACKGROUND", "nonsense"}, {"R3HD_SOUND_MONO", "1"}});
  Check("an unknown word is the default", !c::Sound().mono && c::Sound().background && !c::Sound().pause);
  std::printf("R3HD_COMFORT_TEST %s checks=%d failures=%d\n", failed ? "FAIL" : "PASS", checks, failed);
  return failed ? 1 : 0;
}
