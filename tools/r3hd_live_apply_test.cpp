// G6-P221 (D-450): standalone test of m2_host/r3hd_live_apply.h. With "dump" it prints what the header makes of every
// rate, V-Sync, mouse and window value; tools/g6p221_live_settings_regression.py compares that with the launcher's rules.
#include "m2_host/r3hd_live_apply.h"

#include <cstdio>
#include <cstring>

using namespace r3hd_live_apply;
static int checks = 0, fails = 0;
#define CHECK(c) (++checks, (c) ? (void)0 : (void)(++fails, std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #c)))

static void Dump() {
  for (int n = 60; n <= 361; ++n) {
    const std::string limit = n > 360 ? "unlimited" : std::to_string(n);
    for (const char* fg : {"off", "on"}) {
      std::printf("RATE\t%s\t%s", limit.c_str(), fg);
      const Values env = RateEnv(limit, fg);
      for (const char* name : kRateEnv) std::printf("\t%s", env.at(name).c_str());
      for (const char* vsync : {"off", "on"})
        std::printf("\t%s", EffectiveVsync({{"frame_rate_limit", limit}, {"frame_gen", fg}, {"display_vsync", vsync}}).c_str());
      std::printf("\n");
    }
  }
  for (int p = 1; p <= 100; ++p) std::printf("MOUSE\t%d\t%s\n", p, MouseScale(std::to_string(p)).c_str());
  for (const Row& r : kRows) std::printf("ROW\t%s\t%s\t%d\n", r.key, r.env, int(r.when));
  for (const Area& a : {Area{2560, 1400, 16, 39, 1.0}, Area{1920, 1040, 16, 39, 1.0}, Area{3840, 2100, 20, 50, 1.5},
                        Area{1366, 728, 16, 39, 1.0}, Area{1024, 560, 16, 39, 1.25}, Area{0, 0, 0, 0, 1.0}})
    for (const char* s : {"auto", "1280x720", "1280x800", "1600x900", "1920x1080", "1920x1200", "2560x1440", "2560x1600",
                          "1720x720", "2560x720", "2560x1080", "3440x1440"}) {
      const Size w = WindowSize(s, a);
      std::printf("WINDOW\t%d\t%d\t%d\t%d\t%d\t%s\t%d\t%d\n", a.width, a.height, a.frame_width, a.frame_height,
                  int(a.scale * 96), s, w.width, w.height);
    }
  for (const Size& s : {Size{0, 0}, Size{1280, 720}, Size{1280, 800}, Size{1600, 900}, Size{1720, 720}, Size{1920, 1080},
                        Size{1920, 1200}, Size{2560, 720}, Size{2560, 1080}, Size{2560, 1440}, Size{3440, 1440},
                        Size{3840, 1080}, Size{3840, 2160}, Size{5120, 1440}, Size{5120, 2160}, Size{900, 1400}})
    for (const char* setting : {"auto", "1", "1.5", "2", "3"})
      for (int wide = 0; wide < 2; ++wide)
        std::printf("SCALE\t%d\t%d\t%s\t%d\t%s\n", s.width, s.height, setting, wide, DrawScale(setting, wide, s).c_str());
}

int main(int argc, char** argv) {
  if (argc > 1 && !std::strcmp(argv[1], "dump")) {
    Dump();
    return 0;
  }
  // A plan is a difference: a value nobody touched is not in it.
  const Values launch{{"frame_rate_limit", "60"}, {"frame_gen", "off"}, {"display_vsync", "on"}, {"beam_color", "original"}};
  Values to = launch;
  to["beam_color"] = "restored";
  auto d = Differences(TargetOf(launch, false).env, TargetOf(to, false).env);
  CHECK(d.size() == 1 && d[0].first == "R3HD_BEAM_COLOR" && d[0].second == "restored");
  // Frame generation above 120 takes V-Sync with it, and gives it back.
  to = launch;
  to["frame_gen"] = "on";
  to["frame_rate_limit"] = "240";
  Values env = TargetOf(to, false).env;
  CHECK(env["R3HD_DISPLAY_VSYNC"] == "off" && env["R3HD_EXP_FRAMEGEN"] == "hybrid");
  CHECK(env["R3HD_EXP_FRAMEGEN_OUTPUT_FPS"] == "240" && env["R3HD_EXP_NATIVE_FPS"].empty());
  to["frame_gen"] = "off";
  env = TargetOf(to, false).env;
  CHECK(env["R3HD_DISPLAY_VSYNC"] == "on" && env["R3HD_EXP_NATIVE_FPS"] == "240" && env["R3HD_EXP_FRAMEGEN"].empty());
  // Vulkan: the same choice through the present modes, and no Direct3D 12 variable.
  Target v = TargetOf(launch, true);
  CHECK(!v.env.count("R3HD_DISPLAY_VSYNC") && v.cvars.at("vulkan_allow_present_mode_immediate") == "false");
  to = launch;
  to["display_vsync"] = "off";
  CHECK(TargetOf(to, true).cvars.at("vulkan_allow_present_mode_mailbox") == "true");
  // Every present name is one of the group's, and nothing else is.
  CHECK(PresentName("R3HD_DISPLAY_VSYNC") && PresentName("R3HD_EXP_NATIVE_120") && !PresentName("R3HD_BEAM_COLOR"));
  for (int p = 1; p <= 100; ++p) CHECK(MousePercent(MouseScale(std::to_string(p))) == std::to_string(p));
  // Status: nothing recorded, then applied only after a consumer asked, then a failure with its reason.
  std::map<std::string, Status> record;
  CHECK(StatusOf("beam_color", record).state == State::kUnchanged);
  record["beam_color"] = {State::kApplied, ""};
  r3hd_live::Change({{"R3HD_BEAM_COLOR", "restored"}});
  CHECK(StatusOf("beam_color", record).state == State::kWaiting);
  r3hd_live::Env("R3HD_BEAM_COLOR");
  CHECK(StatusOf("beam_color", record).state == State::kApplied);
  r3hd_live::Fail("R3HD_BEAM_COLOR", "why");
  CHECK(StatusOf("beam_color", record).state == State::kFailed && StatusOf("beam_color", record).reason == "why");
  // Turning native rendering off never waits for the skeletal switch, which only a native mode reads.
  record["frame_rate_limit"] = {State::kApplied, ""};
  r3hd_live::Change({{"R3HD_EXP_NATIVE_FPS", "144"}, {"R3HD_EXP_NATIVE_120_SKEL", "on"}});
  CHECK(StatusOf("frame_rate_limit", record).state == State::kWaiting);
  r3hd_live::Env("R3HD_EXP_NATIVE_FPS");
  CHECK(StatusOf("frame_rate_limit", record).state == State::kApplied);
  // G6-P243: the renderer's report in the words of the request, and the state of the resolution's own request.
  CHECK(DrawScaleNow(0).empty() && DrawScaleNow(3u << 16 | 3) == "1.5" && DrawScaleNow(2u << 16 | 2) == "1x1");
  CHECK(DrawScaleNow(6u << 16 | 4) == "3x2" && DrawScaleNow(8u << 16 | 6) == "4x3");
  record["render_scale"] = {State::kApplied, ""};
  CHECK(StatusOf("render_scale", record).state == State::kApplied);
  r3hd_live::Change({{kDrawScaleEnv, "3x3"}});
  CHECK(StatusOf("render_scale", record).state == State::kWaiting);
  r3hd_live::Env(kDrawScaleEnv);
  CHECK(StatusOf("render_scale", record).state == State::kApplied);
  r3hd_live::Fail(kDrawScaleEnv, "memory");
  CHECK(StatusOf("render_scale", record).state == State::kFailed && StatusOf("render_scale", record).reason == "memory");
  // "Applied" is not "generating": each state that a person can see has its own text; an unusable setting keeps its own.
  for (const char* name : {"active", "uneven", "display_pause", "display_limit", "gpu_pause", "failed"})
    CHECK(FrameGenText({State::kApplied, name}) && FrameGenText({State::kUnchanged, name}) && !FrameGenText({State::kFailed, name}));
  CHECK(!FrameGenText({State::kApplied, ""}) && !FrameGenText({State::kApplied, "starting"}) && !FrameGenText({State::kApplied, "off"}));
  // What a launch without the launcher's list runs.
  Values bare;
  FillFromLaunch(bare);
  CHECK(bare.at("frame_rate_limit") == "60" && bare.at("frame_gen") == "off" && bare.at("display_vsync") == "off");
  CHECK(!bare.count("layer_coords"));
  std::printf("R3HD_LIVE_APPLY_TEST %s checks=%d fails=%d\n", fails ? "FAIL" : "PASS", checks, fails);
  return fails ? 1 : 0;
}
