// G6-P228 (D-457): gapless joins of the title's music chains, part of the seamless_loops correction.
//
// Target-binary facts (5841123F, VERIFIED by code and E-732's trace):
//   * Music is a chain of one-shot sounds. One sound thread (sub_82174180, Sleep(2)) asks each playing sound whether it is
//     over (vtable + 12 = sub_82174E10, "BuffersQueued != 0"); when it is, it stops it (vtable + 16 = sub_82174FB0) and calls
//     its finish callback (sub_82161360, [sound + 28] = {.., function, argument}). The callback creates the next sound
//     (sub_82162788), which the thread's next turn starts (vtable + 8 = sub_82175188).
//   * So the next segment is asked for only after the last sample of the previous one was mixed, and heard one pass (256
//     samples at 48 kHz) after its start: 3..16 ms of silence and a break in the waveform at every join.
// The correction calls the same callback a few milliseconds before the end instead, lets the old sound play out, and
// starts the new one at the exact sample (r3hd_xma_splice.h). It applies only to stereo one-shots that carry their bank's
// declared region, and only if the callback creates a successor; everything else keeps the title's timing. The host reads
// guest memory and calls the title's own functions on the title's own thread; it writes none.
// R3HD_MUSIC_SPLICE=off restores the title's hand-over (diagnosis).
#include "r3hd_music_splice.h"
#include "r3hd_music_splice_policy.h"
#include "r3hd_seamless_loops.h"

#include <atomic>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <unordered_map>
#include <vector>

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/r3hd_xma_splice.h>

#define R3HD_WRAP(address)                                  \
  extern "C" void __imp__sub_##address(PPCContext&, uint8_t*); \
  extern "C" void sub_##address(PPCContext& __restrict ctx, uint8_t* base)

extern "C" void __imp__sub_82175050(PPCContext&, uint8_t*);  // samples played by the sound's voice
extern "C" void __imp__sub_82161360(PPCContext&, uint8_t*);  // the finish callback of a chained sound

namespace r3hd_music_splice {
namespace {

using r3hd_seamless::Be32;

struct Voice {
  uint32_t end = 0;     // source samples until the last content sample has been taken
  uint32_t rate = 0;
  bool draining = false;  // its finish callback was already called
  bool cut = false;       // and it was paused before it ended: it must not start again
};

std::mutex g_mutex;  // the game's threads may stop a sound
std::unordered_map<uint32_t, Voice> g_voices;  // playing stereo one-shots of the banks, by sound
// Below: the sound thread only.
thread_local uint32_t t_callback_of = 0;           // the sound whose callback we are calling
thread_local uint32_t t_after = 0;                 // the sound the successors follow
thread_local std::vector<uint32_t> t_successors;
thread_local uint32_t t_finished_argument = 0;     // the thread's own call of an already called callback
thread_local bool t_draining_tick = false;         // the title's per-tick call for a sound whose successor exists
thread_local uint32_t t_start_sound = 0, t_start_head = 0;

struct Counts {
  uint32_t early = 0, aligned = 0, late = 0, without = 0;
} g_counts;

bool Enabled() {
  static const bool on = [] {
    const char* v = std::getenv("R3HD_MUSIC_SPLICE");
    const bool enabled = !(v && std::strcmp(v, "off") == 0);
    REXLOG_INFO("R3HD music_splice={}", enabled ? "on" : "off");
    return enabled;
  }();
  return on;
}

bool Mapped(uint32_t a) { return a >= 0x40000000u && a < 0xFFFF0000u && !(a & 3); }

// The declared region and rate of a stereo one-shot; length 0 for anything else.
r3hd_seamless::Region OneShot(const uint8_t* base, uint32_t sound, uint32_t* rate, uint32_t* data) {
  if (!Mapped(sound)) return {};
  const uint32_t descriptor = Be32(base + sound + 24);
  if (!Mapped(descriptor)) return {};
  const uint32_t size = Be32(base + descriptor + 16), format = Be32(base + descriptor + 24);
  if ((size & 1) || !Mapped(format) || r3hd_seamless::Be16(base + format + 2) != 2) return {};
  *rate = Be32(base + format + 4);
  *data = Be32(base + descriptor + 12);
  return r3hd_seamless::DeclaredRegion(base + format, false);
}

uint32_t Played(const PPCContext& ctx, uint8_t* base, uint32_t sound) {
  PPCContext c = ctx;
  c.r3.u64 = sound;
  __imp__sub_82175050(c, base);
  return c.r3.u32;
}

// Counts are reported at powers of two and at each late start (bounded).
void Report(const char* what, uint32_t sound, double left, int32_t delay) {
  const uint32_t n = g_counts.aligned;
  static uint32_t lates = 0;
  const bool late = std::strcmp(what, "late") == 0;
  if (late ? ++lates > 16 : (n & (n - 1)) != 0) return;
  REXLOG_INFO("R3HD music_splice {} sound={:08X} left={:.1f} delay={} early={} aligned={} late={} without={}", what, sound,
              left, delay, g_counts.early, g_counts.aligned, g_counts.late, g_counts.without);
}

// Why a sound that is about to end keeps the title's timing; null: it may be spliced.
const char* Refusal(const uint8_t* base, uint32_t sound, uint32_t callback) {
  if (base[sound + 12]) return "paused";
  if (Be32(base + callback + 4) != 0x82161360u) return "finish_callback";
  const uint32_t pitch = Be32(base + sound + 20);
  if (pitch != 0x3F800000u && pitch != 0) return "pitch";  // 0: the title leaves the voice's ratio alone
  const uint32_t tick = Be32(base + sound + 32);
  if (tick && (!Mapped(tick) || Be32(base + tick + 4) != 0x821495E8u)) return "tick_callback";
  return nullptr;
}

void LogRefusal(const char* reason, const uint8_t* base, uint32_t sound) {
  static uint32_t logged = 0;
  if (logged++ < 8) {
    REXLOG_INFO("R3HD music_splice kept original reason={} sound={:08X} pitch={:08X} tick={:08X}", reason, sound,
                Be32(base + sound + 20), Be32(base + sound + 32));
  }
}

}  // namespace

uint32_t StartHead(uint32_t sound) { return sound && sound == t_start_sound ? t_start_head : 0; }

}  // namespace r3hd_music_splice

using namespace r3hd_music_splice;

// "Is it still playing?" r4 = 1: the call right before the start.
R3HD_WRAP(82174E10) {
  const uint32_t sound = ctx.r3.u32;
  const bool starting = (ctx.r4.u32 & 0xFF) != 0;
  {
    std::lock_guard lock(g_mutex);
    const auto it = g_voices.find(sound);
    t_draining_tick = !starting && it != g_voices.end() && it->second.draining;
  }
  __imp__sub_82174E10(ctx, base);
  t_draining_tick = false;
  if (starting || !sound) return;
  const bool playing = (ctx.r3.u32 & 0xFF) != 0;
  Voice voice;
  {
    std::lock_guard lock(g_mutex);
    const auto it = g_voices.find(sound);
    if (it == g_voices.end()) return;
    voice = it->second;
    if (!playing) g_voices.erase(it);
  }
  const uint32_t callback = Be32(base + sound + 28);
  if (!Mapped(callback)) return;
  if (!playing) {
    // The thread stops it and calls the callback now; that already happened.
    if (voice.draining) t_finished_argument = Be32(base + callback + 8);
    return;
  }
  if (voice.draining) return;
  const double left = OutputLeft(voice.end, Played(ctx, base, sound), voice.rate);
  if (!Due(left, voice.rate)) return;
  if (const char* reason = Refusal(base, sound, callback)) {
    LogRefusal(reason, base, sound);
    return;
  }
  {
    std::lock_guard lock(g_mutex);
    const auto it = g_voices.find(sound);
    if (it == g_voices.end()) return;
    it->second.draining = true;
  }
  t_successors.clear();
  t_after = sound;
  t_callback_of = sound;
  PPCContext c = ctx;
  c.r3.u64 = Be32(base + callback + 8);
  __imp__sub_82161360(c, base);
  t_callback_of = 0;
  ++g_counts.early;
  if (t_successors.empty()) ++g_counts.without;
}

R3HD_WRAP(82161360) {
  if (t_finished_argument && t_finished_argument == ctx.r3.u32) {
    t_finished_argument = 0;
    return;
  }
  __imp__sub_82161360(ctx, base);
}

// The marker look-ahead of the music player (sub_821493B8), called on every turn while a sound plays. The title stops
// calling it when it calls the finish callback, after which the player may be gone; so do we.
R3HD_WRAP(821495E8) {
  if (t_draining_tick) return;
  __imp__sub_821495E8(ctx, base);
}

// A sound was created: what is known about an older one at the same address is void.
R3HD_WRAP(82162788) {
  __imp__sub_82162788(ctx, base);
  {
    std::lock_guard lock(g_mutex);
    g_voices.erase(ctx.r3.u32);
  }
  if (t_callback_of && ctx.r3.u32) t_successors.push_back(ctx.r3.u32);
}

// Stop request. A sound whose callback was called early only plays its last milliseconds and ends by itself, unless it is
// paused (OnStop).
R3HD_WRAP(82161C70) {
  const uint32_t sound = ctx.r3.u32;
  Stop stop = Stop::kTitle;
  {
    std::lock_guard lock(g_mutex);
    const auto it = g_voices.find(sound);
    if (it != g_voices.end()) {
      stop = OnStop(it->second.draining, it->second.cut, base[sound + 12] != 0);
      if (stop == Stop::kIgnore) return;
      if (stop != Stop::kTitle) g_voices.erase(it);
    }
  }
  const uint32_t before = t_finished_argument;
  if (stop == Stop::kStopCalled) t_finished_argument = Be32(base + Be32(base + sound + 28) + 8);
  __imp__sub_82161C70(ctx, base);
  t_finished_argument = before;
}

R3HD_WRAP(82174FB0) {
  {
    // Also the way a pause ends the voice; the title starts such a sound again on resume.
    std::lock_guard lock(g_mutex);
    const auto it = g_voices.find(ctx.r3.u32);
    if (it != g_voices.end()) {
      if (it->second.draining) {
        it->second.cut = true;
      } else {
        g_voices.erase(it);
      }
    }
  }
  __imp__sub_82174FB0(ctx, base);
}

R3HD_WRAP(82175188) {
  const uint32_t sound = ctx.r3.u32;
  {
    std::unique_lock lock(g_mutex);
    const auto it = g_voices.find(sound);
    if (it != g_voices.end() && it->second.cut) {
      // It had milliseconds left and its successor exists: "could not start" makes the thread finish it.
      g_voices.erase(it);
      lock.unlock();
      t_finished_argument = Be32(base + Be32(base + sound + 28) + 8);
      ctx.r3.u64 = 0;
      return;
    }
  }
  uint32_t rate = 0, data = 0;
  const auto region = Enabled() ? OneShot(base, sound, &rate, &data) : r3hd_seamless::Region{};
  uint32_t end = region.play_length;
  if (end) {
    bool follows = false;
    for (uint32_t& s : t_successors) {
      if (s == sound) {
        follows = true;
        s = 0;
      }
    }
    Voice before;
    if (follows) {
      std::lock_guard lock(g_mutex);
      const auto it = g_voices.find(t_after);
      if (it != g_voices.end()) before = it->second;
    }
    if (follows) {
      const double left = before.draining ? OutputLeft(before.end, Played(ctx, base, t_after), before.rate) : 0;
      const int32_t delay = Delay(left, rate);
      const uint32_t buffer = Physical(data);
      if (delay >= 0 && buffer) {
        const Start start = StartFor(uint32_t(delay));
        R3HDXmaSplice(buffer, start.skip, start.head, region.play_length);
        t_start_sound = sound;
        t_start_head = start.head;
        end = uint32_t(delay) + region.play_length;
        ++g_counts.aligned;
        Report("aligned", sound, left, delay);
      } else {
        ++g_counts.late;
        Report("late", sound, left, delay);
      }
    }
  }
  __imp__sub_82175188(ctx, base);
  t_start_sound = t_start_head = 0;
  if (end && (ctx.r3.u32 & 0xFF)) {
    std::lock_guard lock(g_mutex);
    g_voices[sound] = {end, rate, false};
  }
}
