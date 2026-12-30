"""G6-P259: do objects that a mod may move by evidence (D-483) still do their work at the new place? Hidden runs, HD+, no input.

Rayman stands still at the start of a level. One object of each chosen model is placed on him (case "on"), and in a control
run 5 units away from its own place (case "off"). Read-only samples every 0.1 s: the behaviour each object's script is in, its
position, whether it is still in the level, and Rayman's behaviour and variables.

  g6p259_interaction.py LEVEL... [--models NAME,NAME] [--tag a]     both runs of each level, then the comparison
  g6p259_interaction.py judge [--tag a]

An object "reacted" when it entered a behaviour, or left the level, on Rayman but not in the control run, and Rayman was within
2 units of it. It only "woke" when it had not started in the control run and entered a single behaviour. That is all this shows: not that every later event of the level that involves the object still works.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g6p256_actor_sweep as sweep  # noqa: E402

rm, GAME, ROOT, TOOLS, RUNS = sweep.rm, sweep.GAME, sweep.ROOT, sweep.TOOLS, sweep.RUNS
WORK = ROOT / "private" / "work" / "g6p259_interaction"
MODELS = ("LAU_mLums", "NIK_mPickup", "NIK_mPickupGrape", "LAU_mLumGrappin", "NIK_SpoRamassable", "Mic_mGenBonus", "SET_mTeensy",
          "Mic_mCrateToBreak")
SECONDS, WATCH = 60, 35
RAY = "YLT_RaymanModel"


def name(key):
    return key.split("\\")[1] if "\\" in key else key


def chosen(level, models):
    """The first movable object of each model: [(key, instance, so, original position, matrix hash)]."""
    out = {}
    for a in sweep.accepted(level) + sweep.accepted(level, True):
        if name(a[0]) in models:
            out.setdefault(name(a[0]), a)
    return list(out.values())


def rayman_so():
    ix = rm.read_script_index(GAME, "fix")
    return [i["so"] for k, insts in ix["placements"].items() if name(k) == RAY for i in insts or ()]


def run_case(level, case, tag, actors, places):
    import block8_probe as bp
    from m5_live import Actor, Process
    from r3hd_profile_env import profile_env
    work, run = WORK / tag / level / case, f"g6p259i_{tag}_{level}_{case}"
    if (work / "samples.json").is_file():
        return json.loads((work / "samples.json").read_text(encoding="utf-8"))
    if (RUNS / run).exists():
        raise SystemExit(f"exists: {RUNS / run}")
    if "r3hd.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq r3hd.exe", "/NH"], capture_output=True, text=True).stdout:
        raise SystemExit("another r3hd.exe is running")
    paths = {"home": None, "game": GAME, "mods": work / "mods", "cache": work / "cache"}
    package = work / "package"
    package.mkdir(parents=True)
    (package / "mod.json").write_text(json.dumps({
        "format": rm.FORMAT, "id": f"g6p259.{level.replace('_', '-')}-{case}", "name": "interaction", "version": "1.0.0",
        "description": "interaction", "target": {"title_id": rm.TITLE_ID, "releases": rm.release_ids(paths), "min_port_version": "0.0.1"},
        "overrides": [{"type": "actor-position", "level": level, "model": k, "instance": n, "matrix_sha256": h,
                       "position": [sweep.f32(c) for c in p]} for (k, n, _, _, h), p in zip(actors, places)]}), encoding="utf-8")
    rm.cmd_import(paths, package, enable=True)
    plan = rm.resolve_all(paths, write_plan=paths["cache"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("R3HD_")}
    env.update(profile_env("hdplus"))
    env["R3HD_MODS_PLAN"] = str(paths["cache"] / rm.PLAN_NAME)
    (work / "steps.txt").write_text(f"wait {SECONDS - 6}\n", encoding="ascii")
    out = {"level": level, "case": case, "places": places, "samples": []}
    with (work / "driver.log").open("w") as log:
        game = subprocess.Popen([sys.executable, str(TOOLS / "m9_license_run.py"), run, str(work / "steps.txt"), "--license-mask", "1",
                                 "--seconds", str(SECONDS), "--play", "--test-level", level, "--user-root", run],
                                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        needle, base, opened, end = re.compile(rf"[\\/]{level}\.lvl result=00000000", re.I), None, None, time.monotonic() + 40
        while time.monotonic() < end and game.poll() is None and opened is None:
            time.sleep(0.25)
            path = RUNS / run / "runtime.log"
            text = path.read_text(errors="replace") if path.is_file() else ""
            found = re.search(r"virtual base 0x0*([0-9A-Fa-f]+),", text)
            base = found[1] if found else base
            opened = time.monotonic() if base and needle.search(text) else None
        if opened:
            process = Process(json.loads((RUNS / run / "process.json").read_text(encoding="utf-8-sig"))["pid"], int(base, 16))
            areas = None
            while time.monotonic() < opened + 15 and not (areas and areas.get(0) and areas.get(1)):
                areas = bp.areas(process)
                time.sleep(0.1)
            time.sleep(1.0)
            ray = Actor(process, areas[0]["base"] + rayman_so()[0] - 4)
            out["rayman_model"] = ray.model
            live = [Actor(process, areas[1]["base"] + a[2] - 4) for a in actors]

            def look(a):
                try:
                    return [a.comport(), a.position(), a.alive()]
                except Exception:  # noqa: BLE001 - gone, or the level changed
                    return [None, None, False]
            stop = time.monotonic() + WATCH
            while time.monotonic() < stop and process.running():
                out["samples"].append([round(time.monotonic() - opened, 2), look(ray), *map(look, live)])
                time.sleep(0.1)
        game.wait(timeout=SECONDS + 200)
    out["exit"] = game.returncode
    text = "\n".join(p.read_text(errors="replace") for p in (RUNS / run).glob("runtime*.log"))
    out["served"] = [len(set(re.findall(r"M33 mods served mod=\S+ file=\S+ offset=(\d+)", text))), plan["ranges"]]
    out["haptics_off"] = "M23 haptics policy=suppressed physical_pad_drivers=none" in text
    (work / "samples.json").write_text(json.dumps(out) + "\n", encoding="utf-8")
    return out


def valid(row):
    return bool(row["samples"]) and row["exit"] == 0 and row["served"][0] == row["served"][1] and row["haptics_off"]


def settled(samples):
    """Rayman's place when he has stopped moving (the last sample), or None if he was still moving in the last 5 s."""
    late = [s[1][1] for s in samples if s[1][1] and s[0] > samples[-1][0] - 5]
    return late[-1] if late and all(math.dist(p, late[-1]) < 0.1 for p in late) else None


def compare(on, off, i):
    """What object i did with Rayman on it that it did not do in the control run."""
    seen = {s[2 + i][0] for s in off["samples"]}
    fresh = [(s[0], s[2 + i][0]) for s in on["samples"] if s[2 + i][0] not in seen and s[2 + i][0]]
    near = min((math.dist(s[1][1], s[2 + i][1]) for s in on["samples"] if s[1][1] and s[2 + i][1]), default=math.inf)
    far = min((math.dist(s[1][1], s[2 + i][1]) for s in off["samples"] if s[1][1] and s[2 + i][1]), default=math.inf)
    gone = not on["samples"][-1][2 + i][2] and off["samples"][-1][2 + i][2]
    order = list(dict.fromkeys(c for _, c in fresh))
    # a first behaviour after a control run that only saw the starting one shows that the object woke, no more
    woke = seen and all(re.search("init", c or "", re.I) for c in seen) and len(order) == 1 and not gone
    kind = "woke" if woke and near < 2 < far else "reacted" if (fresh or gone) and near < 2 < far else "contact" if near < 2 < far else "not tested"
    return {"kind": kind, "new_behaviours": order, "first_s": fresh[0][0] if fresh else None, "left_level": gone,
            "nearest": [round(near, 2), round(far, 2)], "usual": sorted(filter(None, seen))}


def judge(tag):
    total = {}
    for d in sorted((WORK / tag).iterdir()):
        try:
            on, off = (json.loads((d / c / "samples.json").read_text(encoding="utf-8")) for c in ("on", "off"))
        except OSError:
            continue
        info = json.loads((d / "actors.json").read_text(encoding="utf-8"))
        print(d.name, "VALID" if valid(on) and valid(off) else "INVALID")
        for i, key in enumerate(info):
            r = compare(on, off, i)
            print(f"  {key[0]:22} #{key[1]:<3} {r}")
            if valid(on) and valid(off):
                total.setdefault(key[0], Counter())[r["kind"]] += 1
    print("TOTAL", {k: dict(v) for k, v in total.items()})
    return 0


def selftest():
    def row(pairs):
        return {"samples": [[t, ["r", [0, 0, 0], True], list(o)] for t, o in enumerate(pairs)]}
    far, near = [9, 0, 0], [1, 0, 0]
    off = row([("wait", far, True)] * 3)
    cases = [(row([("wait", near, True), ("taken", near, True)]), "reacted"), (row([("wait", near, True)] * 2), "contact"),
             (row([("wait", near, True), (None, None, False)]), "reacted"), (row([("taken", far, True)] * 2), "not tested")]
    bad = [c[1] for c in cases if compare(c[0], off, 0)["kind"] != c[1]]
    asleep = row([("x_Init", far, True)] * 3)
    bad += [w for o, w in (([("x_Init", near, True), ("x_loop", near, True)], "woke"),
                           ([("x_Init", near, True), ("x_loop", near, True), ("x_taken", near, True)], "reacted"))
            if compare(row(o), asleep, 0)["kind"] != w]
    still = [[t, ["r", [0, 0, 0], True]] for t in range(9)]
    bad += ["settled"] if settled(still) != [0, 0, 0] or settled(still + [[9, ["r", [3, 0, 0], True]]]) is not None else []
    print("G6P259_INTERACTION_SELFTEST", "FAIL " + str(bad) if bad else "PASS 8 / 8")
    return bool(bad)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("levels", nargs="+")
    p.add_argument("--models", default=",".join(MODELS))
    p.add_argument("--tag", default="a")
    a = p.parse_args()
    if a.levels == ["selftest"]:
        return selftest()
    if a.levels == ["judge"]:
        return judge(a.tag)
    for level in a.levels:
        actors = chosen(level, a.models.split(","))
        if not actors:
            print(level, "none of these models", flush=True)
            continue
        d = WORK / a.tag / level
        d.mkdir(parents=True, exist_ok=True)
        (d / "actors.json").write_text(json.dumps([[name(k), n] for k, n, *_ in actors]), encoding="utf-8")
        off = run_case(level, "off", a.tag, actors, [[p[0] + 5, p[1], p[2]] for _, _, _, p, _ in actors])
        place = settled(off["samples"]) if off["samples"] else None
        if not place:
            print(level, "Rayman did not stand still at the start; not tested", off.get("rayman_model"), flush=True)
            continue
        run_case(level, "on", a.tag, actors, [[place[0], place[1], place[2] + 0.5]] * len(actors))
        print(level, "done", flush=True)
    return judge(a.tag)


if __name__ == "__main__":
    sys.exit(main())
