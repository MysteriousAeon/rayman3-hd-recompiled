#!/usr/bin/env python3
"""G6-P282 (D-511): kept mod lists: which mods are on and in what order, in four places. Made-up mods in a made-up home; the
launcher runs on a private desktop."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_mods as mods  # noqa: E402

fails, count = [], 0


def check(ok, what):
    global count
    count += 1
    if not ok:
        fails.append(what)


def refused(f, *a):
    try:
        f(*a)
    except mods.Refusal as e:
        return e.code
    return ""


def make(root, ids):
    (root / "installed").mkdir(parents=True, exist_ok=True)
    for i in ids:
        (root / "installed" / i).mkdir(exist_ok=True)
        (root / "installed" / i / "mod.json").write_text(json.dumps({"name": f"The {i}"}), "utf-8")
    state(root, [(i, False) for i in ids])


def state(root, rows):
    (root / "state.json").write_text(json.dumps({"schema": mods.STATE_SCHEMA, "mods": [{"id": i, "enabled": on, "extra": i} for i, on in rows]}), "utf-8")


def now(root):
    return [(e["id"], e["enabled"]) for e in json.loads((root / "state.json").read_text("utf-8"))["mods"]]


with tempfile.TemporaryDirectory() as td:
    root = Path(td) / "mods"
    paths = {"mods": root}
    make(root, ["one", "two", "three"])
    A, B = [("two", True), ("one", True), ("three", False)], [("one", False), ("two", False), ("three", True)]
    check(mods.cmd_sets(paths) == {"sets": []}, "no list yet")
    check(refused(mods.cmd_sets, paths, "use", "1") == "NO_SET" and refused(mods.cmd_sets, paths, "use", "5") == "USAGE"
          and refused(mods.cmd_sets, paths, "save") == "USAGE", "a list that is not there, a wrong number")
    state(root, A); mods.cmd_sets(paths, "save", "1")
    state(root, B); r = mods.cmd_sets(paths, "save", "2")
    check([(s["on"], s["current"]) for s in r["sets"]] == [(["The two", "The one"], False), (["The three"], True)], "names of the mods that are on")
    mods.cmd_sets(paths, "use", "1")
    check(now(root) == A, "order and state come back")
    check(json.loads((root / "state.json").read_text("utf-8"))["mods"][0]["extra"] == "two", "what else is known of a mod stays with it")
    make(root, ["one", "three", "four"])
    r = mods.cmd_sets(paths, "use", "1")
    check(now(root) == [("one", True), ("three", False), ("four", False)], "a removed mod is left out, a new one is off at the end")
    check(r["sets"][0]["missing"] == ["two"], "the removed one is named")
    check(len(mods.cmd_sets(paths, "clear", "1")["sets"]) == 1, "a list can be forgotten")
    before = (root / "state.json").read_bytes()
    (root / "sets.json").write_text("{broken", "utf-8")
    check(refused(mods.cmd_sets, paths, "use", "2") == "STATE_DAMAGED" and (root / "state.json").read_bytes() == before, "a damaged file changes nothing")
    mods.cmd_sets(paths, "save", "3")
    check((root / "sets.json.damaged").exists() and [s["number"] for s in mods.cmd_sets(paths)["sets"]] == ["3"], "keeping a list again works")
    # what the game's own page reads after it has saved: the whole list in its new order, and the kept lists
    page = Path(td) / "page" / "mods"
    make(page, ["one", "two"])
    mods.cmd_sets({"mods": page}, "save", "4")
    rows = subprocess.run([sys.executable, "-B", str(ROOT / "tools/r3hd_mods.py"), "arrange", "two=on", "one=off", "--rows", "--home", str(page.parent)],
                          capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    check([r.split("\t")[1:3] for r in rows if r.startswith("MOD\t")] == [["two", "1"], ["one", "0"]], "saving the order answers with the list")
    check([r.split("\t")[1:2] + r.split("\t")[3:] for r in rows if r.startswith("KEPT\t")] == [["4", "one=off", "two=off"]], "and with the kept lists")
    if os.name == "nt":
        import m43_regression as m
        t = Path(td)
        (t / "releases.json").write_text("[]")
        home = m.m30.make_home(t, "home")
        own = Path(mods.resolve_paths(type("A", (), dict(home=str(home), mods_root=None, cache=None, game_dir=None))())["mods"])
        make(own, ["one", "two"])
        state(own, [("two", True), ("one", False)])
        code, _, d, log, out = m.observed_run(m.LAUNCHER, home, t, "lists", [["page mods", "mod keep 1", "mod select two", "mod toggle", "mod down", "dump a"],
                                                                             ["mod use 1", "dump b", "shot b"]])
        check(code == 0 and now(own) == [("two", True), ("one", False)] and "List 1 is in use." in json.dumps(d), "the launcher keeps and uses a list " + json.dumps(d)[-400:])
        if len(sys.argv) > 1:
            from PIL import Image
            Image.open(out / "b.bmp").save(sys.argv[1])
    words = json.loads((ROOT / "config/settings/ui_strings.json").read_text("utf-8"))
    check((words.get("strings", words))["My &lists..."]["tr"] == "&Listelerim...", "in Turkish")
print(f"G6P282_MOD_LISTS_REGRESSION {'PASS' if not fails else 'FAIL'} {count - len(fails)}/{count}", *fails, sep="\n  ")
sys.exit(bool(fails))
