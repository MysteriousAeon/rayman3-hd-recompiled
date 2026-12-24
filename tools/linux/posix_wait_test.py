"""Builds and runs posix_wait_test.cpp against the installed SDK (tools/r3hd_posix_wait_patch.py). Linux only.

    python3 tools/linux/posix_wait_test.py [--cxx clang++-19]

Before the patch: 99.9 % of a core while nothing happens. With it: less than 2 %, and a signal arrives after 0.1 ms.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1] / "external/rexglue-sdk"
INSTALL = SDK / "out/install/linux-amd64"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cxx", default="clang++")
    a = ap.parse_args()
    if not (INSTALL / "lib/librexruntime.so").is_file():
        print(f"POSIX_WAIT_TEST SKIP (no Linux SDK in {INSTALL})")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        program = Path(tmp) / "posix_wait_test"
        subprocess.run([a.cxx, "-std=c++23", "-O2", "-pthread", "-DSPDLOG_FMT_EXTERNAL", f"-I{INSTALL / 'include'}",
                        f"-I{SDK / 'thirdparty/fmt/include'}", f"-I{SDK / 'thirdparty/spdlog/include'}",
                        str(HERE / "posix_wait_test.cpp"), "-o", str(program), f"-L{INSTALL / 'lib'}", "-lrexruntime",
                        "-Wl,--unresolved-symbols=ignore-in-shared-libs"], check=True)
        done = subprocess.run([str(program)], env=dict(os.environ, LD_LIBRARY_PATH=str(INSTALL / "lib")), timeout=120)
    print("POSIX_WAIT_TEST", "FAIL" if done.returncode else "PASS")
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
