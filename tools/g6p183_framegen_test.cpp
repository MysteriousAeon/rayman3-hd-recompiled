// G6-P183: Deterministic host unit test for r3hd_fg::GuardState and Engine lifecycle/safety rules.
// No GPU, window, or physical device access.
#include "g6p182_framegen.h"

#include <cstdio>
#include <cstdlib>

static int g_checks = 0;
static int g_fails = 0;

#define CHECK(cond, msg)                                       \
  do {                                                         \
    ++g_checks;                                                \
    if (!(cond)) {                                             \
      ++g_fails;                                               \
      std::fprintf(stderr, "FAIL: %s (line %d)\n", msg, __LINE__); \
    }                                                          \
  } while (0)

int main() {
  using r3hd_fg::GuardState;

  // 1. Default-off safety
  CHECK(!r3hd_fg::Enabled(), "default-off when R3HD_EXP_FRAMEGEN unset");

  // 2. Nominal GPU samples stay admitted
  {
    GuardState g{};
    for (int i = 0; i < 20; ++i) {
      g.RecordGpuSample(1600.0);
      CHECK(g.CheckBudgetAndTick(), "nominal 1.6 ms stays admitted");
    }
    CHECK(!g.budget_locked_, "not locked on nominal samples");
    CHECK(g.budget_overrun_strikes_ == 0, "zero strikes on nominal samples");
  }

  // 3. P8 clock-ramp warmup (first 8 samples) does not strike; post-warmup transient spike triggers cooldown (120 frames), then recovers!
  {
    GuardState g{};
    for (uint32_t i = 0; i < GuardState::kWarmupSamples; ++i) {
      g.RecordGpuSample(12500.0);  // P8 idle clock during intro movie
      CHECK(g.CheckBudgetAndTick(), "P8 warmup sample does not trip cooldown");
    }
    CHECK(g.budget_overrun_strikes_ == 0, "zero strikes during P8 warmup");

    g.RecordGpuSample(11200.0);  // > 10000 us after warmup
    CHECK(g.budget_overrun_strikes_ == 1, "strike 1 recorded");
    CHECK(!g.budget_locked_, "not in extended backoff on 1 transient spike");
    for (uint32_t i = 0; i < GuardState::kCooldownStrike1; ++i) {
      CHECK(!g.CheckBudgetAndTick(), "skipped during strike-1 cooldown");
    }
    CHECK(g.CheckBudgetAndTick(), "recovered after 120-frame cooldown");
    // 30 clean midpoints decay strike counter back to 0
    for (uint32_t i = 0; i < GuardState::kCleanDecayMidpoints; ++i) {
      g.RecordGpuSample(1500.0);
    }
    CHECK(g.budget_overrun_strikes_ == 0, "strikes decayed to 0 after 30 clean midpoints");
  }

  // 4. Three sustained post-warmup overruns enter extended 600-frame backoff (never permanent session lock) and recover when GPU speeds up
  {
    GuardState g{};
    for (uint32_t i = 0; i < GuardState::kWarmupSamples; ++i) g.RecordGpuSample(1500.0);
    g.RecordGpuSample(11000.0);
    g.RecordGpuSample(11100.0);
    g.RecordGpuSample(11200.0);
    CHECK(g.budget_locked_, "extended backoff active after 3 overrun strikes");
    for (uint32_t i = 0; i < GuardState::kCooldownStrike3; ++i) {
      CHECK(!g.CheckBudgetAndTick(), "skipped during 600-frame extended backoff");
    }
    CHECK(g.CheckBudgetAndTick(), "re-probes cleanly after extended backoff");
    g.RecordGpuSample(1400.0);
    CHECK(!g.budget_locked_, "clears extended backoff on clean probe");
    g.ResetForResolutionChange();
    CHECK(!g.budget_locked_, "unlocked after resolution change");
    CHECK(g.CheckBudgetAndTick(), "admitted again after resolution change");
  }

  // 5. V-Sync 60 Hz refresh mismatch (Present+wait > 11.5 ms for 4 consecutive visible frames)
  {
    GuardState g{};
    // 120 Hz V-Sync (~8.3 ms) never trips
    for (int i = 0; i < 10; ++i) {
      CHECK(!g.RecordPresentTiming(true, true, 8350), "120 Hz V-Sync does not trip");
    }
    CHECK(!g.vsync_refresh_limited_, "not limited at 120 Hz");

    // Occluded frames never trip V-Sync mismatch
    for (int i = 0; i < 10; ++i) {
      CHECK(!g.RecordPresentTiming(false, true, 16667), "occluded frames do not trip");
    }
    CHECK(!g.vsync_refresh_limited_, "not limited while occluded");

    // V-Sync Off never trips even on slow Present
    for (int i = 0; i < 10; ++i) {
      CHECK(!g.RecordPresentTiming(true, false, 16667), "V-Sync Off does not trip");
    }
    CHECK(!g.vsync_refresh_limited_, "not limited with V-Sync Off");

    // 3 slow visible V-Sync frames + 1 fast frame resets streak
    CHECK(!g.RecordPresentTiming(true, true, 16600), "slow 1");
    CHECK(!g.RecordPresentTiming(true, true, 16600), "slow 2");
    CHECK(!g.RecordPresentTiming(true, true, 16600), "slow 3");
    CHECK(!g.RecordPresentTiming(true, true, 8200), "fast resets streak");
    CHECK(!g.vsync_refresh_limited_, "still not limited after streak reset");

    // 4 consecutive slow visible V-Sync frames trip vsync_refresh_limited_
    CHECK(!g.RecordPresentTiming(true, true, 16600), "60 Hz slow 1");
    CHECK(!g.RecordPresentTiming(true, true, 16600), "60 Hz slow 2");
    CHECK(!g.RecordPresentTiming(true, true, 16600), "60 Hz slow 3");
    CHECK(g.RecordPresentTiming(true, true, 16600), "60 Hz slow 4 trips mismatch guard");
    CHECK(g.vsync_refresh_limited_, "vsync_refresh_limited_ active");
    CHECK(!g.CheckBudgetAndTick(), "synthesis skipped when V-Sync refresh limited");
  }

  // 6. Engine NotifyPresentResult device loss & occlusion recovery
  {
    r3hd_fg::Engine eng;
    CHECK(!eng.NotifyPresentResult(DXGI_STATUS_OCCLUDED, 100, 0, true), "occluded returns false");
    CHECK(!eng.NotifyPresentResult(S_OK, 8000, 0, true), "occluded->visible recovery succeeds");
    CHECK(!eng.NotifyPresentResult(DXGI_ERROR_DEVICE_REMOVED, 0, 0, false), "device loss handled cleanly");
    eng.Shutdown();
  }

  // 7. G6-P186: 30 FPS Bink cinematic immunity & sustained 60 Hz cadence lock
  {
    r3hd_fg::GuardState g;
    // Actual measured ubi.bik guest swap sequence (16.7 / 33.3 / 50.0 ms, 30.0 FPS mean)
    const int64_t bink_dts[] = {33300, 33400, 33400, 16500, 50100, 16500, 33600, 49800, 33300, 16600,
                                50100, 16700, 33300, 33400, 49900, 33400, 16700, 33300, 50100, 33300};
    int admitted = 0;
    for (int rep = 0; rep < 5; ++rep) {
      for (int64_t dt : bink_dts) {
        if (g.RecordGuestCadence(true, true, dt)) ++admitted;
      }
    }
    CHECK(admitted == 0, "30 FPS Bink sequence admits zero spurious midpoints");

    // Transition to sustained 60 Hz gameplay: requires 8 consecutive 60 Hz frames to lock
    for (uint32_t i = 1; i < r3hd_fg::GuardState::kCadenceLockFrames; ++i) {
      CHECK(!g.RecordGuestCadence(true, true, 16667), "pre-lock 60 Hz frame waits for sustained cadence");
    }
    CHECK(g.RecordGuestCadence(true, true, 16667), "8th consecutive 60 Hz frame locks into 120 Hz");
    CHECK(g.RecordGuestCadence(true, true, 16650), "sustained 60 Hz stays locked");

    // Single 33.3 ms cinematic/hitch frame disengages lock immediately
    CHECK(!g.RecordGuestCadence(true, true, 33333), "33.3 ms frame disengages cadence lock");
    CHECK(!g.RecordGuestCadence(true, true, 16667), "first 60 Hz frame after drop does not re-lock immediately");
  }

  // 8. G6-P186: Closed-loop half-interval lead-time convergence
  {
    r3hd_fg::GuardState g;
    for (int i = 0; i < 16; ++i) g.RecordGuestCadence(true, true, 16667);
    // Simulate a fixed 300 us pacer->UI dispatch latency
    int64_t last_actual = 0;
    for (int i = 0; i < 48; ++i) {
      int64_t delay = g.ComputeHalfDelayUs();
      last_actual = delay + 300;
      g.UpdateLeadUs(last_actual);
    }
    CHECK(last_actual >= 8320 && last_actual <= 8346,
          "closed-loop lead compensator centers Mid->Orig interval on 8333 us");
  }

  std::printf("G6P183_FRAMEGEN_UNIT_TEST %s checks=%d failures=%d\n",
              g_fails == 0 ? "PASS" : "FAIL", g_checks, g_fails);
  return g_fails == 0 ? 0 : 1;
}
