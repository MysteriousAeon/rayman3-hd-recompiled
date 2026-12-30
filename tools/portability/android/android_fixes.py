"""What the runtime needs to be built with Google's NDK for Android on ARM64, applied to a private copy only (G6-P259).

    python3 android_fixes.py apply SDK_COPY [SDK_SOURCES]
    python3 android_fixes.py selftest

Not part of any build of the game. The runtime already has Android branches for memory, threads and the Vulkan surface; what is
missing is the build description, the window of SDL as a surface, two small functions those branches call, and four things that
Android's C and C++ libraries do not have:
  clock_cast       the runtime's own replacement, today used for macOS only
  robust mutexes   the plain ones, as on macOS. A thread that is ended while it holds one leaves it locked
  cancel points    none; the runtime already ends threads with a signal on Android
  swapcontext      the guest's fibers switch with a few ARM64 instructions (src/core/fiber_arm64.h), usable on any ARM64 system
"""
import sys
from pathlib import Path

LICENSE = "// Written for Rayman 3 HD Recompiled's port study (G6-P259).\n"
FILES = {
    "include/rex/main_android.h": LICENSE + """#pragma once
#include <android/api-level.h>
namespace rex {
inline int GetAndroidApiLevel() { return android_get_device_api_level(); }
}  // namespace rex
""",
    "include/rex/background_android.h": LICENSE + """#pragma once
namespace rex {
// Set by the window while Android does not show the app. The graphics thread waits at the end of a frame until the app is back, so
// the game stands still at a safe place: no thread is stopped while it holds a lock. SDL silences the sound by itself.
void SetInBackground(bool on);
void WaitWhileInBackground();
}  // namespace rex
""",
    "include/rex/ui/surface_android.h": LICENSE + """#pragma once
#include <android/native_window.h>
#include <rex/ui/surface.h>
namespace rex {
namespace ui {
// The window of the app's activity as SDL hands it out. It is replaced whenever Android takes the picture away from the app and
// gives it back, so the surface keeps its own reference.
class AndroidNativeWindowSurface final : public Surface {
 public:
  explicit AndroidNativeWindowSurface(ANativeWindow* window) : window_(window) { ANativeWindow_acquire(window_); }
  ~AndroidNativeWindowSurface() override { ANativeWindow_release(window_); }
  TypeIndex GetType() const override { return kTypeIndex_AndroidNativeWindow; }
  ANativeWindow* window() const { return window_; }

 protected:
  bool GetSizeImpl(uint32_t& width_out, uint32_t& height_out) const override;

 private:
  ANativeWindow* window_;
};
}  // namespace ui
}  // namespace rex
""",
    "src/ui/surface_android.cpp": LICENSE + """#include <rex/ui/surface_android.h>
namespace rex {
namespace ui {
bool AndroidNativeWindowSurface::GetSizeImpl(uint32_t& width_out, uint32_t& height_out) const {
  const int32_t w = ANativeWindow_getWidth(window_), h = ANativeWindow_getHeight(window_);
  if (w <= 0 || h <= 0) return false;
  width_out = uint32_t(w);
  height_out = uint32_t(h);
  return true;
}
}  // namespace ui
}  // namespace rex
""",
    "src/core/android_start.cpp": LICENSE + """// Loads what the Android branches of memory_posix.cpp and threading_posix.cpp ask for, before anything else runs.
#include <condition_variable>
#include <mutex>

#include <rex/background_android.h>
#include <rex/filesystem.h>
#include <rex/logging.h>
#include <rex/memory/utils.h>
#include <rex/thread.h>
namespace rex::filesystem {
// A "content://" address needs Java. The game's files are expected in the app's own folder, as ordinary files.
int OpenAndroidContentFileDescriptor(const std::string_view, const char*) { return -1; }
}  // namespace rex::filesystem
namespace rex {
static std::mutex background_mutex;
static std::condition_variable background_changed;
static bool in_background = false;
void SetInBackground(bool on) {
  {
    std::lock_guard<std::mutex> lock(background_mutex);
    if (in_background == on) return;
    in_background = on;
  }
  background_changed.notify_all();
  REXLOG_INFO("ANDROID in_background={}", int(on));
}
void WaitWhileInBackground() {
  std::unique_lock<std::mutex> lock(background_mutex);
  background_changed.wait(lock, [] { return !in_background; });
}
}  // namespace rex
namespace {
struct Start {
  Start() {
    rex::memory::AndroidInitialize();
    rex::thread::AndroidInitialize();
  }
} start;
}  // namespace
""",
}
FIBER = "src/core/fiber_arm64.h"
FILES[FIBER] = LICENSE + r"""// Switches between two stacks on ARM64: what a call must preserve (x19-x30, d8-d15), the stack pointer and the
// floating-point mode, as swapcontext does. Unlike swapcontext it leaves the signal mask alone, so it makes no system call.
#pragma once
#include <cstdint>
namespace rex::thread::arm64 {
struct Saved {  // on the stack of a fiber that is not running
  uint64_t x19_x30[12];
  uint64_t d8_d15[8];
  uint64_t fpcr, unused;
};
static_assert(sizeof(Saved) == 176);

__attribute__((naked, noinline)) inline void Switch(void** /*x0: from*/, void* /*x1: to*/) {
  __asm__(
      "sub sp, sp, #176\n"
      "stp x19, x20, [sp]\n stp x21, x22, [sp, #16]\n stp x23, x24, [sp, #32]\n"
      "stp x25, x26, [sp, #48]\n stp x27, x28, [sp, #64]\n stp x29, x30, [sp, #80]\n"
      "stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n stp d12, d13, [sp, #128]\n stp d14, d15, [sp, #144]\n"
      "mrs x9, fpcr\n str x9, [sp, #160]\n"
      "mov x9, sp\n str x9, [x0]\n mov sp, x1\n"
      "ldr x9, [sp, #160]\n msr fpcr, x9\n"
      "ldp d14, d15, [sp, #144]\n ldp d12, d13, [sp, #128]\n ldp d10, d11, [sp, #112]\n ldp d8, d9, [sp, #96]\n"
      "ldp x29, x30, [sp, #80]\n ldp x27, x28, [sp, #64]\n ldp x25, x26, [sp, #48]\n"
      "ldp x23, x24, [sp, #32]\n ldp x21, x22, [sp, #16]\n ldp x19, x20, [sp]\n"
      "add sp, sp, #176\n ret\n");
}

// The first stack pointer of a new fiber: Switch "returns" into start, which must never return.
inline void* Prepare(uint8_t* stack, size_t size, void (*start)()) {
  auto* s = reinterpret_cast<Saved*>((reinterpret_cast<uintptr_t>(stack + size) & ~uintptr_t(15)) - sizeof(Saved));
  *s = {};
  s->x19_x30[11] = reinterpret_cast<uint64_t>(start);
  __asm__("mrs %0, fpcr" : "=r"(s->fpcr));
  return s;
}
}  // namespace rex::thread::arm64
"""
# file: [(text that must occur exactly once, its replacement)]
CHANGES = {
    "CMakeLists.txt": [
        ('        set(REX_PLATFORM "linux-arm64")\n',
         '        set(REX_PLATFORM "linux-arm64")\n        if(ANDROID)\n            set(REX_PLATFORM "android-arm64")\n        endif()\n')],
    "src/core/CMakeLists.txt": [
        ("elseif(UNIX)\n    target_link_libraries(rexcore PRIVATE pthread rt dl)\n",
         "elseif(ANDROID)\n    target_sources(rexcore PRIVATE android_start.cpp)\n    target_link_libraries(rexcore PRIVATE dl log android)\n"
         "elseif(UNIX)\n    target_link_libraries(rexcore PRIVATE pthread rt dl)\n")],
    # One app in one library: SDL's activity calls the ordinary main() of windowed_app_main_sdl.cpp.
    "include/rex/ui/windowed_app.h": [("#define XE_UI_WINDOWED_APPS_IN_LIBRARY 1\n", "#define XE_UI_WINDOWED_APPS_IN_LIBRARY 0\n")],
    "include/rex/chrono/chrono.h": [
        ("#ifdef __APPLE__\n// Apple libc++ does not expose", "#if defined(__APPLE__) || defined(__ANDROID__)\n// Neither Apple's nor the NDK's libc++ exposes")],
    "include/rex/thread/fiber.h": [
        ("#include <ucontext.h>\n", "#if !REX_PLATFORM_ANDROID\n#include <ucontext.h>\n#endif\n"),
        ("  ucontext_t context_{};\n", "#if REX_PLATFORM_ANDROID\n  void* sp_ = nullptr;\n#else\n  ucontext_t context_{};\n#endif\n")],
    "src/core/fiber_posix.cpp": [
        ("#include <cassert>\n", "#include <cassert>\n#if REX_PLATFORM_ANDROID\n#include \"fiber_arm64.h\"\n#endif\n"),
        ("  if (getcontext(&f->context_) == -1) {\n    delete f;\n    return nullptr;\n  }\n  f->is_thread_fiber_ = true;\n",
         "#if !REX_PLATFORM_ANDROID\n  if (getcontext(&f->context_) == -1) {\n    delete f;\n    return nullptr;\n  }\n#endif\n  f->is_thread_fiber_ = true;\n"),
        ("  f->stack_.resize(stack_size);\n", "  f->stack_.resize(stack_size);\n#if REX_PLATFORM_ANDROID\n"
         "  f->sp_ = arm64::Prepare(f->stack_.data(), f->stack_.size(), &Fiber::Trampoline);\n#else\n"),
        ("  makecontext(&f->context_, &Fiber::Trampoline, 0);\n", "  makecontext(&f->context_, &Fiber::Trampoline, 0);\n#endif\n"),
        ("  swapcontext(&from->context_, &target->context_);\n",
         "#if REX_PLATFORM_ANDROID\n  arm64::Switch(&from->sp_, target->sp_);\n#else\n  swapcontext(&from->context_, &target->context_);\n#endif\n")],
    # G6-P343: the NDK's clang 21 with -std=c++23 reads a reference parameter that has a constant default as that default, whatever the
    # caller passes. Every level but menu_00 was compared with the record of menu_00, so HD+ crown_cutout was refused. Nobody uses this
    # default outside a test. The compilers of Windows, Linux and the Switch do it right (tools/g6p343_native_picture_regression.py).
    "include/rex/g6p127_crown_blend.h": [
        ("host_path,\n                               const RecordSpec& spec = kMenu00CrownRecord) {",
         "host_path,\n                               const RecordSpec& spec) {")],
    "src/core/filesystem_posix.cpp": [
        # The process is Android's own; the program's folder is the one its libraries were unpacked to.
        ("std::filesystem::path GetExecutablePath() {\n#if defined(__APPLE__)\n",
         "std::filesystem::path GetExecutablePath() {\n#if defined(__ANDROID__)\n  Dl_info info{};\n"
         "  if (dladdr(reinterpret_cast<void*>(&GetExecutablePath), &info) && info.dli_fname) return info.dli_fname;\n  return {};\n"
         "#elif defined(__APPLE__)\n"),
        ("#include <rex/filesystem.h>\n", "#include <rex/filesystem.h>\n#ifdef __ANDROID__\n#include <dlfcn.h>\n#endif\n")],
    "src/core/memory_posix.cpp": [
        ("// TODO(tomc): Android or maybe na. idk\n", "#include <rex/main_android.h>\n#include <rex/string.h>\n#include <sys/syscall.h>\n// TODO(tomc): Android or maybe na. idk\n"),
        # Android 11 and later have memfd for apps; /dev/ashmem is closed to them since Android 10.
        ("  // Use /dev/ashmem on API versions below 26, which added ASharedMemory.\n",
         "  const int memory_fd = int(syscall(SYS_memfd_create, path.filename().c_str(), 1u /* MFD_CLOEXEC */));\n"
         "  if (memory_fd >= 0) {\n    if (ftruncate64(memory_fd, off64_t(length)) == 0) {\n"
         "      return static_cast<FileMappingHandle>(memory_fd);\n    }\n    close(memory_fd);\n  }\n\n"
         "  // Use /dev/ashmem on API versions below 26, which added ASharedMemory.\n")],
    "src/core/threading_posix.cpp": [
        ("    pthread_testcancel();\n    syscall(SYS_futex, &count_, FUTEX_WAIT_PRIVATE",
         "#if !REX_PLATFORM_ANDROID\n    pthread_testcancel();\n#endif\n    syscall(SYS_futex, &count_, FUTEX_WAIT_PRIVATE"),
        ("#if REX_PLATFORM_LINUX\n    // Use robust mutexes", "#if REX_PLATFORM_LINUX && !REX_PLATFORM_ANDROID\n    // Use robust mutexes"),
        ("#if REX_PLATFORM_LINUX\n    auto native_mutex", "#if REX_PLATFORM_LINUX && !REX_PLATFORM_ANDROID\n    auto native_mutex"),
        ("#if REX_PLATFORM_LINUX\n        auto native_mutex", "#if REX_PLATFORM_LINUX && !REX_PLATFORM_ANDROID\n        auto native_mutex")],
    "src/graphics/command_processor.cpp": [
        ("bool CommandProcessor::ExecutePacketType3_XE_SWAP(memory::RingBuffer* reader, uint32_t packet,\n"
         "                                                  uint32_t count) {\n",
         "bool CommandProcessor::ExecutePacketType3_XE_SWAP(memory::RingBuffer* reader, uint32_t packet,\n"
         "                                                  uint32_t count) {\n#if REX_PLATFORM_ANDROID\n  rex::WaitWhileInBackground();\n#endif\n"),
        ("#include <rex/graphics/command_processor.h>\n", "#include <rex/graphics/command_processor.h>\n#if REX_PLATFORM_ANDROID\n"
         "#include <rex/background_android.h>\n#endif\n")],
    # The screen, a remote control and every controller belong to the one player who holds the phone.
    "src/input/input_system.cpp": [
        ("  input->SetDeviceAssignment(std::make_unique<SlotAssignment>());\n",
         "#if REX_PLATFORM_ANDROID\n  input->SetDeviceAssignment(std::make_unique<SharedAssignment>());\n#else\n"
         "  input->SetDeviceAssignment(std::make_unique<SlotAssignment>());\n#endif\n")],
    # SDL holds this thread from the moment the app leaves the screen until it is back, so the message about leaving has to be acted on
    # while SDL is queueing it. The queued copy is handled again on return, just before the one about returning, and changes nothing.
    "src/ui/windowed_app_context_sdl.cpp": [
        ("  auto* context = static_cast<SDLWindowedAppContext*>(userdata);\n",
         "  auto* context = static_cast<SDLWindowedAppContext*>(userdata);\n#if REX_PLATFORM_ANDROID\n"
         "  if (event->type == SDL_EVENT_WINDOW_MINIMIZED && context->IsInUIThread()) context->ProcessEvent(*event);\n#endif\n")],
    "src/ui/CMakeLists.txt": [
        ("else()\n    set(REXUI_PLATFORM_SOURCES\n        surface_gnulinux.cpp\n",
         "elseif(ANDROID)\n    set(REXUI_PLATFORM_SOURCES\n        surface_android.cpp\n    )\n"
         "else()\n    set(REXUI_PLATFORM_SOURCES\n        surface_gnulinux.cpp\n"),
        ("# Platform-specific dependencies\nif(UNIX AND NOT APPLE)\n",
         "# Platform-specific dependencies\nif(ANDROID)\n    target_link_libraries(rexui PUBLIC android)\nelseif(UNIX AND NOT APPLE)\n")],
    "thirdparty/CMakeLists.txt": [
        ("# one in use stays a runtime choice.\nif(UNIX AND NOT APPLE)\n", "# one in use stays a runtime choice.\nif(UNIX AND NOT APPLE AND NOT ANDROID)\n")],
    "src/ui/window_sdl.cpp": [
        # Android takes the window away while the app is not in front and gives it another one afterwards.
        ("      OnMinimized(destruction_receiver);\n", "      OnMinimized(destruction_receiver);\n#if REX_PLATFORM_ANDROID\n"
         "      if (!destruction_receiver.IsWindowDestroyed()) OnSurfaceChanged(false);\n      rex::SetInBackground(true);\n#endif\n"),
        ("      OnRestored(destruction_receiver);\n", "      OnRestored(destruction_receiver);\n#if REX_PLATFORM_ANDROID\n"
         "      if (!destruction_receiver.IsWindowDestroyed()) OnSurfaceChanged(true);\n      rex::SetInBackground(false);\n#endif\n"),
        ("#else\n#include <X11/Xlib-xcb.h>\n", "#elif REX_PLATFORM_ANDROID\n#include <rex/background_android.h>\n#include <rex/ui/surface_android.h>\n#else\n#include <X11/Xlib-xcb.h>\n"),
        ("#else\n  SDL_PropertiesID props = SDL_GetWindowProperties(sdl_window_);\n  if (allowed_types & Surface::kTypeFlag_WaylandSurface) {\n",
         "#elif REX_PLATFORM_ANDROID\n  if (allowed_types & Surface::kTypeFlag_AndroidNativeWindow) {\n"
         "    auto* window = static_cast<ANativeWindow*>(SDL_GetPointerProperty(SDL_GetWindowProperties(sdl_window_),\n"
         "                                                                      SDL_PROP_WINDOW_ANDROID_WINDOW_POINTER, nullptr));\n"
         "    if (window) {\n      return std::make_unique<AndroidNativeWindowSurface>(window);\n    }\n  }\n"
         "#else\n  SDL_PropertiesID props = SDL_GetWindowProperties(sdl_window_);\n  if (allowed_types & Surface::kTypeFlag_WaylandSurface) {\n")],
    # G6-P321/G6-P322: Android AAudio accepts 6ch requests even on stereo phone speakers and drops/attenuates C/BL/BR.
    # Open 2ch stereo on Android (unless R3HD_ANDROID_SURROUND=1) so our ITU-R BS.775 5.1->stereo fold runs.
    # Also avoid redundant destroy+reopen when already 2ch, and retry transient AAUDIO_ERROR_DISCONNECTED during
    # startup (with openslES fallback) so the main game's XAudioRegisterRenderDriverClient never fails and leaves
    # IXAudio2 uninitialized (which caused a fatal guest read of 0x0000006C on the first menu sound).
    "src/audio/sdl/sdl_audio_driver.cpp": [
        ("  desired_spec.channels = frame_channels_;\n  sdl_device_channels_ = frame_channels_;\n"
         "  sdl_stream_ = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &desired_spec,\n"
         "                                          SDLCallback, this);\n",
         "#if defined(__ANDROID__)\n"
         "  const char* android_surround = std::getenv(\"R3HD_ANDROID_SURROUND\");\n"
         "  const bool keep_surround = android_surround && std::strcmp(android_surround, \"1\") == 0;\n"
         "  desired_spec.channels = keep_surround ? frame_channels_ : 2;\n"
         "  sdl_device_channels_ = static_cast<uint8_t>(desired_spec.channels);\n"
         "  constexpr int kAndroidOpenAttempts = 6;\n"
         "  for (int attempt = 1; attempt <= kAndroidOpenAttempts; ++attempt) {\n"
         "    sdl_stream_ = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &desired_spec,\n"
         "                                            SDLCallback, this);\n"
         "    if (sdl_stream_) {\n"
         "      if (attempt > 1) {\n"
         "        REXAPU_INFO(\"SDL_OpenAudioDeviceStream() recovered on attempt {}/{}\", attempt,\n"
         "                    kAndroidOpenAttempts);\n"
         "      }\n"
         "      break;\n"
         "    }\n"
         "    REXAPU_WARN(\"SDL_OpenAudioDeviceStream() attempt {}/{} failed: {}\", attempt,\n"
         "                kAndroidOpenAttempts, SDL_GetError());\n"
         "    if (attempt < kAndroidOpenAttempts) {\n"
         "      SDL_Delay(200);\n"
         "    }\n"
         "  }\n"
         "  if (!sdl_stream_) {\n"
         "    REXAPU_WARN(\"SDL_OpenAudioDeviceStream() exhausted AAudio retries; trying openslES fallback\");\n"
         "    SDL_QuitSubSystem(SDL_INIT_AUDIO);\n"
         "    sdl_initialized_ = false;\n"
         "    SDL_SetHintWithPriority(SDL_HINT_AUDIO_DRIVER, \"openslES\", SDL_HINT_OVERRIDE);\n"
         "    if (SDL_InitSubSystem(SDL_INIT_AUDIO)) {\n"
         "      sdl_initialized_ = true;\n"
         "      sdl_stream_ = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &desired_spec,\n"
         "                                              SDLCallback, this);\n"
         "    }\n"
         "  }\n"
         "#else\n"
         "  desired_spec.channels = frame_channels_;\n"
         "  sdl_device_channels_ = frame_channels_;\n"
         "  sdl_stream_ = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &desired_spec,\n"
         "                                          SDLCallback, this);\n"
         "#endif\n"),
        ("  if (obtained_spec.channels <= 2) {\n",
         "  if (obtained_spec.channels <= 2 && sdl_device_channels_ != 2) {\n")],
    # G6-P321 (reusing verified G6-P316 early_uploads.h): batch unchanged/unused shared-memory uploads before the
    # submission's first command, avoiding menu page-upload / mprotect / TBDR render-pass split storms on Android.
    "include/rex/graphics/shared_memory.h": [
        ("#include <cstdint>\n", "#include <algorithm>\n#include <cstdint>\n"),
        ("  bool RequestRange(uint32_t start, uint32_t length);\n",
         "  bool RequestRange(uint32_t start, uint32_t length);\n"
         "  void R3HDUse(uint32_t start, uint32_t length) {\n"
         "    if (!length || start >= kBufferSize) return;\n"
         "    const uint32_t clamped = std::min(length, kBufferSize - start);\n"
         "    const uint32_t end_byte = start + clamped - 1;\n"
         "    const uint32_t first = start >> page_size_log2_, last = end_byte >> page_size_log2_;\n"
         "    for (uint32_t p = first; p <= last; ++p) {\n"
         "      r3hd_used_[p >> 6] |= uint64_t(1) << (p & 63);\n"
         "      if (page_size_log2_ == 12) {\n"
         "        const uint32_t lo = (p == first) ? (start & 4095u) : 0u;\n"
         "        const uint32_t hi = (p == last) ? (end_byte & 4095u) : 4095u;\n"
         "        const uint32_t b0 = lo >> 6, b1 = hi >> 6;\n"
         "        const uint64_t mask = (b1 - b0 == 63u) ? UINT64_MAX : (((uint64_t(1) << (b1 - b0 + 1u)) - 1u) << b0);\n"
         "        if (!r3hd_used_sub_[p]) r3hd_used_pages_.push_back(p);\n"
         "        r3hd_used_sub_[p] |= mask;\n"
         "      }\n"
         "    }\n"
         "  }\n"
         "  std::vector<uint64_t> r3hd_used_ = std::vector<uint64_t>((kBufferSize >> 12) / 64);\n"
         "  std::vector<uint64_t> r3hd_used_sub_ = std::vector<uint64_t>(kBufferSize >> 12);\n"
         "  std::vector<uint32_t> r3hd_used_pages_;\n"
         "  std::vector<uint64_t> r3hd_hash_ = std::vector<uint64_t>(kBufferSize >> 12);\n"
         "  bool R3HDSame(uint32_t page) const;\n"
         "  void R3HDRemember(uint32_t page, uint32_t count);\n")],
    "src/graphics/shared_memory.cpp": [
        ("#include <rex/memory.h>\n\nnamespace rex::graphics {\n",
         "#include <rex/memory.h>\n\n#include <atomic>\n\n#include <rex/hash.h>\n\nnamespace rex::graphics {\n\n"
         "bool SharedMemory::R3HDSame(uint32_t page) const {\n"
         "  return r3hd_hash_[page] && r3hd_hash_[page] == XXH3_64bits(memory_.TranslatePhysical(page << page_size_log2_), size_t(1) << page_size_log2_);\n}\n\n"
         "void SharedMemory::R3HDRemember(uint32_t page, uint32_t count) {\n"
         "  for (uint32_t p = page; p < page + count; ++p) {\n"
         "    r3hd_hash_[p] = XXH3_64bits(memory_.TranslatePhysical(p << page_size_log2_), size_t(1) << page_size_log2_);\n"
         "  }\n"
         "  std::atomic_thread_fence(std::memory_order_acquire);\n"
         "  auto global_lock = global_critical_region_.Acquire();\n"
         "  for (uint32_t p = page; p < page + count; ++p) {\n"
         "    if (!(system_page_flags_valid_[p >> 6] >> (p & 63) & 1)) r3hd_hash_[p] = 0;\n  }\n}\n"),
        ("  SCOPE_profile_cpu_f(\"gpu\");\n\n  std::sort(merged_ranges.begin()",
         "  SCOPE_profile_cpu_f(\"gpu\");\n\n  struct R3HDUsed {\n"
         "    SharedMemory* memory;\n    const std::vector<std::pair<uint32_t, uint32_t>>& ranges;\n"
         "    ~R3HDUsed() {\n      for (const auto& r : ranges) memory->R3HDUse(r.first, r.second);\n    }\n  } r3hd_used{this, merged_ranges};\n\n"
         "  std::sort(merged_ranges.begin()"),
        ("  // Trigger modification callbacks so, for instance, resolved data is loaded to\n",
         "  R3HDUse(start, length);\n"
         "  std::fill(r3hd_hash_.begin() + (start >> page_size_log2_), r3hd_hash_.begin() + ((start + length - 1) >> page_size_log2_) + 1, 0);\n\n  // Trigger modification callbacks so, for instance, resolved data is loaded to\n")],
    "include/rex/graphics/vulkan/shared_memory.h": [
        ("  VkBuffer buffer() const { return buffer_; }\n",
         "  VkBuffer buffer() const { return buffer_; }\n  void R3HDCopyEarly(VkCommandBuffer command_buffer);\n"),
        ("  std::vector<VkBufferCopy> upload_regions_;\n",
         "  std::vector<VkBufferCopy> upload_regions_;\n"
         "  std::vector<std::pair<uint32_t, uint32_t>> R3HDUploadEarly(const std::vector<std::pair<uint32_t, uint32_t>>& ranges);\n"
         "  std::vector<std::pair<VkBuffer, VkBufferCopy>> r3hd_early_;\n"
         "  std::vector<uint8_t*> r3hd_early_map_ = std::vector<uint8_t*>(kBufferSize >> 12, nullptr);\n"
         "  std::vector<uint32_t> r3hd_early_list_;\n"
         "  uint64_t r3hd_submissions_ = 0, r3hd_early_pages_ = 0, r3hd_copies_ = 0, r3hd_merged_ = 0, r3hd_late_ = 0, r3hd_same_ = 0;\n")],
    "src/graphics/vulkan/shared_memory.cpp": [
        ("#include <cstring>\n", "#include <cstdlib>\n#include <cstring>\n"),
        ("bool VulkanSharedMemory::UploadRanges(\n    const std::vector<std::pair<uint32_t, uint32_t>>& upload_page_ranges) {\n",
         (Path(__file__).resolve().parents[1] / "switch/app/early_uploads.h").read_text(encoding="utf-8")
         + "\nbool VulkanSharedMemory::UploadRanges(\n"
         "    const std::vector<std::pair<uint32_t, uint32_t>>& r3hd_ranges) {\n"
         "  const std::vector<std::pair<uint32_t, uint32_t>> upload_page_ranges = R3HDUploadEarly(r3hd_ranges);\n"),
        ("                  upload_buffer_size);\n      if (upload_buffer_previous != upload_buffer",
         "                  upload_buffer_size);\n      R3HDRemember(upload_range_start, uint32_t(upload_buffer_size >> page_size_log2()));\n"
         "      if (upload_buffer_previous != upload_buffer")],
    "src/graphics/vulkan/command_processor.cpp": [
        ("    deferred_command_buffer_.Execute(command_buffer.buffer);\n",
         "    shared_memory_->R3HDCopyEarly(command_buffer.buffer);\n    deferred_command_buffer_.Execute(command_buffer.buffer);\n")],
}


def change(text: str, pairs):
    for old, new in pairs:
        if new in text:     # applied before
            continue
        if text.count(old) != 1:
            raise SystemExit("not as expected: " + old.splitlines()[0])
        text = text.replace(old, new)
    return text


def write(path: Path, data: bytes):
    if not path.is_file() or path.read_bytes() != data:   # an unchanged file is not compiled again
        path.write_bytes(data)


def apply(root: Path, original: Path):
    for name, pairs in CHANGES.items():
        path = root / name
        data = (original / name).read_bytes().decode()
        crlf = "\r\n" in data
        text = change(data.replace("\r\n", "\n"), pairs)
        write(path, (text.replace("\n", "\r\n") if crlf else text).encode())
    for name, text in FILES.items():
        write(root / name, text.encode())
    print("ANDROID_FIXES", sum(map(len, CHANGES.values())), "changes,", len(FILES), "new files")


def selftest():
    ok = []
    for name, pairs in CHANGES.items():
        source = "a\n" + "b\n".join(old for old, _ in pairs)
        once = change(source, pairs)
        ok += [once != source, change(once, pairs) == once]
        try:
            change("nothing", pairs)
            ok.append(False)
        except SystemExit:
            ok.append(True)
    print("ANDROID_FIXES_SELFTEST", "PASS" if all(ok) else "FAIL", sum(ok), "/", len(ok))
    return not all(ok)


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        sys.exit(selftest())
    if len(sys.argv) not in (3, 4) or sys.argv[1] != "apply":
        sys.exit(__doc__)
    apply(Path(sys.argv[2]), Path(sys.argv[-1]))
