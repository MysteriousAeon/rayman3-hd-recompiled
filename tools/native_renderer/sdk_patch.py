#!/usr/bin/env python3
"""SDK patch of the native renderer; runs after the patch chain of tools/build_milestone8.bat and may run again.

  * null GPU backend of the rexgpu-xenos plugin: it consumes the title's commands and draws nothing. It is only used
    when it is asked for by name, never by "any".
  * IsPageReadable: QueryProtect also returns the old protection of a page that was decommitted.
  * vblank on request while V-Sync of the guest is off (sdk/r3_vblank.h).
  * the application may bring its own renderer although the GPU backend has no presenter; on Linux it gets the SDL window.

Without the native renderer nothing uses these changes; with V-Sync on the vblank thread works as before.

    python tools/native_renderer/sdk_patch.py [--check]
"""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1] / "external/rexglue-sdk"
EDITS = [
    ("src/graphics/plugin_main.cpp",
     "#include <rex/system/gpu_plugin.h>\n",
     "#include <rex/system/gpu_plugin.h>\n#include <rex/graphics/graphics_system.h>\n#include <rex/graphics/r3_null_graphics.h>\n"),
    ("src/graphics/plugin_main.cpp",
     '  std::string_view backend = info->backend ? info->backend : "any";\n',
     '  std::string_view backend = info->backend ? info->backend : "any";\n'
     '  // For an application with its own renderer; never chosen by "any".\n'
     '  if (backend == "null") {\n    return rex::graphics::CreateNullGraphicsSystem();\n  }\n'),
    ("include/rex/system/xmemory.h",
     "  bool QueryProtect(uint32_t address, uint32_t* out_protect);\n",
     "  bool QueryProtect(uint32_t address, uint32_t* out_protect);\n\n"
     "  // Whether the page is committed and readable (QueryProtect keeps the old protection after Decommit).\n"
     "  bool IsPageReadable(uint32_t address) {\n"
     "    if (address < heap_base_ || address - heap_base_ >= heap_size_) return false;\n"
     "    std::lock_guard<std::recursive_mutex> heap_lock(heap_mutex_);\n"
     "    const auto& page = page_table_[(address - heap_base_) >> page_size_shift_];\n"
     "    return (page.state & kMemoryAllocationCommit) && (page.current_protect & kMemoryProtectRead);\n"
     "  }\n"),
    ("src/graphics/command_processor.cpp",
     "          // User wants it fast and dangerous.\n",
     "          // User wants it fast and dangerous.\n"
     "          r3_vblank::Request();  // a vblank at once instead of every 1 ms\n"),
    ("src/graphics/command_processor.cpp",
     "#include <rex/graphics/command_processor.h>\n",
     "#include <rex/graphics/command_processor.h>\n#include <rex/r3_vblank.h>\n"),
    ("src/graphics/graphics_system.cpp",
     "#include <rex/graphics/graphics_system.h>\n",
     "#include <rex/graphics/graphics_system.h>\n#include <rex/r3_vblank.h>\n"),
    ("src/graphics/graphics_system.cpp",
     "          } else {\n            rex::thread::Sleep(std::chrono::milliseconds(1));\n          }\n",
     "          } else if (REXCVAR_GET(vsync)) {\n            rex::thread::Sleep(std::chrono::milliseconds(1));\n"
     "          } else if (r3_vblank::WaitRequest()) {  // V-Sync off: the command queue waits for a vblank\n"
     "            MarkVblank();\n            m16vb::SignalVblank();\n"
     "            last_frame_time = chrono::Clock::QueryGuestTickCount();\n            r3_vblank::Done();\n          }\n"),
    ("src/graphics/CMakeLists.txt", "    plugin_main.cpp\n", "    plugin_main.cpp\n    r3_null_graphics.cpp\n"),
    ("src/ui/window_sdl.cpp",
     "                                SDL_PROP_WINDOW_WIN32_HWND_POINTER, nullptr);\n#else\n  return nullptr;\n",
     "                                SDL_PROP_WINDOW_WIN32_HWND_POINTER, nullptr);\n#else\n"
     "  return sdl_window_;  // for an application with its own renderer (app_bridge.cpp)\n"),
    ("src/ui/rex_app.cpp",
     "  } else if (!graphics_system) {\n",
     "  } else if (!graphics_system || !graphics_system->presenter()) {\n"),
]
FILES = [("sdk/r3_vblank.h", "include/rex/r3_vblank.h"),
         ("sdk/r3_null_graphics.cpp", "src/graphics/r3_null_graphics.cpp"),
         ("sdk/r3_null_graphics.h", "include/rex/graphics/r3_null_graphics.h")]


def main() -> int:
    check = "--check" in sys.argv[1:]
    for rel, old, new in EDITS:
        path = SDK / rel
        raw = path.read_bytes().decode("utf-8")
        text = raw.replace("\r\n", "\n")
        if new in text:
            continue
        if check or text.count(old) != 1:
            print(f"NATIVE_RENDERER_SDK FAIL {rel}: {'not patched' if check else f'{text.count(old)} matches'}: {old.strip()[:60]}")
            return 1
        text = text.replace(old, new)
        path.write_bytes((text.replace("\n", "\r\n") if "\r\n" in raw else text).encode("utf-8"))
        print("native renderer: patched", rel)
    for src, dst in FILES:
        data, path = (HERE / src).read_bytes(), SDK / dst
        if path.exists() and path.read_bytes() == data:
            continue
        if check:
            print(f"NATIVE_RENDERER_SDK FAIL {dst}: missing or different")
            return 1
        path.write_bytes(data)
        print("native renderer: installed", dst)
    print("NATIVE_RENDERER_SDK OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
