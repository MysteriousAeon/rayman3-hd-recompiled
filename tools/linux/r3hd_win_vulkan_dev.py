#!/usr/bin/env python3
"""Developer-only Windows Vulkan build & hidden RTX validation helper (G6-P207 / D-434).

Builds a completely isolated Windows Vulkan copy of `rexruntime.dll` and `rexgpu-xenos.dll`
(`-DREXGLUE_USE_VULKAN=ON -DREXGLUE_USE_D3D12=OFF`) in `private/work/g6p207/win_vk_sdk` under
`BELOW_NORMAL_PRIORITY_CLASS` (0x4000, D-372) and stages it alongside a copy of `r3hd.exe` in
`private/work/g6p207/win_vk_bin`.

Production Windows D3D12 build outputs (`external/rexglue-sdk/out/build/win-amd64`,
`private/work/rex/out/build/win-amd64-release`) are NEVER modified. This tool is developer-only
for validating the shared Vulkan renderer on the Windows host GPU; D3D12 remains the sole
supported Windows production backend.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "external" / "rexglue-sdk"
DEV_BUILD = ROOT / "private" / "work" / "g6p207" / "win_vk_sdk"
DEV_BIN = ROOT / "private" / "work" / "g6p207" / "win_vk_bin"
PROD_GAME_BIN = ROOT / "private" / "work" / "rex" / "out" / "build" / "win-amd64-release"
BELOW_NORMAL = 0x00004000


def _devenv_env() -> dict[str, str]:
    out = subprocess.check_output(
        'cmd /c "call tools\\devenv.bat >nul 2>&1 && set"',
        cwd=str(ROOT),
        shell=True,
        text=True,
    )
    env: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            env[k] = v
    return env


def cmd_build(args: argparse.Namespace) -> int:
    if sys.platform != "win32":
        print("R3HD_WIN_VULKAN_DEV FAIL: Windows only", file=sys.stderr)
        return 1
    env = _devenv_env()
    jobs = max(1, min(4, int(args.jobs)))
    DEV_BUILD.mkdir(parents=True, exist_ok=True)
    DEV_BIN.mkdir(parents=True, exist_ok=True)
    base_cfg = [
        "cmake",
        "-S",
        str(SDK),
        "-B",
        str(DEV_BUILD),
        "-G",
        "Ninja",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_C_COMPILER=clang",
        "-DCMAKE_CXX_COMPILER=clang++",
        "-DCMAKE_C_FLAGS=-march=x86-64-v2",
        "-DCMAKE_CXX_FLAGS=-march=x86-64-v2",
        "-DCMAKE_CXX_STANDARD=23",
        f"-DCMAKE_RUNTIME_OUTPUT_DIRECTORY={DEV_BIN.as_posix()}",
        f"-DCMAKE_LIBRARY_OUTPUT_DIRECTORY={DEV_BIN.as_posix()}",
        f"-DCMAKE_ARCHIVE_OUTPUT_DIRECTORY={(DEV_BUILD / 'lib').as_posix()}",
    ]
    if not args.rexruntime_only:
        print("Step 1/2: Building Vulkan-only rexgpu-xenos.dll (BELOW_NORMAL, -j %d) ..." % jobs)
        # The runtime of this step is only linked against; step 2 makes the one that is used. Windows has the frame generation's
        # R3HDFG* functions in the D3D12 presenter, which is not in this step.
        subprocess.run(base_cfg + ["-DREXGLUE_USE_VULKAN=ON", "-DREXGLUE_USE_D3D12=OFF", "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,/force:unresolved"],
                       env=env, check=True, creationflags=BELOW_NORMAL)
        built = subprocess.run(
            ["cmake", "--build", str(DEV_BUILD), "--target", "rexgpu-xenos", "-j", str(jobs)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            creationflags=BELOW_NORMAL,
        )
        lines = built.stdout.splitlines()
        print("\n".join([line for line in lines if "error:" in line][:20] + lines[-8:]))
        missing = {name for name in re.findall(r"undefined symbol: (\S+)", built.stdout) if not name.startswith("R3HDFG")}
        if built.returncode or missing:
            print(f"R3HD_WIN_VULKAN_DEV FAIL: rc={built.returncode} undefined={sorted(missing)}", file=sys.stderr)
            return 1
    print("Step 2/2: Building dual-backend rexruntime.dll (D3D12+Vulkan exports, BELOW_NORMAL, -j %d) ..." % jobs)
    subprocess.run(base_cfg + ["-DREXGLUE_USE_VULKAN=ON", "-DREXGLUE_USE_D3D12=ON", "-DCMAKE_SHARED_LINKER_FLAGS="], env=env, check=True, creationflags=BELOW_NORMAL)
    subprocess.run(
        ["cmake", "--build", str(DEV_BUILD), "--target", "rexruntime", "-j", str(jobs)],
        env=env,
        check=True,
        creationflags=BELOW_NORMAL,
    )

    # ReXGlue CMake writes single-config outputs into external/rexglue-sdk/out/win-amd64/.
    # Move only those single-config Vulkan DLLs into DEV_BIN and clean stray top-level .lib files
    # without touching Release/Debug/RelWithDebInfo subdirectories.
    sdk_out = SDK / "out" / "win-amd64"
    for dll_name in ("rexruntime.dll", "rexgpu-xenos.dll", "ffmpeg.dll", "mspack.dll"):
        src_dll = sdk_out / dll_name
        if src_dll.is_file():
            shutil.move(str(src_dll), str(DEV_BIN / dll_name))
    for stray_lib in sdk_out.glob("*.lib"):
        stray_lib.unlink(missing_ok=True)

    r3hd_src = PROD_GAME_BIN / "r3hd.exe"
    if not r3hd_src.is_file():
        print(f"R3HD_WIN_VULKAN_DEV FAIL: missing {r3hd_src}", file=sys.stderr)
        return 1
    shutil.copy2(r3hd_src, DEV_BIN / "r3hd.exe")
    for fallback_dll in ("ffmpeg.dll", "mspack.dll"):
        if not (DEV_BIN / fallback_dll).is_file() and (PROD_GAME_BIN / fallback_dll).is_file():
            shutil.copy2(PROD_GAME_BIN / fallback_dll, DEV_BIN / fallback_dll)
    staged = sorted(p.name for p in DEV_BIN.glob("*.dll"))
    print(f"R3HD_WIN_VULKAN_DEV BUILD PASS bin={DEV_BIN} staged={staged}")
    return 0


def cmd_smoke(args: argparse.Namespace) -> int:
    exe = DEV_BIN / "r3hd.exe"
    if not exe.is_file():
        print(f"R3HD_WIN_VULKAN_DEV SMOKE FAIL: missing {exe}; run `build` first", file=sys.stderr)
        return 1
    env = os.environ.copy()
    env["R3HD_EXE"] = str(exe)
    if args.native_fps:
        env["R3HD_EXP_NATIVE_FPS"] = str(args.native_fps)
        env["R3HD_EXP_NATIVE_120_SKEL"] = "1"
    if args.texture_replace:
        env["R3HD_TEXTURE_REPLACE"] = str(Path(args.texture_replace).resolve())
    ps = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ROOT / "tools" / "run_milestone6.ps1"),
        "-Run",
        args.run,
        "-Schedule",
        args.schedule,
        "-Seconds",
        str(args.seconds),
        "-Play",
    ]
    proc = subprocess.run(ps, env=env, cwd=str(ROOT), check=False)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Developer-only Windows Vulkan build & hidden smoke helper (G6-P207)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pb = sub.add_parser("build")
    pb.add_argument("--jobs", type=int, default=4)
    pb.add_argument("--rexruntime-only", action="store_true")
    ps = sub.add_parser("smoke")
    ps.add_argument("--run", required=True)
    ps.add_argument("--schedule", default="config/m11/menu_exit.txt")
    ps.add_argument("--seconds", type=int, default=60)
    ps.add_argument("--native-fps", type=int, default=0)
    ps.add_argument("--texture-replace", default="")
    args = p.parse_args(argv)
    if args.cmd == "build":
        return cmd_build(args)
    if args.cmd == "smoke":
        return cmd_smoke(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
