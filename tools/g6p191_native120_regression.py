#!/usr/bin/env python3
"""G6-P191 Native 120 FPS automated visual, frontend-input, and timing regression suite.

Verifies:
  1. Main menu single-press navigation (1 press = exactly 1 selection step) and 60 Hz
     menu animation pulse cadence (0x82837440) vs Original 60 Hz baseline.
  2. Cutscene (knaar_60) consecutive backbuffer correctness (no alternating black frames)
     and genuinely distinct native 120 FPS frame progression (MAE > 0 on every pair).
  3. Gameplay + HUD (knaar_69) consecutive backbuffer correctness (no HUD/scene flicker
     under Native120HudUpdateGate -> sub_821947E0) and 120:60 render:sim separation.
  4. Default-off inertness (R3HD_EXP_NATIVE_120 unset) and mutual exclusion with
     Experimental 120 Hz Frame Generation (R3HD_EXP_FRAMEGEN=1).
  5. M21 cursor, M22 audio, and M23 haptics hidden-run safety judges (0 failures).

Usage:
    python tools/g6p191_native120_regression.py [--tag FRESH_TAG]
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import m17_frame_trace as m17

WORK = REPO / "private/work/g6p191/regression"
CAP_ROOT = WORK / "captures"

MENU_WATCH = [
    (0x828760EC, 0x20),  # +0: screen, +4: target, +16: anim_state, +20: sel_idx (0x82876100)
    (0x82837440, 0x0C),  # +0: pulse_alpha (160..210), +4: pulse_dir, +8: pulse_active
    (0x82C06220 + 0x64, 0x70),
]

MENU_SCHEDULE_TEXT = (
    "11000 40 1\n"
    "11150 40 0\n"
    "15000 301 -32767\n"
    "15050 301 0\n"
    "17000 301 -32767\n"
    "17050 301 0\n"
    "19000 301 -32767\n"
    "20500 301 0\n"
)


def read_bmp_rgb(path: Path):
    data = path.read_bytes()
    off = struct.unpack_from("<I", data, 10)[0]
    w, h = struct.unpack_from("<ii", data, 18)
    td = h < 0
    h = abs(h)
    st = ((w * 3 + 3) // 4) * 4
    rows = []
    for y in range(h):
        sy = y if td else (h - 1 - y)
        raw = data[off + sy * st : off + sy * st + w * 3]
        rgb = bytearray(w * 3)
        rgb[0::3] = raw[2::3]
        rgb[1::3] = raw[1::3]
        rgb[2::3] = raw[0::3]
        rows.append(bytes(rgb))
    return w, h, rows


def write_png(path: Path, w: int, h: int, rows) -> None:
    def ch(t: bytes, p: bytes) -> bytes:
        c = t + p
        return struct.pack(">I", len(p)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + r for r in rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(ch(b"IHDR", ihdr))
        f.write(ch(b"IDAT", zlib.compress(raw, 6)))
        f.write(ch(b"IEND", b""))


def frame_mae(rows_a, rows_b) -> float:
    tot = 0
    n = 0
    for ra, rb in zip(rows_a, rows_b):
        for a, b in zip(ra[::4], rb[::4]):
            tot += abs(a - b)
            n += 1
    return tot / n if n else 0.0


def run_m6(run_id: str, level: str, seconds: int, extra_env: dict,
           schedule: Path = None, trace: Path = None,
           cap_start: int = None, cap_count: int = 0):
    m6_dir = REPO / "private/work/m6_runs" / run_id
    if m6_dir.exists():
        shutil.rmtree(m6_dir)
    cap_dir = CAP_ROOT / run_id
    if cap_dir.exists():
        shutil.rmtree(cap_dir)
    env = os.environ.copy()
    for k in list(env.keys()):
        if k.startswith("R3HD_EXP_") or k in ("R3HD_FRAME_TRACE", "R3HD_INPUT_SCHEDULE", "R3HD_SCALE32"):
            del env[k]
    env.update(extra_env)
    if trace is not None:
        if trace.exists():
            trace.unlink()
        m17.write_watch(trace, MENU_WATCH)
        env["R3HD_FRAME_TRACE"] = str(trace)
    if cap_start is not None and cap_count > 0:
        cap_dir.mkdir(parents=True, exist_ok=True)
        env["R3HD_EXP_NATIVE_120_CAPTURE_DIR"] = str(cap_dir)
        env["R3HD_EXP_NATIVE_120_CAPTURE_START"] = str(cap_start)
        env["R3HD_EXP_NATIVE_120_CAPTURE_COUNT"] = str(cap_count)
    cmd = [
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
        str(REPO / "tools/run_milestone6.ps1"),
        "-Run", run_id, "-Seconds", str(seconds), "-Play",
    ]
    if level:
        cmd += ["-TestLevel", level]
    if schedule is not None:
        cmd += ["-Schedule", str(schedule)]
    p = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True)
    log_path = m6_dir / "runtime.log"
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    return p.returncode, log_text, cap_dir


def parse_captures(log_text: str):
    out = []
    pat = re.compile(r"G6P191 capture idx=(\d+) present=(\d+) size=(\d+x\d+) mean_luma=([0-9.]+) near_black_pct=([0-9.]+)")
    for l in log_text.splitlines():
        m = pat.search(l)
        if m:
            out.append({
                "idx": int(m.group(1)),
                "present": int(m.group(2)),
                "mean_luma": float(m.group(4)),
                "near_black_pct": float(m.group(5)),
            })
    return out


def analyze_menu_trace(trace: Path):
    rows = list(m17.frames(trace))
    t0 = rows[0][1]
    prev_sel = None
    pulse_changes = 0
    prev_pulse = None
    pt0 = pt1 = None
    sel_events = []
    for swap, host_s, _, ranges in rows:
        dt_ms = (host_s - t0) * 1000.0
        bm = ranges.get(0x828760EC)
        bp = ranges.get(0x82837440)
        if not bm or not bp:
            continue
        scr, _, _, _, _, sel = struct.unpack_from(">6I", bm, 0)
        pulse, _, pact = struct.unpack_from(">3I", bp, 0)
        if 12500 <= dt_ms <= 15000 and pact:
            if prev_pulse is not None and pulse != prev_pulse:
                pulse_changes += 1
            if pt0 is None:
                pt0 = dt_ms
            pt1 = dt_ms
            prev_pulse = pulse
        if sel != prev_sel and dt_ms >= 11000:
            sel_events.append((dt_ms, prev_sel, sel, scr))
            prev_sel = sel
        elif prev_sel is None:
            prev_sel = sel
    dur = ((pt1 - pt0) / 1000.0) if (pt0 is not None and pt1 > pt0) else 0.0
    pulse_rate = pulse_changes / dur if dur > 0 else 0.0
    t1 = [e for e in sel_events if 14800 <= e[0] <= 16500]
    t2 = [e for e in sel_events if 16800 <= e[0] <= 18500]
    th = [e for e in sel_events if 18800 <= e[0] <= 21500]
    return {"pulse_rate": pulse_rate, "tap1": len(t1), "tap2": len(t2), "hold": len(th)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Prefix run IDs to preserve evidence from previous runs")
    args = parser.parse_args()
    if args.tag and not re.fullmatch(r"[A-Za-z0-9_-]+", args.tag):
        parser.error("--tag must be a simple directory name")

    def run_id(name):
        if not args.tag:
            return name
        tagged = f"{args.tag}_{name}"
        if (REPO / "private/work/m6_runs" / tagged).exists():
            raise SystemExit(f"Evidence already exists for {tagged}. Use a fresh --tag.")
        return tagged

    WORK.mkdir(parents=True, exist_ok=True)
    sched = WORK / "menu_sched.txt"
    sched.write_text(MENU_SCHEDULE_TEXT, encoding="ascii")

    checks = []
    run_ids = []

    def check(name: str, ok: bool, detail: str):
        checks.append((name, ok, detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)

    # 1. Menu single-press & animation pulse parity (Native 120 FPS)
    print("\n=== Test 1: Menu navigation & animation pulse parity (menumap) ===", flush=True)
    rid = run_id("g6p191_reg_menu_nat120")
    run_ids.append(rid)
    tr = WORK / f"{rid}.trace"
    rc, log, cap_dir = run_m6(rid, "menumap", 22, {"R3HD_EXP_NATIVE_120": "decoupled"},
                              schedule=sched, trace=tr, cap_start=1600, cap_count=4)
    check("menu_nat120_exit", rc == 0, f"rc={rc}")
    ms = analyze_menu_trace(tr)
    check("menu_pulse_60hz", 55.0 <= ms["pulse_rate"] <= 65.0, f"pulse_rate={ms['pulse_rate']:.2f} steps/s (expect 55..65)")
    check("menu_tap1_single", ms["tap1"] == 1, f"tap1_transitions={ms['tap1']} (expect 1)")
    check("menu_tap2_single", ms["tap2"] == 1, f"tap2_transitions={ms['tap2']} (expect 1)")
    check("menu_hold_parity", ms["hold"] == 1, f"hold_transitions={ms['hold']} (expect 1)")
    caps = parse_captures(log)
    check("menu_caps_clean", len(caps) == 4 and max(c["mean_luma"] for c in caps) - min(c["mean_luma"] for c in caps) < 1.0,
          f"lumas={[c['mean_luma'] for c in caps]}")

    # 2. Cutscene consecutive backbuffer correctness & distinct 120 FPS progression (knaar_60)
    print("\n=== Test 2: Cutscene consecutive frames & 120 FPS progression (knaar_60) ===", flush=True)
    rid = run_id("g6p191_reg_knaar60")
    run_ids.append(rid)
    rc, log, cap_dir = run_m6(rid, "knaar_60", 20, {"R3HD_EXP_NATIVE_120": "decoupled"},
                              cap_start=900, cap_count=6)
    check("knaar60_exit", rc == 0, f"rc={rc}")
    caps = parse_captures(log)
    check("knaar60_no_black_frames",
          len(caps) == 6 and all(c["near_black_pct"] < 25.0 and c["mean_luma"] > 20.0 for c in caps),
          f"lumas={[c['mean_luma'] for c in caps]}, black={[c['near_black_pct'] for c in caps]}")
    bmps = sorted(cap_dir.glob("*.bmp"))
    frames = [read_bmp_rgb(b) for b in bmps]
    maes = [frame_mae(frames[i][2], frames[i + 1][2]) for i in range(len(frames) - 1)]
    check("knaar60_distinct_120fps", len(maes) == 5 and all(m > 0.5 for m in maes),
          f"maes={[round(m, 3) for m in maes]}")
    check("knaar60_render_sim_ratio", "render=120 sim=60 interp_frames=60" in log,
          "expected render=120 sim=60 interp_frames=60")

    # 3. Gameplay + HUD consecutive frames under Native120HudUpdateGate (knaar_69)
    print("\n=== Test 3: Gameplay + HUD consecutive frames (knaar_69) ===", flush=True)
    rid = run_id("g6p191_reg_knaar69")
    run_ids.append(rid)
    rc, log, cap_dir = run_m6(rid, "knaar_69", 20, {"R3HD_EXP_NATIVE_120": "decoupled"},
                              cap_start=900, cap_count=6)
    check("knaar69_exit", rc == 0, f"rc={rc}")
    caps = parse_captures(log)
    check("knaar69_hud_no_flicker",
          len(caps) == 6 and all(c["near_black_pct"] < 25.0 for c in caps)
          and (max(c["mean_luma"] for c in caps) - min(c["mean_luma"] for c in caps) < 2.0),
          f"lumas={[c['mean_luma'] for c in caps]}")
    bmps = sorted(cap_dir.glob("*.bmp"))
    frames = [read_bmp_rgb(b) for b in bmps]
    for i in range(min(2, len(frames))):
        write_png(bmps[i].with_suffix(".png"), frames[i][0], frames[i][1], frames[i][2])
    maes = [frame_mae(frames[i][2], frames[i + 1][2]) for i in range(len(frames) - 1)]
    check("knaar69_distinct_120fps", len(maes) == 5 and all(m > 0.5 for m in maes),
          f"maes={[round(m, 3) for m in maes]}")
    m_pace = re.search(
        r"G6P191 native120_pace window=3 n=600 locked=(\d+) late=(\d+) bypassed=(\d+) "
        r"wait_p50_us=(\d+)",
        log,
    )
    check("knaar69_pacer_locked",
          bool(m_pace) and int(m_pace.group(1)) >= 595 and int(m_pace.group(2)) <= 10 and int(m_pace.group(4)) <= 900,
          m_pace.group(0) if m_pace else "missing native120_pace window=3")
    m_m11 = re.search(
        r"M11 pacing series=host_present window=3 n=600 .*?p95_us=(\d+) .*?over_20ms=(\d+) .*?core_sd_us=(\d+)",
        log,
    )
    check("knaar69_present_pacing",
          bool(m_m11) and int(m_m11.group(1)) <= 8450 and int(m_m11.group(2)) == 0 and int(m_m11.group(3)) <= 100,
          m_m11.group(0) if m_m11 else "missing host_present window=3")

    # 3b. Opening level Rayman + Murfy monotonic character-motion check (intro_10; D-409)
    print("\n=== Test 3b: Opening level character-motion monotonicity (intro_10) ===", flush=True)
    rid = run_id("g6p191_reg_intro10")
    run_ids.append(rid)
    intro_sched = WORK / "intro10_sched.txt"
    intro_sched.write_text("4500 52 1\n4700 52 0\n15000 301 30000\n15000 300 10000\n24000 301 0\n24000 300 0\n",
                           encoding="utf-8")
    rc, log, cap_dir = run_m6(rid, "intro_10", 24, {"R3HD_EXP_NATIVE_120": "decoupled"},
                              schedule=intro_sched, cap_start=2200, cap_count=6)
    check("intro10_exit", rc == 0, f"rc={rc}")
    bmps = sorted(cap_dir.glob("*.bmp"))
    frames = [read_bmp_rgb(b) for b in bmps]
    # Character-local center crop (480..800, 220..580 at 1280x720)
    def crop_mae(f0, f1):
        w, h, rows0 = f0
        _, _, rows1 = f1
        x0, x1 = int(w * 0.375) * 3, int(w * 0.625) * 3
        y0, y1 = int(h * 0.305), int(h * 0.805)
        total = 0
        cnt = 0
        for y in range(y0, y1, 2):
            r0 = rows0[y][x0:x1:6]
            r1 = rows1[y][x0:x1:6]
            for a, b in zip(r0, r1):
                total += abs(a - b)
                cnt += 1
        return total / max(1, cnt)
    if len(frames) >= 4:
        m01 = crop_mae(frames[0], frames[1])
        m12 = crop_mae(frames[1], frames[2])
        m02 = crop_mae(frames[0], frames[2])
        m13 = crop_mae(frames[1], frames[3])
        m23 = crop_mae(frames[2], frames[3])
        check("intro10_no_ghost_bounce",
              m01 < m02 and m12 < m02 and m23 < m13 and m01 > 0.5 and m12 > 0.5,
              f"0->1={m01:.3f} 1->2={m12:.3f} 0->2={m02:.3f} 1->3={m13:.3f} 2->3={m23:.3f}")
    else:
        check("intro10_no_ghost_bounce", False, f"expected >=4 frames, got {len(frames)}")

    # 3c. G6-P192 Skeletal Interpolation A/B control (knaar_60; skel=off vs skel=on)
    print("\n=== Test 3c: Skeletal interpolation A/B control (knaar_60) ===", flush=True)
    probe_pat = re.compile(
        r"G6P192 skel_probe skel=(\w+) frames=\d+ draws_even=\d+ draws_odd=\d+ "
        r"moved_bones=(\d+) interp_half=(\d+) stuck_60hz=(\d+) avg_r1=([0-9.]+) avg_r2=([0-9.]+)"
    )
    for skel_mode in ("off", "on"):
        rid = run_id(f"g6p192_reg_skel_{skel_mode}")
        run_ids.append(rid)
        rc, log, _ = run_m6(
            rid, "knaar_60", 13,
            {
                "R3HD_EXP_NATIVE_120": "decoupled",
                "R3HD_EXP_NATIVE_120_SKEL": skel_mode,
                "R3HD_EXP_NATIVE_120_SKEL_PROBE": "1",
            },
        )
        check(f"skel_{skel_mode}_exit", rc == 0, f"rc={rc}")
        matches = list(probe_pat.finditer(log))
        tot_moved = sum(int(m.group(2)) for m in matches)
        tot_half = sum(int(m.group(3)) for m in matches)
        pct = (100.0 * tot_half / tot_moved) if tot_moved else 0.0
        w_r1 = sum(float(m.group(5)) * int(m.group(2)) for m in matches) / tot_moved if tot_moved else 0.0
        w_r2 = sum(float(m.group(6)) * int(m.group(2)) for m in matches) / tot_moved if tot_moved else 0.0
        if skel_mode == "off":
            check("skel_off_60hz_bones",
                  tot_moved > 5000 and pct < 1.0 and "skel=off" in log,
                  f"moved={tot_moved} interp_half={tot_half} ({pct:.1f}%) r1={w_r1:.3f} r2={w_r2:.3f}")
        else:
            check("skel_on_120hz_bones",
                  tot_moved > 5000 and pct >= 90.0 and 0.40 <= w_r1 <= 0.60 and 0.40 <= w_r2 <= 0.60
                  and "walk_trunc=0" in log,
                  f"moved={tot_moved} interp_half={tot_half} ({pct:.1f}%) r1={w_r1:.3f} r2={w_r2:.3f}")
        check(f"skel_{skel_mode}_render_sim", "render=120 sim=60" in log, "expected render=120 sim=60")

    # 3d. G6-P193/G6-P194 Native 240 FPS, arbitrary 144 FPS, Unlimited mode, and unsupported-rate rejection
    print("\n=== Test 3d: Native 240 FPS, 144 FPS, Unlimited, & unsupported-rate rejection ===", flush=True)
    rid = run_id("g6p193_reg_nat240_knaar60")
    run_ids.append(rid)
    rc, log, cap_dir = run_m6(
        rid, "knaar_60", 14,
        {
            "R3HD_EXP_NATIVE_FPS": "240",
            "R3HD_EXP_NATIVE_120_SKEL": "on",
            "R3HD_EXP_NATIVE_120_SKEL_PROBE": "1",
        },
        cap_start=1200, cap_count=8,
    )
    check("nat240_exit", rc == 0, f"rc={rc}")
    check("nat240_render_sim", "target_fps=240" in log and "render=240 sim=60" in log,
          "expected target_fps=240 and render=240 sim=60")
    m240 = list(re.finditer(
        r"G6P192 skel_probe target_fps=240 skel=on frames=\d+ moved_bones=(\d+) interp_ok=(\d+) "
        r"stuck_60hz=\d+ avg_err=([0-9.]+) r_p0=([0-9.]+) r_p1=([0-9.]+) r_p2=([0-9.]+)", log))
    if m240:
        last = m240[-1]
        mb, okb = int(last.group(1)), int(last.group(2))
        rp0, rp1, rp2 = float(last.group(4)), float(last.group(5)), float(last.group(6))
        pct = 100.0 * okb / max(1, mb)
        check("nat240_4phase_bones",
              mb > 5000 and pct >= 90.0 and 0.15 <= rp0 <= 0.38 and 0.38 <= rp1 <= 0.62 and 0.62 <= rp2 <= 0.88,
              f"moved={mb} interp_ok={okb} ({pct:.1f}%) r=({rp0:.3f},{rp1:.3f},{rp2:.3f})")
    else:
        check("nat240_4phase_bones", False, "missing target_fps=240 skel_probe line")
    caps = parse_captures(log)
    check("nat240_no_black_frames",
          len(caps) == 8 and all(c["near_black_pct"] < 25.0 and c["mean_luma"] > 15.0 for c in caps),
          f"n={len(caps)} lumas={[c['mean_luma'] for c in caps[:4]]}")
    bmps = sorted(cap_dir.glob("*.bmp"))
    frames = [read_bmp_rgb(b) for b in bmps]
    if len(frames) >= 5:
        c1 = frame_mae(frames[0][2], frames[1][2])
        c2 = frame_mae(frames[0][2], frames[2][2])
        c3 = frame_mae(frames[0][2], frames[3][2])
        c4 = frame_mae(frames[0][2], frames[4][2])
        check("nat240_monotonic_4phase_visual",
              c1 > 0.1 and c1 < c2 < c3 < c4,
              f"cum_0..4={[round(x, 3) for x in (c1, c2, c3, c4)]}")
    else:
        check("nat240_monotonic_4phase_visual", False, f"expected >=5 frames, got {len(frames)}")

    # Arbitrary non-integer rate: 144 FPS (+ permanent Present-pacing & spin-margin check)
    rid = run_id("g6p194_reg_nat144_knaar60")
    run_ids.append(rid)
    rc, log, cap_dir = run_m6(
        rid, "knaar_60", 14,
        {"R3HD_EXP_NATIVE_FPS": "144", "R3HD_EXP_NATIVE_120_SKEL": "on"},
        cap_start=900, cap_count=6,
    )
    check("nat144_exit", rc == 0, f"rc={rc}")
    m144 = list(re.finditer(r"target_fps=144 .*?sim_hz=([0-9.]+) render_hz=([0-9.]+)", log))
    if m144:
        shz, rhz = float(m144[-1].group(1)), float(m144[-1].group(2))
        check("nat144_sim_render_hz", 58.5 <= shz <= 61.5 and 140.0 <= rhz <= 148.0,
              f"sim_hz={shz:.2f} render_hz={rhz:.2f}")
    else:
        check("nat144_sim_render_hz", False, "missing target_fps=144 log line")
    caps = parse_captures(log)
    check("nat144_no_black_frames",
          len(caps) == 6 and all(c["near_black_pct"] < 25.0 and c["mean_luma"] > 15.0 for c in caps),
          f"n={len(caps)} lumas={[c['mean_luma'] for c in caps[:4]]}")
    p144 = [l for l in log.splitlines() if "G6P191 native120_pace " in l]
    if p144:
        pm = re.search(r"locked=(\d+) late=(\d+) bypassed=(\d+).*?spin_us=(\d+)", p144[-1])
        ok = bool(pm and int(pm.group(1)) >= 580 and int(pm.group(2)) <= 10 and int(pm.group(4)) >= 1000)
        check("nat144_pacer_locked", ok, p144[-1].split("G6P191 ")[-1])
    else:
        check("nat144_pacer_locked", False, "missing native120_pace line at 144 FPS")
    m11_144 = [l for l in log.splitlines() if "M11 pacing series=host_present " in l]
    if m11_144:
        mm = re.search(r"p50_us=(\d+).*?over_20ms=(\d+).*?core_sd_us=(\d+)", m11_144[-1])
        ok = bool(mm and 6800 <= int(mm.group(1)) <= 7100 and int(mm.group(2)) == 0 and int(mm.group(3)) <= 110)
        check("nat144_present_pacing", ok, m11_144[-1].split("M11 ")[-1])
    else:
        check("nat144_present_pacing", False, "missing M11 host_present line at 144 FPS")

    # Prime non-integer rate: 137 FPS (verifies arbitrary non-divisor pacing flatness)
    rid = run_id("g6p194_reg_nat137_knaar69")
    run_ids.append(rid)
    rc, log, _ = run_m6(
        rid, "knaar_69", 14,
        {"R3HD_EXP_NATIVE_FPS": "137", "R3HD_EXP_NATIVE_120_SKEL": "on"},
    )
    check("nat137_exit", rc == 0, f"rc={rc}")
    m137 = list(re.finditer(r"target_fps=137 .*?sim_hz=([0-9.]+) render_hz=([0-9.]+)", log))
    if m137:
        shz, rhz = float(m137[-1].group(1)), float(m137[-1].group(2))
        check("nat137_sim_render_hz", 58.5 <= shz <= 61.5 and 134.0 <= rhz <= 140.0,
              f"sim_hz={shz:.2f} render_hz={rhz:.2f}")
    else:
        check("nat137_sim_render_hz", False, "missing target_fps=137 log line")
    p137 = [l for l in log.splitlines() if "G6P191 native120_pace " in l]
    if p137:
        pm = re.search(r"locked=(\d+) late=(\d+) bypassed=(\d+).*?spin_us=(\d+)", p137[-1])
        ok = bool(pm and int(pm.group(1)) >= 580 and int(pm.group(2)) <= 10 and int(pm.group(4)) >= 1000)
        check("nat137_pacer_locked", ok, p137[-1].split("G6P191 ")[-1])
    else:
        check("nat137_pacer_locked", False, "missing native120_pace line at 137 FPS")
    m11_137 = [l for l in log.splitlines() if "M11 pacing series=host_present " in l]
    if m11_137:
        mm = re.search(r"p50_us=(\d+).*?over_20ms=(\d+).*?core_sd_us=(\d+)", m11_137[-1])
        ok = bool(mm and 7150 <= int(mm.group(1)) <= 7450 and int(mm.group(2)) == 0 and int(mm.group(3)) <= 110)
        check("nat137_present_pacing", ok, m11_137[-1].split("M11 ")[-1])
    else:
        check("nat137_present_pacing", False, "missing M11 host_present line at 137 FPS")

    # Unlimited mode: >180 FPS render throughput with locked 60 Hz sim
    rid = run_id("g6p194_reg_unlimited_knaar69")
    run_ids.append(rid)
    rc, log, _ = run_m6(
        rid, "knaar_69", 12,
        {"R3HD_EXP_NATIVE_FPS": "unlimited", "R3HD_EXP_NATIVE_120_SKEL": "on"},
    )
    check("unlimited_exit", rc == 0, f"rc={rc}")
    munl = list(re.finditer(r"target_fps=-1 .*?sim_hz=([0-9.]+) render_hz=([0-9.]+)", log))
    if munl:
        shz, rhz = float(munl[-1].group(1)), float(munl[-1].group(2))
        check("unlimited_sim60_high_render", 58.5 <= shz <= 61.5 and rhz > 180.0,
              f"sim_hz={shz:.2f} render_hz={rhz:.2f}")
    else:
        check("unlimited_sim60_high_render", False, "missing target_fps=-1 log line")

    # Unsupported rate rejection (>360)
    rid = run_id("g6p194_reg_unsup_999")
    run_ids.append(rid)
    rc, log, _ = run_m6(rid, "knaar_60", 10, {"R3HD_EXP_NATIVE_FPS": "999"})
    check("unsup_999_exit", rc == 0, f"rc={rc}")
    check("unsup_999_rejected",
          "unsupported rate='999'" in log and "mode=decoupled target_fps=" not in log,
          "unsupported rate 999 rejected cleanly")

    # 4. Default-off inertness (Original 60 Hz)
    print("\n=== Test 4: Default-off inertness (knaar_60, R3HD_EXP_NATIVE_120 unset) ===", flush=True)
    rid = run_id("g6p191_reg_default_off")
    run_ids.append(rid)
    rc, log, _ = run_m6(rid, "knaar_60", 12, {})
    check("default_off_exit", rc == 0, f"rc={rc}")
    check("default_off_inert", "G6P191 native120" not in log, "0 G6P191 native120 lines expected")

    # 5. Mutual exclusion with Experimental 120 Hz Frame Generation
    print("\n=== Test 5: Mutual exclusion with R3HD_EXP_FRAMEGEN=1 ===", flush=True)
    rid = run_id("g6p191_reg_fg_conflict")
    run_ids.append(rid)
    rc, log, _ = run_m6(rid, "knaar_60", 12, {"R3HD_EXP_NATIVE_120": "decoupled", "R3HD_EXP_FRAMEGEN": "1"})
    check("fg_conflict_exit", rc == 0, f"rc={rc}")
    check("fg_conflict_refused", "REFUSED: incompatible with R3HD_EXP_FRAMEGEN=1" in log
          and "mode=decoupled render=" not in log, "Native 120 refused when FrameGen=1")

    # 6. Hidden-run safety judges (M21, M22, M23_HAPTICS)
    print("\n=== Test 6: Hidden-run safety judges (M21 / M22 / M23_HAPTICS) ===", flush=True)
    for script in ("m21_regression.py", "m22_regression.py", "m23_haptics_regression.py"):
        r = subprocess.run([sys.executable, str(REPO / "tools" / script), "--run"] + run_ids,
                           cwd=REPO, capture_output=True, text=True)
        tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        summary = tail[-1] if tail else f"rc={r.returncode}"
        check(f"judge_{script}", r.returncode == 0, summary)

    passed = sum(1 for _, ok, _ in checks if ok)
    failed = len(checks) - passed
    print(f"\nG6P191_NATIVE120_REGRESSION {'PASS' if failed == 0 else 'FAIL'} pass={passed} fail={failed}", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
