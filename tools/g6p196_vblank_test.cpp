// G6-P196 (D-416): unit tests for the exact rational guest vblank grid and the late-slot pull-in
// state machine (tools/g6p191_native120_vblank.h). No OS timers, GPU or game process.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>

#define REXLOG_INFO(...) ((void)0)
#define REXLOG_WARN(...) ((void)0)
#include "g6p191_native120_vblank.h"

static int g_pass = 0;
static int g_fail = 0;

static void Check(bool cond, const char* name) {
  if (cond) {
    ++g_pass;
  } else {
    ++g_fail;
    std::printf("FAIL: %s\n", name);
  }
}

int main() {
  // 1. G6-P196: exact rational vblank grid (no per-frame truncation drift).
  {
    for (uint32_t x2 : {165u, 237u, 288u, 480u}) {
      r3hd_native120::VblankGrid g;
      const uint64_t freq = 50000000ull;
      g.Configure(freq, x2, 1000ull);
      bool ok = true;
      uint64_t prev = 1000ull;
      for (uint64_t k = 1; k <= uint64_t(x2) * 60ull; ++k) {  // 120 s
        g.k = k;
        const uint64_t d = g.Deadline();
        const long double ideal = 1000.0L + (2.0L * freq * k) / x2;
        if (std::fabs(double(ideal - (long double)d)) > 1.0 || d <= prev) ok = false;
        prev = d;
      }
      Check(ok, "g6p196_vblank_grid_exact");
      g.k = uint64_t(x2) * 60ull;
      Check(g.Deadline() == 1000ull + 120ull * freq, "g6p196_vblank_grid_120s_exact");
    }
  }

  // 2. G6-P196: late-slot pull-in state machine and a discrete-event CP model.
  {
    using r3hd_native120::PullInState;
    {
      PullInState s;
      Check(!s.OnWaitBegin(), "g6p196_pull_first_wait_no_request");  // waiting before any fire
      s.OnFire();
      s.OnWaitEnd();                                                  // released by that fire
      Check(!s.OnWaitBegin(), "g6p196_pull_sustained_no_request");   // next wait before next fire
      s.OnFire();
      s.OnWaitEnd();
      s.OnFire();                                                     // CP busy: slot missed
      Check(s.OnWaitBegin(), "g6p196_pull_missed_requests");
      Check(s.TakeValidRequest(), "g6p196_pull_valid_request");
      s.OnFire();
      s.OnWaitEnd();
      s.OnFire();
      Check(s.OnWaitBegin(), "g6p196_pull_missed_again");
      s.OnFire();  // grid fired before the worker served the request: stale
      Check(!s.TakeValidRequest(), "g6p196_pull_stale_request_dropped");
      s.OnWaitEnd();
    }
    // Model: CP needs W after each release, the worker runs the grid at rate_x2 with or without
    // pull-in. Measures released-swap intervals (us).
    auto model = [](uint32_t rate_x2, double work_us, bool pull, double& mean, double& maxv,
                    double& minv, int& over_1_5) {
      const uint64_t freq = 10000000ull;  // 0.1 us ticks
      r3hd_native120::VblankGrid g;
      g.Configure(freq, rate_x2, 0);
      PullInState s;
      uint32_t lcg = 777u;
      auto w = [&]() {
        lcg = lcg * 1664525u + 1013904223u;
        return uint64_t((work_us + (double((lcg >> 8) & 0xFF) / 255.0 - 0.5) * 300.0) * 10.0);
      };
      uint64_t t_wait = w();
      uint64_t last_rel = 0;
      bool have_rel = false;
      double sum = 0.0;
      int n = 0;
      maxv = 0.0;
      minv = 1e9;
      over_1_5 = 0;
      const double period_us = 2000000.0 / double(rate_x2);
      for (int iter = 0; iter < 200000 && n < 4000; ++iter) {
        const uint64_t fire = g.Deadline();
        uint64_t rel = 0;
        if (t_wait <= fire) {
          const bool req = s.OnWaitBegin();
          if (pull && req && s.TakeValidRequest()) {
            s.OnFire();
            rel = t_wait;
            g.Reanchor(t_wait);
          } else {
            s.OnFire();
            g.Advance();
            rel = fire;
          }
          s.OnWaitEnd();
          if (have_rel) {
            const double iv = double(rel - last_rel) / 10.0;
            sum += iv;
            ++n;
            maxv = (std::max)(maxv, iv);
            minv = (std::min)(minv, iv);
            if (iv > period_us * 1.5) ++over_1_5;
          }
          last_rel = rel;
          have_rel = true;
          t_wait = rel + w();
        } else {
          s.OnFire();
          g.Advance();
        }
      }
      mean = n ? sum / n : 0.0;
    };
    double mean = 0, mx = 0, mn = 0;
    int over = 0;
    // GPU-limited Native240 (4.42 ms frames): pinned grid alternates 4.17 / 8.33 ms.
    model(480u, 4420.0, false, mean, mx, mn, over);
    Check(mx > 8000.0 && over > 100, "g6p196_model_fixed_grid_reproduces_double_period");
    model(480u, 4420.0, true, mean, mx, mn, over);
    Check(over == 0 && mx < 5000.0 && mean < 4500.0, "g6p196_model_pullin_removes_double_period");
    Check(mn >= 4166.0, "g6p196_model_pullin_never_faster_than_target");
    // Sustained (3.0 ms work at 240): identical to the fixed grid.
    double mean_f = 0, mx_f = 0, mn_f = 0;
    int over_f = 0;
    model(480u, 3000.0, false, mean_f, mx_f, mn_f, over_f);
    model(480u, 3000.0, true, mean, mx, mn, over);
    Check(std::fabs(mean - mean_f) < 0.5 && std::fabs(mean - 4166.67) < 1.0 && mn >= 4166.0 &&
              mx <= 4167.5,
          "g6p196_model_sustained_unchanged");
    // Fractional 82.5 Hz frame-generation source, GPU-limited at 12.8 ms.
    model(165u, 12800.0, true, mean, mx, mn, over);
    Check(over == 0 && mn >= 12121.0 && mx < 13300.0, "g6p196_model_pullin_82_5_hz");
    model(165u, 11000.0, true, mean, mx, mn, over);
    Check(std::fabs(mean - 12121.2) < 1.0, "g6p196_model_sustained_82_5_hz_exact");
  }

  // G6-P198 (D-420): only active, non-conflicting Unlimited sleeps without the final spin.
  {
    using namespace r3hd_native120;
    NativeFpsConfig unl{};
    unl.active = true;
    unl.unlimited = true;
    Check(UnlimitedVblankSleepOnlyFor(unl, nullptr), "g6p198_unlimited_sleep_only");
    Check(!UnlimitedVblankSleepOnlyFor(unl, "1"), "g6p198_unlimited_spin_ab_switch");
    Check(UnlimitedVblankSleepOnlyFor(unl, "0"), "g6p198_unlimited_spin_switch_only_1");
    NativeFpsConfig capped{};
    capped.active = true;
    capped.target_fps = 240;
    capped.target_x2 = 480;
    Check(!UnlimitedVblankSleepOnlyFor(capped, nullptr), "g6p198_capped_keeps_spin");
    Check(!UnlimitedVblankSleepOnlyFor(NativeFpsConfig{}, nullptr), "g6p198_original60_keeps_spin");
    NativeFpsConfig conflict = unl;
    conflict.active = false;
    conflict.refused_conflict = true;
    Check(!UnlimitedVblankSleepOnlyFor(conflict, nullptr), "g6p198_refused_conflict_keeps_spin");
    // The sleep returns at once when the deadline has passed and stays bounded (<= ~4 ms + slack).
    LARGE_INTEGER f, t0, t1;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t0);
    SleepUntilVblank(100, 1000, [] { return uint64_t(200); });
    QueryPerformanceCounter(&t1);
    Check((t1.QuadPart - t0.QuadPart) * 1000000 / f.QuadPart < 1000, "g6p198_sleep_past_deadline_returns");
    uint64_t q = 0;
    QueryPerformanceCounter(&t0);
    SleepUntilVblank(uint64_t(f.QuadPart), uint64_t(f.QuadPart), [&] { return q; });  // 1 s away
    QueryPerformanceCounter(&t1);
    const long long us = (t1.QuadPart - t0.QuadPart) * 1000000 / f.QuadPart;
    Check(us >= 3000 && us < 20000, "g6p198_sleep_bounded_to_4ms_leg");
  }

  std::printf("G6P196_VBLANK_TEST %s pass=%d fail=%d\n", g_fail == 0 ? "PASS" : "FAIL", g_pass, g_fail);
  return g_fail == 0 ? 0 : 1;
}
