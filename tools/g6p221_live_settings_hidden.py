#!/usr/bin/env python3
"""G6-P221 (D-450): settings changed while the game runs, only through tools/run_milestone6.ps1 (hidden window, scoped
test input, muted audio, haptics suppressed, no captures).

    python tools/g6p221_live_settings_hidden.py SCENARIO.json [--tag T]

SCENARIO: {"level", "seconds", "session": {key: value}, "env": {...}, "args": [...], "schedule": "...",
           "steps": [[SECOND, "key=value key=value ..."], ...]}
The launch gets the variables a launcher would set for "session". Each step replaces the one line of the R3HD_LIVE_TEST
file. A step's second counts from the game's own "R3HD live test ready" line. Prints every live line of the log and what
the engine reported between two steps. It measures what the engine did; not what a display showed.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as rs  # noqa: E402

RUNS = ROOT / "private/work/m6_runs"
WORK = ROOT / "private/work/g6p221"
HEADER = (ROOT / "tools/m2_host/r3hd_live_apply.h").read_text(encoding="utf-8")
ENV = {k: e for k, e in re.findall(r'\{"(\w+)", "(\w+)", When::', HEADER)}
SHOW = re.compile(r"R3HD live|R3HD display_vsync|R3HD prompts|R3HD_FG |native_vblank window|native120_pace window|"
                  r"R3HD discord|hud_input_test|seamless_loops|crown|pcset", re.I)


def launch_env(session):
    env = {ENV[k]: v for k, v in session.items() if k in ENV}
    plan = rs.frame_rate_plan(session.get("frame_rate_limit", "60"), session.get("frame_gen", "off"))
    env.update({k: str(v) for k, v in plan["env"].items() if v})
    env["R3HD_PCSET_SESSION"] = ";".join(f"{k}={v}" for k, v in session.items())
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("--tag", default="a")
    a = ap.parse_args()
    sc = json.loads(Path(a.scenario).read_text(encoding="utf-8"))
    name = f"p221_{Path(a.scenario).stem}_{a.tag}"
    WORK.mkdir(parents=True, exist_ok=True)
    steps = WORK / f"{name}.step"
    steps.write_text("0 .\n", encoding="ascii")
    schedule = WORK / f"{name}.schedule.txt"
    schedule.write_text("# G6-P221\n" + sc.get("schedule", ""), encoding="ascii", newline="\n")
    env = dict(os.environ) | launch_env(sc.get("session", {})) | sc.get("env", {})
    env["R3HD_LIVE_TEST"] = str(steps)
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools/run_milestone6.ps1"),
           "-Run", name, "-Seconds", str(sc["seconds"]), "-Schedule", str(schedule.relative_to(ROOT)), "-Play"]
    if sc.get("level"):
        cmd += ["-TestLevel", sc["level"]]
    if sc.get("user_root"):  # a folder under private/work/m9_profiles: a copy of a test save, never the entry itself
        cmd += ["-UserRoot", sc["user_root"]]
    if sc.get("args"):
        cmd += ["-ExtraArgs", ",".join(sc["args"])]
    log = RUNS / name / "runtime.log"
    if log.parent.exists():
        sys.exit(f"{name} exists: choose another --tag")
    with (WORK / f"{name}.launch.log").open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
        start, seq = None, 0
        for second, words in sc["steps"]:
            while proc.poll() is None:
                if start is None:
                    if log.exists() and "R3HD live test ready" in log.read_text(encoding="utf-8", errors="replace"):
                        start = time.monotonic()
                elif time.monotonic() - start >= second:
                    break
                time.sleep(0.05)
            if proc.poll() is not None:
                print("ENDED before step", second, words)
                break
            seq += 1
            steps.write_text(f"{seq} {words} .\n", encoding="ascii")  # the reader waits for the end mark
        proc.wait()
    # A long log is rotated: runtime.1.log is the older part.
    parts = sorted(log.parent.glob("runtime.*.log"), key=lambda p: -int(p.name.split(".")[1])) + [log]
    text = "".join(p.read_text(encoding="utf-8", errors="replace") for p in parts if p.exists())
    for line in text.splitlines():
        if SHOW.search(line):
            print(line[:260])
    meta = json.loads((RUNS / name / "run.json").read_text(encoding="utf-8-sig"))
    print("RUN", {k: meta.get(k) for k in ("exit_code", "forced_termination", "game_foreground_events",
                                           "game_foreground_samples", "error")}, "steps", seq, "of", len(sc["steps"]))
    taken = len(re.findall(r"R3HD live test seq=", text))
    if taken != seq:
        print("TAKEN", taken, "of", seq)
    quiet = "M23 haptics policy=suppressed physical_pad_drivers=none" in text
    print("HAPTICS", "suppressed" if quiet else "NOT PROVEN")
    return 0 if quiet and taken == seq == len(sc["steps"]) and not meta.get("error") else 1


if __name__ == "__main__":
    sys.exit(main())
