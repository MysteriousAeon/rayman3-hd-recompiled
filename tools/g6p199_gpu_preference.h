// G6-P199 (D-422): default D3D12 adapter policy on hybrid-GPU systems.
//
// The pinned SDK took the first hardware adapter of IDXGIFactory1::EnumAdapters1, the operating system's default
// order. On a hybrid laptop without a per-application Windows Graphics preference that order normally starts with
// the integrated GPU, so the game could render on it while a discrete GPU was idle (GitHub issue #16 hypothesis).
//
// Policy, only for the default d3d12_adapter = -1 (an explicit index >= 0 and WARP = -2 are unchanged):
//   1. A per-application choice the person made in Windows Settings > System > Display > Graphics ("Power saving" or
//      "High performance", HKCU\Software\Microsoft\DirectX\UserGpuPreferences, read only) keeps the operating
//      system's own order, which already applies that choice. "Let Windows decide" is not an explicit choice.
//   2. Otherwise, when IDXGIFactory6 exists (Windows 10 1803+), adapters are enumerated with
//      DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE (external, then discrete, then integrated GPUs).
//   3. The --d3d12_prefer_high_performance=false cvar restores the pinned order for diagnostics.
// In every order the first adapter that is not software and creates a feature level 11_0 device is used; if the
// high-performance order yields none, the default order is tried as before. Nothing is written to the registry,
// the Windows display settings or any driver control panel.
#pragma once
#include <cstdint>
#include <cwchar>

namespace r3hd_gpu {

enum class Order : uint32_t { kOsDefault = 0, kHighPerformance = 1 };

enum class Reason : uint32_t {
  kExplicitIndex = 0,      // d3d12_adapter >= 0
  kWarp = 1,               // d3d12_adapter == -2
  kCvarDisabled = 2,       // --d3d12_prefer_high_performance=false
  kWindowsUserChoice = 3,  // per-application Windows Graphics preference 1 or 2
  kNoFactory6 = 4,         // IDXGIFactory6 unavailable (older Windows)
  kHighPerformance = 5,    // default policy
};

// -1 = no per-application entry (or unreadable), 0 = "Let Windows decide", 1 = power saving, 2 = high performance.
// The value is a ';'-separated list such as "GpuPreference=2;" (other keys may precede or follow it).
inline int ParseUserGpuPreference(const wchar_t* value) {
  if (!value) return -1;
  static const wchar_t kKey[] = L"GpuPreference=";
  const size_t key_len = sizeof(kKey) / sizeof(kKey[0]) - 1;
  const wchar_t* p = value;
  while (*p) {
    const bool at_field = (p == value) || p[-1] == L';';
    if (at_field && std::wcsncmp(p, kKey, key_len) == 0) {
      const wchar_t* d = p + key_len;
      if (d[0] >= L'0' && d[0] <= L'2' && (d[1] == L';' || d[1] == L'\0')) return int(d[0] - L'0');
      return -1;
    }
    ++p;
  }
  return -1;
}

struct Decision {
  Order order = Order::kOsDefault;
  Reason reason = Reason::kHighPerformance;
};

inline Decision Decide(int d3d12_adapter_cvar, bool prefer_high_performance_cvar, int user_gpu_preference,
                       bool factory6_available) {
  Decision d;
  if (d3d12_adapter_cvar >= 0) { d.reason = Reason::kExplicitIndex; return d; }
  if (d3d12_adapter_cvar == -2) { d.reason = Reason::kWarp; return d; }
  if (!prefer_high_performance_cvar) { d.reason = Reason::kCvarDisabled; return d; }
  if (user_gpu_preference == 1 || user_gpu_preference == 2) { d.reason = Reason::kWindowsUserChoice; return d; }
  if (!factory6_available) { d.reason = Reason::kNoFactory6; return d; }
  d.order = Order::kHighPerformance;
  d.reason = Reason::kHighPerformance;
  return d;
}

inline const char* ReasonName(Reason r) {
  switch (r) {
    case Reason::kExplicitIndex: return "explicit_index";
    case Reason::kWarp: return "warp";
    case Reason::kCvarDisabled: return "os_order_cvar";
    case Reason::kWindowsUserChoice: return "windows_app_preference";
    case Reason::kNoFactory6: return "os_order_no_factory6";
    case Reason::kHighPerformance: return "high_performance";
  }
  return "unknown";
}

inline const char* UserPreferenceName(int pref) {
  switch (pref) {
    case 0: return "let_windows_decide";
    case 1: return "power_saving";
    case 2: return "high_performance";
    default: return "none";
  }
}

}  // namespace r3hd_gpu

#if defined(_WIN32) && !defined(R3HD_GPU_PREFERENCE_PURE_ONLY)
#include <windows.h>
namespace r3hd_gpu {
// Reads this executable's per-application Windows Graphics preference (read only; -1 when there is none).
inline int ReadUserGpuPreference() {
  wchar_t exe[MAX_PATH * 2]{};
  const DWORD n = GetModuleFileNameW(nullptr, exe, DWORD(sizeof(exe) / sizeof(exe[0])));
  if (n == 0 || n >= sizeof(exe) / sizeof(exe[0])) return -1;
  wchar_t data[256]{};
  DWORD bytes = sizeof(data) - sizeof(wchar_t);
  if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\DirectX\\UserGpuPreferences", exe, RRF_RT_REG_SZ,
                   nullptr, data, &bytes) != ERROR_SUCCESS) {
    return -1;
  }
  return ParseUserGpuPreference(data);
}
}  // namespace r3hd_gpu
#endif
