"""Runs a build tool while cross-compiling for ARM64: instead of the ARM64 program the one of the x64 build with the same
name (CMAKE_CROSSCOMPILING_EMULATOR in windows.cmake).

    python host_tool.py PROGRAM ARGUMENTS...
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
X64 = ROOT / "private/work/rex/out/build/win-amd64-release"

name = Path(sys.argv[1]).name
found = X64 / "plume_tools" / name  # the only one so far
if not found.is_file():
    raise SystemExit(f"host_tool.py: {found} is missing (build the x64 program first)")
raise SystemExit(subprocess.run([str(found), *sys.argv[2:]]).returncode)
