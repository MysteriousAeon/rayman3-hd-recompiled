#!/usr/bin/env python3
"""What our own patches of the runtime need to compile for macOS, applied to a private copy only (G6-P259).

    python3 macos_fixes.py apply SDK_COPY [SDK_SOURCES]
    python3 macos_fixes.py selftest

Not part of any build of the game, and never run on a Mac. The runtime itself has macOS branches; these are Linux functions that
came in with our patches:
  clock_nanosleep    macOS does not have it. All five uses are a sleep of a given length, which nanosleep does as well
  linux/futex.h      only the Linux branch of the wait patch uses it
"""
import sys
from pathlib import Path

SLEEP = ("clock_nanosleep(CLOCK_MONOTONIC, 0, &ts, &ts) == EINTR", "nanosleep(&ts, &ts) != 0 && errno == EINTR")
CHANGES = {     # file: (old, new, how often)
    "include/rex/m16_vblank.h": [(*SLEEP, 1)],
    "include/rex/g6p191_native120_vblank.h": [(*SLEEP, 3)],
    "include/rex/g6p191_native120_pacer.h": [(*SLEEP, 1)],
    "src/core/threading_posix.cpp": [("#include <linux/futex.h>\n", "#if REX_PLATFORM_LINUX\n#include <linux/futex.h>\n#endif\n", 1)],
}


def changed(name: str, text: str) -> str:
    for old, new, count in CHANGES[name]:
        if text.count(old) != count:
            raise SystemExit(f"{name}: expected {count} x {old.strip()!r}, found {text.count(old)}")
        text = text.replace(old, new)
    return text


def apply(root: Path, original: Path) -> int:
    n = 0
    for name in CHANGES:
        data = changed(name, (original / name).read_bytes().replace(b"\r\n", b"\n").decode()).encode()
        if (root / name).read_bytes() != data:
            (root / name).write_bytes(data)
            n += 1
    return n


def selftest() -> int:
    ok = []
    for name, changes in CHANGES.items():
        text = "".join(f"a{old}b" * count for old, _new, count in changes)
        out = changed(name, text)
        ok.append(all(out.count(new) == count for _old, new, count in changes) and "clock_nanosleep" not in out)
        try:
            changed(name, text + changes[0][0])
            ok.append(False)
        except SystemExit:
            ok.append(True)
    print(f"MACOS_FIXES_SELFTEST {'PASS' if all(ok) else 'FAIL'} {sum(ok)} / {len(ok)}")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["selftest"]:
        sys.exit(selftest())
    if len(sys.argv) in (3, 4) and sys.argv[1] == "apply":
        sys.exit(print("macOS:", apply(Path(sys.argv[2]), Path(sys.argv[-1])), "files changed"))
    sys.exit(__doc__)
