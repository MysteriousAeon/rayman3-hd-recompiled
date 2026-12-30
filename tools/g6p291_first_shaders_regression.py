#!/usr/bin/env python3
"""G6-P291 (D-521) regression: the renderer's shader storage is complete before the first play. No game run, no game data.

1. Host test tools/r3hd_first_shaders_test.cpp with made-up files.  2. The table: shape, no shader code.  3. The place in the start.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import r3hd_first_shaders  # noqa: E402

R = []


def check(what, ok, detail=""):
    R.append(bool(ok))
    if not ok:
        print("FAIL", what, str(detail)[-1500:])


def main():
    cxx = shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None) or shutil.which("g++")
    check("a C++ compiler", cxx)
    if cxx:
        with tempfile.TemporaryDirectory(prefix="g6p291_") as t:
            exe = Path(t) / "first_shaders_test.exe"
            b = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                                str(TOOLS / "r3hd_first_shaders_test.cpp"), "-o", str(exe)], capture_output=True, text=True, errors="replace")
            check("the host test compiles without warnings", b.returncode == 0, b.stderr)
            if b.returncode == 0:
                r = subprocess.run([str(exe)], capture_output=True, text=True)
                check("the host test passes", r.returncode == 0 and "12 checks, 0 failures" in r.stdout, r.stdout)
    check("the table: every shader has its place, no pipeline without its shaders", r3hd_first_shaders.check() == 0)
    app = (TOOLS / "m2_host/r3hd_app.h").read_text(encoding="utf-8")
    start = app[app.index("void OnPreLaunchModule()"):app.index("void OnPostLaunchModule(")]
    check("it runs before the renderer reads its storage", "    CompleteShaderStorage();\n    StartLiveSettings();" in start.replace("\r\n", "\n"))
    prepare = (TOOLS / "m2_prepare.py").read_text(encoding="utf-8")
    check("both headers reach the build", "'r3hd_first_shaders.h'" in prepare and "'r3hd_first_shaders_table.h'" in prepare)
    print(f"G6P291_FIRST_SHADERS {'PASS' if all(R) else 'FAIL'} {sum(R)}/{len(R)}")
    return 0 if all(R) else 1


if __name__ == "__main__":
    sys.exit(main())
