#!/usr/bin/env python3
"""G6-P202 (D-428): the high-resolution texture replacement in the running game, hidden.

Every run goes title -> main menu (config/m33/menu_mod.txt, two frames) through tools/m9_license_run.py (hidden
window, muted, no physical controller, an isolated test profile), with mods managed by tools/r3hd_mods.py in a private
mods folder under private/work/g6p202. Test pictures are synthetic diagnostic patterns built from the game's own
texture inside private/ (never committed or distributed).

  run TAG CASE [--plan-dir DIR] [--log] [--seconds S]   one hidden run (R3HD_MODS_PLAN / R3HD_TEXTURE_REPLACE from
                                                        DIR when given; --log sets R3HD_TEXTURE_REPLACE_LOG=1)
  ident RUN                                             identity gate: the `G6P202 seen` hashes of a log-mode run
                                                        against XXH64 of the bundle base blobs computed offline
  judges RUN...                                         the M21 / M22 / M23-haptics judges
  suite TAG MODS_TAG [--cases a,b]                      the verification set: base (feature off), log, plain, grid,
                                                        refused, sizechg, budget, with the test mods that
                                                        tools/g6p202_make_test_mods.py MODS_TAG built; then judge
  judge TAG MODS_TAG                                    judge an existing suite again
  compat TAG MODS_TAG BASE_TAG                          the grid replacement under native 120 FPS and under
                                                        Frame Generation (60 -> 120), hidden (the G6-P196 matrix
                                                        environment); frames must equal BASE_TAG's grid run

Expectations (frames at 1280x720, regions of the menu frame texture and of other textures as in tools/m33_mod_game.py):
  base     `G6P202 texture_replace=off`, nothing hashed
  log      identification only: frames equal to base
  plain    the replacement is ready and bound; frames equal to base within block-compression noise (same UVs,
           orientation, alpha and colour from a 4x picture)
  grid     ready and bound; the texture's regions differ from base, the other textures' regions do not
  refused  the manifest is refused as a whole; frames equal to base
  sizechg  the entry fails (file_size_changed): the game's own texture stays; frames equal to base
  budget   the 8x picture does not fit a 64 MB budget: refused for the budget, the game's texture stays
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
RUNS = ROOT / "private" / "work" / "m6_runs"
WORK = ROOT / "private" / "work" / "g6p202"
STEPS = ROOT / "config" / "m33" / "menu_mod.txt"
sys.path.insert(0, str(TOOLS))
import r3hd_mods as M  # noqa: E402


RATE_MODES = {   # as tools/g6p196_fg_matrix.py sets them for hidden runs
    "native120": {"R3HD_EXP_NATIVE_120_SKEL": "on", "R3HD_EXP_NATIVE_FPS": "120"},
    "fg120": {"R3HD_EXP_FRAMEGEN": "1", "R3HD_EXP_FRAMEGEN_HIDDEN_TEST": "1"},
}


def run_case(tag, case, plan_dir=None, log=False, seconds=120, steps=STEPS, extra_env=None):
    run = f"g6p202_{tag}_{case}"
    env = dict(os.environ)
    for k in ("R3HD_MODS_PLAN", "R3HD_TEXTURE_REPLACE", "R3HD_TEXTURE_REPLACE_LOG"):
        env.pop(k, None)
    if plan_dir:
        plan, tr = Path(plan_dir) / M.PLAN_NAME, Path(plan_dir) / M.TEXREPL_NAME
        if plan.is_file():
            env["R3HD_MODS_PLAN"] = str(plan)
        if tr.is_file():
            env["R3HD_TEXTURE_REPLACE"] = str(tr)
    if log:
        env["R3HD_TEXTURE_REPLACE_LOG"] = "1"
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, str(TOOLS / "m9_license_run.py"), run, str(steps), "--license-mask", "1",
                        "--seconds", str(seconds), "--user-root", run], cwd=ROOT, env=env)
    print(f"run {run}: exit {r.returncode}", flush=True)
    return run, r.returncode


def run_log(run):
    return "\n".join(p.read_text(errors="replace") for p in sorted((RUNS / run).glob("runtime*.log")))


SEEN = re.compile(r"G6P202 seen fmt=(DXT\d) w=(\d+) h=(\d+) hash=([0-9a-f]{16}) levels=(\d+) (.*)")


def ident(run):
    """Every distinct base-level identity the runtime hashed, matched against the bundle entries of the same shape."""
    log = run_log(run)
    seen = [m.groups() for m in SEEN.finditer(log)]
    shapes = {(f if f != "DXT3" else "DXT3", int(w), int(h)) for f, w, h, *_ in seen}
    game = M.default_paths()["game"] if hasattr(M, "default_paths") else None
    if game is None:
        game = Path(os.environ.get("R3HD_GAME_DIR", ROOT / "private" / "extracted" / "5841123F"))
    offline = {}
    blobs = 0
    for bhf in M.all_bundles(game):
        lvl = M.bundle_level_file(bhf)
        if not lvl.is_file():
            continue
        btf = bhf.with_suffix(".btf")
        with open(btf, "rb") as f:
            for name, s1, o1, s2, o2 in M.bhf_entries(bhf):
                if not name.lower().endswith(".dds"):
                    continue
                rec = M.texture_record(lvl, name)
                if not rec:
                    continue
                w, h, flags = rec
                fmt = "DXT5" if flags & 0x8 else "DXT1"
                if (fmt, w, h) not in shapes:
                    continue
                f.seek(o1)
                hx = f"{M.xxh64(M.read_part(f.read(s1), w, h, fmt)):016x}"
                blobs += 1
                offline.setdefault((fmt, w, h, hx), []).append(f"{bhf.stem}:{name}")
    matched = [(s, offline.get((s[0], int(s[1]), int(s[2]), s[3]))) for s in seen]
    hit = [m for m in matched if m[1]]
    print(f"seen identities: {len(seen)}  shapes: {len(shapes)}  offline blobs hashed: {blobs}  matched: {len(hit)}")
    for s, where in matched:
        print(f"  {'MATCH' if where else 'none '} {s[0]} {s[1]}x{s[2]} {s[3]} lv={s[4]} {s[5]} "
              f"{(where or [''])[0]}{' (+%d)' % (len(where) - 1) if where and len(where) > 1 else ''}")
    stats = re.findall(r"G6P202 stats .*", log)
    for s in stats[-2:]:
        print(" ", s)
    out = WORK / f"{run}_ident.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"seen": seen, "matched": [[list(s), w] for s, w in matched]}, indent=1) + "\n")
    return 0 if hit else 1


def judges(runs):
    bad = 0
    for tool in ("m21_regression.py", "m22_regression.py", "m23_haptics_regression.py"):
        r = subprocess.run([sys.executable, str(TOOLS / tool), "--run", *runs], cwd=ROOT, capture_output=True,
                           text=True)
        print(f"{'PASS' if r.returncode == 0 else 'FAIL'} {tool} --run {' '.join(runs)}")
        if r.returncode:
            print((r.stdout + r.stderr)[-800:])
            bad += 1
    return bad


CASES = ("base", "log", "plain", "grid", "refused", "sizechg", "budget")
TEXTURE = {"frame_left": (8, 120, 100, 600), "frame_right": (1010, 440, 1270, 700), "panel": (160, 500, 640, 590)}
# The stone panel lies behind a fully transparent part of the menu frame texture: the grid (drawn on opaque texels
# only) must not show there, so the hole proves the replacement keeps the texture's alpha.
OPAQUE = ("frame_left", "frame_right")
HOLE = ("panel",)
SPRITES = {"gear_bolt": (535, 642, 580, 680), "gear_eye": (695, 652, 750, 700), "round_button": (955, 448, 990, 482),
           "plate_left": (128, 336, 164, 382), "plate_right": (848, 370, 882, 418)}


def frames(run):
    return sorted((RUNS / run).glob("m3_frame_*.bmp"), key=lambda p: int(re.findall(r"\d+", p.stem)[-1]))


def region_diff(a, b, box):
    from PIL import Image, ImageChops, ImageStat
    ia, ib = Image.open(a).convert("RGB").crop(box), Image.open(b).convert("RGB").crop(box)
    return round(sum(ImageStat.Stat(ImageChops.difference(ia, ib)).mean) / 3, 2)


PACING = re.compile(r"M11 pacing series=guest_swap window=(\d+) n=(\d+) mean_us=(\d+) min_us=\d+ p50_us=(\d+) "
                    r"p95_us=(\d+) p99_us=(\d+) max_us=(\d+) over_20ms=(\d+) over_33ms=(\d+)")


def pacing(log):
    """Guest-swap pacing after the boot window (window 1 holds start-up): windows, frames, mean / p95 / p99 / max
    frame time and the frames over 20 / 33 ms."""
    w = [tuple(int(x) for x in m.groups()) for m in PACING.finditer(log)]
    w = [x for x in w if x[0] >= 2]
    if not w:
        return None
    n = sum(x[1] for x in w)
    return {"windows": len(w), "frames": n, "mean_us": round(sum(x[2] * x[1] for x in w) / n),
            "p95_us": max(x[4] for x in w), "p99_us": max(x[5] for x in w), "max_us": max(x[6] for x in w),
            "over_20ms": sum(x[7] for x in w), "over_33ms": sum(x[8] for x in w)}


def suite(tag, mods_tag, cases, seconds, steps=STEPS):
    info = json.loads((WORK / mods_tag / "cases.json").read_text(encoding="utf-8"))
    for case in cases:
        plan_dir = info["cases"][case]["plan_dir"] if case in info["cases"] else None
        run_case(tag, case, plan_dir, log=(case == "log"), seconds=seconds, steps=steps)
    if steps != STEPS:
        return level(tag)
    return judge(tag, mods_tag)


GREEN = lambda r, g, b: g > 40 and g > 4 * max(r, b, 1)  # noqa: E731


def green_pixels(path):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    r, g, b = (list(c.tobytes()) for c in im.split())
    return sum(1 for x, y, z in zip(r, g, b) if GREEN(x, y, z))


PLAYPATH_PS1 = r"""param([string]$Play, [string]$Python, [string]$Tools, [string]$ModsRoot, [string]$Cache, [string]$Game,
      [string]$Stamp)
# G6-P202: the launch path of tools/play.ps1 itself, without starting the game: its own Invoke-R3hdModsPlan function
# (non-DryRun: `plan`, as a launch) and its own statements that turn the result into R3HD_TEXTURE_REPLACE /
# R3HD_TEXTURE_REPLACE_LOG, taken from the script's syntax tree and run as they are.
$ErrorActionPreference = 'Stop'
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Play, [ref]$null, [ref]$null)
$fn = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
                     $n.Name -eq 'Invoke-R3hdModsPlan' }, $true)
if ($fn.Count -ne 1) { throw 'Invoke-R3hdModsPlan not found once in play.ps1' }
. ([scriptblock]::Create($fn[0].Extent.Text))
$stmts = $ast.FindAll({ param($n) ($n -is [System.Management.Automation.Language.IfStatementAst] -or
                                   $n -is [System.Management.Automation.Language.AssignmentStatementAst]) -and
                                  $n.Extent.Text -match 'texReplace|R3HD_TEXTURE_REPLACE' -and
                                  $n.Extent.Text -notmatch 'saved' -and $n.Extent.Text.Length -lt 300 }, $true)
# outermost matches only (an assignment inside a matched if runs through that if)
$stmts = @($stmts | Where-Object { $p = $_.Parent; $inner = $false
                                   while ($p) { if ($stmts -contains $p) { $inner = $true }; $p = $p.Parent }
                                   -not $inner })
$DryRun = $false; $Diagnostics = 'standard'
$modsOut = Invoke-R3hdModsPlan $Python $Tools $ModsRoot $Cache $Game '' $Stamp $false
$active = @($modsOut.active)
$texReplace = ''
foreach ($s in $stmts) { . ([scriptblock]::Create($s.Extent.Text)) }
[ordered]@{ result = $modsOut.result; hires = $modsOut.hires; texture_replace = $env:R3HD_TEXTURE_REPLACE;
            log = $env:R3HD_TEXTURE_REPLACE_LOG; statements = @($stmts | ForEach-Object { $_.Extent.Text }) } |
    ConvertTo-Json -Depth 4
"""


def play_path(mods_root, cache, stamp):
    """R3HD_TEXTURE_REPLACE as tools/play.ps1's own code computes it for this mods folder (no game is started)."""
    ps1 = WORK / "playpath.ps1"
    ps1.write_text(PLAYPATH_PS1, encoding="utf-8-sig")
    game = os.environ.get("R3HD_GAME_DIR", str(ROOT / "private" / "extracted" / "5841123F"))
    r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                        "-Play", str(TOOLS / "play.ps1"), "-Python", sys.executable, "-Tools", str(TOOLS),
                        "-ModsRoot", str(mods_root), "-Cache", str(cache), "-Game", game, "-Stamp", stamp],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise SystemExit(f"play path failed: {r.stdout[-800:]} {r.stderr[-800:]}")


def levelplay(tag, mods_tag, base_tag, seconds):
    """The level set through play.ps1's own launch-path code, hidden in intro_10: green grid pixels in the level."""
    info = json.loads((WORK / mods_tag / "cases.json").read_text(encoding="utf-8"))
    lv = info["cases"]["level"]
    cache = WORK / mods_tag / "level" / "playpath_cache"
    out = play_path(lv["mods_root"], cache, f"g6p202-{tag}")
    print("play.ps1 path:", json.dumps({k: out.get(k) for k in ("result", "hires", "texture_replace", "log")}))
    results = []

    def check(ok, label):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'} {label}", flush=True)
    tr = out.get("texture_replace") or ""
    check(out.get("result") == "ok" and out.get("hires") == len(lv["entries"]) and tr.endswith("texture_replace.txt")
          and Path(tr).is_file() and not out.get("log"),
          f"play.ps1's own code hands over a manifest with {len(lv['entries'])} larger textures "
          f"({out.get('hires')}; log off with standard diagnostics)")
    if not (tr and Path(tr).is_file()):
        return 1
    run = f"g6p202_{tag}_level"
    env = dict(os.environ)
    for k in ("R3HD_MODS_PLAN", "R3HD_TEXTURE_REPLACE", "R3HD_TEXTURE_REPLACE_LOG"):
        env.pop(k, None)
    env["R3HD_TEXTURE_REPLACE"] = tr
    steps = ROOT / "config" / "g6p202" / "newgame_level.txt"
    subprocess.run([sys.executable, str(TOOLS / "m9_license_run.py"), run, str(steps), "--license-mask", "1",
                    "--seconds", str(seconds), "--user-root", run], cwd=ROOT, env=env)
    log = run_log(run)
    ready = re.findall(r"G6P202 ready fmt=(\S+) w=(\d+) h=(\d+)", log)
    check("intro_10\\intro_10.lvl" in log and len(ready) >= 10 and "G6P202 failed" not in log,
          f"{run}: reached intro_10, {len(ready)} larger textures ready, none failed")
    base = frames(f"g6p202_{base_tag}_base")[1:]
    mine = frames(run)[1:]
    gb = [green_pixels(p) for p in base]
    gm = [green_pixels(p) for p in mine]
    check(len(mine) == 2 and min(gm) >= max(3000, 5 * max(gb or [0])),
          f"{run}: the green grid is drawn in the level (green pixels {gm} vs feature-off {gb})")
    results.append(judges([run]) == 0)
    n = results.count(False)
    print(f"G6P202_TEXTURE_LEVELPLAY {'PASS' if not n else 'FAIL'} {len(results) - n}/{len(results)}", flush=True)
    return 1 if n else 0


def level(tag):
    """Level transition (config/g6p202/newgame_level.txt): the replacement stays bound across the menu -> intro_10
    load (the guest texture is loaded again and matched again; the one prepared picture is reused)."""
    results = []

    def check(ok, label):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'} {label}", flush=True)
    runs = {c: f"g6p202_{tag}_{c}" for c in ("base", "grid") if (RUNS / f"g6p202_{tag}_{c}").is_dir()}
    logs = {c: run_log(r) for c, r in runs.items()}
    for c, lg in logs.items():
        check("intro_10\\intro_10.lvl" in lg, f"{c}: reached intro_10")
    if "grid" in logs:
        st = re.findall(r"G6P202 stats hashed=(\d+) hash_us=(\d+) matched=(\d+) ready=(\d+) failed=(\d+) "
                        r"refused_budget=(\d+) evicted=(\d+)", logs["grid"])
        last = [int(x) for x in st[-1]] if st else None
        check(last and last[2] >= 2 and last[3] == 1 and last[4] == 0,
              f"grid: matched again after the level load, one picture prepared and reused (stats {last})")
        print("  ", re.findall(r"G6P202 ready .*", logs["grid"]))
    fr = {c: frames(r) for c, r in runs.items()}
    print("  frames", {c: [p.name for p in v] for c, v in fr.items()})
    results.append(judges(list(runs.values())) == 0)
    n = results.count(False)
    print(f"G6P202_TEXTURE_LEVEL {'PASS' if not n else 'FAIL'} {len(results) - n}/{len(results)}", flush=True)
    return 1 if n else 0


def judge(tag, mods_tag):
    info = json.loads((WORK / mods_tag / "cases.json").read_text(encoding="utf-8"))
    runs = {c: f"g6p202_{tag}_{c}" for c in CASES if (RUNS / f"g6p202_{tag}_{c}").is_dir()}
    logs = {c: run_log(r) for c, r in runs.items()}
    results = []

    def check(ok, label):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'} {label}", flush=True)

    def stats(c):
        s = re.findall(r"G6P202 stats hashed=(\d+) hash_us=(\d+) matched=(\d+) ready=(\d+) failed=(\d+) "
                       r"refused_budget=(\d+) evicted=(\d+) resident_mb=([\d.]+)", logs[c])
        return [float(x) for x in s[-1]] if s else None
    if "base" in logs:
        check("G6P202 texture_replace=off" in logs["base"] and "G6P202 seen" not in logs["base"]
              and "G6P202 ready" not in logs["base"], "base: feature off, nothing hashed or replaced")
    if "log" in logs:
        check("identify_log=on" in logs["log"] and "G6P202 seen" in logs["log"] and "G6P202 ready" not in logs["log"],
              "log: identification only")
    for c in ("plain", "grid"):
        if c in logs:
            st = stats(c)
            m = re.search(r"G6P202 ready (.*)", logs[c])
            check("G6P202 texture_replace=on entries=1" in logs[c] and m and st and st[2] >= 1 and st[3] >= 1
                  and st[4] == 0, f"{c}: replacement ready ({m.group(1) if m else 'no ready line'}; stats {st})")
    if "refused" in logs:
        check(re.search(r"G6P202 texture_replace=refused reason=bad_end", logs["refused"])
              and "G6P202 ready" not in logs["refused"], "refused: the altered manifest is refused whole")
    if "sizechg" in logs:
        check(re.search(r"G6P202 failed .*reason=file_size_changed", logs["sizechg"])
              and "G6P202 ready" not in logs["sizechg"], "sizechg: the entry fails, the game's texture stays")
    if "budget" in logs:
        st = stats("budget")
        # G6-P203 (D-429): a picture larger than the whole budget fails once (larger_than_budget) instead of being
        # refused and retried; one that could fit after eviction is refused for the budget
        check("G6P202 ready" not in logs["budget"] and st and (
              (re.search(r"G6P202 budget ", logs["budget"]) and st[5] >= 1)
              or (re.search(r"G6P202 failed .*reason=larger_than_budget", logs["budget"]) and st[4] >= 1)),
              f"budget: not drawn under the 64 MB budget, the game's texture stays (stats {st})")
    for c, r in runs.items():
        check("M23 haptics policy=suppressed physical_pad_drivers=none" in logs[c], f"{c}: M23 haptics line")
    fr = {c: frames(r) for c, r in runs.items()}
    table = {}
    if "base" in fr and all(len(v) >= 2 for v in fr.values()):
        regions = {**TEXTURE, **SPRITES}
        for i in (0, 1):
            table[i] = {n: {c: region_diff(fr["base"][i], fr[c][i], box) for c in fr if c != "base"}
                        for n, box in regions.items()}
            for n in regions:
                print(f"  f{i} {n:13s} " + "  ".join(f"{c} {table[i][n][c]:6.2f}" for c in table[i][n]), flush=True)
        same_cases = [c for c in ("log", "refused", "sizechg", "budget") if c in fr]
        noise = max([table[i][n][c] for i in (0, 1) for n in regions for c in same_cases] or [0.0])
        for c in same_cases:
            worst = max(table[i][n][c] for i in (0, 1) for n in regions)
            check(worst <= 3.0, f"{c}: frames equal to base (largest region difference {worst})")
        if "plain" in fr:
            worst_t = max(table[i][n]["plain"] for i in (0, 1) for n in TEXTURE)
            worst_s = max(table[i][n]["plain"] for i in (0, 1) for n in SPRITES)
            check(worst_t <= 4.0 and worst_s <= 3.0,
                  f"plain: the 4x copy renders like the game's texture (texture regions <= {worst_t}, others "
                  f"<= {worst_s}; noise {noise})")
        if "grid" in fr:
            low_t = min(table[i][n]["grid"] for i in (0, 1) for n in OPAQUE)
            hole = max(table[i][n]["grid"] for i in (0, 1) for n in HOLE)
            worst_s = max(table[i][n]["grid"] for i in (0, 1) for n in SPRITES)
            check(low_t >= 8.0 and worst_s <= 3.0,
                  f"grid: the texture's opaque regions change (smallest {low_t}), the other textures' do not "
                  f"(largest {worst_s})")
            check(hole <= 3.0, f"grid: the texture's transparent hole stays transparent (largest difference {hole})")
    else:
        check(False, f"two frames per run ({ {c: len(v) for c, v in fr.items()} })")
    # Performance (M11 guest-swap pacing after boot): a replacement must not add hitches against the feature-off run.
    perf = {c: pacing(logs[c]) for c in runs}
    for c, p in perf.items():
        print(f"  pacing {c:8s} {p}", flush=True)
        m = re.findall(r"G6P202 ready .*prep_ms=(\d+)", logs[c])
        if m:
            print(f"  prep_ms {c:8s} {m}", flush=True)
    if perf.get("base"):
        b = perf["base"]
        for c in ("plain", "grid", "log"):
            p = perf.get(c)
            if p:
                check(p["over_33ms"] <= b["over_33ms"] + 2 and p["max_us"] <= max(2 * b["max_us"], 50000),
                      f"{c}: no added hitches (over_33ms {p['over_33ms']} vs {b['over_33ms']}, max {p['max_us']} vs "
                      f"{b['max_us']} us; mean {p['mean_us']} vs {b['mean_us']} us)")
    results.append(judges(list(runs.values())) == 0)
    out = WORK / f"{tag}_judge.json"
    out.write_text(json.dumps({"runs": runs, "table": table, "perf": perf, "mods": info}, indent=1,
                              ensure_ascii=False) + "\n",
                   encoding="utf-8")
    n = results.count(False)
    print(f"G6P202_TEXTURE_GAME {'PASS' if not n else 'FAIL'} {len(results) - n}/{len(results)}", flush=True)
    return 1 if n else 0


def compat(tag, mods_tag, base_tag, seconds):
    info = json.loads((WORK / mods_tag / "cases.json").read_text(encoding="utf-8"))
    for mode, extra in RATE_MODES.items():
        run_case(tag, f"grid_{mode}", info["cases"]["grid"]["plan_dir"], seconds=seconds, extra_env=extra)
    results = []

    def check(ok, label):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'} {label}", flush=True)
    ref = {c: frames(f"g6p202_{base_tag}_{c}") for c in ("base", "grid")}
    runs = []
    for mode in RATE_MODES:
        run = f"g6p202_{tag}_grid_{mode}"
        runs.append(run)
        log = run_log(run)
        m = re.search(r"G6P202 ready (.*)", log)
        check(m is not None and "texture_replace=on" in log, f"{mode}: replacement ready ({m.group(1) if m else '-'})")
        rate = {"native120": r"G6P191 native120 mode=decoupled target_fps=120 ",
                "fg120": r"source_hz=60 output_target_hz=120"}
        check(re.search(rate[mode], log) is not None, f"{mode}: the rate mode is active in the log")
        fr = frames(run)
        if len(fr) >= 2 and all(len(v) >= 2 for v in ref.values()):
            same = max(region_diff(ref["grid"][i], fr[i], b) for i in (0, 1) for b in {**TEXTURE, **SPRITES}.values())
            moved = min(region_diff(ref["base"][i], fr[i], TEXTURE[n]) for i in (0, 1) for n in OPAQUE)
            check(same <= 4.0 and moved >= 8.0, f"{mode}: frames equal the 60 FPS grid run (largest difference "
                  f"{same}) and differ from the game's texture (smallest {moved})")
        else:
            check(False, f"{mode}: two frames ({len(fr)})")
        p = pacing(log)
        print(f"  pacing {mode}: {p}", flush=True)
    results.append(judges(runs) == 0)
    n = results.count(False)
    print(f"G6P202_TEXTURE_COMPAT {'PASS' if not n else 'FAIL'} {len(results) - n}/{len(results)}", flush=True)
    return 1 if n else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "ident", "judges", "suite", "judge", "compat", "levelplay", "playpath"])
    ap.add_argument("--cases", default=",".join(CASES))
    ap.add_argument("--steps", type=Path, default=STEPS)
    ap.add_argument("args", nargs="+")
    ap.add_argument("--plan-dir")
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--seconds", type=int, default=120)
    a = ap.parse_args()
    if a.cmd == "run":
        tag, case = a.args
        if not re.fullmatch(r"[A-Za-z0-9_]+", tag + case):
            ap.error("TAG / CASE: letters, digits, underscore")
        return run_case(tag, case, a.plan_dir, a.log, a.seconds)[1]
    if a.cmd == "suite":
        return suite(a.args[0], a.args[1], [c for c in a.cases.split(",") if c], a.seconds, a.steps)
    if a.cmd == "judge":
        return judge(a.args[0], a.args[1])
    if a.cmd == "levelplay":
        return levelplay(a.args[0], a.args[1], a.args[2], a.seconds)
    if a.cmd == "playpath":
        print(json.dumps(play_path(a.args[0], a.args[1], "g6p202-check"), indent=1))
        return 0
    if a.cmd == "compat":
        return compat(a.args[0], a.args[1], a.args[2], a.seconds)
    if a.cmd == "ident":
        return ident(a.args[0])
    return judges(a.args)


if __name__ == "__main__":
    sys.exit(main())
