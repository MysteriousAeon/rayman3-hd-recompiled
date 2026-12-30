#!/usr/bin/env python3
"""Turns the native renderer on or off in the generated project (private/work/rex); last *_prepare step of the build.

With R3HD_NATIVE_RENDERER=1 in the environment it converts the title's shaders (R3HD_GAME_DIR/psm) into
private/work/rex/generated/native_renderer and includes native_renderer.cmake in the project. Otherwise it removes that
include again, and the project is exactly the one of a build without the native renderer.

    python tools/native_renderer/prepare.py
"""
from pathlib import Path
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / "private/work/rex"
MARK = "\n# --- native renderer ---\n"
BLOCK = MARK + 'include("${CMAKE_CURRENT_SOURCE_DIR}/../../../tools/native_renderer/native_renderer.cmake")\n'


def main() -> int:
    on = os.environ.get("R3HD_NATIVE_RENDERER") == "1"
    if on:
        game = Path(os.environ.get("R3HD_GAME_DIR") or ROOT / "private/extracted/5841123F")
        if not (game / "psm").is_dir():
            print(f"NATIVE_RENDERER_PREPARE FAIL no psm folder in {game} (set R3HD_GAME_DIR)")
            return 1
        for step in ([HERE / "fetch.py", "--check"],
                     [HERE / "port_game_shaders.py", game / "psm", WORK / "generated/native_renderer"]):
            code = subprocess.run([sys.executable, "-B", *map(str, step)]).returncode
            if code:
                return code
    path = WORK / "CMakeLists.txt"
    text = path.read_text(encoding="utf-8")
    new = text.split(MARK)[0] + (BLOCK if on else "")
    if new != text:
        path.write_text(new, encoding="utf-8")
    print(f"NATIVE_RENDERER_PREPARE OK {'on' if on else 'off'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
