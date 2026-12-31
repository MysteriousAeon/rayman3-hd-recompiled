// Rayman 3 HD Recompiled - hooks of the PS4 port.
//
// The hooks of the game are the same as on all other systems: this file includes tools/m2_host/m2_trace.cpp, so that a
// correction there reaches the PS4, too (G6-P363). Only the few functions named in the list below have a version of
// their own here. Written by SoftwareRat.
#define M11GpuWaitStep R3hdOtherGpuWaitStep
#define SettingsMenuAddEntry R3hdOtherMenuAddEntry
#define SettingsMenuActivate R3hdOtherMenuActivate
#define SettingsMenuHideSave R3hdOtherMenuHideSave
#include "../../../tools/m2_host/m2_trace.cpp"
#undef M11GpuWaitStep
#undef SettingsMenuAddEntry
#undef SettingsMenuActivate
#undef SettingsMenuHideSave

#include <sched.h>
#include <unistd.h>

#include <ctime>

#include <rex/input/ps4/r3hd_ps4_padspk.h>
#include <rex/input/ps4/r3hd_ps4_savedata.h>
#include <rex/runtime.h>

// M11 GPU wait step: on PS4 Orbis OS, usleep(100) rounds up to a full ~1.04 ms
// kernel tick, which turned 1800-iteration fence polls into 1.835 s freezes!
// Yield cleanly with sched_yield() first so the command-processor core runs
// immediately (~2 us), and only sleep briefly if genuinely stalled > 4096 polls.
void M11GpuWaitStep(PPCRegister&) {
  static std::atomic<unsigned long long> sleeps{0};
  thread_local long long last_ns = 0;
  thread_local unsigned streak = 0;
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  const long long now_ns =
      static_cast<long long>(ts.tv_sec) * 1000000000LL + static_cast<long long>(ts.tv_nsec);
  if (now_ns - last_ns > 500000LL) streak = 0;
  last_ns = now_ns;
  ++streak;
  if (streak <= 64) return;
  if (streak <= 4096) {
    sched_yield();
    return;
  }
  usleep(500);
  streak = 0;
  auto n = ++sleeps;
  if ((n & (n - 1)) == 0) REXLOG_INFO("R3HD-PS4: M11 gpu_wait sleeps={}", n);
}

// The menus of the title are records in its own memory (r3hd_settings_menu.h). The page numbers are fixed.
namespace {
constexpr uint32_t kPausePage = 10, kAdvancedPage = 16, kTitlePage = 27;
constexpr uint32_t kPauseLeaderboards = 4, kTitleLeaderboards = 5;
bool g_pause_shorter = false, g_title_shorter = false;

// The console has no leaderboards of the title. The item goes only when exactly one item, "Exit", follows it: then "Exit"
// gets its number, and the two functions below give the title its own number back.
bool RemoveLeaderboards(uint32_t page, uint32_t item) {
  using namespace r3hd_settings_menu;
  const uint32_t at = kPages + page * kPageBytes;
  const uint32_t total = M18Load(at + kTotal), visible = M18Load(at + kVisible);
  if (total != item + 2 || visible != total) return false;
  uint8_t* const base = M18Base();
  std::memcpy(base + at + kItems + item * kItemBytes, base + at + kItems + (item + 1) * kItemBytes, kItemBytes);
  std::memset(base + at + kItems + (item + 1) * kItemBytes, 0, kItemBytes);
  base[at + kSkip + item] = base[at + kSkip + item + 1];
  base[at + kSkip + item + 1] = 0;
  M18Store(at + kTotal, total - 1);
  M18Store(at + kVisible, visible - 1);
  return true;
}
}  // namespace

// After the title built its pages: "Controller Speaker" on Help & Options -> Controls -> Advanced Options. The title draws
// "On - Off" beside it from the byte at +568; r3hd_ps4_lightbar.h watches the item.
void SettingsMenuAddEntry() {
  using namespace r3hd_settings_menu;
  constexpr uint32_t kSwitch = 568, kNew = 3, kPageType = 6;
  const uint32_t at = kPages + kAdvancedPage * kPageBytes;
  if (M18Load(at + kType) != kPageType || M18Load(at + kTotal) != kNew) {
    REXLOG_WARN("R3HD-PS4 menu: page {} has type {} and {} items, left alone", kAdvancedPage, M18Load(at + kType), M18Load(at + kTotal));
    return;
  }
  uint8_t* const base = M18Base();
  char* const text = reinterpret_cast<char*>(base + at + kItems + kNew * kItemBytes);
  std::memset(text, 0, kItemBytes);
  std::strncpy(text, rex::r3hd_ps4_padspk::MenuItemLabel(), kItemBytes - 1);
  base[at + kSkip + kNew] = 0;
  base[at + kSwitch + kNew] = rex::r3hd_ps4_padspk::IsEnabled() ? 1 : 0;
  M18Store(at + kVisible, kNew + 1);
  M18Store(at + kTotal, kNew + 1);
  g_pause_shorter = RemoveLeaderboards(kPausePage, kPauseLeaderboards);
  g_title_shorter = RemoveLeaderboards(kTitlePage, kTitleLeaderboards);
  REXLOG_INFO("R3HD-PS4 menu: speaker item added, leaderboards removed: pause={} title={}", g_pause_shorter, g_title_shorter);
}
bool SettingsMenuActivate(PPCRegister&) { return false; }
void SettingsMenuHideSave(PPCRegister&, PPCRegister&) {}

// Called by the translated code at the three places of prepare_ps4_tree.py.
extern "C" uint32_t R3hdPs4PauseItem(uint32_t shown) {  // the pause menu knows "Exit" as 6
  return g_pause_shorter && shown == kPauseLeaderboards ? 6 : shown;
}
extern "C" void R3hdPs4TitleItem(uint32_t shown) {  // the title menu's "Exit" ends the program
  if (!g_title_shorter || shown != kTitleLeaderboards) return;
  REXLOG_INFO("R3HD-PS4: exit chosen in the title menu");
  rex::r3hd_ps4_savedata::Sync();
  std::exit(0);
}

// The picture is always 16:9 on a television. Without the SDK part of the wide picture these are the title's own values.
// There are no generated frames either.
extern "C" {
bool R3HDFGTrackScene() { return false; }
void R3HDFGRecordScene(uint32_t) {}
void R3HDAspectUpdateSurface(uint32_t, uint32_t) {}
void R3HDAspectSceneLimit(float) {}
void R3HDAspectPage() {}
float R3HDAspectProjectionYScale() { return 1.0f; }
float R3HDAspectWide() { return 1.0f; }
}
