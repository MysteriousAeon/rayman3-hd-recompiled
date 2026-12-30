#!/usr/bin/env python3
"""G6-P256 (D-477): the levels outside the intros in which the level editor may move actors.

    python tools/g6p256_editor_levels_check.py --selftest    G6P256_EDITOR_SELFTEST PASS n/n   (no game data)
    python tools/g6p256_editor_levels_check.py --mutations   the selftest must fail on copies of the core with one
                                                             safeguard removed each
    python tools/g6p256_editor_levels_check.py check [LEVEL..]  the person's own files, read only: every measured level
                                                             opens, one move of every kind is refused or compiled

What an actor did in the game is recorded in r3hd_editor_levels.json by
tools/experiments/modding_feasibility/g6p256_actor_sweep.py. Replaces the check of the old development gate (G6-P66).
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import r3hd_mods as rm  # noqa: E402  (it puts tools/ first on the path itself)
if os.environ.get("G6P256_MUTANT_DIR"):
    sys.path.insert(0, os.environ["G6P256_MUTANT_DIR"])
import r3hd_level_editor_core as core  # noqa: E402

FAKE = "ab" * 32
INTROS = ["intro_10", "intro_15", "intro_20"]
LEVEL = "abc_10"


def key(name):
    return f"synthetic\\{name}\\{name}.rul^x"


def refused(fn, code="UNSUPPORTED"):
    try:
        fn()
    except core.EditorError as x:
        return x.code == code
    return False


def report(results, tag):
    for k, v in results:
        print(f"{'PASS' if v else 'FAIL'} {k}")
    ok = sum(1 for _, v in results if v)
    print(f"{tag} {'PASS' if ok == len(results) else 'FAIL'} {ok}/{len(results)}")
    return 0 if ok == len(results) else 1


def ref(name):
    return core.model_ref(key(name))


def project(level, actors=(), waypoints=()):
    p = core.new_remix(level)
    p["actors"] = [{"model": key(n), "instance": i, "matrix_sha256": FAKE, "position": list(pos)} for n, i, pos in actors]
    p["waypoints"] = [{"model": key(n), "instance": 0, "variable": 0, "node": 0, "waypoint_sha256": FAKE,
                       "position": list(pos)} for n, pos in waypoints]
    return p


def selftest() -> int:
    R = []
    pin = {k: h * 64 for k, h in (("lvl", "1"), ("ptr", "2"), ("transit", "3"))}
    view = {"class": "view", **pin}
    core._MEASURED = {LEVEL: {ref("A"): "kmous-"}, "gone_10": {ref("A"): "k"}, "shut_10": {ref("A"): "k"},
                      "intro_10": {ref("A"): "k"}}
    core._MEASURED_ROUTES = {LEVEL: {(ref("R"), 0, 0)}, "intro_10": {(ref("R"), 0, 0)}}
    core.view_catalog = lambda: {LEVEL: view, "shut_10": {**view, "class": "excluded"}, "intro_10": view, "seen_10": view}
    R.append(("S1 editable: the intros and measured levels the catalog pins and can show; nothing else",
              core.remix_level_names() == INTROS + [LEVEL] and not core.is_measured_level("intro_10")
              and core.is_measured_level(LEVEL) and all(refused(lambda lv=lv: core.new_remix(lv))
                                                       for lv in ("gone_10", "shut_10", "seen_10", "nothing"))))
    R.append(("S2 a measured level is still offered for looking at", LEVEL in core.view_level_names(core.view_catalog())))
    good = project(LEVEL, [("A", 0, (3.0, 0.0, 0.0))])
    q = core.check_remix(good)
    bad = copy.deepcopy(good)
    bad["target"]["lvl_sha256"] = FAKE
    R.append(("S3 the project carries the catalog's file hashes; any other is refused",
              q["target"] == {f"{k}_sha256": v for k, v in pin.items()} and refused(lambda: core.check_remix(bad))))
    way, walked = [("A", (1.0, 0.0, 0.0))], [("R", (0.0, 2.0, 0.0))]
    R.append(("S4 routes: in a measured level only one that was walked, refused before any game file is read; intros: as before",
              refused(lambda: core.check_remix(project(LEVEL, waypoints=way)))
              and refused(lambda: core.check_remix(project(LEVEL, waypoints=walked + way)))
              and core.check_remix(project(LEVEL, waypoints=walked))["waypoints"][0]["model"] == key("R")
              and core.measured_routes("intro_10") == set()
              and core.check_remix(project("intro_10", waypoints=way))["level"] == "intro_10"))

    class Level:
        level, max_actor_move = LEVEL, core.actor_move_limit(LEVEL)
        actors = {(key("A"), 0): {"name": "A", "instance": 0, "status": "placement", "why": "", "matrix_sha256": FAKE,
                                  "position": (0.0, 0.0, 0.0)}}
        graphs = {(key("R"), 0, 0): {"name": "R", "status": "supported", "why": "", "nodes": [
            {"why": "", "waypoint_sha256": FAKE, "position": (0.0, 0.0, 0.0)}]}}
    near = core.check_remix_level(project(LEVEL, [("A", 0, (0.0, -5.0, 0.0))]), Level)
    far = core.check_remix_level(project(LEVEL, [("A", 0, (5.01, 0.0, 0.0))]), Level)
    R.append(("S5 a move is refused beyond the 5 units that were measured; the intros keep 25",
              near == [] and len(far) == 1 and "at most 5" in far[0] and core.actor_move_limit("intro_10") == 25.0))

    class Intro(Level):
        level, max_actor_move = "intro_10", core.actor_move_limit("intro_10")

    class Placed(Intro):
        actors = {k: dict(v, max_move=core.MEASURED_MOVE) for k, v in Level.actors.items()}
    R.append(("S12 where a level allows more, an actor its script can place still moves only the measured 5 units (D-483)",
              [len(core.check_remix_level(project("intro_10", [("A", 0, (d, 0.0, 0.0))]), lv)) for lv, d in ((Intro, 20.0), (Placed, 5.0), (Placed, 5.01))]
              == [0, 0, 1]))

    status = [(core.measured_actor(LEVEL, key("A"), i) or ("none",))[0] for i in range(7)]
    R.append(("S6 letters: kept and moved = placement, own place = overridden, unclear or not started = locked, untested or missing = none",
              status == ["placement", "placement", "script_overridden", "locked", "locked", "none", "none"]
              and core.measured_actor("intro_15", key("A"), 0) is None))
    R.append(("S13 a level exit is locked in the new levels and carries a warning in the intros (E-775)",
              core.exit_status(LEVEL, "placement", "w") == ("locked", core.EXIT_NOTE)
              and core.exit_status("intro_15", "placement", "w") == ("placement", core.EXIT_NOTE + "; w")))
    R.append(("S14 a readable name stands beside the script name; an unknown kind keeps the script name alone",
              core.kind_label("Mic_mCrateToBreak") == "Crate to break (Mic_mCrateToBreak)" and core.kind_label("XYZ_m") == "XYZ_m"
              and core.KIND_NAMES[rm.LEVEL_EXIT].startswith("Level exit") and all(v.strip() == v and v.isascii() for v in core.KIND_NAMES.values())))
    fake = type("M", (), {"level": LEVEL, "max_actor_move": 5.0})()
    fake.actors = {i: {"status": s, "why": "w"} for i, s in enumerate(("placement", "experimental", "locked", "script_overridden"))}
    fake.graphs = {("1", 0, 0): {"status": "experimental", "why": "g"}, ("2", 0, 0): {"status": "locked", "why": "shared"},
                   (key("R"), 0, 0): {"status": "experimental", "why": "g"}}
    core.RemixModel._narrow(fake)
    locked = [g["status"] for g in fake.graphs.values()]
    R.append(("S7 only measured actors and walked routes stay editable; the compiler's own reasons stay",
              [a["status"] for a in fake.actors.values()] == ["placement", "locked", "locked", "script_overridden"]
              and fake.actors[2]["why"] == "w" and "at most 5" in fake.actors[0]["why"]
              and locked == ["locked", "locked", "supported"] and fake.graphs[("2", 0, 0)]["why"] == "shared"))
    step = [core.check_remix_level(project(LEVEL, waypoints=[("R", (0.0, y, 0.0))]), Level) for y in (2.0, 2.01)]
    R.append(("S10 a route point is refused beyond the 2 units that were measured; the intros keep 6",
              step[0] == [] and len(step[1]) == 1 and "at most 2" in step[1][0] and core.waypoint_move_limit("intro_10") == 6.0
              and core.graph_owner(Level, (key("R"), 0, 0))[1] == "R #0"))

    with tempfile.TemporaryDirectory(prefix="g6p256-") as td:
        f = Path(td) / "e.json"
        ok = {"format": core.MEASURED_FORMAT, "levels": {LEVEL: {ref("A"): "kmous-"}}}
        cases = [(ok, ok["levels"]), ({**ok, "format": "other"}, {}), ({**ok, "levels": []}, {}), ([], {}),
                 ({**ok, "levels": {"../x": {"a": "k"}, "ABC": {"a": "k"}, "abc_11": {"a": "z"}, "abc_12": {"a": 1},
                                    "abc_13": {}, "abc_14": "k"}}, {})]
        got = []
        for d, want in cases:
            f.write_text(json.dumps(d), encoding="utf-8")
            got.append(core.load_measured(f) == want)
        f.write_text("{", encoding="utf-8")
        R.append(("S8 a missing, broken or foreign evidence file gives no level, never an error",
                  all(got) and core.load_measured(f) == {} and core.load_measured(Path(td) / "none") == {}))
        routes = []
        for d, want in (([[key("R"), 0, 0]], {(key("R"), 0, 0)}), ([[key("R"), "0", 0]], None), ([[key("R"), 0]], None), ("x", None)):
            f.write_text(json.dumps({**ok, "routes": {LEVEL: d}}), encoding="utf-8")
            routes.append(core.load_measured_routes(f) == ({LEVEL: want} if want else {}) and core.load_measured(f) == ok["levels"])
        f.write_text(json.dumps(ok), encoding="utf-8")
        R.append(("S11 a file without routes, or with broken ones, offers no route and still offers its actors",
                  all(routes) and core.load_measured_routes(f) == {} == core.load_measured_routes(Path(td) / "none")))
        man = core.remix_manifest(q, core.mod_paths())
        (Path(td) / "mod").mkdir()
        (Path(td) / "mod/mod.json").write_bytes(core.manifest_bytes(man))
        back = core.project_from_mod(Path(td) / "mod")
        core._MEASURED = {}
        R.append(("S9 an exported mod opens again as the same project, and only while its level is measured",
                  back == ("v2", q) and refused(lambda: core.check_remix(q))
                  and refused(lambda: core.project_from_mod(Path(td) / "mod"), "NOT_EDITOR_MOD")))
    return report(R, "G6P256_EDITOR_SELFTEST")


MUTATIONS = [
    ("the catalog's class is ignored", 'and view_catalog().get(lv, {}).get("class") == "view")', "and lv in view_catalog())"),
    ("routes allowed", '    if is_measured_level(p["level"]):   # D-477', "    if False:   # D-477"),
    ("route distance of the intros", "    return MEASURED_ROUTE_MOVE if is_measured_level(level) else MAX_WAYPOINT_MOVE",
     "    return MAX_WAYPOINT_MOVE"),
    ("every route counts as walked", '            if g["status"] != "locked" and route_walked(self.level, gid):', '            if g["status"] != "locked":'),
    ("the intros follow the route list", "    return _MEASURED_ROUTES.get(level, set()) if is_measured_level(level) else set()",
     "    return _MEASURED_ROUTES.get(level, set())"),
    ("the measured distance is not the limit",
     '        elif math.dist(a["position"], x["position"]) > move_limit(model, x) + 1e-4:',
     '        elif math.dist(a["position"], x["position"]) > MAX_ACTOR_MOVE + 1e-4:'),
    ("script-placed actors get the full distance", 'actor.get("max_move", MAX_ACTOR_MOVE))', "MAX_ACTOR_MOVE)"),
    ("unmeasured actors stay editable", '            if a["status"] == "experimental":', "            if False:"),
    ("routes stay editable in the model", '            elif g["status"] != "locked":', "            elif False:"),
    ("level exits movable everywhere", '    return "locked", EXIT_NOTE', "    return status, EXIT_NOTE"),
    ("unknown letters accepted", 'and all(isinstance(v, str) and set(v) <= set(MEASURED) | {"-"} for v in e.values())}',
     "and all(isinstance(v, str) for v in e.values())}"),
]


def mutations() -> int:
    src = (TOOLS / "r3hd_level_editor_core.py").read_bytes().decode("utf-8")
    R = []
    for name, old, new in MUTATIONS:
        if src.count(old) != 1:
            R.append((f"{name}: found once ({src.count(old)})", False))
            continue
        with tempfile.TemporaryDirectory(prefix="g6p256-mut-") as td:
            (Path(td) / "r3hd_level_editor_core.py").write_bytes(src.replace(old, new).encode("utf-8"))
            r = subprocess.run([sys.executable, str(Path(__file__)), "--selftest"], capture_output=True, text=True,
                               env=dict(os.environ, G6P256_MUTANT_DIR=td), timeout=120)
            R.append((f"{name}: caught", r.returncode != 0 and "G6P256_EDITOR_SELFTEST FAIL" in r.stdout))
    return report(R, "G6P256_EDITOR_MUTATIONS")


def check(only) -> int:
    game = Path(core.mod_paths()["game"])
    measured = core.measured()
    levels = [lv for lv in core.remix_level_names() if lv not in INTROS and (not only or lv in only)]
    R = [("K1 every level of the evidence file is one the catalog pins and shows",
          set(measured) <= {lv for lv, e in core.view_catalog().items() if e["class"] == "view"}),
         ("K2 there is something to check", bool(levels))]
    total = walked = 0
    for lv in [x for x in INTROS if not only or x in only]:
        m, plain = core.RemixModel(game, lv), core.ViewModel(game, lv)
        lost = [i for i, a in m.actors.items() if plain.actors[i]["compiler_status"] != "locked"
                and a["status"] in ("locked", "script_overridden") and (lv, a["name"], a["instance"]) not in core.RUNTIME_ACTORS]
        R.append((f"{lv}: the measurement takes no actor away from an intro ({len(lost)} lost)", not lost))
    for lv in levels:
        lvl, ptr, _ = rm.script_level_files(game, lv)
        before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (lvl, ptr)]
        m = core.RemixModel(game, lv)
        names = {k for k, _ in m.actors}
        wrong = [k for k in measured[lv] if k not in {core.model_ref(n) for n in names}
                 or len(measured[lv][k]) > sum(1 for a in m.actors.values() if core.model_ref(a["key"]) == k)]
        movable = [a for a in m.actors.values() if a["status"] == "placement"]
        others = [a for a in m.actors.values() if a["status"] not in ("placement", "locked", "script_overridden")]
        total += len(movable)

        def move(a, by):
            p = core.new_remix(lv)
            p["actors"] = [{"model": a["key"], "instance": a["instance"], "matrix_sha256": a["matrix_sha256"],
                            "position": [a["position"][0] + by, *a["position"][1:]]}]
            return core.validate_remix(p, game, model=m)
        good = True
        if movable:
            v = move(movable[0], 5.0)
            data, spots = lvl.read_bytes(), v.get("range_list", [])
            good = v["ok"] and spots and all(Path(f).name == lvl.name and len(bytes.fromhex(d)) == 12
                                             and 0 <= o <= len(data) - 12 for f, o, d, _ in spots)
            good = good and not move(movable[-1], 5.1)["ok"]
        routes = [(g, nd) for g in m.graphs.values() if g["status"] != "locked" for nd in g["nodes"] if nd and not nd["why"]]
        walked += len({id(g) for g, _ in routes})

        def shift(g, nd, by):
            p = core.new_remix(lv)
            p["waypoints"] = [{"model": g["key"], "instance": g["instance"], "variable": g["variable"], "node": nd["node"],
                               "waypoint_sha256": nd["waypoint_sha256"],
                               "position": [nd["position"][0] + by, *nd["position"][1:]]}]
            return core.validate_remix(p, game, model=m)["ok"]
        good = good and (not routes or (shift(*routes[0], 2.0) and not shift(*routes[0], 2.1)))
        good = good and {(core.model_ref(g["key"]), g["instance"], g["variable"]) for g, _ in routes} == core.measured_routes(lv)
        still = [a for a in m.actors.values() if a["status"] == "script_overridden"]
        good = good and (not still or not move(still[0], 1.0)["ok"])
        R.append((f"{lv}: {len(movable)} movable of {len(m.actors)} actors; {len(routes)} route points; the longest measured "
                  "moves compile, longer ones and an actor the game places itself do not; files unchanged",
                  bool(good) and not wrong and not others and all(g["status"] in ("locked", "supported") for g in m.graphs.values())
                  and before == [hashlib.sha256(p.read_bytes()).hexdigest() for p in (lvl, ptr)]))
    print(f"levels {len(levels)}, movable actors {total}, routes {walked}")
    return report(R, "G6P256_EDITOR_CHECK")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]:
        sys.exit(selftest())
    if a == ["--mutations"]:
        sys.exit(mutations())
    if a[:1] == ["check"]:
        sys.exit(check(a[1:]))
    print(__doc__)
    sys.exit(2)
