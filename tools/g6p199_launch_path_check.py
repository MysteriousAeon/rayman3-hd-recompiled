#!/usr/bin/env python3
"""G6-P199 (D-421): the normal launch path decides exactly the frame rate plan of its settings.

Runs the real tools/play.ps1 -DryRun (it starts nothing; the agent guard of a real launch is never bypassed) with a
disposable PlayRoot and settings file per case under private/work/g6p199/launch/ and placeholder binaries (only their
presence is checked). play.ps1 computes one table of rate variables ($rateEnv: a value, or (unset) to remove an
inherited one), prints it in a dry run and applies the same table at launch. Stale R3HD_EXP_* values are injected into
play.ps1's own environment; the table must still set or clear every rate variable and clear every research switch.

Checks per case: every rate variable equals r3hd_settings.frame_rate_plan (unset when the plan leaves it empty), every
research switch is unset, the printed mode / output / source match, and play.ps1 exits 0. The runtime half (that
r3hd.exe runs the mode those variables select) is g6p199_runtime_activation.py.

usage: g6p199_launch_path_check.py [--case NAME ...]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as rs  # noqa: E402

WORK = ROOT / "private/work/g6p199"
STUB_BIN = WORK / "placeholder_bin"
GAME_DIR = ROOT / "private/extracted/5841123F"
DIAG = ("R3HD_EXP_NATIVE_120_ALPHA", "R3HD_EXP_NATIVE_120_SKEL_PROBE", "R3HD_EXP_NATIVE_RAND_REPLAY",
        "R3HD_EXP_NATIVE_ZERO_CLOCK", "R3HD_EXP_NATIVE_UNLIMITED_VBLANK_SPIN", "R3HD_EXP_NATIVE_VBLANK_PULLIN",
        "R3HD_EXP_NATIVE_WRITE_CENSUS", "R3HD_EXP_NATIVE_CENSUS_WRITEWATCH", "R3HD_EXP_NATIVE_CENSUS_WATCH",
        "R3HD_EXP_NATIVE_CENSUS_DUMP", "R3HD_EXP_FRAMEGEN_HIDDEN_TEST")
STALE = {"R3HD_EXP_NATIVE_FPS": "240", "R3HD_EXP_NATIVE_120": "decoupled", "R3HD_EXP_FRAMEGEN": "hybrid",
         "R3HD_EXP_FRAMEGEN_OUTPUT_FPS": "300", "R3HD_EXP_NATIVE_120_SKEL": "off",
         "R3HD_EXP_NATIVE_ZERO_CLOCK": "1", "R3HD_EXP_NATIVE_RAND_REPLAY": "0",
         "R3HD_EXP_NATIVE_UNLIMITED_VBLANK_SPIN": "1"}


def v150(prefs=None, preset="hdplus"):
    """A settings file as Windows v1.5.0's engine writes it (schema 3, preferences without frame_rate_limit)."""
    return {"schema": 3, "preset": preset, "preferences": dict(sorted((prefs or {}).items()))}


# name: (settings file content or None, extra play.ps1 args, stale env?, expected limit, expected frame_gen, mode)
CASES = {
    "fresh_default": (None, [], True, "60", "off", "original60"),
    "v150_fg_off": (v150({"display": "fullscreen"}), [], True, "60", "off", "original60"),
    "v150_fg_on": (v150({"display": "fullscreen", "frame_gen": "on"}), [], True, "60", "on", "fg_legacy120"),
    "v150_schema1_custom": ({"schema": 1, "preset": "custom", "base": "hdplus", "overrides": {"frame_gen": "on"}},
                            [], False, "60", "on", "fg_legacy120"),
    "native120": (v150({"frame_rate_limit": "120"}), [], True, "120", "off", "native"),
    "native165": (v150({"frame_rate_limit": "165"}), [], True, "165", "off", "native"),
    "native237": (v150({"frame_rate_limit": "237"}), [], False, "237", "off", "native"),
    "native_unlimited": (v150({"frame_rate_limit": "unlimited"}), [], True, "unlimited", "off", "native_unlimited"),
    "fg120": (v150({"frame_rate_limit": "120", "frame_gen": "on"}), [], True, "120", "on", "fg_legacy120"),
    "fg165": (v150({"frame_rate_limit": "165", "frame_gen": "on"}), [], True, "165", "on", "fg"),
    "fg237": (v150({"frame_rate_limit": "237", "frame_gen": "on"}), [], False, "237", "on", "fg"),
    "fg240": (v150({"frame_rate_limit": "240", "frame_gen": "on"}), [], False, "240", "on", "fg"),
    "fg_on_unlimited": (v150({"frame_rate_limit": "unlimited", "frame_gen": "on"}), [], False, "unlimited", "on",
                        "fg_legacy120"),
    "invalid_500": (v150({"frame_rate_limit": "500", "frame_gen": "off"}), [], True, "60", "off", "original60"),
    "invalid_text": (v150({"frame_rate_limit": "fast"}), [], False, "60", "off", "original60"),
    "invalid_int": (v150({"frame_rate_limit": 144}), [], False, "60", "off", "original60"),
    "explicit_wins": (v150({"frame_rate_limit": "240"}), ["-FrameRateLimit", "144"], True, "144", "off", "native"),
    "explicit_fg_off": (v150({"frame_rate_limit": "165", "frame_gen": "on"}), ["-FrameGen", "off"], False, "165",
                        "off", "native"),
}


def dry_run(case_dir, settings, extra, env_extra):
    if case_dir.exists():
        shutil.rmtree(case_dir)  # our own disposable folder (no junctions are ever created here)
    (case_dir / "play").mkdir(parents=True)
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools/play.ps1"),
            "-GameDir", str(GAME_DIR), "-BinDir", str(STUB_BIN), "-PlayRoot", str(case_dir / "play"),
            "-Profile", "g6p199", "-Display", "windowed", "-DryRun"]
    if settings is not None:
        f = case_dir / "settings.json"
        f.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        args += ["-SettingsFile", str(f)]
    args += extra
    env = {k: v for k, v in os.environ.items() if not k.startswith("R3HD_")}
    env.update(env_extra)
    p = subprocess.run(args, env=env, capture_output=True, text=True, timeout=180,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    table, rate = None, {}
    for line in p.stdout.splitlines():
        if line.startswith("rate env   : "):
            body = line[len("rate env   : "):]
            if body.startswith("inherited"):
                table = "inherited"
            else:
                table = dict(item.split("=", 1) for item in body.split())
        elif line.startswith("frame rate : "):
            rate = dict(item.split("=", 1) for item in line[len("frame rate : "):].split() if "=" in item)
    return p, table, rate


def run_case(name, spec):
    settings, extra, stale, want_limit, want_fg, want_mode = spec
    p, table, rate = dry_run(WORK / "launch" / name, settings, extra, STALE if stale else {})
    plan = rs.frame_rate_plan(want_limit, want_fg)
    problems = []
    if p.returncode != 0:
        problems.append(f"play.ps1 exit {p.returncode}: {p.stderr.strip()[-400:]}")
    if plan["mode"] != want_mode:
        problems.append(f"plan mode {plan['mode']} != {want_mode}")
    if not isinstance(table, dict):
        problems.append(f"rate table {table!r}")
        table = {}
    for k in rs.RATE_ENV:
        want = plan["env"][k] or "(unset)"
        if table.get(k) != want:
            problems.append(f"{k}={table.get(k)!r}, want {want!r}")
    for k in DIAG:
        if table.get(k) != "(unset)":
            problems.append(f"research switch {k}={table.get(k)!r} is not cleared")
    if rate.get("limit") != want_limit or rate.get("mode") != want_mode or rate.get("output") != plan["output_fps"] \
            or rate.get("source") != plan["source_fps"]:
        problems.append(f"printed {rate}")
    return {"case": name, "pass": not problems, "problems": problems, "mode": want_mode, "stale_injected": stale,
            "env": {k: v for k, v in (table or {}).items() if v != "(unset)"},
            "warnings": [l.strip() for l in p.stdout.splitlines() + p.stderr.splitlines() if "frame_rate" in l][:4]}


def diagnostic_case():
    """-DiagnosticRateEnvironment keeps the inherited research variables (the research launchers' path)."""
    p, table, rate = dry_run(WORK / "launch" / "diagnostic_env", None, ["-DiagnosticRateEnvironment"],
                             {"R3HD_EXP_NATIVE_FPS": "144", "R3HD_EXP_NATIVE_120_SKEL": "on"})
    ok = p.returncode == 0 and table == "inherited" and rate.get("mode") == "diagnostic_environment"
    return {"case": "diagnostic_env", "pass": ok, "problems": [] if ok else [f"rc={p.returncode} {table} {rate}"],
            "env": {}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", nargs="*")
    a = ap.parse_args()
    STUB_BIN.mkdir(parents=True, exist_ok=True)
    for name in ("r3hd.exe", "rexruntime.dll", "rexgpu-xenos.dll", "ffmpeg.dll", "mspack.dll"):
        if not (STUB_BIN / name).is_file():  # presence only: a dry run starts nothing
            (STUB_BIN / name).write_bytes(b"g6p199 placeholder\n")
    results = []
    for name, spec in CASES.items():
        if a.case and name not in a.case:
            continue
        r = run_case(name, spec)
        results.append(r)
        print(("PASS " if r["pass"] else "FAIL ") + name + " " + json.dumps(r["env"]) +
              ("" if r["pass"] else " " + "; ".join(r["problems"])))
    if not a.case or "diagnostic_env" in a.case:
        r = diagnostic_case()
        results.append(r)
        print(("PASS " if r["pass"] else "FAIL ") + "diagnostic_env " + json.dumps(r["env"]) +
              ("" if r["pass"] else " " + "; ".join(r["problems"])))
    (WORK / "launch_path_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    fails = sum(not r["pass"] for r in results)
    print(f"G6P199_LAUNCH_PATH_CHECK {'PASS' if not fails else 'FAIL'} cases={len(results)} failures={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
