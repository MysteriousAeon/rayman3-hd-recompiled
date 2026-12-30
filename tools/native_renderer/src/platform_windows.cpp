// See platform.h.
#include "platform.h"

#include <windows.h>

#include <cstdlib>

#include "app_bridge.h"

namespace r3plume::platform {

std::FILE* Open(const std::filesystem::path& path, const char* mode) {
  const std::wstring wide(mode, mode + std::char_traits<char>::length(mode));
  return _wfopen(path.c_str(), wide.c_str());
}

std::filesystem::path CacheFolder() {
  wchar_t exe[MAX_PATH] = {};
  GetModuleFileNameW(nullptr, exe, MAX_PATH);
  std::filesystem::path dir = std::filesystem::path(exe).parent_path();
  if (dir.filename() == L"avx2" || dir.filename() == L"avx512") dir = dir.parent_path();  // build.py, CPU_BUILDS
  const std::filesystem::path cache = dir.parent_path() / "cache";
  std::error_code ec;
  return dir.filename() == L"bin" && std::filesystem::is_directory(cache, ec) ? cache : dir;
}

std::filesystem::path PathFromEnvironment(const char* name) {
  const std::wstring wide(name, name + std::char_traits<char>::length(name));
  const wchar_t* value = _wgetenv(wide.c_str());
  return value ? std::filesystem::path(value) : std::filesystem::path();
}

void SetThreadPriority(Priority priority) {
  ::SetThreadPriority(GetCurrentThread(), priority == Priority::kLowest ? THREAD_PRIORITY_LOWEST : THREAD_PRIORITY_BELOW_NORMAL);
}

void LocalTime(int& hour, int& minute, int& second, int& millisecond) {
  SYSTEMTIME st;
  GetLocalTime(&st);
  hour = st.wHour;
  minute = st.wMinute;
  second = st.wSecond;
  millisecond = st.wMilliseconds;
}

void WaitUntil(std::chrono::steady_clock::time_point due) {
  static thread_local HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, 0x00000002 /* HIGH_RESOLUTION */, TIMER_ALL_ACCESS);
  for (;;) {
    const double ms = std::chrono::duration<double, std::milli>(due - std::chrono::steady_clock::now()).count();
    if (ms <= 0) return;
    if (ms > 0.7 && timer) {
      LARGE_INTEGER li;
      li.QuadPart = -LONGLONG((ms - 0.5) * 10000.0);
      SetWaitableTimer(timer, &li, 0, nullptr, nullptr, FALSE);
      WaitForSingleObject(timer, DWORD(ms) + 2);
    } else {
      YieldProcessor();
    }
  }
}

plume::RenderWindow SwapChainWindow(void* window) { return static_cast<HWND>(window); }

bool WindowSize(void* window, int& width, int& height) {
  RECT rc{};
  if (!IsWindow(static_cast<HWND>(window)) || !GetClientRect(static_cast<HWND>(window), &rc)) return false;
  width = rc.right;
  height = rc.bottom;
  return true;
}

void PumpMessages() {
  MSG msg;
  while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
    TranslateMessage(&msg);
    DispatchMessageW(&msg);
  }
}

double RefreshRate(void* window) {
  MONITORINFOEXW mi{};
  mi.cbSize = sizeof(mi);
  DEVMODEW dm{};
  dm.dmSize = sizeof(dm);
  if (GetMonitorInfoW(MonitorFromWindow(static_cast<HWND>(window), MONITOR_DEFAULTTONEAREST), &mi) &&
      EnumDisplaySettingsW(mi.szDevice, ENUM_CURRENT_SETTINGS, &dm) && dm.dmDisplayFrequency > 1)
    return double(dm.dmDisplayFrequency);
  return 0;
}

bool KeyHeld(int key) {
  return GetForegroundWindow() == static_cast<HWND>(r3port::GameWindow()) && (GetAsyncKeyState(key) & 0x8000);
}

void ErrorBox(void* window, const char* text) {
  MessageBoxA(static_cast<HWND>(window), text, "Rayman 3 HD", MB_OK | MB_ICONERROR);
}

}  // namespace r3plume::platform
