"""posix_crash_test.py [exception_handler_posix.cpp] : what a crash does to the program (tools/r3hd_posix_crash_patch.py). Linux only.

Builds the runtime's own source file with posix_crash_test.cpp. Before the patch the cases "bad" and "ill" stand still for ever."""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    sdk = ROOT / "external/rexglue-sdk"
    source = Path(sys.argv[1]) if sys.argv[1:] else sdk / "src/core/exception_handler_posix.cpp"
    results = []

    def check(ok, label):
        results.append(bool(ok))
        print("PASS" if ok else "FAIL", label)
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "crash_test"
        subprocess.run(["clang++", "-std=c++23", "-O2", "-DNDEBUG", "-DSPDLOG_FMT_EXTERNAL", "-DFMT_HEADER_ONLY", "-I", sdk / "include",
                        "-I", sdk / "thirdparty/fmt/include", "-I", sdk / "thirdparty/spdlog/include", source, Path(__file__).with_suffix(".cpp"), "-o", exe], check=True)
        for case, signal, words in (("good", 0, ""), ("bad", -11, "no access"), ("ill", -4, "unknown instruction")):
            try:
                r = subprocess.run([exe, case], capture_output=True, text=True, timeout=20)
            except subprocess.TimeoutExpired:
                check(False, f"{case}: ends (it stood still)")
                continue
            print("  ", r.stderr.strip())
            check(r.returncode == signal and "taken 2, value 2" in r.stdout and "still here" not in r.stdout, f"{case}: ends with {signal}")
            check(words in r.stderr and (not words or "crash_test + 0x" in r.stderr) and bool(r.stderr) == bool(words), f"{case}: the line on stderr")
    print("POSIX_CRASH_TEST", "PASS" if all(results) else "FAIL", f"{sum(results)}/{len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
