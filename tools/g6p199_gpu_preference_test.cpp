// G6-P199 (D-422): unit tests for the default D3D12 adapter policy (pure parts of g6p199_gpu_preference.h).
// Build: clang++ -std=c++20 -O1 -Wall -I. g6p199_gpu_preference_test.cpp -o gpu_pref_test.exe
#define R3HD_GPU_PREFERENCE_PURE_ONLY
#include "g6p199_gpu_preference.h"

#include <cstdio>
#include <cstring>

static int g_checks = 0, g_fail = 0;
static void Check(bool ok, const char* name) {
  ++g_checks;
  if (!ok) {
    ++g_fail;
    std::printf("FAIL %s\n", name);
  }
}

int main() {
  using namespace r3hd_gpu;
  // Windows per-application preference strings.
  Check(ParseUserGpuPreference(nullptr) == -1, "g6p199_parse_null");
  Check(ParseUserGpuPreference(L"") == -1, "g6p199_parse_empty");
  Check(ParseUserGpuPreference(L"GpuPreference=0;") == 0, "g6p199_parse_let_windows_decide");
  Check(ParseUserGpuPreference(L"GpuPreference=1;") == 1, "g6p199_parse_power_saving");
  Check(ParseUserGpuPreference(L"GpuPreference=2;") == 2, "g6p199_parse_high_performance");
  Check(ParseUserGpuPreference(L"GpuPreference=2") == 2, "g6p199_parse_no_trailing_semicolon");
  Check(ParseUserGpuPreference(L"SwapEffectUpgradeEnable=1;GpuPreference=1;") == 1, "g6p199_parse_second_field");
  Check(ParseUserGpuPreference(L"GpuPreference=2;VRROptimizeEnable=0;") == 2, "g6p199_parse_first_field");
  Check(ParseUserGpuPreference(L"XGpuPreference=2;") == -1, "g6p199_parse_key_must_start_field");
  Check(ParseUserGpuPreference(L"GpuPreference=3;") == -1, "g6p199_parse_unknown_value");
  Check(ParseUserGpuPreference(L"GpuPreference=22;") == -1, "g6p199_parse_multi_digit");
  Check(ParseUserGpuPreference(L"GpuPreference=;") == -1, "g6p199_parse_missing_value");

  // Decisions: explicit adapter selection is untouched.
  Decision d = Decide(0, true, -1, true);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kExplicitIndex, "g6p199_explicit_index_0");
  d = Decide(1, true, 2, true);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kExplicitIndex, "g6p199_explicit_index_wins_over_windows");
  d = Decide(-2, true, -1, true);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kWarp, "g6p199_warp_unchanged");
  // Default policy.
  d = Decide(-1, true, -1, true);
  Check(d.order == Order::kHighPerformance && d.reason == Reason::kHighPerformance, "g6p199_default_high_performance");
  d = Decide(-1, true, 0, true);
  Check(d.order == Order::kHighPerformance, "g6p199_let_windows_decide_is_not_explicit");
  // The person's Windows Graphics choice is honoured through the operating system's own order.
  d = Decide(-1, true, 1, true);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kWindowsUserChoice, "g6p199_power_saving_respected");
  d = Decide(-1, true, 2, true);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kWindowsUserChoice, "g6p199_high_perf_choice_os_order");
  // Diagnostics and older Windows.
  d = Decide(-1, false, -1, true);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kCvarDisabled, "g6p199_cvar_restores_os_order");
  d = Decide(-1, true, -1, false);
  Check(d.order == Order::kOsDefault && d.reason == Reason::kNoFactory6, "g6p199_no_factory6_os_order");
  Check(std::strcmp(ReasonName(Reason::kHighPerformance), "high_performance") == 0, "g6p199_reason_name");
  Check(std::strcmp(UserPreferenceName(-1), "none") == 0 && std::strcmp(UserPreferenceName(1), "power_saving") == 0,
        "g6p199_user_pref_name");

  std::printf("G6P199_GPU_PREFERENCE_TEST %s checks=%d failures=%d\n", g_fail ? "FAIL" : "PASS", g_checks, g_fail);
  return g_fail ? 1 : 0;
}
