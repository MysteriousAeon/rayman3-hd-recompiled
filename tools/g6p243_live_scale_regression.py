#!/usr/bin/env python3
"""G6-P243 (D-467) regression: the render resolution of the running game.

No game run. Without a compiler or a patched SDK those parts say so and are skipped.

1. Rules: tools/r3hd_rescale.h compiled and driven: requests, refusals, the way back, asking again.
2. Patch: every edit is in the SDK once.
3. Wiring: the setting is live, both hosts and the production build know it, and nothing reads the request at a start.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
SDK = ROOT / "external" / "rexglue-sdk"
sys.path.insert(0, str(TOOLS))

checks = failures = 0
skipped: list[str] = []


def check(ok: bool, label: str, detail: object = "") -> None:
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print(f"FAIL {label}  {detail}")


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


RULES_TEST = r'''
#include <rex/r3hd_gpu_time.h>
#include <rex/r3hd_rescale.h>
#include <cstdio>
using namespace r3hd_rescale;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
static uint64_t used = 1000, budget = 0;
static bool supported = true;
static uint32_t Runs() { return r3hd_live::Shared().draw_scale_x2.load(); }
static void Ask(const char* scale) { r3hd_live::Change({{kName, scale}}); }
// what a renderer does at the end of a frame; `can`: the caches can be made at the scale asked for
static bool Frame(Control& c, bool can = true) {
  if (!c.Due()) return false;
  Scale to;
  if (!c.Begin(to, [](Scale) { return supported; }, [](uint64_t& u, uint64_t& b) { u = used; b = budget; })) return true;
  c.Done(to, can ? to : c.Before());
  return true;
}
static bool Failed(const char* why) { std::string w; return r3hd_live::Find(kName, &w) == r3hd_live::State::kFailed && w == why; }
int Half() {  // G6-P304: started with R3HD_SCALE_LOWEST=0.5
  const Scale one = Parse("1x1"), half = Parse("0.5");
  CHECK(Lower(one) == half && !Lower(half) && Higher(half, one) == one && Lower(Parse("1.5")) == one && !Lower(Parse("2x1")));
  r3hd_live::Shared().draw_scale_x2.store(one.Packed());
  r3hd_live::Change({{"R3HD_SCALE_WHEN_SLOW", "on"}});
  Control c;
  uint64_t now = 5000000;
  const auto play = [&](double seconds, double cost) {
    int changes = 0;
    for (const uint64_t end = now + uint64_t(seconds * 1e6); now < end;) {
      const double gpu = cost * (0.2 + 0.8 * Scale::From(Runs()).Quarters() / 4), ms = std::max(gpu, 1000.0 / 60);
      now += uint64_t(ms * 1000);
      if (!c.Due({now, uint32_t(gpu * 1000), gpu > ms - 1})) continue;
      Scale to;
      if (!c.Begin(to, [](Scale) { return true; }, [](uint64_t& u, uint64_t& b) { u = b = 0; })) continue;
      c.Done(to, to);
      ++changes;
    }
    return changes;
  };
  CHECK(play(60, 15) == 0);                                                // fast enough
  CHECK(play(5, 30) == 1); CHECK(Runs() == half.Packed()); CHECK(play(3600, 30) <= 14);  // too slow for an hour: few attempts
  CHECK(r3hd_live::Shared().chosen_scale_x2.load() == one.Packed() || Runs() == one.Packed());
  return failures != 0;
}
int Tried() {  // G6-P309: started with R3HD_SCALE_LOWEST=0.5 and R3HD_SCALE_TRIAL=240
  const Scale one = Parse("1x1"), half = Parse("0.5");
  for (const char* slow : {"on", "off"}) {
    r3hd_live::Shared().draw_scale_x2.store(one.Packed());
    r3hd_live::Change({{"R3HD_SCALE_WHEN_SLOW", slow}});
    Control c;
    uint64_t now = 5000000;
    const auto play = [&](double seconds, uint32_t gpu) {
      int changes = 0;
      for (const uint64_t end = now + uint64_t(seconds * 1e6); now < end;) {
        now += std::max(gpu, 16667u);
        if (!c.Due({now, gpu, gpu > 16667})) continue;
        Scale to;
        if (!c.Begin(to, [](Scale) { return true; }, [](uint64_t& u, uint64_t& b) { u = b = 0; })) continue;
        c.Done(to, to);
        ++changes;
      }
      return changes;
    };
    CHECK(play(239, 5000) == 0); CHECK(play(2, 5000) == 1); CHECK(Runs() == half.Packed());
    CHECK(r3hd_live::Shared().chosen_scale_x2.load() == one.Packed());
    CHECK(play(17, 5000) == 0); CHECK(play(4, 5000) == 1); CHECK(Runs() == one.Packed());   // back, and only once
    CHECK(r3hd_live::Shared().chosen_scale_x2.load() == 0); CHECK(play(3600, 5000) == 0);
  }
  r3hd_live::Shared().draw_scale_x2.store(one.Packed());
  r3hd_live::Change({{"R3HD_SCALE_WHEN_SLOW", "on"}});
  Trial t("240"); CHECK(t.Next(1, false) == Trial::Step::kNone && t.Next(2, true) == Trial::Step::kNone);
  CHECK(t.Next(400 * Pace::kSecond, false) == Trial::Step::kNone);                          // lowered by itself before: no trial
  Trial none(nullptr), bad("x"); CHECK(none.Next(9e12, false) == Trial::Step::kNone && bad.Next(9e12, false) == Trial::Step::kNone);
  return failures != 0;
}
int main(int argc, char**) {
  if (argc > 2) return Tried();
  if (argc > 1) return Half();
  CHECK(Parse("0.5").Rational() && Parse("0.5").X() == 1 && Parse("0.5").Quarters() == 1 && Parse("0.5").Packed() == (1u << 16 | 1));
  CHECK(Parse("1x1").Packed() == (2u << 16 | 2)); CHECK(Parse("4x3").Packed() == (8u << 16 | 6)); CHECK(Parse("3x2").X() == 3);
  CHECK(Parse("1.5").Rational() && Parse("1.5").X() == 3 && Parse("1.5").Quarters() == 9); CHECK(Parse("2x2").Y() == 2);
  for (const char* bad : {"", "0x0", "5x3", "3x4", "2x3", "2", "2x", "2x2x", "x2", "auto", "-1x1", "22x2", "1.50"}) CHECK(!Parse(bad));
  CHECK(!Parse(nullptr));
  const Scale one = Parse("1x1"), three = Parse("3x3");
  CHECK(Fits(one, three, 10, 0)); CHECK(Fits(three, one, 10, 1)); CHECK(!Fits(one, three, 0, 1000ull << 20));
  CHECK(Fits(one, three, 0, 1440ull << 20)); CHECK(!Fits(one, three, 1, 1440ull << 20));
  Control c;
  CHECK(!Frame(c));                                      // the renderer has not started and nobody asked
  r3hd_live::Shared().draw_scale_x2.store(Parse("2x2").Packed());
  CHECK(!Frame(c)); c.NoteFailure(); CHECK(!Frame(c));   // the scale of the start never changes by itself
  Ask("2x2"); CHECK(!Frame(c));                          // it runs already
  Ask("3x3"); CHECK(Frame(c)); CHECK(Runs() == three.Packed()); CHECK(!Frame(c));
  CHECK(r3hd_live::Find(kName) == r3hd_live::State::kAdopted);
  c.NoteFailure(); CHECK(Frame(c)); CHECK(Runs() == Parse("2x2").Packed()); CHECK(Failed("memory"));  // later: back
  c.NoteFailure(); CHECK(!Frame(c));                     // and no further back
  Ask("2x2"); Ask("3x3"); CHECK(Frame(c)); CHECK(Runs() == three.Packed());  // asked again before the renderer looked
  Ask("4x3"); CHECK(Frame(c, false)); CHECK(Runs() == three.Packed()); CHECK(Failed("memory")); CHECK(!Frame(c));
  budget = 1001; Ask("4x3"); CHECK(!Frame(c));           // the same value: no new request
  Ask("3x3"); CHECK(!Frame(c)); Ask("4x3"); CHECK(Frame(c)); CHECK(Runs() == three.Packed()); CHECK(Failed("memory"));
  Ask("1x1"); CHECK(Frame(c)); CHECK(Runs() == one.Packed());                 // less memory is always possible
  budget = 0; supported = false; Ask("2x2"); CHECK(Frame(c)); CHECK(Runs() == one.Packed()); CHECK(Failed("unsupported"));
  supported = true; Ask("1.5"); CHECK(Frame(c)); CHECK(Runs() == (3u << 16 | 3));
  Ask("nonsense"); CHECK(!Frame(c)); Ask(""); CHECK(!Frame(c)); CHECK(Runs() == (3u << 16 | 3));
  // G6-P273: slow because of the graphics card
  CHECK(Lower(three) == Parse("2x2") && Lower(Parse("2x2")) == Parse("1.5") && Lower(Parse("1.5")) == one && !Lower(one));
  CHECK(Lower(Parse("4x3")) == Parse("3x2") && Lower(Parse("3x2")) == Parse("2x1") && !Lower(Parse("2x1")) && Lower(Parse("4x2")) == Parse("2x1"));
  uint64_t now = 5000000;
  // `seconds` of frames of `ms`; returns how often the scale changed
  const auto play = [&](Control& c, double seconds, double ms, bool behind, bool can = true) {
    int changes = 0;
    for (const uint64_t end = now + uint64_t(seconds * 1e6); now < end;) {
      now += uint64_t(ms * 1000);
      if (!c.Due({now, 0, behind})) continue;
      Scale to;
      if (!c.Begin(to, [](Scale) { return true; }, [](uint64_t& u, uint64_t& b) { u = used; b = budget; })) continue;
      c.Done(to, can ? to : c.Before());
      ++changes;
    }
    return changes;
  };
  const auto chosen = [] { return r3hd_live::Shared().chosen_scale_x2.load(); };
  Control d; budget = 0; r3hd_live::Shared().draw_scale_x2.store(three.Packed()); Ask("");
  CHECK(play(d, 60, 25, true) == 0);                     // off: slow as it may be
  r3hd_live::Change({{"R3HD_SCALE_WHEN_SLOW", "on"}});
  CHECK(play(d, 60, 16.67, true) == 0);                  // 60 a second
  CHECK(play(d, 60, 33.3, false) == 0);                  // a film, a slow processor: the card has time
  CHECK(play(d, 2.5, 25, true) == 0);                    // too short
  CHECK(play(d, 1.5, 16.67, false) == 0); CHECK(play(d, 2.5, 25, true) == 0);
  play(d, 2, 16.67, false); CHECK(play(d, 10, 300, false) == 0);                   // loading: the card waits
  CHECK(play(d, 20, 2500, true) == 0);                   // a window that slept
  Control e; CHECK(play(e, 7, 900, true) == 1); CHECK(Runs() == Parse("2x2").Packed());  // one picture a second is slow, too
  r3hd_live::Shared().draw_scale_x2.store(three.Packed()); r3hd_live::Shared().chosen_scale_x2.store(0);
  CHECK(play(d, 4, 25, true) == 1); CHECK(Runs() == Parse("2x2").Packed()); CHECK(chosen() == three.Packed());
  CHECK(play(d, 110, 16.67, false) == 0);
  CHECK(play(d, 15, 16.67, false) == 1); CHECK(Runs() == three.Packed()); CHECK(chosen() == 0);   // tried again
  CHECK(play(d, 4, 25, true) == 1); CHECK(play(d, 230, 16.67, false) == 0); CHECK(play(d, 15, 16.67, false) == 1);  // twice as long
  CHECK(play(d, 660, 16.67, false) == 0);                // ten minutes without trouble: forgotten
  CHECK(play(d, 8, 25, true) == 2); CHECK(Runs() == Parse("1.5").Packed()); CHECK(chosen() == three.Packed());
  CHECK(play(d, 125, 16.67, false) == 1); CHECK(Runs() == Parse("2x2").Packed()); CHECK(chosen() == three.Packed());
  CHECK(play(d, 4, 25, true) == 1); CHECK(play(d, 230, 16.67, false) == 0); CHECK(play(d, 15, 16.67, false) == 1);  // twice as long
  budget = 1001; CHECK(play(d, 600, 16.67, false) == 0); CHECK(Runs() == Parse("2x2").Packed()); budget = 0;  // no room
  CHECK(play(d, 20, 40, true) == 2); CHECK(Runs() == one.Packed());          // 1x is the end
  Ask("2x2"); CHECK(play(d, 1, 16.67, false) == 1); CHECK(Runs() == Parse("2x2").Packed()); CHECK(chosen() == 0);  // a new choice counts
  CHECK(play(d, 4, 25, true) == 1); CHECK(Runs() == Parse("1.5").Packed());
  r3hd_live::Change({{"R3HD_SCALE_WHEN_SLOW", "off"}});
  CHECK(play(d, 1, 25, true) == 1); CHECK(Runs() == Parse("2x2").Packed()); CHECK(chosen() == 0); CHECK(play(d, 9, 25, true) == 0);
  r3hd_live::Change({{"R3HD_SCALE_WHEN_SLOW", "on"}});
  CHECK(play(d, 4, 25, true, false) >= 1); CHECK(Runs() == Parse("2x2").Packed()); CHECK(chosen() == 0);  // could not be made
  // G6-P274: with the card's own time. A card that needs `cost` ms for a frame at 3x3, a quarter of it at any size; a frame
  // comes when the card, the processor (`cpu`) and the clock (`every`) are ready. `eco`: it slows down when it has time.
  const auto card = [&](Control& c, double seconds, double cost, double cpu = 0, double every = 1000.0 / 60, bool eco = false) {
    int changes = 0;
    for (const uint64_t end = now + uint64_t(seconds * 1e6); now < end;) {
      double gpu = cost * (0.25 + 0.75 * Scale::From(Runs()).Quarters() / 36);
      const double ms = std::max({gpu, cpu, every});
      if (eco) gpu = std::max(gpu, 0.7 * ms);
      now += uint64_t(ms * 1000);
      if (!c.Due({now, uint32_t(gpu * 1000), gpu > ms - 1})) continue;
      Scale to;
      if (!c.Begin(to, [](Scale) { return true; }, [](uint64_t& u, uint64_t& b) { u = b = 0; })) continue;
      c.Done(to, to);
      ++changes;
    }
    return changes;
  };
  const auto fresh = [&](const char* scale) {
    now += 5000000;
    Ask(""); r3hd_live::Shared().draw_scale_x2.store(Parse(scale).Packed()); r3hd_live::Shared().chosen_scale_x2.store(0);
  };
  const auto at = [](const char* scale) { return Runs() == Parse(scale).Packed(); };
  { Control c; fresh("3x3"); CHECK(card(c, 600, 15.5) == 0); }                       // busy, but fast enough
  { Control c; fresh("3x3"); CHECK(card(c, 600, 9, 22) == 0); }                      // the processor is slow
  { Control c; fresh("3x3"); CHECK(card(c, 5, 100) == 1); CHECK(at("1x1")); }        // hopeless: straight to the end, once
  { Control c; fresh("3x3"); CHECK(card(c, 5, 20) == 1); CHECK(at("2x2"));
    CHECK(card(c, 40, 6) == 1); CHECK(at("3x3")); CHECK(chosen() == 0); }            // the hard place is over: back within 40 s
  { Control c; fresh("3x3"); card(c, 5, 60); CHECK(at("1x1")); CHECK(card(c, 90, 5) == 3); CHECK(at("3x3")); }
  { Control c; fresh("3x3"); const int n = card(c, 3600, 20); CHECK(n <= 13); CHECK(at("2x2")); }  // an hour too slow
  { Control c; fresh("3x3"); int n = 0; for (int i = 0; i < 60; ++i) n += card(c, 10, 20) + card(c, 10, 8); CHECK(n <= 24); }
  { Control c; fresh("3x3"); card(c, 5, 20); CHECK(card(c, 130, 6, 0, 1000.0 / 60, true) == 1); CHECK(at("3x3")); }  // saves power
  { Control c; fresh("3x3"); CHECK(card(c, 300, 13, 0, 1000.0 / 60) == 0);
    r3hd_live::Change({{"R3HD_EXP_NATIVE_FPS", "120"}});                              // 120 frames wanted
    CHECK(card(c, 5, 13, 0, 1000.0 / 120) == 1); CHECK(at("2x2") || at("1.5"));
    Control e2; fresh("3x3"); CHECK(card(e2, 600, 13, 0, 1000.0 / 60) == 0);          // a 60 Hz screen holds it back
    Control e3; fresh("1.5"); CHECK(card(e3, 600, 35, 0, 1000.0 / 120) == 0); CHECK(at("1.5"));  // 120 is out of reach, 60 is not
    Control e4; fresh("2x2"); CHECK(card(e4, 6, 40, 0, 1000.0 / 120) == 1);           // not even 60: for 60
    r3hd_live::Change({{"R3HD_EXP_NATIVE_FPS", ""}}); }
  { Control c; fresh("4x3"); CHECK(card(c, 5, 15) == 1); CHECK(at("3x2")); }          // the wide view
  // G6-P283: the line for the support report, every ten measured seconds
  { Load l; Load::Line got; uint64_t t = 5000000; int lines = 0;
    const auto run = [&](double seconds, uint32_t ms, uint32_t gpu, bool behind) {
      for (const uint64_t end = t + uint64_t(seconds * 1e6); t < end;) {
        t += ms * 1000;
        if (const auto line = l.Add({t, gpu * 1000, behind, 120})) got = line, ++lines;
      }
    };
    run(9, 16, 4, false); CHECK(lines == 0); run(3, 16, 4, false); CHECK(lines == 1);
    CHECK(got.seconds == 10 && got.slow_card == 0 && got.slow_other == 0 && got.each_ms > 15.9 && got.each_ms < 16.1);
    CHECK(got.gpu_ms > 3.9 && got.gpu_ms < 4.1 && got.pictures > 600);
    l = {}; run(12, 30, 28, true); CHECK(lines == 2 && got.slow_card >= 8 && got.slow_other == 0);     // the card
    l = {}; run(12, 30, 5, false); CHECK(lines == 3 && got.slow_other >= 8 && got.slow_card == 0);     // something else
    l = {}; run(12, 30, 0, true); CHECK(lines == 4 && got.slow_card >= 8);                             // no times: still told apart
    run(600, 2000, 5, false); CHECK(lines == 4); }                                             // loading, a window that slept
  { r3hd_gpu_time::Frames f; const auto read = [](uint32_t slot, uint64_t& b, uint64_t& e) { b = slot * 100; e = b + 30; return true; };
    CHECK(f.Take(9, 1, read) == 0); f.Recorded(1); f.FrameEnd(1); f.Recorded(2); f.Recorded(3); f.FrameEnd(3);
    CHECK(f.Take(2, 1, read) == 0); CHECK(f.Take(3, 2, read) == 121); CHECK(f.Take(3, 2, read) == 0);
    f.FrameEnd(4); CHECK(f.Take(4, 1, read) == 0);                                   // a submission without stamps
    for (uint64_t s = 5; s < 305; ++s) f.Recorded(s); f.FrameEnd(304); CHECK(f.Take(400, 1, read) == 0);  // too many
    f.Recorded(305); f.FrameEnd(305); CHECK(f.Take(305, 1, read) == 31); }
  return failures != 0;
}
#if defined(_WIN32)
extern "C" r3hd_live::Table* R3HDLiveTable() { static r3hd_live::Table t; return &t; }
#endif
'''


def rules_checks(tmp: Path) -> None:
    fixed = Path(r"C:\Program Files\LLVM\bin\clang++.exe")
    cxx = shutil.which("clang++") or (str(fixed) if fixed.is_file() else None) or shutil.which("g++")
    if not cxx:
        skipped.append("C++ compiler")
        return
    include = tmp / "include" / "rex"
    include.mkdir(parents=True)
    for name in ("r3hd_rescale.h", "r3hd_gpu_time.h", "g6p196_frame_rate_config.h", "r3hd_live.h"):
        shutil.copyfile(TOOLS / name, include / name)
    source, exe = tmp / "rescale_test.cpp", tmp / "rescale_test.exe"
    source.write_text(RULES_TEST, encoding="utf-8")
    built = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS",
                            f"-I{tmp / 'include'}", str(source), "-o", str(exe)], capture_output=True, text=True, errors="replace")
    check(built.returncode == 0, "the rules test compiles without warnings", built.stderr[-1500:])
    if built.returncode == 0:
        ran = subprocess.run([str(exe)], capture_output=True, text=True)
        check(ran.returncode == 0, "the rules test passes", ran.stdout)
        ran = subprocess.run([str(exe), "half"], capture_output=True, text=True, env={**os.environ, "R3HD_SCALE_LOWEST": "0.5"})
        check(ran.returncode == 0, "the rules test passes with 640 x 360 allowed", ran.stdout)
        ran = subprocess.run([str(exe), "a", "trial"], capture_output=True, text=True, env={**os.environ, "R3HD_SCALE_LOWEST": "0.5", "R3HD_SCALE_TRIAL": "240"})
        check(ran.returncode == 0, "one trial of the change, down and back", ran.stdout)


def patch_checks() -> None:
    installed = SDK / "include" / "rex" / "r3hd_rescale.h"
    if not installed.is_file():
        skipped.append("patched SDK")
        return
    import g6p243_live_scale_patch as patch
    check(installed.read_bytes() == (TOOLS / "r3hd_rescale.h").read_bytes(), "r3hd_rescale.h is installed")
    for rel, edits in patch.EDITS.items():
        source = text(SDK / rel)
        check(all(source.count(after) == 1 for _, after in edits), f"{rel}: every edit is there once",
              [after[:60] for _, after in edits if source.count(after) != 1])


def wiring_checks() -> None:
    apply, session, app = (text(TOOLS / "m2_host" / name) for name in ("r3hd_live_apply.h", "r3hd_live_session.h", "r3hd_app.h"))
    check('{"render_scale", "", When::kRebuild}' in apply, "the setting changes while the game runs")
    check('kDrawScaleEnv = "R3HD_DRAW_SCALE"' in apply and 'kName = "R3HD_DRAW_SCALE"' in text(TOOLS / "r3hd_rescale.h"),
          "both sides use one name")
    check("SettleScale();" in session and "live->WindowResized();" in app, "a failure returns to the setting; Auto follows the window")
    check('{"scale_when_slow", "R3HD_SCALE_WHEN_SLOW", When::kNow}' in apply and "$env:R3HD_SCALE_WHEN_SLOW = $ScaleWhenSlow" in text(TOOLS / "play.ps1")
          and '"R3HD_SCALE_WHEN_SLOW": "ScaleWhenSlow"' in text(TOOLS / "linux/r3hd_play.py"), "G6-P273: both starts and PC Settings pass it on")
    for name in ("play.ps1", "linux/r3hd_play.py"):
        source = text(TOOLS / name)
        check("R3HD_DRAW_SCALE" in source and "R3HD_TEST_RESCALE_FAIL" in source, f"{name} keeps both names out of a start")
    bat = text(TOOLS / "build_milestone8.bat")
    check(bat.count("g6p243_live_scale_patch.py ||") == 1 and bat.count("g6p243_live_scale_regression.py ||") == 1
          and bat.index("g6p243_live_scale_patch.py") > bat.index("g6p242_msaa_patch.py"), "the production build patches and tests it")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="g6p243_") as folder:
        rules_checks(Path(folder))
    patch_checks()
    wiring_checks()
    for name in skipped:
        print(f"SKIPPED without: {name}")
    print(f"G6P243_LIVE_SCALE_REGRESSION {'PASS' if not failures else 'FAIL'} passed={checks - failures}/{checks}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
