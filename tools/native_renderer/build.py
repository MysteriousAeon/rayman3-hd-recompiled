#!/usr/bin/env python3
"""Builds r3hd.exe with the native renderer, from a clean clone or again after a change.

The steps are read from tools/build_milestone8.bat, so there is one build description. This script differs in five ways:
  * it sets R3HD_NATIVE_RENDERER=1 and R3HD_BUILD_MODE=user,
  * it fetches and configures the SDK if that has not been done (tools/r3hd_bootstrap.py),
  * four SDK patches need inputs that are not in this repository; see `replacement` below,
  * it stops after r3hd.exe and leaves out the test programs that follow,
  * it builds r3hd.exe two more times, for AVX2 and AVX-512 processors, into the folders avx2 and avx512 beside the
    normal one. tools/play.ps1 starts the best one that the processor can run.

    python tools/native_renderer/build.py            everything (hours at first, because of the SDK and the game code)
    python tools/native_renderer/build.py quick      only r3hd.exe, after a change in tools/native_renderer or m2_host
    python tools/native_renderer/build.py quick avx2 only the program for AVX2 processors (or avx512), to try a change.
                                                     The normal one stays as it was, so build "quick" at the end.
    python tools/native_renderer/build.py sdk        SDK and r3hd.exe, after a change in tools/native_renderer/sdk

Environment: R3HD_GAME_DIR (extracted game, required), R3HD_VCVARS, R3HD_LLVM_BIN, R3HD_JOBS as in docs/BUILDING.md;
R3HD_CPU_BUILDS=none, avx2 or avx512 builds fewer programs (default: avx2,avx512).
"""
from pathlib import Path
import os
import re
import runpy
import shutil
import subprocess
import sys

import sdk_state

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS = ROOT / "tools"
OUT = ROOT / "private/work/rex/out/build/win-amd64-release"
CPU_BUILDS = {"avx2": "x86-64-v3", "avx512": "x86-64-v4"}  # as in build_linux.py
STAMP = ROOT / "private/native_renderer_patches.txt"  # the patch chain that has run completely (sdk_state.py)
VCVARS = [Path(base) / "Microsoft Visual Studio" / year / edition / "VC/Auxiliary/Build/vcvars64.bat"
          for base in (r"C:\Program Files (x86)", r"C:\Program Files") for year in ("18", "2022")
          for edition in ("BuildTools", "Community", "Professional", "Enterprise")]


def toolset(vcvars: Path) -> str:
    """The argument of vcvars64.bat for the newest MSVC version with x64 libraries. Without it Visual Studio takes its default
    version, which can be one that was installed for ARM64 only (build_arm64.py)."""
    found = [p.parents[2].name for p in vcvars.parents[2].glob("Tools/MSVC/*/lib/x64/msvcrt.lib")]
    if not found:
        fail(f"no x64 libraries of Visual C++ in {vcvars.parents[2]}")
    newest = max(found, key=lambda name: [int(n) for n in name.split(".") if n.isdigit()])
    return "-vcvars_ver=" + ".".join(newest.split(".")[:2])


def replacement(name: str):
    """Runs one SDK patch whose inputs are not public. Each gives the same source changes; only prebuilt shaders differ.

    g6p89 (1.5x scale of the emulated renderer): the shader sources are missing and FXC is pinned to one version. The
           emulated renderer then has no 1.5x; 1x, 2x, 3x and the native renderer do not use these shaders.
    g6p182 (frame generation of the emulated renderer): compiled from the repository's source with the installed FXC.
    g6p208, g6p209 (Vulkan): their SPIR-V compiler comes from a private folder. Vulkan is not built on Windows, but
           later patches expect the changed text.
    """
    sys.path.insert(0, str(TOOLS))
    if name == "g6p89_scale32_patch.py":
        import g6p89_shader_build as shaders

        def ensure(src, sdk, fxc):
            made = []
            for variant in shaders.VARIANTS:
                path = Path(sdk) / "src/graphics/shaders/bytecode/d3d12_5_1" / f"{variant}.h"
                if not path.exists():
                    path.write_text(f"// Placeholder (tools/native_renderer/build.py): no 1.5x scale in this build.\n"
                                    f"const BYTE {variant}[] = {{0}};\n", encoding="utf-8", newline="\n")
                    made.append(path.name)
            return made

        shaders.ensure = ensure
    elif name == "g6p182_framegen_patch.py":
        import g6p184_shader_build as shaders
        if shaders.DEFAULT_FXC.is_file():
            shaders.FXC_SHA256 = shaders.sha256_bytes(shaders.DEFAULT_FXC.read_bytes())
        verify = shaders.verify_against_manifest

        def tolerant(result):
            try:
                verify(result)
            except RuntimeError as e:
                print(f"native renderer build: other FXC than the pinned one, shaders built from the same source ({e})")

        shaders.verify_against_manifest = tolerant
    else:
        import g6p208_vulkan_scale32_patch as scale32
        import g6p209_framegen_vulkan_patch as framegen
        scale32.vk_shaders.ensure = lambda *a, **k: []
        framegen.fg_shaders.ensure = lambda *a, **k: (False, {})
        module = scale32 if name.startswith("g6p208") else framegen
        raise SystemExit(module.main() or 0)
    sys.argv = [name]
    runpy.run_path(str(TOOLS / name), run_name="__main__")


REPLACED = ("g6p89_scale32_patch.py", "g6p182_framegen_patch.py", "g6p208_vulkan_scale32_patch.py",
            "g6p209_framegen_vulkan_patch.py")


def fail(text: str):
    raise SystemExit(f"NATIVE_RENDERER_BUILD FAIL {text}")


def cpu_steps(bat: list, names: list) -> list:
    """The same configure and build commands again for each processor level, in a build folder of its own."""
    start = next(i for i, l in enumerate(bat) if l.startswith('set "R3HD_PATHMAP='))
    lines = [l for l in bat[start:start + 4] if 'set "R3HD_PATHMAP=' in l]
    configure = next(l for l in bat if l.startswith("cmake -S private/work/rex "))
    build = next(l for l in bat if l.startswith("cmake --build private/work/rex") and "--target r3hd " in l)
    flags, folder, out = '"-DCMAKE_CXX_FLAGS=', "private/work/rex/out/build/win-amd64-", r"private\work\rex\out\build\win-amd64-"
    dxc = f' "-DFETCHCONTENT_SOURCE_DIR_PLUME_DXC=%CD:\\=/%/{folder}release/_deps/plume_dxc-src"'  # no second download
    for text in (configure, build):
        if folder + "release " not in text:
            fail("the game's build commands in build_milestone8.bat have changed")
    if flags not in configure:
        fail("the compiler flags in build_milestone8.bat have changed")
    for name in names:
        own = lambda text: text.replace(folder + "release ", f"{folder}{name} ")  # noqa: E731
        # -ffp-contract=off: the compiler must not make FMAs of its own. Then all programs calculate the same.
        march = f"{flags}-march={CPU_BUILDS[name]} -ffp-contract=off "
        lines += [f"echo native renderer build: r3hd.exe for {name} processors",
                  own(configure).replace(flags, march) + dxc, "if errorlevel 1 exit /b 1",
                  own(build), "if errorlevel 1 exit /b 1",
                  f"mkdir {out}release\\{name} || exit /b 1",
                  f"copy /y {out}release\\*.dll {out}release\\{name}\\ >nul || exit /b 1",
                  f"copy /y {out}{name}\\r3hd.exe {out}release\\{name}\\ >nul || exit /b 1"]
    return lines


def chain(bat: list) -> list:
    """The patch scripts of the common chain. Those of tools/native_renderer may run again at any time."""
    end = next(i for i, l in enumerate(bat) if l.startswith('set "R3HD_PATHMAP='))
    return [m[1] for l in bat[:end] if (m := re.match(r"python tools\\(\w+\.py)", l))]


def steps(mode: str, names: list, only: bool = False) -> list:
    bat = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8").splitlines()
    first_patch = next(i for i, l in enumerate(bat) if l.startswith("python tools\\"))
    sdk = next(i for i, l in enumerate(bat) if l.startswith("set \"R3HD_PATHMAP="))
    prepare = next(i for i, l in enumerate(bat) if l.startswith("python tools\\m2_prepare.py"))
    game = next(i for i, l in enumerate(bat) if l.startswith("cmake --build private/work/rex") and "--target r3hd " in l)
    dlls = [l for l in bat if l.startswith("copy /y external\\rexglue-sdk")]
    head = ['cd /d "%~dp0.."' if l.startswith("cd /d") else l for l in bat[:first_patch]]
    # patches that may run again on an SDK tree that has the whole chain already
    native = [l for l in bat[first_patch:sdk] if "tools\\native_renderer\\" in l]
    if mode == "quick":
        # fetch.py first: an update of the repository can bring a new patch for a dependency
        own = [f"python tools\\native_renderer\\{step}.py || exit /b 1"
               for step in ("fetch", "prepare", "guest_code\\drawing_code")]
        copy = ["python tools\\native_renderer\\build.py --copy-host || exit /b 1"]
        return head + copy + own + ([] if only else bat[game:game + 2]) + cpu_steps(bat, names)
    patches = native if mode == "sdk" or sdk_state.current(STAMP, chain(bat)) else bat[first_patch:sdk] + [
        "python tools\\native_renderer\\build.py --patched || exit /b 1"]
    if mode == "sdk":
        code = [l for l in bat[prepare:game] if "drawing_code.py" in l]  # a new rexglue may write other code
        return head + patches + bat[sdk:prepare] + code + bat[game:game + 2] + dlls + cpu_steps(bat, names)
    return head + patches + bat[sdk:game + 2] + dlls + cpu_steps(bat, names)


def copy_host():
    """The m2_host files that m2_prepare.py copies into the generated project, without its other steps."""
    sys.path.insert(0, str(TOOLS))
    import m2_prepare
    project = ROOT / "private/work/rex"
    for name in m2_prepare.HOST_FILES:
        source, path = TOOLS / "m2_host" / name, project / "src" / name
        if not path.is_file() or source.read_bytes() != path.read_bytes():
            shutil.copyfile(source, path)
            print("native renderer build: updated", name)
    cmake = project / "CMakeLists.txt"
    m2_prepare.write_text_if_changed(cmake, m2_prepare.add_host_sources(cmake.read_text()))


def main():
    args = sys.argv[1:]
    if args[:1] == ["--replacement"]:
        return replacement(args[1])
    if args == ["--copy-host"]:
        return copy_host()
    bat = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8").splitlines()
    if args == ["--patched"]:
        return sdk_state.record(STAMP, chain(bat))
    mode = args[0] if args else "all"
    only = args[1:] if mode == "quick" else []
    if mode not in ("all", "quick", "sdk") or len(args) > 1 + len(only) or len(only) > 1 or set(only) - set(CPU_BUILDS):
        raise SystemExit(__doc__)
    if os.name != "nt" or sys.version_info < (3, 11):
        fail("needs Windows and Python 3.11 or later")
    env = os.environ
    if not (Path(env.get("R3HD_GAME_DIR", "")) / "Default.xex").is_file() or not env.get("R3HD_GAME_DIR"):
        fail("set R3HD_GAME_DIR to the extracted game (the folder with Default.xex and psm)")
    wanted = only or env.get("R3HD_CPU_BUILDS", ",".join(CPU_BUILDS)).replace(",", " ").split()
    if set(wanted) - {"none", *CPU_BUILDS}:
        fail(f"R3HD_CPU_BUILDS: none, {' or '.join(CPU_BUILDS)}")
    vcvars = env.get("R3HD_VCVARS") or next((str(p) for p in VCVARS if p.is_file()), "")
    if not vcvars:
        fail("vcvars64.bat not found; set R3HD_VCVARS")
    if mode != "all" and not (OUT / "build.ninja").is_file():
        fail("run a complete build first")
    if mode != "all" and not sdk_state.current(STAMP, chain(bat)):
        fail("the SDK patches or the headers in tools have changed; run a complete build (without a mode)")
    env.update(R3HD_VCVARS=vcvars, R3HD_NATIVE_RENDERER="1", R3HD_BUILD_MODE="user", PYTHONUTF8="1")
    env.setdefault("R3HD_JOBS", str(max(2, min(12, (os.cpu_count() or 4) - 2))))
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]  # the steps call "python"
    fresh = not (ROOT / "external/rexglue-sdk/out/build/win-amd64/CMakeCache.txt").is_file()
    if STAMP.is_file() and not sdk_state.current(STAMP, chain(bat)):
        sdk_state.reset()
        STAMP.unlink()
    if fresh:
        for step in ("fetch", "symlinks", "configure"):
            if subprocess.run([sys.executable, str(TOOLS / "r3hd_bootstrap.py"), step], cwd=ROOT).returncode:
                fail(f"SDK: {step}")

    for name in CPU_BUILDS:  # an older program must not stay beside a newer r3hd.exe, also when this build fails
        if (OUT / name).exists():
            shutil.rmtree(OUT / name)

    python = f'"{sys.executable}" '
    lines = []
    for line in steps(mode, [name for name in CPU_BUILDS if name in wanted], bool(only)):
        line = re.sub(r'^((?:if "%R3HD_NATIVE_RENDERER%"=="1" )?)python ', lambda m: m[1] + python, line)
        for name in REPLACED:
            line = line.replace(f"tools\\{name}", f"tools\\native_renderer\\build.py --replacement {name}")
        if line.startswith('call "%R3HD_VCVARS%"'):
            line = line.replace('"%R3HD_VCVARS%"', f'"%R3HD_VCVARS%" {toolset(Path(vcvars))}')
        lines.append(line)
    script = ROOT / "private/native_renderer_build.bat"
    script.parent.mkdir(exist_ok=True)
    script.write_text("\r\n".join(["@echo off", "chcp 65001 >nul", *(l for l in lines if l != "@echo off"), "exit /b 0", ""]),
                      encoding="utf-8", newline="")
    if subprocess.run(["cmd", "/d", "/c", str(script)], cwd=ROOT).returncode:
        fail("see the messages above")
    print(f"NATIVE_RENDERER_BUILD OK {OUT.joinpath(*only) / 'r3hd.exe'}")
    if only:
        print(f"Only the program for {only[0]} is new. R3HD_CPU=standard still starts the older one.")


if __name__ == "__main__":
    main()
