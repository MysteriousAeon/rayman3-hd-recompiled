"""Compile and exercise the SDK SDL driver against virtual pads, with no game/window.

By default use the replayed SDK driver. --driver selects a source copy for A/B.
The only instrumentation pauses one consumer immediately before its controller lock.
"""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from g6p155_virtual_sdl import build_virtual_sdl


ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "external/rexglue-sdk"
DRIVER = SDK / "src/input/sdl/sdl_input_driver.cpp"
INSTALL = SDK / "out/install/win-amd64"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=DRIVER)
    parser.add_argument("--runtime-bin", type=Path, default=INSTALL / "bin")
    args = parser.parse_args()
    if not (args.runtime_bin / "rexruntime.dll").is_file():
        parser.error("--runtime-bin must contain rexruntime.dll")
    source = args.driver.read_text(encoding="utf-8")
    drain_start = source.index("std::unique_lock<std::mutex> SDLInputDriver::DrainAndLock()")
    drain_end = source.index("\n}\n", drain_start)
    lock = "  std::unique_lock<std::mutex> guard(controllers_mutex_);"
    drain = source[drain_start:drain_end]
    if drain.count(lock) != 1:
        raise ValueError("expected exactly one controller lock in DrainAndLock")
    source = source[:drain_start] + drain.replace(lock, "  PauseBeforeControllerLock();\n" + lock) + source[drain_end:]
    # Execute the actual launch hook with the same SDL copy as the test driver.
    app = (ROOT / "tools/m2_host/r3hd_app.h").read_text(encoding="utf-8")
    hook = app.split("  void OnPreLaunchModule() override {", 1)[1].split("\n  }\n", 1)[0]
    work = ROOT / "private/work/g6p152"
    work.mkdir(parents=True, exist_ok=True)
    sdl_lib = build_virtual_sdl()
    env = dict(os.environ, R3HD_JOBS="1",
               PATH=f"{args.runtime_bin.resolve()};{INSTALL / 'bin'};{os.environ['PATH']}")
    for name in ("R3HD_PAD_MAP", "SteamVirtualGamepadInfo"):
        env.pop(name, None)
    with tempfile.TemporaryDirectory(dir=work) as output:
        out = Path(output)
        (out / "driver.inc").write_text(source, encoding="utf-8")
        (out / "launch.inc").write_text("void PublishLaunchStyle() {" + hook + "\n}\n", encoding="utf-8")
        exe = out / "sdl_order.exe"
        command = [
            "clang++", "-std=c++23", "-O1", "-fms-runtime-lib=dll", "-DNDEBUG", "-fno-access-control",
            "-DNOMINMAX", "-DWIN32_LEAN_AND_MEAN", "-DREX_HAS_D3D12=1", "-D_CRT_SECURE_NO_WARNINGS",
            "-DSPDLOG_COMPILED_LIB", "-DSPDLOG_FMT_EXTERNAL",
            f"-I{out}", f"-I{SDK / 'include'}", f"-I{INSTALL / 'include'}",
            "tools/g6p152_sdl_order_test.cpp", str(INSTALL / "lib/rexruntime.lib"),
            str(sdl_lib), *(str(INSTALL / "lib" / f"{lib}.lib") for lib in ("spdlog", "fmt")),
            *(f"-l{lib}" for lib in ("user32", "gdi32", "winmm", "imm32", "ole32", "oleaut32",
                                    "version", "uuid", "advapi32", "setupapi", "shell32", "cfgmgr32")),
            "-o", str(exe),
        ]
        compile_command = subprocess.list2cmdline(command)
        subprocess.run(f"tools\\devenv.bat {compile_command}", cwd=ROOT, env=env,
                       creationflags=0x4000, timeout=120, check=True)
        return subprocess.run([exe], env=env, creationflags=0x4000, timeout=30).returncode


if __name__ == "__main__":
    raise SystemExit(main())
