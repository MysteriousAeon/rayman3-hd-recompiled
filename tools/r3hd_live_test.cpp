// G6-P221 (D-450): standalone test of r3hd_live.h (no runtime linked: the linker fallback supplies the table).
#include "r3hd_live.h"

#include <cstdio>
#include <cstring>
#include <thread>

static int checks = 0, fails = 0;
#define CHECK(c) (++checks, (c) ? (void)0 : (void)(++fails, std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c)))

static void SetEnv(const char* name, const char* value) {
#if defined(_WIN32)
  _putenv_s(name, value);
#else
  setenv(name, value, 1);
#endif
}

using namespace r3hd_live;

static int parses = 0;
static bool On() {
  static Cached<bool> c;
  return c.Get([] {
    ++parses;
    const Value v = Env("R3HD_T_ON");
    return v.c_str() && !std::strcmp(v.c_str(), "on");
  });
}
static std::string Text() {
  static Cached<std::string> c;
  return c.Get([] { return Env("R3HD_T_TEXT").text(); });
}
struct Pair {
  int a, b;
};
static const Pair& Both() {
  static Cached<Pair> c;
  return c.Get([] {
    const Value a = Env("R3HD_T_A"), b = Env("R3HD_T_B");
    return Pair{a.c_str() ? std::atoi(a.c_str()) : 0, b.c_str() ? std::atoi(b.c_str()) : 0};
  });
}

static std::vector<std::string> log_lines;

int main() {
  SetEnv("R3HD_T_ON", "on");
  CHECK(Shared().generation.load() == 1);
  CHECK(On() && On() && parses == 1);                    // parsed once, like the function static it replaces
  CHECK(Find("R3HD_T_ON") == State::kLaunch);
  SetEnv("R3HD_T_ON", "off");
  CHECK(On() && parses == 1);                            // the environment itself is never polled
  SetEnv("R3HD_T_ON", "on");
  CHECK(Env("R3HD_T_MISSING").c_str() == nullptr);

  Shared().log = [](const char* line) { log_lines.push_back(line); };
  CHECK(Change({{"R3HD_T_ON", "on"}}) == 0 && Generation() == 1 && log_lines.empty());  // same value: nothing happens
  CHECK(Change({{"R3HD_T_ON", "off"}}) == 1 && Generation() == 2);
  CHECK(Find("R3HD_T_ON") == State::kPending && Peek("R3HD_T_ON") == "off");
  CHECK(Find("R3HD_T_ON") == State::kPending);           // Peek is not adoption
  CHECK(!On() && parses == 2 && Find("R3HD_T_ON") == State::kAdopted);
  CHECK(log_lines.size() == 2 && log_lines[0].find("live change name=R3HD_T_ON from=on to=off") != std::string::npos &&
        log_lines[1].find("live adopted name=R3HD_T_ON value=off") != std::string::npos);
  CHECK(Change({{"R3HD_T_ON", "on"}}) == 1 && On());     // and back
  CHECK(Change({{"R3HD_T_ON", ""}}) == 1 && !On() && Peek("R3HD_T_ON").empty());  // unset hides the launch value

  const int before = parses;                             // another name's change: one re-parse, same value
  CHECK(Change({{"R3HD_T_TEXT", "x"}}) == 1 && !On() && !On() && parses == before + 1 && Text() == "x");
  CHECK(Find("R3HD_T_ON") == State::kAdopted);

  Fail("R3HD_T_TEXT", "no device");
  std::string why;
  CHECK(Find("R3HD_T_TEXT", &why) == State::kFailed && why == "no device");
  CHECK(Change({{"R3HD_T_TEXT", "y"}}) == 1 && Find("R3HD_T_TEXT") == State::kPending);  // a new value clears it

  // Frame generation reports what it does, once per change of state.
  {
    using F = FrameGen;
    log_lines.clear();
    FrameGenWatch w;
    F s = F::kOff;
    CHECK(FrameGenNow() == F::kOff);
    for (int i = 0; i < 8; ++i) s = w.Source(false, false, false, false);
    CHECK(s == F::kStarting);
    for (int i = 0; i < 60; ++i) ReportFrameGen(s = w.Source(true, false, false, false));
    CHECK(s == F::kActive && FrameGenNow() == F::kActive && log_lines.size() == 2);
    CHECK(w.Source(false, false, false, false) == F::kActive);           // one skipped frame is not a state
    CHECK(w.Source(false, false, true, false) == F::kDisplayPause && w.Source(false, true, false, false) == F::kDisplayLimit &&
          w.Source(false, false, false, true) == F::kGpuPause);
    for (int i = 0; i < 120; ++i) s = w.Source(false, false, false, false);
    CHECK(s == F::kUneven);                                             // on, but nothing is generated
    for (int i = 0; i < 60; ++i) s = w.Source(true, false, false, false);
    CHECK(s == F::kActive);
    for (int i = 0; i < 200; ++i) s = w.Source(i & 1, false, false, false);
    CHECK(s == F::kActive);                                             // half: no flapping
    ReportFrameGen(F::kOff);
    CHECK(log_lines.back() == "R3HD live frame_gen state=off before=active");
  }

  // A batch is one step: no reader ever sees half of it, and a kept reference stays valid.
  Shared().log = nullptr;
  CHECK(Change({{"R3HD_T_A", "0"}, {"R3HD_T_B", "0"}}) == 2);
  const Pair& kept = Both();
  std::atomic<bool> stop{false};
  std::atomic<int> torn{0}, reads{0};
  std::vector<std::thread> readers;
  for (int i = 0; i < 4; ++i) {
    readers.emplace_back([&] {
      while (!stop) {
        const Pair& p = Both();
        if (p.a != p.b) ++torn;
        ++reads;
      }
    });
  }
  for (int i = 1; i <= 3000; ++i) Change({{"R3HD_T_A", std::to_string(i)}, {"R3HD_T_B", std::to_string(i)}});
  while (reads < 1000) std::this_thread::yield();
  stop = true;
  for (auto& t : readers) t.join();
  CHECK(Both().a == 3000 && Both().b == 3000);
  CHECK(kept.a == 0 && kept.b == 0);
  std::printf("torn=%d reads=%d\n", torn.load(), reads.load());
  CHECK(torn == 0);

  std::printf("R3HD_LIVE_TEST %s checks=%d fails=%d\n", fails ? "FAIL" : "OK", checks, fails);
  return fails ? 1 : 0;
}
