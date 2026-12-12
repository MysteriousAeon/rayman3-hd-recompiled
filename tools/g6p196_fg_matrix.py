"""G6-P196: capture-free native / generalized 2x frame-generation timing matrix on the M6 test desktop.

Modes (any number, run sequentially, never concurrently):
  orig60          original 60 Hz renderer
  fg120           published 60 -> 120 frame generation (R3HD_EXP_FRAMEGEN=1)
  native<N>       native rendering capped at N FPS (61..360), skeletal interpolation on
  nativeunlimited native Unlimited
  fg<N>           generalized hybrid: R3HD_EXP_FRAMEGEN=hybrid R3HD_EXP_FRAMEGEN_OUTPUT_FPS=N (121..360)
  hybrid240       G6-P195 legacy selection (R3HD_EXP_NATIVE_FPS=120 R3HD_EXP_FRAMEGEN=hybrid)
Suffix "_nopull" disables the G6-P196 late-slot vblank pull-in for an A/B control.

Per mode it records source (command-processor swap) and output (Present call) interval distributions,
long-interval counts relative to the configured periods, simulation rate, frame-generation window
summaries, pacer and vblank statistics, CPU, adapter load and power. Physical scanout is not measured.

Example: python tools/g6p196_fg_matrix.py t1 --modes native240 fg240 --scale 2
"""

import argparse
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys

from g6p191_native120_regression import run_m6
from g6p195_hybrid_ab import distribution, gpu_distributions
from m24_pause_resume import intervals, read_events

ROOT = Path(__file__).resolve().parents[1]
OCCLUDED = 0x087A0001


def mode_env(mode):
    """(env, source_hz, output_hz, expect_fg_line) for a mode name; raises ValueError when unknown."""
    base = mode.removesuffix("_nopull")
    env = {"R3HD_EXP_NATIVE_120_SKEL": "on"}
    if mode.endswith("_nopull"):
        env["R3HD_EXP_NATIVE_VBLANK_PULLIN"] = "0"
    if base == "orig60":
        return {}, 60.0, 60.0, None
    if base == "fg120":
        return {"R3HD_EXP_FRAMEGEN": "1"}, 60.0, 120.0, "source_hz=60 output_target_hz=120"
    if base == "hybrid240":
        env.update({"R3HD_EXP_NATIVE_FPS": "120", "R3HD_EXP_FRAMEGEN": "hybrid"})
        return env, 120.0, 240.0, "source_hz=120 output_target_hz=240"
    if base == "nativeunlimited":
        env["R3HD_EXP_NATIVE_FPS"] = "unlimited"
        return env, 0.0, 0.0, None
    m = re.fullmatch(r"native(\d+)", base)
    if m and 61 <= int(m.group(1)) <= 360:
        env["R3HD_EXP_NATIVE_FPS"] = m.group(1)
        hz = float(m.group(1))
        return env, hz, hz, None
    m = re.fullmatch(r"fg(\d+)", base)
    if m and 121 <= int(m.group(1)) <= 360:
        out = int(m.group(1))
        env.update({"R3HD_EXP_FRAMEGEN": "hybrid", "R3HD_EXP_FRAMEGEN_OUTPUT_FPS": str(out)})
        src = out / 2
        src_text = f"{src:g}"
        return env, src, float(out), f"source_hz={src_text} output_target_hz={out}"
    raise ValueError(mode)


def core_sd(values):
    """Standard deviation of the p05..p95 core (ms)."""
    if len(values) < 20:
        return None
    s = sorted(values)
    lo, hi = s[len(s) * 5 // 100], s[(len(s) - 1) * 95 // 100]
    core = [v for v in s if lo <= v <= hi]
    return round(statistics.pstdev(core), 4)


def long_runs(values, period_ms):
    """Counts of intervals beyond 1.5 periods and the median spacing (in intervals) between them."""
    if not period_ms:
        return {}
    idx = [i for i, v in enumerate(values) if v > 1.5 * period_ms]
    gaps = [b - a for a, b in zip(idx, idx[1:])]
    return {"over_1_5x": len(idx), "per_s": None, "median_spacing_frames": statistics.median(gaps) if gaps else None,
            "short_lt_0_75x": sum(v < 0.75 * period_ms for v in values)}


def analyze_triplets(cap_dir):
    """Pure-Python R10G10B10A2 triplet check (subsampled): the midpoint must lie between its sources."""
    out = []
    for meta_path in sorted(cap_dir.glob("triplet_*_meta.txt")):
        meta = dict(kv.split("=", 1) for kv in meta_path.read_text(encoding="ascii").split() if "=" in kv)
        w, h, pitch = int(meta["w"]), int(meta["h"]), int(meta["row_pitch"])
        stem = meta_path.name[:-len("_meta.txt")]
        imgs = [(cap_dir / f"{stem}_{n}.raw").read_bytes() for n in ("prev", "mid", "curr")]
        d_lin = d_prev = d_curr = d_pc = 0.0
        n = 0
        for y in range(0, h, 8):
            row = y * pitch
            for x in range(0, w, 8):
                o = row + x * 4
                px = []
                for img in imgs:
                    v = int.from_bytes(img[o:o + 4], "little")
                    px.append(((v & 1023) + ((v >> 10) & 1023) + ((v >> 20) & 1023)) / 3069.0)
                p0, m, p1 = px
                d_lin += abs(m - 0.5 * (p0 + p1))
                d_prev += abs(m - p0)
                d_curr += abs(m - p1)
                d_pc += abs(p1 - p0)
                n += 1
        out.append({"triplet": stem, "w": w, "h": h, "guest_seq": meta.get("guest_seq"),
                    "mode": meta.get("mode"),
                    "mid_vs_blend": round(d_lin / n, 5), "mid_vs_prev": round(d_prev / n, 5),
                    "mid_vs_curr": round(d_curr / n, 5), "prev_vs_curr": round(d_pc / n, 5),
                    "nonblank": d_prev + d_curr > 0 or any(any(i[:4096]) for i in imgs)})
    return out


def run_case(work, run, args, mode):
    env_mode, src_hz, out_hz, fg_line = mode_env(mode)
    env_mode = {**env_mode, **dict(kv.split("=", 1) for kv in args.env)}  # G6-P198: explicit A/B variables
    run_output = ROOT / "private/work/m6_runs" / run
    events_path = work / f"{run}.r3ev"
    if run_output.exists() or events_path.exists():
        raise SystemExit(f"Use a fresh tag. Evidence already exists for {run}.")
    util = int(subprocess.check_output(
        ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], text=True).strip())
    if util >= 40:
        raise SystemExit("GPU is busy before launch. Deferred the comparison.")
    env = {
        "R3HD_M24_EVENTS": str(events_path),
        "R3HD_HIDDEN_EXTRA": (f"--resolution_scale={args.scale},--window_width={1280 * args.scale},"
                              f"--window_height={720 * args.scale}"),
        "R3HD_DISPLAY_VSYNC": args.vsync,
        "R3HD_EXP_FRAMEGEN_HIDDEN_TEST": "1",
        **env_mode,
    }
    cap_dir = None
    if args.capture and mode.startswith("fg"):
        # Bounded diagnostic: the engine records at most two triplets (six readbacks) per process.
        cap_dir = work / f"{run}_cap"
        cap_dir.mkdir(parents=True, exist_ok=False)
        env["R3HD_EXP_FRAMEGEN_CAPTURE_DIR"] = str(cap_dir)
        env["R3HD_EXP_FRAMEGEN_CAPTURE_MIDPOINT"] = str(args.capture)
    gpu_path = work / f"{run}.gpu.csv"
    with (gpu_path.open("w", encoding="ascii") as samples,
          (work / f"{run}.perf.log").open("w", encoding="utf-8") as perf_log):
        sampler = subprocess.Popen(
            ["nvidia-smi", "--query-gpu=timestamp,power.draw,utilization.gpu,memory.used",
             "--format=csv,noheader,nounits", "-l", "1"],
            stdout=samples, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            perf = subprocess.Popen(
                [sys.executable, str(ROOT / "tools/m11_perf_sample.py"), run, "--no-gpu", "--wait", "15"],
                stdout=perf_log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            rc, log, _ = run_m6(run, "" if args.boot else args.level, args.seconds, env, schedule=args.schedule)
            perf.wait(timeout=20)
        finally:
            sampler.terminate()
            sampler.wait(timeout=10)
    meta_path = run_output / "run.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig")) if meta_path.exists() else {}
    if (rc or meta.get("exit_code") != 0 or meta.get("forced_termination") or
            not meta.get("desktop_isolation_verified") or
            "M23 haptics policy=suppressed physical_pad_drivers=none" not in log):
        raise SystemExit(f"{run} failed the M6 or haptics gate (rc={rc}). See run.json.")
    ev = read_events(events_path)
    lo = args.start
    hi = args.stop if args.stop is not None else args.seconds - 1
    present = [(t, a, b) for t, a, b in ev["present"] if b in (0, OCCLUDED)]
    out_dt = intervals(present, lo, hi)
    src_dt = intervals(ev["cpswap"], lo, hi)
    perf_path = run_output / "perf_samples.json"
    perf_samples = json.loads(perf_path.read_text(encoding="utf-8"))["samples"] if perf_path.exists() else []
    steady = [s for s in perf_samples if lo <= s["t"] <= hi]
    sims = [float(x) for x in re.findall(r"sim_hz=([\d.]+) render_hz=", log)]
    renders = [float(x) for x in re.findall(r"render_hz=([\d.]+)", log)]
    if fg_line:
        verified = fg_line in log and "R3HD_FG active=1" in log
    else:
        verified = "R3HD_FG active=1" not in log
    if src_hz and "native" in mode:
        verified = verified and (f"target_x2={int(round(src_hz * 2))}" in log)
    if mode.startswith("fg") and mode != "fg120":
        verified = verified and f"source_x2={int(round(src_hz * 2))}" in log
    src_period = 1000.0 / src_hz if src_hz else None
    out_period = 1000.0 / out_hz if out_hz else None
    result = {
        "mode": mode,
        "env": env_mode,
        "scope_seconds": [lo, hi],
        "scale": args.scale,
        "level": "boot" if args.boot else args.level,
        "executable_sha256": meta.get("executable_sha256"),
        "mode_verified": verified,
        "target_source_hz": src_hz,
        "target_output_hz": out_hz,
        "source_fps": round(1000 / statistics.mean(src_dt), 3) if src_dt else None,
        "present_fps": round(1000 / statistics.mean(out_dt), 3) if out_dt else None,
        "occluded_presents": sum(b == OCCLUDED for t, _, b in present if lo <= t <= hi),
        "failed_presents": sum(lo <= t <= hi and b & 0x80000000 != 0 for t, _, b in ev["present"]),
        "source_ms": distribution(src_dt),
        "present_ms": distribution(out_dt),
        "source_core_sd_ms": core_sd(src_dt),
        "present_core_sd_ms": core_sd(out_dt),
        "source_long": long_runs(src_dt, src_period),
        "present_long": long_runs(out_dt, out_period),
        "fence_waits_us": distribution([a for t, a, _ in ev["fencewait"] if lo <= t <= hi]),
        "sim_hz": distribution(sims[2:]) if len(sims) > 3 else {},
        "render_hz": distribution(renders[2:]) if len(renders) > 3 else {},
        "cpu_pct_one_core_approx": distribution([r["cpu_percent_one_core"] for r in steady
                                                 if r["cpu_percent_one_core"] is not None]),
        "working_set_mib_approx": distribution([r["working_set"] / (1024 * 1024) for r in steady]),
        **gpu_distributions(gpu_path, meta.get("started_utc"), lo, hi),
        "fg": [ln.partition("R3HD_FG ")[2] for ln in log.splitlines() if "R3HD_FG " in ln][-6:],
        "pacer": [ln.partition("native120_pace ")[2] for ln in log.splitlines() if "native120_pace " in ln][-4:],
        "vblank": [ln.partition("G6P196 native_vblank ")[2] for ln in log.splitlines()
                   if "G6P196 native_vblank " in ln][-4:],
        "native_lines": [ln.partition("G6P191 native120 ")[2] for ln in log.splitlines()
                         if "G6P191 native120 mode=" in ln][-3:],
        # G6-P196 continuation: lost hybrid locks and per-window presentation tails.
        "cadence_events": [ln.partition("R3HD_FG cadence_event ")[2] for ln in log.splitlines()
                           if "R3HD_FG cadence_event " in ln],
        "fg_windows": [dict(kv.split("=", 1) for kv in ln.partition("R3HD_FG stats ")[2].split() if "=" in kv)
                       for ln in log.splitlines() if "R3HD_FG stats " in ln],
        "superseded_total": sum(int(m) for m in re.findall(r"R3HD_FG stats .*? superseded=(\d+)", log)),
    }
    if cap_dir is not None:
        result["captures"] = analyze_triplets(cap_dir)
    for key in ("source_long", "present_long"):
        if result[key] and result[key].get("over_1_5x") is not None:
            result[key]["per_s"] = round(result[key]["over_1_5x"] / max(1e-9, hi - lo), 2)
    (work / f"{run}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    brief = {k: result[k] for k in ("mode_verified", "source_fps", "present_fps", "source_long", "present_long",
                                    "present_core_sd_ms")}
    brief["p95/p99/max"] = (result["present_ms"].get("p95"), result["present_ms"].get("p99"),
                            result["present_ms"].get("max"))
    brief["sim_hz_med"] = result["sim_hz"].get("median")
    brief["watts_med"] = result["adapter_watts"].get("median")
    brief["gpu_med"] = result["adapter_utilization_pct"].get("median")
    brief["superseded"] = result["superseded_total"]
    brief["cadence_events"] = len(result["cadence_events"])
    if result.get("captures"):
        brief["captures"] = [(c["mid_vs_blend"], c["mid_vs_prev"], c["mid_vs_curr"]) for c in result["captures"]]
    print(run, brief, flush=True)
    return verified


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tag")
    parser.add_argument("--modes", nargs="+", required=True)
    parser.add_argument("--level", default="intro_10")
    parser.add_argument("--boot", action="store_true")
    parser.add_argument("--schedule", type=Path)
    parser.add_argument("--vsync", choices=("off", "on"), default="off")
    parser.add_argument("--scale", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--seconds", type=int, default=24)
    parser.add_argument("--start", type=float, default=10)
    parser.add_argument("--stop", type=float)
    parser.add_argument("--capture", type=int, default=0,
                        help="fg modes only: record two bounded triplets starting at this midpoint count")
    parser.add_argument("--env", nargs="*", default=[],
                        help="G6-P198: extra R3HD_EXP_* KEY=VALUE variables for every mode (A/B controls)")
    args = parser.parse_args()
    if any("=" not in kv or not kv.startswith("R3HD_EXP_") for kv in args.env):
        parser.error("--env takes R3HD_EXP_* KEY=VALUE pairs")
    if os.name != "nt" or not re.fullmatch(r"[A-Za-z0-9_-]+", args.tag):
        parser.error("A simple fresh tag and Windows are required.")
    for mode in args.modes:
        try:
            mode_env(mode)
        except ValueError:
            parser.error(f"unknown mode {mode}")
    if args.schedule and not args.schedule.is_file():
        parser.error("The input schedule must be a readable file.")
    work = ROOT / "private/work/g6p196"
    work.mkdir(parents=True, exist_ok=True)
    run_ids, status = [], 0
    try:
        for mode in args.modes:
            run = f"g6p196_{args.tag}_{mode}"
            ok = run_case(work, run, args, mode)
            run_ids.append(run)
            status |= not ok
    finally:
        if run_ids:
            for script in ("m21_regression.py", "m22_regression.py", "m23_haptics_regression.py"):
                r = subprocess.run([sys.executable, str(ROOT / "tools" / script), "--run", *run_ids],
                                   capture_output=True, text=True, cwd=ROOT)
                lines = (r.stdout + r.stderr).strip().splitlines()
                print(lines[-1] if lines else f"{script} exited {r.returncode}", flush=True)
                status |= bool(r.returncode)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
