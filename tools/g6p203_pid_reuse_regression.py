#!/usr/bin/env python3
"""G6-P203 (D-429) regression: the isolation census tells a reused process id from a job process, failing closed.

The census of tools/r3hd_isolated_run.py attributes a window to the job when its owner's id was ever in the job.
Windows reuses process ids, so an unrelated program can later own an id that a finished job process once had.
The runner records each job process's creation time when it first sees it and drops a match only when the process
now holding that id provably started at a different time. Unknown times count as job processes.

Checks (all windows are invisible plain STATIC windows on a private non-input desktop; nothing is shown, focused or
injected, and the input desktop is never touched):
  1. decision table (no processes): live -> ours; never seen -> not ours; seen + same creation time -> ours;
     seen + different creation time -> reuse, not ours; seen + unknown time on either side -> ours (fail closed);
  2. reuse, end to end: an inner guard-only runner whose job record claims a helper's id with another creation
     time does not flag the helper's window, records it under pid_reuse_ignored, and exits 0;
  3. same creation time -> violation and exit 90; unknown recorded time -> violation and exit 90;
  4. genuine: a live job process's window on the runner's desktop -> violation and exit 90;
  5. the outer isolated run recorded no violation and kept the input desktop's foreground;
  6. foreground HWND/PID monitoring (the inner process reports a real window's HWND as its desktop's foreground; nothing
     is activated): reuse -> recorded, not ours; same / unknown time -> input_foreground_to_job_process; a live job
     process's window -> input_foreground_to_job_process.
Set R3HD_ISO_RUNNER to test a runner other than tools/r3hd_isolated_run.py.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = Path(os.environ.get("R3HD_ISO_RUNNER") or ROOT / "tools" / "r3hd_isolated_run.py")
checks = failures = 0

WINDOW = r'''
import ctypes, sys, time
from ctypes import wintypes as wt
u = ctypes.WinDLL("user32", use_last_error=True)
u.CreateWindowExW.restype = wt.HWND
u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
h = u.CreateWindowExW(0, "STATIC", "r3hd-pid-reuse-probe", 0, 0, 0, 8, 8, None, None, None, None)  # never shown
print("WINDOW", int(h or 0), flush=True)
time.sleep(float(sys.argv[1]))
'''

# Runs inside the outer isolated desktop; its own desktop plays the "input desktop" for the inner guard-only runs.
INNER = r'''
import json, subprocess, sys, tempfile
from pathlib import Path
import importlib.util
spec = importlib.util.spec_from_file_location("iso", sys.argv[1]); iso = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iso)
win, out = sys.argv[2], {}
helper = subprocess.Popen([sys.executable, win, "30"], stdout=subprocess.PIPE, text=True)   # outside every inner job
out["helper_window"] = int(helper.stdout.readline().split()[1])
hp = helper.pid
out["helper_ctime_known"] = iso.creation_time(hp) is not None
orig = iso.Job.__init__
real_fg = iso.user32.GetForegroundWindow
tmp = Path(tempfile.mkdtemp(prefix="g6p203_reuse_"))


def fake_foreground(get_hwnd):
    # The guard reads this desktop's foreground through user32.GetForegroundWindow. A non-input desktop has no
    # reliable foreground, so the inner process reports a real window HWND instead: nothing is activated anywhere.
    calls = {"n": 0}
    def fg():
        calls["n"] += 1
        return 0 if calls["n"] == 1 else get_hwnd()   # first call: the "before" foreground
    iso.user32.GetForegroundWindow = fg


for case, born in (("reuse", (iso.creation_time(hp) or 0) + 1), ("same", iso.creation_time(hp)), ("unknown", None)):
    def seeded(self, born=born):
        orig(self)
        self.seen.add(hp); self.born[hp] = born      # as if a finished job process once had this id
    iso.Job.__init__ = seeded
    fake_foreground(lambda: out["helper_window"])
    code = iso.run([sys.executable, "-c", "import time; time.sleep(1.5)"], tmp / f"{case}.log", tmp / f"{case}.json",
                   timeout=60, guard_only=True)
    out[case] = {"code": code, **json.loads((tmp / f"{case}.json").read_text(encoding="utf-8"))}
iso.Job.__init__ = orig


def live_window():
    try:
        for l in (tmp / "live.log").read_text(encoding="utf-8", errors="replace").splitlines():
            if l.startswith("WINDOW "):
                return int(l.split()[1])
    except OSError:
        pass
    return 0


fake_foreground(live_window)
code = iso.run([sys.executable, win, "1.5"], tmp / "live.log", tmp / "live.json", timeout=60, guard_only=True)
iso.user32.GetForegroundWindow = real_fg
out["live"] = {"code": code, **json.loads((tmp / "live.json").read_text(encoding="utf-8"))}
out["helper_pid"] = hp
helper.kill()
print("INNER_RESULT " + json.dumps(out), flush=True)
'''


def check(name, ok, detail=""):
    global checks, failures
    checks += 1
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail and not ok else ""), flush=True)


def main():
    import importlib.util
    spec = importlib.util.spec_from_file_location("iso", RUNNER)
    iso = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(iso)
    own = lambda times: (lambda pid: times.get(pid))
    live, seen, born = {10}, {10, 20, 30, 40, 50}, {20: 111, 30: 111, 40: None, 50: 111}
    now = own({20: 111, 30: 222, 40: 333, 50: None})
    table = {10: True, 99: False, 20: True, 30: False, 40: True, 50: True}
    got = {pid: iso.is_job_owner(pid, live, seen, born, now) for pid in table}
    check("1 decision table: live / unseen / same time / reused / unknown times", got == table, got)

    with tempfile.TemporaryDirectory(prefix="g6p203_pidreuse_") as t:
        tmp = Path(t)
        win, inner = tmp / "window.py", tmp / "inner.py"
        win.write_text(WINDOW, encoding="utf-8")
        inner.write_text(INNER, encoding="utf-8")
        rep, log = tmp / "outer.json", tmp / "outer.log"
        p = subprocess.run([sys.executable, str(RUNNER), "--log", str(log), "--report", str(rep), "--timeout", "180",
                            "--", sys.executable, str(inner), str(RUNNER), str(win)],
                           capture_output=True, text=True, timeout=400)
        outer = json.loads(rep.read_text(encoding="utf-8")) if rep.is_file() else {}
        text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        line = next((l for l in text.splitlines() if l.startswith("INNER_RESULT ")), None)
        r = json.loads(line[len("INNER_RESULT "):]) if line else {}
        hp = r.get("helper_pid")
        flagged = lambda c: [v for v in r.get(c, {}).get("violations", []) if v.get("pid") == hp]
        ignored = [v for v in r.get("reuse", {}).get("pid_reuse_ignored", []) if v.get("pid") == hp]
        census = [v for v in ignored if v.get("kind") == "job_window_on_input_desktop"]
        check("2a reuse: the helper's window is not a violation and the run exits 0",
              r.get("helper_ctime_known") and r.get("reuse", {}).get("code") == 0 and not flagged("reuse"),
              (r.get("reuse", {}).get("code"), flagged("reuse"), text[-400:]))
        check("2b reuse: the window is recorded under pid_reuse_ignored (class STATIC, owner not live)",
              any(v.get("class") in ("Static", "STATIC") for v in census)
              and all(v.get("live") is False for v in census), ignored)
        check("3a same creation time: violation, exit 90", r.get("same", {}).get("code") == 90 and flagged("same"),
              r.get("same", {}).get("violations"))
        check("3b unknown recorded creation time: violation, exit 90 (fail closed)",
              r.get("unknown", {}).get("code") == 90 and flagged("unknown"), r.get("unknown", {}).get("violations"))
        lv = r.get("live", {})
        check("4 genuine: a live job process's window is a violation, exit 90",
              lv.get("code") == 90 and any(v.get("kind") == "job_window_on_input_desktop" and v.get("live") is True
                                            for v in lv.get("violations", [])), lv.get("violations"))
        fgv = lambda c: [v for v in r.get(c, {}).get("violations", [])
                         if v.get("kind") == "input_foreground_to_job_process" and v.get("pid") == hp]
        check("6a foreground, reuse: the helper's foreground HWND/PID is recorded, not ours, under pid_reuse_ignored",
              any(e.get("pid") == hp and e.get("ours") is False
                  for e in r.get("reuse", {}).get("input_foreground_changes", []))
              and any(v.get("kind") == "foreground" and v.get("pid") == hp for v in ignored) and not fgv("reuse"),
              (r.get("reuse", {}).get("input_foreground_changes"), ignored))
        check("6b foreground, same / unknown creation time: input_foreground_to_job_process violation (fail closed)",
              bool(fgv("same")) and bool(fgv("unknown")), (fgv("same"), fgv("unknown")))
        check("6c foreground, genuine: a live job process's window as foreground is a violation",
              any(v.get("kind") == "input_foreground_to_job_process" and v.get("pid") and v.get("pid") != hp
                  for v in lv.get("violations", [])), lv.get("violations"))
        check("5 outer isolated run: no violation, input foreground preserved",
              p.returncode == 0 and outer.get("violations") == [] and outer.get("foreground_preserved") is True,
              (p.returncode, outer.get("violations"), p.stdout[-300:]))

    print(f"G6P203_PID_REUSE_REGRESSION {'PASS' if failures == 0 else 'FAIL'} pass={checks - failures} "
          f"fail={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
