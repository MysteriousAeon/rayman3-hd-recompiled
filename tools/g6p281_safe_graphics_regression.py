#!/usr/bin/env python3
"""G6-P281 (D-510): two starts in a row that failed because of the graphics give basic graphics, on Windows and Linux; the
saved settings are never written. Synthetic sessions only; no game is started."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as rs  # noqa: E402
if os.name == "nt":
    import m43_regression as m  # noqa: E402

BIN, GAME = ROOT / "private/work/rex/out/build/win-amd64-release", ROOT / "private/extracted/5841123F"
fails, count = [], 0


def check(ok, what):
    global count
    count += 1
    if not ok:
        fails.append(what)


reg = rs.load_registry()
HEAVY = dict(render_scale="3", msaa="on", ultrawide="off", frame_gen="off", edge_smoothing="on", picture_scaling="sharp")
KEY = rs.graphics_key(HEAVY)
LOST = {"exit_code": 1, "clean_exit": False, "log": {"last_stage": "presenting", "error_lines": ["[critical] Graphics device lost (probably due to an internal error)"]}}
EARLY = {"exit_code": -1073741819, "clean_exit": False, "crash_report": True, "log": {"last_stage": "swapchain_created", "lines": 40}}
GOOD = {"exit_code": 0, "clean_exit": True, "crash_report": False, "log": {"last_stage": "orderly_exit"}}
CRASH = {"exit_code": -1073741819, "clean_exit": False, "crash_report": True, "log": {"last_stage": "presenting", "error_lines": ["[error] sound"]}}


def write(sessions, records, age=0):
    """oldest first; a record may be (session, active) or (session, active, key)"""
    for i, r in enumerate(records):
        s, active, key = (*r, KEY)[:3]
        d = Path(sessions) / f"20261225-0000{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        f = d / "session.json"
        f.write_text(json.dumps(dict(s, safe_graphics={"key": key, "active": active})), "utf-8")
        if age:
            os.utime(f, (f.stat().st_mtime - age,) * 2)


def active(records, age=0, values=HEAVY):
    with tempfile.TemporaryDirectory() as td:
        write(td, records, age)
        return rs.safe_start(reg, values, Path(td))["active"]


check(not rs.safe_start(reg, HEAVY, Path("nowhere"))["active"], "no sessions: the person's own graphics")
check(not active([(LOST, False)]), "one failure is not enough")
check(active([(LOST, False), (EARLY, False)]), "two in a row: basic graphics")
check(not active([(LOST, False), (GOOD, False), (EARLY, False)]), "a good session between them counts")
check(active([(LOST, False), (EARLY, False), (GOOD, True)]), "a good start with basic graphics keeps them")
check(not active([(CRASH, False), (CRASH, False)]), "an ordinary crash while playing changes nothing")
check(not active([(LOST, False), (LOST, False)], values=dict(HEAVY, msaa="off")), "changed graphics settings are tried")
check(not active([(LOST, False), (LOST, False)], age=25 * 3600), "after a day the settings are tried again")
check(not active([(LOST, False), (LOST, False)], values=dict(HEAVY, **rs.safe_values(reg))), "nothing to lower")
check(set(rs.safe_values(reg)) == set(rs.SAFE_KEYS) and all(v in rs.load_registry()["settings"][k]["values"] or k == "render_scale"
      for k, v in rs.safe_values(reg).items() if "values" in reg["settings"][k]), "every basic value is one the setting offers")
check(rs.graphics_failed({"platform": "linux", "exit_code": 1, "log": {"lines": 9, "swapchain": None}})
      and not rs.graphics_failed({"platform": "linux", "exit_code": -11, "log": {"lines": 9, "swapchain": "1280x720"}})
      and not rs.graphics_failed({"exit_code": 1}) and not rs.graphics_failed({}), "Linux and unfinished records")

STOPPED = {"exit_code": 1, "clean_exit": False, "crash_report": False, "log": {"last_stage": "host_start", "lines": 12}}
check(not active([(STOPPED, False), (STOPPED, False)]), "a start that stops before the graphics card is asked is no graphics failure")
check(active([(dict(STOPPED, crash_report=True), False)] * 2), "a crash while the graphics driver is opened is one")
check(active([(dict(STOPPED, log={"last_stage": "host_start", "error_lines": ["Unable to create graphics provider"]}), False)] * 2), "and so is a driver that cannot be opened")
check(not any(active([(dict(EARLY, exit_code=c, crash_report=False), False)] * 2) for c in rs.ENDED_BY_SOMEONE), "a start that somebody ended is none")

with tempfile.TemporaryDirectory() as td:
    t = Path(td)
    (t / "releases.json").write_text("[]")
    if os.name == "nt":
        home = m.m30.make_home(t, "home")
    else:
        home = t / "home"
        (home / "sessions").mkdir(parents=True)
        (home / "settings.json").write_text(json.dumps(rs.make_settings(reg, "vanilla", None, [], False)), "utf-8")
    f = home / "settings.json"
    data = json.loads(f.read_text("utf-8"))
    pref = {k: v for k, v in HEAVY.items() if reg["settings"][k].get("scope") == "preference"}
    data["preferences"] = dict(data.get("preferences", {}), **pref)
    f.write_text(json.dumps(data), "utf-8")
    before = f.read_bytes()
    r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/r3hd_settings.py"), "resolve", "--settings", str(f), "--sessions", str(home / "sessions")], capture_output=True, text=True)
    first = json.loads(r.stdout)
    KEY = first["safe_graphics"]["key"]
    check(not first["safe_graphics"]["active"] and first["values"]["render_scale"] == "3", "the first start uses the saved settings")
    write(home / "sessions", [(LOST, False, KEY), (LOST, False, KEY)])
    linux = subprocess.run([sys.executable, "-B", str(ROOT / "tools/linux/r3hd_play.py"), "--home", str(home), "--dry-run"], capture_output=True, text=True)
    plan = json.loads(linux.stdout) if linux.returncode == 0 else {}
    check(plan.get("render_scale_option") == "1" and plan.get("safe_graphics", {}).get("active"), "the Linux launcher uses basic graphics " + linux.stderr[-200:])
    linux = subprocess.run([sys.executable, "-B", str(ROOT / "tools/linux/r3hd_play.py"), "--home", str(home), "--dry-run", "--set", "render_scale=2"], capture_output=True, text=True)
    check(linux.returncode == 0 and json.loads(linux.stdout)["render_scale_option"] == "2", "a value named for this start wins")
    if os.name == "nt":
        win = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools/play.ps1"), "-UserHome", str(home), "-DryRun",
                              "-BinDir", str(BIN), "-GameDir", str(GAME)], capture_output=True, text=True)
        said = " ".join((win.stdout + win.stderr).split())
        check(not (BIN / "r3hd.exe").exists() or not GAME.exists() or "uses basic graphics" in said, "the Windows launcher says so: " + said[-300:])
        code, _, d, log, out = m.observed_run(m.LAUNCHER, home, t, "safe", [["dump a", "shot a"]])
        check(code == 0 and "failed twice with your graphics settings" in json.dumps(d), "the window says so")
        if len(sys.argv) > 1:
            from PIL import Image
            Image.open(out / "a.bmp").save(sys.argv[1])
    check(f.read_bytes() == before, "settings.json is never written")

print(f"G6P281_SAFE_GRAPHICS_REGRESSION {'PASS' if not fails else 'FAIL'} {count - len(fails)}/{count}", *fails, sep="\n  ")
sys.exit(bool(fails))
