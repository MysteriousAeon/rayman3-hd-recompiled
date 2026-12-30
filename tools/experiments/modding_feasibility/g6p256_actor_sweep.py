#!/usr/bin/env python3
"""G6-P256: does an actor keep an edited position, and does it walk an edited route? One hidden run for each level.

    g6p256_actor_sweep.py run LEVEL... | all [--tag T] [--dx 5]   hidden games, one after the other; finished levels are skipped
    g6p256_actor_sweep.py run LEVEL... | all --routes [--tag r]   the same for routes (waypoints)
    g6p256_actor_sweep.py export                                  tools/r3hd_editor_levels.json from the runs a, b (+5), c (-5) and r (routes)
    g6p256_actor_sweep.py judge [--tag T]                         table + private/work/g6p256/T/result.json
    g6p256_actor_sweep.py selftest                                the classifier on made-up samples; no game

Protocol (fixed before the first run). For a level, every actor the compiler accepts (placement_rows, D-229) is moved by
DX along x with an ordinary mod. The level is opened directly, without input, sound or window (run_milestone6.ps1). The
position of each actor is read, never written, from 2 s after the level opened, every 0.5 s for WATCH seconds.
  kept        at the authored point (0.01) in the first and in every later sample, and alive
  moved       at the authored point at first, somewhere else later: it starts there and then moves by itself
  overridden  at its original point although the mod was served: the game puts it back
  elsewhere   at a third point at first
  unread      not in memory at the first sample (created later, or the level uses another copy)
A run counts only if the game served every range, ended by itself with exit code 0 and left no process behind.
"elsewhere" is settled by two more runs, one with +5 and one with -5 units. When both first samples are the same (0.5
from above) the game chooses the place itself; when they are 10 apart along x the actor took the edit and had already
moved; anything else stays unknown.

The runs a, b and c of 2026-12-24 had no profile set (Vanilla); later runs use HD+ unless --profile vanilla.

"kept" says where the actor stands. It says nothing about what it does there: no player came near it.

Routes (fixed before their first run). Every waypoint the compiler accepts is moved by 2 units, each route as a whole and
across its longer side, so that the old and the new route do not lie on each other. The owner of each route is watched ten
times a second. Seen from above, a sample is "on" a route within 0.5 units of one of its lines.
  followed    it moved, at least half of its samples are on the new route and at least 0.4 more than on the old one
  ignored     the same with old and new exchanged
  still       it moved less than 1 unit in all, so nothing can be said
  unclear     anything else

One point (--one, fixed before its first run). Only the routes that were followed, and of each only the middle
movable point. Seen from above, how near the walker came to the new place of the point and to its old place:
  reached     within 0.5 of the new place, never within 0.5 of the old one
  old_place   the other way round
  not_there   within 0.5 of neither: it did not come by in the time
  both        within 0.5 of both
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]
ROOT = TOOLS.parent
sys.path[:0] = [str(HERE), str(TOOLS)]
import r3hd_mods as rm  # noqa: E402

GAME = ROOT / "private/extracted/5841123F"
RUNS = ROOT / "private/work/m6_runs"
WORK = ROOT / "private/work/g6p256"
SECONDS, WATCH = 45, 20.0


def f32(v):
    return struct.unpack(">f", struct.pack(">f", v))[0]


SETS_POSITION = rm.model_sets_position   # the compiler's own rule; accepted() may switch it off for this process


def accepted(level, scripted=False):
    """[(key, instance, so, original position, matrix hash)] of every actor the compiler lets a mod move; with scripted, of
    those it refuses only because the model's scripts can set a position (this process then no longer refuses them)."""
    ix, out = rm.read_script_index(GAME, level), []
    sets = {k for k in ix["placements"] if SETS_POSITION(ix, k)}
    rm.model_sets_position = (lambda ix, key: False) if scripted else SETS_POSITION
    for key, insts in sorted(ix["placements"].items()):
        if scripted != (key in sets):
            continue
        for row, inst in zip(rm.placement_rows(ix, insts, key) if insts else [], insts or []):
            if "cannot_change" not in row and all(math.isfinite(c) for c in row["position"]):
                out.append((key, row["instance"], inst["so"], row["position"], row["matrix_sha256"]))
    return out


def classify(samples, authored, original):
    """samples: [(position or None, alive)] in time order."""
    first = samples[0][0] if samples else None
    if first is None:
        return "unread"
    if math.dist(first, authored) >= 0.01:
        return "overridden" if math.dist(first, original) < 0.01 else "elsewhere"
    return "kept" if all(p is not None and math.dist(p, authored) < 0.01 and alive for p, alive in samples) else "moved"


def on_route(point, nodes, edges):
    """Distance from above between a point and the lines (or single points) of a route."""
    best = min((math.dist(point[:2], n[:2]) for n in nodes if n), default=math.inf)
    for i, j in edges:
        if nodes[i] and nodes[j]:
            (ax, ay), (bx, by) = nodes[i][:2], nodes[j][:2]
            l2 = (bx - ax) ** 2 + (by - ay) ** 2
            t = max(0.0, min(1.0, ((point[0] - ax) * (bx - ax) + (point[1] - ay) * (by - ay)) / l2)) if l2 else 0.0
            best = min(best, math.dist(point[:2], (ax + t * (bx - ax), ay + t * (by - ay))))
    return best


def classify_route(samples, old, new, edges):
    points = [p for p, _ in samples if p is not None]
    if not points:
        return "unread", 0.0, 0.0
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    on_new, on_old = (sum(on_route(p, r, edges) < 0.5 for p in points) / len(points) for r in (new, old))
    kind = ("still" if length < 1.0 else "followed" if on_new >= 0.5 and on_new - on_old >= 0.4 else
            "ignored" if on_old >= 0.5 and on_old - on_new >= 0.4 else "unclear")
    return kind, round(on_new, 2), round(on_old, 2)


def routes(level, by=2.0):
    """[(key, instance, variable, owner so, old nodes, new nodes, edges, waypoint hashes)] of the routes with a movable waypoint."""
    import r3hd_level_editor_core as core
    m, out = core.ViewModel(GAME, level), []
    for (key, n, var), g in sorted(m.graphs.items()):
        if g["compiler_status"] == "locked" or n >= len(m.ix["placements"].get(key, [])):  # no actor to watch
            continue
        old = [nd and nd["position"] for nd in g["nodes"]]
        hashes = [nd["waypoint_sha256"] if nd and not nd["why"] else None for nd in g["nodes"]]
        if any(hashes):
            wide = [max(c) - min(c) for c in zip(*(p[:2] for p in old if p))]
            d = (by, 0.0) if wide[1] >= wide[0] else (0.0, by)
            new = [p and ((f32(p[0] + d[0]), f32(p[1] + d[1]), p[2]) if h else p) for p, h in zip(old, hashes)]
            out.append((key, n, var, m.ix["placements"][key][n]["so"], old, new, g["edges"], hashes))
    return out


def ref(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]   # r3hd_level_editor_core.model_ref


def one_point(items, followed):
    """The followed routes with only their middle movable point at its new place."""
    out = []
    for key, n, var, so, old, new, edges, hashes in items:
        if (ref(key), n, var) in followed:
            pick = [i for i, h in enumerate(hashes) if h]
            pick = pick[len(pick) // 2]
            out.append((key, n, var, so, old, [q if i == pick else p for i, (p, q) in enumerate(zip(old, new))], edges,
                        [h if i == pick else None for i, h in enumerate(hashes)]))
    return out


def classify_point(samples, old, new):
    near = [min((math.dist(p[:2], q[:2]) for p, _ in samples if p is not None), default=math.inf) for q in (new, old)]
    kind = {(True, False): "reached", (False, True): "old_place", (False, False): "not_there", (True, True): "both"}[
        near[0] < 0.5, near[1] < 0.5]
    return kind, *(round(d, 2) if d < math.inf else None for d in near)


def run_level(level, tag, dx, walk=False, profile="hdplus", one=False, scripted=False):
    from r3hd_profile_env import profile_env
    import block8_probe as bp
    from m5_live import Actor, Process
    work = WORK / tag / level
    if (work / "row.json").is_file():
        return "done before"
    if "r3hd.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq r3hd.exe", "/NH"], capture_output=True, text=True).stdout:
        raise SystemExit("another r3hd.exe is running")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    actors = routes(level) if walk else accepted(level, scripted)
    if one:
        import r3hd_level_editor_core as core
        actors = one_point(actors, core.load_measured_routes().get(level, set()))
    if not actors:
        return "nothing to move"
    run = f"g6p256_{tag}_{level}"
    if (RUNS / run).exists():
        raise SystemExit(f"exists: {RUNS / run}")
    paths = {"home": None, "game": GAME, "mods": work / "mods", "cache": work / "cache"}
    if walk:
        overrides = [{"type": "waypoint-position", "level": level, "model": k, "instance": n, "variable": v, "node": i,
                      "waypoint_sha256": h, "position": list(p)}
                     for k, n, v, _, _, new, _, hashes in actors for i, (p, h) in enumerate(zip(new, hashes)) if h]
    else:
        want = [[f32(p[0] + dx), p[1], p[2]] for _, _, _, p, _ in actors]
        overrides = [{"type": "actor-position", "level": level, "model": k, "instance": n, "matrix_sha256": h, "position": w}
                     for (k, n, _, _, h), w in zip(actors, want)]
    manifest = {"format": rm.FORMAT, "id": f"g6p256.{level.replace('_', '-')}", "name": f"sweep {level}", "version": "1.0.0",
                "description": "position sweep", "target": {"title_id": rm.TITLE_ID, "releases": rm.release_ids(paths), "min_port_version": "0.0.1"},
                "overrides": overrides}
    package = work / "package"
    package.mkdir()
    (package / "mod.json").write_text(json.dumps(manifest), encoding="utf-8")
    rm.cmd_import(paths, package, enable=True)
    plan = rm.resolve_all(paths, write_plan=paths["cache"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("R3HD_")}
    env.update(profile_env(profile))
    env["R3HD_MODS_PLAN"] = str(paths["cache"] / rm.PLAN_NAME)
    (work / "steps.txt").write_text(f"wait {SECONDS - 6}\n", encoding="ascii")
    row = {"level": level, "run": run, "dx": dx, "routes": walk, "profile": profile, "scripted": scripted, "ranges": plan["ranges"], "actors": len(actors)}
    samples = [[] for _ in actors]
    with (work / "driver.log").open("w") as log:
        game = subprocess.Popen([sys.executable, str(TOOLS / "m9_license_run.py"), run, str(work / "steps.txt"), "--license-mask", "1",
                                 "--seconds", str(SECONDS), "--play", "--test-level", level, "--user-root", run],
                                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        needle = re.compile(rf"[\\/]{level}\.lvl result=00000000", re.I)
        opened = base = None
        end = time.monotonic() + 40
        while time.monotonic() < end and game.poll() is None and opened is None:
            time.sleep(0.25)
            path = RUNS / run / "runtime.log"
            text = path.read_text(errors="replace") if path.is_file() else ""
            found = re.search(r"virtual base 0x0*([0-9A-Fa-f]+),", text)
            base = found[1] if found else base
            opened = time.monotonic() if base and needle.search(text) else None
        if opened is None:
            row["error"] = "level did not open"
        else:
            process = Process(json.loads((RUNS / run / "process.json").read_text(encoding="utf-8-sig"))["pid"], int(base, 16))
            area = None
            while time.monotonic() < opened + 15 and area is None:
                areas = bp.areas(process)
                area = areas[1]["base"] if areas and areas.get(1) else None
                time.sleep(0.1)
            time.sleep(2.0)
            live = []
            for item in actors:
                so = item[3 if walk else 2]
                try:
                    live.append(Actor(process, area + so - 4))
                except Exception:  # noqa: BLE001 - not loaded, or another object at this place
                    live.append(None)
            stop = time.monotonic() + WATCH
            row["first_s"] = round(time.monotonic() - opened, 2)

            def behaviour(actor):
                try:
                    return actor.comport()
                except Exception:  # noqa: BLE001
                    return None
            row["behaviours"] = [[behaviour(a)] for a in live]
            while time.monotonic() < stop and process.running():
                for actor, series in zip(live, samples):
                    try:
                        series.append((actor.position(), actor.alive()))
                    except Exception:  # noqa: BLE001
                        series.append((None, False))
                time.sleep(0.1 if walk else 0.5)
            for seen, a in zip(row["behaviours"], live):
                seen.append(behaviour(a))
            try:  # G6-P255: entries ever used of the 100 in the game's cleanup table (sub_82171558 has no check for its end)
                table = struct.unpack(">100I", process.read(0x8288AEC0, 400))
                row["cleanup_high"] = next((i for i, v in enumerate(table) if not v), 100)
            except Exception as exc:  # noqa: BLE001
                row["cleanup_high"] = f"unread: {exc}"
        game.wait(timeout=SECONDS + 200)
    row["exit"] = game.returncode
    text = "\n".join(p.read_text(errors="replace") for p in (RUNS / run).glob("runtime*.log"))
    row["served"] = len(set(re.findall(r"M33 mods served mod=\S+ file=\S+ offset=(\d+)", text)))
    row["haptics_off"] = "M23 haptics policy=suppressed physical_pad_drivers=none" in text
    row["samples"] = len(samples[0])
    row["result"] = [[k, n, *classify_route(s, old, new, edges), v] for (k, n, v, _, old, new, edges, _), s
                     in zip(actors, samples)] if walk else [[k, n, classify(s, w, o), *([round(c, 3) for c in at[0]] if at and at[0] else None for at in (s and s[-1], s and s[0]))]
                     for (k, n, _, o, _), w, s in zip(actors, want, samples)]
    if one:
        row["one"] = True
        row["result"] = []
        for (k, n, v, _, old, new, _, hashes), s in zip(actors, samples):
            i = next(i for i, h in enumerate(hashes) if h)
            row["result"].append([k, n, *classify_point(s, old[i], new[i]), v])
    (work / "row.json").write_text(json.dumps(row, indent=1) + "\n", encoding="utf-8")
    return dict(Counter(r[2] for r in row["result"])), row["exit"], f"served {row['served']}/{row['ranges']}", row.get("error", "")


def wait_until_idle():
    """The person's own game comes first: while something else keeps the graphics card busy, sleep a minute and look again."""
    while True:
        try:
            use = [int(subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], capture_output=True,
                                      text=True, timeout=20).stdout.split()[0]) for _ in range(4) if not time.sleep(0.5)]
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            return
        if min(use) < 40:
            return
        print(f"graphics card in use ({use} %), waiting", flush=True)
        time.sleep(60)


def judge(tag):
    total, out = Counter(), {}
    for path in sorted((WORK / tag).glob("*/row.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        problems = [w for w, bad in (("not opened", row.get("error")), ("exit", row["exit"]), ("not all served", row["served"] != row["ranges"]),
                                     ("haptics", not row["haptics_off"]), ("few samples", row["samples"] < 20)) if bad]
        c = Counter(r[2] for r in row["result"])
        print(f"{row['level']:10} {'VALID' if not problems else 'INVALID ' + ', '.join(problems):28} {dict(c)}")
        if not problems:
            total += c
            out[row["level"]] = row["result"]
    print("TOTAL", len(out), "levels", dict(total))
    (WORK / tag / "result.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return 0


def settle(plus, minus):
    """The letter of an "elsewhere" actor from its first positions in the two extra runs."""
    if not plus or not minus:
        return "u"
    d = [a - b for a, b in zip(plus, minus)]
    return "o" if math.hypot(d[0], d[1]) < 0.5 else "m" if abs(d[0] - 10) < 0.5 and abs(d[1]) < 0.5 else "u"


def moved_on(plus, minus):
    """The letter of a script-placed actor that left its new place, from its last positions in the +5 and the -5 run: it kept the shift
    ("m"), or it is at the same place in both, so its script chose that place ("o")."""
    if not plus or not minus:
        return "u"
    d = [a - b for a, b in zip(plus, minus)]
    aside = math.hypot(d[1], d[2])
    return "m" if abs(d[0] - 10) < 1 and aside < 1 else "o" if abs(d[0]) < 1 and aside < 1 else "u"


def started(key, behaviours):
    """Whether the object's script had left its very first behaviour when the run looked. An object that had not may stand at its new place only
    because nothing has happened to it yet: `Mic_mGenBonus` in fact_40 took its script's place as soon as Rayman was near (E-768)."""
    return any(b and b != key.rsplit(":", 1)[-1] for b in behaviours)


def release(rows):
    """{(level, key, instance): letter} from [(level, key, instance, letter, started)]: an object that had not started counts ("k", "m") only if
    three started ones of its kind took their new place and none was put back; else "s"."""
    good, bad = Counter(), Counter()
    for _, key, _, letter, awake in rows:
        good[key] += awake and letter in "km"
        bad[key] += awake and letter == "o"
    return {(lv, key, n): "s" if letter in "km" and not awake and (good[key] < 3 or bad[key]) else letter for lv, key, n, letter, awake in rows}


def export():
    """The evidence file of the level editor, from valid runs only."""
    for tag in "abctw":
        judge(tag)
    runs = {t: json.loads((WORK / t / "result.json").read_text(encoding="utf-8")) for t in "abctw"}
    first = {t: {(lv, r[0], r[1]): r[4] for lv, rows in runs[t].items() for r in rows} for t in "bctw"}
    last = {t: {(lv, r[0], r[1]): r[3] for lv, rows in runs[t].items() for r in rows} for t in "tw"}
    levels, total, scripted, files = {}, Counter(), Counter(), {}
    # a: +5 units, b and c: the undecided ones again (+5, -5); w and t: the same for the actors a script can place
    for run, plus, minus, count in (("a", "b", "c", total), ("w", "w", "t", scripted)):
        rows_ = []
        for lv, rows in sorted(runs[run].items()):
            seen = json.loads((WORK / run / lv / "row.json").read_text(encoding="utf-8")).get("behaviours") if run == "w" else None
            for i, (key, n, kind, *_) in enumerate(rows):
                letter = {"kept": "k", "moved": "m", "overridden": "o", "unread": "u"}.get(kind) or settle(
                    first[plus].get((lv, key, n)), first[minus].get((lv, key, n)))
                if run == "w" and letter == "m":
                    letter = moved_on(last[plus].get((lv, key, n)), last[minus].get((lv, key, n)))
                rows_.append((lv, key, n, letter, seen is None or started(key, seen[i])))
        for (lv, key, n), letter in release(rows_).items():
            out = levels.setdefault(lv, {})
            out[ref(key)] = out.get(ref(key), "").ljust(n, "-") + letter
            count[letter] += 1
    levels = {lv: levels[lv] for lv in sorted(levels)}
    for lv in levels:
        files[lv] = hashlib.sha256(rm.script_level_files(GAME, lv)[0].read_bytes()).hexdigest()
    judge("r")
    walked = {lv: sorted([ref(r[0]), r[1], r[5]] for r in rows if r[2] == "followed")
              for lv, rows in sorted(json.loads((WORK / "r" / "result.json").read_text(encoding="utf-8")).items())}
    walked = {lv: rows for lv, rows in walked.items() if rows and lv in levels}
    path = TOOLS / "r3hd_editor_levels.json"
    path.write_bytes((json.dumps({"format": rm.PLACEMENT_EVIDENCE_FORMAT, "source": "g6p256_actor_sweep.py export", "files": files, "levels": levels,
                                  "routes": walked},
                                 indent=1) + "\n").encode())
    print("EXPORT", len(levels), "levels", dict(total), "placed by scripts", dict(scripted), "routes", sum(map(len, walked.values())), "in", len(walked))
    return 0


def selftest():
    a, o, z = (5.0, 0.0, 0.0), (0.0, 0.0, 0.0), (9.0, 9.0, 9.0)
    cases = [([(a, True)] * 3, "kept"), ([(a, True), (z, True)], "moved"), ([(a, True), (a, False)], "moved"), ([(o, True)] * 2, "overridden"),
             ([(z, True)], "elsewhere"), ([(None, False)], "unread"), ([], "unread"), ([(a, True), (None, False)], "moved"),
             ([(o, True), (a, True)], "overridden")]
    bad = [c for c in cases if classify(c[0], a, o) != c[1]]
    old, new, edges = [(0, 0, 0), (0, 10, 0)], [(2, 0, 0), (2, 10, 0)], [(0, 1)]
    path = lambda x, step=1: [((x, y * step, 1), True) for y in range(11)]  # noqa: E731
    walks = [(path(2), "followed"), (path(0), "ignored"), (path(1), "unclear"), (path(9), "unclear"), (path(2, 0), "still"),
             ([(None, False)], "unread"), (path(2)[:5] + path(9)[:6], "unclear")]
    bad += [c for c in walks if classify_route(c[0], old, new, edges)[0] != c[1]]
    points = [([(2, 5)], "reached"), ([(0, 5)], "old_place"), ([(9, 9)], "not_there"), ([(2, 5), (0, 5)], "both"), ([], "not_there")]
    bad += [c for c in points if classify_point([((x, y, 0), True) for x, y in c[0]], (0, 5, 0), (2, 5, 1))[0] != c[1]]
    item = ("k", 0, 1, 9, [(0, 0, 0), (0, 5, 0), (0, 9, 0)], [(2, 0, 0), (2, 5, 0), (2, 9, 0)], [], ["a", None, "c"])
    bad += [] if one_point([item], {(ref("k"), 0, 1)})[0][5] == [(0, 0, 0), (0, 5, 0), (2, 9, 0)] and one_point([item], set()) == [] else ["one"]
    bad += [c for c in (((1, 2, 3), (1.1, 2, 9), "o"), ((11, 2, 3), (1, 2, 3), "m"), ((5, 5, 5), (1, 2, 3), "u"), (None, (1, 2, 3), "u"))
            if settle(c[0], c[1]) != c[2]]
    bad += [c for c in (((15, 1, 1), (5, 1, 1.5), "m"), ((9, 1, 1), (9.5, 1, 1), "o"), ((15, 1, 1), (5, 9, 1), "u"), ((3, 3, 3), None, "u"), ((12, 0, 0), (9, 0, 0), "u"))
            if moved_on(c[0], c[1]) != c[2]]
    asleep, awake = [("a", "k:X", 0, "k", False)], [("a", "k:X", n, "k", True) for n in range(1, 4)]
    bad += [i for i, (rows, want) in enumerate(((asleep, "s"), (asleep + awake[:2], "s"), (asleep + awake, "k"), (asleep + awake + [("b", "k:X", 0, "o", True)], "s"),
                                                (awake[:1] + asleep, "s"))) if release(rows)[("a", "k:X", 0)] != want]
    bad += [] if release(awake[:1])[("a", "k:X", 1)] == "k" and started("p\\m:X", ["X", "Y"]) and not started("p\\m:X", ["X", None]) else ["started"]
    bad += [d for p, d in (((3, 5, 0), 3), ((0, 12, 9), 2)) if on_route(p, old, edges) != d]
    print("G6P256_SELFTEST", "PASS" if not bad else f"FAIL {bad}", len(cases) + len(walks) + len(points) + 18 - len(bad), "/", len(cases) + len(walks) + len(points) + 18)
    return bool(bad)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=("run", "judge", "export", "selftest"))
    p.add_argument("levels", nargs="*")
    p.add_argument("--tag", default="a")
    p.add_argument("--dx", type=float, default=5.0)
    p.add_argument("--routes", action="store_true")
    p.add_argument("--one", action="store_true", help="with --routes: one point of each followed route")
    p.add_argument("--scripted", action="store_true", help="the actors refused only because a script can set their position")
    p.add_argument("--profile", choices=("hdplus", "vanilla"), default="hdplus")
    a = p.parse_args()
    if a.one and not a.routes:
        p.error("--one needs --routes")
    if a.what != "run":
        return judge(a.tag) if a.what == "judge" else export() if a.what == "export" else selftest()
    catalog = json.loads((TOOLS / "r3hd_view_levels.json").read_text(encoding="utf-8"))["levels"]
    for level in [k for k, v in sorted(catalog.items()) if v["class"] == "view"] if a.levels == ["all"] else a.levels:
        wait_until_idle()
        t = time.monotonic()
        if subprocess.run([sys.executable, str(TOOLS / "r3hd_disk_preflight.py"), "hidden-run"], capture_output=True).returncode:
            raise SystemExit("not enough disk space")
        print(level, run_level(level, a.tag, a.dx, a.routes, a.profile, a.one, a.scripted), f"{time.monotonic() - t:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
