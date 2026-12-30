#!/usr/bin/env python3
"""G6-P255: processor cycles a second of each thread of a running game, from outside (read only).

    python tools/portability/thread_cycles.py PID [SECONDS]

Cycles are the processor's own time stamp counts (QueryThreadCycleTime), so they do not depend on its present clock.
Compared with a slower processor they are only an order of magnitude: another processor needs more or fewer cycles for
the same work.
"""
import ctypes
from ctypes import wintypes
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from m11_perf_sample import k32, thread_ids  # noqa: E402

k32.GetThreadDescription.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]


def cycles(handle):
    v = ctypes.c_ulonglong()
    return v.value if k32.QueryThreadCycleTime(wintypes.HANDLE(handle), ctypes.byref(v)) else None


def main():
    pid, seconds = int(sys.argv[1]), float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    threads = {t: k32.OpenThread(0x0840, False, t) for t in thread_ids(pid)}  # query (limited) information
    first, start = {t: cycles(h) for t, h in threads.items() if h}, time.perf_counter()
    time.sleep(seconds)
    span = time.perf_counter() - start
    rows = []
    for t, c in first.items():
        now, name = cycles(threads[t]), ctypes.c_wchar_p()
        k32.GetThreadDescription(wintypes.HANDLE(threads[t]), ctypes.byref(name))
        if c is not None and now is not None:
            rows.append(((now - c) / span / 1e6, name.value or f"thread {t}"))
    rows.sort(reverse=True)
    for mc, name in rows[:12]:
        print(f"{mc:9.1f} million cycles/s  {name}")
    print(f"{sum(m for m, _ in rows):9.1f} million cycles/s  all {len(rows)} threads, {span:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
