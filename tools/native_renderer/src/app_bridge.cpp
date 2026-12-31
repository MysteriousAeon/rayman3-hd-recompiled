// See app_bridge.h.
#include "app_bridge.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <iterator>
#include <mutex>
#include <string>
#include <string_view>

#include <rex/cvar.h>
#include <rex/g6p210_aspect.h>
#include <rex/logging.h>
#include <rex/r3hd_live.h>
#include <rex/runtime.h>
#include <rex/system/gpu_plugin.h>
#include <rex/ui/imgui_drawer.h>
#include <rex/ui/immediate_drawer.h>
#include <rex/ui/presenter.h>
#include <rex/ui/window.h>
#include <rex/ui/windowed_app_context.h>
#ifndef _WIN32
#include <atomic>
#if defined(__ANDROID__)
#include <android/native_window.h>
#include <android/native_window_jni.h>
#include <condition_variable>
#include <SDL3/SDL.h>
#elif defined(__SWITCH__)
#include <switch.h>
#elif defined(__PS4__)
#include <ps4_vk_wsi.h>
#include <rex/graphics/graphics_system.h>
#include <rex/graphics/r3_null_graphics.h>
#else
#include <dlfcn.h>
#include <SDL3/SDL.h>
#endif
#endif

#include "renderer.h"
#include "title_shaders.h"

REXCVAR_DEFINE_STRING(r3hd_renderer, "xenos", "Plume", "Renderer: xenos = emulated GPU, plume = native renderer")
    .allowed({"xenos", "plume"})
    .lifecycle(rex::cvar::Lifecycle::kRequiresRestart);
REXCVAR_DEFINE_BOOL(plume_aa, true, "Plume", "Edge anti-aliasing (SMAA, HUD untouched)");
REXCVAR_DEFINE_INT32(plume_anisotropy, 16, "Plume", "Anisotropic filtering, 1 = off").range(1, 16);
REXCVAR_DEFINE_BOOL(plume_game_filtering, false, "Plume", "Texture filtering exactly as on the console");
REXCVAR_DEFINE_BOOL(plume_soft_particles, true, "Plume", "Soft particles");
REXCVAR_DEFINE_BOOL(plume_shadows, true, "Plume", "Character shadows");
REXCVAR_DEFINE_INT32(plume_ao, 0, "Plume", "Ambient occlusion: 0 = off, 1 = medium, 2 = high, 3 = baked").range(0, 3);
REXCVAR_DEFINE_INT32(plume_ao_strength, 55, "Plume", "Ambient occlusion: strength in percent (55 = normal)").range(0, 200);
REXCVAR_DEFINE_BOOL(plume_ao_characters, false, "Plume", "Real-time ambient occlusion on characters too");
REXCVAR_DEFINE_BOOL(plume_gamma, true, "Plume", "The game's gamma curve");
REXCVAR_DEFINE_BOOL(plume_vsync, true, "Plume", "V-Sync");
REXCVAR_DEFINE_INT32(plume_resolution_scale, 1, "Plume", "3D resolution: 1280x720 times N, 0 = window size").range(0, 8);
REXCVAR_DEFINE_INT32(plume_resolution_percent, 100, "Plume", "3D resolution: percent of the value above").range(50, 200);

namespace r3port {

bool g_plumeOn = false;

bool DebugMode() {
  static const bool on = [] {
    const char* v = std::getenv("R3HD_NATIVE_DEBUG");
    return v && v[0] == '1';
  }();
  return on;
}

namespace {

constexpr const char* kSettings[] = {"plume_aa",      "plume_anisotropy", "plume_game_filtering", "plume_soft_particles",
                                     "plume_shadows", "plume_gamma",      "plume_vsync",          "plume_resolution_scale",
                                     "plume_ao",      "plume_ao_strength", "plume_ao_characters",  "plume_resolution_percent"};
// The settings above that are numbers; the others are switches.
constexpr const char* kNumbers[] = {"plume_anisotropy", "plume_resolution_scale", "plume_ao", "plume_ao_strength",
                                    "plume_resolution_percent"};

int ParseValue(std::string_view v) {
  if (v == "true") return 1;
  if (v == "false") return 0;
  return std::atoi(std::string(v).c_str());
}

int CurrentValue(std::string_view n) {
  if (n == "plume_aa") return REXCVAR_GET(plume_aa);
  if (n == "plume_anisotropy") return REXCVAR_GET(plume_anisotropy);
  if (n == "plume_game_filtering") return REXCVAR_GET(plume_game_filtering);
  if (n == "plume_soft_particles") return REXCVAR_GET(plume_soft_particles);
  if (n == "plume_shadows") return REXCVAR_GET(plume_shadows);
  if (n == "plume_ao") return REXCVAR_GET(plume_ao);
  if (n == "plume_ao_strength") return REXCVAR_GET(plume_ao_strength);
  if (n == "plume_ao_characters") return REXCVAR_GET(plume_ao_characters);
  if (n == "plume_resolution_percent") return REXCVAR_GET(plume_resolution_percent);
  if (n == "plume_gamma") return REXCVAR_GET(plume_gamma);
  if (n == "plume_vsync") return REXCVAR_GET(plume_vsync);
  return REXCVAR_GET(plume_resolution_scale);
}

// Values of the settings in config/settings/registry.json.
constexpr const char* kAoLevels[] = {"off", "medium", "high", "baked"};  // ambient_occlusion -> plume_ao
constexpr int kAoNormal = 55, kAoStrong = 100;  // occlusion_strength -> plume_ao_strength

void ApplySetting(const char* name, int value) {
  SetSetting(name, value);  // so that the settings overlay of the runtime shows it
  r3plume::SetHostOption(name, value);
}

// render_scale: auto, 1, 1.5, 2 or 3. UI thread, and Configure before it.
std::string g_renderScale;
void ApplyRenderScale(const std::string& value) {
  g_renderScale = value;
  if (value == "auto") {
    r3plume::SetHostOption("plume_resolution_auto", 1);
    return;
  }
  ApplySetting("plume_resolution_scale", std::clamp(std::atoi(value.c_str()), 1, 8));
  r3plume::SetHostOption("plume_resolution_1080", value == "1.5");
}

void ApplyAmbientOcclusion(const std::string& value) {
  const auto it = std::find(std::begin(kAoLevels), std::end(kAoLevels), value);
  ApplySetting("plume_ao", it == std::end(kAoLevels) ? 0 : int(it - std::begin(kAoLevels)));
}

struct RecTexture final : rex::ui::ImmediateTexture {
  RecTexture(uint32_t w, uint32_t h) : ImmediateTexture(w, h) {}
  std::shared_ptr<OverlayTexture> data;
};

// Does not draw but records the ImGui draw list; the renderer thread executes it.
class RecDrawer final : public rex::ui::ImmediateDrawer {
 public:
  std::unique_ptr<rex::ui::ImmediateTexture> CreateTexture(uint32_t width, uint32_t height,
                                                           rex::ui::ImmediateTextureFilter, bool,
                                                           const uint8_t* data) override {
    if (!width || !height) return nullptr;
    auto t = std::make_unique<RecTexture>(width, height);
    t->data = std::make_shared<OverlayTexture>();
    t->data->id = ++next_id_;
    t->data->width = width;
    t->data->height = height;
    t->data->rgba.resize(size_t(width) * height * 4);
    if (data) std::memcpy(t->data->rgba.data(), data, t->data->rgba.size());
    return t;
  }

  void Begin(rex::ui::UIDrawContext& context, float width, float height) override {
    ImmediateDrawer::Begin(context, width, height);
    frame_ = std::make_shared<OverlayFrame>();
    frame_->pixelW = context.render_target_width();
    frame_->pixelH = context.render_target_height();
    frame_->width = width > 0 ? width : float(frame_->pixelW);
    frame_->height = height > 0 ? height : float(frame_->pixelH);
  }

  void BeginDrawBatch(const rex::ui::ImmediateDrawBatch& batch) override {
    static_assert(sizeof(OverlayVertex) == sizeof(rex::ui::ImmediateVertex));
    batch_ = batch;
    base_ = uint32_t(frame_->vertices.size());
    const auto* v = reinterpret_cast<const OverlayVertex*>(batch.vertices);
    frame_->vertices.insert(frame_->vertices.end(), v, v + batch.vertex_count);
  }

  void Draw(const rex::ui::ImmediateDraw& draw) override {
    if (draw.primitive_type != rex::ui::ImmediatePrimitiveType::kTriangles || draw.count <= 0) return;
    OverlayItem item;
    const float sx = float(frame_->pixelW) / frame_->width, sy = float(frame_->pixelH) / frame_->height;
    item.clip[2] = int32_t(frame_->pixelW);
    item.clip[3] = int32_t(frame_->pixelH);
    if (draw.scissor) {
      item.clip[0] = std::max(0, int32_t(draw.scissor_left * sx));
      item.clip[1] = std::max(0, int32_t(draw.scissor_top * sy));
      item.clip[2] = std::min(item.clip[2], int32_t(draw.scissor_right * sx + 0.5f));
      item.clip[3] = std::min(item.clip[3], int32_t(draw.scissor_bottom * sy + 0.5f));
      if (item.clip[2] <= item.clip[0] || item.clip[3] <= item.clip[1]) return;
    }
    item.firstIndex = uint32_t(frame_->indices.size());
    item.indexCount = uint32_t(draw.count);
    for (int i = 0; i < draw.count; ++i) {
      const int at = draw.index_offset + i;
      if (batch_.indices && at >= batch_.index_count) return;
      frame_->indices.push_back(base_ + uint32_t(draw.base_vertex) + (batch_.indices ? batch_.indices[at] : uint32_t(at)));
    }
    if (draw.texture) item.texture = static_cast<RecTexture*>(draw.texture)->data;
    frame_->items.push_back(std::move(item));
  }

  void EndDrawBatch() override { batch_ = {}; }

  std::shared_ptr<OverlayFrame> Take() { return std::move(frame_); }

 private:
  uint64_t next_id_ = 0;
  uint32_t base_ = 0;
  rex::ui::ImmediateDrawBatch batch_{};
  std::shared_ptr<OverlayFrame> frame_;
};

// Only the UI thread changes these (under the lock); the renderer thread reads them under the lock.
std::mutex g_mu;
rex::ui::Window* g_window = nullptr;
rex::ui::WindowedAppContext* g_context = nullptr;
rex::ui::ImGuiDrawer* g_imgui = nullptr;
RecDrawer* g_drawer = nullptr;
void* g_hwnd = nullptr;
bool g_requested = false;
std::chrono::steady_clock::time_point g_requestedAt{};
std::shared_ptr<const OverlayFrame> g_latest;

#ifndef _WIN32
LinuxWindow g_native;
#if !defined(__SWITCH__) && !defined(__PS4__)
SDL_Window* g_sdlWindow = nullptr;
#endif
std::atomic<float> g_refreshRate{0.0f};

void ReadRefreshRate() {  // UI thread
#if defined(__SWITCH__) || defined(__PS4__)
  g_refreshRate = 60.0f;
#else
  const SDL_DisplayMode* mode = g_sdlWindow ? SDL_GetCurrentDisplayMode(SDL_GetDisplayForWindow(g_sdlWindow)) : nullptr;
  g_refreshRate = mode ? mode->refresh_rate : 0.0f;
#endif
}

#endif

#ifdef __ANDROID__
std::mutex g_awayMu;
std::condition_variable g_awayChanged;
bool g_away = false, g_surfaceHeld = false;

// SDL calls this on its main thread while it handles onPause and onResume. The window goes away right after onPause, so
// this waits (never long) until the renderer has let go of it.
bool SDLCALL OnAppEvent(void*, SDL_Event* event) {
  const bool leave = event->type == SDL_EVENT_WILL_ENTER_BACKGROUND || event->type == SDL_EVENT_WINDOW_MINIMIZED;
  const bool enter = event->type == SDL_EVENT_DID_ENTER_FOREGROUND || event->type == SDL_EVENT_WINDOW_RESTORED;
  const bool end = event->type == SDL_EVENT_TERMINATING;
  if (!leave && !enter && !end) return true;
  std::unique_lock<std::mutex> l(g_awayMu);
  if (g_away == leave) return true;
  g_away = leave;
  g_awayChanged.notify_all();
  if (leave && !g_awayChanged.wait_for(l, std::chrono::milliseconds(1000), [] { return !g_surfaceHeld; }))
    REXLOG_WARN("R3PLUME surface still in use when the app went to the background");
  return true;
}
#endif

void BuildOverlay() {  // UI thread
#ifndef _WIN32
  if (static int n = 0; n++ % 256 == 0) ReadRefreshRate();  // the window can move to another screen
#endif
  std::shared_ptr<OverlayFrame> frame;
  if (g_imgui && g_drawer && g_window) {
    g_drawer->Take();
    uint32_t w = g_window->GetActualPhysicalWidth(), h = g_window->GetActualPhysicalHeight();
#if defined(__PS4__)
    if (!w || !h) { w = 1920; h = 1080; }
#endif
    if (w && h) {
      rex::ui::AppUIDrawContext context(w, h);
      g_imgui->Draw(context);
      if (g_drawer) frame = g_drawer->Take();
      if (frame && frame->items.empty()) frame.reset();
    }
  }
  std::lock_guard<std::mutex> l(g_mu);
  g_latest = std::move(frame);
  g_requested = false;
}

std::filesystem::path g_latchPath;
std::atomic<bool> g_firstPresented{false};

std::string g_packId = "built-in";

void WriteLatch(const char* reason) {
  if (g_latchPath.empty()) return;
  std::error_code ec;
  std::filesystem::create_directories(g_latchPath.parent_path(), ec);
  if (std::FILE* f = std::fopen(g_latchPath.string().c_str(), "wb")) {
    const std::string mark = r3plume::FailureMark(reason ? reason : "", g_packId, R3HD_NATIVE_BUILD_REV);
    std::fwrite(mark.data(), 1, mark.size(), f);
    std::fclose(f);
  }
}

bool ReadLatch(std::string& mark) {  // false: there is none
  if (g_latchPath.empty()) return false;
  std::FILE* f = std::fopen(g_latchPath.string().c_str(), "rb");
  if (!f) return false;
  char buf[1024] = {};
  const size_t n = std::fread(buf, 1, sizeof(buf), f);
  std::fclose(f);
  mark.assign(buf, n);
  return true;
}

}  // namespace

#if defined(__SWITCH__)
extern "C" __attribute__((weak)) void R3hdReportFlush(void);
#endif

void FlushPlumeLog() {
  std::fflush(stderr);
#if defined(__SWITCH__)
  if (R3hdReportFlush) R3hdReportFlush();
#endif
}

void ArmPlumeInitLatch() {
  if (!g_firstPresented.load(std::memory_order_acquire)) {
    WriteLatch("init_in_progress");
  }
}

void MarkPlumePresented() {
  if (g_firstPresented.exchange(true, std::memory_order_acq_rel)) return;
  if (!g_latchPath.empty()) {
    std::error_code ec;
    std::filesystem::remove(g_latchPath, ec);
  }
}

void RecordPlumeFailure(const char* reason) {
  WriteLatch(reason);
  FlushPlumeLog();
}

void Configure(rex::RuntimeConfig& config) {
  std::string renderer = REXCVAR_GET(r3hd_renderer);
  if (const char* env = std::getenv("R3HD_RENDERER"); env && *env && !rex::cvar::HasNonDefaultValue("r3hd_renderer"))
    renderer = env;
  if (renderer != "plume" || config.graphics) {
    REXLOG_INFO("R3PLUME renderer=xenos");
    return;
  }
  const std::filesystem::path cache_dir(REXCVAR_GET(cache_root));
  if (!cache_dir.empty()) g_latchPath = cache_dir / "plume_failed.flag";
#if !defined(R3NR_EMBED_TITLE_SHADERS)
  {  // The whole file is checked here: after this the emulated renderer is no longer there for this start.
    const char* env_pack = std::getenv("R3HD_NATIVE_SHADERS");
    const std::filesystem::path pack_path = env_pack && *env_pack  ? std::filesystem::path(env_pack)
                                            : !cache_dir.empty()   ? cache_dir / "native_renderer_shaders.bin"
                                                                   : std::filesystem::path();
    r3plume::SetPackPath(pack_path);
    const r3plume::ShaderPack& pack = r3plume::Pack();
    if (!pack.problem.empty()) {
      REXLOG_WARN("R3PLUME fallback=xenos reason=\"shader_pack_{}\" path=\"{}\": {}", pack.problem, pack_path.string(),
                  r3plume::PackAdvice(pack.problem));
      REXLOG_INFO("R3PLUME renderer=xenos");
      return;
    }
    g_packId = pack.id;
    REXLOG_INFO("R3PLUME shader_pack=ok shaders={} id={}", pack.shaders.size(), pack.id);
  }
#endif
  const char* retry = std::getenv("R3HD_PLUME_RETRY");
  if (std::string mark; ReadLatch(mark) && !(retry && retry[0] == '1')) {
    const std::string why = mark.substr(0, mark.find_first_of("\r\n"));
    if (r3plume::FailureMarkApplies(mark, g_packId, R3HD_NATIVE_BUILD_REV)) {
      REXLOG_WARN("R3PLUME fallback=xenos reason=\"previous_failure: {}\" latch=\"{}\" (delete latch or set R3HD_RENDERER=xenos)",
                  why, g_latchPath.string());
      REXLOG_INFO("R3PLUME renderer=xenos");
      return;
    }
    REXLOG_INFO("R3PLUME latch=outdated reason=\"{}\": another graphics file or program, one new try", why);
  }
#if defined(__PS4__)
  config.graphics.reset(rex::graphics::CreateNullGraphicsSystem());
#else
  config.graphics = rex::system::LoadGpuPlugin("xenos", "null");
#endif
  if (!config.graphics) {
    REXLOG_ERROR("R3PLUME fallback=xenos reason=\"null_gpu_unavailable\"");
    REXLOG_INFO("R3PLUME renderer=xenos");
    return;
  }
  WriteLatch("incomplete_startup");
  for (const char* name : kSettings) {
    if (rex::cvar::HasNonDefaultValue(name)) r3plume::SetHostOption(name, CurrentValue(name));
    rex::cvar::RegisterChangeCallback(
        name, [](std::string_view n, std::string_view v) { r3plume::SetHostOption(n, ParseValue(v)); });
  }
  // "V-Sync" and "Rendering resolution" of PC Settings are applied by the emulated renderer's own code, so play.ps1
  // passes them to the native one separately. "Ambient Occlusion" exists only here.
  if (const char* v = std::getenv("R3HD_NATIVE_VSYNC"); v && *v) {
    ApplySetting("plume_vsync", std::strcmp(v, "off") != 0);
  }
  if (const char* v = std::getenv("R3HD_NATIVE_SCALE"); v && *v) ApplyRenderScale(v);
  else g_renderScale = std::to_string(REXCVAR_GET(plume_resolution_scale));
  if (const char* v = std::getenv("R3HD_NATIVE_SCALE_PERCENT"); v && *v) SetLiveSetting("resolution_percent", v);
  // G6-P336: Map canonical HD+ / Vanilla profile env vars (R3HD_EDGE_SMOOTHING, R3HD_TEXTURE_FILTER)
  // into Plume renderer settings when explicit R3HD_NATIVE_* overrides are absent, so Switch/Android/PC
  // profile choices behave consistently across Xenos and Plume.
  if (const char* v = std::getenv("R3HD_NATIVE_AA"); v && *v) {
    SetLiveSetting("antialiasing", v);
  } else if (const char* es = std::getenv("R3HD_EDGE_SMOOTHING"); es && *es) {
    const bool aa_on = std::strcmp(es, "none") != 0 && std::strcmp(es, "off") != 0;
    ApplySetting("plume_aa", aa_on ? 1 : 0);
  }
  if (const char* v = std::getenv("R3HD_NATIVE_FILTERING"); v && *v) {
    SetLiveSetting("texture_filtering", v);
  } else if (const char* tf = std::getenv("R3HD_TEXTURE_FILTER"); tf && *tf) {
    if (std::strcmp(tf, "original") == 0) {
      ApplySetting("plume_game_filtering", 1);
      ApplySetting("plume_anisotropy", 1);
    } else if (std::strcmp(tf, "trilinear") == 0) {
      ApplySetting("plume_game_filtering", 0);
      ApplySetting("plume_anisotropy", 1);
    } else if (std::strcmp(tf, "aniso4") == 0) {
      ApplySetting("plume_game_filtering", 0);
      ApplySetting("plume_anisotropy", 4);
    } else if (std::strcmp(tf, "aniso8") == 0) {
      ApplySetting("plume_game_filtering", 0);
      ApplySetting("plume_anisotropy", 8);
    } else if (std::strcmp(tf, "aniso16") == 0) {
      ApplySetting("plume_game_filtering", 0);
      ApplySetting("plume_anisotropy", 16);
    }
  }
  if (const char* v = std::getenv("R3HD_NATIVE_AO"); v && *v) ApplyAmbientOcclusion(v);
  if (const char* v = std::getenv("R3HD_NATIVE_AO_STRENGTH"); v && *v) SetLiveSetting("occlusion_strength", v);
  if (const char* v = std::getenv("R3HD_NATIVE_AO_CHARACTERS"); v && *v) SetLiveSetting("occlusion_characters", v);
  g_plumeOn = true;
  REXLOG_INFO("R3PLUME hdplus_settings aa={} game_filter={} aniso={} scale={} vsync={} edge_env={} filter_env={}",
              REXCVAR_GET(plume_aa) ? 1 : 0, REXCVAR_GET(plume_game_filtering) ? 1 : 0,
              REXCVAR_GET(plume_anisotropy), g_renderScale, REXCVAR_GET(plume_vsync) ? 1 : 0,
              std::getenv("R3HD_EDGE_SMOOTHING") ? std::getenv("R3HD_EDGE_SMOOTHING") : "unset",
              std::getenv("R3HD_TEXTURE_FILTER") ? std::getenv("R3HD_TEXTURE_FILTER") : "unset");
  REXLOG_WARN("R3PLUME renderer=plume (native, no GPU emulation)");
}

std::unique_ptr<rex::ui::ImmediateDrawer> CreateDrawer(rex::ui::Window* window, rex::ui::WindowedAppContext& context) {
  if (!g_plumeOn || !window) return nullptr;
  auto drawer = std::make_unique<RecDrawer>();
  std::lock_guard<std::mutex> l(g_mu);
  g_window = window;
  g_context = &context;
  g_drawer = drawer.get();
#ifdef _WIN32
  g_hwnd = window->GetNativeWindowHandle();
#elif defined(__ANDROID__)
  g_sdlWindow = static_cast<SDL_Window*>(window->GetNativeWindowHandle());
  const SDL_PropertiesID p = g_sdlWindow ? SDL_GetWindowProperties(g_sdlWindow) : 0;
  g_hwnd = p ? SDL_GetPointerProperty(p, SDL_PROP_WINDOW_ANDROID_WINDOW_POINTER, nullptr) : nullptr;
  ReadRefreshRate();
  if (!g_hwnd) REXLOG_ERROR("R3PLUME no ANativeWindow");
  static const bool watching = SDL_AddEventWatch(OnAppEvent, nullptr);
  if (!watching) REXLOG_ERROR("R3PLUME no event watch: {}", SDL_GetError());
#elif defined(__SWITCH__)
  g_hwnd = nwindowGetDefault();
  ReadRefreshRate();
  if (!g_hwnd) REXLOG_ERROR("R3PLUME no Switch NWindow");
#elif defined(__PS4__)
  g_hwnd = &g_native;
  ReadRefreshRate();
#else
  g_sdlWindow = static_cast<SDL_Window*>(window->GetNativeWindowHandle());  // sdk_patch.py
  const SDL_PropertiesID p = SDL_GetWindowProperties(g_sdlWindow);
  g_native.waylandDisplay = SDL_GetPointerProperty(p, SDL_PROP_WINDOW_WAYLAND_DISPLAY_POINTER, nullptr);
  g_native.waylandSurface = SDL_GetPointerProperty(p, SDL_PROP_WINDOW_WAYLAND_SURFACE_POINTER, nullptr);
  if (void* display = SDL_GetPointerProperty(p, SDL_PROP_WINDOW_X11_DISPLAY_POINTER, nullptr)) {
    // From libX11-xcb, which the runtime has loaded: this program does not need a library of the desktop by itself.
    const auto connection = reinterpret_cast<void* (*)(void*)>(dlsym(RTLD_DEFAULT, "XGetXCBConnection"));
    g_native.xcbConnection = connection ? connection(display) : nullptr;
    g_native.xcbWindow = uint32_t(SDL_GetNumberProperty(p, SDL_PROP_WINDOW_X11_WINDOW_NUMBER, 0));
  }
  ReadRefreshRate();
  if (g_native.waylandSurface || (g_native.xcbConnection && g_native.xcbWindow)) g_hwnd = &g_native;
  else REXLOG_ERROR("R3PLUME no X11 or Wayland window");
#endif
  return drawer;
}

void AttachOverlays(rex::ui::ImGuiDrawer* drawer) {
  std::lock_guard<std::mutex> l(g_mu);
  g_imgui = g_drawer ? drawer : nullptr;
}

std::map<std::string, std::string> LiveSettings() {
  if (!g_plumeOn) return {};
  std::map<std::string, std::string> out;
  out["ambient_occlusion"] = kAoLevels[std::clamp(REXCVAR_GET(plume_ao), 0, 3)];
  out["occlusion_strength"] = REXCVAR_GET(plume_ao_strength) >= kAoStrong ? "strong" : "normal";
  out["occlusion_characters"] = REXCVAR_GET(plume_ao_characters) ? "on" : "off";
  out["antialiasing"] = REXCVAR_GET(plume_aa) ? "on" : "off";
  out["texture_filtering"] = REXCVAR_GET(plume_game_filtering) ? "original" : "anisotropic";
  out["render_scale"] = g_renderScale;
  out["resolution_percent"] = std::to_string(REXCVAR_GET(plume_resolution_percent));
  return out;
}

void SetLiveSetting(const std::string& key, const std::string& value) {
  if (key == "ambient_occlusion") ApplyAmbientOcclusion(value);
  else if (key == "occlusion_strength") ApplySetting("plume_ao_strength", value == "strong" ? kAoStrong : kAoNormal);
  else if (key == "occlusion_characters") ApplySetting("plume_ao_characters", value == "on");
  else if (key == "antialiasing") ApplySetting("plume_aa", value != "off");
  else if (key == "texture_filtering") ApplySetting("plume_game_filtering", value == "original");
  else if (key == "render_scale") ApplyRenderScale(value);
  else if (key == "resolution_percent") ApplySetting("plume_resolution_percent", std::clamp(std::atoi(value.c_str()), 50, 200));
}

bool ApplyPresentation(bool vsync) {
  if (!g_plumeOn) return false;
  r3hd_live::NextPresentEpoch();  // the title's frame pacing and the vblank thread take the new choice at the next frame
  const bool generate = !r3hd_live::Env("R3HD_EXP_FRAMEGEN").text().empty();
  r3hd_live::Env("R3HD_DISPLAY_VSYNC");  // the other names of the choice; their readers belong to the emulated renderer
  r3hd_live::Env("R3HD_EXP_FRAMEGEN_OUTPUT_FPS");
  r3plume::SetHostOption("plume_frame_generation", generate);
  ApplySetting("plume_vsync", vsync || generate);
  REXLOG_INFO("R3PLUME presentation vsync={} frame_generation={}", vsync || generate, generate);
  return true;
}

std::filesystem::path GameFolder() {
  const rex::Runtime* runtime = rex::Runtime::instance();
  return runtime ? runtime->game_data_root() : std::filesystem::path();
}

void Shutdown() {
  std::lock_guard<std::mutex> l(g_mu);
  g_imgui = nullptr;
  g_drawer = nullptr;
  g_context = nullptr;
  g_window = nullptr;
  g_latest.reset();
}

void* GameWindow() {
  std::lock_guard<std::mutex> l(g_mu);
  return g_hwnd;
}

#ifndef _WIN32
LinuxWindow NativeWindow() {
  std::lock_guard<std::mutex> l(g_mu);
  return g_native;
}

bool WindowPixels(uint32_t& width, uint32_t& height) {
#if defined(__PS4__)
  width = 1920;
  height = 1080;
  return true;
#else
  std::lock_guard<std::mutex> l(g_mu);
  if (!g_window) return false;
  width = g_window->GetActualPhysicalWidth();
  height = g_window->GetActualPhysicalHeight();
  return true;
#endif
}

float RefreshRate() { return g_refreshRate; }

#ifdef __ANDROID__
void* AcquireSurface() {
  // From Java's Surface, not from SDL's property: that one keeps its old pointer after the window is gone.
  auto* env = static_cast<JNIEnv*>(SDL_GetAndroidJNIEnv());
  auto activity = env ? static_cast<jobject>(SDL_GetAndroidActivity()) : nullptr;
  if (!activity) return nullptr;
  ANativeWindow* window = nullptr;
  jclass type = env->GetObjectClass(activity);
  static const jmethodID get = env->GetStaticMethodID(type, "getNativeSurface", "()Landroid/view/Surface;");
  if (get) {
    if (jobject surface = env->CallStaticObjectMethod(type, get)) {
      window = ANativeWindow_fromSurface(env, surface);
      env->DeleteLocalRef(surface);
    }
  }
  if (env->ExceptionCheck()) env->ExceptionClear();
  env->DeleteLocalRef(type);
  env->DeleteLocalRef(activity);
  if (window) {
    std::lock_guard<std::mutex> l(g_awayMu);
    if (g_away) {  // gone again in between
      ANativeWindow_release(window);
      return nullptr;
    }
    g_surfaceHeld = true;
  }
  return window;
}

void ReleaseSurface(void* window) {
  if (window) ANativeWindow_release(static_cast<ANativeWindow*>(window));
}

bool Away() {
  std::lock_guard<std::mutex> l(g_awayMu);
  return g_away;
}

void SurfaceGivenBack() {
  std::lock_guard<std::mutex> l(g_awayMu);
  g_surfaceHeld = false;
  g_awayChanged.notify_all();
}

void WaitWhileAway() {
  std::unique_lock<std::mutex> l(g_awayMu);
  g_awayChanged.wait(l, [] { return !g_away; });
}
#endif

bool KeyHeld(int key) {
#if defined(__SWITCH__) || defined(__PS4__)
  (void)key;
  return false;
#else
  std::lock_guard<std::mutex> l(g_mu);
  if (!g_window || !g_window->HasFocus()) return false;
  int count = 0;
  const bool* held = SDL_GetKeyboardState(&count);
  const SDL_Scancode code = key == 0x11 ? SDL_SCANCODE_LCTRL : key == 0x78 ? SDL_SCANCODE_F9
                            : key >= 'A' && key <= 'Z' ? SDL_Scancode(SDL_SCANCODE_A + key - 'A') : SDL_SCANCODE_UNKNOWN;
  return held && code < count && (held[code] || (key == 0x11 && held[SDL_SCANCODE_RCTRL]));
#endif
}
#endif

void SetSurface(uint32_t width, uint32_t height) { R3HDAspectUpdateSurface(width, height); }

float AspectY() { return R3HDAspectProjectionYScale(); }

float AspectWide() { return R3HDAspectWide(); }

float SurfaceAspectY(uint32_t width, uint32_t height) {
  static const g6p210::Mode mode = g6p210::ParseMode(std::getenv("R3HD_ASPECT_RATIO"));
  return g6p210::ComputeYScale(mode, width, height, false);
}

bool SetSetting(const char* name, int value) {
  const bool number = std::any_of(std::begin(kNumbers), std::end(kNumbers), [&](const char* n) { return !std::strcmp(name, n); });
  return rex::cvar::SetFlagByName(name, number ? std::to_string(value) : std::string(value ? "true" : "false"));
}

std::shared_ptr<const OverlayFrame> Overlay() {
  std::lock_guard<std::mutex> l(g_mu);
  const auto now = std::chrono::steady_clock::now();
  if (g_context && g_imgui && !g_requested && now - g_requestedAt >= std::chrono::milliseconds(8)) {
    g_requestedAt = now;
    g_requested = g_context->CallInUIThreadDeferred(BuildOverlay);
  }
  return g_latest;
}

}  // namespace r3port
