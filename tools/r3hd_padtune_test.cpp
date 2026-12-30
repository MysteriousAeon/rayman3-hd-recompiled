// Regression for tools/r3hd_padtune.h (G6-P205, D-432). No SDK, no device, no game: the deadzones and the camera time
// are driven with stick values as the SDK's InputSystem hands them over, and checked against a model of the title's
// own poll (sub_822331D8: per-axis |v| < 9830 -> 0, then v * 100 / 32767). Ends with R3HD_PADTUNE_TEST PASS n/n.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "r3hd_padtune.h"

using namespace r3hd_padtune;

namespace {

int g_pass = 0, g_fail = 0;

void check(const char* what, bool ok) {
  if (ok) {
    ++g_pass;
  } else {
    ++g_fail;
    std::printf("FAIL %s\n", what);
  }
}

// What the title's poll makes of one axis: its analog force (0 .. 100, float as the title computes it).
float TitleForce(int16_t v) {
  const float a = v < 0 ? -float(v) : float(v);
  if (a < 9830.0f) return 0.0f;
  return float(v) * 0.003051850711926818f;
}

// The first physical magnitude at which the title answers (force != 0) through a dead zone of `percent`.
int FirstAnswer(int percent) {
  const int zone = RawFromPercent(percent);
  for (int a = 0; a <= kFull; ++a)
    if (TitleForce(Axis(int16_t(a), zone)) != 0.0f) return a;
  return -1;
}

// Share of `polls` guest polls on which a held full-right stick reaches the title (live = gameplay).
int OnPolls(CameraTurn& c, uint32_t user, int polls, int16_t rx = 32767, bool live = true) {
  int on = 0;
  for (int i = 0; i < polls; ++i) on += c.Apply(user, rx, live) != 0;
  return on;
}

}  // namespace

int main() {
  // --- configuration --------------------------------------------------------------------------------------------
  {
    const Config d = Config::Parse(nullptr, nullptr, nullptr);
    check("absent variables: the defaults 30 / 30 / 100, state default", d.left == 30 && d.right == 30 &&
          d.camera == 100 && d.state == State::kDefault && d.Default());
    const Config e = Config::Parse("", "", "");
    check("empty variables: the defaults, state default", e.Default() && e.state == State::kDefault);
    const Config x = Config::Parse("30", "30", "100");
    check("explicit defaults: state default", x.Default() && x.state == State::kDefault);
    const Config lo = Config::Parse("5", "5", "20");
    check("minimum values 5 / 5 / 20 accepted, state custom", lo.left == 5 && lo.right == 5 && lo.camera == 20 &&
          lo.state == State::kCustom);
    const Config hi = Config::Parse("60", "60", "100");
    check("maximum values 60 / 60 / 100 accepted, state custom", hi.left == 60 && hi.right == 60 &&
          hi.camera == 100 && hi.state == State::kCustom);
    const char* bad[] = {"4", "61", "0", "-5", "+5", "30.5", " 30", "30 ", "abc", "0030", "1000"};
    bool all_default = true;
    for (const char* b : bad) {
      const Config c = Config::Parse(b, b, nullptr);
      all_default = all_default && c.left == 30 && c.right == 30 && c.state == State::kInvalid;
    }
    check("deadzone values outside 5..60 or not plain integers: the default 30 and state invalid", all_default);
    const Config c9 = Config::Parse(nullptr, nullptr, "19"), c101 = Config::Parse(nullptr, nullptr, "101");
    check("camera values outside 20..100: the default 100 and state invalid",
          c9.camera == 100 && c101.camera == 100 && c9.state == State::kInvalid && c101.state == State::kInvalid);
    const Config mix = Config::Parse("20", "x", "50");
    check("one bad value keeps the others and says invalid", mix.left == 20 && mix.right == 30 && mix.camera == 50 &&
          mix.state == State::kInvalid);
    check("start-up description", Describe(Config::Parse("12", "45", "60")) ==
          "left_deadzone=12 right_deadzone=45 camera=60");
    check("state names", std::strcmp(StateName(State::kDefault), "default") == 0 &&
          std::strcmp(StateName(State::kCustom), "custom") == 0 &&
          std::strcmp(StateName(State::kInvalid), "invalid") == 0);
  }

  // --- inverted camera (G6-P258) -----------------------------------------------------------------------------------
  {
    const Config off = Config::Parse(nullptr, nullptr, nullptr, "off"), both = Config::Parse("", "", "", "both");
    const Config h = Config::Parse("", "", "", "horizontal"), v = Config::Parse("", "", "", "vertical"), odd = Config::Parse("", "", "", "up");
    check("invert: off and absent are the default, a choice is custom, anything else is off and invalid",
          off.Default() && off.state == State::kDefault && !both.Default() && both.state == State::kCustom &&
              odd.Default() && odd.state == State::kInvalid && Describe(off) == "left_deadzone=30 right_deadzone=30 camera=100" &&
              Describe(v) == "left_deadzone=30 right_deadzone=30 camera=100 invert=vertical");
    auto run = [](const Config& c, bool gameplay, bool look) {
      int16_t a[4] = {11000, 12000, 13000, -32768};
      c.Invert(a[0], a[1], a[2], a[3], gameplay, look);
      return std::vector<int>(a, a + 4);
    };
    using V = std::vector<int>;
    check("invert: the right stick in gameplay, one axis or both, full travel stays full",
          run(h, true, false) == V{11000, 12000, -13000, -32768} && run(v, true, false) == V{11000, 12000, 13000, 32767} &&
              run(both, true, false) == V{11000, 12000, -13000, 32767});
    check("invert: the left stick in Look Mode", run(both, true, true) == V{-11000, -12000, 13000, -32768});
    check("invert: nothing in menus, whatever Look Mode says",
          run(both, false, false) == V{11000, 12000, 13000, -32768} && run(both, false, true) == V{11000, 12000, 13000, -32768});
    r3hd_mouse::PublishGameplay(true);
    int16_t lx = 0, ly = 20000, rx = 20000, ry = 5000;
    both.ApplyDeadzones(lx, ly, rx, ry, false);
    check("invert: after the dead zone, with the game's own facts; at 30 % the deflection is the player's",
          ly == 20000 && rx == -20000 && ry == -5000);
    r3hd_mouse::PublishGameplay(false);
    both.ApplyDeadzones(lx, ly, rx, ry, false);
    check("invert: the same call in a menu changes nothing", ly == 20000 && rx == -20000 && ry == -5000);
  }

  // --- deadzones ------------------------------------------------------------------------------------------------
  check("30 % is the title's own dead zone, 9830 raw units", RawFromPercent(30) == kTitleDeadzone);
  {
    bool identity = true;
    for (int v = -32768; v <= 32767; ++v) identity = identity && Axis(int16_t(v), RawFromPercent(30)) == int16_t(v);
    check("default parity: at 30 % every one of the 65,536 axis values passes bit for bit", identity);
    const Config d;
    bool all = true;
    const int16_t samples[] = {-32768, -32767, -9830, -9829, -1, 0, 1, 9829, 9830, 16384, 32767};
    for (int16_t a : samples)
      for (int16_t b : samples) {
        int16_t lx = a, ly = b, rx = b, ry = a;
        d.ApplyDeadzones(lx, ly, rx, ry, false);
        all = all && lx == a && ly == b && rx == b && ry == a;
        lx = a, ly = b, rx = b, ry = a;
        d.ApplyDeadzones(lx, ly, rx, ry, true);
        all = all && lx == a && ly == b && rx == b && ry == a;
      }
    check("default parity: the default configuration leaves all four axes untouched (sticks exchanged or not)", all);
  }
  for (int p : {5, 10, 20, 24, 29, 31, 40, 50, 60}) {
    const int zone = RawFromPercent(p);
    char what[160];
    std::snprintf(what, sizeof what, "%d %%: below the zone sends 0, at the zone the title's first live value 9830",
                  p);
    check(what, Axis(int16_t(zone - 1), zone) == 0 && Axis(int16_t(-(zone - 1)), zone) == 0 &&
          Axis(int16_t(zone), zone) == kTitleDeadzone && Axis(int16_t(-zone), zone) == -kTitleDeadzone);
    std::snprintf(what, sizeof what, "%d %%: full deflection stays full (saturation kept), -32768 too", p);
    check(what, Axis(32767, zone) == 32767 && Axis(-32767, zone) == -32767 && Axis(-32768, zone) == -32767);
    bool monotonic = true, symmetric = true;
    int prev = 0;
    for (int a = 0; a <= kFull; ++a) {
      const int out = Axis(int16_t(a), zone);
      monotonic = monotonic && out >= prev && out <= kFull;
      symmetric = symmetric && Axis(int16_t(-a), zone) == -out;
      prev = out;
    }
    std::snprintf(what, sizeof what, "%d %%: monotonic and symmetric over the whole range", p);
    check(what, monotonic && symmetric);
    std::snprintf(what, sizeof what, "%d %%: the title answers exactly from the chosen zone (no second dead zone)", p);
    check(what, FirstAnswer(p) == zone);
  }
  check("the title alone answers from 9830 (30.0 %)", FirstAnswer(30) == 9830);
  {
    // Independent sticks: the left zone acts on the left stick only, the right zone on the right one.
    Config c = Config::Parse("10", "50", nullptr);
    const int16_t v = int16_t(RawFromPercent(20));  // 20 %: inside the right zone, outside the left one
    int16_t lx = v, ly = 0, rx = v, ry = 0;
    c.ApplyDeadzones(lx, ly, rx, ry, false);
    check("independent sticks: 20 % moves the left stick (zone 10 %) and not the right one (zone 50 %)",
          lx != 0 && TitleForce(lx) > 0.0f && rx == 0 && ly == 0 && ry == 0);
    // D-116: with the sticks exchanged the guest's left stick is the physical right one, which keeps its own zone.
    lx = v, rx = v;
    ly = ry = 0;
    c.ApplyDeadzones(lx, ly, rx, ry, true);
    check("sticks exchanged (D-116): each physical stick keeps its own zone", lx == 0 && rx != 0);
    // Per axis like the title: a diagonal at 20 % on each axis with zone 10 % reaches the title on both axes.
    int16_t dx = v, dy = int16_t(-v), z1 = 0, z2 = 0;
    c.ApplyDeadzones(dx, dy, z1, z2, false);
    check("per-axis zone (the title's square shape): a 20 % diagonal answers on both axes at 10 %",
          TitleForce(dx) > 0.0f && TitleForce(dy) < 0.0f);
    // A drifting stick: 25 % drift with a 40 % zone is silenced; the title alone would have turned it into 0 too only
    // below 30 %.
    Config drift = Config::Parse("40", "40", nullptr);
    int16_t drx = int16_t(RawFromPercent(35)), dry = 0, dlx = 0, dly = 0;
    drift.ApplyDeadzones(dlx, dly, drx, dry, false);
    check("drift: 35 % with a 40 % zone reaches the title as 0 (the title alone would see 35)", drx == 0);
  }

  // --- camera sensitivity -----------------------------------------------------------------------------------------
  {
    CameraTurn full(100);
    check("100 %: every poll unchanged (default parity)", OnPolls(full, 0, 600) == 600 &&
          full.Apply(0, -20000, true) == -20000 && full.Apply(0, 5, true) == 5);
    // The calibrated table (E-705): ends, monotonic, every percent of the range inside 1 .. 1000.
    bool mono = true, inside = true;
    for (int p = kMinCamera; p <= kMaxCamera; ++p) {
      inside = inside && DutyFor(p) >= 1 && DutyFor(p) <= 1000;
      if (p > kMinCamera) mono = mono && DutyFor(p) >= DutyFor(p - 1);
    }
    check("duty table: 100 % = every poll, monotonic, inside 1 .. 1000 per mille", DutyFor(100) == 1000 && mono && inside);
    for (int p : {20, 25, 50, 75, 90}) {
      CameraTurn c(p);
      const int d = DutyFor(p), on = OnPolls(c, 0, 600), want = (1000 + 599 * d) / 1000;
      char what[160];
      std::snprintf(what, sizeof what, "%d %% (duty %d per mille): %d of 600 polls of a held stick turn the camera", p, d,
                    want);
      check(what, on == want && c.Duty() == d);
      CameraTurn hf(p);
      std::snprintf(what, sizeof what, "%d %%: the same share at 120 polls a second (high FPS): %d of 1200", p,
                    (1000 + 1199 * d) / 1000);
      check(what, OnPolls(hf, 0, 1200) == (1000 + 1199 * d) / 1000);
    }
    CameraTurn half(100);
    half.Sweep("500");
    std::vector<int> pattern;
    for (int i = 0; i < 6; ++i) pattern.push_back(half.Apply(0, 32767, true) != 0);
    check("duty 500: the first poll of a push turns, then every other poll (on off on off ...)",
          pattern == std::vector<int>({1, 0, 1, 0, 1, 0}));
    CameraTurn quarter(100);
    quarter.Sweep("250");
    pattern.clear();
    for (int i = 0; i < 8; ++i) pattern.push_back(quarter.Apply(0, -32767, true) != 0);
    check("duty 250: one poll in four, starting at once; a left push likewise",
          pattern == std::vector<int>({1, 0, 0, 0, 1, 0, 0, 0}));
    CameraTurn sw(100);
    sw.Sweep("100, 1000,bad,0,2000,500");
    const int s1 = OnPolls(sw, 0, 10);
    sw.Apply(0, 0, true);
    const int s2 = OnPolls(sw, 0, 10);
    sw.Apply(0, 0, true);
    const int s3 = OnPolls(sw, 0, 10);
    sw.Apply(0, 0, true);
    const int s4 = OnPolls(sw, 0, 10);
    check("test sweep: each push takes the next valid duty (100, 1000, 500, then 100 again); 0 / 2000 / text ignored",
          s1 == 1 && s2 == 10 && s3 == 5 && s4 == 1);
    CameraTurn none(100);
    none.Sweep(nullptr);
    check("test sweep: no list = the configuration's duty", OnPolls(none, 0, 10) == 10 && none.Duty() == 1000);
    CameraTurn c(100);
    c.Sweep("500");
    OnPolls(c, 0, 3);  // on off on: the next would be off
    check("a release (the title would see 0) ends the push: the next push starts with a turning poll",
          c.Apply(0, 0, true) == 0 && c.Apply(0, 32767, true) == 32767);
    CameraTurn d(100);
    d.Sweep("500");
    OnPolls(d, 0, 3);
    check("a value inside the title's own dead zone passes unchanged and counts as released",
          d.Apply(0, 9829, true) == 9829 && d.Apply(0, 32767, true) == 32767);
    CameraTurn m(100);
    m.Sweep("250");
    check("out of gameplay / in Look Mode (live = false): every poll unchanged",
          OnPolls(m, 0, 100, 32767, false) == 100 && OnPolls(m, 0, 100, -32767, false) == 100);
    check("back in gameplay a held stick starts with a turning poll", m.Apply(0, 32767, true) == 32767);
    CameraTurn u(100);
    u.Sweep("500");
    const int a0 = u.Apply(0, 32767, true) != 0, a1 = u.Apply(1, 32767, true) != 0;
    const int b0 = u.Apply(0, 32767, true) != 0, b1 = u.Apply(1, 32767, true) != 0;
    check("each guest user (a pad of its own, D-325) keeps its own count", a0 && a1 && !b0 && !b1);
    check("an unknown user index passes unchanged", u.Apply(7, 32767, true) == 32767 && u.Apply(7, 32767, true) == 32767);
    // Controller disconnect / reconnect: SDL centres the sticks before it removes a pad (RE_NOTES "Input state
    // lifecycle facts"), and a reconnected pad starts centred; the camera count starts afresh either way.
    CameraTurn r(100);
    r.Sweep("500");
    OnPolls(r, 0, 5);
    check("disconnect: the centring SDL sends ends the push; the reconnected pad's first push turns at once",
          r.Apply(0, 0, true) == 0 && r.Apply(0, 32767, true) == 32767 && r.Apply(0, 32767, true) == 0);
  }

  // --- the whole physical path (InputSystem::GetState for one physical pad) ----------------------------------------
  {
    const Config c = Config::Parse("10", "20", "50");
    CameraTurn cam(c.camera);
    int moved = 0, turned = 0;
    for (int i = 0; i < 60; ++i) {
      int16_t lx = int16_t(RawFromPercent(15)), ly = 0, rx = int16_t(RawFromPercent(25)), ry = int16_t(-20000);
      c.ApplyDeadzones(lx, ly, rx, ry, false);
      rx = cam.Apply(0, rx, true);
      moved += TitleForce(lx) > 0.0f;
      turned += TitleForce(rx) > 0.0f;
      check("vertical right stick never modulated", ry == Axis(int16_t(-20000), RawFromPercent(20)));
    }
    check("whole path: a 15 % left push moves on every poll with a 10 % zone; a 25 % right push turns on "
          "the polls of its duty with a 20 % zone and 50 % camera", moved == 60 && turned == (1000 + 59 * DutyFor(50)) / 1000);
  }

  std::printf("R3HD_PADTUNE_TEST %s %d/%d\n", g_fail ? "FAIL" : "PASS", g_pass, g_pass + g_fail);
  return g_fail ? 1 : 0;
}
