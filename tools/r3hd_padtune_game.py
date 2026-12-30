#!/usr/bin/env python3
"""G6-P205 (D-432): the controller stick deadzones and camera sensitivity in the game. Hidden, muted, non-activating
runs only (run_milestone6.ps1 through m9_license_run.py); no controller is opened (D-053), so the scheduled pad state
of the scoped XAM test source (codes 300..303 = lx, ly, rx, ry) passes through the runtime's own deadzones and camera
time (tools/r3hd_padtune.h) as a physical pad's would, behind the test-only switch R3HD_PADTUNE_TEST.

    python tools/r3hd_padtune_game.py TAG [--case base cam50 ...]

Play cases (isolated test level menu_20, entered with -level:, Rayman idle at the start; camera raised first so the orbit
is free, E-315): the camera's horizontal turn under full right-stick holds both ways and a 0.65 hold, then Rayman's
ground speed under left-stick holds of 0.20 / 0.45 / 1.00 forward and back. Camera via m7_live_status (read-only).
  base       no setting (R3HD_PADTUNE_TEST only): the original response, and the reference for the others
  cam75 / cam50 / cam25 / cam20   R3HD_PAD_CAMERA at that percent: turn rate against base
  dzlow      both deadzones 10 %: 0.20 left moves Rayman, 0.65 right turns the camera (base: neither)
  dzhigh     both deadzones 50 %: 0.45 left does not move Rayman (base: it does), full deflection is full speed
  n120base / n120cam50   native 120 FPS rendering (the G6-P202 hidden switches): base and 50 %
  fg120cam50 Frame Generation 120 (hidden test switch) at 50 %
  sweep      E-705 calibration: R3HD_PADTUNE_TEST_DUTY, each listed per-mille duty on a -1 and a +1 hold
  movebase / movedz60   movement only (the camera stays where the level starts it): 0.20 / 0.45 / 1.00 / 0.65
             through the original and the largest left deadzone, the same walking directions
  inverth / invertv   G6-P258 (D-479): the inverted camera, left and right / up and down, against base
Menu case:
  menu       M32's menu path (title -> Help & Options -> back -> New -> name -> intro_10) with deadzones 60 / 60 and
             camera 20 %, inverted camera both: menus are navigated as before (keys give full deflection; the camera time is gameplay-only)
Rows: private/work/padtune/game_TAG.json. The M21 / M22 / M23 haptics judges run on every run afterwards.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import m32_keymap_game as kg  # noqa: E402
import m49_walk_game as wg  # noqa: E402
import r3hd_settings as rs  # noqa: E402

WORK = ROOT / "private" / "work" / "padtune"
LEVEL = "menu_20"
INTERVAL = 0.1
TUNE_VARS = ("R3HD_PADTUNE_TEST", "R3HD_PAD_LEFT_DEADZONE", "R3HD_PAD_RIGHT_DEADZONE", "R3HD_PAD_CAMERA",
             "R3HD_PAD_INVERT")
RATE_MODES = {   # as tools/g6p202_texture_game.py / g6p196_fg_matrix.py set them for hidden runs
    "native120": {"R3HD_EXP_NATIVE_120_SKEL": "on", "R3HD_EXP_NATIVE_FPS": "120"},
    "fg120": {"R3HD_EXP_FRAMEGEN": "1", "R3HD_EXP_FRAMEGEN_HIDDEN_TEST": "1"},
}
CASES = {
    "base": {}, "cam75": {"R3HD_PAD_CAMERA": "75"}, "cam50": {"R3HD_PAD_CAMERA": "50"},
    "cam25": {"R3HD_PAD_CAMERA": "25"}, "cam20": {"R3HD_PAD_CAMERA": "20"},
    "dzlow": {"R3HD_PAD_LEFT_DEADZONE": "10", "R3HD_PAD_RIGHT_DEADZONE": "10"},
    "dzhigh": {"R3HD_PAD_LEFT_DEADZONE": "50", "R3HD_PAD_RIGHT_DEADZONE": "50"},
    "n120base": dict(RATE_MODES["native120"]), "n120cam50": dict(RATE_MODES["native120"], R3HD_PAD_CAMERA="50"),
    "fg120cam50": dict(RATE_MODES["fg120"], R3HD_PAD_CAMERA="50"),
}
# (events relative to the start, window seconds, label, kind)
CAMERA = [([(0.0, 303, -1.0), (1.5, 303, 0.0)], 2.5, "raise", "setup"),
          ([(0.0, 302, 1.0), (2.0, 302, 0.0)], 3.0, "rx +1.00 2s", "turn"),
          ([(0.0, 302, -1.0), (2.0, 302, 0.0)], 3.0, "rx -1.00 2s", "turn"),
          ([(0.0, 302, 0.65), (2.0, 302, 0.0)], 3.0, "rx +0.65 2s", "turn"),
          ([(0.0, 302, -1.0), (0.5, 302, 0.0)], 2.0, "rx -1.00 0.5s", "turn")]
MOVES = [("ly 0.20", 0.20), ("ly 0.45", 0.45), ("ly 1.00", 1.00)]
# E-705 calibration: per-mille duties, each on a -1 then a +1 two-second hold (one duty per push, test only).
SWEEP = [1000, 40, 60, 80, 100, 140, 200, 250, 300, 400, 500, 600, 700, 800, 900, 950]
CASES["sweep"] = {"R3HD_PADTUNE_TEST_DUTY": ",".join(str(d) for d in SWEEP for _ in (0, 1))}


# Movement only (camera left where the level starts it, so both cases walk the same directions): full deflection
# through the largest left deadzone against the original.
# Diagnostic: cam20 with the mouse option on, so the runtime logs the gameplay / Look Mode facts' changes.
CASES["cam20log"] = {"R3HD_PAD_CAMERA": "20", "R3HD_HIDDEN_EXTRA": "--mnk_mouse=true"}
CASES["inverth"] = {"R3HD_PAD_INVERT": "horizontal"}
CASES["invertv"] = {"R3HD_PAD_INVERT": "vertical"}
# Controls: the same with the first push the other way, so `lowbase` has the low camera without an inversion and
# `invertvup` the high camera with one.
CASES["lowbase"] = {}
CASES["invertvup"] = {"R3HD_PAD_INVERT": "vertical"}
CASES["movebase"] = {}
CASES["movedz60"] = {"R3HD_PAD_LEFT_DEADZONE": "60", "R3HD_PAD_RIGHT_DEADZONE": "60"}


# The title's own camera threshold and the partial-push response under a lower sensitivity: 2 s holds from 0.66 to
# 0.84, signs alternating to stay in one arc.
THRESH = [0.66, 0.68, 0.70, 0.72, 0.74, 0.76, 0.78, 0.80, 0.84]
CASES["thresh"] = {}
CASES["thresh75"] = {"R3HD_PAD_CAMERA": "75"}
CASES["thresh50"] = {"R3HD_PAD_CAMERA": "50"}


def camera_segments(case):
    if case.startswith("move"):
        return []
    if case.startswith("thresh"):
        return [CAMERA[0]] + [([(0.0, 302, m * (1 if i % 2 else -1)), (2.0, 302, 0.0)], 3.0,
                               f"rx {m * (1 if i % 2 else -1):+.2f} 2s", "turn") for i, m in enumerate(THRESH)]
    if case in ("lowbase", "invertvup"):
        return [([(0.0, 303, 1.0), (1.5, 303, 0.0)], 2.5, "raise", "setup")] + CAMERA[1:]
    if case != "sweep":
        return CAMERA
    out = [CAMERA[0]]
    for d in SWEEP:
        for sign in (-1.0, 1.0):
            out.append(([(0.0, 302, sign), (2.0, 302, 0.0)], 3.0, f"duty {d} rx {sign:+.2f} 2s", "turn"))
    return out


def axis(run_dir, code, v):
    with (run_dir / "schedule.txt").open("a", encoding="ascii", newline="") as s:
        s.write(f"0 {code} {int(round(v * 32767))}\n")


def samples(run_dir, n):
    done = subprocess.run([sys.executable, str(TOOLS / "m7_live_status.py"), str(run_dir), "--level", LEVEL, "--near", "0",
                           "--samples", str(n), "--interval", str(INTERVAL)], cwd=ROOT, capture_output=True, text=True,
                          timeout=180)
    out = []
    for line in done.stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def turn(trace):
    """Total horizontal turn (degrees, unwrapped) over the window and the steady rate from 0.5 s to the hold's end."""
    if len(trace) < 2:
        return None, None
    total, prev, steady = 0.0, trace[0][1], []
    for t, az, *_ in trace[1:]:
        d = (az - prev + 180.0) % 360.0 - 180.0
        total += d
        prev = az
        steady.append((t, total))
    return round(total, 1), steady

def moving_rate(trace):
    """Median rate over the samples where the camera moves (the hidden run applies schedule lines with a delay of up
    to ~1.5 s, so a fixed window can hold idle samples); the release tail (< 40 % of the upper quartile) is left out."""
    r = [abs(((b[1] - a[1] + 180.0) % 360.0 - 180.0) / (b[0] - a[0])) for a, b in zip(trace, trace[1:]) if b[0] > a[0]]
    mv = sorted(x for x in r if x > 3.0)
    if not mv:
        return 0.0
    q = mv[int(len(mv) * 0.75)]
    core = [x for x in mv if x >= 0.4 * q]
    return round(core[len(core) // 2], 1)


def play_case(tag, case):
    run = f"padtune_{tag}_{case}"
    run_dir = wg.RUNS / run
    segs = camera_segments(case)
    moves = [] if case == "sweep" or case.startswith("thresh") else MOVES + [("ly 0.65", 0.65)] if case.startswith("move") else MOVES
    seconds = 30 + 25 + int(sum(w + 1.5 for _, w, _, _ in segs) * 1.3) + len(moves) * 9
    env = dict(os.environ)
    for k in TUNE_VARS + ("R3HD_PADTUNE_TEST_DUTY", "R3HD_KEYMAP_TEST", "R3HD_HIDDEN_EXTRA", *RATE_MODES["native120"], *RATE_MODES["fg120"]):
        env.pop(k, None)
    env["R3HD_PADTUNE_TEST"] = "1"
    env.update(CASES[case])
    WORK.mkdir(parents=True, exist_ok=True)
    steps = WORK / f"steps_{run}.txt"
    steps.write_text(f"wait {seconds - 8}\n", encoding="ascii")
    log = (WORK / f"{run}.driver.log").open("w")
    proc = subprocess.Popen([sys.executable, str(TOOLS / "m9_license_run.py"), run, str(steps), "--license-mask", "1",
                             "--seconds", str(seconds), "--play", "--test-level", LEVEL], cwd=ROOT, stdout=log,
                            stderr=subprocess.STDOUT, env=env)
    row = {"run": run, "case": case, "env": CASES[case], "level": LEVEL, "entry": "isolated test-only (-level:)",
           "segments": [], "moves": []}
    wg.LEVEL = LEVEL
    try:
        err = wg.wait_level(proc, run_dir, 25)
        if err:
            row["error"] = err
            return row
        for events, window, label, kind in segs:
            t_on = time.time()
            timers = [threading.Timer(t, axis, (run_dir, c, v)) for t, c, v in events]
            for tm in timers:
                tm.start()
            got = samples(run_dir, int(window / INTERVAL))
            for tm in timers:
                tm.join()
            trace = []
            for r in got:
                if r.get("camera") and r.get("rayman"):
                    c, p = r["camera"], r["rayman"]
                    trace.append([round(r["t"] - t_on, 2), round(math.degrees(math.atan2(c[1] - p[1], c[0] - p[0])), 1),
                                  round(math.hypot(c[0] - p[0], c[1] - p[1]), 2), round(c[2] - p[2], 2)])
            total, steady = turn(trace)
            hold_end = max(t for t, c, v in events if v == 0.0)
            pts = [(t, a) for t, a in (steady or []) if 0.5 <= t <= hold_end]
            rate = round((pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0]), 1) if len(pts) >= 2 and pts[-1][0] > pts[0][0] else None
            seg = {"label": label, "kind": kind, "total_deg": total, "steady_deg_per_s": rate, "samples": len(trace),
                   "moving_deg_per_s": moving_rate(trace),
                   "trace_t_az_dist_h": trace}
            row["segments"].append(seg)
            print(f"  {case} {label}: total {total} deg, steady {rate} deg/s, samples {len(trace)}", flush=True)
            time.sleep(1.5)
        for label, m in moves:
            v = round(m * 32767)
            fwd = wg.segment(run_dir, lambda: axis(run_dir, 301, m), lambda: axis(run_dir, 301, 0.0), hold=2.5)
            time.sleep(1.2)
            back = wg.segment(run_dir, lambda: axis(run_dir, 301, -m), lambda: axis(run_dir, 301, 0.0), hold=2.5)
            time.sleep(1.2)
            row["moves"].append({"label": label, "value": v, "forward": fwd, "back": back})
            print(f"  {case} {label}: forward {fwd.get('speed')} back {back.get('speed')}", flush=True)
    finally:
        row.update(kg.finish(proc, log, run_dir, seconds))
    text = kg.runtime_log(run_dir)
    st = re.search(r"R3HD padtune state=(\w+) (left_deadzone=\d+ right_deadzone=\d+ camera=\d+(?: invert=\w+)?)", text)
    row["padtune_line"] = st.group(0) if st else None
    row["pushes"] = [(int(a), int(b), int(c) if c else None) for a, b, c in
                     re.findall(r"R3HD padtune_test push polls=(\d+) turning=(\d+)(?: duty=(\d+))?", text)]
    return row


def menu_case(tag):
    km = rs.load_keymap()
    extra, _ = kg.launch_args(km, "modern", {})
    eff = rs.resolve_keyboard(km)["effective"]
    sc = kg.sdl_scancodes(km)
    for k in TUNE_VARS:
        os.environ.pop(k, None)
    os.environ.update(R3HD_PADTUNE_TEST="1", R3HD_PAD_LEFT_DEADZONE="60", R3HD_PAD_RIGHT_DEADZONE="60",
                      R3HD_PAD_CAMERA="20", R3HD_PAD_INVERT="both")
    try:
        row = kg.menu(f"padtune{tag}menu", eff, sc, extra)
    finally:
        for k in TUNE_VARS:
            os.environ.pop(k, None)
    text = kg.runtime_log(kg.RUNS / row["run"])
    st = re.search(r"R3HD padtune state=(\w+) (left_deadzone=\d+ right_deadzone=\d+ camera=\d+(?: invert=\w+)?)", text)
    row.update(case="menu", padtune_line=st.group(0) if st else None)
    row["pass"] = bool(row["intro_10_loaded"] and row["exit_code"] == 0 and st and st.group(1) == "custom")
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--case", nargs="*", choices=list(CASES) + ["menu"], default=list(CASES) + ["menu"])
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9]+", a.tag):
        ap.error("TAG: letters and digits")
    rows = []
    for case in a.case:
        rows.append(menu_case(a.tag) if case == "menu" else play_case(a.tag, case))
        WORK.mkdir(parents=True, exist_ok=True)
        (WORK / f"game_{a.tag}.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
        time.sleep(3)
    for row in rows:
        row["judges"] = kg.judges(row["run"])
        summary = {k: row.get(k) for k in ("padtune_line", "exit_code", "game_foreground_events", "error",
                                           "intro_10_loaded", "pushes")}
        summary["turns"] = {s["label"]: (s["total_deg"], s.get("moving_deg_per_s")) for s in row.get("segments", [])}
        summary["heights"] = {s["label"]: [s["trace_t_az_dist_h"][i][3] for i in (0, -1)] for s in row.get("segments", [])
                              if s.get("trace_t_az_dist_h")}
        summary["moves"] = {m["label"]: (m["forward"].get("speed"), m["back"].get("speed")) for m in row.get("moves", [])}
        print(f"PADTUNE_GAME {row['case']} {row['run']} " + json.dumps(summary), flush=True)
        print("  judges: " + " | ".join(row["judges"].values()), flush=True)
    (WORK / f"game_{a.tag}.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    judged = all("PASS" in j for r in rows for j in r["judges"].values())
    ran = all(r.get("exit_code") == 0 and not r.get("error") and not r.get("game_foreground_events") for r in rows)
    print(f"R3HD_PADTUNE_GAME runs={len(rows)} ran_clean={ran} judges={'PASS' if judged else 'FAIL'}")
    return 0 if ran and judged else 1


if __name__ == "__main__":
    raise SystemExit(main())
