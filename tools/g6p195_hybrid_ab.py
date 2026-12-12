"""Run matched G6-P195 presenter comparisons on the M6 test desktop."""

import argparse
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys

from g6p191_native120_regression import run_m6
from m24_pause_resume import intervals, read_events


ROOT = Path(__file__).resolve().parents[1]
MODES = {
    "orig60": {},
    "fg120": {"R3HD_EXP_FRAMEGEN": "1"},
    "native120": {"R3HD_EXP_NATIVE_FPS": "120"},
    "native240": {"R3HD_EXP_NATIVE_FPS": "240"},
    "hybrid240": {"R3HD_EXP_NATIVE_FPS": "120", "R3HD_EXP_FRAMEGEN": "hybrid"},
}


def distribution(values):
    if not values:
        return {}
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "mean": round(statistics.mean(ordered), 3),
        "median": round(statistics.median(ordered), 3),
        "p95": round(ordered[(len(ordered) - 1) * 95 // 100], 3),
        "p99": round(ordered[(len(ordered) - 1) * 99 // 100], 3),
        "max": round(ordered[-1], 3),
        "sd": round(statistics.pstdev(ordered), 3),
    }


def gpu_distributions(path, started_utc, lo, hi):
    start = datetime.fromisoformat(started_utc).astimezone().replace(tzinfo=None)
    samples = []
    with path.open(encoding="ascii") as sample_file:
        for stamp, power, utilization, memory in csv.reader(sample_file):
            elapsed = (datetime.strptime(stamp, "%Y/%m/%d %H:%M:%S.%f") - start).total_seconds()
            if lo <= elapsed <= hi:
                samples.append((float(power), float(utilization), float(memory)))
    return {name: distribution([row[index] for row in samples]) for index, name in
            enumerate(("adapter_watts", "adapter_utilization_pct", "adapter_memory_mib"))}


def run_case(work, run, args, mode):
    run_output = ROOT / "private/work/m6_runs" / run
    events_path = work / f"{run}.r3ev"
    if run_output.exists() or events_path.exists():
        raise SystemExit(f"Use a fresh tag. Evidence already exists for {run}.")
    gpu_util = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
        text=True,
    )
    if int(gpu_util.strip()) >= 40:
        raise SystemExit("GPU is busy before launch. Deferred the comparison.")
    env = {
        "R3HD_M24_EVENTS": str(events_path),
        "R3HD_HIDDEN_EXTRA": (
            f"--resolution_scale={args.scale},--window_width={1280 * args.scale},"
            f"--window_height={720 * args.scale}"
        ),
        "R3HD_DISPLAY_VSYNC": args.vsync,
        "R3HD_EXP_FRAMEGEN_HIDDEN_TEST": "1",
        "R3HD_EXP_NATIVE_120_SKEL": "on",
        **MODES[mode],
    }
    if args.capture and mode == "hybrid240":
        captures = work / f"{run}_triplets"
        captures.mkdir()
        env["R3HD_EXP_FRAMEGEN_CAPTURE_DIR"] = str(captures)
        env["R3HD_EXP_FRAMEGEN_CAPTURE_MIDPOINT"] = str(args.capture_midpoint)
    if args.subtitles:
        env["R3HD_GAMEPLAY_SUBTITLES"] = "all"
    gpu_path = work / f"{run}.gpu.csv"
    with (gpu_path.open("w", encoding="ascii") as samples,
          (work / f"{run}.perf.log").open("w", encoding="utf-8") as perf_log):
        sampler = subprocess.Popen(
            ["nvidia-smi", "--query-gpu=timestamp,power.draw,utilization.gpu,memory.used",
             "--format=csv,noheader,nounits", "-l", "1"],
            stdout=samples,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            perf = subprocess.Popen(
                [sys.executable, str(ROOT / "tools/m11_perf_sample.py"), run, "--no-gpu", "--wait", "15"],
                stdout=perf_log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            rc, log, _ = run_m6(run, "" if args.boot else args.level, args.seconds, env,
                                schedule=args.schedule)
            perf.wait(timeout=20)
        finally:
            sampler.terminate()
            sampler.wait(timeout=10)
    metadata_path = run_output / "run.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8-sig")) if metadata_path.exists() else {}
    if (rc or metadata.get("exit_code") != 0 or metadata.get("forced_termination") or
            not metadata.get("desktop_isolation_verified") or
            "M23 haptics policy=suppressed physical_pad_drivers=none" not in log):
        raise SystemExit(f"{run} failed the M6 or haptics gate (rc={rc}). See run.json.")
    events = read_events(events_path)
    lo = args.start
    hi = args.stop if args.stop is not None else args.seconds - 1
    # On the non-input desktop DXGI can report OCCLUDED for every submission.
    present = [(t, a, b) for t, a, b in events["present"] if b in (0, 0x087A0001)]
    output_dt = intervals(present, lo, hi)
    return_dt = intervals([(t + call_us / 1_000_000, call_us, hr) for t, call_us, hr in present], lo, hi)
    source_dt = intervals(events["cpswap"], lo, hi)
    perf_path = run_output / "perf_samples.json"
    perf_samples = json.loads(perf_path.read_text(encoding="utf-8"))["samples"] if perf_path.exists() else []
    steady = [sample for sample in perf_samples if lo <= sample["t"] <= hi]
    expected_fg = {"fg120": 60, "hybrid240": 120}.get(mode)
    mode_active = (
        f"source_hz={expected_fg} output_target_hz={expected_fg * 2}" in log
        if expected_fg else "R3HD_FG active=1" not in log
    )
    result = {
        "scope_seconds": [lo, hi],
        "executable_sha256": metadata["executable_sha256"],
        "fg_mode_verified": mode_active,
        "source_fps": round(1000 / statistics.mean(source_dt), 2) if source_dt else None,
        "present_fps": round(1000 / statistics.mean(output_dt), 2) if output_dt else None,
        "occluded_presents": sum(b == 0x087A0001 for t, _, b in present if lo <= t <= hi),
        "failed_presents": sum(lo <= t <= hi and b & 0x80000000 != 0 for t, _, b in events["present"]),
        "source_ms": distribution(source_dt),
        "present_ms": distribution(output_dt),
        # The M24 observation ends after submission accounting. The runtime's
        # DXGI summary below measures the call itself separately.
        "present_completion_observed_ms": distribution(return_dt),
        "present_observation_us": distribution([a for t, a, _ in present if lo <= t <= hi]),
        "fence_waits_us": distribution([a for t, a, _ in events["fencewait"] if lo <= t <= hi]),
        "present_intervals_over_6_25_ms": sum(dt > 1.5 * (1000 / 240) for dt in output_dt),
        "cpu_pct_one_core_approx": distribution([r["cpu_percent_one_core"] for r in steady
                                                 if r["cpu_percent_one_core"] is not None]),
        "working_set_mib_approx": distribution([r["working_set"] / (1024 * 1024) for r in steady]),
        **gpu_distributions(gpu_path, metadata["started_utc"], lo, hi),
        "fg": [line.partition("R3HD_FG ")[2] for line in log.splitlines() if "R3HD_FG " in line],
        "dxgi": [line.partition("R3HD present_stats ")[2] for line in log.splitlines()
                 if "R3HD present_stats " in line],
        "native": [match.group(0) for match in re.finditer(r"sim_hz=[\d.]+ render_hz=[\d.]+", log)],
    }
    (work / f"{run}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(run, {k: v for k, v in result.items() if k not in ("dxgi", "fg", "native")}, flush=True)
    return mode_active


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--level", default="intro_10")
    parser.add_argument("--boot", action="store_true", help="Boot normally from a fresh isolated profile")
    parser.add_argument("--capture", action="store_true", help="Capture up to six hybrid diagnostic images")
    parser.add_argument("--capture-midpoint", type=int, default=180,
                        help="First midpoint ordinal for a bounded --capture")
    parser.add_argument("--schedule", type=Path, help="M6-scoped test input schedule")
    parser.add_argument("--vsync", choices=("off", "on"), default="off")
    parser.add_argument("--subtitles", action="store_true", help="Enable the gameplay subtitle diagnostic preference")
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--scale", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--seconds", type=int, default=24)
    parser.add_argument("--start", type=float, default=10)
    parser.add_argument("--stop", type=float)
    args = parser.parse_args()
    if os.name != "nt" or not re.fullmatch(r"[A-Za-z0-9_-]+", args.tag):
        parser.error("A simple fresh tag and Windows are required.")
    if not 0 <= args.start < (args.stop if args.stop is not None else args.seconds - 1) < args.seconds:
        parser.error("Measurement window must fit inside the run.")
    if args.schedule and not args.schedule.is_file():
        parser.error("The input schedule must be a readable file.")
    if not 1 <= args.capture_midpoint <= 100000:
        parser.error("--capture-midpoint must be in 1..100000.")
    work = ROOT / "private/work/g6p195"
    work.mkdir(exist_ok=True)
    run_ids = []
    status = 0
    try:
        for mode in args.modes:
            run = f"g6p195_{args.tag}_{mode}"
            mode_active = run_case(work, run, args, mode)
            run_ids.append(run)
            status |= not mode_active
    finally:
        if run_ids:
            for script in ("m21_regression.py", "m22_regression.py", "m23_haptics_regression.py"):
                result = subprocess.run([sys.executable, str(ROOT / "tools" / script), "--run", *run_ids],
                                        capture_output=True, text=True, cwd=ROOT)
                lines = (result.stdout + result.stderr).strip().splitlines()
                print(lines[-1] if lines else f"{script} exited {result.returncode}", flush=True)
                status |= bool(result.returncode)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
