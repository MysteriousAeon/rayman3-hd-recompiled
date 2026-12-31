// Rayman 3 HD Recompiled - settings of the PS4 port, before anything else runs. Written by SoftwareRat.
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cstdlib>
#include <cstring>

#include <ps4_kit.h>
#include <ps4_kit_diag.h>
#include <ps4_vk_wsi.h>

#include "r3hd_ps4_profile.h"
#include "r3hd_ps4_settings.h"

PS4_DIAG_DATA_DIR("/data/R3HD");

__attribute__((constructor(101))) static void r3hd_ps4_early_env() {
  mkdir("/data/R3HD", 0777);
  mkdir("/data/R3HD/mesa_cache_c24", 0777);
  setenv("MESA_SHADER_CACHE_DIR", "/data/R3HD/mesa_cache_c24", 1);
  // Measured by SoftwareRat on a console: 1.5 (1920 x 1080) keeps 60 pictures a second. The baked shading made textures
  // black there, so it is off.
  setenv("R3HD_NATIVE_SCALE", "1.5", 1);
  setenv("R3HD_NATIVE_SOFT_DEPTH_COPY", "1", 1);
  setenv("R3HD_NATIVE_AO", "off", 1);
  setenv("R3HD_NATIVE_AO_STRENGTH", "normal", 1);
  setenv("R3HD_NATIVE_AO_CHARACTERS", "off", 1);
  // For the picture of this graphics chip without errors:
  setenv("RADV_DEBUG", "nofastclears,nodcc", 1);
  setenv("ACO_DEBUG", "force-waitcnt", 1);

  // /data/R3HD/settings.txt: NAME=VALUE lines like on the Switch; R3HD_PROFILE=vanilla for the original picture.
  static char text[16384];
  size_t length = 0;
  if (const int file = open("/data/R3HD/settings.txt", O_RDONLY); file >= 0) {
    for (ssize_t n; length < sizeof(text) - 1 && (n = read(file, text + length, sizeof(text) - 1 - length)) > 0;) length += size_t(n);
    close(file);
  }
  text[length] = 0;
  bool vanilla = false;
  r3hd_ps4_settings::ForEach(text, [&](const char* name, const char* value) {
    if (!std::strcmp(name, "R3HD_PROFILE")) vanilla = !std::strcmp(value, "vanilla");
  });
  if (vanilla) {
    for (const auto& [name, value] : k_vanilla_profile) setenv(name, value, 1);
  } else {
    for (const auto& [name, value] : k_hdplus_profile) setenv(name, value, 1);
  }
  r3hd_ps4_settings::ForEach(text, [](const char* name, const char* value) { setenv(name, value, 1); });
  ps4kit::set_force_vsync(true);
}

extern "C" void ps4_kit_configure_heap(ps4_kit_heap_options* options) {
  options->log_tag = "r3hd";
  options->source_order = PS4_KIT_HEAP_DIRECT_FIRST;
}
