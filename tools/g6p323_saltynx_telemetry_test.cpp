// G6-P323: Deterministic unit tests for clean-room MIT Switch SaltyNX telemetry publisher.
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "portability/switch/app/saltynx_telemetry.h"

namespace {

int g_checks = 0;
int g_failures = 0;

void Check(bool ok, const char* msg) {
  ++g_checks;
  if (!ok) {
    ++g_failures;
    std::fprintf(stderr, "FAIL: %s\n", msg);
  }
}

}  // namespace

int main() {
  using namespace r3hd_saltynx;

  // 1. Exact upstream SaltyNX / Status Monitor Overlay / ReverseNX-RT binary ABI layout.
  Check(sizeof(ResolutionCalls) == 6, "ResolutionCalls size == 6");
  Check(sizeof(NxFpsSharedBlock) == 174, "NxFpsSharedBlock size == 174");
  Check(sizeof(ReverseNxSharedBlock) == 9, "ReverseNxSharedBlock size == 9");
  Check(offsetof(NxFpsSharedBlock, MAGIC) == 0, "offsetof MAGIC == 0");
  Check(offsetof(NxFpsSharedBlock, FPS) == 4, "offsetof FPS == 4");
  Check(offsetof(NxFpsSharedBlock, FPSavg) == 5, "offsetof FPSavg == 5");
  Check(offsetof(NxFpsSharedBlock, pluginActive) == 9, "offsetof pluginActive == 9");
  Check(offsetof(NxFpsSharedBlock, API) == 14, "offsetof API == 14");
  Check(offsetof(NxFpsSharedBlock, FPSticks) == 15, "offsetof FPSticks == 15");
  Check(offsetof(NxFpsSharedBlock, Buffers) == 55, "offsetof Buffers == 55");
  Check(offsetof(NxFpsSharedBlock, renderCalls) == 60, "offsetof renderCalls == 60");
  Check(offsetof(NxFpsSharedBlock, viewportCalls) == 108, "offsetof viewportCalls == 108");
  Check(offsetof(NxFpsSharedBlock, frameNumber) == 165, "offsetof frameNumber == 165");

  // 2. Dynamic internal resolution decoding from r3hd_live::Shared().draw_scale_x2.
  uint32_t w = 0, h = 0;
  InternalResolutionFromScaleX2(0u, &w, &h);
  Check(w == 1280u && h == 720u, "scale 0 (uninitialized) defaults to 1280x720");
  InternalResolutionFromScaleX2((1u << 16) | 1u, &w, &h);
  Check(w == 640u && h == 360u, "scale 0.5x -> 640x360");
  InternalResolutionFromScaleX2((2u << 16) | 2u, &w, &h);
  Check(w == 1280u && h == 720u, "scale 1.0x -> 1280x720");
  InternalResolutionFromScaleX2((3u << 16) | 3u, &w, &h);
  Check(w == 1920u && h == 1080u, "scale 1.5x -> 1920x1080");

  // 3. Absent SaltyNX: completely non-blocking no-op, preserves real docked mode.
  Publisher pub;
  pub.EnsureInitialized();
  pub.Heartbeat(640, 360, 1000);
  pub.Update(30.0, 29.8, 640, 360, 10);
  Check(pub.EffectiveDocked(false) == false, "absent SaltyNX preserves handheld");
  Check(pub.EffectiveDocked(true) == true, "absent SaltyNX preserves docked");
  Check(!pub.QueryReverseState().present, "absent SaltyNX reports ReverseNX not present");

  // 4. Connected shared blocks: FPS, frame times, dynamic resolution, no clock/FPS manipulation.
  NxFpsSharedBlock fps{};
  ReverseNxSharedBlock rev{};
  pub.ResetForTest();
  pub.AttachForTest(&fps, &rev);
  Check(fps.MAGIC == kNxFpsMagic, "NxFps MAGIC == 0x465053");
  Check(fps.API == kApiVulkan, "NxFps API == Vulkan (3)");
  Check(fps.FPSlocked == 0 && fps.FPSmode == 0 && fps.ZeroSync == 0 && !fps.forceOriginalRefreshRate &&
            !fps.dontForce60InDocked && !fps.forceSuspend && fps.FPSlockedDocked == 0,
        "no FPS lock or refresh-rate manipulation fields set");
  Check(rev.MAGIC == kReverseNxMagic && rev.def && rev.pluginActive, "ReverseNX initialized system-controlled");

  // Simulate 12 frames at 30 FPS (19.2 MHz / 30 = 640,000 ticks/frame), transitioning 640x360 -> 1280x720.
  const uint64_t kFrameTicks = 640000u;
  uint64_t tick = 1000000u;
  for (int i = 0; i < 12; ++i) {
    fps.pluginActive = false;  // overlay clears pluginActive every 100 ms
    const uint32_t rw = (i < 6) ? 640u : 1280u;
    const uint32_t rh = (i < 6) ? 360u : 720u;
    pub.Heartbeat(rw, rh, tick);
    tick += kFrameTicks;
  }
  Check(fps.pluginActive == true, "Heartbeat re-asserts pluginActive");
  Check(fps.frameNumber == 12u, "frameNumber tracks presented frames");
  Check(fps.renderCalls[0].width == 1280u && fps.renderCalls[0].height == 720u && fps.renderCalls[0].calls == 1u,
        "renderCalls[0] reflects live dynamic internal resolution 1280x720");
  Check(fps.viewportCalls[0].width == 1280u && fps.viewportCalls[0].height == 720u,
        "viewportCalls[0] reflects live dynamic internal resolution");
  bool all_ticks_ok = true;
  for (int i = 0; i < 10; ++i) {
    if (fps.FPSticks[i] != kFrameTicks) all_ticks_ok = false;
  }
  Check(all_ticks_ok, "FPSticks[10] ring buffer records exact 19.2 MHz frame tick durations");

  // 1-second summary update while dynamic resolution drops back to 640x360.
  pub.Update(29.7, 30.1, 640, 360, 12);
  Check(fps.FPS == 30u, "FPS rounded to nearest uint8");
  Check(fps.FPSavg > 30.0f && fps.FPSavg < 30.2f, "FPSavg updated");
  Check(fps.renderCalls[0].width == 640u && fps.renderCalls[0].height == 360u,
        "Update reports dynamic drop back to 640x360");

  // 5. ReverseNX-RT: system-controlled mirrors real console; manual override obeys overlay.
  Check(pub.EffectiveDocked(false) == false && !rev.isDocked, "ReverseNX def=true mirrors handheld");
  Check(pub.EffectiveDocked(true) == true && rev.isDocked, "ReverseNX def=true mirrors docked");
  rev.def = false;
  rev.isDocked = true;
  Check(pub.EffectiveDocked(false) == true, "ReverseNX def=false overrides handheld -> docked");
  rev.isDocked = false;
  Check(pub.EffectiveDocked(true) == false, "ReverseNX def=false overrides docked -> handheld");
  const auto st = pub.QueryReverseState();
  Check(st.present && !st.system_controlled && !st.docked && st.plugin_active, "QueryReverseState accurate");

  // 6. G6-P325: Port result classification, 0xEA01 immediate stop, 0xE01 busy retry, and MAGIC-cleared recovery.
  Check(ClassifyPortResult(0u) == ConnectOutcome::kConnected, "rc=0 -> kConnected");
  Check(ClassifyPortResult(kRcNotFound) == ConnectOutcome::kAbsent, "rc=0xEA01 -> kAbsent");
  Check(ClassifyPortResult(kRcOutOfSessions) == ConnectOutcome::kBusyRetry, "rc=0xE01 -> kBusyRetry");
  Check(ClassifyPortResult(kRcLimitReached) == ConnectOutcome::kBusyRetry, "rc=0x10801 -> kBusyRetry");
  Check(ClassifyPortResult(0x1234u) == ConnectOutcome::kFailed, "unknown rc -> kFailed");

  // 0xEA01 stops permanently on first attempt (0 retries).
  pub.ResetForTest();
  Check(pub.SimulateConnectStepForTest(kRcNotFound, &fps, &rev) == ConnectOutcome::kAbsent, "0xEA01 returns kAbsent");
  Check(pub.BusyRetries() == 0, "0xEA01 does not increment busy_retries");
  Check(pub.SimulateConnectStepForTest(0u, &fps, &rev) == ConnectOutcome::kAbsent, "0xEA01 is terminal");

  // 0xE01 retries non-blocking and connects once port frees.
  pub.ResetForTest();
  Check(pub.SimulateConnectStepForTest(kRcOutOfSessions, &fps, &rev) == ConnectOutcome::kBusyRetry, "0xE01 #1 retries");
  Check(pub.SimulateConnectStepForTest(kRcOutOfSessions, &fps, &rev) == ConnectOutcome::kBusyRetry, "0xE01 #2 retries");
  Check(pub.BusyRetries() == 2, "busy_retries == 2");
  Check(pub.SimulateConnectStepForTest(0u, &fps, &rev) == ConnectOutcome::kConnected, "connect succeeds after busy retries");
  Check(fps.MAGIC == kNxFpsMagic && rev.MAGIC == kReverseNxMagic, "blocks initialized after retry connect");

  // SaltyNX zeroing shmem+4..4095 (or MAGIC) on focus transition is automatically recovered.
  std::memset(&fps, 0, sizeof(fps));
  pub.Heartbeat(1280, 720, tick + kFrameTicks);
  Check(fps.MAGIC == kNxFpsMagic && fps.API == kApiVulkan && fps.pluginActive, "Heartbeat restores cleared MAGIC/header");
  std::memset(&rev, 0, sizeof(rev));
  Check(pub.EffectiveDocked(true) == true && rev.MAGIC == kReverseNxMagic && rev.isDocked, "EffectiveDocked restores cleared ReverseNX MAGIC");

  // 0xE01 retry cap terminates cleanly after kMaxBusyRetries.
  pub.ResetForTest();
  ConnectOutcome last = ConnectOutcome::kPending;
  for (int i = 0; i < kMaxBusyRetries; ++i) {
    last = pub.SimulateConnectStepForTest(kRcOutOfSessions, &fps, &rev);
  }
  Check(last == ConnectOutcome::kFailed && pub.BusyRetries() == kMaxBusyRetries, "0xE01 caps at kMaxBusyRetries");

  std::printf("g6p323_saltynx_telemetry_test checks=%d failures=%d\n", g_checks, g_failures);
  return g_failures ? 1 : 0;
}
