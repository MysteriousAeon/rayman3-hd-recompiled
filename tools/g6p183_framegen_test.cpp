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

  // 5. V-Sync guard (Present + wait > 11.5 ms for 4 consecutive generated frames); D-457: a trip is a pause, not a latch
  {
    GuardState g{};
    const auto present = [&g](int64_t us, bool visible = true, bool vsync = true, bool generated = true) {
      return g.RecordPresentTiming(visible, vsync, generated, us);
    };
    const auto pause = [&g] {
      uint32_t n = 0;
      while (n < 10000 && !g.CheckBudgetAndTick()) ++n;
      return n;
    };
    for (int i = 0; i < 10; ++i) CHECK(!present(8350), "120 Hz V-Sync does not trip");
    for (int i = 0; i < 10; ++i) CHECK(!present(16667, false), "occluded frames do not trip");
    for (int i = 0; i < 10; ++i) CHECK(!present(16667, true, false), "V-Sync Off does not trip");
    for (int i = 0; i < 10; ++i) CHECK(!present(18426, true, true, false), "presents without generation do not trip");
    CHECK(g.CheckBudgetAndTick(), "still admitted");

    for (int i = 0; i < 3; ++i) CHECK(!present(16600), "3 slow frames do not trip");
    CHECK(!present(8200), "a fast frame resets the streak");
    for (int i = 0; i < 3; ++i) CHECK(!present(16600), "3 more slow frames do not trip");
    CHECK(present(16600), "the 4th consecutive slow frame trips");
    CHECK(!g.vsync_refresh_limited_ && !g.CheckBudgetAndTick(), "the first trip only pauses");
    CHECK(pause() == GuardState::kCooldownStrike1 - 1, "for 120 source frames");
    for (uint32_t i = 0; i < GuardState::kVsyncCleanPresents; ++i) CHECK(!present(8350), "generation is back");
    CHECK(g.vsync_trips_ == 0, "clean presents forget the trip");

    // A display that cannot show the rate: every probe trips; the third one is final until the next connection.
    for (uint32_t trip = 1; trip <= GuardState::kVsyncMaxTrips; ++trip) {
      for (int i = 0; i < 3; ++i) CHECK(!present(16600), "60 Hz slow");
      CHECK(present(16600), "60 Hz trips");
      CHECK(g.vsync_refresh_limited_ == (trip == GuardState::kVsyncMaxTrips), "limited at the third trip only");
      if (trip < GuardState::kVsyncMaxTrips) {
        CHECK(pause() == (trip == 1 ? GuardState::kCooldownStrike1 : GuardState::kCooldownStrike3), "growing pause");
      }
    }
    CHECK(pause() == 10000 && !present(16600), "limited: no more probes or reports");
    g.ResetVsyncGuard();
    CHECK(g.CheckBudgetAndTick(), "a new connection starts over");
  }

  // 5b. Attended failure of 2026-12-22 (E-732): after one source frame without a midpoint every present waited 14..18 ms;
  // the fourth turned generation off for the rest of the session. Plain presents must not count, a trip must not last.
  {
    r3hd_fg::Engine eng;
    for (int i = 0; i < 8; ++i) CHECK(!eng.NotifyPresentResult(S_OK, 543, 17883, true), "plain frames after a resume do not trip");
    CHECK(!eng.IsVsyncLimited(), "generation stays available");
    const std::string recent = eng.RecentPresents();
    CHECK(recent.rfind("p:543+17883/0 p:543+17883/", 0) == 0, "a trip can name the presents before it");
    CHECK(r3hd_fg::kPairFrameLatency == 2, "a generated pair fits the V-Sync queue");
    eng.Shutdown();
  }

  // 5c. The hidden-run hook: exact ranges, nothing for a malformed or missing one.
  {
    const char* spec = "10:4,20:12";
    CHECK(!r3hd_fg::SlowPresentTest(spec, 9) && r3hd_fg::SlowPresentTest(spec, 10) && r3hd_fg::SlowPresentTest(spec, 13), "first range");
    CHECK(!r3hd_fg::SlowPresentTest(spec, 14) && r3hd_fg::SlowPresentTest(spec, 31) && !r3hd_fg::SlowPresentTest(spec, 32), "second range");
    CHECK(!r3hd_fg::SlowPresentTest(nullptr, 0) && !r3hd_fg::SlowPresentTest("5", 5) && !r3hd_fg::SlowPresentTest("x:1", 0), "no range");
    CHECK(!r3hd_fg::SlowPresentSpec(), "never without a hidden run");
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

  // Hybrid is a separate opt-in and must use interpolated, capped Native120 sources.
  {
    using r3hd_fg::SelectHybrid;
    CHECK(SelectHybrid("hybrid", "120", nullptr), "explicit hybrid uses Native120");
    CHECK(SelectHybrid("hybrid", "120", "decoupled"), "explicit decoupled mode works");
    CHECK(!SelectHybrid("1", "120", nullptr), "legacy conflict cannot opt in");
    CHECK(!SelectHybrid("hybrid", nullptr, nullptr), "missing native target cannot opt in");
    CHECK(!SelectHybrid("hybrid", "unlimited", nullptr), "unlimited sources refused");
    CHECK(!SelectHybrid("hybrid", "240", nullptr), "untested source rate refused");
    CHECK(!SelectHybrid("hybrid", "120", "sim_floor"), "accelerated simulation refused");
    CHECK(!SelectHybrid("hybrid", "120", "decoupled_nointerp"), "uninterpolated sources refused");
  }

  {
    GuardState g(r3hd_fg::kHybridSourceHz);
    CHECK(g.ComputeHalfDelayUs() == 4167, "120 Hz source schedules the real frame half a period later");
    for (int i = 1; i < GuardState::kCadenceLockFrames; ++i) {
      CHECK(!g.RecordGuestCadence(true, true, 8333), "lock requires sustained 120 Hz source cadence");
    }
    CHECK(g.RecordGuestCadence(true, true, 8334), "120 Hz source lock acquired");
    CHECK(!g.RecordGuestCadence(false, true, 8333), "mailbox sequence gap invalidates lock");
    for (int i = 0; i < 12; ++i) {
      CHECK(!g.RecordGuestCadence(true, true, 33333), "30 Hz cinematic frames pass through");
      CHECK(!g.RecordGuestCadence(true, true, 16667), "60 Hz sources cannot re-lock hybrid");
    }
    g.RecordGpuSample(3200.0);
    CHECK(g.budget_overrun_strikes_ == 1, "hybrid enforces copy/compute budget from the first sample");
    for (uint32_t i = 0; i < GuardState::kCooldownStrike1; ++i) g.CheckBudgetAndTick();
    CHECK(g.CheckBudgetAndTick(), "bounded cooldown allows a recovery probe");
    g.RecordGpuSample(1350.0);
    CHECK(g.CheckBudgetAndTick(), "low-cost samples sustain admission");
    g.ResetForResolutionChange();
    CHECK(!g.RecordGuestCadence(true, false, 8333), "workspace reset requires fresh history");
  }

  {
    r3hd_fg::RenderSceneHistory scene;
    CHECK(scene.TakeForSwap() == 0, "unmarked swap has no rendered scene");
    scene.Record(0);
    const uint32_t starting_scene = scene.TakeForSwap();
    CHECK(starting_scene != 0, "first rendered image seeds history");
    for (int i = 0; i < 20; ++i) {
      scene.Record(0);
      CHECK(r3hd_fg::CompatibleScenes(starting_scene, scene.TakeForSwap()), "continuous camera keeps history");
    }
    scene.Record(r3hd_fg::kCameraSnap);
    const uint32_t after_cut = scene.TakeForSwap();
    CHECK(!r3hd_fg::CompatibleScenes(starting_scene, after_cut), "continuous-cadence cut rejects midpoint");
    scene.Record(0);
    CHECK(r3hd_fg::CompatibleScenes(after_cut, scene.TakeForSwap()), "first new pair can recover");
    CHECK(!r3hd_fg::CompatibleScenes(after_cut, scene.TakeForSwap()), "Bink cannot reuse the render marker");
    CHECK(!r3hd_fg::CompatibleScenes(0, 0), "unmarked images never form a pair");
    scene.Record(r3hd_fg::kSceneModeChange);
    scene.TakeForSwap();
    scene.Record(0);
    CHECK(!r3hd_fg::CompatibleScenes(after_cut, scene.TakeForSwap()), "dropped boundary image carries forward the cut");
  }

  // G6-P196: generalized hybrid source selection and period-derived guard timing.
  {
    using r3hd_fg::SelectHybridSourceX2;
    CHECK(SelectHybridSourceX2(nullptr, nullptr, nullptr, nullptr) == 0, "G6P196 default off");
    CHECK(SelectHybridSourceX2("hybrid", nullptr, "120", nullptr) == 240, "G6P196 legacy 120->240 pair");
    CHECK(SelectHybridSourceX2("hybrid", "144", nullptr, nullptr) == 144, "G6P196 72->144");
    CHECK(SelectHybridSourceX2("hybrid", "180", "90", nullptr) == 180, "G6P196 90->180 with matching fps");
    CHECK(SelectHybridSourceX2("hybrid", "165", nullptr, nullptr) == 165, "G6P196 fractional 82.5->165");
    CHECK(SelectHybridSourceX2("hybrid", "237", nullptr, "decoupled") == 237, "G6P196 fractional 118.5->237");
    CHECK(SelectHybridSourceX2("hybrid", "360", nullptr, nullptr) == 360, "G6P196 180->360");
    CHECK(SelectHybridSourceX2("hybrid", "361", nullptr, nullptr) == 0, "G6P196 above range refused");
    CHECK(SelectHybridSourceX2("hybrid", "120", nullptr, nullptr) == 0, "G6P196 120 stays on published path");
    CHECK(SelectHybridSourceX2("hybrid", "180", "120", nullptr) == 0, "G6P196 conflicting fps refused");
    CHECK(SelectHybridSourceX2("hybrid", "180", nullptr, "1") == 0, "G6P196 non-decoupled mode refused");
    CHECK(SelectHybridSourceX2("hybrid", "16x", nullptr, nullptr) == 0, "G6P196 malformed output refused");
    CHECK(SelectHybridSourceX2("1", "180", nullptr, nullptr) == 0, "G6P196 published FG cannot take output");

    GuardState g120(120.0);
    CHECK(g120.hybrid_, "G6P196 120 Hz source is hybrid");
    CHECK(std::llabs(g120.ComputeHalfDelayUs() - 4167) <= 1, "G6P196 120 Hz half delay 4167 us");
    CHECK(g120.MaxSourceAgeUs() == 2500.0, "G6P196 120 Hz source age keeps validated 2.5 ms");
    GuardState g825(82.5);
    CHECK(std::llabs(g825.ComputeHalfDelayUs() - 6061) <= 1, "G6P196 82.5 Hz half delay 6061 us");
    CHECK(g825.MaxSourceAgeUs() == 2500.0, "G6P196 82.5 Hz source age capped at 2.5 ms");
    GuardState g180(180.0);
    CHECK(std::fabs(g180.MaxSourceAgeUs() - 1666.67) < 0.1, "G6P196 180 Hz source age 30% of period");
    CHECK(std::llabs(g180.ComputeHalfDelayUs() - 2778) <= 1, "G6P196 180 Hz half delay 2778 us");
    // A slightly slow admitted source widens the half target but never past 0.625 period.
    GuardState gs(120.0);
    for (int i = 0; i < 64; ++i) gs.RecordGuestCadence(true, true, 10000);
    CHECK(gs.cadence_streak_ == GuardState::kCadenceLockFrames, "G6P196 1.2-period source locks cadence");
    CHECK(gs.HybridHalfTargetUs() <= 8333.4 * 0.625 && gs.HybridHalfTargetUs() > 4167.0,
          "G6P196 half target follows source but stays bounded");
    CHECK(!gs.RecordGuestCadence(true, true, 11000), "G6P196 1.32-period interval breaks lock");
    CHECK(gs.cadence_streak_ == 0, "G6P196 lock reset");
  }

  // G6-P296: no room for the pictures after a change of the resolution
  {
    r3hd_rate::Room room;
    const auto t = r3hd_rate::Room::Clock::now();
    const auto s = [&](int n) { return t + std::chrono::seconds(n); };
    CHECK(room.Try(1280, 720, t), "G6P296 the first try");
    room.Failed(3840, 2160, t);
    CHECK(!room.Try(3840, 2160, s(4)) && room.Try(3840, 2160, s(5)), "G6P296 the same size again after 5 s");
    CHECK(room.Try(2560, 1440, t) && room.Try(3840, 1440, t), "G6P296 another size at once");
    room.Failed(3840, 2160, s(5));
    CHECK(!room.Try(3840, 2160, s(14)) && room.Try(3840, 2160, s(15)), "G6P296 then 10 s");
    for (int i = 0; i < 5; ++i) room.Failed(3840, 2160, s(15));
    CHECK(!room.Try(3840, 2160, s(74)) && room.Try(3840, 2160, s(75)), "G6P296 never longer than 60 s");
    room.Failed(2560, 1440, s(75));
    CHECK(room.Try(2560, 1440, s(80)) && room.Try(3840, 2160, s(75)), "G6P296 each size starts with 5 s");
    room.Made();
    CHECK(room.Try(2560, 1440, s(75)), "G6P296 success forgets it");
    CHECK(!r3hd_rate::Room::Refused(), "G6P296 nothing is refused without the test switch");
  }

  std::printf("G6P183_FRAMEGEN_UNIT_TEST %s checks=%d failures=%d\n",
              g_fails == 0 ? "PASS" : "FAIL", g_checks, g_fails);
  return g_fails == 0 ? 0 : 1;
}
