#!/usr/bin/env python3
"""This project's own changes to the merged Switch runtime (merge.sh), for the port study only: the Vulkan window of the console, one
static program with our renderer in it, and what the merge leaves open.     switch_fixes.py SDK | game SOURCES

SOURCES: a copy of the game's own start files (src/), changed in place."""
import re
import sys
from pathlib import Path

VI = "#ifdef VK_USE_PLATFORM_VI_NN\n"
_V = "src/graphics/vulkan/"
PAD = "src/input/switch/switch_input_driver.cpp"
DCB, DCB_H = _V + "deferred_command_buffer.cpp", "include/rex/graphics/vulkan/deferred_command_buffer.h"
VCP, RTC, VTC, VSM = (_V + n + ".cpp" for n in ("command_processor", "render_target_cache", "texture_cache", "shared_memory"))
NATIVE_CHECK = [
    ("src/ui/windowed_app_main_switch.cpp", "  r3hd_saltynx::Instance().EnsureInitialized();", "  if (R3hdSwitchNativeCheck) R3hdSwitchNativeCheck((rex::filesystem::GetExecutableFolder() / \"\").string().c_str());\n  r3hd_saltynx::Instance().EnsureInitialized();"),
    ("src/ui/windowed_app_main_switch.cpp", "extern u32 __nx_applet_exit_mode;\n", "extern u32 __nx_applet_exit_mode;\n__attribute__((weak)) void R3hdSwitchNativeCheck(const char* home);\n"),
]
EDITS = [
    # Mesa's driver: every archive of ours, in a circle, or, without it, a program that links and says that it has no driver
    ("cmake/rexglue_switch.cmake", """if(NOT EXISTS "${REXGLUE_SWITCH_NVK_SDK}/lib/libvulkan.a")
    message(FATAL_ERROR
        "REXGLUE_SWITCH_NVK_SDK must point at <mesa-...-horizon-sdk>/opt/devkitpro/portlibs/switch "
        "(no lib/libvulkan.a under '${REXGLUE_SWITCH_NVK_SDK}')")
endif()
""", ""),
    ("cmake/rexglue_switch.cmake", """    target_link_directories(rexglue_switch_nvk INTERFACE
        "${REXGLUE_SWITCH_NVK_SDK}/lib"
        "${DEVKITPRO}/portlibs/switch/lib"
        "${DEVKITPRO}/libnx/lib")
    target_link_libraries(rexglue_switch_nvk INTERFACE
        vulkan expat zstd z nx
        vulkan expat zstd z nx
        stdc++ m)
""", """    set(_driver)
    if(EXISTS "${REXGLUE_SWITCH_NVK_SDK}/lib/libvulkan.a")
        file(GLOB _driver "${REXGLUE_SWITCH_NVK_SDK}/lib/*.a")   # its parts need each other in a circle
        set(_driver -Wl,--start-group ${_driver} expat zstd z nx -Wl,--end-group)
    endif()
    target_link_directories(rexglue_switch_nvk INTERFACE "${DEVKITPRO}/portlibs/switch/lib" "${DEVKITPRO}/libnx/lib")
    target_link_libraries(rexglue_switch_nvk INTERFACE ${_driver} nx stdc++ m)
"""),
    # The console's clock and overlay tools (sys-clk, SaltyNX) are not needed: no client for them is linked (D-541).
    ("cmake/rexglue_switch.cmake", """        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_elf_stubs.c"
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_crash_hooks.c"
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_perf.cpp"
        # FPS and resolution for the console overlays (SaltyNX) and Reverse-NX reading.
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_saltynx.cpp"
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_sysclk.cpp"
""", """        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_elf_stubs.c"
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_has_none.cpp"
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_crash_hooks.c"
        "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_perf.cpp"
"""),
    ("cmake/rexglue_switch.cmake", "function(rexglue_switch_configure_target target_name)\n", """if(NOT EXISTS "${REXGLUE_SWITCH_NVK_SDK}/lib/libvulkan.a")
    target_sources(rexglue_switch_startup PRIVATE "${CMAKE_CURRENT_LIST_DIR}/../src/ui/switch_no_vulkan.c")
endif()

function(rexglue_switch_configure_target target_name)
"""),
    # Vulkan's own name for the console's window (VK_NN_vi_surface)
    ("include/rex/ui/vulkan/api.h", "#if REX_PLATFORM_GNU_LINUX\n", "#if REX_PLATFORM_SWITCH\n#ifndef VK_USE_PLATFORM_VI_NN\n#define VK_USE_PLATFORM_VI_NN\n#endif\n#endif\n\n#if REX_PLATFORM_GNU_LINUX\n"),
    ("include/rex/ui/vulkan/instance.h", "    // VK_KHR_win32_surface (#10)\n", "    // VK_NN_vi_surface (#63)\n" + VI + "    PFN_vkCreateViSurfaceNN vkCreateViSurfaceNN = nullptr;\n#endif\n    // VK_KHR_win32_surface (#10)\n"),
    ("include/rex/ui/vulkan/instance.h", "#ifdef VK_USE_PLATFORM_WIN32_KHR\n    bool ext_KHR_win32", VI + "    bool ext_NN_vi_surface = false;  // #63\n#endif\n#ifdef VK_USE_PLATFORM_WIN32_KHR\n    bool ext_KHR_win32"),
    ("src/ui/vulkan/vulkan_instance.cpp", "#ifdef VK_USE_PLATFORM_WIN32_KHR\n    // #10.\n",
     VI + "    // #63.\n    requested_extensions.emplace(\"VK_NN_vi_surface\", &vulkan_instance->extensions_.ext_NN_vi_surface);\n#endif\n#ifdef VK_USE_PLATFORM_WIN32_KHR\n    // #10.\n"),
    ("src/ui/vulkan/vulkan_instance.cpp", "#ifdef VK_USE_PLATFORM_WIN32_KHR\n  if (vulkan_instance->extensions_.ext_KHR_win32_surface) {\n",
     VI + "  if (vulkan_instance->extensions_.ext_NN_vi_surface) {\n    XE_UI_VULKAN_FUNCTION(vkCreateViSurfaceNN)\n  }\n#endif\n"
     "#ifdef VK_USE_PLATFORM_WIN32_KHR\n  if (vulkan_instance->extensions_.ext_KHR_win32_surface) {\n"),
    # the driver is a part of the program: nothing to load
    ("src/ui/vulkan/vulkan_instance.cpp", "#else\n  loader_loaded = vulkan_instance->loader_.Load(platform::lib_names::kVulkanLoader);\n",
     "#elif REX_PLATFORM_SWITCH\n  loader_loaded = true;\n#else\n  loader_loaded = vulkan_instance->loader_.Load(platform::lib_names::kVulkanLoader);\n"),
    ("src/ui/vulkan/vulkan_instance.cpp", "#define XE_VULKAN_LOAD_LOADER_FUNCTION(name) \\\n",
     "#if REX_PLATFORM_SWITCH\n#define XE_VULKAN_LOAD_LOADER_FUNCTION(name) functions_loaded &= (ifn.name = &::name) != nullptr;\n#else\n#define XE_VULKAN_LOAD_LOADER_FUNCTION(name) \\\n"),
    ("src/ui/vulkan/vulkan_instance.cpp", "  XE_VULKAN_LOAD_LOADER_FUNCTION(vkGetInstanceProcAddr);\n", "#endif\n  XE_VULKAN_LOAD_LOADER_FUNCTION(vkGetInstanceProcAddr);\n"),
    ("src/ui/vulkan/vulkan_presenter.cpp", "#if REX_PLATFORM_GNU_LINUX\n#include", "#if REX_PLATFORM_SWITCH\n#include <rex/ui/surface_switch.h>\n#endif\n#if REX_PLATFORM_GNU_LINUX\n#include"),
    ("src/ui/vulkan/vulkan_presenter.cpp", "#if REX_PLATFORM_GNU_LINUX\n  if (instance_extensions.ext_KHR_wayland",
     "#if REX_PLATFORM_SWITCH\n  if (instance_extensions.ext_NN_vi_surface) {\n    type_flags |= Surface::kTypeFlag_ViNWindow;\n  }\n#endif\n#if REX_PLATFORM_GNU_LINUX\n  if (instance_extensions.ext_KHR_wayland"),
    ("src/ui/vulkan/vulkan_presenter.cpp", "#if REX_PLATFORM_GNU_LINUX\n      case Surface::kTypeIndex_XcbWindow: {\n", """#if REX_PLATFORM_SWITCH
      case Surface::kTypeIndex_ViNWindow: {
        VkViSurfaceCreateInfoNN surface_create_info = {VK_STRUCTURE_TYPE_VI_SURFACE_CREATE_INFO_NN};
        surface_create_info.window = static_cast<const ViNWindowSurface&>(new_surface).window();
        vulkan_surface_create_result = ifn.vkCreateViSurfaceNN(instance, &surface_create_info, nullptr, &paint_context_.vulkan_surface);
      } break;
#endif
#if REX_PLATFORM_GNU_LINUX
      case Surface::kTypeIndex_XcbWindow: {
"""),
    ("src/ui/vulkan/vulkan_presenter.cpp", "#if REX_PLATFORM_ANDROID\n  // Android uses R8G8B8A8.\n", "#if REX_PLATFORM_ANDROID || REX_PLATFORM_SWITCH\n  // Android and the Switch use R8G8B8A8.\n"),
    # sleeping until any object is signalled: the console's own wait on an address in place of Linux's futex
    ("src/core/threading_posix.cpp", "class AnySignal {\n", """#if REX_PLATFORM_SWITCH
extern "C" uint32_t svcWaitForAddress(void* address, uint32_t type, int64_t value, int64_t timeout);
extern "C" uint32_t svcSignalToAddress(void* address, uint32_t type, int32_t value, int32_t count);
#endif
class AnySignal {
"""),
    ("src/core/threading_posix.cpp", "    count_.fetch_add(1);\n#if REX_PLATFORM_LINUX\n", """    count_.fetch_add(1);
#if REX_PLATFORM_SWITCH
    if (waiters_.load() != 0) {
      svcSignalToAddress(&count_, 0 /* signal */, 0, -1 /* all */);
    }
#elif REX_PLATFORM_LINUX
"""),
    ("src/core/threading_posix.cpp", "  static void Wait(uint32_t seen, std::chrono::nanoseconds longest) {\n#if REX_PLATFORM_LINUX\n",
     """  static void Wait(uint32_t seen, std::chrono::nanoseconds longest) {
#if REX_PLATFORM_SWITCH
    const auto ns = std::min<std::chrono::nanoseconds>(longest, std::chrono::milliseconds(10)).count();
    svcWaitForAddress(&count_, 2 /* wait if equal */, static_cast<int32_t>(seen), std::max<long long>(ns, 1));
#elif REX_PLATFORM_LINUX
"""),
    # the driver's two entry points; the Vulkan headers give no prototypes, and their own loader knows no Switch
    ("src/ui/vulkan/vulkan_instance.cpp", "namespace rex {\nnamespace ui {\nnamespace vulkan {\n", """#if REX_PLATFORM_SWITCH
extern "C" {
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetInstanceProcAddr(VkInstance instance, const char* name);
VKAPI_ATTR void VKAPI_CALL vkDestroyInstance(VkInstance instance, const VkAllocationCallbacks* allocator);
}
#endif

namespace rex {
namespace ui {
namespace vulkan {
"""),
    ("include/rex/ui/vulkan/api.h", "#ifndef VK_USE_PLATFORM_VI_NN\n", "#ifndef VULKAN_HPP_ENABLE_DYNAMIC_LOADER_TOOL\n#define VULKAN_HPP_ENABLE_DYNAMIC_LOADER_TOOL 0\n#endif\n#ifndef VK_USE_PLATFORM_VI_NN\n"),
    # the settings page asks SDL for the pads; the console has no SDL (still to do: feed the page from the console's own pad driver)
    ("include/rex/r3hd_pcset_nav.h", "#include <SDL3/SDL.h>\n", "#ifndef __SWITCH__\n#include <SDL3/SDL.h>\n#endif\n"),
    ("include/rex/r3hd_pcset_nav.h", "    if (focused && !std::getenv(\"R3HD_NONINTRUSIVE\") &&", "#ifndef __SWITCH__\n    if (focused && !std::getenv(\"R3HD_NONINTRUSIVE\") &&"),
    ("include/rex/r3hd_pcset_nav.h", "      SDL_free(ids);\n    }\n", "      SDL_free(ids);\n    }\n#else\n    (void)focused;\n#endif\n"),
    # the merge takes our loop and loses the line that both sides had moved
    ("src/core/threading_posix.cpp", "    AnySignal::Waiter waiter;\n", "    std::vector<std::unique_lock<std::mutex>> locks;\n    locks.reserve(handles.size());\n\n    AnySignal::Waiter waiter;\n"),
    # the console's own pads instead of SDL's; the hidden keyboard test of the PC has no place there
    ("src/input/input_system.cpp", "#include <rex/input/sdl/sdl_input_driver.h>\n", "#if REX_PLATFORM_SWITCH\n#include <rex/input/switch/switch_input_driver.h>\n#else\n#include <rex/input/sdl/sdl_input_driver.h>\n#endif\n"),
    ("src/input/input_system.cpp", "    if (m23_pads && REXCVAR_GET(input_backend) == \"sdl\") {\n", """#if REX_PLATFORM_SWITCH
    if (m23_pads) {
      auto switch_driver = std::make_unique<nx::SwitchInputDriver>(nullptr, 0);
      if (switch_driver->Setup() == X_STATUS_SUCCESS) {
        input->AddDriver(std::move(switch_driver));
      }
    }
#else
    if (m23_pads && REXCVAR_GET(input_backend) == "sdl") {
"""),
    ("src/input/input_system.cpp", "    // MnK driver (keyboard/mouse -> controller emulation)\n", "#endif\n    // MnK driver (keyboard/mouse -> controller emulation)\n"),
    ("src/kernel/xam/xam_input.cpp", "#include <rex/m32_key_test.h>\n", "#ifndef __SWITCH__\n#include <rex/m32_key_test.h>\n#endif\n"),
    ("src/kernel/xam/xam_input.cpp", "    if (m32keys::Enabled()) s = m32keys::Sample(bool(input_state));  // M32 (D-069): through the real driver\n",
     "#ifndef __SWITCH__\n    if (m32keys::Enabled()) s = m32keys::Sample(bool(input_state));  // M32 (D-069): through the real driver\n#endif\n"),
    # button icons: as set, else the game's own; there is one program and no SDL to ask
    ("include/rex/r3hd_button_prompts_sdl.h", "#include <SDL3/SDL.h>\n", "#ifndef __SWITCH__\n#include <SDL3/SDL.h>\n#endif\n"),
    ("include/rex/r3hd_button_prompts_sdl.h", "inline Family SdlFamily(", "#ifndef __SWITCH__\ninline Family SdlFamily("),
    ("include/rex/r3hd_button_prompts_sdl.h", "inline Style LaunchStyle(", "#endif\ninline Style LaunchStyle("),
    ("include/rex/r3hd_button_prompts_sdl.h", "  const bool initialized = SDL_WasInit(SDL_INIT_GAMEPAD) != 0;\n", "#ifdef __SWITCH__\n  const bool initialized = false;\n#else\n  const bool initialized = SDL_WasInit(SDL_INIT_GAMEPAD) != 0;\n"),
    ("include/rex/r3hd_button_prompts_sdl.h", "    SDL_free(ids);\n  }\n", "    SDL_free(ids);\n  }\n#endif\n"),
    # newlib's tm does not name the offset; libnx gives it the console's own time zone, so the two clocks tell it
    ("include/rex/m21_timezone.h", "  z.bias = int32_t(-local.tm_gmtoff / 60);\n", "  local.tm_isdst = 0;\n  z.bias = int32_t((when - timegm(&local)) / 60);\n"),
    ("include/rex/r3hd_button_prompts_sdl.h", "Style RuntimeLaunchStyle();\n", "#ifdef __SWITCH__\ninline Style RuntimeLaunchStyle() { return LaunchStyle(); }\n#else\nStyle RuntimeLaunchStyle();\n#endif\n"),
    ("src/input/switch/switch_input_driver.cpp", "bool DebugOverlayAbierto();", "inline bool DebugOverlayAbierto() { return false; }"),
    # no launcher there: folders next to the program, and settings.txt in the form the Android study app reads
    ("src/ui/windowed_app_main_switch.cpp", "namespace {\n", """namespace {

// One NAME=value (environment) or --option=value a line; # begins a comment. Later lines win over the folders set here.
std::vector<std::string> StartOptions(const char* program) {
  const std::filesystem::path home = rex::filesystem::GetExecutableFolder();
  std::vector<std::string> options = {program ? program : "r3hd", "--game_data_root=" + (home / "content").string(),
                                      "--user_data_root=" + (home / "user").string(), "--cache_root=" + (home / "cache").string(),
                                      "--log_file=" + (home / "r3hd.log").string(), "--gpu_plugin=xenos", "--license_mask=1"};
  setenv("R3HD_PLAY", "1", 1);  // as tools/play.ps1: no test pictures, no line for every movement of a stick
  setenv("R3HD_SETTINGS_MENU", "off", 1);  // the page "PC Settings" has window modes and cannot save here
  std::string all;
  const auto take = [&](const char* name) {
    std::ifstream file(home / name);
    for (std::string line; std::getline(file, line);) {
      while (!line.empty() && (line.back() == 13 || line.back() == 32)) line.pop_back();
      all += line + char(10);
      const size_t eq = line.find('=');
      if (line.rfind("--", 0) == 0) options.push_back(line);
      else if (eq == std::string::npos || eq == 0 || line[0] == '#') continue;
      else if (eq + 1 == line.size()) unsetenv(line.substr(0, eq).c_str());
      else setenv(line.substr(0, eq).c_str(), line.c_str() + eq + 1, 1);
    }
  };
  take("settings.txt");
  // two starts in a row without a picture: this one uses settings_basic.txt, too (start_guard.h)
  std::string report(1 << 20, char(0)), before;
  std::ifstream last(home / "R3HD_REPORT_previous.txt", std::ios::binary);
  last.read(report.data(), std::streamsize(report.size()));
  report.resize(size_t(last.gcount()));
  std::getline(std::ifstream(home / "start_guard.txt"), before);
  const R3hdStartGuard guard(before, report, std::to_string(std::hash<std::string>{}(all)), int64_t(std::time(nullptr)));
  std::ofstream(home / "start_guard.txt") << guard.next << char(10);
  if (guard.basic) take("settings_basic.txt");
  std::fprintf(stderr, "R3HD start guard: %s basic=%d%c", guard.next.c_str(), guard.basic ? 1 : 0, 10);
  char when[32] = "";
  const std::time_t t = std::time(nullptr);
  std::strftime(when, sizeof when, "%Y%m%d-%H%M%S", std::localtime(&t));
  std::fprintf(stderr, "R3HD saves: %s%c", r3hd_saves::Keep(home, when).c_str(), 10);
  return options;
}
"""),
    ("src/ui/windowed_app_main_switch.cpp", "#include <cstdio>\n", "#include <cstdio>\n#include <cstdlib>\n#include <ctime>\n#include <filesystem>\n#include <fstream>\n#include <string>\n#include <vector>\n\n#include <rex/filesystem.h>\n#include <rex/r3hd_start_guard.h>\n#include <rex/r3hd_save_history.h>\n#include <rex/ui/r3hd_saltynx_telemetry.h>\n"),
    ("src/ui/windowed_app_main_switch.cpp", "  auto remaining = rex::cvar::Init(argc, argv);\n", """  std::vector<std::string> options = StartOptions(argc > 0 ? argv[0] : nullptr);
  r3hd_saltynx::Instance().EnsureInitialized();  // G6-P326: connect & close SaltySD port before vi/nv/Vulkan open sessions (avoids 0x10801)
  std::vector<char*> words;
  for (std::string& option : options) words.push_back(option.data());
  for (int i = 1; i < argc; ++i) words.push_back(argv[i]);
  auto remaining = rex::cvar::Init(int(words.size()), words.data());
"""),
    # G6-P318 (D-548): buttons by their place on the pad; vibration only when it is wanted, weak, and with an end of its own (app/vibration.h)
    (PAD, "#include <rex/ui/virtual_key.h>\n", "#include <rex/ui/virtual_key.h>\n#include <rex/r3hd_vibration.h>\n#include <atomic>\n#include <chrono>\n#include <cstdlib>\n#include <thread>\n"),
    (PAD, "      REXCVAR_GET(input_xbox_layout) ? kFrontalesPorPosicion : kFrontalesPorLetra;\n", "      ByPlace() || REXCVAR_GET(input_xbox_layout) ? kFrontalesPorPosicion : kFrontalesPorLetra;\n"),
    (PAD, "struct SwitchInputDriver::Slot {\n", """namespace {
bool ByPlace() {  // the lower button does what an Xbox pad's lower button does; R3HD_BUTTONS=letter: A does what A does
  static const bool on = [] { const char* value = std::getenv("R3HD_BUTTONS"); return !value || std::strcmp(value, "letter") != 0; }();
  return on;
}
bool Rumbles() {
  static const bool on = r3hd_vibration::Wanted(std::getenv("R3HD_VIBRATION"));
  return on;
}
uint64_t NowMs() {
  return uint64_t(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count());
}
std::atomic<SwitchInputDriver*> g_driver{nullptr};
std::atomic<bool> g_left{false};  // HOME, sleep or the end: silence until the program is back
}  // namespace

// From the applet's messages (windowed_app_context_switch.cpp), which come before the program is put to sleep.
void R3hdSilencePads(bool left) {
  g_left = left;
  if (SwitchInputDriver* driver = left ? g_driver.load() : nullptr) driver->R3hdSilence();
}

struct SwitchInputDriver::Slot {
  r3hd_vibration::Watch watch;
"""),
    (PAD, """SwitchInputDriver::~SwitchInputDriver() {
  if (!initialized_) {
    return;
  }
""", """void SwitchInputDriver::R3hdSilence() {
  std::lock_guard<std::mutex> lock(mutex_);
  for (auto& slot : slots_) if (slot) Silence(*slot);
}

void SwitchInputDriver::Silence(Slot& slot) {
  slot.watch.Stop();
  if (!slot.vibration_count || (slot.vibration_sent && !slot.vibration_left && !slot.vibration_right)) return;
  std::array<HidVibrationValue, 2> stop{};
  for (auto& value : stop) value.freq_low = 160.0f, value.freq_high = 320.0f;
  slot.vibration_sent = R_SUCCEEDED(hidSendVibrationValues(slot.vibration_handles.data(), stop.data(), slot.vibration_count));
  slot.vibration_left = slot.vibration_right = 0;
}

SwitchInputDriver::~SwitchInputDriver() {
  g_driver = nullptr;
  ending_ = true;
  if (watcher_.joinable()) watcher_.join();
  if (!initialized_) {
    return;
  }
"""),
    (PAD, "  hidPermitVibration(true);\n  initialized_ = true;\n", """  hidPermitVibration(Rumbles());
  REXLOG_INFO("R3HD pads: buttons by {}, vibration {}", ByPlace() ? "place" : "letter", Rumbles() ? "weak" : "off");
  initialized_ = true;
  g_driver = this;
  if (Rumbles()) {
    watcher_ = std::thread([this] {
      while (!ending_) {
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        std::lock_guard<std::mutex> lock(mutex_);
        for (auto& slot : slots_) if (slot && slot->watch.Due(NowMs())) Silence(*slot);
      }
    });
  }
"""),
    (PAD, "    slot.connected = connected;\n", "    slot.connected = connected;\n    if (!connected) Silence(slot);  // the pad is gone, or the console went from hand to dock\n"),
    (PAD, "  HidNpadIdType npad_id = slot->npad_id;\n  uint32_t style = 0;\n", "  if (!Rumbles()) return X_ERROR_SUCCESS;\n\n  HidNpadIdType npad_id = slot->npad_id;\n  uint32_t style = 0;\n"),
    (PAD, "      slot->vibration_style != style) {\n", "      slot->vibration_style != style) {\n    Silence(*slot);\n"),
    (PAD, """  const uint16_t izquierdo = uint16_t(vibration->left_motor_speed);
  const uint16_t derecho = uint16_t(vibration->right_motor_speed);
""", """  uint16_t izquierdo = uint16_t(vibration->left_motor_speed);
  uint16_t derecho = uint16_t(vibration->right_motor_speed);
  if (g_left || !slot->watch.Ask(izquierdo || derecho, NowMs())) izquierdo = derecho = 0;
"""),
    (PAD, """  HidVibrationValue value{};
  value.amp_low = float(uint16_t(vibration->left_motor_speed)) / 65535.0f;
  value.freq_low = 160.0f;
  value.amp_high = float(uint16_t(vibration->right_motor_speed)) / 65535.0f;
  value.freq_high = 320.0f;
  std::array<HidVibrationValue, 2> values = {value, value};
""", """  const auto sides = r3hd_vibration::From(izquierdo, derecho);
  const auto of = [](const r3hd_vibration::Amplitude& a) { return HidVibrationValue{a.low, 160.0f, a.high, 320.0f}; };
  std::array<HidVibrationValue, 2> values = {of(slot->vibration_count == 2 ? sides.left : sides.both), of(sides.right)};
"""),
    ("include/rex/input/switch/switch_input_driver.h", " private:\n", " public:\n  void R3hdSilence();\n\n private:\n  std::thread watcher_;\n  std::atomic<bool> ending_{false};\n"),
    ("include/rex/input/switch/switch_input_driver.h", "  void Poll(size_t index);\n", "  void Poll(size_t index);\n  void Silence(Slot& slot);\n"),
    ("include/rex/input/switch/switch_input_driver.h", "namespace rex::input::nx {\n", "#include <thread>\nnamespace rex::input::nx {\nvoid R3hdSilencePads(bool left);\n"),
    ("src/ui/windowed_app_context_switch.cpp", "namespace rex::ui {\n", "namespace rex::input::nx { void R3hdSilencePads(bool left); }\n\nnamespace rex::ui {\n"),
    ("src/ui/windowed_app_context_switch.cpp", "    case AppletHookType_OnFocusState:\n", "    case AppletHookType_OnFocusState:\n      rex::input::nx::R3hdSilencePads(appletGetFocusState() != AppletFocusState_InFocus);\n"),
    ("src/ui/windowed_app_context_switch.cpp", "    case AppletHookType_OnResume:\n", "    case AppletHookType_OnResume:\n      rex::input::nx::R3hdSilencePads(appletGetFocusState() != AppletFocusState_InFocus);\n"),
    ("src/ui/windowed_app_context_switch.cpp", "    case AppletHookType_OnExitRequest:\n", "    case AppletHookType_OnExitRequest:\n      rex::input::nx::R3hdSilencePads(true);\n"),
    # and the title's pictures show those buttons' names (app/button_pictures.h), unless the letters decide: then the title's own letters are right
    ("include/rex/r3hd_button_prompts.h", "  m33mods::State& s = state();\n", """  if (const char* buttons = std::getenv("R3HD_BUTTONS"); !buttons || std::strcmp(buttons, "letter")) {
    static const auto pictures = [log] {
      std::ifstream file(rex::filesystem::GetExecutableFolder() / "button_pictures.bin", std::ios::binary);
      auto all = r3hd_buttons::Parse({std::istreambuf_iterator<char>(file), {}});
      if (log) log(("R3HD prompts style=console blocks=" + std::to_string(all.size())).c_str());
      return all;
    }();
    static std::atomic<int> said{0};
    const auto n = r3hd_buttons::After(pictures, offset, buffer, length);
    if (n.laid + n.other + n.split && log && said++ < 40)
      log(("R3HD prompts blocks laid=" + std::to_string(n.laid) + " other=" + std::to_string(n.other) + " split=" + std::to_string(n.split)).c_str());
    return n.laid;
  }
  m33mods::State& s = state();
"""),
    ("include/rex/r3hd_button_prompts.h", "#include <rex/r3hd_live.h>\n", "#include <rex/r3hd_live.h>\n#include <rex/r3hd_button_pictures.h>\n#include <rex/filesystem.h>\n#include <atomic>\n#include <fstream>\n#include <iterator>\n"),
    # our overlays stay ours: none at the start, no stored place
    ("src/ui/rex_app.cpp", """#if REX_PLATFORM_SWITCH
      // The position set with L+R and the right stick, stored next to the configuration file.
      debug_overlay_->SetPositionFile(config_path_.parent_path() / "overlay_depuracion.txt");
#endif
""", ""),
    # one report file for everything (app/report_file.c), and a first check with words on the screen (app/first_check.c)
    ("src/ui/switch_crash_hooks.c", "static void RexSwitchExitHook(void) {", "void R3hdReportOpen(const char* folder);\n\nstatic void RexSwitchExitHook(void) {"),
    ("src/ui/switch_crash_hooks.c", """    RexSwitchInitLogDir();
    char ruta[FS_MAX_PATH];
    snprintf(ruta, sizeof(ruta), "%srex_stderr.log", g_rex_log_dir);
    if (freopen(ruta, "w", stderr)) {
        setvbuf(stderr, NULL, _IONBF, 0);
    }
""", """    /* a loader that names no program: the folder of the instructions, if the program is there */
    static char* named[] = {"sdmc:/switch/r3hd/r3hd.nro", NULL};
    struct stat st;
    if ((__system_argc < 1 || !__system_argv || !__system_argv[0]) && stat(named[0], &st) == 0) {
        __system_argc = 1;
        __system_argv = named;
    }
    RexSwitchInitLogDir();
    const char* program = __system_argc > 0 && __system_argv && __system_argv[0] ? __system_argv[0] : "sdmc:/switch/";
    const char* bar = strrchr(program, '/');
    char home[FS_MAX_PATH];
    snprintf(home, sizeof(home), "%s%.*s", strchr(program, ':') ? "" : "sdmc:", bar ? (int)(bar - program + 1) : 0, program);
    R3hdReportOpen(home);
"""),
    # The homebrew loader hands over nearly all memory and this value is ignored. Started without it, take the same: 0 is "all that is there".
    ("src/ui/runtime_switch.cpp", "size_t __nx_heap_size = 1024ull * 1024 * 1024;  /* see below */\n", "size_t __nx_heap_size = 0;\n"),
    # That project's own renderer looks for changed memory by hashing it, so its lowest layer turns "read only" into "read and write".
    # Ours is told of a change by the fault of a watched page, as on every other platform. Only physical memory is ever watched
    # (ToHostPageAccess in xmemory.cpp leaves the title's own read-only data writable), so the other reads stay free.
    # Watched physical memory stays readable (see WatchedView).
    ("src/core/guest_memory_switch.cpp", """    void*  shadow;      /* the codeAlias: always RW, a back door */
""",
     """    void*  shadow;      /* the codeAlias: always RW, a back door */
    /* Rayman 3: the place in the window that is the codeAlias itself; the back door is then a second mapping of it */
    uint8_t* window = nullptr;
    uint8_t* Source() const { return window ? window : static_cast<uint8_t*>(shadow); }
"""),
    ("src/core/guest_memory_switch.cpp", """    size_t   committed = 0;
    size_t   mapped = 0;
""",
     """    bool     window_refused = false;  /* Rayman 3: this system does not allow it, all as before */
    size_t   committed = 0;
    size_t   mapped = 0;
"""),
    ("src/core/guest_memory_switch.cpp", """/* Is there committed backing behind this window address? */
""",
     """/*
 * Rayman 3: the view through which the title and the runtime read physical memory (0xE0000000).
 *
 * The system takes a permission only on code memory, never on the mirrors, so a watched page of a mirror is unmapped and each read of it
 * is a fault. The title reads its watched vertices and textures all the time: 16 million such reads in the first minutes. So the codeAlias
 * itself lies in this view. There a watched page is read-only: reads are free, only a write faults.
 */
const View* WatchedView(State& s) {
    if (s.window_refused) return nullptr;
    for (const View& v : s.views)
        if (static_cast<size_t>(v.base - s.base) == 0xE0000000u) return &v;
    return nullptr;
}

u32 PermissionOf(RexGmAccess a) { return a == REX_GM_WRITE ? Perm_Rw : a == REX_GM_READ ? Perm_R : Perm_None; }

/*
 * How much of [src, src + len) the system takes in one call. It maps, unmaps and changes only a range of one permission throughout
 * (KPageTableBase::CheckMemoryState), and the watched pages of that view are read-only among writable ones.
 */
size_t SamePermission(State& s, const uint8_t* src, size_t len) {
    if (src < s.base || src >= s.base + s.size) return len;
    const size_t at = static_cast<size_t>(src - s.base);
    auto it = s.protection.lower_bound(at);
    if (it == s.protection.end() || it->first >= at + len) return len;
    if (it->first != at) return it->first - at;
    const RexGmAccess first = it->second;
    size_t n = kPageSize;
    for (++it; n < len && it != s.protection.end() && it->first == at + n && it->second == first; ++it) n += kPageSize;
    return n;
}

/* Is there committed backing behind this window address? */
"""),
    ("src/core/guest_memory_switch.cpp", """        const size_t stop = (it != s.protection.end() && it->first < end) ? it->first : end;
        if (R_SUCCEEDED(svcUnmapProcessMemory(""",
     """        size_t stop = (it != s.protection.end() && it->first < end) ? it->first : end;
        stop = cur + SamePermission(s, src + (cur - win_off), stop - cur);
        if (R_SUCCEEDED(svcUnmapProcessMemory("""),
    ("src/core/guest_memory_switch.cpp", """        const size_t stop = (it != s.protection.end() && it->first < end) ? it->first : end;
        const Result rc = svcMapProcessMemory(""",
     """        size_t stop = (it != s.protection.end() && it->first < end) ? it->first : end;
        stop = cur + SamePermission(s, src + (cur - win_off), stop - cur);
        const Result rc = svcMapProcessMemory("""),
    ("src/core/guest_memory_switch.cpp", """    uint8_t* src = static_cast<uint8_t*>(c.shadow) + (lo - c.offset);
    if (!MapWindowRange(""",
     """    uint8_t* src = c.Source() + (lo - c.offset);
    if (!MapWindowRange("""),
    ("src/core/guest_memory_switch.cpp", """        const View& v = s.views[i];
        size_t lo, hi;
        if (!Intersect(c.offset, c.length, v.offset, v.length, &lo, &hi)) continue;
""",
     """        const View& v = s.views[i];
        size_t lo, hi;
        if (c.window && c.window == v.base + (c.offset - v.offset)) { s.mapped -= c.length; s.view_mapped.erase(it); continue; }  /* goes with the chunk */
        if (!Intersect(c.offset, c.length, v.offset, v.length, &lo, &hi)) continue;
"""),
    ("src/core/guest_memory_switch.cpp", """        uint8_t* src = static_cast<uint8_t*>(c.shadow) + (lo - c.offset);
        UnmapWindowRange(""",
     """        uint8_t* src = c.Source() + (lo - c.offset);
        UnmapWindowRange("""),
    ("src/core/guest_memory_switch.cpp", """void ReleaseChunk(const Chunk& c) {
    svcUnmapProcessCodeMemory(Proc(), reinterpret_cast<u64>(c.shadow),
""",
     """void ReleaseChunk(const Chunk& c) {
    if (c.window) {
        State& s = S();
        for (size_t p = 0, n; p < c.length; p += n) {
            n = SamePermission(s, c.window + p, c.length - p);
            svcSetMemoryPermission(c.window + p, n, Perm_Rw);
        }
        svcUnmapProcessMemory(c.shadow, Proc(), reinterpret_cast<u64>(c.window), c.length);
    }
    svcUnmapProcessCodeMemory(Proc(), reinterpret_cast<u64>(c.Source()),
"""),
    ("src/core/guest_memory_switch.cpp", """        const size_t tam = hueco_fin - cur;
""",
     """        const View* watched = WatchedView(s);
        if (watched) {  /* a chunk lies in that view as a whole or not at all */
            const size_t first = watched->offset, past = watched->offset + watched->length;
            if (cur < first && hueco_fin > first) hueco_fin = first;
            if (cur < past && hueco_fin > past) hueco_fin = past;
            if (cur < first || cur >= past) watched = nullptr;
        }
        uint8_t* const window = watched ? watched->base + (cur - watched->offset) : nullptr;

        const size_t tam = hueco_fin - cur;
"""),
    ("src/core/guest_memory_switch.cpp", """        void* shadow = virtmemFindCodeMemory(tam, align);
""",
     """        void* shadow = window ? window : virtmemFindCodeMemory(tam, align);
"""),
    ("src/core/guest_memory_switch.cpp", """        if (R_FAILED(rc)) {
            free(backing);
            s.last_result = rc;
            return false;
        }
""",
     """        if (R_FAILED(rc)) {
            free(backing);
            s.last_result = rc;
            if (window) { s.window_refused = true; continue; }
            return false;
        }
"""),
    ("src/core/guest_memory_switch.cpp", """        const Chunk c{cur, tam, backing, shadow};
        s.chunks[cur] = c;
""",
     """        if (window) {
            virtmemLock();
            void* door = virtmemFindAslr(tam, align);
            rc = door ? svcMapProcessMemory(door, Proc(), reinterpret_cast<u64>(window), tam) : REX_GM_ERR_NOCODEVA;
            virtmemUnlock();
            if (R_FAILED(rc)) {
                svcUnmapProcessCodeMemory(Proc(), reinterpret_cast<u64>(window), reinterpret_cast<u64>(backing), tam);
                free(backing);
                s.last_result = rc;
                s.window_refused = true;
                continue;
            }
            shadow = door;
        }
        const Chunk c{cur, tam, backing, shadow, window};
        s.chunks[cur] = c;
        if (window) {
            const size_t at = static_cast<size_t>(window - s.base);
            for (auto it = s.protection.lower_bound(at); it != s.protection.end() && it->first < at + tam; ++it)
                svcSetMemoryPermission(s.base + it->first, kPageSize, PermissionOf(it->second));
            s.view_mapped.insert({static_cast<size_t>(watched - s.views.data()), cur});
            s.mapped += tam;
        }
"""),
    ("src/core/guest_memory_switch.cpp", """    if (!c) return false;                                       /* sin confirmar */
""",
     """    if (!c) return false;                                       /* sin confirmar */
    if (c->window && c->window + (off - c->offset) == reinterpret_cast<uint8_t*>(window_address)) return true;  /* there since it was committed */
"""),
    ("src/core/guest_memory_switch.cpp", """    for (size_t p = begin; p < end; p += kPageSize) {
        const bool estaba =""",
     """    for (size_t p = begin; p < end;) {  /* the watched view: a permission, one call for each part */
        const View* v = ViewFor(s, wbase + p);
        const size_t off = v ? v->offset + (p - static_cast<size_t>(v->base - s.base)) : 0;
        Chunk* c = v ? ChunkAt(s, off) : nullptr;
        size_t past = p + kPageSize;
        if (c && c->window && c->window + (off - c->offset) == s.base + p) {
            past = p + (c->offset + c->length - off);
            if (past > end) past = end;
            past = p + SamePermission(s, s.base + p, past - p);
            const Result rc = svcSetMemoryPermission(s.base + p, past - p, PermissionOf(access));
            if (R_FAILED(rc)) {
                s.last_result = rc;
                return false;
            }
        }
        p = past;
    }

    for (size_t p = begin; p < end; p += kPageSize) {
        const bool estaba ="""),
    ("src/core/guest_memory_switch.cpp", """                const bool en_vista = c != nullptr && ViewIndexFor(""",
     """                const bool en_vista = c != nullptr && !(c->window && c->window + (off_mapeo - c->offset) == s.base + p) && ViewIndexFor("""),
    ("src/core/guest_memory_switch.cpp", """                        static_cast<uint8_t*>(c->shadow) + (off_mapeo - c->offset));
                    /*
""",
     """                        c->Source() + (off_mapeo - c->offset));
                    /*
"""),
    # for the report: 1 the main view is code memory (reads of watched pages are free), 0 the system refused it, -1 nothing there yet
    ("src/core/guest_memory_switch.cpp", """    return static_cast<uint8_t*>(c->shadow) + (off_mapeo - c->offset);
}

}  // extern "C"
""", """    return static_cast<uint8_t*>(c->shadow) + (off_mapeo - c->offset);
}

int R3hdWatchedView(void) {
    State& s = S();
    std::lock_guard<std::mutex> lock(s.mutex);
    if (s.window_refused) return 0;
    for (const auto& c : s.chunks)
        if (c.second.window) return 1;
    return -1;
}

}  // extern "C"
"""),
    # E-841, the first run on a console: 0xCE01, the kernel had no page table left. It has one pool of them for ALL processes (about 3,500 pages of
    # 4 KB, kern_kernel.cpp of Atmosphere), and every mapping at a random address takes one or two. So no address is random any more: the back doors
    # and the aliases outside the watched view lie in two reserved ranges, each at the place of the memory it shows.
    ("src/core/guest_memory_switch.cpp", """    bool     window_refused = false;  /* Rayman 3: this system does not allow it, all as before */
""", """    bool     window_refused = false;  /* Rayman 3: this system does not allow it, all as before */
    uint8_t* doors = nullptr;         /* Rayman 3: kPhysical bytes, by offset in physical memory */
    uint8_t* aliases = nullptr;       /* Rayman 3: kOffsets bytes, by offset */
    VirtmemReservation* doors_kept = nullptr;
    VirtmemReservation* aliases_kept = nullptr;
"""),
    ("src/core/guest_memory_switch.cpp", """Handle Proc() { return envGetOwnProcessHandle(); }
""", """Handle Proc() { return envGetOwnProcessHandle(); }

constexpr size_t kPhysicalAt = 0x100000000ull, kPhysical = 0x20000000ull, kOffsets = kPhysicalAt + kPhysical;
constexpr size_t kPiece = 0x10000;                     /* physical memory is committed in pieces of 64 KB: fewer blocks for the kernel to keep */
constexpr uint32_t kOutOfResource = 0xCE01;            /* kernel, 103 */

std::atomic<unsigned> g_no_table{0};                   /* how often the kernel had no page table or block left */

}  /* namespace */

/*
 * A reserve of page tables: one page of memory at 32 places, each of which needs a table of its own. It is given back when the kernel has none left, because
 * then even the report and the request to be closed are refused (seen in the emulator, E-842).
 */
constexpr size_t kReserve = 32;
static struct { uint8_t* at; void* backing; VirtmemReservation* kept; size_t held; } g_reserve;

static void ReserveTables() {
    virtmemLock();
    g_reserve.at = static_cast<uint8_t*>(virtmemFindCodeMemory(kReserve * kBlockSize, kBlockSize));
    if (g_reserve.at) g_reserve.kept = virtmemAddReservation(g_reserve.at, kReserve * kBlockSize);
    virtmemUnlock();
    if (!g_reserve.kept || !(g_reserve.backing = memalign(kPageSize, kPageSize))) return;
    const u64 first = reinterpret_cast<u64>(g_reserve.at);
    if (R_FAILED(svcMapProcessCodeMemory(Proc(), first, reinterpret_cast<u64>(g_reserve.backing), kPageSize))) return;
    g_reserve.held = 1;
    if (R_FAILED(svcSetProcessMemoryPermission(Proc(), first, kPageSize, Perm_Rw))) return;
    while (g_reserve.held < kReserve && R_SUCCEEDED(svcMapProcessMemory(g_reserve.at + g_reserve.held * kBlockSize, Proc(), first, kPageSize))) ++g_reserve.held;
}

/* no lock: one thread ends the program, and the others wait */
extern "C" void R3hdGiveReserve(void) {
    const u64 first = reinterpret_cast<u64>(g_reserve.at);
    while (g_reserve.held > 1) svcUnmapProcessMemory(g_reserve.at + --g_reserve.held * kBlockSize, Proc(), first, kPageSize);
    if (g_reserve.held) svcUnmapProcessCodeMemory(Proc(), first, reinterpret_cast<u64>(g_reserve.backing), kPageSize);
    g_reserve.held = 0;
}
namespace {

uint32_t Failed(State& s, Result rc) {
    if (rc == kOutOfResource) ++g_no_table;
    return s.last_result = rc;
}
"""),
    ("src/core/guest_memory_switch.cpp", """    s.size = size;
    g_size_rapido.store(size, std::memory_order_release);
""", """    s.size = size;
    virtmemLock();
    s.doors = static_cast<uint8_t*>(virtmemFindAslr(kPhysical, kBlockSize));
    if (s.doors) s.doors_kept = virtmemAddReservation(s.doors, kPhysical);
    if (!s.doors_kept) s.doors = nullptr;
    s.aliases = static_cast<uint8_t*>(virtmemFindCodeMemory(kOffsets, kBlockSize));
    if (s.aliases) s.aliases_kept = virtmemAddReservation(s.aliases, kOffsets);
    if (!s.aliases_kept) s.aliases = nullptr;
    virtmemUnlock();
    ReserveTables();
    g_size_rapido.store(size, std::memory_order_release);
"""),
    ("src/core/guest_memory_switch.cpp", """        s.reservation = nullptr;
    }
    s.base = nullptr;
""", """        s.reservation = nullptr;
    }
    virtmemLock();
    if (s.doors_kept) virtmemRemoveReservation(s.doors_kept);
    if (s.aliases_kept) virtmemRemoveReservation(s.aliases_kept);
    virtmemUnlock();
    s.doors_kept = s.aliases_kept = nullptr;
    R3hdGiveReserve();
    virtmemLock();
    if (g_reserve.kept) virtmemRemoveReservation(g_reserve.kept);
    virtmemUnlock();
    g_reserve.kept = nullptr;
    s.doors = s.aliases = nullptr;
    s.base = nullptr;
"""),
    ("src/core/guest_memory_switch.cpp", """    const size_t begin = AlignDown(offset, kPageSize);
    const size_t end   = AlignUp(offset + length, kPageSize);

    size_t cur = begin;
""", """    const bool physical = offset >= kPhysicalAt && offset + length <= kOffsets;
    const size_t begin = AlignDown(offset, physical ? kPiece : kPageSize);
    const size_t end   = AlignUp(offset + length, physical ? kPiece : kPageSize);

    size_t cur = begin;
"""),
    ("src/core/guest_memory_switch.cpp", "        void* shadow = window ? window : virtmemFindCodeMemory(tam, align);\n",
     "        void* shadow = window ? window : s.aliases && cur + tam <= kOffsets ? s.aliases + cur : virtmemFindCodeMemory(tam, align);\n"),
    ("src/core/guest_memory_switch.cpp", """            s.last_result = rc;
            if (window) { s.window_refused = true; continue; }
            return false;
""", """            if (Failed(s, rc) == kOutOfResource) return false;
            if (window) { s.window_refused = true; continue; }
            return false;
"""),
    ("src/core/guest_memory_switch.cpp", """            void* door = virtmemFindAslr(tam, align);
""", """            void* door = s.doors ? s.doors + (cur - kPhysicalAt) : virtmemFindAslr(tam, align);
"""),
    ("src/core/guest_memory_switch.cpp", """                free(backing);
                s.last_result = rc;
                s.window_refused = true;
""", """                free(backing);
                if (Failed(s, rc) == kOutOfResource) return false;
                s.window_refused = true;
"""),
    ("src/core/guest_memory_switch.cpp", """        if (R_FAILED(rc)) {
            s.last_result = rc;
            /*
             * The unmap""", """        if (R_FAILED(rc)) {
            Failed(s, rc);
            /*
             * The unmap"""),
    ("src/core/guest_memory_switch.cpp", """        s.last_result = rc;
        return false;
    }
    s.mapped += len;
""", """        Failed(s, rc);
        return false;
    }
    s.mapped += len;
"""),
    ("src/core/guest_memory_switch.cpp", """                            s.last_result = rc;
                            return false;
""", """                            Failed(s, rc);
                            return false;
"""),
    # A page that cannot be mapped faults again and again. The thread that met it goes on in the function that says so and ends the program.
    ("src/core/exception_handler_switch.cpp", "  // --- 1. read from a watched page: emulated through the shadow -------------\n", """  if (data_abort && in_window && R3hdNoKernelRoom && R3hdGuestOutOfRoom && R3hdGuestOutOfRoom()) {
    ctx->pc.x = reinterpret_cast<u64>(R3hdNoKernelRoom);
    RexResumeFromException(ctx);
  }
  // --- 1. read from a watched page: emulated through the shadow -------------
"""),
    ("src/core/exception_handler_switch.cpp", "extern \"C\" void RexSwitchPerfCount(unsigned id);\n",
     "extern \"C\" void RexSwitchPerfCount(unsigned id);\nextern \"C\" __attribute__((weak)) void R3hdNoKernelRoom(void);\nextern \"C\" __attribute__((weak)) bool R3hdGuestOutOfRoom(void);\n"),
    ("src/system/xam/content_manager.cpp", """    auto file = rex::filesystem::OpenFile(thumb_path, "rb");
""", """    auto file = rex::filesystem::OpenFile(thumb_path, "rb");
    if (!file) return X_ERROR_FILE_NOT_FOUND;
"""),
    ("src/system/xam/content_manager.cpp", """    auto file = rex::filesystem::OpenFile(thumb_path, "wb");
""", """    auto file = rex::filesystem::OpenFile(thumb_path, "wb");
    if (!file) return X_ERROR_ACCESS_DENIED;
"""),
    # A piece is larger than what was asked for, so it often stays when a part of it is given back. That part must be empty when it is taken again.
    ("src/core/guest_memory_switch.cpp", """            it = s.chunks.erase(it);
        } else {
            ++it;
""", """            it = s.chunks.erase(it);
        } else {
            size_t lo, hi;
            if (Intersect(c.offset, c.length, begin, end - begin, &lo, &hi)) memset(static_cast<uint8_t*>(c.shadow) + (lo - c.offset), 0, hi - lo);
            ++it;
"""),
    ("src/core/guest_memory_switch.cpp", """int R3hdWatchedView(void) {
""", """/* for the report: pieces, watched pages, and how often the kernel had no room; -1 the addresses could not be reserved */
int R3hdGuestPieces(unsigned* pieces, unsigned* watched) {
    State& s = S();
    std::lock_guard<std::mutex> lock(s.mutex);
    *pieces = unsigned(s.chunks.size());
    *watched = unsigned(s.protection.size());
    return s.base && !(s.doors && s.aliases) ? -1 : int(g_no_table.load());
}

/* asked by the fault handler, without the lock */
extern "C" bool R3hdGuestOutOfRoom(void) { return g_no_table.load(std::memory_order_relaxed) != 0; }

int R3hdWatchedView(void) {
"""),
    # Going on without the memory ends in a crash, and the console's own programs share the empty pool: they fail next. So: say it, and end in order.
    ("src/core/memory_switch.cpp", """                 RexGmCommittedBytes() >> 20, RexGmMappedBytes() >> 20);
    return nullptr;
""", """                 RexGmCommittedBytes() >> 20, RexGmMappedBytes() >> 20);
    EndWithoutRoom();
    return nullptr;
"""),
    ("src/core/memory_switch.cpp", "#include <malloc.h>\n", "#include <malloc.h>\n\nextern \"C\" __attribute__((weak)) void R3hdNoKernelRoom(void);\n"
     "extern \"C\" __attribute__((weak)) bool R3hdGuestOutOfRoom(void);\n\n"
     "// No caller may go on with memory it did not get or with a protection that was not set.\n"
     "static void EndWithoutRoom() {\n  if (R3hdNoKernelRoom && R3hdGuestOutOfRoom && R3hdGuestOutOfRoom()) R3hdNoKernelRoom();\n}\n"),
    ("src/core/memory_switch.cpp", """                 reinterpret_cast<uintptr_t>(base_address), RexGmLastResult());
    return nullptr;
  }
  return base_address;
""", """                 reinterpret_cast<uintptr_t>(base_address), RexGmLastResult());
    EndWithoutRoom();
    return nullptr;
  }
  return base_address;
"""),
    ("src/core/memory_switch.cpp", """      return RexGmProtect(static_cast<uint8_t*>(base_address), length, REX_GM_NONE, nullptr);
""", """      if (RexGmProtect(static_cast<uint8_t*>(base_address), length, REX_GM_NONE, nullptr)) return true;
      EndWithoutRoom();
      return false;
"""),
    ("src/core/memory_switch.cpp", """                 reinterpret_cast<uintptr_t>(base_address), length);
  }
  return ok;
""", """                 reinterpret_cast<uintptr_t>(base_address), length);
    EndWithoutRoom();
  }
  return ok;
"""),
    # Files never go straight from the card into the game's memory. While the system fills a buffer, its whole pages are out of reach of every
    # other thread, and no permission in them can be changed (KPageTableBase::SetupForIpcClient). The copy is made outside the lock: it may
    # touch a watched page, whose handler takes locks of its own.
    ("src/core/switch_libc_supplement.c", "#include <pwd.h>\n", "#include <pwd.h>\n#include <stdlib.h>\n#include <string.h>\n"),
    ("src/core/switch_libc_supplement.c", "ssize_t pread(int fd, void* buf, size_t nbytes, off_t offset) {\n",
     "static ssize_t R3hdReadAt(int fd, void* buf, size_t nbytes, off_t offset) {\n"),
    ("src/core/switch_libc_supplement.c", "ssize_t pwrite(int fd, const void* buf, size_t nbytes, off_t offset) {\n",
     "static ssize_t R3hdWriteAt(int fd, const void* buf, size_t nbytes, off_t offset) {\n"),
    ("src/core/switch_libc_supplement.c", """/*
 * --- users ---""", """#define R3HD_PIECE ((size_t)256 << 10)

ssize_t pread(int fd, void* buf, size_t nbytes, off_t offset) {
    char* own = nbytes ? malloc(nbytes < R3HD_PIECE ? nbytes : R3HD_PIECE) : NULL;
    if (!own) return R3hdReadAt(fd, buf, nbytes, offset);
    size_t done = 0;
    ssize_t r = 0;
    while (done < nbytes) {
        const size_t want = nbytes - done < R3HD_PIECE ? nbytes - done : R3HD_PIECE;
        r = R3hdReadAt(fd, own, want, offset + (off_t)done);
        if (r <= 0) break;
        memcpy((char*)buf + done, own, (size_t)r);
        done += (size_t)r;
        if ((size_t)r < want) break;
    }
    const int e = errno;
    free(own);
    errno = e;
    return done ? (ssize_t)done : r;
}

ssize_t pwrite(int fd, const void* buf, size_t nbytes, off_t offset) {
    char* own = nbytes ? malloc(nbytes < R3HD_PIECE ? nbytes : R3HD_PIECE) : NULL;
    if (!own) return R3hdWriteAt(fd, buf, nbytes, offset);
    size_t done = 0;
    ssize_t r = 0;
    while (done < nbytes) {
        const size_t want = nbytes - done < R3HD_PIECE ? nbytes - done : R3HD_PIECE;
        memcpy(own, (const char*)buf + done, want);
        r = R3hdWriteAt(fd, own, want, offset + (off_t)done);
        if (r <= 0) break;
        done += (size_t)r;
        if ((size_t)r < want) break;
    }
    const int e = errno;
    free(own);
    errno = e;
    return done ? (ssize_t)done : r;
}

/*
 * --- users ---"""),
    ("src/core/exception_handler_switch.cpp", "#include <cstdio>\n", "#include <cstdio>\n#include <cstdlib>\n"),
    # An emulator without firmware runs the program but hands it no faults. With R3HD_TEST_FAULT_CALL=1 it is told where this function is.
    ("src/core/exception_handler_switch.cpp", "}  // namespace\n\nvoid ExceptionHandler::Install(Handler fn, void* data) {\n", """// Test only: 0 not ours, 1 try again, otherwise the address to read from.
extern "C" uint64_t R3hdTestFault(uint64_t far, uint64_t is_write) {
  if (!InGuestWindow(far)) return 0;
  size_t length = 0x1000;
  RexGmAccess access = REX_GM_NONE;
  const bool known = RexGmQueryProtect(reinterpret_cast<uint8_t*>(far), &length, &access);
  if (!is_write && known && access == REX_GM_READ) {
    RexSwitchPerfCount(1);  // the same numbers as on a console
    return reinterpret_cast<uint64_t>(RexGmShadowFor(far));
  }
  if (RexGmFaultIn(far)) {
    RexSwitchPerfCount(18);
    return 1;
  }
  size_t offset = 0;
  if (!known && RexGmWindowToOffset(far, &offset) && offset >= 0x100000000ull && offset < 0x120000000ull)
    if (RexGmCommit(offset & ~size_t(0x3FFFFF), 0x400000, REX_GM_WRITE) && RexGmFaultIn(far)) return 1;
  if (R3hdNoKernelRoom && R3hdGuestOutOfRoom && R3hdGuestOutOfRoom()) R3hdNoKernelRoom();  // as in the handler
  const uint64_t guest = far - reinterpret_cast<uint64_t>(RexGmBase());
  if (guest >= 0x7FC00000ull && guest < 0x80000000ull) return 0;  // device registers need the instruction itself
  HostThreadContext tc{};
  Exception ex;
  ex.InitializeAccessViolation(&tc, far, is_write ? Exception::AccessViolationOperation::kWrite : Exception::AccessViolationOperation::kRead);
  for (size_t i = 0; i < kMaxHandlerCount && handlers_[i].first; ++i)
    if (handlers_[i].first(&ex, handlers_[i].second)) {
      RexSwitchPerfCount(2);
      return 1;
    }
  return 0;
}

void R3hdTellTestFault() {
  static bool told = false;
  const char* on = std::getenv("R3HD_TEST_FAULT_CALL");
  if (told || !on || on[0] != '1') return;
  told = true;
  void* stacks = std::malloc(64 * 0x20000);
  char text[80];
  const int n = std::snprintf(text, sizeof(text), "R3HD_HOOK %llx %llx", static_cast<unsigned long long>(reinterpret_cast<uint64_t>(&R3hdTestFault)),
                              static_cast<unsigned long long>(reinterpret_cast<uint64_t>(stacks)));
  if (stacks) svcOutputDebugString(text, static_cast<u64>(n));
}

}  // namespace

void ExceptionHandler::Install(Handler fn, void* data) {
  R3hdTellTestFault();
"""),
    ("src/core/exception_handler_switch.cpp", "void WriteCrashFile(const char* data, size_t len) {\n", "extern \"C\" void R3hdReportCrash(const char* data, size_t length);\n"
     "void WriteCrashFile(const char* data, size_t len) {\n  R3hdReportCrash(data, len);\n"),
    ("src/ui/switch_perf.cpp", "  return std::string(RexSwitchLogDir()) + \"rex_perfil.log\";\n", "  return \"report:/performance\";\n"),
    ("src/ui/switch_perf.cpp", "    RexSwitchApmVigilar();\n    presentados", "    RexSwitchApmVigilar();\n    R3hdReportMemory();\n    R3hdReportFlush();\n    presentados"),
    ("src/ui/switch_perf.cpp", "struct TicOverlay {\n", "extern \"C\" void R3hdReportFlush(void);\nextern \"C\" void R3hdReportMemory(void);\nstruct TicOverlay {\n"),
    ("src/core/logging.cpp", "namespace rex {\n\nnamespace {\n", """#if REX_PLATFORM_SWITCH
#include <spdlog/sinks/base_sink.h>
extern "C" void R3hdReportWrite(const char* data, size_t length);
extern "C" void R3hdReportWarned(const char* text, size_t length);
extern "C" void R3hdReportFlush(void);
namespace {
class ReportSink final : public spdlog::sinks::base_sink<std::mutex> {
  void sink_it_(const spdlog::details::log_msg& message) override {
    spdlog::memory_buf_t text;
    formatter_->format(message, text);
    R3hdReportWrite(text.data(), text.size());
    if (message.level >= spdlog::level::warn) R3hdReportWarned(message.payload.data(), message.payload.size());
  }
  void flush_() override { R3hdReportFlush(); }
};
}  // namespace
#endif

namespace rex {

namespace {
"""),
    ("src/core/logging.cpp", "    auto sink = std::make_shared<spdlog::sinks::rotating_file_sink_mt>(\n", """#if REX_PLATFORM_SWITCH
    auto sink = std::make_shared<ReportSink>();
#else
    auto sink = std::make_shared<spdlog::sinks::rotating_file_sink_mt>(
"""),
    ("src/core/logging.cpp", "        static_cast<size_t>(REXCVAR_GET(log_max_files)), false);\n", "        static_cast<size_t>(REXCVAR_GET(log_max_files)), false);\n#endif\n"),
    # G6-P342: the native renderer is chosen and this start cannot use it (app/native_check.cpp; in the study build without that renderer there is none)
    *NATIVE_CHECK,
    # an overlay of another program is not looked for; clocks are never asked for (both are off by default in the runtime)
    ("src/ui/windowed_app_main_switch.cpp", "extern u32 __nx_applet_exit_mode;\n", "extern u32 __nx_applet_exit_mode;\nvoid R3hdSwitchFirstCheck(const char* home);\nvoid R3hdSwitchStartFailed(void);\nvoid R3hdReportFlush(void);\n"),
    ("src/ui/windowed_app_main_switch.cpp", "  std::vector<std::string> options = StartOptions(argc", "  R3hdSwitchFirstCheck((rex::filesystem::GetExecutableFolder() / \"\").string().c_str());\n"
     "  std::vector<std::string> options = StartOptions(argc"),
    # a set-up of the graphics that fails on its own thread, or a lost graphics chip: the reason on the screen before the error number
    ("include/rex/assert.h", "// Fatal error that terminates the program with a message\n[[noreturn]] inline void FatalError(const char* message) {\n",
     "extern \"C\" __attribute__((weak)) void R3hdSwitchFatal(const char* message);\n\n"
     "// Fatal error that terminates the program with a message\n[[noreturn]] inline void FatalError(const char* message) {\n  if (R3hdSwitchFatal) R3hdSwitchFatal(message);\n"),
    ("src/ui/windowed_app_main_switch.cpp", "    result = initialized ? app_context.RunMainMessageLoop() : EXIT_FAILURE;\n",
     "    if (!initialized) R3hdSwitchStartFailed();\n    result = initialized ? app_context.RunMainMessageLoop() : EXIT_FAILURE;\n"),
    ("src/ui/windowed_app_main_switch.cpp", "  rex::FlushLogging();\n  std::fflush(nullptr);\n", "  rex::FlushLogging();\n  std::fflush(nullptr);\n  R3hdReportFlush();\n"),
    ("src/ui/windowed_app_main_switch.cpp", """int main(int argc, char* argv[]) {
  R3hdSwitchFirstCheck""", """#include <atomic>
extern "C" {
#include <switch/kernel/svc.h>
}

extern "C" __attribute__((weak)) void R3hdGiveReserve(void);
extern "C" void R3hdReportCrash(const char* data, size_t length);
extern "C" void R3hdHardEnd(void);

extern "C" void R3hdNoKernelRoom(void) {
  static std::atomic<bool> ending{false};
  while (ending.exchange(true)) svcSleepThread(1000000000ll);  // another thread is at it
  if (R3hdGiveReserve) R3hdGiveReserve();
  static constexpr char kSaid[] = "\\nR3HD the kernel refused memory for lack of page tables (0xCE01). The program ends itself now.\\n";
  R3hdReportCrash(kSaid, sizeof(kSaid) - 1);
  R3hdHardEnd();
  REXLOG_CRITICAL("R3HD the console's kernel has no room left for this program's memory. The program ends here, before other parts of the console fail.");
  ExitProcess(EXIT_FAILURE);
}

int main(int argc, char* argv[]) {
  R3hdSwitchFirstCheck"""),
    # G6-P316: the time of each kind of pass, for the report (app/pass_time.h)
    (DCB_H, "    kVkSetViewport,\n  };\n", "    kVkSetViewport,\n    kR3HDPass,\n  };\n"),
    (DCB_H, "  void CmdVkEndRenderPass() {", "  void CmdR3HDPass(uint32_t kind) { *reinterpret_cast<uint32_t*>(WriteCommand(Command::kR3HDPass, sizeof(uint32_t))) = kind; }\n  void CmdVkEndRenderPass() {"),
    (DCB, "#include <rex/math.h>\n", "#include <rex/math.h>\n#include <rex/r3hd_pass_time.h>\n"),
    (DCB, "      case Command::kVkBeginRenderPass: {\n", "      case Command::kR3HDPass:\n        r3hd_pass::g_timer.Mark(*reinterpret_cast<const uint32_t*>(stream));\n        break;\n      case Command::kVkBeginRenderPass: {\n"),
    (VCP, "    deferred_command_buffer_.Execute(command_buffer.buffer);\n",
     "    r3hd_pass::g_timer.Begin(vulkan_device, command_buffer.buffer, GetCurrentSubmission(), submission_completed_);\n"
     "    deferred_command_buffer_.Execute(command_buffer.buffer);\n    r3hd_pass::g_timer.End();\n"),
    (VCP, "  r3hd_gpu_time_.Shutdown(GetVulkanDevice());  // G6-P274\n", "  r3hd_gpu_time_.Shutdown(GetVulkanDevice());  // G6-P274\n  r3hd_pass::g_timer.Shutdown(GetVulkanDevice());\n"),
    (VCP, "        if (use_compute_gamma) {\n          // Transition the destination", "        deferred_command_buffer_.CmdR3HDPass(r3hd_pass::kPicture);\n        if (use_compute_gamma) {\n          // Transition the destination"),
    (RTC, "  bool resolve_clear_needed = render_target_resolve_clear_values && resolve_clear_rectangle;\n",
     "  struct R3HDPass {\n    DeferredCommandBuffer& c;\n    ~R3HDPass() { c.CmdR3HDPass(r3hd_pass::kDraw); }\n  } r3hd_pass_end{command_buffer};\n"
     "  bool r3hd_any = render_target_resolve_clear_values && resolve_clear_rectangle;\n"
     "  for (uint32_t i = 0; render_target_transfers && i < render_target_count; ++i) r3hd_any |= render_targets[i] && !render_target_transfers[i].empty();\n"
     "  if (r3hd_any) command_buffer.CmdR3HDPass(r3hd_pass::kTransfer);\n"  # G6-P318: it stood at every draw
     "  bool resolve_clear_needed = render_target_resolve_clear_values && resolve_clear_rectangle;\n"),
    *[(RTC, a, f"{m}command_buffer.CmdR3HDPass(r3hd_pass::{k});\n{a}{m}command_buffer.CmdR3HDPass(r3hd_pass::{after});\n") for a, m, k, after in (
        ("          command_processor_.SubmitBarriers(true);\n          command_buffer.CmdVkDispatch(copy_group_count_x, copy_group_count_y, 1);\n", "          ", "kResolve", "kDraw"),
        ("        command_processor_.SubmitBarriers(true);\n        command_buffer.CmdVkDispatch(group_count_x, group_count_y, 1);\n", "        ", "kDepthStore", "kTransfer"))],
    (RTC, "      command_processor_.SubmitBarriers(true);\n      command_buffer.CmdVkDispatch(\n          ((draw_scale().TileWidthSamples()",
     "      command_buffer.CmdR3HDPass(r3hd_pass::kDumpWait);\n      command_processor_.SubmitBarriers(true);\n      command_buffer.CmdR3HDPass(r3hd_pass::kDump);\n      command_buffer.CmdVkDispatch(\n          ((draw_scale().TileWidthSamples()"),
    (VTC, "      command_processor_.SubmitBarriers(true);\n      command_buffer.CmdVkDispatch(group_count_x, group_count_y, load_constants.size_blocks[2]);\n",
     "      command_buffer.CmdR3HDPass(r3hd_pass::kLoad);\n      command_processor_.SubmitBarriers(true);\n"
     "      command_buffer.CmdVkDispatch(group_count_x, group_count_y, load_constants.size_blocks[2]);\n      command_buffer.CmdR3HDPass(r3hd_pass::kDraw);\n"),
    *[(VSM, a, f"{m}command_buffer.CmdR3HDPass(r3hd_pass::kUpload);\n{a}{m}command_buffer.CmdR3HDPass(r3hd_pass::kDraw);\n") for a, m in (
        ("        command_buffer.CmdVkCopyBuffer(upload_buffer_previous, buffer_,\n                                       uint32_t(upload_regions_.size()), upload_regions_.data());\n", "        "),
        ("    command_buffer.CmdVkCopyBuffer(upload_buffer_previous, buffer_,\n                                   uint32_t(upload_regions_.size()), upload_regions_.data());\n", "    "))],
    *[(f, "namespace rex::graphics::vulkan {\n", "#include <rex/r3hd_pass_time.h>\nnamespace rex::graphics::vulkan {\n") for f in (VCP, RTC, VTC, VSM)],
    # G6-P320: publish read-only clkrst MHz readings into r3hd_switch_clocks_mhz so R3HD passes lines correlate directly with live clocks.
    ("src/ui/switch_perf.cpp", "#include <algorithm>\n", "#include <algorithm>\nextern \"C\" volatile uint32_t r3hd_switch_clocks_mhz[3] = {0, 0, 0};\n"),
    ("src/ui/switch_perf.cpp",
     "    if (hay_clkrst) {\n      for (unsigned i = 0; i < 3; ++i) {\n        clkrstGetClockRate(&sesiones[i], &hz[i]);\n      }\n    }\n",
     "    if (hay_clkrst) {\n      for (unsigned i = 0; i < 3; ++i) {\n        clkrstGetClockRate(&sesiones[i], &hz[i]);\n      }\n"
     "      r3hd_switch_clocks_mhz[0] = hz[0] / 1000000u;\n"
     "      r3hd_switch_clocks_mhz[1] = hz[1] / 1000000u;\n"
     "      r3hd_switch_clocks_mhz[2] = hz[2] / 1000000u;\n    }\n"),
    # G6-P323 / G6-P326: report actual presented frames and live dynamic internal render resolution to Switch telemetry/SaltyNX,
    # and optionally pace presentation to R3HD_SWITCH_FPS (GPU-aware: never sleeps when GPU-limited; logs p50/p95/p99 and missed deadlines).
    ("src/ui/vulkan/vulkan_presenter.cpp",
     "#include <rex/ui/vulkan/presenter.h>\n",
     "#include <rex/ui/vulkan/presenter.h>\n#ifdef __SWITCH__\n#include <algorithm>\n#include <array>\n#include <chrono>\n#include <cstdio>\n#include <cstdlib>\n#include <thread>\n#include <rex/r3hd_live.h>\n#include <rex/r3hd_rescale.h>\n#include <rex/ui/r3hd_saltynx_telemetry.h>\nextern \"C\" void RexSwitchPerfCount(unsigned id);\nextern \"C\" void RexSwitchPerfResolution(unsigned ancho, unsigned alto);\nnamespace {\nvoid R3hdSwitchPacePresent() {\n  static const long target_fps = []() -> long {\n    const char* v = std::getenv(\"R3HD_SWITCH_FPS\");\n    if (!v || !*v) return 0;\n    char* end = nullptr;\n    const long fps = std::strtol(v, &end, 10);\n    return (end && !*end && fps >= 20 && fps < 60) ? fps : 0;\n  }();\n  if (!target_fps) return;\n  const int64_t period_ns = 1000000000ll / target_fps;\n  const double period_us = double(period_ns) / 1000.0;\n  using Clock = std::chrono::steady_clock;\n  static Clock::time_point last_present{}, next_due{};\n  static std::array<double, 300> intervals_ms{};\n  static size_t count = 0;\n  static uint32_t missed = 0, skipped_gpu = 0;\n  const auto now = Clock::now();\n  if (last_present.time_since_epoch().count() != 0) {\n    const double dt_ms = double(std::chrono::duration_cast<std::chrono::microseconds>(now - last_present).count()) / 1000.0;\n    intervals_ms[count++] = dt_ms;\n    if (dt_ms > (period_us / 1000.0) * 1.15) ++missed;\n    if (count == intervals_ms.size()) {\n      std::sort(intervals_ms.begin(), intervals_ms.end());\n      std::fprintf(stderr, \"R3HD pace target=%ldfps n=300 p50_ms=%.2f p95_ms=%.2f p99_ms=%.2f missed=%u skipped_gpu=%u\\n\",\n                   target_fps, intervals_ms[150], intervals_ms[285], intervals_ms[297], missed, skipped_gpu);\n      count = 0; missed = 0; skipped_gpu = 0;\n    }\n  }\n  last_present = now;\n  const double gpu_us = r3hd_rescale::Get().pace().gpu;\n  if (gpu_us >= 0.90 * period_us) {\n    ++skipped_gpu;\n    next_due = now + std::chrono::nanoseconds(period_ns);\n    return;\n  }\n  if (next_due.time_since_epoch().count() == 0) {\n    next_due = now + std::chrono::nanoseconds(period_ns);\n    return;\n  }\n  if (now < next_due) {\n    std::this_thread::sleep_until(next_due);\n    last_present = next_due;\n    next_due += std::chrono::nanoseconds(period_ns);\n  } else {\n    next_due = now + std::chrono::nanoseconds(period_ns);\n  }\n}\n}  // namespace\n#endif\n"),
    ("src/ui/vulkan/vulkan_presenter.cpp",
     "  if ((present_result == VK_SUCCESS || present_result == VK_SUBOPTIMAL_KHR) &&\n"
     "      (r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled())) {\n",
     "#ifdef __SWITCH__\n"
     "  if (present_result == VK_SUCCESS || present_result == VK_SUBOPTIMAL_KHR) {\n"
     "    uint32_t r3hd_w = 1280u, r3hd_h = 720u;\n"
     "    r3hd_saltynx::InternalResolutionFromScaleX2(\n"
     "        r3hd_live::Shared().draw_scale_x2.load(std::memory_order_relaxed), &r3hd_w, &r3hd_h);\n"
     "    RexSwitchPerfResolution(r3hd_w, r3hd_h);\n"
     "    RexSwitchPerfCount(0);\n"
     "    R3hdSwitchPacePresent();\n"
     "  }\n"
     "#endif\n"
     "  if ((present_result == VK_SUCCESS || present_result == VK_SUBOPTIMAL_KHR) &&\n"
     "      (r3hd_fg_vk::Enabled() || r3hd_fg_vk::HybridEnabled())) {\n"),
    # G6-P320: exact small-integer udiv/umod (0 <= numer < 65536, 1 <= denom < 65536) in transfer & dump shaders using
    # FP32 reciprocal + 1-step integer refinement instead of two 32-bit nir_lower_idiv expansions per pixel.
    (RTC,
     "  spv::Id source_pitch_tiles =\n"
     "      builder.createTriOp(spv::OpBitFieldUExtract, type_uint, address_constant,\n"
     "                          builder.makeUintConstant(xenos::kEdramPitchTilesBits),\n"
     "                          builder.makeUintConstant(xenos::kEdramPitchTilesBits));\n"
     "  spv::Id source_tile_index_y =\n      builder.createBinOp(spv::OpUDiv, type_uint, source_tile_index, source_pitch_tiles);\n"
     "  spv::Id source_tile_index_x =\n      builder.createBinOp(spv::OpUMod, type_uint, source_tile_index, source_pitch_tiles);\n",
     "  spv::Id source_pitch_tiles =\n"
     "      builder.createTriOp(spv::OpBitFieldUExtract, type_uint, address_constant,\n"
     "                          builder.makeUintConstant(xenos::kEdramPitchTilesBits),\n"
     "                          builder.makeUintConstant(xenos::kEdramPitchTilesBits));\n"
     "  spv::Id source_tile_index_y = spv::NoResult, source_tile_index_x = spv::NoResult;\n"
     "  {\n"
     "    spv::Id t_bool = builder.makeBoolType();\n"
     "    spv::Id c1 = builder.makeUintConstant(1);\n"
     "    spv::Id q0 = builder.createUnaryOp(spv::OpConvertFToU, type_uint, builder.createBinOp(spv::OpFDiv, type_float,\n"
     "        builder.createUnaryOp(spv::OpConvertUToF, type_float, source_tile_index),\n"
     "        builder.createUnaryOp(spv::OpConvertUToF, type_float, source_pitch_tiles)));\n"
     "    spv::Id p0 = builder.createBinOp(spv::OpIMul, type_uint, q0, source_pitch_tiles);\n"
     "    spv::Id hi = builder.createBinOp(spv::OpUGreaterThan, t_bool, p0, source_tile_index);\n"
     "    spv::Id q1 = builder.createTriOp(spv::OpSelect, type_uint, hi, builder.createBinOp(spv::OpISub, type_uint, q0, c1), q0);\n"
     "    spv::Id p1 = builder.createTriOp(spv::OpSelect, type_uint, hi, builder.createBinOp(spv::OpISub, type_uint, p0, source_pitch_tiles), p0);\n"
     "    spv::Id r1 = builder.createBinOp(spv::OpISub, type_uint, source_tile_index, p1);\n"
     "    spv::Id lo = builder.createBinOp(spv::OpUGreaterThanEqual, t_bool, r1, source_pitch_tiles);\n"
     "    source_tile_index_y = builder.createTriOp(spv::OpSelect, type_uint, lo, builder.createBinOp(spv::OpIAdd, type_uint, q1, c1), q1);\n"
     "    source_tile_index_x = builder.createTriOp(spv::OpSelect, type_uint, lo, builder.createBinOp(spv::OpISub, type_uint, r1, source_pitch_tiles), r1);\n"
     "  }\n"),
    (RTC,
     "  spv::Id source_pitch_tiles =\n"
     "      builder.createTriOp(spv::OpBitFieldUExtract, type_uint, pitches_constant,\n"
     "                          const_edram_pitch_tiles_bits, const_edram_pitch_tiles_bits);\n"
     "  spv::Id source_tile_index_y =\n      builder.createBinOp(spv::OpUDiv, type_uint, source_tile_index, source_pitch_tiles);\n"
     "  spv::Id source_tile_index_x =\n      builder.createBinOp(spv::OpUMod, type_uint, source_tile_index, source_pitch_tiles);\n",
     "  spv::Id source_pitch_tiles =\n"
     "      builder.createTriOp(spv::OpBitFieldUExtract, type_uint, pitches_constant,\n"
     "                          const_edram_pitch_tiles_bits, const_edram_pitch_tiles_bits);\n"
     "  spv::Id source_tile_index_y = spv::NoResult, source_tile_index_x = spv::NoResult;\n"
     "  {\n"
     "    spv::Id t_bool = builder.makeBoolType();\n"
     "    spv::Id c1 = builder.makeUintConstant(1);\n"
     "    spv::Id q0 = builder.createUnaryOp(spv::OpConvertFToU, type_uint, builder.createBinOp(spv::OpFDiv, type_float,\n"
     "        builder.createUnaryOp(spv::OpConvertUToF, type_float, source_tile_index),\n"
     "        builder.createUnaryOp(spv::OpConvertUToF, type_float, source_pitch_tiles)));\n"
     "    spv::Id p0 = builder.createBinOp(spv::OpIMul, type_uint, q0, source_pitch_tiles);\n"
     "    spv::Id hi = builder.createBinOp(spv::OpUGreaterThan, t_bool, p0, source_tile_index);\n"
     "    spv::Id q1 = builder.createTriOp(spv::OpSelect, type_uint, hi, builder.createBinOp(spv::OpISub, type_uint, q0, c1), q0);\n"
     "    spv::Id p1 = builder.createTriOp(spv::OpSelect, type_uint, hi, builder.createBinOp(spv::OpISub, type_uint, p0, source_pitch_tiles), p0);\n"
     "    spv::Id r1 = builder.createBinOp(spv::OpISub, type_uint, source_tile_index, p1);\n"
     "    spv::Id lo = builder.createBinOp(spv::OpUGreaterThanEqual, t_bool, r1, source_pitch_tiles);\n"
     "    source_tile_index_y = builder.createTriOp(spv::OpSelect, type_uint, lo, builder.createBinOp(spv::OpIAdd, type_uint, q1, c1), q1);\n"
     "    source_tile_index_x = builder.createTriOp(spv::OpSelect, type_uint, lo, builder.createBinOp(spv::OpISub, type_uint, r1, source_pitch_tiles), r1);\n"
     "  }\n"),
    (RTC,
     "            spv::Id host_depth_source_tile_index_y =\n"
     "                builder.createBinOp(spv::OpUDiv, type_uint, host_depth_source_tile_index,\n"
     "                                    host_depth_source_pitch_tiles);\n"
     "            spv::Id host_depth_source_tile_index_x =\n"
     "                builder.createBinOp(spv::OpUMod, type_uint, host_depth_source_tile_index,\n"
     "                                    host_depth_source_pitch_tiles);\n",
     "            spv::Id host_depth_source_tile_index_y = spv::NoResult, host_depth_source_tile_index_x = spv::NoResult;\n"
     "            {\n"
     "              spv::Id t_bool = builder.makeBoolType();\n"
     "              spv::Id c1 = builder.makeUintConstant(1);\n"
     "              spv::Id q0 = builder.createUnaryOp(spv::OpConvertFToU, type_uint, builder.createBinOp(spv::OpFDiv, type_float,\n"
     "                  builder.createUnaryOp(spv::OpConvertUToF, type_float, host_depth_source_tile_index),\n"
     "                  builder.createUnaryOp(spv::OpConvertUToF, type_float, host_depth_source_pitch_tiles)));\n"
     "              spv::Id p0 = builder.createBinOp(spv::OpIMul, type_uint, q0, host_depth_source_pitch_tiles);\n"
     "              spv::Id hi = builder.createBinOp(spv::OpUGreaterThan, t_bool, p0, host_depth_source_tile_index);\n"
     "              spv::Id q1 = builder.createTriOp(spv::OpSelect, type_uint, hi, builder.createBinOp(spv::OpISub, type_uint, q0, c1), q0);\n"
     "              spv::Id p1 = builder.createTriOp(spv::OpSelect, type_uint, hi, builder.createBinOp(spv::OpISub, type_uint, p0, host_depth_source_pitch_tiles), p0);\n"
     "              spv::Id r1 = builder.createBinOp(spv::OpISub, type_uint, host_depth_source_tile_index, p1);\n"
     "              spv::Id lo = builder.createBinOp(spv::OpUGreaterThanEqual, t_bool, r1, host_depth_source_pitch_tiles);\n"
     "              host_depth_source_tile_index_y = builder.createTriOp(spv::OpSelect, type_uint, lo, builder.createBinOp(spv::OpIAdd, type_uint, q1, c1), q1);\n"
     "              host_depth_source_tile_index_x = builder.createTriOp(spv::OpSelect, type_uint, lo, builder.createBinOp(spv::OpISub, type_uint, r1, host_depth_source_pitch_tiles), r1);\n"
     "            }\n"),
    # G6-P316: a copy into a depth buffer that the very next draw clears as a whole. The title clears a picture by drawing over the same memory as
    # a depth buffer with four samples; before that our renderer copied the old picture there, in nine full draws (depth, and each bit of the
    # stencil value), once for every sample. When the draw surely covers a copy's whole area, the copy is left out.
    ("include/rex/graphics/util/draw_extent_estimator.h", "  uint32_t EstimateVertexMaxY(const Shader& vertex_shader);\n",
     "  uint32_t EstimateVertexMaxY(const Shader& vertex_shader);\n"
     "  // The pixels that this rectangle covers with all their samples: left, top, right, bottom. False: not a plain rectangle, or not known.\n"
     "  bool R3HDRectangle(const Shader& vertex_shader, uint32_t (&covered)[4]);\n"),
    ("src/graphics/util/draw_extent_estimator.cpp", "#include <cfloat>\n", "#include <cfloat>\n#include <cmath>\n#include <rex/graphics/util/draw.h>\n#include <rex/logging.h>\n#include <rex/math.h>\n"),
    ("src/graphics/util/draw_extent_estimator.cpp", "uint32_t DrawExtentEstimator::EstimateVertexMaxY(const Shader& vertex_shader) {\n",
     (Path(__file__).with_name("app") / "clear_rectangle.h").read_text(encoding="utf-8") + "\nuint32_t DrawExtentEstimator::EstimateVertexMaxY(const Shader& vertex_shader) {\n"),
    ("include/rex/graphics/pipeline/render_target/cache.h", "  DrawExtentEstimator draw_extent_estimator_;\n",
     "  DrawExtentEstimator draw_extent_estimator_;\n\n public:\n  const Shader* r3hd_pixel_shader = nullptr;  // of the draw that Update is called for\n\n protected:\n"
     "  bool R3HDLeaveOutClearedCopies(reg::RB_DEPTHCONTROL depth, uint32_t color_mask, const Shader& vertex_shader);\n"
     "  Transfer::Rectangle r3hd_cutout_ = {};\n"),
    ("src/graphics/pipeline/render_target/cache.cpp", "uint32_t RenderTargetCache::GetRenderTargetHeight(",
     (Path(__file__).with_name("app") / "cleared_copies.h").read_text(encoding="utf-8") + "\nuint32_t RenderTargetCache::GetRenderTargetHeight("),
    (RTC, "                                       depth_and_color_render_targets, last_update_transfers());\n",
     "                                       depth_and_color_render_targets, last_update_transfers(), nullptr, r3hd_cut ? &r3hd_cutout_ : nullptr);\n"),
    # and the title's clear says "8192 rows": its three corners tell the real height, so less memory changes its owner
    ("src/graphics/pipeline/render_target/cache.cpp", "                   vertex_shader));\n\n  // Sorted by EDRAM base",
     "                   vertex_shader));\n"
     "  if (is_rasterization_done && !interlock_barrier_only && register_file().Get<reg::VGT_DRAW_INITIATOR>().num_indices == 3 &&\n"
     "      register_file().Get<reg::VGT_DRAW_INITIATOR>().prim_type == xenos::PrimitiveType::kRectangleList) {\n"
     "    height_used = std::min(height_used, draw_extent_estimator_.EstimateVertexMaxY(vertex_shader));\n  }\n\n  // Sorted by EDRAM base"),
    (RTC, "                                 normalized_color_mask, vertex_shader)) {\n    return false;\n  }\n",
     "                                 normalized_color_mask, vertex_shader)) {\n    return false;\n  }\n"
     "  const bool r3hd_cut = GetPath() == Path::kHostRenderTargets && is_rasterization_done &&\n"
     "                        R3HDLeaveOutClearedCopies(normalized_depth_control, normalized_color_mask, vertex_shader);\n"),
    (VCP, "  if (!render_target_cache_->Update(is_rasterization_done, normalized_depth_control,\n",
     "  render_target_cache_->r3hd_pixel_shader = pixel_shader;\n  if (!render_target_cache_->Update(is_rasterization_done, normalized_depth_control,\n"),
    # G6-P316 / G6-P325: pages of game memory that nothing in the submission has used yet are copied before its first command (early_uploads.h),
    # and disjoint 64-byte sub-blocks written to an already-early-queued 4 KB page are merged in-place without breaking the render pass.
    ("include/rex/graphics/shared_memory.h", "  bool RequestRange(uint32_t start, uint32_t length);\n",
     "  bool RequestRange(uint32_t start, uint32_t length);\n"
     "  void R3HDUse(uint32_t start, uint32_t length) {  // a command of the open submission reads or writes this\n"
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
     "  std::vector<uint64_t> r3hd_used_ = std::vector<uint64_t>((kBufferSize >> 12) / 64);  // pages of 4 KB or more\n"
     "  std::vector<uint64_t> r3hd_used_sub_ = std::vector<uint64_t>(kBufferSize >> 12);      // 64-byte sub-blocks per 4 KB page\n"
     "  std::vector<uint32_t> r3hd_used_pages_;\n"
     "  // The hash of what the chip's copy of a page holds; 0: not known.\n"
     "  std::vector<uint64_t> r3hd_hash_ = std::vector<uint64_t>(kBufferSize >> 12);\n"
     "  bool R3HDSame(uint32_t page) const;\n"
     "  void R3HDRemember(uint32_t page, uint32_t count);  // these pages were marked as valid and then copied\n"),
    ("src/graphics/shared_memory.cpp", "#include <rex/memory.h>\n\nnamespace rex::graphics {\n",
     "#include <rex/memory.h>\n\n#include <atomic>\n\n#include <rex/hash.h>\n\nnamespace rex::graphics {\n\n"
     "bool SharedMemory::R3HDSame(uint32_t page) const {\n"
     "  return r3hd_hash_[page] && r3hd_hash_[page] == XXH3_64bits(memory_.TranslatePhysical(page << page_size_log2_), size_t(1) << page_size_log2_);\n}\n\n"
     "void SharedMemory::R3HDRemember(uint32_t page, uint32_t count) {\n"
     "  for (uint32_t p = page; p < page + count; ++p) {\n"
     "    r3hd_hash_[p] = XXH3_64bits(memory_.TranslatePhysical(p << page_size_log2_), size_t(1) << page_size_log2_);\n  }\n"
     "  // Still valid now: nobody wrote since the mark, so the copy holds exactly these bytes.\n"
     "  std::atomic_thread_fence(std::memory_order_acquire);\n"
     "  auto global_lock = global_critical_region_.Acquire();\n"
     "  for (uint32_t p = page; p < page + count; ++p) {\n"
     "    if (!(system_page_flags_valid_[p >> 6] >> (p & 63) & 1)) r3hd_hash_[p] = 0;\n  }\n}\n"),
    ("src/graphics/shared_memory.cpp", "  SCOPE_profile_cpu_f(\"gpu\");\n\n  std::sort(merged_ranges.begin()",
     "  SCOPE_profile_cpu_f(\"gpu\");\n\n  struct R3HDUsed {  // when this function is left: the pages count as used only after their own copy\n"
     "    SharedMemory* memory;\n    const std::vector<std::pair<uint32_t, uint32_t>>& ranges;\n"
     "    ~R3HDUsed() {\n      for (const auto& r : ranges) memory->R3HDUse(r.first, r.second);\n    }\n  } r3hd_used{this, merged_ranges};\n\n"
     "  std::sort(merged_ranges.begin()"),
    ("src/graphics/shared_memory.cpp", "  // Trigger modification callbacks so, for instance, resolved data is loaded to\n",
     "  R3HDUse(start, length);\n"
     "  std::fill(r3hd_hash_.begin() + (start >> page_size_log2_), r3hd_hash_.begin() + ((start + length - 1) >> page_size_log2_) + 1, 0);\n\n  // Trigger modification callbacks so, for instance, resolved data is loaded to\n"),
    ("include/rex/graphics/vulkan/shared_memory.h", "  VkBuffer buffer() const { return buffer_; }\n",
     "  VkBuffer buffer() const { return buffer_; }\n  void R3HDCopyEarly(VkCommandBuffer command_buffer);\n"),
    ("include/rex/graphics/vulkan/shared_memory.h", "  std::vector<VkBufferCopy> upload_regions_;\n",
     "  std::vector<VkBufferCopy> upload_regions_;\n"
     "  std::vector<std::pair<uint32_t, uint32_t>> R3HDUploadEarly(const std::vector<std::pair<uint32_t, uint32_t>>& ranges);\n"
     "  std::vector<std::pair<VkBuffer, VkBufferCopy>> r3hd_early_;\n"
     "  std::vector<uint8_t*> r3hd_early_map_ = std::vector<uint8_t*>(kBufferSize >> 12, nullptr);\n"
     "  std::vector<uint32_t> r3hd_early_list_;\n"
     "  uint64_t r3hd_submissions_ = 0, r3hd_early_pages_ = 0, r3hd_copies_ = 0, r3hd_merged_ = 0, r3hd_late_ = 0, r3hd_same_ = 0;\n"),
    ("include/rex/graphics/shared_memory.h", "#include <cstdint>\n", "#include <algorithm>\n#include <cstdint>\n"),
    (VSM, "#include <cstring>\n", "#include <cstdlib>\n#include <cstring>\n"),
    (VSM, "bool VulkanSharedMemory::UploadRanges(\n    const std::vector<std::pair<uint32_t, uint32_t>>& upload_page_ranges) {\n",
     (Path(__file__).with_name("app") / "early_uploads.h").read_text(encoding="utf-8") + "\nbool VulkanSharedMemory::UploadRanges(\n"
     "    const std::vector<std::pair<uint32_t, uint32_t>>& r3hd_ranges) {\n"
     "  const std::vector<std::pair<uint32_t, uint32_t>> upload_page_ranges = R3HDUploadEarly(r3hd_ranges);\n"),
    (VSM, "                  upload_buffer_size);\n      if (upload_buffer_previous != upload_buffer",
     "                  upload_buffer_size);\n      R3HDRemember(upload_range_start, uint32_t(upload_buffer_size >> page_size_log2()));\n"
     "      if (upload_buffer_previous != upload_buffer"),
    (VCP, "    deferred_command_buffer_.Execute(command_buffer.buffer);\n",
     "    shared_memory_->R3HDCopyEarly(command_buffer.buffer);\n    deferred_command_buffer_.Execute(command_buffer.buffer);\n"),
    # G6-P316 / G6-P325: start with the small picture and honor R3HD_SCALE_TARGET_FPS (e.g. 30 FPS) so docked 1280x720 stays sharp.
    ("include/rex/r3hd_rescale.h", "    const uint64_t since = f.now - last_;\n    last_ = f.now;\n    if (since > kGap) return Restart",
     "    const uint64_t since = f.now - last_;\n    if (static bool started = false; !last_ && f.now && !std::exchange(started, true)) {\n"
     "      const char* start = std::getenv(\"R3HD_SCALE_START\");\n"
     "      Scale low;\n      if (start && !std::strcmp(start, \"lowest\")) for (Scale s = Lower(runs); s; s = Lower(s)) low = s;\n"
     "      if (low) return last_ = f.now, Restart(f.now), Remember(runs, f.now), low;\n    }\n"
     "    last_ = f.now;\n    if (since > kGap) return Restart"),
    ("include/rex/r3hd_rescale.h",
     "    const double original = 1e6 / 60, wanted = timed && f.target_x2 > 120 ? 2e6 / f.target_x2 : original;",
     "    const double original = f.target_x2 && f.target_x2 < 120 ? 2e6 / f.target_x2 : 1e6 / 60;\n"
     "    const double wanted = timed && f.target_x2 > 120 ? 2e6 / f.target_x2 : original;"),
    ("include/rex/r3hd_rescale.h",
     "      uint32_t fps = 0;\n"
     "      return r3hd_rate::ParseStrictUint(r3hd_live::Env(\"R3HD_EXP_NATIVE_FPS\").c_str(), fps) && fps > 60 && fps <= 360\n"
     "                 ? fps * 2 : 120u;",
     "      uint32_t fps = 0;\n"
     "      if (r3hd_rate::ParseStrictUint(r3hd_live::Env(\"R3HD_SCALE_TARGET_FPS\").c_str(), fps) && fps >= 20 && fps < 60) {\n"
     "        return fps * 2u;\n"
     "      }\n"
     "      return r3hd_rate::ParseStrictUint(r3hd_live::Env(\"R3HD_EXP_NATIVE_FPS\").c_str(), fps) && fps > 60 && fps <= 360\n"
     "                 ? fps * 2 : 120u;"),
    ("include/rex/r3hd_rescale.h", "#include <filesystem>\n", "#include <filesystem>\n#include <utility>\n"),
]
GAME = [
    ("r3hd_native120.h", "  return static_cast<uint64_t>(pthread_self());\n", "  return (uint64_t)pthread_self();\n"),
    # a computer's path is no path there: the plain question throws, and the program closed at its start (found with hzn.py)
    ("r3hd_app.h", "if (!std::filesystem::exists(path)) continue;", "if (std::error_code none; !std::filesystem::exists(path, none)) continue;"),
    # test keys come through SDL's window on the PC
    ("m5_host_input.h", "#include <rex/ui/window_sdl.h>\n", "#ifndef __SWITCH__\n#include <rex/ui/window_sdl.h>\n#else\n#include <rex/ui/window.h>\n#include <rex/ui/windowed_app_context.h>\n#endif\n"),
    ("m5_host_input.h", "    const char* path = std::getenv(\"R3HD_INPUT_SCHEDULE\");\n", "#ifndef __SWITCH__\n    const char* path = std::getenv(\"R3HD_INPUT_SCHEDULE\");\n"),
    ("m5_host_input.h", "      }\n    });\n  }\n};", "      }\n    });\n#endif\n  }\n};"),
]
# A card that does not answer is not a missing file (E-841). The plain questions throw then, and nobody above a guest thread catches it.
# (file, text, what stands there instead, how many)
SWEEPS = [
    ("src/filesystem/virtual_file_system.cpp", "std::filesystem::exists(", "rex::R3hdThere(", 1),
    ("src/filesystem/devices/host_path_device.cpp", "std::filesystem::exists(", "rex::R3hdThere(", 1),
    ("src/filesystem/devices/host_path_device.cpp", "std::filesystem::create_directories(", "rex::R3hdMakeFolders(", 1),
    ("src/filesystem/devices/host_path_entry.cpp", "std::filesystem::create_directories(", "rex::R3hdMakeFolders(", 1),
    ("src/filesystem/devices/host_path_entry.cpp", "std::filesystem::is_directory(full_path)", "std::filesystem::is_directory(full_path, ec)", 1),
    ("src/core/filesystem.cpp", "std::filesystem::exists(", "rex::R3hdThere(", 1),
    ("src/core/filesystem.cpp", "std::filesystem::create_directories(", "rex::R3hdMakeFolders(", 1),
    ("src/system/xam/content_manager.cpp", "std::filesystem::exists(", "rex::R3hdThere(", 11),
    ("src/system/xam/content_manager.cpp", "std::filesystem::create_directories(parent_path)", "rex::R3hdMakeFolders(parent_path)", 1),
    ("src/system/xam/content_manager.cpp", "std::filesystem::create_directories(package_path)", "rex::R3hdMakeFolders(package_path)", 2),
    ("src/system/xam/content_manager.cpp", "std::filesystem::file_size(", "rex::R3hdFileSize(", 2),
]
CUTS = [   # (file, first line of the part, the line after it)
    # another game's film decoder
    ("thirdparty/CMakeLists.txt", "    # NFSMW: WMV3 (VC-1 main profile)", ")\n\n# Windows-specific source"),
    ("thirdparty/CMakeLists.txt", "        # NFSMW: WMV3 initializations", "    )\nendif()\n\n"),
    ("thirdparty/CMakeLists.txt", "        # NFSMW: NEON for WMV3", "    )\n    target_compile_definitions(libavcodec PRIVATE\n        HAVE_NEON=1"),
]
NEW = {
    "include/rex/m20_save_commit.h": (Path(__file__).resolve().parents[2] / "m20_save_commit.h").read_text(encoding="utf-8"),
    "include/rex/r3hd_pass_time.h": (Path(__file__).with_name("app") / "pass_time.h").read_text(encoding="utf-8"),
    **{f"include/rex/r3hd_{n}.h": (Path(__file__).with_name("app") / f"{n}.h").read_text(encoding="utf-8") for n in ("vibration", "button_pictures")},
    "include/rex/r3hd_card.h": (Path(__file__).with_name("app") / "card_check.h").read_text(encoding="utf-8"),
    "include/rex/ui/r3hd_saltynx_telemetry.h": (Path(__file__).with_name("app") / "saltynx_telemetry.h").read_text(encoding="utf-8"),
    # G6-P323: optional, non-blocking MIT SaltyNX telemetry bridge (Status Monitor Overlay / Horizon OC Monitor / ReverseNX-RT).
    "include/rex/ui/switch_saltynx.h": """#pragma once
#include <cstdint>
#include <rex/ui/r3hd_saltynx_telemetry.h>
namespace rex::ui::switch_saltynx {
inline bool ModoBase(bool docked) { return r3hd_saltynx::Instance().EffectiveDocked(docked); }
inline void Actualizar(double fps, double fps_avg, uint32_t w, uint32_t h, uint64_t frames) {
  r3hd_saltynx::Instance().Update(fps, fps_avg, w, h, frames);
}
inline void Latir(uint32_t w, uint32_t h) { r3hd_saltynx::Instance().Heartbeat(w, h); }
struct State {
  bool hay = false, en_base = false, por_defecto = true, plugin_activo = false;
};
inline State EstadoReverse() {
  const auto st = r3hd_saltynx::Instance().QueryReverseState();
  return {st.present, st.docked, st.system_controlled, st.plugin_active};
}
}  // namespace rex::ui::switch_saltynx
""",
    # sys-clk stays a strict no-op: never request or override console clocks.
    "include/rex/ui/switch_sysclk.h": """#pragma once
namespace rex::ui::switch_sysclk {
inline void SeguirModo(bool, bool) {}
}  // namespace rex::ui::switch_sysclk
""",
    "include/rex/r3hd_save_history.h": (Path(__file__).resolve().parent / "app/save_history.h").read_text(encoding="utf-8"),
    "include/rex/r3hd_start_guard.h": (Path(__file__).resolve().parent / "app/start_guard.h").read_text(encoding="utf-8"),
    "src/ui/switch_has_none.cpp": """// What the console has none of: a DualSense speaker, and other programs to start (the settings page runs the PC's tools).
#include <cerrno>
#include <spawn.h>
#include <sys/wait.h>
#include <rex/r3hd_ds_speaker.h>
void r3hd_ds_speaker::Post(Request, int) {}
extern "C" {
int pipe(int*) { errno = ENOSYS; return -1; }
int posix_spawn(pid_t*, const char*, const posix_spawn_file_actions_t*, const posix_spawnattr_t*, char* const*, char* const*) { return ENOSYS; }
int posix_spawn_file_actions_init(posix_spawn_file_actions_t*) { return 0; }
int posix_spawn_file_actions_destroy(posix_spawn_file_actions_t*) { return 0; }
int posix_spawn_file_actions_addopen(posix_spawn_file_actions_t*, int, const char*, int, mode_t) { return ENOSYS; }
int posix_spawn_file_actions_adddup2(posix_spawn_file_actions_t*, int, int) { return ENOSYS; }
pid_t waitpid(pid_t, int*, int) { errno = ECHILD; return -1; }
}
""",
    "switch_compat/time.h": """// newlib has the monotonic clock, but not these two.
#pragma once
#include_next <time.h>
#include <errno.h>
#ifdef __cplusplus
extern "C" {
#endif
time_t timegm(struct tm*);  // in switch_libc_supplement.c
static inline int r3hd_clock_nanosleep(clockid_t clock, int flags, const struct timespec* wait, struct timespec* left) {
  (void)clock;
  if (flags) return EINVAL;  // only waits of a given length
  return nanosleep(wait, left) ? errno : 0;
}
#ifdef __cplusplus
}
#endif
#define clock_nanosleep r3hd_clock_nanosleep
""",
    "src/ui/switch_no_vulkan.c": """// Without Mesa's driver: every question for a Vulkan function is answered with "none", so the runtime starts, says so and ends.
#include <errno.h>
#include <malloc.h>
#include <stddef.h>
void* vkGetInstanceProcAddr(void* instance, const char* name) { (void)instance; (void)name; return NULL; }
void vkDestroyInstance(void* instance, const void* allocator) { (void)instance; (void)allocator; }
// FFmpeg asks for it; the driver brings one, the C library has none.
int posix_memalign(void** out, size_t alignment, size_t size) {
  void* p = memalign(alignment, size);
  if (!p) return ENOMEM;
  *out = p;
  return 0;
}
""",
}


def ffmpeg(sdk: Path) -> dict:
    """The platform layer's FFmpeg settings for the console, without the ones for another game's films."""
    out = {}
    for name in ("config.h", "config_switch_aarch64.h"):
        s = (sdk / "thirdparty/FFmpeg" / name).read_bytes().decode().replace("\r\n", "\n")
        out["thirdparty/FFmpeg/" + name] = re.sub(r"\n/\* NFSMW[^\n]*\n#include \"config_nfsmw_wmv3\.h\"", "\n", s)
    return out


def apply(sdk: Path, edits=EDITS, cuts=CUTS, new_files=NEW, sweeps=SWEEPS) -> int:
    texts = {}
    get = lambda name: texts.setdefault(name, (sdk / name).read_bytes().decode().replace("\r\n", "\n"))  # noqa: E731
    for name, old, new in edits:
        s = get(name)
        if s.count(old) != 1:
            sys.exit(f"{name}: {s.count(old)} places for {old[:70]!r}")
        texts[name] = s.replace(old, new)
    for name, first, after in cuts:
        s = get(name)
        i = s.find(first)
        j = s.find(after, i)
        if s.count(first) != 1 or j < 0:
            sys.exit(f"{name}: the part {first[:60]!r} is not there once")
        texts[name] = s[:i] + s[j:]
    for name, old, new, count in sweeps:
        s = get(name)
        if s.count(old) != count:
            sys.exit(f"{name}: {s.count(old)} places for {old!r}, not {count}")
        s = s.replace(old, new)
        texts[name] = s if "<rex/r3hd_card.h>" in s else "#include <rex/r3hd_card.h>\n" + s
    for name, s in {**texts, **new_files}.items():
        p = sdk / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.is_file() or p.read_bytes() != s.encode():
            p.write_bytes(s.encode())
    return len(edits) + len(cuts)


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "game":
        print("game: applied", apply(Path(args[1]), GAME, [], {}, []), "changes")
    elif len(args) == 1:
        sdk = Path(args[0])
        new = {**NEW, **ffmpeg(sdk)}
        print("runtime: applied", apply(sdk, new_files=new), "changes,", len(new), "new files")
    else:
        sys.exit(__doc__)
