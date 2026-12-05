"""Build a Windows test-only SDL static library with only virtual joysticks."""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "external/rexglue-sdk"
SDL = SDK / "thirdparty/sdl3"
WORK = ROOT / "private/work/g6p155/virtual-sdl"
LIBRARY = WORK / "build/SDL3-static.lib"


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError("pinned SDL test configuration anchor changed: " + before)
    return source.replace(before, after, 1)


def build_virtual_sdl():
    pins = json.loads((ROOT / "config/build/toolchain.json").read_text(encoding="utf-8"))
    pin = pins["rexglue_sdk"]["submodules"]["thirdparty/sdl3"]
    head = subprocess.check_output(["git", "-C", SDL, "rev-parse", "HEAD"], text=True).strip()
    if head != pin:
        raise ValueError(f"SDL checkout {head} differs from pin {pin}")
    sdk_pin = pins["rexglue_sdk"]["commit"]
    gitlink = subprocess.check_output(
        ["git", "-C", SDK, "ls-tree", sdk_pin, "thirdparty/sdl3"], text=True
    ).split()
    if gitlink != ["160000", "commit", pin, "thirdparty/sdl3"]:
        raise ValueError("SDL pin differs from the SDK gitlink")

    # Use the pin's blobs. The shared SDL checkout and production build stay intact.
    source = WORK / "source"
    stamp = WORK / "source-revision.txt"
    if not stamp.exists():
        source.mkdir(parents=True, exist_ok=True)
        archive = subprocess.check_output(["git", "-C", SDL, "archive", pin])
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(source, filter="data")
        stamp.write_text(pin, encoding="ascii")
    if stamp.read_text(encoding="ascii") != pin:
        raise ValueError(f"stale SDL pin in {WORK}; use a fresh private build directory")

    def configure_file(relative_path, replacements):
        original = subprocess.check_output(
            ["git", "-C", SDL, "show", f"{pin}:{relative_path}"]
        ).decode("utf-8")
        updated = original
        for before, after in replacements:
            updated = replace_once(updated, before, after)
        path = source / relative_path
        if path.read_text(encoding="utf-8") != updated:
            path.write_text(updated, encoding="utf-8")

    configure_file("CMakeLists.txt", (
        ('"Enable the virtual-joystick driver" ON SDL_HIDAPI OFF)',
         '"Enable the virtual-joystick driver" ON SDL_JOYSTICK OFF)'),
        ("    set(HAVE_VIRTUAL_JOYSTICK TRUE)",
         "    set(HAVE_VIRTUAL_JOYSTICK TRUE)\n    set(HAVE_SDL_JOYSTICK TRUE)"),
        ('  if(SDL_JOYSTICK)\n    sdl_glob_sources(\n      "${SDL3_SOURCE_DIR}/src/joystick/windows/*.c"',
         '  if(FALSE) # G6-P155: virtual-only test build\n    sdl_glob_sources(\n'
         '      "${SDL3_SOURCE_DIR}/src/joystick/windows/*.c"'),
        ('  sdl_glob_sources("${SDL3_SOURCE_DIR}/src/main/windows/*.c")',
         '  set_source_files_properties(\n'
         '    "${SDL3_SOURCE_DIR}/src/core/windows/SDL_xinput.c"\n'
         '    "${SDL3_SOURCE_DIR}/src/core/windows/SDL_hid.c"\n'
         '    "${SDL3_SOURCE_DIR}/src/core/windows/SDL_gameinput.cpp"\n'
         '    PROPERTIES HEADER_FILE_ONLY TRUE)\n'
         '  sdl_glob_sources("${SDL3_SOURCE_DIR}/src/main/windows/*.c")'),
    ))
    configure_file("src/SDL.c", ((
        "#ifdef SDL_PLATFORM_WINDOWS\n    if (flags & (SDL_INIT_HAPTIC | SDL_INIT_JOYSTICK)) {",
        "#if 0 // G6-P155: virtual joysticks need no Windows helper window\n"
        "    if (flags & (SDL_INIT_HAPTIC | SDL_INIT_JOYSTICK)) {",
    ),))

    build = LIBRARY.parent
    env = dict(os.environ, R3HD_JOBS="1", CMAKE_BUILD_PARALLEL_LEVEL="1")

    def cmake(*args):
        command = ["cmake", *args]
        if not (env.get("VCTOOLSINSTALLDIR") and shutil.which("clang") and shutil.which("ninja")):
            command = f"tools\\devenv.bat {subprocess.list2cmdline(command)}"
        subprocess.run(command, cwd=ROOT, env=env, creationflags=0x4000, check=True)

    cmake("-S", str(source), "-B", str(build), "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
          "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++",
          "-DSDL_STATIC=ON", "-DSDL_SHARED=OFF", "-DSDL_JOYSTICK=ON", "-DSDL_VIRTUAL_JOYSTICK=ON",
          *(f"-DSDL_{option}=OFF" for option in (
              "HIDAPI", "XINPUT", "HAPTIC", "SENSOR", "VIDEO", "AUDIO", "CAMERA",
              "TRAY", "TEST_LIBRARY", "TESTS", "EXAMPLES", "INSTALL",
          )))
    config = (build / "include-config-release/build_config/SDL_build_config.h").read_text()
    defines = set(re.findall(r"(?m)^#define (SDL_\w+)\b", config))
    joysticks = {name for name in defines if name.startswith("SDL_JOYSTICK_")}
    required = {"SDL_HIDAPI_DISABLED", "SDL_HAPTIC_DISABLED", "SDL_SENSOR_DISABLED",
                "SDL_VIDEO_DISABLED", "SDL_AUDIO_DISABLED"}
    if joysticks != {"SDL_JOYSTICK_VIRTUAL"} or not required <= defines or "SDL_XINPUT" in defines:
        raise ValueError("SDL test library must have only the virtual joystick backend")
    ninja = (build / "build.ninja").read_text(encoding="utf-8")
    if re.search(r"(?m)^build .*?(?:SDL_(?:xinput|hid|gameinput)\.c(?:pp)?\.obj|"
                 r"src/joystick/(?:windows|gdk|hidapi)/)", ninja):
        raise ValueError("SDL test library still compiles a physical input backend")
    cmake("--build", str(build), "--target", "SDL3-static", "-j", "1")
    with LIBRARY.open("rb") as artifact:
        print(f"G6P155_VIRTUAL_SDL {pin} {hashlib.file_digest(artifact, 'sha256').hexdigest()}", flush=True)
    return LIBRARY


if __name__ == "__main__":
    build_virtual_sdl()
