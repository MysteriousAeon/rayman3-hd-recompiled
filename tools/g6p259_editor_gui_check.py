#!/usr/bin/env python3
"""G6-P259: the level editor's own window (never shown) in every level it offers, with undo and redo.

    python tools/g6p259_editor_gui_check.py [LEVEL ...]      G6P259_EDITOR_GUI PASS n/n
    python tools/g6p259_editor_gui_check.py --part 1/3       a third of the levels, for runs side by side

The person's extracted game files, read only (hashed before and after). A withdrawn Tk root: no window, no dialog, no input.
For each level: it opens; a move of an actor and of a route point is made, taken back and made again; a click without a drag is
no step; the project saves and reopens; the mod exports, reopens, is accepted by the mod manager and enters its plan. Everything
is written to a temporary folder. What the game does with a move is not looked at here (g6p256_actor_sweep.py does).
"""
import hashlib
import json
import sys
import tempfile
import tkinter as tk
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_level_editor as ed  # noqa: E402
import r3hd_level_editor_core as core  # noqa: E402
import r3hd_mods as rm  # noqa: E402

FREE = ("locked", "script_overridden")


def moved(p, by):
    return [p[0] + by, p[1], p[2]]


def remix_level(a, lv, tmp, R):
    a.set_mode("remix", lv)
    m = a.rmodel
    actor = next((k for k, v in sorted(m.actors.items()) if v["status"] not in FREE), None)
    route = next(((k, n) for k, g in sorted(m.graphs.items()) if g["status"] != "locked" for n in g["nodes"] if n and not n["why"]), None)
    states = [json.loads(json.dumps(a.remix))]
    if actor:
        a.set_remix_position(("actor", actor), moved(m.actors[actor]["position"], 4.0))
        states.append(json.loads(json.dumps(a.remix)))
    if route:
        a.set_remix_position(("rwp", route[0] + (route[1]["node"],)), moved(route[1]["position"], 1.5))
        states.append(json.loads(json.dumps(a.remix)))
    steps, good = len(states) - 1, len({json.dumps(s) for s in states}) == len(states)
    for s in reversed(states[:-1]):
        a.cmd_undo()
        good &= a.remix == s
    a.cmd_undo()                                             # nothing left: no change, no error
    good &= a.remix == states[0] and len(a.redo) == steps
    for s in states[1:]:
        a.cmd_redo()
        good &= a.remix == s
    if actor:                                                # press and release without a move, then a real drag
        a.fit("supported")
        x, y = a.proj(tuple(a.remix_position(("actor", actor))))[:2]
        a.pick = lambda *_: ("actor", actor)
        n = len(a.undo)
        a.on_press(types.SimpleNamespace(x=x, y=y))
        a.on_release(None)
        good &= len(a.undo) == n
        a.on_press(types.SimpleNamespace(x=x, y=y))
        for d in (-1, -2, -3):
            a.on_motion(types.SimpleNamespace(x=x + d * a.scale * 0.1, y=y))
        a.on_release(None)
        good &= len(a.undo) == n + 1 and a.remix != states[-1]
        a.cmd_undo()
        good &= a.remix == states[-1]
        del a.pick
    R.append((f"{lv}: opens; {steps} edits are taken back and made again; a click is no step, a drag is one", good))
    if not steps:
        return
    want = json.loads(json.dumps(a.remix))
    a.save_project(tmp / f"{lv}.json")
    ok = a.open_project(tmp / f"{lv}.json") and a.remix == want and not a.undo
    e = a.export_mod(tmp / lv)
    if not e["ok"]:
        return R.append((f"{lv}: the export is refused: {e['code']} {e['detail']}", False))
    ok = ok and a.open_project(tmp / lv / "mod.json") and a.remix == want
    paths = {"home": core.mod_paths()["home"], "game": Path(a.game_dir), "mods": tmp / "mods", "cache": tmp / "cache"}
    r = a.import_mod(tmp / lv, paths)
    plan = rm.resolve_all(paths)
    ok = ok and r["ok"] and r["result"]["id"] in plan["active"]
    rm.cmd_set(paths, r["result"]["id"], False)
    R.append((f"{lv}: the project and the mod reopen unchanged; the mod manager takes the mod ({e.get('ranges')} ranges)", bool(ok)))


def turns(a, lv, tmp, R):
    """G6-P302 (D-529): objects and a copy turned in the window, taken back, saved, exported and opened again."""
    a.set_mode("remix", lv)
    m, t = a.rmodel, {}
    for k, v in sorted(m.actors.items()):
        if not m.turn_problem(k):
            t.setdefault(v["name"], ("actor", k))
    if not t:
        return R.append((f"{lv}: no object that can be turned", True))
    a.group = list(t.values())
    a.sel = a.group[-1]
    start = json.loads(json.dumps(a.remix))
    good = a.turn_targets(15) and a.turn_targets(15) and set(core.remix_turns(a.remix).values()) == {30.0}
    a.group = []
    a.turn_var.set("-90")
    a.apply_turn_entry()
    good &= core.remix_turns(a.remix)[a.sel] == -90 and a.turn_row.winfo_manager() == "grid"
    if not m.copy_problem(a.sel[1]):                         # a copy looks as its original does now, then its own way
        a.copy_selected()
        a.turn_targets(-120)
        good &= a.remix["copies"][-1]["degrees"] == 150
        a.cmd_undo()
        a.cmd_undo()
    a.revert_selected()
    good &= a.sel not in core.remix_turns(a.remix) and len(core.remix_turns(a.remix)) == len(t) - 1
    a.cmd_undo()
    now = json.loads(json.dumps(a.remix))
    a.save_project(tmp / f"turns_{lv}.json")
    good &= a.open_project(tmp / f"turns_{lv}.json") and a.remix == now
    e = a.export_mod(tmp / f"turns_{lv}")
    good &= e["ok"] and a.open_project(tmp / f"turns_{lv}" / "mod.json") and a.remix["turns"] == now["turns"]
    a.set_mode("remix", lv, start)
    R.append((f"{lv}: {len(t)} kinds turned, taken back, saved, exported and opened again", bool(good)))


def copies(a, lv, tmp, R):
    """G6-P301 (D-528): copies of one object of each kind that can be copied, made, moved, taken back, saved and exported."""
    a.set_mode("remix", lv)
    m, kinds = a.rmodel, {}
    for k, v in sorted(m.actors.items()):
        if not m.copy_problem(k):
            kinds.setdefault(v["name"], k)
    a.group = [("actor", k) for k in kinds.values()]
    a.sel = a.group[-1]
    before, listed = json.loads(json.dumps(a.remix)), len(a.finder_items)
    good = a.copy_selected() and len(a.remix["copies"]) == len(kinds) and len(a.targets()) == len(kinds)
    good &= len(a.finder_items) == listed + len(kinds)
    one = json.loads(json.dumps(a.remix))
    a.move_targets([3.0, 1.0, 0.0])
    two = json.loads(json.dumps(a.remix))
    a.group = []
    a.copy_selected()                                        # a copy of a copy is a copy of the original
    three = json.loads(json.dumps(a.remix))
    good &= one != two != three and three["copies"][-1]["instance"] == three["copies"][len(kinds) - 1]["instance"]
    a.revert_selected()                                      # that one goes away again
    good &= a.remix == two and not a.targets()
    for s in (three, two, one, before):
        a.cmd_undo()
        good &= a.remix == s and sum("copy_of" in x for x in m.actors.values()) == len(s.get("copies", []))
    good &= len(a.finder_items) == listed
    for _ in range(4):
        a.cmd_redo()
    a.set_mode("remix", lv, two)
    a.save_project(tmp / f"copies_{lv}.json")
    good &= a.open_project(tmp / f"copies_{lv}.json") and a.remix == two
    e = a.export_mod(tmp / f"copies_{lv}")
    if not e["ok"]:
        return R.append((f"{lv}: a mod with copies is refused: {e['code']} {e['detail']}", False))
    good &= a.open_project(tmp / f"copies_{lv}" / "mod.json") and a.remix["copies"] == two["copies"]
    home = tmp / f"home_{lv}"                                # a home each: an open plan with copies keeps the next one off (D-243)
    home.mkdir()
    paths = {"home": home, "game": Path(a.game_dir), "mods": home / "mods", "cache": home / "cache"}
    r = a.import_mod(tmp / f"copies_{lv}", paths)
    plan = rm.resolve_all(paths, write_plan=paths["cache"])
    text = Path(plan["plan"]).read_text(encoding="utf-8")
    good &= r["ok"] and r["result"]["id"] in plan["active"] and f"level-copies 0 1 2 {len(kinds)}\n" in text
    turns(a, lv, tmp, R)
    R.append((f"{lv}: {len(kinds)} kinds copied, moved, taken back, saved, exported and in the plan", bool(good)))


def patch_mode(a, R):
    a.set_mode("patch")
    p0 = json.loads(json.dumps(a.project))
    v = sorted(a.model.regions[a.project["region"]]["vertices"])[0]
    low = a.editable_range(v)[0]
    for part in (0.25, 0.5, 1.0):                            # a slider: one step
        a.set_vertex_dz(v, low * part)
    one = len(a.undo) == 1
    p1 = json.loads(json.dumps(a.project))
    a.set_waypoint_offset(1, (1.0, 0.0, 0.0))
    a.set_waypoint_offset(1, (1.0, 0.0, 0.0))                # the same again: no step
    a.set_graph(1 - p0["fairylight"]["follow_graph_of"])
    a.set_meta("name", "Another name")
    last, n = json.loads(json.dumps(a.project)), len(a.undo)
    for _ in range(n):
        a.cmd_undo()
    back = a.project == p0 and a.meta_vars["name"].get() == p0["meta"]["name"] and a.graph_var.get() == p0["fairylight"]["follow_graph_of"]
    a.cmd_redo()
    first = a.project == p1
    for _ in range(n):
        a.cmd_redo()
    R.append(("intro_20 terrain mode: slider, waypoint, FairyLight and name go back and forward; one slider pull is one step",
              one and n == 4 and back and first and a.project == last))
    a.cmd_undo()
    a.set_graph(0 if a.project["fairylight"]["follow_graph_of"] else 1)
    R.append(("a new edit ends what could be made again", a.redo == []))
    a.set_mode("remix", "intro_10")
    R.append(("another level starts without steps", a.undo == [] == a.redo))


def related(a, R):
    """G6-P293: the scripts that name other objects; knaar_10's switches and their eggs were seen in the running game (G6-P148)."""
    a.set_mode("remix", "knaar_10")
    m = a.rmodel
    rel = m.relations()
    pairs = sorted((m.actors[k]["name"], m.actors[o]["name"]) for k, (names, _) in rel.items() for o in names)
    eggs = [p for p in pairs if p[1] == "NIK_SpoRamassable" and "Switch" in p[0]]
    both = all(k in rel[o][1] for k, (names, _) in rel.items() for o in names) and all(k != o for k, (names, _) in rel.items() for o in names)
    R.append((f"knaar_10: {len(pairs)} relations; each of the two switches names its egg", len(eggs) == 2 and both))
    k = next(k for k in sorted(rel) if rel[k][0] and rel[k][1] and any(m.actors[o]["status"] not in FREE for o in m.related(k)) and m.actors[k]["status"] not in FREE)
    a.group = []
    a.select(("actor", k))
    said, lines = a.rel_lbl.cget("text"), len([i for i in a.canvas.find_withtag("relation") if a.canvas.type(i) == "line"])
    a.select_related()
    group = {t[1] for t in a.group}
    a.rel_cb.current(0)
    a.go_related()
    R.append(("one object: both directions in words, an arrow for each, they join the selection, the first can be gone to",
              len(said.splitlines()) == 2 and lines == len(m.related(k)) and group == {k} | {o for o in m.related(k) if m.actors[o]["status"] not in FREE}
              and a.sel == ("actor", m.related(k)[0])))


def ev(x, y, shift=False):
    return types.SimpleNamespace(x=x, y=y, state=int(shift))


def several(a, lv, tmp, R):
    """Several things at once, arrow keys, the reach circle, the list of changes, one step into the game, the draft."""
    a.set_mode("remix", lv)
    m = a.rmodel
    free = [("actor", k) for k, v in sorted(m.actors.items()) if v["status"] not in FREE]
    at = {k: m.actors[k[1]]["position"] for k in free}
    a.fit("supported")
    a.redraw()
    n = a.select_box(-1, -1, a.canvas_w + 1, a.canvas_h + 1)
    inside = [t for t in a.group if t[0] == "actor"]
    R.append((f"{lv}: a box around the map selects {n} things, only movable ones",
              n > 2 and set(inside) <= set(free) and all(a.remix_item(t)[1] not in ed.REFUSED for t in a.group)))
    a.clear_selection()
    one, two = free[0], free[1]
    a.toggle_group(one), a.toggle_group(two), a.toggle_group(two), a.toggle_group(two)
    good = a.group == [one, two]
    locked = next((("actor", k) for k, v in m.actors.items() if v["status"] in FREE), None)
    good &= not locked or not a.toggle_group(locked) and a.group == [one, two]
    a.pick = lambda *_: two
    a.on_press(ev(100, 100))
    for d in (5, 10):
        a.on_motion(ev(100 + d, 100))
    a.on_release(None)
    del a.pick
    now = a.remix_edits()
    d1, d2 = ([q - o for q, o in zip(now[k], at[k])] for k in (one, two))
    good &= set(now) == {one, two} and d1[0] > 0 and all(abs(x - y) < 1e-3 for x, y in zip(d1, d2)) and len(a.undo) == 1
    R.append((f"{lv}: two actors dragged together keep their distance; one step", good))
    limit = min(a.remix_item(k)[3] for k in (one, two))
    a.move_targets([1000.0, 0.0, 0.0])
    far = [__import__("math").dist(a.remix_edits()[k], at[k]) for k in (one, two)]
    R.append((f"{lv}: a move that is too long ends where the first one reaches its limit ({limit:g})",
              max(far) <= limit and max(far) > limit - 0.01 and not core.check_remix_level(a.remix, m)))
    before = a.remix_edits()[two]
    a.on_arrow(0, -1)
    a.on_arrow(2, 1)
    after = a.remix_edits()[two]
    a.redraw()
    a.changed_only.set(True)
    a.fill_finder()
    R.append((f"{lv}: arrow keys move by a step in the view; the reach circle is drawn; the list shows the two changes only",
              abs(before[0] - after[0] - 0.5) < 1e-3 and abs(after[2] - before[2] - 0.5) < 1e-3 and len(a.canvas.find_withtag("reach")) == 1
              and {i for _, i in a.finder_items} == {one, two}))
    a.changed_only.set(False)
    want = json.loads(json.dumps(a.remix))
    a.draft = tmp / f"{lv}-draft.json"
    a.keep_draft()
    kept = a.draft.is_file()
    a.set_mode("remix", lv)
    back = a.take_draft() and a.remix == want and a.dirty and a.path is None
    a.save_project(tmp / f"{lv}-saved.json")
    R.append((f"{lv}: unsaved work comes back from the draft; saving removes the draft", kept and back and not a.draft.exists()))
    a.draft = None
    paths = {"home": core.mod_paths()["home"], "game": Path(a.game_dir), "mods": tmp / "usemods", "cache": tmp / "usecache"}
    r1 = a.use_in_game(paths)
    a.sel, a.group = two, []
    a.move_targets([-0.25, 0.0, 0.0])
    r2 = a.use_in_game(paths)
    a.used.clear()
    a.move_targets([-0.25, 0.0, 0.0])
    r3 = a.use_in_game(paths)                                # not put there by this window: a person decides, no dialog when hidden
    ok = r1["ok"] and r2["ok"] and bool(r2["result"].get("replaced")) and r3.get("code") == "EXISTS"
    R.append((f"{lv}: one press puts the level into the game, the next one replaces it, another mod is not overwritten",
              ok and r1["result"]["id"] in rm.resolve_all(paths)["active"]))
    a.sel, a.group = two, [one, two]
    a.revert_selected()
    R.append((f"{lv}: revert takes the whole selection back", a.remix_edits() == {}))
    e = tk.Entry(a.root)
    R.append(("Delete and f in a text field stay there", ed.typing(types.SimpleNamespace(widget=e, keysym="Delete"))
              and not ed.typing(types.SimpleNamespace(widget=a.canvas, keysym="Delete"))
              and not ed.typing(types.SimpleNamespace(widget=e, keysym="z"))))


def together(a, lv, tmp, R):
    """G6-P278: turn, spread, one height, the ground, everything of a kind, a whole route, groups kept in the project."""
    a.set_mode("remix", lv)
    m = a.rmodel
    by = {}
    for k, v in sorted(m.actors.items()):
        if v["status"] not in FREE:
            by.setdefault(k[0], []).append(("actor", k))
    route = next((k for k, g in sorted(m.graphs.items()) if g["status"] != "locked" and sum(1 for n in g["nodes"] if n and not n["why"]) > 1), None)
    kind = next((v for v in by.values() if len(v) > 1), None)
    if not kind:
        return R.append((f"{lv}: no two things of one kind", True))
    empty, limit = json.dumps(a.remix), core.move_limit(m, m.actors[kind[0][1]])
    a.sel, a.group = kind[0], []
    a.select_kind()
    R.append((f"{lv}: everything of a kind is selected ({len(a.group)})", sorted(a.group) == sorted(kind)))
    pair = kind[:2]
    a.group, a.sel = list(pair), pair[-1]
    p0 = [a.remix_position(k) for k in pair]
    gap, high = core.math.dist(*p0), [p[2] for p in p0]
    a.shape("turn", 1.0)
    p1 = [a.remix_position(k) for k in pair]
    R.append((f"{lv}: two things turn round their middle", p1 != p0 and abs(core.math.dist(*p1) - gap) < 1e-2 and [p[2] for p in p1] == high
              and all(core.math.dist(q, m.actors[k[1]]["position"]) <= limit + 1e-4 for q, k in zip(p1, pair))))
    a.shape("turn", 180.0)
    R.append((f"{lv}: a turn that is too far stops at the limit", all(core.math.dist(a.remix_position(k), m.actors[k[1]]["position"]) <= limit + 1e-4 for k in pair)))
    a.cmd_undo(), a.cmd_undo()
    R.append((f"{lv}: ...and Undo takes back one step each", json.dumps(a.remix) == empty))
    a.shape("spread", 1.01)
    now = [a.remix_position(k) for k in pair]
    R.append((f"{lv}: two things move apart, their heights stay", core.math.dist(*now) > gap and [p[2] for p in now] == high))
    a.cmd_undo()
    a.shape("height")
    now = [a.remix_position(k) for k in pair]
    R.append((f"{lv}: one height, or the far one stays", now[0][2] == now[1][2] or abs(high[0] - high[1]) > limit))
    a.shape("ground")
    a.keep_group("Two of them", pair)
    a.keep_group("Again", pair[:1])
    want = json.loads(json.dumps(a.remix))
    a.save_project(tmp / "groups.json")
    ok = a.open_project(tmp / "groups.json") and a.remix == want
    a.clear_selection()
    R.append((f"{lv}: groups are kept in the project and select their things", ok and a.use_group("Two of them") == 2 and sorted(a.targets()) == sorted(pair)))
    a.fill_groups()
    a.keep_group("Two of them", []), a.keep_group("Again", [])
    R.append((f"{lv}: without groups the project is as in earlier versions", "groups" not in a.remix and set(a.remix) == core.REMIX_KEYS))
    bad = dict(a.remix, groups=[{"name": "x", "items": [["m", -1]]}])
    try:
        core.check_remix(bad)
        R.append((f"{lv}: a broken group is refused", False))
    except core.EditorError:
        R.append((f"{lv}: a broken group is refused", True))
    if route:
        a.sel, a.group = ("rwp", core.same_kind(m, ("rwp", route + (0,)))[0][1]), []
        a.select_kind()
        n = len(a.group)
        a.move_targets([0.5, 0.0, 0.0])
        R.append((f"{lv}: a whole route moves as one ({n} points)", n > 1 and len(a.remix["waypoints"]) == n))


def main() -> int:
    game, R = Path(core.mod_paths()["game"]), []
    args, levels = sys.argv[1:], core.remix_level_names()
    if args[:1] == ["--part"]:
        k, n = map(int, args[1].split("/"))
        levels = levels[k - 1::n]
    elif args:
        levels = [lv for lv in levels if lv in args]
    files = [f for lv in levels for f in rm.script_level_files(game, lv)[:2]]
    before = [hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in files]
    root = tk.Tk()
    root.withdraw()
    try:
        a = ed.EditorApp(root, game)
        a.canvas_w, a.canvas_h = 1000, 760
        with tempfile.TemporaryDirectory(prefix="g6p259-") as td:
            patch_mode(a, R)
            related(a, R)
            several(a, "intro_10", Path(td), R)
            others = [lv for lv in core.remix_level_names() if lv not in core.REMIX_LEVELS]
            if others:
                several(a, others[0], Path(td), R)
            for lv in ["intro_10", *others[:3]]:
                together(a, lv, Path(td), R)
            for lv in ("intro_10", "wood_10", "sk8_10"):
                copies(a, lv, Path(td), R)
            for lv in levels:
                try:
                    remix_level(a, lv, Path(td), R)
                except Exception as x:   # noqa: BLE001  (a level that breaks the window is the finding)
                    R.append((f"{lv}: {type(x).__name__}: {x}", False))
                a.rmodels.clear()
        R.append(("the window was never shown", not root.winfo_viewable()))
    finally:
        root.destroy()
    R.append(("the game's files are unchanged", before == [hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in files]))
    for k, v in R:
        print("PASS" if v else "FAIL", k)
    ok = sum(1 for _, v in R if v)
    print(f"G6P259_EDITOR_GUI {'PASS' if ok == len(R) else 'FAIL'} {ok}/{len(R)}")
    return 0 if ok == len(R) else 1


if __name__ == "__main__":
    import r3hd_gui_test  # D-519: windows only on a private desktop
    r3hd_gui_test.private(__file__)
    sys.exit(main())
