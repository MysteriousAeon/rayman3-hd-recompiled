#!/usr/bin/env python3
"""Builds r3hd.exe with the native renderer for Windows on ARM64 processors (Snapdragon X and others), on an x64 PC.

It uses the generated project of a finished x64 build (tools/native_renderer/build.py), so run that first. What is different
for ARM64 is in tools/native_renderer/arm64:
  * windows.cmake, host_tool.py       toolchain; programs that run during the build are taken from the x64 build
  * exception_handler_win.patch       the SDK's handler of access violations reads the registers of ARM64
  * guest_arm64.py, guest_arm64.h     the memory barriers of the title, which rexglue leaves out for x64, and shorter
                                      instructions where ARM64 has them

Besides the tools of the x64 build it needs the libraries "MSVC v143 - VS 2022 C++ ARM64/ARM64EC build tools (Latest)"
(Visual Studio Installer > Modify > Individual components).

    python tools/native_renderer/build_arm64.py          SDK and r3hd.exe
    python tools/native_renderer/build_arm64.py quick    only r3hd.exe, after a change in tools/native_renderer or m2_host

The result is private/work/rex/out/build/win-arm64-release/package: r3hd.exe with its libraries. It contains translated code
and shaders of the title: never share it.
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys

import build
import sdk_state

ROOT, TOOLS, HERE = build.ROOT, build.TOOLS, build.HERE
SDK = ROOT / "external/rexglue-sdk"
PROJECT = ROOT / "private/work/rex"
OUT = PROJECT / "out/build/win-arm64-release"
# 8.1 is what Windows 11 24H2 asks for: with atomic instructions instead of loops. No FMAs of the compiler's own, so that
# the title calculates the same as on x64. The order of the instructions suits the Snapdragon X; they run on all others too.
FLAGS = "-march=armv8.1-a -mtune=oryon-1 -ffp-contract=off"


def fail(text: str):
    raise SystemExit(f"NATIVE_RENDERER_ARM64 FAIL {text}")


def visual_studio() -> tuple:
    """vcvarsall.bat and the newest MSVC folder that has the ARM64 libraries."""
    vcvars = os.environ.get("R3HD_VCVARS")
    found = [Path(vcvars)] if vcvars else [p for p in build.VCVARS if p.is_file()]
    for path in found:
        vc = path.parents[2]
        libraries = sorted(vc.glob("Tools/MSVC/*/lib/arm64/msvcprt.lib"))
        if libraries:
            return path.with_name("vcvarsall.bat"), libraries[-1].parents[2], vc
    fail('no ARM64 libraries of Visual Studio. Install "MSVC v143 - VS 2022 C++ ARM64/ARM64EC build tools (Latest)" '
         f"with the Visual Studio Installer (looked in: {', '.join(map(str, found)) or 'no Visual Studio found'})")


def patch_sdk():
    patch = HERE / "arm64/exception_handler_win.patch"
    if "host.X" in (SDK / "src/core/exception_handler_win.cpp").read_text(encoding="utf-8"):
        return
    if subprocess.run(["git", "-C", str(SDK), "apply", "--ignore-whitespace", str(patch)]).returncode:
        fail(f"{patch.name} does not fit the SDK")
    print(f"native renderer build: {patch.name} applied to the SDK")


def arm(line: str) -> str:
    """A command of the x64 build for ARM64."""
    line = line.replace("win-amd64", "win-arm64")
    return re.sub(r"-march=[\w-]+", FLAGS, line)


def commands(bat: list, quick: bool, msvc: Path) -> list:
    def one(start: str, more: str = "") -> str:
        found = [l for l in bat if l.startswith(start) and more in l]
        if len(found) != 1:
            fail(f"build_milestone8.bat has changed: {start}")
        return found[0]
    check = "if errorlevel 1 exit /b 1"
    toolchain = f'"-DCMAKE_TOOLCHAIN_FILE={(HERE / "arm64/windows.cmake").as_posix()}"'
    first = next(i for i, l in enumerate(bat) if l.startswith('set "R3HD_PATHMAP='))
    lines = [l for l in bat[first:first + 4] if 'set "R3HD_PATHMAP=' in l]
    if not quick:
        if not (SDK / "out/build/win-arm64/CMakeCache.txt").is_file():
            lines += ["pushd external\\rexglue-sdk", f"cmake --preset win-arm64 {toolchain}", check, "popd"]
        lines += [arm(one("cmake -S external/rexglue-sdk ")), check]
        # everything that the install step wants
        lines += ["cmake --build external/rexglue-sdk/out/build/win-arm64 --config Release --target rexglue rexruntime SDL3_test "
                  "rexgpu-xenos disasm TracyClient -j %R3HD_J6%", check,
                  arm(one("cmake --install external/rexglue-sdk/")), check]
    configure = arm(one("cmake -S private/work/rex "))
    if '"-DCMAKE_CXX_FLAGS=' not in configure:
        fail("the compiler flags in build_milestone8.bat have changed")
    configure = configure.replace('"-DCMAKE_CXX_FLAGS=', f'"-DCMAKE_CXX_FLAGS={FLAGS} ')
    dxc = (build.OUT / "_deps/plume_dxc-src").as_posix()
    package = OUT / "package"
    lines += ["python tools\\native_renderer\\build_arm64.py --after-install", check,
              f'{configure} {toolchain} "-DFETCHCONTENT_SOURCE_DIR_PLUME_DXC={dxc}"', check,
              arm(one("cmake --build private/work/rex", "--target r3hd ")), check,
              f'if not exist "{package}" mkdir "{package}"',
              f'copy /y "{OUT}\\r3hd.exe" "{package}\\" >nul', check,
              f'copy /y "{SDK / "out/install/win-arm64/bin"}\\*.dll" "{package}\\" >nul', check]
    return lines


def after_install():
    """The game's build runs rexglue, which checks whether the generated code is up to date: the x64 one, because the one for
    ARM64 cannot run here."""
    for path in (SDK / "out/install/win-arm64").rglob("rexglueTargets-release.cmake"):
        text = path.read_text(encoding="utf-8")
        new = text.replace("${_IMPORT_PREFIX}/bin/rexglue.exe", "${_IMPORT_PREFIX}/../win-amd64/bin/rexglue.exe")
        if new != text:
            path.write_text(new, encoding="utf-8")
        if "win-amd64/bin/rexglue.exe" not in new:
            fail(f"{path} names no rexglue.exe")
        return
    fail("the SDK for ARM64 is not installed; run without quick")


def runtime(vc: Path, package: Path):
    """The C++ runtime of Visual Studio beside the program, if it is there; otherwise Windows needs vc_redist.arm64.exe."""
    folders = sorted(vc.glob("Redist/MSVC/*/arm64/Microsoft.VC*.CRT"))
    if folders:
        for path in folders[-1].glob("*.dll"):
            data = path.read_bytes()
            header = int.from_bytes(data[0x3C:0x40], "little")
            if data[header + 4:header + 6] == b"\x64\xaa":  # the folder also has two for x64 programs (ARM64EC)
                (package / path.name).write_bytes(data)
            else:
                (package / path.name).unlink(missing_ok=True)
        return f"with the C++ runtime {folders[-1].parents[1].name}"
    return "WITHOUT the C++ runtime: the ARM64 PC needs vc_redist.arm64.exe (aka.ms/vs/17/release/vc_redist.arm64.exe)"


def main():
    args = sys.argv[1:]
    if args == ["--after-install"]:
        return after_install()
    if args not in ([], ["quick"]):
        raise SystemExit(__doc__)
    if os.name != "nt" or sys.version_info < (3, 11):
        fail("needs Windows and Python 3.11 or later")
    env = os.environ
    if not (Path(env.get("R3HD_GAME_DIR", "")) / "Default.xex").is_file() or not env.get("R3HD_GAME_DIR"):
        fail("set R3HD_GAME_DIR to the extracted game (the folder with Default.xex and psm)")
    bat = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8").splitlines()
    if not (build.OUT / "r3hd.exe").is_file() or not (SDK / "out/install/win-amd64/bin/rexglue.exe").is_file():
        fail("run the complete x64 build first (tools/native_renderer/build.py)")
    if not sdk_state.current(build.STAMP, build.chain(bat)):
        fail("the SDK patches or the headers in tools have changed; run a complete x64 build first")
    vcvarsall, msvc, vc = visual_studio()
    print(f"native renderer build: ARM64 with {msvc}")
    env.update(R3HD_NATIVE_RENDERER="1", R3HD_BUILD_MODE="user", PYTHONUTF8="1")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    jobs = env.get("R3HD_JOBS") or str(max(2, min(12, (os.cpu_count() or 4) - 2)))
    patch_sdk()
    # The generated project is the one of the x64 build; only what comes from the repository may be newer.
    for step in (["build.py", "--copy-host"], ["fetch.py"], ["prepare.py"], ["guest_code/drawing_code.py"],
                 ["arm64/guest_arm64.py", str(PROJECT)]):
        if subprocess.run([sys.executable, "-B", str(HERE / step[0]), *step[1:]], cwd=ROOT).returncode:
            fail(step[0])
    llvm = env.get("R3HD_LLVM_BIN") or r"C:\Program Files\LLVM\bin"
    head = ["@echo off", "chcp 65001 >nul", f'cd /d "{ROOT}"',
            f'call "{vcvarsall}" amd64_arm64 -vcvars_ver={".".join(msvc.name.split(".")[:2])} >nul', "if errorlevel 1 exit /b 1",
            f'set "PATH={llvm};%PATH%"', f"set R3HD_J4={jobs}", f"set R3HD_J6={jobs}"]
    python = f'"{sys.executable}" '
    lines = [re.sub(r"^python ", lambda m: python, l) for l in commands(bat, args == ["quick"], msvc)]
    script = ROOT / "private/native_renderer_build_arm64.bat"
    script.write_text("\r\n".join([*head, *lines, "exit /b 0", ""]), encoding="utf-8", newline="")
    if subprocess.run(["cmd", "/d", "/c", str(script)], cwd=ROOT).returncode:
        fail("see the messages above")
    note = runtime(vc, OUT / "package")
    print(f"NATIVE_RENDERER_ARM64 OK {OUT / 'package'}, {note}")


if __name__ == "__main__":
    main()
