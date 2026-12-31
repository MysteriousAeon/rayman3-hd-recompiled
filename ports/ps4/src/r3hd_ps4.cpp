// Rayman 3 HD Recompiled — PS4 runtime configuration for ps4-kit.
#include <cstdlib>
#include <sys/stat.h>

#include <ps4_kit.h>
#include <ps4_kit_diag.h>
#include <ps4_vk_wsi.h>

PS4_DIAG_DATA_DIR("/data/R3HD");

__attribute__((constructor(101))) static void r3hd_ps4_early_env() {
  mkdir("/data/R3HD", 0777);
  mkdir("/data/R3HD/mesa_cache_c24", 0777);
  setenv("MESA_SHADER_CACHE_DIR", "/data/R3HD/mesa_cache_c24", 1);
  // True native 1080p (1.5x) for locked 60 FPS (~1.9 ms GPU busy) and clean textures.
  // (v02.72 at 1440p + real-time High AO hit 17.8-18.7 ms -> 30 FPS; v02.73 baked AO blackened textures.)
  setenv("R3HD_NATIVE_SCALE", "1.5", 1);
  setenv("R3HD_NATIVE_SOFT_DEPTH_COPY", "1", 1);
  setenv("R3HD_NATIVE_AO", "off", 1);
  setenv("R3HD_NATIVE_AO_STRENGTH", "normal", 1);
  setenv("R3HD_NATIVE_AO_CHARACTERS", "off", 1);
  // Upstream v2.0.0 HD+ fixes & enhancements (all renderer + verified bundle read overlays):
  setenv("R3HD_EDGE_SMOOTHING", "smaa", 1);
  setenv("R3HD_TEXTURE_FILTER", "aniso16", 1);
  setenv("R3HD_NATIVE_AA", "smaa", 1);
  setenv("R3HD_NATIVE_FILTERING", "sharp", 1);
  setenv("R3HD_RED_CORRECTION", "bypass", 1);
  setenv("R3HD_LIT_UV_SCROLL", "applied", 1);
  setenv("R3HD_LAYER_COORDS", "separate", 1);
  setenv("R3HD_TEXTURE_ORIENT", "corrected", 1);
  setenv("R3HD_BEAM_COLOR", "restored", 1);
  setenv("R3HD_LOCKON_COLOR", "restored", 1);
  setenv("R3HD_CROWN_CUTOUT", "cutout", 1);
  setenv("R3HD_SKY_CLEAR", "background", 1);
  setenv("R3HD_COMBO_CLOSE", "delayed", 1);
  setenv("R3HD_POWER_SWIRL", "restored", 1);
  // G6-P218 seamless loops with carry_frame_/stream_end_/R3HDXmaSplice in r3hd-ps4-sdk.
  setenv("R3HD_SEAMLESS_LOOPS", "seamless", 1);
  // Minimal Mesa/ACO flags needed for clean GCN2/Liverpool rendering at full speed:
  setenv("RADV_DEBUG", "nofastclears,nodcc", 1);
  setenv("ACO_DEBUG", "force-waitcnt", 1);
  ps4kit::set_force_vsync(true);
}

extern "C" void ps4_kit_configure_heap(ps4_kit_heap_options* options) {
  options->log_tag = "r3hd";
  options->source_order = PS4_KIT_HEAP_DIRECT_FIRST;
}
