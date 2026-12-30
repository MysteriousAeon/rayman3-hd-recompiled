// G6-P243 (D-467): the render resolution of the running game.
//
// The scale is part of three renderer caches (render targets, textures, pipelines with their translated shaders) and of
// nothing else: the renderer's copy of the console's memory, the upload pools and the game do not know it. Between two
// frames, with the graphics card idle, those three are released and made again with the new scale. What is lost is what
// the game had drawn for itself at the old size; this title draws every such picture again in each frame.
//
// The way back: a scale that needs more memory than the system offers this process is refused before anything is
// released; a cache that cannot be made, or a render target or texture that cannot be made later at the chosen scale,
// brings the previous scale back at the end of that frame. Both are reported through the live table as a failure of
// R3HD_DRAW_SCALE. A scale the game was started with is never changed by itself, except with
//
//   R3HD_SCALE_WHEN_SLOW = off | on (default off; live; G6-P273, D-502; G6-P274, D-503). When the game gets fewer frames a
//       second than it wants for three seconds, and the graphics card is the reason (rex/r3hd_gpu_time.h: it works
//       all the time, or half of it and still has work left over), the highest lower scale that should fit is taken: from what was chosen down to
//       1280 x 720 (640 x 360 with R3HD_SCALE_LOWEST=0.5). Back up, one step at a time, when the measured time leaves room for ten seconds, or as an attempt after
//       two quiet minutes (a card that runs slowly to save power always looks busy). An attempt that was too much makes
//       the next wait twice as long. The wanted rate is the game's own 60 or the chosen limit; generated frames do not
//       count. A limit above 60 that no scale reaches is not worth a lower one. Loading, films at 30 frames and a slow
//       processor do not count: there the graphics card has time left.
//
// Everything here belongs to the renderer's own thread.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <rex/g6p196_frame_rate_config.h>
#include <rex/r3hd_live.h>

namespace r3hd_rescale {

inline constexpr const char* kName = "R3HD_DRAW_SCALE";  // "COLUMNSxROWS" in whole steps of 1280 x 720, or "1.5"; Vulkan: "0.5"

struct Scale {
  uint32_t x2 = 0, y2 = 0;  // in halves; 0: none
  bool operator==(const Scale&) const = default;
  explicit operator bool() const { return x2 != 0; }
  bool Rational() const { return x2 & 1; }                 // the 3:2 and 1:2 path (rex/g6p89_scale32.h)
  uint32_t X() const { return Rational() ? x2 : x2 / 2; }  // what the caches are given (the numerator at 3:2 and 1:2)
  uint32_t Y() const { return Rational() ? y2 : y2 / 2; }
  uint32_t Quarters() const { return x2 * y2; }            // the area in quarters of 1280 x 720
  uint32_t Packed() const { return x2 << 16 | y2; }        // r3hd_live::Table::draw_scale_x2
  static Scale From(uint32_t packed) { return {packed >> 16, packed & 0xFFFF}; }
};

inline Scale Parse(const char* text) {
  if (!text) return {};
  if (!std::strcmp(text, "1.5")) return {3, 3};
  if (!std::strcmp(text, "0.5")) return {1, 1};
  unsigned x = 0, y = 0;
  char end = 0;
  if (std::sscanf(text, "%1ux%1u%c", &x, &y, &end) != 2 || x < 1 || x > 4 || y < 1 || y > 3 || x < y) return {};
  return {x * 2, y * 2};
}

// Measured on Windows (G6-P240): about 145 MiB for each 1280 x 720 of area, and 28 MiB more with multisampling.
inline constexpr uint64_t kBytesPerQuarter = uint64_t(180) * 1024 * 1024 / 4;
// budget 0: the system does not say.
inline bool Fits(Scale from, Scale to, uint64_t used, uint64_t budget) {
  if (!budget || to.Quarters() <= from.Quarters()) return true;
  return used + (to.Quarters() - from.Quarters()) * kBytesPerQuarter <= budget;
}

// R3HD_SCALE_LOWEST=0.5 (G6-P304): R3HD_SCALE_WHEN_SLOW may go down to 640 x 360. Only the packages for small devices set it; Vulkan only.
inline bool HalfAllowed() {
  static const bool allowed = [] {
    const char* text = std::getenv("R3HD_SCALE_LOWEST");
    return text && !std::strcmp(text, "0.5");
  }();
  return allowed;
}

// The next lower scale: rows 3, 2, 1.5, 1, and 0.5 where it is allowed. The wide view keeps its shape as well as whole steps allow and
// has no 1.5 and no 0.5.
inline Scale Lower(Scale from) {
  if (from.x2 == from.y2) {
    return from.y2 == 6 ? Scale{4, 4} : from.y2 == 4 ? Scale{3, 3} : from.y2 == 3 ? Scale{2, 2} : from.y2 == 2 && HalfAllowed() ? Scale{1, 1} : Scale{};
  }
  const uint32_t rows = from.Y() - 1;
  if (!rows) return {};
  return {2 * ((from.X() * rows + from.Y() - 1) / from.Y()), 2 * rows};
}

// The next higher scale on the way down from `chosen`; none: that one runs.
inline Scale Higher(Scale runs, Scale chosen) {
  Scale above;
  for (Scale s = chosen; s && s != runs; s = Lower(s)) above = s;
  return above;
}

// One frame of the game. Times in microseconds.
struct Sample {
  uint64_t now = 0;
  uint32_t gpu = 0;          // the graphics card's work for a recent frame; 0: not known
  bool behind = false;       // the card had not finished the frame before when this one was handed over
  uint32_t target_x2 = 120;  // frames a second the game wants, in halves
};

// When to change, and to what (G6-P273, G6-P274).
class Pace {
 public:
  static constexpr uint64_t kSecond = 1000000, kGap = 2 * kSecond, kSettle = 15 * kSecond, kRest = 120 * kSecond;
  // Once a frame: the scale to take now; none: stay.
  Scale Next(const Sample& f, Scale runs, Scale chosen) {
    static const bool conservative = [] {
      const char* v = std::getenv("R3HD_SCALE_CONSERVATIVE");
      return v && !std::strcmp(v, "on");
    }();
    const uint64_t settle = conservative ? 60 * kSecond : kSettle;
    const uint64_t rest_base = conservative ? 300 * kSecond : kRest;
    const uint32_t room_need = conservative ? 30u : 10u;
    const double room_factor = conservative ? 0.65 : 0.80;
    const uint64_t since = f.now - last_;
    last_ = f.now;
    if (since > kGap) {
      // Safe transition (loading screen / level change): if previously lowered and last steady GPU time had headroom, upgrade here.
      const Scale above = Higher(runs, chosen);
      const bool safe_upgrade = conservative && above && gpu > 0 && Expect(runs, above, 0) <= 0.75 * goal_ &&
                                (f.now - changed_ >= settle << missed_);
      Restart(f.now);
      slow_ = room_ = 0;
      if (safe_upgrade) {
        Remember(runs, f.now);
        return raised_ = f.now, above;
      }
      return Scale{};
    }
    ++frames_;
    behind_ += f.behind;
    if (f.gpu) ++timed_, gpu_ += f.gpu;
    const uint64_t span = f.now - start_;
    if (span < kSecond) return {};
    const bool timed = timed_ * 2 >= frames_;
    const bool behind = behind_ * 5 >= frames_ * 4;
    each = double(span) / double(frames_);
    gpu = timed ? double(gpu_) / double(timed_) : 0;
    Restart(f.now);
    Learn(runs, f.now, timed);
    const bool card = timed ? gpu >= 0.88 * each || (behind && gpu >= 0.5 * each) : behind;
    const double original = f.target_x2 && f.target_x2 < 120 ? 2e6 / f.target_x2 : 1e6 / 60;
    const double wanted = timed && f.target_x2 > 120 ? 2e6 / f.target_x2 : original;
    if (raised_ && f.now - raised_ > 5 * rest_base) missed_ = 0;  // it held: what was too much is over
    if (card && each * kEnough > wanted) {
      room_ = 0;
      if (++slow_ < 3) return {};
      slow_ = 0;
      Scale to = timed ? Fits(runs, wanted) : Lower(runs);
      goal_ = wanted;
      if (!to && each * kEnough > original) {
        goal_ = original;
        to = Fits(runs, original);
        if (!to) for (Scale s = Lower(runs); s; s = Lower(s)) to = s;
      }
      if (!to) return {};
      if (raised_ && f.now - raised_ < 2 * settle) missed_ = std::min(missed_ + 1, 5u);
      Remember(runs, f.now);
      return raised_ = 0, to;
    }
    slow_ = 0;
    const Scale above = Higher(runs, chosen);
    if (!above) return {};
    const uint64_t rest = f.now - changed_;
    room_ = timed && Expect(runs, above, 0) <= room_factor * goal_ ? room_ + 1 : 0;
    const bool fits = room_ >= room_need && rest >= settle << missed_;
    if (!fits && (rest < rest_base << missed_ || each * kEnough > goal_)) return {};
    room_ = 0;
    Remember(runs, f.now);
    return raised_ = f.now, above;
  }
  void Reset() { *this = {}; }
  double each = 0, gpu = 0;  // of the last whole second, for the log

 private:
  static constexpr double kEnough = 0.93;  // 56 of 60
  // Not all of the card's work grows with the picture: it is (area + same_) times something. The last change tells how
  // much stays the same; before it, `guess` of the present work.
  double Expect(Scale runs, Scale at, double guess) const {
    const double same = same_ >= 0 ? same_ : guess / (1 - guess) * runs.Quarters();
    return gpu * (at.Quarters() + same) / (runs.Quarters() + same);
  }
  void Remember(Scale runs, uint64_t now) { before_ = runs, gpu_before_ = gpu, changed_ = now; }
  void Learn(Scale runs, uint64_t now, bool timed) {
    if (!gpu_before_ || !timed || runs == before_ || now - changed_ < 2 * kSecond) return;  // the first second is not typical
    const double by = (gpu_before_ - gpu) / (double(before_.Quarters()) - double(runs.Quarters()));
    if (now - changed_ < 5 * kSecond && by > 0) same_ = std::clamp(gpu / by - runs.Quarters(), 0.0, 2.0 * runs.Quarters());
    gpu_before_ = 0;
  }
  // The highest lower scale that should take at most nine tenths of the time.
  Scale Fits(Scale runs, double period) const {
    for (Scale s = Lower(runs); s; s = Lower(s))
      if (Expect(runs, s, 0.2) <= 0.9 * period) return s;
    return {};
  }
  void Restart(uint64_t now) { start_ = now, frames_ = timed_ = behind_ = gpu_ = 0; }
  uint64_t last_ = 0, start_ = 0, changed_ = 0, raised_ = 0, frames_ = 0, timed_ = 0, behind_ = 0, gpu_ = 0;
  uint32_t slow_ = 0, room_ = 0, missed_ = 0;
  double goal_ = 1e6 / 60, gpu_before_ = 0, same_ = -1;
  Scale before_;
};

// What the game's log says every ten seconds (G6-P283, D-512), for the support report: how fast it ran and what held it back.
class Load {
 public:
  struct Line {
    uint32_t pictures = 0, seconds = 0, slow_card = 0, slow_other = 0;  // slow: fewer than 93 % of the wanted rate
    double each_ms = 0, gpu_ms = 0;                                     // gpu_ms 0: not known
    explicit operator bool() const { return pictures != 0; }
  };
  // Once a frame. A line after ten whole seconds; loading and a window that slept are left out.
  Line Add(const Sample& f) {
    const uint64_t since = f.now - last_;
    last_ = f.now;
    if (since > Pace::kSecond) return frames_ = gpu_ = timed_ = behind_ = 0, start_ = f.now, Line{};
    ++frames_;
    behind_ += f.behind;
    if (f.gpu) ++timed_, gpu_ += f.gpu;
    const uint64_t span = f.now - start_;
    if (span < Pace::kSecond) return {};
    const double each = double(span) / double(frames_), gpu = timed_ * 2 >= frames_ ? double(gpu_) / double(timed_) : 0;
    if (each * 0.93 > 2e6 / f.target_x2) {
      const bool card = gpu ? gpu >= 0.88 * each || (behind_ * 5 >= frames_ * 4 && gpu >= 0.5 * each) : behind_ * 5 >= frames_ * 4;
      ++(card ? sum_.slow_card : sum_.slow_other);
    }
    ++sum_.seconds;
    sum_.pictures += uint32_t(frames_);
    span_ += span;
    if (gpu) gpu_sum_ += gpu * double(frames_), gpu_frames_ += frames_;
    frames_ = gpu_ = timed_ = behind_ = 0, start_ = f.now;
    if (sum_.seconds < 10) return {};
    Line line = sum_;
    line.each_ms = double(span_) / 1000 / line.pictures;
    line.gpu_ms = gpu_frames_ ? gpu_sum_ / 1000 / double(gpu_frames_) : 0;
    sum_ = {}, span_ = gpu_frames_ = 0, gpu_sum_ = 0;
    return line;
  }

 private:
  uint64_t last_ = 0, start_ = 0, frames_ = 0, gpu_ = 0, timed_ = 0, behind_ = 0, span_ = 0, gpu_frames_ = 0;
  double gpu_sum_ = 0;
  Line sum_;
};

// R3HD_SCALE_TRIAL=SECONDS (the packages for a device test only; off without it): a device that is fast enough would never show whether
// the change works. After so many seconds the next lower scale is taken for twenty seconds, once, unless the scale was lowered by itself before.
class Trial {
 public:
  enum class Step { kNone, kDown, kWait, kBack };
  explicit Trial(const char* text) {
    uint32_t seconds = 0;
    if (text && r3hd_rate::ParseStrictUint(text, seconds) && seconds <= 3600) after_ = uint64_t(seconds) * Pace::kSecond;
  }
  Step Next(uint64_t now, bool lowered) {
    if (!after_ || !now) return Step::kNone;
    if (!start_) start_ = now;
    if (!down_) {
      if (lowered) return after_ = 0, Step::kNone;
      if (now - start_ < after_) return Step::kNone;
      return down_ = now, Step::kDown;
    }
    if (now - down_ < 20 * Pace::kSecond) return Step::kWait;
    return after_ = 0, Step::kBack;
  }

 private:
  uint64_t after_ = 0, start_ = 0, down_ = 0;
};

class Control {
 public:
  // Set by the shader storage's own start: the caches made again need it too.
  std::filesystem::path cache_root;
  uint32_t title_id = 0;
  uint32_t shared_memory_bindings = 0;  // Vulkan: how the console's memory is bound

  // A render target or texture could not be made. Counts only at a scale that was chosen while the game ran.
  void NoteFailure() { failed_ = true; }

  // R3HD_SCALE_WHEN_SLOW: whether Due() wants to know about the graphics card.
  bool Watching() {
    return watching_.Get([] { return r3hd_live::Env("R3HD_SCALE_WHEN_SLOW").text() == "on"; });
  }

  // The wanted rate of the game's own pictures, in halves of a picture a second.
  uint32_t Target() {
    return target_.Get([] {
      const auto selected = r3hd_rate::SelectHybridOutputFromEnv();
      if (selected.Active()) return selected.source_x2;
      uint32_t fps = 0;
      if (r3hd_rate::ParseStrictUint(r3hd_live::Env("R3HD_SCALE_TARGET_FPS").c_str(), fps) && fps >= 20 && fps < 60) {
        return fps * 2u;
      }
      return r3hd_rate::ParseStrictUint(r3hd_live::Env("R3HD_EXP_NATIVE_FPS").c_str(), fps) && fps > 60 && fps <= 360
                 ? fps * 2 : 120u;
    });
  }
  Load load;

  // Asked once a frame. False costs two comparisons of the live table's generation.
  bool Due(Sample frame = {}) {
    now_ = Scale::From(r3hd_live::Shared().draw_scale_x2.load(std::memory_order_relaxed));
    if (failed_ && !previous_) failed_ = false;
    if (failed_) return true;
    const Scale wanted = wanted_.Get([] { return Parse(r3hd_live::Env(kName).c_str()); });
    // After a failure the same scale may be asked for again: only a new request clears the failure of the name.
    const bool again = refused_ && r3hd_live::Find(kName) != r3hd_live::State::kFailed;
    if (wanted == seen_ && !again) return Slow(frame);
    pace_.Reset();
    Chosen({});
    if (wanted && wanted != now_) return true;
    seen_ = wanted;  // nothing to do
    refused_ = false;
    return false;
  }
  // The graphics card is idle. False: nothing to change after all (refused, and said so).
  template <typename Supported, typename Memory>
  bool Begin(Scale& to, Supported supported, Memory memory) {
    retreat_ = failed_;
    failed_ = refused_ = false;
    if (retreat_) {
      to = previous_;
      Chosen({});
      return true;
    }
    if (own_) {
      to = own_;
      uint64_t used = 0, budget = 0;
      memory(used, budget);
      if (supported(to) && Fits(now_, to, used, budget)) return true;
      own_ = {};  // no room to go up again: it stays as it is
      return false;
    }
    to = seen_ = wanted_.Get([] { return Parse(r3hd_live::Env(kName).c_str()); });
    if (!supported(to)) return Refuse("unsupported");
    uint64_t used = 0, budget = 0;
    memory(used, budget);
    if (Test("budget")) budget = used + 1;
    if (!Fits(now_, to, used, budget)) return Refuse("memory");
    return true;
  }
  // The scales to try after `to` could not be made: what ran before, then the smallest.
  Scale Before() const { return now_; }
  void Done(Scale asked, Scale made) {
    const bool ok = asked == made && !retreat_;
    if (own_) {
      Chosen(ok && made != chosen_ ? chosen_ : Scale{});
      own_ = {};
    }
    previous_ = ok ? now_ : Scale{};  // after a way back this scale is the game's own again
    failed_ = false;
    if (!ok) Refuse("memory");
    r3hd_live::Shared().draw_scale_x2.store(made.Packed());
  }
  bool retreat() const { return retreat_; }
  const Pace& pace() const { return pace_; }

  // Hidden runs only: R3HD_TEST_RESCALE_FAIL = budget | create | later makes that step fail once.
  static bool Test(const char* step) {
    static const bool hidden = std::getenv("R3HD_NONINTRUSIVE") != nullptr;
    if (!hidden) return false;
    static r3hd_live::Cached<int> value;
    static uint32_t used = 0;
    const uint32_t generation = r3hd_live::Generation();
    const int now = value.Get([] {
      const auto v = r3hd_live::Env("R3HD_TEST_RESCALE_FAIL");
      return v.c_str() ? int(v.c_str()[0]) : 0;
    });
    if (now != step[0] || used == generation) return false;
    used = generation;
    return true;
  }

 private:
  // The scale the person chose, while a lower one runs; none: nothing was lowered. PC Settings tells it.
  void Chosen(Scale scale) {
    if (!scale) own_ = {};
    chosen_ = scale;
    r3hd_live::Shared().chosen_scale_x2.store(scale.Packed(), std::memory_order_relaxed);
  }
  bool Slow(Sample frame) {
    switch (now_ ? trial_.Next(frame.now, bool(chosen_)) : Trial::Step::kNone) {
      case Trial::Step::kNone: break;
      case Trial::Step::kWait: return false;
      case Trial::Step::kDown:
        own_ = Lower(now_);
        if (own_) chosen_ = now_;
        return bool(own_);
      case Trial::Step::kBack:
        pace_.Reset();
        own_ = chosen_;
        return bool(own_);
    }
    if (!Watching()) {
      if (chosen_) own_ = chosen_;  // switched off: back to the choice at once
      return bool(own_);
    }
    if (!now_) return false;
    frame.target_x2 = Target();
    own_ = pace_.Next(frame, now_, chosen_ ? chosen_ : now_);
    if (own_ && !chosen_) chosen_ = now_;  // published once it runs
    return bool(own_);
  }
  bool Refuse(const char* why) {
    r3hd_live::Fail(kName, why);
    refused_ = true;
    return false;
  }
  r3hd_live::Cached<Scale> wanted_;
  r3hd_live::Cached<bool> watching_;
  r3hd_live::Cached<uint32_t> target_;
  Pace pace_;
  Trial trial_{std::getenv("R3HD_SCALE_TRIAL")};
  Scale seen_, now_, previous_, chosen_, own_;
  bool failed_ = false, retreat_ = false, refused_ = false;
};

inline Control& Get() {
  static Control control;
  return control;
}

}  // namespace r3hd_rescale
