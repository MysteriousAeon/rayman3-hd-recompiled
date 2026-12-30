#!/usr/bin/env python3
"""G6-P259: the ordinary life of the game in hidden runs: starting again and again, new game, saves, leaving a level, settings.

  g6p259_life_check.py [starts] [saves] [travel] [settings]     no name: these four, about ten minutes; one game at a time
  g6p259_life_check.py heavy | long | levels                    only when named: about 3, 15 and 25 minutes
  g6p259_life_check.py selftest                                 the judge on made-up logs; no game

starts     four starts with the same folder for saves: title screen, sound, a normal end, the same save files at the end
saves      a new game, killed in the first level right after its autosave; the next start loads that game
travel     one run: load, leave to the title screen, four times; the process must not grow with each round
heavy      two levels with every costly option together (twice the resolution, MSAA, ultrawide, Frame Generation): no picture of the game
           may take over 33 ms after the first ten seconds
long       like travel, ten rounds with the same options; graphics memory too (NVIDIA only, of the whole card, so other programs count)
levels     seven late levels, each loaded from a copy of a registered saved game (tools/m12_save_entry.py), two rounds in one run: the
           second round may not need more memory than the first
settings   the first level with each of six groups of settings (HD+, Vanilla, MSAA, ultrawide, Frame Generation, twice the resolution)

Windows only (tools/run_milestone6.ps1: hidden window, made-up controller input for this process only, no sound to a device, no rumble). Memory and handles are
only read, of the process started here. It does not look at pictures: that something is drawn wrongly is not found here.
"""
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_settings  # noqa: E402
from r3hd_profile_env import profile_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNS, PROFILES, WORK = ROOT / "private/work/m6_runs", ROOT / "private/work/m9_profiles", ROOT / "private/work/g6p259_life"
SAVES = ROOT / "private/saves"
TITLE, LEVEL = "log menumap\\menumap.lvl result=00000000 90", "result=00000000 60"
DOWN = ["axis 301 -32767", "wait 0.3", "axis 301 0", "wait 1.2"]
# Files the game asks for in the original too, although they were never on the disc. Every other warning or error is a finding.
# Lines every run has had since October 2026: files the game asks for in vain, two console paths, a menu picture without an address.
KNOWN = re.compile(r"\[NtCreateFile\] FAILED: path='.*(ubi\.ini|chk\.chk|stream\.h02|\.hxx|\.bif|\.spc|\.bnh|\\World\\|\\transit_\d\.btf)' -> 0xc00000"
                   r"|ResolvePath\(\\D:\\Gamedata\) failed - device not found|VFS: '(ShaderDumpxe:\\CompareBackEnds|\\D:\\Gamedata)' -> \[no device\]"
                   r'|Texture fetch constant \(04024800 [0-9A-F]{8} 003FE1FF 00A80D10 00000203 [0-9A-F]{8}\) has "invalid" type', re.I)


class Counters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in
                ("peak", "working", "a", "b", "c", "d", "pagefile", "peak_pagefile", "private")]


def usage(pid: int) -> dict:
    """{private MB, handles} of our own process, read-only."""
    k, p = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("psapi")
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000 | 0x0010, False, pid)
    if not h:
        return {}
    c, n = Counters(cb=ctypes.sizeof(Counters)), wintypes.DWORD()
    p.GetProcessMemoryInfo(wintypes.HANDLE(h), ctypes.byref(c), c.cb)
    k.GetProcessHandleCount(wintypes.HANDLE(h), ctypes.byref(n))
    k.CloseHandle(wintypes.HANDLE(h))
    return {"private_mb": round(c.private / (1 << 20)), "handles": n.value}


def judge(text: str, exit_code, killed=False) -> dict:
    """What a log says about one run."""
    odd = []
    for line in text.splitlines():
        m = re.search(r"\[(warning|error|critical)\] (.*)", line)
        if m and not KNOWN.search(line):
            odd.append(re.sub(r"\[t\d+\] ", "", m[2])[:160])
    frames = [int(n) for n in re.findall(r"M3 swap count=(\d+)", text)]
    r = {"exit": exit_code, "odd": sorted(set(odd)), "swaps": max(frames, default=0), "sound": len(re.findall(r"__imp__XAudioSubmitRenderDriverFrame", text)),
         "levels": re.findall(r"[\\/]([a-z0-9_]+)\.lvl result=00000000", text, re.I)}
    r["ok"] = (killed or exit_code == 0) and not odd and r["swaps"] > 0 and r["sound"] >= 6   # the counts are written at 1, 2, 4, 8, ...
    return r


def saves(root: str) -> dict:
    d = PROFILES / root
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in sorted(d.rglob("*")) if p.is_file()} if d.is_dir() else {}


def running() -> bool:
    return "r3hd.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq r3hd.exe", "/NH"], capture_output=True, text=True).stdout


def run(name: str, root: str, steps: list, seconds: int, level="", env=None, extra="", watch=(), kill_after=None) -> dict:
    """One hidden run. `watch`: texts of the log; at each, memory and handles are noted 8 s later. `kill_after`: end our process at once
    so many seconds after the log has the text."""
    run_name = next(n for n in (f"g6p259life_{name}_{i}" for i in range(1, 1000)) if not (RUNS / n).exists())
    if running():
        raise SystemExit("another r3hd.exe is running")
    WORK.mkdir(parents=True, exist_ok=True)
    file = WORK / f"{run_name}.steps.txt"
    file.write_text("\n".join(steps) + "\n", encoding="ascii")
    e = {k: v for k, v in os.environ.items() if not k.startswith("R3HD_")}
    e.update(profile_env("hdplus") if env is None else env)
    cmd = [sys.executable, str(ROOT / "tools/m9_license_run.py"), run_name, str(file), "--license-mask", "1", "--seconds", str(seconds), "--play", "--user-root", root]
    cmd += ["--test-level", level] if level else []
    cmd += [f"--extra={extra}"] if extra else []
    used, noted, killed, due = [], 0, False, None
    log = RUNS / run_name / "runtime.log"
    with (WORK / f"{run_name}.driver.log").open("w") as out:
        game = subprocess.Popen(cmd, cwd=ROOT, env=e, stdout=out, stderr=subprocess.STDOUT)
        while game.poll() is None:
            time.sleep(0.5)
            text = log.read_text(errors="replace") if log.is_file() and (watch or kill_after) else ""
            if watch and due is None and sum(len(re.findall(re.escape(w), text, re.I)) for w in watch) > noted:
                due = time.monotonic() + 8
            if kill_after and not killed and re.search(re.escape(kill_after[0]), text, re.I) and due is None:
                due = time.monotonic() + kill_after[1]
            if due and time.monotonic() > due:
                pid, due = json.loads((RUNS / run_name / "process.json").read_text(encoding="utf-8-sig"))["pid"], None
                if kill_after:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
                    killed = True
                else:
                    noted += 1
                    used.append({**usage(pid), "card_mb": card()})
    text = "\n".join(p.read_text(errors="replace") for p in (RUNS / run_name).glob("runtime*.log"))
    return {"run": run_name, "used": used, "killed": killed, **judge(text, game.returncode, killed)}


def card() -> int:
    """MB in use on the whole graphics card, or 0 when unknown."""
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def costly() -> tuple:
    """Every costly option together: (environment, extra arguments)."""
    plan = {k: str(v) for k, v in r3hd_settings.frame_rate_plan("120", "on")["env"].items() if v}
    return ({**profile_env("hdplus"), **plan, "R3HD_EXP_FRAMEGEN_HIDDEN_TEST": "1", "R3HD_MSAA": "on", "R3HD_ULTRAWIDE": "on"},
            "--window_width=2560,--window_height=1072,--resolution_scale=2")


def slow(text: str) -> list:
    """Of every pacing window of the game's own pictures but the first: (longest in ms, how many over 33 ms)."""
    return [(int(m[2]) / 1000, int(m[3])) for m in re.finditer(r"series=guest_swap window=(\d+) .*?max_us=(\d+) .*?over_33ms=(\d+)", text) if int(m[1]) > 1]


def growing(mb: list, allowed=60) -> bool:
    """Whether memory rises with every round. The first round is left out: it fills what every later one uses again."""
    return len(mb) > 3 and mb[-1] - mb[1] > allowed and all(b > a for a, b in zip(mb[1:], mb[2:]))


def show(part: str, r: dict, ok: bool, more=""):
    print(f"{'ok  ' if ok else 'FAIL'} {part:22} exit {r['exit']}, {r['swaps']} pictures, levels {' '.join(dict.fromkeys(r['levels'])) or '-'}{more}"
          + "".join(f"\n       unusual: {x}" for x in r["odd"][:5]), flush=True)
    return ok


def starts(tag: str) -> bool:
    good, before = [], None
    for i in range(4):
        r = run(f"{tag}s", f"g6p259life_{tag}_starts", [TITLE, "wait 6"], 30)
        now = saves(f"g6p259life_{tag}_starts")
        same = before is None or now == before
        good.append(show(f"start {i + 1}", r, r["ok"] and "menumap" in r["levels"] and same, "" if same else ", save files changed"))
        before = now
    return all(good)


LEAVE = ["press 40", "wait 3", *DOWN * 5, "press 44", "wait 2.5", "axis 300 -32767", "wait 0.3", "axis 300 0", "wait 1", "press 44"]
LOAD = [TITLE, "wait 10", "press 40", "wait 12", *DOWN, "press 44", "wait 8", "press 44"]


def save_part(tag: str) -> bool:
    root = f"g6p259life_{tag}_saves"
    a = run(f"{tag}n", root, [TITLE, "wait 10", "press 40", "wait 12", "press 44", "wait 5", "press 44",
                                   "log VIDEOS\\intro.bik result=00000000 30", "wait 10", "press 40", "wait 60"], 130, kill_after=("intro_10.lvl result=00000000", 15))
    kept = saves(root)
    one = show("new game, killed", a, a["ok"] and a["killed"] and bool(kept), f", {len(kept)} save files")
    b = run(f"{tag}l", root, [*LOAD, "log intro_10\\intro_10.lvl " + LEVEL, "wait 12"], 100)
    return show("loaded after the kill", b, b["ok"] and "intro_10" in b["levels"], f", save files {'kept' if set(kept) <= set(saves(root)) else 'LOST'}") and one


def travel(tag: str, rounds=4, env=None, extra="") -> bool:
    """Needs the saved game of part `saves` of the same tag."""
    root = f"g6p259life_{tag}_saves"
    steps = []
    for _ in range(rounds):
        steps += [*LOAD, "log intro_10\\intro_10.lvl " + LEVEL, "wait 12", *LEAVE]
    r = run(f"{tag}t", root, [*steps, TITLE, "wait 12"], 75 * rounds + 60, env=env, extra=extra, watch=("menumap.lvl result=00000000",))
    path = [x for x in r["levels"] if x in ("menumap", "intro_10")]
    mb, cards = ([u.get(k, 0) for u in r["used"]] for k in ("private_mb", "card_mb"))
    grows = growing(mb) or rounds > 4 and mb[-1] - mb[len(mb) // 2] > 60
    return show("load and leave", r, r["ok"] and path.count("intro_10") >= rounds and len(mb) >= rounds and not grows,
                f", MB at each title screen {mb}, handles {[u.get('handles') for u in r['used']]}, whole card {cards}")


def long(tag: str) -> bool:
    return travel(tag, 10, *costly())


LATE = ("fact_40", "flash_20", "knaar_30", "lept_15", "mount_50", "sea_10", "tower_10")


def slots(root: str) -> list:
    """A test folder with one save slot for each of LATE, copied from the registered saves. The levels in the order of the game's list,
    which starts with the last slot."""
    d = PROFILES / root
    for i, level in enumerate(LATE, 1):
        head = next((SAVES / f"{level}_human").rglob("*.header"))
        old, new = head.stem, f"RAY{i}"
        if len(old) != len(new):
            raise SystemExit(f"{level}: the slot is named {old}")
        data = next(p for p in (SAVES / f"{level}_human").rglob(old) if p.is_file())
        to = d / data.parents[2].relative_to(SAVES / f"{level}_human" / "profile")
        (to / "Headers" / "00000001").mkdir(parents=True, exist_ok=True)
        (to / "00000001" / new).mkdir(parents=True)
        names = head.read_bytes().replace(old.encode(), new.encode()).replace(old.encode("utf-16-be"), new.encode("utf-16-be"))
        (to / "Headers" / "00000001" / f"{new}.header").write_bytes(names)
        (to / "00000001" / new / new).write_bytes(data.read_bytes())
    return list(reversed(LATE))


def levels(tag: str) -> bool:
    root = f"g6p259life_{tag}_levels"
    order, steps = slots(root), []
    for i, level in [*enumerate(order)] * 2:
        steps += [*LOAD[:-1], *DOWN * i, "press 44", f"log {level}\\{level}.lvl " + LEVEL, "wait 30", *LEAVE]
    r = run(f"{tag}v", root, [*steps, TITLE, "wait 12"], 1480, watch=("menumap.lvl result=00000000",))
    mb = [u.get("private_mb", 0) for u in r["used"]]
    n = len(LATE)
    return show("seven levels twice", r, r["ok"] and [x for x in r["levels"] if x in LATE] == order * 2 and len(mb) == 2 * n + 1 and mb[2 * n] - mb[n] <= 60,
                f", MB at each title screen {mb}, handles {[u.get('handles') for u in r['used']]}, whole card {[u.get('card_mb') for u in r['used']]}")


def heavy(tag: str) -> bool:
    good = []
    for level in ("wood_11", "fact_40"):
        r = run(f"{tag}h", f"g6p259life_{tag}_heavy", [f"log {level}\\{level}.lvl " + LEVEL, "wait 40"], 58, level, *costly())
        w = slow((RUNS / r["run"] / "runtime.log").read_text(errors="replace"))
        good.append(show(f"heavy {level}", r, r["ok"] and len(w) >= 3 and not any(n for _, n in w), f", longest picture in ms of each 10 s {[round(x, 1) for x, _ in w]}"))
    return all(good)


def settings(tag: str) -> bool:
    hd = profile_env("hdplus")
    plan = {k: str(v) for k, v in r3hd_settings.frame_rate_plan("120", "on")["env"].items() if v}
    groups = {"HD+": (hd, ""), "Vanilla": ({}, ""), "MSAA": ({**hd, "R3HD_MSAA": "on"}, ""),
              "ultrawide": ({**hd, "R3HD_ULTRAWIDE": "on"}, "--window_width=1280,--window_height=536"),
              "Frame Generation": ({**hd, **plan, "R3HD_EXP_FRAMEGEN_HIDDEN_TEST": "1"}, ""), "2x": (hd, "--resolution_scale=2")}
    good = []
    for name, (env, extra) in groups.items():
        r = run(f"{tag}c", f"g6p259life_{tag}_settings", ["log intro_10\\intro_10.lvl " + LEVEL, "wait 14"], 32, "intro_10", env, extra)
        good.append(show(name, r, r["ok"] and "intro_10" in r["levels"]))
    return all(good)


def selftest() -> int:
    base = "[info] [gpu] M3 swap count=300 x\n" + "M2 import=__imp__XAudioSubmitRenderDriverFrame count=1\n" * 8 + "open D:\\gamedatabin\\menumap\\menumap.lvl result=00000000\n"
    known = "[warning] [krnl] [t1] [NtCreateFile] FAILED: path='D:/Ubi.ini' -> 0xc0000022\n"
    checks = [judge(base, 0)["ok"], judge(base + known, 0)["ok"], judge(base, 3)["ok"] is False, judge(base, 1, True)["ok"], judge("", 0)["ok"] is False,
              judge(base + "[error] [gpu] [t9] device removed\n", 0)["odd"] == ["[gpu] device removed"], judge(base.replace("__imp__XAudio", "x"), 0)["ok"] is False,
              judge(base + known.replace("Ubi.ini", "GamedataBIN/fix.lvl"), 0)["ok"] is False, judge(base, 0)["levels"] == ["menumap"], usage(os.getpid())["private_mb"] > 0,
              growing([500, 600, 640, 680]) is True, growing([500, 600, 700, 690]) is False, growing([500, 670, 684, 702]) is False,
              slow("series=guest_swap window=1 max_us=90000 over_33ms=2\nseries=guest_swap window=2 n=6 max_us=40000 over_20ms=1 over_33ms=1\n") == [(40.0, 1)]]
    print(f"G6P259_LIFE_SELFTEST {'PASS' if all(checks) else 'FAIL'} {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


PARTS = {"starts": starts, "saves": save_part, "travel": travel, "long": long, "heavy": heavy, "levels": levels, "settings": settings}


def main() -> int:
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    if set(sys.argv[1:]) - set(PARTS):
        raise SystemExit(__doc__)
    tag = time.strftime("%m%d%H%M")
    names = sys.argv[1:] or [n for n in PARTS if n not in ("long", "heavy", "levels")]
    if {"travel", "long"} & set(names) and "saves" not in names:
        names.insert(0, "saves")
    got = {n: PARTS[n](tag) for n in PARTS if n in names}
    print(f"G6P259_LIFE {'PASS' if all(got.values()) else 'FAIL'} " + ", ".join(f"{k} {'ok' if v else 'FAIL'}" for k, v in got.items()))
    return 0 if all(got.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
