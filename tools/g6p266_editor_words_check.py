#!/usr/bin/env python3
"""G6-P266 (D-493): the level editor in Turkish, with the person's own extracted game files, which are only read. No window is shown.

    python tools/r3hd_isolated_run.py --log LOG --report REPORT.json -- python -B tools/g6p266_editor_words_check.py [--list]
        G6P266_EDITOR_WORDS PASS n/n        --list also prints every text that stayed English

The catalogue against the source (no entry for a text that no longer exists, every name and number taken over); the work of
g6p259_editor_gui_check.py done in Turkish; everything selected once in levels of each kind; the reports; the 3D window's texts; the
width that the controls need against the window's.
"""
import ast
import json
import re
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import g6p259_editor_gui_check as gui  # noqa: E402
import r3hd_level_editor as ed  # noqa: E402
import r3hd_scene_view as sv  # noqa: E402
import r3hd_tool_words as words  # noqa: E402

core, TOOLS = ed.core, Path(__file__).resolve().parent
R = []


def flat(n):
    """The fixed parts of a text in the source, {} for the rest."""
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return n.value
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
    return None


def catalogue():
    rows = json.loads((words.ROOT / "config/settings/level_editor_tr.json").read_text(encoding="utf-8"))["strings"]
    def there(part):   # the source puts some texts together: two or three words in a row must stand in it
        ws_ = part.split()
        return any(" ".join(ws_[i:i + n]) in source for n in (3, 2) for i in range(max(1, len(ws_) - n + 1)))
    source = "\n".join(t for f in ("r3hd_level_editor.py", "r3hd_scene_view.py", "r3hd_level_editor_core.py", "r3hd_mods.py")
                       for t in map(flat, ast.walk(ast.parse((TOOLS / f).read_text(encoding="utf-8")))) if t) + "\n" + ed.SCOPE_TEXT
    source = re.sub(r"\s+", " ", source)
    gone = [k for k in rows if not all(there(q) for s in words.SENTENCE.split(k) for q in s.split("{}") if re.search("[A-Za-z]{3}", q))]
    R.append(("every entry belongs to a text of the source", not gone, gone))
    wrong = [k for k, v in rows.items() if sorted(set(re.findall(r"\{(\d)\}", v))) != [str(i) for i in range(k.count("{}"))]]
    R.append(("every entry takes over all names and numbers", not wrong, wrong))
    w = words.Words("tr", "level_editor")
    other = [k for k, v in rows.items() if "{}" in k and w.line(k.replace("{}", "7"), False) != v.format(*["7"] * k.count("{}"))]
    R.append(("no entry is hidden behind another one", not other, other))


def everything(a, level):
    """One of each kind of thing selected, snapped and moved; the reports made."""
    a.set_mode("remix", level)
    m, seen = a.rmodel, set()
    for ident, x in list(m.actors.items()):
        if (x["status"], x["why"][:30]) not in seen:
            seen.add((x["status"], x["why"][:30]))
            a.sel = ("actor", ident)
            a.refresh()
            a.snap_preview()
            if x["status"] not in ed.REFUSED:
                a.set_remix_position(("actor", ident), [v + 40 for v in x["position"]])
                a.set_remix_position(("actor", ident), [v + 1 for v in x["position"]])
    for ident, g in m.graphs.items():
        if (g["status"], g["why"][:30]) not in seen:
            seen.add((g["status"], g["why"][:30]))
            a.sel = ("rgraph", ident)
            a.refresh()
            n = next((n for n in g["nodes"] if n), None)
            if n:
                a.sel = ("rwp", ident + (n["node"],))
                a.refresh()
                a.snap_preview()
    a.validate_now()
    a.redraw()


def patch(a):
    a.set_mode("patch")
    for sel in (("vtx", sorted(a.model.regions[a.project["region"]]["vertices"])[0]), ("vtx", 0), ("wp", 1), ("info", "x"), None):
        a.sel = sel
        a.refresh()
    a.validate_now()
    for ps in core.PRESETS + [core.PATCH_PRESET]:
        a.cmd_preset(ps["id"], confirm=False)
        a.validate_now()


def panes(a):
    """What the right side and the bar above the map need."""
    a.root.update_idletasks()
    return a.side_view.master.winfo_reqwidth(), max(w.winfo_reqwidth() for w in a.root.winfo_children() if w.winfo_class() not in ("Menu", "Toplevel")), a.canvas.master.winfo_children()[0].winfo_reqwidth()


def v_turns(app):
    return core.remix_turns(app.remix)


def three(game):
    """The 3D window's words, with a stand-in for the graphics card."""
    import g6p69_view_switch_check as fake
    w = words.use("level_editor", "tr")
    root = tk.Tk()
    root.withdraw()
    app, v = sv.open_editor(root, game, level="intro_20", show=False)
    v.ctx = fake.FakeCtx()
    v.sync()
    for level in ("intro_20", "intro_15"):
        app.set_mode("remix", level)
        m, seen = app.rmodel, set()
        for kind, things in (("actor", m.actors), ("rgraph", m.graphs)):
            for ident, x in things.items():
                if (kind, x["status"]) not in seen:
                    seen.add((kind, x["status"]))
                    n = next((n for n in x["nodes"] if n), None) if kind == "rgraph" else None
                    for s in [(kind, ident)] + ([("rwp", ident + (n["node"],))] if n else []):
                        app.sel = s
                        v.sync()
                        v.refresh_panel()
    k = next(k for k, (names, by) in m.relations().items() if names or by)   # G6-P293: the objects that belong together
    v.tool.set("objects")
    app.sel = ("actor", k)
    v.sync()
    arrows = [x for x in v.r.overlays["lines"] if x[2] == sv.RELATION_RGB] if v.r else None
    said = v.item_info(app.sel)[2]
    R.append(("3D window: an arrow for each object that belongs to the selected one, and their names",
              said and arrows is not None and len(arrows) == sum(map(len, m.relations()[k])), (said, arrows)))
    t = next(k for k in sorted(m.actors) if not m.turn_problem(k))           # G6-P302: turned with the panel's buttons
    app.sel, app.group = ("actor", t), []
    v.sync()
    v.turn_btns[0].invoke()
    v.turn_btns[0].invoke()
    v.turn_btns[1].invoke()
    turned, text, free = v_turns(app), v.detail_lbl.cget("text"), str(v.revert_btn["state"])
    v.revert()
    R.append(("3D window: an object turned by 15 degrees, said in the panel and taken back",
              turned == {("actor", t): 15.0} and "15 derece" in text and free == "normal" and not v_turns(app), (turned, text, free)))
    app.set_mode("patch")
    for s in (("vtx", sorted(app.model.regions[app.project["region"]]["vertices"])[0]), None):
        app.sel = s
        v.sync()
        v.refresh_panel()
    for tool in ("objects", "paths", "terrain"):
        v.tool.set(tool)
        v.tool_changed()
    top = v.top
    top.update_idletasks()
    bar = top.winfo_children()[0].winfo_reqwidth()
    title = top.title()
    words.use("level_editor", "en")
    left = sorted(x for x in w.missed if re.search(r"[a-z]{3,} [a-z]{2,}", x) and not x.startswith("G6-P"))
    R.append(("3D window: title in Turkish, nothing left in English", "Deneysel" in title and not left, (title, left)))
    R.append((f"3D window: the bar needs {bar} of 1440", bar <= 1440, bar))
    root.destroy()


def main() -> int:
    if sys.platform == "win32":
        import r3hd_isolated_run
        r3hd_isolated_run.require_isolated_desktop("the level editor's language test")
    catalogue()
    game, asked, need = Path(core.mod_paths()["game"]), [], {}
    messagebox.showinfo = lambda title, message, **k: asked.append((words.show(title), words.show(message)))
    messagebox.askyesno = lambda title, message, **k: asked.append((words.show(title), words.show(message))) or True
    for language in ("en", "tr"):
        w = words.use("level_editor", language)
        root = tk.Tk()
        root.withdraw()
        a = ed.EditorApp(root, game)
        need[language] = panes(a)
        if language == "tr":
            R.append(("title and menu are Turkish", "Düzenleyicisi" in root.title(), root.title()))
            with tempfile.TemporaryDirectory(prefix="g6p266-") as td:
                got = []
                gui.patch_mode(a, got)
                gui.copies(a, "intro_10", Path(td), got)
                gui.several(a, "intro_10", Path(td), got)
                gui.together(a, "intro_10", Path(td), got)
                others = [lv for lv in core.remix_level_names() if lv not in core.REMIX_LEVELS]
                gui.remix_level(a, others[0], Path(td), got)
                R.append(("the editor works in Turkish as in English", all(v for _, v in got), [k for k, v in got if not v]))
                for lv in ("intro_10", "intro_15", "intro_20", others[1], others[-1]):
                    everything(a, lv)
                    a.rmodels.clear()
                patch(a)
                a.cmd_scope()
                a.cmd_preset_help()
                a.dirty = True
                a._confirm_discard()
                a.cmd_restore()
            for label in (words.show(c[2]) for c in ed.CHOICES[:5]):
                a.dirty = False
                a.cmd_choice(label)
                R.append((f"chosen by its Turkish name: {label}", a.choice_var.get() == label, a.choice_var.get()))
            a.find_var.set("KAPI")
            a.cmd_choice(words.show(ed.CHOICES[4][2]))
        root.destroy()
        if language == "tr":
            left = sorted(x for x in w.missed if re.search(r"[a-z]{3,} [a-z]{2,}", x) and not x.startswith("G6-P"))   # run records keep their wording
            R.append(("nothing the map window said is left in English", not left, left))
            if "--list" in sys.argv:
                print("\n".join("LEFT " + x for x in sorted(w.missed)))
    R.append((f"the controls fit: right side, window and the bar above the map need {need['tr']} in Turkish, {need['en']} in English", need["tr"][0] <= need["en"][0] and need["tr"][1] <= need["en"][1] and need["tr"][2] <= 900, need))
    words.use("level_editor", "en")
    w = words.Words("tr", "level_editor")
    same = ("Lum", "Globox", "Knaaren")
    plain = [k for k, en in sorted(core.KIND_NAMES.items()) if not (w(f" A {core.kind_label(k)} #3 [VERIFIED]") == f" A {w(en)} ({k}) #3 [DOĞRULANDI]" and (w(en) != en or en in same))]
    R.append(("the kinds of objects have Turkish names in the list", not plain, plain))
    three(game)
    ok = sum(1 for r in R if r[1])
    for k, v, d in R:
        print("PASS" if v else "FAIL", k, "" if v else f":: {str(d)[:6000]}")
    print(f"G6P266_EDITOR_WORDS {'PASS' if ok == len(R) else 'FAIL'} {ok}/{len(R)}")
    return 0 if ok == len(R) else 1


if __name__ == "__main__":
    sys.exit(main())
