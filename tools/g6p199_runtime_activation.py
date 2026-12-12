#!/usr/bin/env python3
"""G6-P199 (D-421, D-422): the game runs the mode its Settings choose, and logs the adapter it chose.

The runtime half of the normal-launch proof (g6p199_launch_path_check.py proves play.ps1 hands the game exactly
r3hd_settings.frame_rate_plan's variables). For each representative settings file this resolves the plan, requires
that the plan's variables equal one g6p196_fg_matrix.py mode's variables exactly (so the run below is that launch),
then runs those modes through the established hidden, muted D-342 path (run_milestone6.ps1 -Play; no visible window,
no audio, no focus change) and checks from the game's own log and Present timing that the runtime ran that mode:
mode lines (G6P191 native120 target, R3HD_FG source/output), presented and source rates, a 60 Hz simulation, and the
G6-P199 adapter lines (R3HD_GPU select / adapter, DXGI adapter).

Pass = activation: the mode verified, its configured output / source targets equal the plan exactly, a 60 Hz
simulation where the native probe reports one (not legacy FG 120 or Original60), and the adapter lines present.
Whether the GPU reached the limit is recorded ("achieved"), not required: the limit is a maximum, not a guarantee.
G6-P199 (D-424): each case also runs with the resolver's effective V-Sync (what play.ps1 hands the game, V-Sync off
while Frame Generation is above 120 FPS), and the game's own `R3HD display_vsync=` line must show exactly it; FG modes
must report generated midpoints (R3HD_FG stats mid > 0). Runs of different V-Sync values get the tag suffix _vson.

usage: g6p199_runtime_activation.py TAG [--cases NAME ...] [--seconds N] [--scale 1|2|3] [--reuse]
  --reuse  evaluate the TAG's existing runs again without starting the game
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as rs  # noqa: E402
from g6p196_fg_matrix import mode_env  # noqa: E402

V150 = lambda prefs: {"schema": 3, "preset": "hdplus", "preferences": prefs}  # noqa: E731
# case: (settings file, fg_matrix mode that must carry exactly the same variables)
CASES = {
    "fresh_original60": (None, "orig60"),
    "v150_fg_off": (V150({"display": "fullscreen"}), "orig60"),
    "v150_fg_on": (V150({"display": "fullscreen", "frame_gen": "on"}), "fg120"),
    "native120": (V150({"frame_rate_limit": "120"}), "native120"),
    "native165": (V150({"frame_rate_limit": "165"}), "native165"),
    "native237": (V150({"frame_rate_limit": "237"}), "native237"),
    "native_unlimited": (V150({"frame_rate_limit": "unlimited"}), "nativeunlimited"),
    "fg120": (V150({"frame_rate_limit": "120", "frame_gen": "on"}), "fg120"),
    "fg165": (V150({"frame_rate_limit": "165", "frame_gen": "on"}), "fg165"),
    "fg237": (V150({"frame_rate_limit": "237", "frame_gen": "on"}), "fg237"),
    "fg240": (V150({"frame_rate_limit": "240", "frame_gen": "on"}), "fg240"),
    "invalid_limit": (V150({"frame_rate_limit": "999"}), "orig60"),
    # G6-P199 (D-424): V-Sync on with FG above 120 runs FG with V-Sync off; FG 120 keeps V-Sync on (v1.5.0 path).
    "conflict_fg165_vsync": (V150({"frame_rate_limit": "165", "frame_gen": "on", "display_vsync": "on"}), "fg165"),
    "v150_fg_on_vsync": (V150({"frame_gen": "on", "display_vsync": "on"}), "fg120"),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tag")
    ap.add_argument("--cases", nargs="*")
    ap.add_argument("--seconds", type=int, default=24)
    ap.add_argument("--scale", type=int, choices=(1, 2, 3), default=2)
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    reg = rs.load_registry()
    chosen = [c for c in CASES if not a.cases or c in a.cases]
    problems, modes, plans, vsyncs = [], [], {}, {}
    for case in chosen:
        settings, mode = CASES[case]
        resolved = rs.resolve(reg, settings=settings)
        plan = resolved["frame_rate"]
        vs = resolved["effective"]["display_vsync"]
        want = {k: v for k, v in plan["env"].items() if v}
        got = mode_env(mode)[0]
        if want != got:
            problems.append(f"{case}: plan {want} != matrix mode {mode} {got}")
        if (mode, vs) not in modes:
            modes.append((mode, vs))
        plans[mode] = plan
        print(f"{case}: plan={plan['mode']} output={plan['output_fps']} source={plan['source_fps']} "
              f"vsync={vs} (stored {resolved['values']['display_vsync']}) -> run {mode}")
    if problems:
        print("\n".join(problems))
        print("G6P199_RUNTIME_ACTIVATION FAIL (plan/mode mismatch, nothing run)")
        return 1
    r = subprocess.CompletedProcess([], 0)
    for vs in ("off", "on"):
        group = [m for m, v in modes if v == vs]
        if group and not a.reuse:
            rr = subprocess.run([sys.executable, str(ROOT / "tools/g6p196_fg_matrix.py"), a.tag + ("_vson" if vs == "on" else ""),
                                 "--modes", *group, "--seconds", str(a.seconds), "--scale", str(a.scale), "--vsync", vs], cwd=ROOT)
            r = rr if rr.returncode else r
    results = []
    for mode, vs in modes:
        run = f"g6p196_{a.tag}{'_vson' if vs == 'on' else ''}_{mode}"
        path = ROOT / "private/work/g6p196" / f"{run}.json"
        log_path = ROOT / "private/work/m6_runs" / run / "runtime.log"
        res = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        select = re.findall(r"R3HD_GPU select (.*)", log)
        adapters = re.findall(r"R3HD_GPU adapter (.*)", log)
        dxgi = re.findall(r"DXGI adapter: (.*)", log)
        sim = (res.get("sim_hz") or {}).get("median")
        src_hz, out_hz = res.get("target_source_hz"), res.get("target_output_hz")
        present = res.get("present_fps")
        plan = plans[mode]
        want_out = 0.0 if plan["output_fps"] == "unlimited" else float(plan["output_fps"])
        want_src = 0.0 if plan["source_fps"] == "unlimited" else float(plan["source_fps"])
        shown_vs = re.findall(r"R3HD display_vsync=(\w+)", log)
        mids = sum(int(x) for x in re.findall(r"R3HD_FG stats window=\d+ orig=\d+ mid=(\d+)", log))
        ok = (bool(res.get("mode_verified")) and bool(select) and bool(dxgi)
              and out_hz == want_out and src_hz == want_src and shown_vs[:1] == [vs]
              and (mids > 0 or plan["mode"] not in ("fg", "fg_legacy120")))
        if plan["mode"] not in ("original60", "fg_legacy120"):
            ok = ok and sim is not None and abs(sim - 60.0) < 0.5
        achieved = (present is not None and present > 120) if not want_out else (
            present is not None and present >= 0.95 * want_out)
        results.append({"mode": mode, "vsync": vs, "runtime_vsync": shown_vs[:1], "fg_midpoints": mids, "pass": ok, "achieved": achieved, "mode_verified": res.get("mode_verified"), "present_fps": present,
                        "source_fps": res.get("source_fps"), "target_output_hz": out_hz, "target_source_hz": src_hz,
                        "sim_hz_median": sim, "gpu_select": select[:1], "gpu_adapters": adapters[:6],
                        "dxgi_adapter": dxgi[:1], "superseded": res.get("superseded_total"),
                        "cadence_events": len(res.get("cadence_events") or []),
                        "executable_sha256": res.get("executable_sha256")})
        print(("PASS " if ok else "FAIL ") + json.dumps(results[-1]))
    out = ROOT / "private/work/g6p199" / f"runtime_activation_{a.tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"cases": {c: CASES[c][1] for c in chosen}, "results": results,
                               "matrix_rc": r.returncode}, indent=2) + "\n", encoding="utf-8")
    fails = sum(not x["pass"] for x in results) + bool(r.returncode)
    print(f"G6P199_RUNTIME_ACTIVATION {'PASS' if not fails else 'FAIL'} modes={len(results)} failures={fails} "
          f"matrix_rc={r.returncode}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
