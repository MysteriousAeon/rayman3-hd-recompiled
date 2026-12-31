// See platform.h.
#include "platform.h"

#if defined(__SWITCH__)
#include <switch.h>
#elif defined(__PS4__)
#include <cstdint>
#else
#include <sys/resource.h>
#include <sys/syscall.h>
#endif
#include <time.h>
#include <unistd.h>

#include <cstdlib>

#include <rex/logging.h>
#include <rex/runtime.h>

#include "app_bridge.h"

namespace r3plume::platform {

std::FILE* Open(const std::filesystem::path& path, const char* mode) { return std::fopen(path.c_str(), mode); }

std::filesystem::path CacheFolder() {
#if defined(__ANDROID__) || defined(__SWITCH__)
  const rex::Runtime* runtime = rex::Runtime::instance();
  return runtime ? runtime->cache_root() : std::filesystem::path();
#elif defined(__PS4__)
  std::error_code ec;
  if (std::filesystem::is_regular_file("/app0/cache/native_renderer_shaders.bin", ec)) {
    return "/app0/cache";
  }
  return "/data/R3HD/cache";
#else
  std::error_code ec;
  const std::filesystem::path dir = std::filesystem::read_symlink("/proc/self/exe", ec).parent_path();
  const std::filesystem::path cache = dir.parent_path() / "cache";
  return dir.filename() == "bin" && std::filesystem::is_directory(cache, ec) ? cache : dir;
#endif
}

std::filesystem::path PathFromEnvironment(const char* name) {
  const char* value = std::getenv(name);
  return value ? std::filesystem::path(value) : std::filesystem::path();
}

void SetThreadPriority(Priority priority) {  // a nice value belongs to a thread on Linux
#if defined(__SWITCH__) || defined(__PS4__)
  (void)priority;
#else
  setpriority(PRIO_PROCESS, id_t(syscall(SYS_gettid)), priority == Priority::kLowest ? 15 : 5);
#endif
}

void LocalTime(int& hour, int& minute, int& second, int& millisecond) {
  timespec now{};
  clock_gettime(CLOCK_REALTIME, &now);
  tm local{};
  localtime_r(&now.tv_sec, &local);
  hour = local.tm_hour;
  minute = local.tm_min;
  second = local.tm_sec;
  millisecond = int(now.tv_nsec / 1000000);
}

void WaitUntil(std::chrono::steady_clock::time_point due) {
  for (;;) {
    const auto left = due - std::chrono::steady_clock::now();
    if (left <= std::chrono::nanoseconds(0)) return;
    if (left > std::chrono::microseconds(200)) {
      const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(left).count() - 150000;
      const timespec t{time_t(ns / 1000000000), long(ns % 1000000000)};
      nanosleep(&t, nullptr);
    } else {
#ifdef __aarch64__
      __asm__ volatile("yield");
#else
      __builtin_ia32_pause();
#endif
    }
  }
}

plume::RenderWindow SwapChainWindow(void* window) {
#if defined(__ANDROID__)
  return static_cast<ANativeWindow*>(window);
#elif defined(__SWITCH__)
  plume::RenderWindow out;
  out.window = window;
  out.getSize = [](uint32_t& width, uint32_t& height) { r3port::WindowPixels(width, height); };
  return out;
#elif defined(__PS4__)
  (void)window;
  plume::RenderWindow out;
  out.width = 1920;
  out.height = 1080;
  out.getSize = [](uint32_t& width, uint32_t& height) { r3port::WindowPixels(width, height); };
  return out;
#else
  (void)window;
  const r3port::LinuxWindow w = r3port::NativeWindow();
  plume::RenderWindow out;
  out.xcbConnection = w.xcbConnection;
  out.xcbWindow = w.xcbWindow;
  out.waylandDisplay = w.waylandDisplay;
  out.waylandSurface = w.waylandSurface;
  out.getSize = [](uint32_t& width, uint32_t& height) { r3port::WindowPixels(width, height); };
  return out;
#endif
}

bool WindowSize(void*, int& width, int& height) {
  uint32_t w = 0, h = 0;
  if (!r3port::WindowPixels(w, h)) return false;
  width = int(w);
  height = int(h);
  return true;
}

void PumpMessages() {}
double RefreshRate(void*) { return r3port::RefreshRate(); }
bool KeyHeld(int key) { return r3port::KeyHeld(key); }
void ErrorBox(void*, const char* text) {
  REXLOG_ERROR("R3PLUME {}", text);
  std::fprintf(stderr, "%s\n", text);
}

}  // namespace r3plume::platform
