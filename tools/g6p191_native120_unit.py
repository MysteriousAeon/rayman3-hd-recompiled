#!/usr/bin/env python3
"""Compiles and runs tools/g6p191_native120_test.cpp: the interpolation and pacing of native high frame rates
(tools/m2_host/r3hd_native120.h). Starts no game and needs no SDK build (logging stub of tools/linux/test_stub). The
runtime suite is g6p191_native120_regression.py."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def main() -> int:
    cxx = shutil.which("clang++") or shutil.which("clang++", path=r"C:\Program Files\LLVM\bin") or shutil.which("g++")
    if not cxx:
        print("G6P191_NATIVE120_UNIT SKIPPED (no C++ compiler)")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "native120_test.exe"
        built = subprocess.run([cxx, "-std=c++20", "-O1", "-w", "-DNOMINMAX", "-D_CRT_SECURE_NO_WARNINGS", "-pthread",
                                f"-I{TOOLS / 'linux/test_stub'}", f"-I{TOOLS}", str(TOOLS / "g6p191_native120_test.cpp"),
                                "-o", str(exe)], capture_output=True, text=True, errors="replace")
        ran = subprocess.run([str(exe)], capture_output=True, text=True) if built.returncode == 0 else built
    print((ran.stdout + ran.stderr).strip()[-3000:])
    print(f"G6P191_NATIVE120_UNIT {'PASS' if ran.returncode == 0 else 'FAIL'}")
    return 1 if ran.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
