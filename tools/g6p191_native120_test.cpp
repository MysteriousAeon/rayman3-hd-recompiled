// G6-P191: Standalone unit tests for r3hd_native120.h (midpoint matrix math, cut guards, mutual exclusion).
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

// Stub out REXLOG_INFO / REXLOG_WARN for standalone compilation without spdlog.
#define REXLOG_INFO(...) ((void)0)
#define REXLOG_WARN(...) ((void)0)

// Prevent <rex/logging.h> from being included in standalone test mode.
#define REX_LOGGING_H_STUB
#include "m2_host/r3hd_native120.h"
#include "m2_host/r3hd_native120_skel.h"
#include "g6p191_native120_pacer.h"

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

static bool Near(float a, float b, float eps = 1e-4f) {
  return std::fabs(a - b) <= eps;
}

static r3hd_native120::R3Matrix MakeMat(float yaw_rad, float scale, float tx, float ty, float tz) {
  r3hd_native120::R3Matrix m{};
  std::memset(&m, 0, sizeof(m));
  m.raw[0] = r3hd_native120::Swap32(5u);
  const float c = std::cos(yaw_rad) * scale;
  const float s = std::sin(yaw_rad) * scale;
  m.raw[1] = r3hd_native120::R3Matrix::F32ToWord(c);
  m.raw[2] = r3hd_native120::R3Matrix::F32ToWord(-s);
  m.raw[3] = r3hd_native120::R3Matrix::F32ToWord(0.0f);
  m.raw[5] = r3hd_native120::R3Matrix::F32ToWord(s);
  m.raw[6] = r3hd_native120::R3Matrix::F32ToWord(c);
  m.raw[7] = r3hd_native120::R3Matrix::F32ToWord(0.0f);
  m.raw[9] = r3hd_native120::R3Matrix::F32ToWord(0.0f);
  m.raw[10] = r3hd_native120::R3Matrix::F32ToWord(0.0f);
  m.raw[11] = r3hd_native120::R3Matrix::F32ToWord(scale);
  m.raw[13] = r3hd_native120::R3Matrix::F32ToWord(tx);
  m.raw[14] = r3hd_native120::R3Matrix::F32ToWord(ty);
  m.raw[15] = r3hd_native120::R3Matrix::F32ToWord(tz);
  return m;
}

int main() {
  using namespace r3hd_native120;
  constexpr float kPi = 3.14159265358979323846f;

  // 1. Identical matrices -> no-op (returns false, cut=false)
  {
    R3Matrix a = MakeMat(0.2f, 1.0f, 10.0f, 20.0f, 30.0f);
    R3Matrix out{};
    float td = -1.0f;
    bool cut = true;
    bool ok = InterpolateMidpoint(a, a, out, td, cut);
    Check(!ok && !cut && td == 0.0f, "identical_noop");
  }

  // 2. Pure translation midpoint
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 10.0f, 20.0f, 30.0f);
    R3Matrix b = MakeMat(0.0f, 1.0f, 12.0f, 24.0f, 36.0f);
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateMidpoint(a, b, out, td, cut);
    Check(ok && !cut, "translation_ok");
    Check(Near(R3Matrix::WordToF32(out.raw[13]), 11.0f), "translation_tx");
    Check(Near(R3Matrix::WordToF32(out.raw[14]), 22.0f), "translation_ty");
    Check(Near(R3Matrix::WordToF32(out.raw[15]), 33.0f), "translation_tz");
  }

  // 3. Pure rotation SLERP midpoint (0 deg -> 60 deg => 30 deg)
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(kPi / 3.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateMidpoint(a, b, out, td, cut);
    Check(ok && !cut, "rot60_ok");
    Check(Near(R3Matrix::WordToF32(out.raw[1]), std::cos(kPi / 6.0f), 1e-3f), "rot60_cos30");
    Check(Near(R3Matrix::WordToF32(out.raw[5]), std::sin(kPi / 6.0f), 1e-3f), "rot60_sin30");
  }

  // 4. Scale + rotation + translation midpoint
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(kPi / 4.0f, 2.0f, 2.0f, 0.0f, 0.0f);
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateMidpoint(a, b, out, td, cut);
    Check(ok && !cut, "scale_rot_ok");
    Check(Near(R3Matrix::WordToF32(out.raw[11]), 1.5f, 1e-3f), "scale_mid_z");
    Check(Near(R3Matrix::WordToF32(out.raw[1]), std::cos(kPi / 8.0f) * 1.5f, 1e-3f), "scale_rot_mid_x");
  }

  // 5. Teleport cut guard (> 10 units -> snap to curr, cut=true)
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(0.0f, 1.0f, 25.0f, 0.0f, 0.0f);
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateMidpoint(a, b, out, td, cut);
    Check(!ok && cut, "teleport_cut_guard");
    Check(Near(R3Matrix::WordToF32(out.raw[13]), 25.0f), "teleport_snaps_to_curr");
  }

  // 6. Camera rotation cut guard (150 deg single-frame snap -> cut=true)
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(kPi * 5.0f / 6.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateMidpoint(a, b, out, td, cut);
    Check(!ok && cut, "rot_cut_guard");
  }

  // 7. NaN guard
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(0.0f, 1.0f, std::nanf(""), 0.0f, 0.0f);
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateMidpoint(a, b, out, td, cut);
    Check(!ok && cut, "nan_guard");
  }

  // 8. PacerState: lock-in + even/odd +-350 us jitter flattening to < 10 us SD
  {
    PacerState ps;
    const double T = 1000000.0 / 120.0;
    std::vector<double> out_t;
    for (int i = 0; i < 120; ++i) {
      const double jitter = (i % 2 == 0) ? -350.0 : +350.0;
      const double arrival = i * T + jitter;
      const PaceDecision d = ps.Plan(arrival, 120.0, 600.0);
      if (i >= 20) out_t.push_back(arrival + double(d.wait_us));
    }
    Check(ps.locked, "pacer_locks_on_120hz");
    double mean = 0.0;
    std::vector<double> dts;
    for (size_t i = 1; i < out_t.size(); ++i) {
      dts.push_back(out_t[i] - out_t[i - 1]);
      mean += dts.back();
    }
    mean /= double(dts.size());
    double var = 0.0;
    for (double x : dts) var += (x - mean) * (x - mean);
    const double sd = std::sqrt(var / double(dts.size()));
    Check(sd < 10.0, "pacer_flattens_even_odd_jitter");
    Check(std::fabs(mean - T) < 5.0, "pacer_preserves_120hz_mean");
  }

  // 9. PacerState: 30 FPS Bink cinematic bypass (zero wait, unlocks)
  {
    PacerState ps;
    const double T30 = 1000000.0 / 30.0;
    bool any_wait = false;
    for (int i = 0; i < 30; ++i) {
      const PaceDecision d = ps.Plan(i * T30, 120.0, 600.0);
      if (d.wait_us > 0) any_wait = true;
    }
    Check(!any_wait && !ps.locked, "pacer_bypasses_30fps_bink");
  }

  // 10. PacerState: late frame passes through immediately without cascading stall
  {
    PacerState ps;
    const double T = 1000000.0 / 120.0;
    for (int i = 0; i < 10; ++i) ps.Plan(i * T, 120.0, 600.0);
    // Single 5 ms late spike
    const PaceDecision late = ps.Plan(10 * T + 5000.0, 120.0, 600.0);
    Check(late.late && late.wait_us == 0, "pacer_late_frame_immediate");
  }

  // 11. PacerState: PLL tracks 50 MHz / 120 integer tick rounding (-0.0133 us/frame) over 6000 frames
  {
    PacerState ps;
    const double T_guest = 416666.0 / 50.0;  // 8333.32 us
    int late_cnt = 0;
    for (int i = 0; i < 6000; ++i) {
      const PaceDecision d = ps.Plan(i * T_guest, 120.0, 600.0);
      if (i > 20 && d.late) ++late_cnt;
    }
    Check(late_cnt == 0 && ps.locked, "pacer_pll_tracks_guest_clock_skew");
  }

  // 12. Generalized-alpha InterpolateTransform (alpha = 0.25, 0.50, 0.75 — 240 FPS ready)
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(kPi / 2.0f, 2.0f, 2.0f, -4.0f, 8.0f);
    for (float alpha : {0.25f, 0.50f, 0.75f}) {
      R3Matrix out{};
      float td = 0.0f;
      bool cut = false;
      bool ok = InterpolateTransform(a, b, alpha, out, td, cut);
      const float expected_scale = 1.0f + alpha;
      const float expected_cos = std::cos(alpha * kPi / 2.0f) * expected_scale;
      const float expected_sin = std::sin(alpha * kPi / 2.0f) * expected_scale;
      Check(ok && !cut, "gen_alpha_ok");
      Check(Near(R3Matrix::WordToF32(out.raw[1]), expected_cos, 1e-3f), "gen_alpha_rot_cos");
      Check(Near(R3Matrix::WordToF32(out.raw[5]), expected_sin, 1e-3f), "gen_alpha_rot_sin");
      Check(Near(R3Matrix::WordToF32(out.raw[13]), 2.0f * alpha, 1e-4f), "gen_alpha_tx");
      Check(Near(R3Matrix::WordToF32(out.raw[14]), -4.0f * alpha, 1e-4f), "gen_alpha_ty");
      Check(Near(R3Matrix::WordToF32(out.raw[15]), 8.0f * alpha, 1e-4f), "gen_alpha_tz");
    }
  }

  // 13. Mirrored / negative-determinant bone matrix (det = -1) handled cleanly
  {
    R3Matrix a = MakeMat(0.0f, 1.0f, 0.0f, 0.0f, 0.0f);
    R3Matrix b = MakeMat(kPi / 3.0f, 1.0f, 1.0f, 2.0f, 3.0f);
    // Flip row 0 sign -> det = -1 (mirrored bone)
    for (int i : {1, 2, 3}) {
      a.raw[i] = R3Matrix::F32ToWord(-R3Matrix::WordToF32(a.raw[i]));
      b.raw[i] = R3Matrix::F32ToWord(-R3Matrix::WordToF32(b.raw[i]));
    }
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    bool ok = InterpolateTransform(a, b, 0.5f, out, td, cut);
    Check(ok && !cut, "mirrored_bone_ok");
    Check(Near(R3Matrix::WordToF32(out.raw[1]), -std::cos(kPi / 6.0f), 1e-3f), "mirrored_bone_rot");
    Check(Near(R3Matrix::WordToF32(out.raw[13]), 0.5f, 1e-4f), "mirrored_bone_tx");
  }

  // 14. Read-only BonePalette SoA rigid-bone classifier
  {
    BonePalette p{};
    const size_t b = 7;
    const size_t i0 = b * 4, i1 = (b + 32) * 4, i2 = (b + 64) * 4;
    p.raw[i0 + 0] = R3Matrix::F32ToWord(1.0f); p.raw[i0 + 3] = R3Matrix::F32ToWord(1.5f);
    p.raw[i1 + 1] = R3Matrix::F32ToWord(1.0f); p.raw[i1 + 3] = R3Matrix::F32ToWord(-2.0f);
    p.raw[i2 + 2] = R3Matrix::F32ToWord(1.0f); p.raw[i2 + 3] = R3Matrix::F32ToWord(3.25f);
    float t[3] = {};
    Check(IsBoneRigid3x4(p, b, t), "skel_probe_rigid_ok");
    Check(Near(t[0], 1.5f) && Near(t[1], -2.0f) && Near(t[2], 3.25f), "skel_probe_trans");
    Check(!IsBoneRigid3x4(p, 3, t), "skel_probe_zero_bone_false");
  }

  // 15. G6-P194 ParseNativeFpsTarget: arbitrary 60..360, unlimited, and rejected inputs
  {
    for (int fps : {75, 97, 119, 120, 121, 144, 165, 180, 237, 240, 360}) {
      char buf[16];
      std::snprintf(buf, sizeof(buf), "%d", fps);
      auto t = ParseNativeFpsTarget(buf);
      Check(t.active && !t.unlimited && !t.unsupported && t.target_fps == fps, "fps_parse_valid");
    }
    auto t60 = ParseNativeFpsTarget("60");
    Check(!t60.active && !t60.unsupported && t60.target_fps == 60, "fps_parse_60_off");
    auto toff = ParseNativeFpsTarget("off");
    Check(!toff.active && !toff.unsupported, "fps_parse_off");
    auto tunl = ParseNativeFpsTarget("unlimited");
    Check(tunl.active && tunl.unlimited && !tunl.unsupported && tunl.target_fps == 0, "fps_parse_unlimited");
    for (const char* bad : {"59", "361", "999", "-120", "144.5", "abc", "120fps"}) {
      auto tb = ParseNativeFpsTarget(bad);
      Check(!tb.active && tb.unsupported, "fps_reject_invalid");
    }
  }

  // 16. G6-P194 TimeBasedScheduler: long-duration drift-free 60 Hz sim & linear visual time
  //     across representative integer, non-integer, and unlimited rates.
  {
    for (int fps : {75, 97, 119, 120, 121, 144, 165, 180, 237, 240, 360}) {
      TimeBasedScheduler ts;
      ts.Configure(fps, false);
      const double dt = 1000000.0 / double(fps);
      const int frames = fps * 10;  // 10 full seconds
      int sim_count = 0;
      double prev_vt = -1.0;
      bool mono_ok = true;
      for (int i = 0; i < frames; ++i) {
        const double now = double(i) * dt;
        const bool skip = ts.BeginFrame(now);
        if (!skip) ++sim_count;
        const double vt = double(ts.sim_tick - 1) + double(ts.Alpha());
        if (i > 0 && vt < prev_vt - 1e-4) mono_ok = false;
        prev_vt = vt;
      }
      // Over 10.000 seconds, exact 60 Hz simulation = 600 ticks (+-1 boundary tick).
      Check(sim_count >= 599 && sim_count <= 601, "tb_10s_sim_60hz");
      Check(mono_ok, "tb_visual_time_monotonic");
    }
  }

  // 17. G6-P194 TimeBasedScheduler: fluctuating Unlimited / GPU overload / <60 FPS / stall recovery
  {
    // Fluctuating 100..220 FPS GPU load -> simulation stays strictly at 60 Hz (600 ticks / 10 s)
    TimeBasedScheduler ts;
    ts.Configure(0, true);
    const double dts[5] = {4500.0, 9200.0, 6100.0, 11800.0, 5400.0};  // avg 7.4 ms (~135 FPS)
    double t = 0.0;
    int sim_count = 0;
    int idx = 0;
    while (t < 10000000.0) {
      if (!ts.BeginFrame(t)) ++sim_count;
      t += dts[idx % 5];
      ++idx;
    }
    Check(sim_count >= 599 && sim_count <= 601, "tb_fluctuating_sim_60hz");

    // <60 FPS GPU overload (25 ms/frame = 40 FPS): max 1 sim per frame, bounded clamps, no spiral
    TimeBasedScheduler ts_slow;
    ts_slow.Configure(240, false);
    int slow_sims = 0;
    for (int i = 0; i < 40; ++i) {
      if (!ts_slow.BeginFrame(double(i) * 25000.0)) ++slow_sims;
    }
    Check(slow_sims == 40 && ts_slow.sim_late_clamps > 0, "tb_sub60_bounded_catchup");

    // 250 ms loading stall -> clean re-anchor (no burst)
    TimeBasedScheduler ts_stall;
    ts_stall.Configure(144, false);
    ts_stall.BeginFrame(0.0);
    ts_stall.BeginFrame(6944.4);
    Check(!ts_stall.BeginFrame(300000.0) && ts_stall.stall_reanchors == 1, "tb_stall_reanchor");
  }

  // 18. G6-P194 PresentPacer at arbitrary rates (97, 144, 165, 237, 240, 360 Hz) + Bink bypass
  {
    for (double hz : {97.0, 144.0, 165.0, 237.0, 240.0, 360.0}) {
      PacerState st;
      const double period = 1000000.0 / hz;
      const double hr = double(DefaultHeadroomForHz(hz));
      double t = 100000.0;
      PaceDecision last{};
      for (int i = 0; i < 12; ++i) {
        last = st.Plan(t, hz, hr);
        t += period;
      }
      Check(last.locked && !last.late && last.wait_us >= hr - 60 && last.wait_us <= hr + 60, "pacer_arb_lock");
      PaceDecision bink = st.Plan(t + 33333.0, hz, hr);
      Check(bink.bypassed && !bink.locked, "pacer_arb_bink_bypass");
    }
  }

  // 19. G6-P194 Continuation: WaitUntilQpc sleep-threshold oversleep guard & consecutive-late recovery
  {
    // Steady-state headroom waits (400..1500 us) must never enter SetWaitableTimer
    Check(DefaultSpinForHz(120.0) == 1000 && DefaultSpinForHz(240.0) == 1000, "pacer_spin_margin_1000");
    Check(ComputeSleepBeforeSpinUs(450, 1000) == 0, "pacer_no_sleep_450");
    Check(ComputeSleepBeforeSpinUs(750, 1000) == 0, "pacer_no_sleep_750");
    Check(ComputeSleepBeforeSpinUs(1500, 1000) == 0, "pacer_no_sleep_1500");
    Check(ComputeSleepBeforeSpinUs(2000, 1000) == 1000, "pacer_sleep_2000_leaves_1000_margin");
    Check(DefaultHeadroomForHz(120.0) == 600 && DefaultHeadroomForHz(144.0) == 600 &&
              DefaultHeadroomForHz(240.0) == 500 && DefaultHeadroomForHz(360.0) == 400,
          "pacer_headroom_curve");

    // 450 us phase shift at 144 FPS: recovers in 4 frames instead of 90+ consecutive late frames
    PacerState st;
    const double hz = 144.0;
    const double period = 1000000.0 / hz;
    const double hr = double(DefaultHeadroomForHz(hz));
    double t = 100000.0;
    for (int i = 0; i < 10; ++i) {
      st.Plan(t, hz, hr);
      t += period;
    }
    // Shift arrival phase later by +1000 us (still < hard_late=2000 us, so soft-late!)
    t += 1000.0;
    int late_count = 0;
    for (int i = 0; i < 12; ++i) {
      PaceDecision d = st.Plan(t, hz, hr);
      if (d.late) ++late_count;
      t += period;
    }
    Check(late_count == 4, "pacer_phase_shift_recovers_in_4_frames");
    PaceDecision after = st.Plan(t, hz, hr);
    Check(after.locked && !after.late && after.wait_us >= hr - 60 && after.wait_us <= hr + 60,
          "pacer_phase_shift_reanchored_clean");
  }

  // 23. G6-P196 (D-416): a GPU-limited render stream below a 60-multiple target must keep an exact
  //     60 Hz simulation. The G6-P195 Native240 trace ran 192..215 FPS renders at 55.8..58.3 Hz sim.
  {
    uint32_t lcg = 12345u;
    auto jitter = [&lcg]() {
      lcg = lcg * 1664525u + 1013904223u;
      return (double((lcg >> 8) & 0xFFFF) / 65535.0 - 0.5) * 200.0;  // +-100 us
    };
    for (int target : {120, 180, 240, 300, 360}) {
      for (double render_fps : {0.80, 0.85, 0.90, 0.94, 0.97}) {
        TimeBasedScheduler ts;
        ts.Configure(target, false);
        const double dt = 1000000.0 / (double(target) * render_fps);
        double t = 0.0;
        int sims = 0;
        while (t < 20000000.0) {
          if (!ts.BeginFrame(t)) ++sims;
          t += dt + jitter();
        }
        Check(sims >= 1198 && sims <= 1202, "g6p196_gpu_limited_multiple_sim_60hz");
      }
    }
    // Sustained 240 FPS with a 2.5 ms render-to-sim phase offset still re-aligns to alpha ~0,
    // .25, .5, .75 (G6-P193 phase contract) after the stability window.
    TimeBasedScheduler ts;
    ts.Configure(240, false);
    const double p = 1000000.0 / 240.0;
    ts.BeginFrame(0.0);
    double t = 2500.0;
    int sims = 1;
    for (int i = 0; i < 2400; ++i) {
      if (!ts.BeginFrame(t)) ++sims;
      t += p;
    }
    Check(ts.phase_realigns >= 1 && ts.phase_realigns <= 2, "g6p196_sustained_240_realigns_once");
    Check(sims >= 600 && sims <= 602, "g6p196_sustained_240_sim_60hz");
    bool slots_ok = true;
    for (int i = 0; i < 8; ++i) {
      ts.BeginFrame(t);
      const float a = ts.Alpha();
      const float frac = a * 4.0f - std::floor(a * 4.0f + 0.5f);
      if (std::fabs(frac) > 0.08f) slots_ok = false;
      t += p;
    }
    Check(slots_ok, "g6p196_sustained_240_quarter_slots");
  }

  // 24. G6-P196: half-FPS (fractional) source targets for 2x frame generation.
  {
    for (uint32_t x2 : {144u, 165u, 180u, 237u, 240u, 330u, 360u}) {
      TimeBasedScheduler ts;
      ts.ConfigureX2(x2, false);
      const double dt = 2000000.0 / double(x2);
      int sims = 0;
      double prev_vt = -1.0;
      bool mono = true;
      for (int i = 0; i < int(x2) * 5; ++i) {  // 10 s
        if (!ts.BeginFrame(double(i) * dt)) ++sims;
        const double vt = double(ts.sim_tick - 1) + double(ts.Alpha());
        if (i > 0 && vt < prev_vt - 1e-4) mono = false;
        prev_vt = vt;
      }
      Check(sims >= 599 && sims <= 601, "g6p196_x2_sim_60hz");
      Check(mono, "g6p196_x2_visual_time_monotonic");
    }
    TimeBasedScheduler a, b;
    a.ConfigureX2(165u, false);
    b.ConfigureX2(240u, false);
    Check(!a.IsSimMultiple() && a.target_fps == 83 && a.target_x2 == 165u, "g6p196_x2_82_5_not_multiple");
    Check(b.IsSimMultiple() && b.target_fps == 120, "g6p196_x2_120_is_multiple");
  }

  // 25. G6-P196: generalized frame-generation output selection.
  {
    using r3hd_rate::HybridOutput;
    using r3hd_rate::SelectHybridOutput;
    auto sel = [](const char* fg, const char* out, const char* fps, const char* mode) {
      return SelectHybridOutput(fg, out, fps, mode);
    };
    Check(sel("hybrid", nullptr, "120", nullptr).kind == HybridOutput::kNotRequested, "g6p196_cfg_legacy");
    for (uint32_t o : {144u, 165u, 180u, 237u, 240u, 330u, 360u, 121u}) {
      char buf[8];
      std::snprintf(buf, sizeof(buf), "%u", o);
      const auto h = sel("hybrid", buf, nullptr, nullptr);
      Check(h.Active() && h.source_x2 == o && h.output_fps == o, "g6p196_cfg_output_accepts");
    }
    const auto h165 = sel("hybrid", "165", nullptr, "decoupled");
    Check(h165.Active() && std::fabs(h165.SourceHz() - 82.5) < 1e-9 &&
              std::fabs(h165.SourcePeriodUs() - 12121.2121212) < 1e-3,
          "g6p196_cfg_165_exact_half_source");
    Check(sel("hybrid", "240", "120", nullptr).Active(), "g6p196_cfg_consistent_native_fps");
    Check(sel("hybrid", "240", "144", nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_conflicting_native_fps");
    Check(sel("hybrid", "165", "82", nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_rounded_source_refused");
    Check(sel("hybrid", "240", "unlimited", nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_unlimited_refused");
    Check(sel("hybrid", "120", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_120_hybrid_refused");
    Check(sel("hybrid", "361", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_above_range");
    Check(sel("hybrid", "165.0", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_non_integer");
    Check(sel("hybrid", "-240", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_negative");
    Check(sel("hybrid", "240", nullptr, "sim_floor").kind == HybridOutput::kRefused, "g6p196_cfg_sim_floor");
    Check(sel("hybrid", "240", nullptr, "decoupled_nointerp").kind == HybridOutput::kRefused,
          "g6p196_cfg_uninterpolated");
    Check(sel("1", "120", nullptr, nullptr).kind == HybridOutput::kPublished120, "g6p196_cfg_published_120");
    Check(sel("1", "240", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_published_240");
    Check(sel(nullptr, "240", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_output_without_fg");
    Check(sel("on", "240", nullptr, nullptr).kind == HybridOutput::kRefused, "g6p196_cfg_output_fg_on");
  }

  // G6-P197 (D-418): the render-only timer window keeps the absolute gameplay clock +0x6C (integer ms)
  // and still zeroes and restores the per-frame deltas +0x70 / +0xB4.
  {
    _putenv_s("R3HD_EXP_NATIVE_FPS", "240");
    _putenv_s("R3HD_EXP_NATIVE_ZERO_CLOCK", "");
    uint8_t* base = static_cast<uint8_t*>(VirtualAlloc(nullptr, 0x100000000ull, MEM_RESERVE, PAGE_NOACCESS));
    Check(base != nullptr, "g6p197_clock_guest_reserve");
    if (base) {
      VirtualAlloc(base + 0x82C00000u, 0x10000, MEM_COMMIT, PAGE_READWRITE);
      using namespace r3hd_native120;
      StoreBE32(base, kSimDtFloatAddr, 123456u);  // +0x6C absolute clock (ms)
      StoreBE32(base, kSimDtMsRawAddr, 17u);      // +0x70 measured delta (ms)
      StoreBE32(base, kSimStepMsAddr, 16u);       // +0xB4 step (ms)
      DecoupledController ctl;
      bool sim_first = !ctl.OnSimGate(base);
      bool found_ro = false;
      for (int i = 0; i < 1000 && !found_ro; ++i) found_ro = ctl.OnSimGate(base);
      Check(sim_first && found_ro, "g6p197_clock_render_only_frame_reached");
      Check(ctl.OnTimerGate(base), "g6p197_clock_timer_gate_skips_timer_on_render_only");
      Check(LoadBE32(base, kSimDtFloatAddr) == 123456u, "g6p197_clock_absolute_ms_kept_on_render_only");
      Check(LoadBE32(base, kSimDtMsRawAddr) == 0u && LoadBE32(base, kSimStepMsAddr) == 0u,
            "g6p197_clock_deltas_zeroed_on_render_only");
      Check(ctl.OnPostGpuGate(base), "g6p197_clock_post_gpu_gate_on_render_only");
      Check(LoadBE32(base, kSimDtFloatAddr) == 123456u && LoadBE32(base, kSimDtMsRawAddr) == 17u &&
                LoadBE32(base, kSimStepMsAddr) == 16u,
            "g6p197_clock_deltas_restored_after_composite");
      Check(!IsLegacyClockZero(), "g6p197_clock_legacy_zeroing_off_by_default");
      VirtualFree(base, 0, MEM_RELEASE);
    }
  }

  // G6-P197 (D-419): render-only passes replay the simulation frame's CRT rand() draws and leave the
  // post-render seed for gameplay, so the shared random stream advances once per simulation tick.
  {
    uint8_t* base = static_cast<uint8_t*>(VirtualAlloc(nullptr, 0x100000000ull, MEM_RESERVE, PAGE_NOACCESS));
    Check(base != nullptr, "g6p197_rand_guest_reserve");
    if (base) {
      VirtualAlloc(base + 0x82C00000u, 0x10000, MEM_COMMIT, PAGE_READWRITE);
      using namespace r3hd_native120;
      const uint32_t ptd = 0x82C08000u, seed = ptd + 20u;
      const auto lcg = [](uint32_t v) { return v * 214013u + 2531011u; };
      DecoupledController ctl;
      StoreBE32(base, seed, 1234u);
      ctl.OnRandCall(ptd);  // before any main-loop hook: thread unknown, ignored
      Check(!ctl.OnSimGate(base), "g6p197_rand_first_frame_is_simulation");
      ctl.OnRandCall(ptd);
      StoreBE32(base, seed, lcg(1234u));  // simulation consumes one draw
      const uint32_t s_pre = LoadBE32(base, seed);
      ctl.OnTimerGate(base);
      ctl.OnPreRender(base);
      Check(LoadBE32(base, seed) == s_pre, "g6p197_rand_sim_render_untouched");
      StoreBE32(base, seed, lcg(lcg(s_pre)));  // the simulation frame's render draws twice
      const uint32_t s_post = LoadBE32(base, seed);
      ctl.OnPostRender(base);
      Check(!ctl.OnPostGpuGate(base), "g6p197_rand_sim_post_gpu_continues");
      bool ro = false;
      for (int i = 0; i < 1000 && !ro; ++i) ro = ctl.OnSimGate(base);
      Check(ro, "g6p197_rand_render_only_frame_reached");
      // A draw outside the render window (after the simulation frame's PostGpuGate) is kept.
      StoreBE32(base, seed, lcg(s_post));
      const uint32_t s_outside = LoadBE32(base, seed);
      ctl.OnTimerGate(base);
      ctl.OnPreRender(base);
      Check(LoadBE32(base, seed) == s_pre, "g6p197_rand_render_only_starts_from_sim_render_seed");
      StoreBE32(base, seed, lcg(lcg(lcg(s_pre))));  // render-only pass draws three times
      ctl.OnPostRender(base);
      Check(ctl.OnPostGpuGate(base), "g6p197_rand_render_only_post_gpu_skips");
      Check(LoadBE32(base, seed) == s_outside, "g6p197_rand_pass_seed_restored_for_gameplay");
      // Second render-only pass of the same tick replays the same draws again.
      ro = false;
      for (int i = 0; i < 1000 && !ro; ++i) ro = ctl.OnSimGate(base);
      ctl.OnTimerGate(base);
      ctl.OnPreRender(base);
      Check(ro && LoadBE32(base, seed) == s_pre, "g6p197_rand_second_render_only_pass_replays");
      ctl.OnPostRender(base);
      ctl.OnPostGpuGate(base);
      Check(LoadBE32(base, seed) == s_outside, "g6p197_rand_second_pass_restores");
      Check(IsRandReplayEnabled(), "g6p197_rand_replay_on_by_default");
      Check(!IsWriteCensusEnabled() && WriteWatch::Configured() == 0u,
            "g6p197_census_and_writewatch_off_by_default");
      VirtualFree(base, 0, MEM_RELEASE);
    }
  }

  // 26. A bone below a non-uniformly scaled parent: local = R * inverse(S), composed = local * S. The rows of the
  //     local matrix are not orthogonal; the composed bone must stay a rotation (no stretch) on interpolated frames.
  {
    const float s[3] = {1.8f, 1.0f, 1.0f};
    auto local = [&](float yaw) {
      R3Matrix m = MakeMat(yaw, 1.0f, yaw, 0.0f, 0.0f);
      for (int r = 0; r < 3; ++r)
        for (int c = 0; c < 3; ++c)
          m.raw[4 * r + 1 + c] = R3Matrix::F32ToWord(R3Matrix::WordToF32(m.raw[4 * r + 1 + c]) / s[c]);
      return m;
    };
    const R3Matrix a = local(0.70f), b = local(0.80f);
    Check(!RowsOrthogonal(a) && RowsOrthogonal(MakeMat(0.7f, 1.8f, 0.0f, 0.0f, 0.0f)), "shear_detected");
    for (float alpha : {0.25f, 0.50f, 0.75f}) {
      R3Matrix out{};
      float td = 0.0f;
      bool cut = false;
      Check(InterpolateTransform(a, b, alpha, out, td, cut) && !cut, "shear_ok");
      const R3Matrix want = MakeMat(0.70f + 0.10f * alpha, 1.0f, 0.70f + 0.10f * alpha, 0.0f, 0.0f);
      bool same = true;
      for (int r = 0; r < 3; ++r)
        for (int c = 0; c < 3; ++c)
          same &= Near(R3Matrix::WordToF32(out.raw[4 * r + 1 + c]) * s[c],
                       R3Matrix::WordToF32(want.raw[4 * r + 1 + c]), 2e-3f);
      Check(same && Near(R3Matrix::WordToF32(out.raw[13]), 0.70f + 0.10f * alpha), "shear_composed_bone_not_stretched");
    }
    R3Matrix out{};
    float td = 0.0f;
    bool cut = false;
    Check(!InterpolateTransform(a, local(2.6f), 0.5f, out, td, cut) && cut, "shear_snap_is_a_cut");
  }

  std::printf("G6P191_NATIVE120_TEST %s pass=%d fail=%d\n", g_fail == 0 ? "PASS" : "FAIL", g_pass, g_fail);
  return g_fail == 0 ? 0 : 1;
}
