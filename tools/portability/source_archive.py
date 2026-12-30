#!/usr/bin/env python3
"""The complete source of FFmpeg and libmspack for the ARM64 ports, with a build file for each (D-541).      source_archive.py OUT.zip

The trees and the build sections are those of tools/m46_lgpl.py's Linux archive; here the build knows Linux ARM64, Android and macOS. The
Switch program is joined with these sources by its relink kit (tools/portability/switch/relink_kit.py)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/portability")]
import m46_lgpl as lgpl  # noqa: E402
from arm64_fixes import IDCT  # noqa: E402

MAC = """if(APPLE)
  # Every av* name can be used from outside, as in the Linux arrangement below; the program finds the file beside itself.
  set_target_properties(libavutil libavcodec PROPERTIES C_VISIBILITY_PRESET default)
  add_library(ffmpeg SHARED "${FFMPEG_OVERLAY_SRC_DIR}/m46_ffmpeg_dll.c" $<TARGET_OBJECTS:libavutil> $<TARGET_OBJECTS:libavcodec>)
  set_target_properties(ffmpeg mspack PROPERTIES INSTALL_NAME_DIR "@rpath" BUILD_WITH_INSTALL_NAME_DIR ON)
  return()
endif()
"""
README = """FFmpeg and libmspack in Rayman 3 HD Recompiled for ARM64: source and how to exchange them

The Linux ARM64, Android and macOS packages have each of the two as a library of its own, the Switch program has them inside. Both are used
without changes:
  FFmpeg     github.com/wmarti/FFmpeg commit {ffmpeg}     LGPL-2.1-or-later (no GPL, version 3 or non-free part)
  libmspack  github.com/kyz/libmspack commit {mspack}     LGPL-2.1
FFmpeg/ and libmspack/ are the complete trees. ffmpeg-overlay/ and CMakeLists.txt are the build; the settings are FFmpeg's own
config_linux_aarch64.h, config_android_aarch64.h and config_macos_aarch64.h.

Change what you like, then build (CMake 3.20 or newer, Ninja, Clang):

  Linux ARM64   cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang
  Android       cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-31
                      -DCMAKE_TOOLCHAIN_FILE=YOUR_NDK/build/cmake/android.toolchain.cmake
  macOS         cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_ARCHITECTURES=arm64
  all three     cmake --build build --target ffmpeg mspack

and put the two files into the package:
  Linux ARM64   bin/libffmpeg.so and bin/libmspack.so
  Android       lib/arm64-v8a/ of the APK; then  zipalign -P 16 4  and  apksigner sign  with a key of your own
  macOS         Rayman3HD-test.app/Contents/lib/; then  codesign --force --deep --sign - Rayman3HD-test.app
  Switch        README.txt of the relink kit: it compiles FFmpeg/ and libmspack/libmspack/mspack of this archive and joins the program again

A changed library must keep the functions and structures of the headers here. FFmpeg's own releases have no decoder for the game's sound
(xmaframes); start from this tree.
"""


def cmake() -> str:
    s = lgpl.standalone_cmake_linux()

    def change(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise ValueError(f"the Linux build file changed: {old[:60]!r}")
        s = s.replace(old, new)
    a = s.index("# Rebuilds bin/libffmpeg.so")
    s = s[:a] + "# FFmpeg and libmspack for the ARM64 packages of Rayman 3 HD Recompiled (README.txt). Where the sections come from:\n#\n" + s[a:]
    change('if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux" OR NOT CMAKE_SYSTEM_PROCESSOR MATCHES "x86_64|AMD64")\n', 'if(NOT CMAKE_SYSTEM_NAME MATCHES "^(Linux|Android|Darwin)$" OR NOT CMAKE_SYSTEM_PROCESSOR MATCHES "aarch64|arm64")\n')
    change('"This archive builds the Linux x86-64 shared libraries only"', '"This archive builds the ARM64 libraries only"')
    change("set(IS_X86_64 TRUE)\nset(IS_ARM64 FALSE)\n", "set(IS_X86_64 FALSE)\nset(IS_ARM64 TRUE)\n")
    change("on Linux x86-64 (its top-level CMakeLists.txt)", "on ARM64 (its top-level CMakeLists.txt)")
    change("add_compile_options(-mcmodel=large -fno-strict-aliasing -ffp-model=strict)", "add_compile_options(-fno-strict-aliasing -ffp-model=strict)")
    if IDCT[1].decode() not in s:
        change(IDCT[0].decode(), IDCT[1].decode())
    end = s.index(lgpl.COMMON_END) + len(lgpl.COMMON_END)
    return s[:end] + MAC + s[end:]


def collect() -> dict:
    files, _ = lgpl.package_files_linux()
    man = json.loads(files.pop("MANIFEST.json"))
    man["platform"] = "arm64"
    files["CMakeLists.txt"] = cmake().encode()
    commit = {k: v["commit"] for k, v in man["components"].items()}
    files["README.txt"] = README.format(ffmpeg=commit["ffmpeg"], mspack=commit["libmspack"]).encode()
    man["files"] = {p: lgpl.sha256(d) for p, d in sorted(files.items())}
    files["MANIFEST.json"] = (json.dumps(man, indent=1, sort_keys=True) + "\n").encode()
    return files


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    made = collect()
    print("SOURCE_ARCHIVE OK", len(made), "files", lgpl.write_zip(made, Path(sys.argv[1])))
