// G6-P342: the native renderer is switched on, but this start cannot use it: said on the screen, not only in the report. app_bridge.cpp decides the
// same way a moment later, from the same file (shader_pack.h), and takes the compatible renderer. Nothing is changed here.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include <switch.h>

#include "app_bridge.h"
#include "shader_pack.h"

extern "C" void R3hdReportFlush(void);

// `home`: the program's folder with a '/' at its end. After settings.txt was read, before anything is drawn.
extern "C" void R3hdSwitchNativeCheck(const char* home) {
  const auto value = [](const char* name) { const char* v = std::getenv(name); return std::string(v ? v : ""); };
  if (value("R3HD_RENDERER") != "plume") return;
  std::string path = value("R3HD_NATIVE_SHADERS");
  if (path.empty()) path = std::string(home) + "cache/native_renderer_shaders.bin";
  const r3plume::ShaderPack pack = r3plume::ReadShaderPack(std::fopen(path.c_str(), "rb"));
  std::string why, what = "Set up the memory card again with the setup of this version. Your saves stay as they are.";
  if (pack.problem == "missing") why = "Its graphics file is missing.";
  else if (pack.problem == "damaged") why = "Its graphics file is damaged.";
  else if (!pack.problem.empty()) why = "Its graphics file belongs to another version.";
  else if (std::FILE* f = std::fopen((std::string(home) + "cache/plume_failed.flag").c_str(), "rb"); f && value("R3HD_PLUME_RETRY") != "1") {
    char text[600];
    const std::string mark(text, std::fread(text, 1, sizeof text, f));
    std::fclose(f);
    if (r3plume::FailureMarkApplies(mark, pack.id, R3HD_NATIVE_BUILD_REV)) {
      why = "It failed at an earlier start: " + mark.substr(0, mark.find('\n')).substr(0, 200);
      what = "To try it again, delete the file plume_failed.flag in switch/r3hd/cache, or set up the memory card again.";
    }
  } else if (f) {
    std::fclose(f);
  }
  std::fprintf(stderr, "native check: %s %s\n", why.empty() ? "usable" : why.c_str(), path.c_str());
  if (why.empty()) return;
  const std::string text = "The native renderer is chosen but cannot be used.\n\n" + why + "\n\nThe game now starts with the compatible renderer, which is slower.\n\n" + what
      + "\n\nTo keep the compatible renderer without this page, copy settings_xenos.txt over settings.txt.";
  R3hdReportFlush();
  ErrorApplicationConfig page;
  Result r = errorApplicationCreate(&page, "Rayman 3 HD starts with the compatible renderer.", text.c_str());
  if (R_SUCCEEDED(r)) r = errorApplicationShow(&page);
  std::fprintf(stderr, "native check: page 0x%x\n", r);
}
