#!/usr/bin/env python3
"""G6-P251 (D-473): free disk space is checked before anything that writes a lot.

    python tools/r3hd_disk_preflight.py JOB            exit 0 = go ahead, 4 = do not start; prints one line
    python tools/r3hd_disk_preflight.py after JOB      free space after the job, and what it took; never stops anything
    python tools/r3hd_disk_preflight.py selftest

Python tools use `with r3hd_disk_preflight.guard(JOB) as go:`, which also looks every two seconds and reports the lowest value.
Every measurement goes to private/work/disk_space.tsv.

Rules, for the drive of this checkout and, for Docker jobs on Windows, also the drive with Docker's disk file:
  below 50 GB free     a warning, the job may start
  below 30 GB free     the job does not start
  peak use of the job  what stays free at its highest point must be 20 GB or more, else it does not start
R3HD_BUILD_MODE=user (docs/BUILDING.md, a build on somebody else's computer): only a job that would not fit is refused.
R3HD_DISK_PREFLIGHT=warn turns a refusal into a warning. Only the maintainer decides that, for one run.
The script measures and reports. It never deletes anything.
"""
import os
import shutil
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

GB = 1024 ** 3
WARN, STOP, KEEP = 50.0, 30.0, 20.0
# Highest extra use of a job in GB, on the safe side.
PEAK = {
    "windows-build": 8.0,   # objects, SDK and game libraries, test programs (1.4 measured over an existing build)
    "incremental-build": 3.0,
    "linux-build": 10.0,    # images, volume and build cache grow Docker's disk file, which never shrinks by itself
    "package": 3.0,         # stage, setup, portable ZIP, source archive
    "test-install": 6.0,    # a full copy of the game data is 2 GB, and an upgrade test holds two at times
    "hidden-run": 1.0,      # raw pictures and sound of one run
}
DOCKER = {"linux-build"}
ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "private/work/disk_space.tsv"


def judge(free_gb, peak_gb):
    """'ok', 'warn' or 'stop', and why."""
    if os.environ.get("R3HD_BUILD_MODE", "").lower() == "user":
        return ("stop", f"the job needs up to {peak_gb:.0f} GB") if free_gb < peak_gb else ("ok", "")
    if free_gb < STOP:
        return "stop", f"below {STOP:.0f} GB"
    if free_gb - peak_gb < KEEP:
        return "stop", f"less than {KEEP:.0f} GB would stay free at the highest point"
    if free_gb < WARN:
        return "warn", f"below {WARN:.0f} GB"
    return "ok", ""


def places(job):
    p = [ROOT]
    if job in DOCKER and os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        p.append(Path(os.environ["LOCALAPPDATA"]))
    seen = {}
    for x in p:  # one entry for each drive; this checkout first, because its value is the one that is logged
        seen.setdefault(os.path.splitdrive(str(x))[0] or str(x), x)
    return list(seen.values())


def note(when, job, free_gb, log=None):
    log = log or LOG
    if log.parent.is_dir():  # a plain checkout has no private folder
        with log.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{when}\t{job}\t{free_gb:.2f}\n")


def started(job, log=None):
    log = log or LOG
    rows = [r.split("\t") for r in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    return next((float(r[3]) for r in reversed(rows) if r[1:3] == ["before", job]), None)


def after(job, lowest=None, usage=shutil.disk_usage, out=print, log=None):
    free, before = usage(ROOT).free / GB, started(job, log)
    note("after", job, free, log)
    text = f"free={free:.1f}GB"
    if before is not None:
        text += f" used={before - free:.1f}GB"
        if lowest is not None:
            note("lowest", job, lowest, log)
            text += f" highest_use={before - lowest:.1f}GB assumed={PEAK[job]:.0f}GB"
            if before - lowest > PEAK[job]:
                text += " (more than assumed: raise PEAK)"
    state = "OK" if free >= WARN else "WARNING"
    out(f"R3HD_DISK_AFTER {state} job={job} {text}" + ("" if state == "OK" else f" (below {STOP if free < STOP else WARN:.0f} GB)"))


@contextmanager
def guard(job, usage=shutil.disk_usage, out=print, log=None, every=2.0):
    """Asks before, watches during and measures after a job. Yields whether it may start."""
    if not check(job, usage, out, log):
        yield False
        return
    low, end = [usage(ROOT).free / GB], threading.Event()

    def watch():
        while not end.wait(every):
            low[0] = min(low[0], usage(ROOT).free / GB)

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        yield True
    finally:
        end.set()
        t.join()
        after(job, min(low[0], usage(ROOT).free / GB), usage, out, log)


def check(job, usage=shutil.disk_usage, out=print, log=None):
    """True = the job may start."""
    peak, go = PEAK[job], True
    for place in places(job):
        free = usage(place).free / GB
        if place == ROOT:
            note("before", job, free, log)
        state, why = judge(free, peak)
        if state == "stop" and os.environ.get("R3HD_DISK_PREFLIGHT") == "warn":
            state, why = "warn", why + "; allowed by R3HD_DISK_PREFLIGHT=warn"
        go = go and state != "stop"
        word = {"ok": "OK", "warn": "WARNING", "stop": "REFUSED"}[state]
        drive = os.path.splitdrive(str(place))[0] or str(place)
        out(f"R3HD_DISK_PREFLIGHT {word} job={job} drive={drive} free={free:.1f}GB peak={peak:.0f}GB" + (f" ({why})" if why else ""))
    return go


def selftest():
    class Usage:
        def __init__(self, gb):
            self.free = gb * GB

    import tempfile
    nolog = Path(tempfile.gettempdir()) / "no such folder" / "x.tsv"

    def run(job, gb):
        lines = []
        return check(job, lambda _: Usage(gb), lines.append, nolog), " ".join(lines)

    saved, mode = os.environ.pop("R3HD_DISK_PREFLIGHT", None), os.environ.pop("R3HD_BUILD_MODE", None)
    rows = [
        ("plenty of space", run("windows-build", 120)[0]),
        ("50 GB is no warning", "OK" in run("windows-build", 50)[1]),
        ("49.9 GB warns and starts", run("package", 49.9)[0] and "WARNING" in run("package", 49.9)[1]),
        ("30 GB starts a small job", run("package", 30)[0]),
        ("29.9 GB starts nothing", not any(run(job, 29.9)[0] for job in PEAK)),
        ("the peak counts above 30 GB", judge(35, 16)[0] == "stop" and judge(35, 14)[0] == "warn"),
        ("no peak lets a job end below the reserve", all(judge(max(STOP, KEEP + p), p)[0] != "stop" for p in PEAK.values())),
    ]
    os.environ["R3HD_DISK_PREFLIGHT"] = "warn"
    rows.append(("the maintainer's switch warns and starts", run("windows-build", 5)[0] and "WARNING" in run("windows-build", 5)[1]))
    del os.environ["R3HD_DISK_PREFLIGHT"]
    os.environ["R3HD_BUILD_MODE"] = "user"
    rows.append(("somebody else's build needs only its own space", run("windows-build", 9)[0] and not run("windows-build", 7)[0]))
    del os.environ["R3HD_BUILD_MODE"]
    if saved is not None:
        os.environ["R3HD_DISK_PREFLIGHT"] = saved
    with tempfile.TemporaryDirectory() as d:
        log, lines, seq = Path(d) / "s.tsv", [], iter([90, 90])
        with guard("package", lambda _: Usage(next(seq, 84)), lines.append, log, 0.01) as go:
            time.sleep(0.1)
        rows.append(("a job is measured before, during and after", go and "used=6.0GB highest_use=6.0GB" in lines[-1] and "raise PEAK" in lines[-1] and len(log.read_text().splitlines()) == 3))
        lines.clear()
        with guard("package", lambda _: Usage(10), lines.append, log, 0.01) as go:
            pass
        rows.append(("a refused job is not measured as run", go is False and len(lines) == 1))
        lines.clear()
        after("package", None, lambda _: Usage(40), lines.append, log)
        rows.append(("low space after a job warns", "WARNING" in lines[0] and "below 50 GB" in lines[0]))
    rows.append(("every job logs the drive of this checkout", all(places(job)[0] == ROOT for job in PEAK)))
    T = ROOT / "tools"
    bat = (T / "build_milestone8.bat").read_text(encoding="utf-8")
    call = "python tools\\r3hd_disk_preflight.py windows-build || exit /b 4"
    rows += [
        ("the full build asks before its first step", bat.count(call) == 1 and bat.index(call) < bat.index("python tools\\m2_runtime_patch.py")),
        ("the full build measures when it has written everything", bat.count("r3hd_disk_preflight.py after windows-build") == 1),
        ("the short build asks", "r3hd_disk_preflight.py incremental-build || exit /b 4" in (T / "build_incremental.bat").read_text(encoding="utf-8")),
        ("the Docker pipeline asks", 'r3hd_disk_preflight.guard("linux-build")' in (T / "linux/r3hd_docker_linux.py").read_text(encoding="utf-8")),
        ("packaging asks", 'r3hd_disk_preflight.guard("package")' in (T / "r3hd_stage.py").read_text(encoding="utf-8")),
        ("the setup test asks", 'r3hd_disk_preflight.guard("test-install")' in (T / "m32_setup_lifecycle.py").read_text(encoding="utf-8")),
    ]
    if mode is not None:
        os.environ["R3HD_BUILD_MODE"] = mode
    bad = [name for name, ok in rows if not ok]
    print(f"R3HD_DISK_PREFLIGHT_SELFTEST {'FAIL ' + '; '.join(bad) if bad else 'PASS'} {len(rows) - len(bad)}/{len(rows)}")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "after" and sys.argv[2] in PEAK:
        after(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) != 2 or sys.argv[1] not in {*PEAK, "selftest"}:
        sys.exit(__doc__)
    sys.exit(selftest() if sys.argv[1] == "selftest" else 0 if check(sys.argv[1]) else 4)
