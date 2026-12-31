// The native renderer and the application: choice of the renderer, game window, settings and ImGui overlays. The
// application (tools/m2_host/r3hd_app.h) only calls the functions of the first part.
#pragma once

#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace rex {
struct RuntimeConfig;
namespace ui {
class ImGuiDrawer;
class ImmediateDrawer;
class Window;
class WindowedAppContext;
}  // namespace ui
}  // namespace rex

// In the log and in the mark of a failed start: raise it for every package that goes to somebody.
#ifdef __PS4__
#define R3HD_NATIVE_BUILD_REV "ps4-test1"
#else
#define R3HD_NATIVE_BUILD_REV "v2.0.0"
#endif

namespace r3port {

// --- application (UI thread) ---
// OnPreSetup: with r3hd_renderer=plume the emulated GPU is replaced by the null backend. Without it (the default)
// nothing changes.
void Configure(rex::RuntimeConfig& config);
// OnCreateImmediateDrawer: nullptr when the emulated GPU draws.
std::unique_ptr<rex::ui::ImmediateDrawer> CreateDrawer(rex::ui::Window* window, rex::ui::WindowedAppContext& context);
void AttachOverlays(rex::ui::ImGuiDrawer* drawer);  // OnCreateDialogs
// PC Settings (F4): the settings of config/settings/registry.json that this renderer changes while the game runs, with
// their current values. Empty when the emulated GPU draws.
std::map<std::string, std::string> LiveSettings();
void SetLiveSetting(const std::string& key, const std::string& value);
// A new choice of V-Sync, frame rate limit or Frame Generation is in the table of rex/r3hd_live.h: take it. Frame
// Generation always has V-Sync here, because it needs it for an even pace. False when the emulated GPU draws.
bool ApplyPresentation(bool vsync);
void Shutdown();  // OnShutdown, before the window and the overlays are destroyed

// --- hooks and renderer (any thread) ---
extern bool g_plumeOn;
void ArmPlumeInitLatch();
void MarkPlumePresented();
void RecordPlumeFailure(const char* reason);
void FlushPlumeLog();
void* GameWindow();  // HWND on Windows; on Linux only a mark that the window exists
// Linux: the window for the swap chain, its size in pixels (false = the window was destroyed) and the keys held down.
struct LinuxWindow {
  void* xcbConnection = nullptr;  // xcb_connection_t*
  uint32_t xcbWindow = 0;
  void* waylandDisplay = nullptr;  // wl_display*
  void* waylandSurface = nullptr;  // wl_surface*
};
LinuxWindow NativeWindow();
bool WindowPixels(uint32_t& width, uint32_t& height);
float RefreshRate();  // Hz, 0 = unknown
#ifdef __ANDROID__
// Android takes the window away while the app is not in front and gives it another one afterwards. AcquireSurface: the
// ANativeWindow of this moment with a reference of its own (ReleaseSurface), nullptr = there is none now.
void* AcquireSurface();
void ReleaseSurface(void* window);
bool Away();                  // the app is not in front
void SurfaceGivenBack();      // the renderer has let go of the window: Android's event may go on
void WaitWhileAway();         // returns when the app is in front again
#endif
bool KeyHeld(int key);  // virtual key code of Ctrl, F9 or a letter
std::filesystem::path GameFolder();  // the extracted game
// R3HD_NATIVE_DEBUG=1: shortcuts (Ctrl + letter), F9 capture and performance log.
bool DebugMode();
// 16:10 (D-437): the size of the window comes from the renderer instead of the presenter. AspectY: y scale for the
// current frame (1 = 16:9 and movies); SurfaceAspectY: for a window size alone.
void SetSurface(uint32_t width, uint32_t height);
float AspectY();
float AspectWide();
float SurfaceAspectY(uint32_t width, uint32_t height);
bool SetSetting(const char* name, int value);  // through the cvar, so that the settings overlay shows the same value

// The overlays of the runtime (F3, F4, F7, console, notifications, PC Settings): recorded on the UI thread, drawn by
// the renderer on top of the frame.
struct OverlayVertex {  // layout of ImDrawVert
  float x, y, u, v;
  uint32_t color;
};
struct OverlayTexture {
  uint64_t id = 0;
  uint32_t width = 0, height = 0;
  std::vector<uint8_t> rgba;
};
struct OverlayItem {
  uint32_t firstIndex = 0, indexCount = 0;
  std::shared_ptr<const OverlayTexture> texture;
  int32_t clip[4] = {};  // window pixels: left, top, right, bottom
};
struct OverlayFrame {
  float width = 0, height = 0;  // coordinates of ImGui
  uint32_t pixelW = 0, pixelH = 0;  // window pixels
  std::vector<OverlayVertex> vertices;
  std::vector<uint32_t> indices;
  std::vector<OverlayItem> items;
};
// The latest finished picture (nullptr = nothing to draw); orders the next one, at most every 8 ms.
std::shared_ptr<const OverlayFrame> Overlay();

}  // namespace r3port
