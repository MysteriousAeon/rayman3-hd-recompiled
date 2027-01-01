#!/usr/bin/env python3
"""Builds the Linux edition with the native renderer (Vulkan) and packs it for other people.

    python3 tools/native_renderer/build_linux.py --project WINDOWS_CLONE/private/work/rex --out FOLDER --build N

It runs on Ubuntu 24.04 x86-64, also in WSL 2 and containers, in a clone of its own on a Linux file system (not below
/mnt/c: slow, and the patches change external/rexglue-sdk). --project is the generated project of a finished Windows build
(see BUILDING.md); it is only read and must come from the same revision of this repository. Packages:

    sudo apt install clang-19 lld-19 cmake ninja-build pkg-config git python3 libgtk-3-dev libx11-xcb-dev \\
        libxcb1-dev libwayland-dev libxkbcommon-dev libdecor-0-dev libegl-dev libasound2-dev libpulse-dev libdbus-1-dev \\
        libudev-dev libxss-dev libxtst-dev libxrandr-dev libxi-dev libxcursor-dev libxinerama-dev

The first run takes about an hour on two cores; later ones only build what has changed. Steps:

  1. fetch the SDK, Plume, SMAA, and two things that the Vulkan patches of the emulated renderer need: glslang (built from
     the SDK) and Xenia's shader sources at their pin
  2. patch the SDK as tools/build_milestone8.bat does, then sdk_patch.py and r3hd_posix_wait_patch.py; build and install it
  3. build r3hd against a copy of the generated project, with this repository's current host sources; three times, for the
     instruction sets in CPU_BUILDS. The launcher takes the best one that the player's processor has.
  4. pack it with DXC and the tools that make the shader pack (tools/linux/r3hd_linux_package.py), and the matching LGPL
     source archive, which has to be passed on together with the package

The package contains no file and no shader of the game. It does contain the program code translated from it, like the
releases of this project.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SDK = ROOT / "external/rexglue-sdk"
WORK = ROOT / "private/work/linux"
XENIA = "https://github.com/xenia-canary/xenia-canary.git", "0b2ffa314"  # the pin of tools/g6p89_shader_build.py
sys.path[:0] = [str(ROOT / "tools/linux"), str(ROOT / "tools")]
import m2_prepare  # noqa: E402
import sdk_state  # noqa: E402
import r3hd_linux_build as linux  # noqa: E402  (patch order and build of the SDK)


# Program name: -march. AVX2 brings FMA, which the title uses all the time; without it every use is a call to libm.
CPU_BUILDS = {"standard": "x86-64-v2", "avx2": "x86-64-v3", "avx512": "x86-64-v4"}


def fail(text):
    raise SystemExit(f"NATIVE_RENDERER_LINUX FAIL {text}")


def run(*command, cwd=ROOT, **kw):
    print(">", *command, flush=True)
    if subprocess.run([str(c) for c in command], cwd=cwd, **kw).returncode:
        fail(" ".join(map(str, command)))


def python(*command):
    run(sys.executable, "-B", *command)


def compilers():
    """clang and clang++ in PATH must be version 19; Ubuntu 24.04 calls them clang-19."""
    bin_dir = WORK / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name in ("clang", "clang++"):
        tool = shutil.which(name + "-19")
        link = bin_dir / name
        if tool and not link.exists():
            link.symlink_to(tool)
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    for tool in ("clang", "clang++", "cmake", "ninja", "pkg-config", "git"):
        if not shutil.which(tool):
            fail(f"{tool} is missing; see the packages in the docstring of this script")


def vulkan_patch_inputs(jobs):
    """What g6p208 and g6p209 of the patch chain look for in private/work."""
    glslang = ROOT / "private/work/g6p208/glslang_linux"
    if not (glslang / "StandAlone/glslangValidator").is_file():
        run("cmake", "-S", SDK / "thirdparty/glslang", "-B", glslang, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++", "-DENABLE_GLSLANG_BINARIES=ON",
            "-DENABLE_OPT=OFF", "-DBUILD_TESTING=OFF")
        run("cmake", "--build", glslang, "--target", "glslangValidator", "-j", jobs)
    source = ROOT / f"private/work/g6p87/src_{XENIA[1]}"
    if not (source / "LICENSE").is_file():
        clone = WORK / "xenia"
        if not clone.exists():
            run("git", "clone", "--filter=blob:none", "--no-checkout", XENIA[0], clone)
        source.mkdir(parents=True, exist_ok=True)
        archive = WORK / "xenia-shaders.tar"
        # The hashes in g6p89_shader_build.py are those of a Windows checkout.
        run("git", "-C", clone, "-c", "core.autocrlf=true", "-c", "core.eol=crlf", "archive", "-o", archive, XENIA[1],
            "src/xenia/gpu/shaders", "src/xenia/ui/shaders", "LICENSE")
        run("tar", "-xf", archive, "-C", source)


def sdk(jobs):
    python("tools/r3hd_bootstrap.py", "fetch")
    python("tools/r3hd_bootstrap.py", "symlinks")
    python(HERE / "fetch.py")
    vulkan_patch_inputs(jobs)
    mark = WORK / "sdk-patched"
    steps = linux.patch_chain()
    if mark.exists() and not sdk_state.current(mark, steps):
        sdk_state.reset()
        mark.unlink()
    if not mark.exists():
        # Some patches skip a file that has been changed before, so the chain starts from a clean checkout only.
        if linux.git("status", "--porcelain", "--untracked-files=no", "--ignore-submodules=dirty"):
            fail(f"{SDK} has been changed; move it away and run this again")
        for step in steps:
            python(ROOT / "tools" / step)
        sdk_state.record(mark, steps)
    python(HERE / "sdk_patch.py")
    # The SDK writes the build time into a header of the game: without a fixed time every run would compile everything.
    os.environ["SOURCE_DATE_EPOCH"] = linux.git("log", "-1", "--format=%ct").strip()
    python("tools/r3hd_posix_wait_patch.py")  # waiting threads sleep; Linux only, so not in the common chain
    result = linux.build_sdk(WORK, jobs)
    if not linux.sdk_passed(result):
        print(json.dumps(result, indent=1))
        fail(f"SDK build; log: {WORK / 'sdk-clang.log'}")


def update(data: bytes, target: Path):
    """Writes a file only when it differs, so that Ninja builds no more than needed."""
    if not target.is_file() or target.read_bytes() != data:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def game(project: Path, jobs) -> dict:
    """{program name: build folder}"""
    if not (project / "generated/default/sources.cmake").is_file():
        fail(f"{project} is not the generated project of a finished Windows build")
    tree = WORK / "tree"
    sources = {f"{folder}/{path.name}": path for folder in ("generated/default", "src")
               for path in (project / folder).iterdir() if path.is_file()}
    # The drawing functions with registers as local variables, which the Windows build has written (drawing_code.py).
    drawing = project / "generated/drawing"
    if (drawing / "drawing_code.cmake").is_file():
        sources |= {f"generated/drawing/{path.name}": path for path in drawing.iterdir() if path.suffix in (".cpp", ".cmake")}
    for name in m2_prepare.HOST_FILES:  # what the Windows build prepared from them may be older
        sources[f"src/{name}"] = ROOT / "tools/m2_host" / name
    for name, path in sources.items():
        update(path.read_bytes(), tree / name)
    update(b"generated project with the portable guest exceptions\n", tree / "LMA_PORTABLE_M4.txt")
    prefix = SDK / f"out/install/{linux.SDK_PRESET}"
    builds = {}
    for name, march in CPU_BUILDS.items():
        build = builds[name] = WORK / f"game-{name}"
        # -ffp-contract=off: the compiler must not make FMAs of its own. Then all programs calculate the same.
        flags = f"-march={march} -ffp-contract=off -ffile-prefix-map={ROOT}=."
        run("cmake", "-S", ROOT / "tools/linux/game", "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++", f"-DCMAKE_C_FLAGS={flags}",
            f"-DCMAKE_CXX_FLAGS={flags}", f"-DCMAKE_PREFIX_PATH={prefix}", f"-DR3HD_TREE={tree}",
            "-DR3HD_NATIVE_RENDERER=ON")
        run("cmake", "--build", build, "--target", "r3hd", "-j", jobs)
        # gamesync writes the stamp that the package tool asks for. With an older stamp it would give the changed inputs
        # new dates, and because the builds share them, each would make the others compile everything again. Every file
        # that has changed has a new date already (update() and the SDK's install), so Ninja needs no help.
        (build / linux.HOST_STAMP).unlink(missing_ok=True)
        python("tools/linux/r3hd_linux_build.py", "gamesync", "--out", WORK, "--game-build", build, "--jobs", jobs)
    return builds


def dxc_folder(build: Path) -> Path:
    """The checkout of renderbag/dxc-bin that CMake made for the renderer's own shaders."""
    for line in (build / "CMakeCache.txt").read_text().splitlines():
        if line.startswith("dxc-bin_SOURCE_DIR:"):
            return Path(line.split("=", 1)[1])
    fail("no DXC in the build folder")


def archive_path(out: Path, number: int) -> Path:
    return out / f"Rayman3HD-Linux-build{number:02}.tar.gz"


def package(builds: dict, out: Path, number: int):
    build = builds["standard"]
    # The same name in the file name, the settings window, the terminal and support_report.txt, so that a tester can say
    # which package it was.
    name = f"build{number:02}"
    archive = archive_path(out, number)
    out.mkdir(parents=True, exist_ok=True)
    version = json.loads((ROOT / "config/release/payload.json").read_text(encoding="utf-8"))["version"]
    source = out / f"r3hd-lgpl-source-{version}-linux-x86_64.zip"  # that of an older version can be there as well
    if not source.is_file():
        python("tools/m46_lgpl.py", "package", "--platform", "linux", "--out", out)
    python("tools/linux/r3hd_linux_package.py", "build", "--bin", build, "--lib",
           SDK / f"out/install/{linux.SDK_PRESET}/lib", "--dxc", dxc_folder(build), "--development-id", name,
           "--lgpl-source", source, "--out", archive,
           *(a for n, b in builds.items() if n != "standard" for a in ("--cpu-build", f"{n}={b}")))
    return archive, source


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", type=Path, required=True, help="private/work/rex of the finished Windows build")
    ap.add_argument("--out", type=Path, required=True, help="folder for the package")
    ap.add_argument("--build", type=int, required=True, help="number of this package, one higher than the last")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        fail("Linux x86-64 only")
    if str(ROOT).startswith("/mnt/"):
        fail("clone the repository to the Linux file system, for example to ~/r3hd")
    if archive_path(a.out.resolve(), a.build).exists():
        fail(f"{archive_path(a.out.resolve(), a.build)} exists already")
    compilers()
    sdk(a.jobs)
    builds = game(a.project.resolve(), a.jobs)
    archive, source = package(builds, a.out.resolve(), a.build)
    print(f"NATIVE_RENDERER_LINUX OK\n  {archive}\n  {source}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
