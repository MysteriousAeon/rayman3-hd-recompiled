"""Run the production SDL watch lifecycle with synthetic events and no device subsystems."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

from g6p152_sdl_order_test import DRIVER, INSTALL, ROOT, SDK


def instrument(source):
    # End the production synchronous setup after event registration. In
    # particular, no gamepad initialization or mappings code can run.
    start = source.index("      // Initialize game controller subsystem")
    end = source.index('\n    });', start)
    source = source[:start] + source[end:]
    source, count = re.subn(
        r"driver->HandleEvent\(\*event\);",
        "if (WatchProbeBeforeEnqueue()) {\n"
        "      driver->HandleEvent(*event);\n"
        "      WatchProbeAfterEnqueue();\n"
        "    }",
        source,
    )
    if count != 1:
        raise ValueError("expected one production watch callback")
    if source.count("SDL_InitSubSystem(") != 1 or "SDL_InitSubSystem(SDL_INIT_EVENTS)" not in source:
        raise ValueError("expected events-only initialization in the test driver")
    return source.replace("SDL_RemoveEventWatch(&WatchEvent, this);",
                          "WatchProbeRemovalStarted();\n  SDL_RemoveEventWatch(&WatchEvent, this);")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=DRIVER)
    parser.add_argument("--include", type=Path, default=SDK / "include")
    parser.add_argument("--runtime-bin", type=Path, default=INSTALL / "bin")
    args = parser.parse_args()
    if not (args.runtime_bin / "rexruntime.dll").is_file():
        parser.error("--runtime-bin must contain rexruntime.dll")
    source = instrument(args.driver.read_text(encoding="utf-8"))
    work = ROOT / "private/work/g6p154"
    work.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, R3HD_JOBS="1", R3HD_NONINTRUSIVE="1",
               PATH=f"{args.runtime_bin.resolve()};{INSTALL / 'bin'};{os.environ['PATH']}")
    with tempfile.TemporaryDirectory(dir=work) as output:
        out = Path(output)
        (out / "driver.inc").write_text(source, encoding="utf-8")
        exe = out / "sdl_watch.exe"
        command = [
            "clang++", "-std=c++23", "-O1", "-fms-runtime-lib=dll", "-DNDEBUG", "-fno-access-control",
            "-DNOMINMAX", "-DWIN32_LEAN_AND_MEAN", "-DREX_HAS_D3D12=1", "-D_CRT_SECURE_NO_WARNINGS",
            "-DSPDLOG_COMPILED_LIB", "-DSPDLOG_FMT_EXTERNAL",
            f"-I{out}", f"-I{args.include.resolve()}", f"-I{SDK / 'include'}", f"-I{INSTALL / 'include'}",
            "tools/g6p154_sdl_watch_test.cpp", str(INSTALL / "lib/rexruntime.lib"),
            *(str(INSTALL / "lib" / f"{lib}.lib") for lib in ("SDL3-static", "spdlog", "fmt")),
            *(f"-l{lib}" for lib in ("user32", "gdi32", "winmm", "imm32", "ole32", "oleaut32",
                                    "version", "uuid", "advapi32", "setupapi", "shell32", "cfgmgr32")),
            "-o", str(exe),
        ]
        subprocess.run(f"tools\\devenv.bat {subprocess.list2cmdline(command)}", cwd=ROOT, env=env,
                       creationflags=0x4000, timeout=90, check=True)
        failed = False
        for mode in ("close", "detach", "destroy"):
            result = subprocess.run([exe, mode], env=env, creationflags=0x4000, timeout=15,
                                    capture_output=True, text=True)
            print(result.stdout, end="", flush=True)
            if result.stderr:
                print(result.stderr, end="", flush=True)
            if result.returncode != 0 or f"G6P154_SDL_WATCH {mode} " not in result.stdout:
                print(f"G6P154_SDL_WATCH {mode} failed (process exit {result.returncode:#x})", flush=True)
                failed = True
        return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
