#!/usr/bin/env python3
"""G6-P270 (D-497): save history and Earlier Saves, with made-up saves in a temporary folder. No person's save is read or written.

    python tools/g6p270_saves_regression.py               the core, and on Windows its agreement with play_savekeeper.ps1
    ... --window                                          also the window, in English and Turkish (needs a display; on Windows only through
                                                          tools/r3hd_isolated_run.py)
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import r3hd_saves as h  # noqa: E402

ACCOUNT, R = "E030000000000001", []


def check(name, ok, detail=""):
    R.append(bool(ok))
    if not ok:
        print("FAIL", name, detail)


def record(level, cages=3, score=1000, world=1, revisit=0, end=0):
    b = bytearray(510)
    b[:4] = b"AAAA"
    for at, v in ((4, 502), (8, cages), (12, score), (104, end), (108, world), (132, revisit)):
        struct.pack_into(">I", b, at, v)
    b[152:152 + len(level)] = level.encode()
    return bytes(b)


def write(user, slot, data):
    save = user / ACCOUNT / h.TITLE / "00000001" / slot / slot
    header = user / ACCOUNT / h.TITLE / "Headers" / "00000001" / f"{slot}.header"
    for p, d in ((save, data), (header, slot.encode().ljust(328, b"\0"))):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(d)
    return save


def everything(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def refused(call):
    try:
        call()
    except h.Refused as e:
        return str(e)
    return None


def session(home, stamp, profile=None):
    s = home / "sessions" / stamp
    s.mkdir(parents=True)
    (s / "session.json").write_text(json.dumps({"profile": profile} if profile else {}), encoding="utf-8")


def core(home):
    user, idle = h.user_of(home), lambda: False
    k = h.Keeper(user, home / "save_history" / "20270101-100000")
    check("no profile yet: nothing is kept", not k.look(final=True) and not k.history.exists() and h.states(home) == [])
    write(user, "ANNA", record("Intro_10"))
    write(user, "BEN", record("swamp_60", 9, 5000, 2))
    (user / ACCOUNT / "achievements.gpd").write_bytes(b"x" * 40)
    check("the profile before the game is kept at once", k.look("before the session", final=True) and k.index == 1)
    check("an unchanged profile is not kept again", not k.look() and not k.look(final=True) and k.index == 1)
    write(user, "ANNA", record("wood_11", 5, 21000, 1))
    first, second = k.look(), k.look()
    check("a change is kept once it stands still for one look", (first, second) == (False, True) and k.index == 2)
    write(user, "ANNA", record("wood_10", 6, 25000, 1))
    k.look()
    write(user, "ANNA", record("wood_19", 7, 29000, 1))
    check("a change during the wait starts the wait again", not k.look() and k.look() and k.index == 3)
    about = json.loads((k.history / "002" / "snapshot.json").read_text(encoding="utf-8"))
    check("the note beside a copy", about["index"] == 2 and {"slot": "ANNA", "level": "wood_19", "state": "campaign", "highest_world": 1} in about["slots"], about)
    check("the copy holds the whole profile", everything(k.history / "002" / "user") == everything(user))

    rows = h.states(home)
    check("every different state once, newest first, with place, cages and score",
          [(r["slot"], r["level"], r["place"], r["cages"], r["score"], r["now"]) for r in rows] ==
          [("ANNA", "wood_19", "Clearleaf Forest", 7, 29000, True), ("ANNA", "wood_11", "Clearleaf Forest", 5, 21000, False),
           ("BEN", "swamp_60", "The Bog of Murk", 9, 5000, True), ("ANNA", "Intro_10", "The Fairy Council", 3, 1000, False)], rows)
    (k.history / "003" / "user").mkdir(parents=True)   # a copy that was cut off
    check("a cut off copy is passed over", len(h.states(home)) == 4)
    session(home, "20270102-100000", "guest")
    shutil.copytree(k.history / "000", home / "save_history" / "20270102-100000" / "000")
    write(home / "save_history" / "20270102-100000" / "000" / "user", "ANNA", record("moor_00"))
    check("another profile's history stays out", len(h.states(home)) == 4 and "another profile" in str(refused(lambda: h.bring(home, "20270102-100000/000", "ANNA", running=idle))))
    shutil.rmtree(home / "save_history" / "20270102-100000")

    before = everything(home)
    bad = k.history / "001" / "user" / ACCOUNT / h.TITLE / "00000001" / "BEN" / "BEN"
    whole = bad.read_bytes()
    bad.write_bytes(whole[:200])
    for name, call, words in (("the game is running", lambda: h.bring(home, "20270101-100000/001", "ANNA", running=lambda: True), "running"),
                              ("a damaged copy", lambda: h.bring(home, "20270101-100000/001", "BEN", running=idle), "no complete save"),
                              ("an unknown time", lambda: h.bring(home, "20270101-100000/077", "ANNA", running=idle), "not in the history"),
                              ("a way out of the folder", lambda: h.bring(home, "../../x/000", "ANNA", running=idle), "not in the history"),
                              ("an unknown player", lambda: h.bring(home, "20270101-100000/001", "NOBODY", running=idle), "no complete save"),
                              ("a profile name that is a path", lambda: h.bring(home, "20270101-100000/001", "ANNA", profile="../x", running=idle), "not a profile")):
        check(f"refused: {name}", words in str(refused(call)), refused(call))
    bad.write_bytes(whole)
    check("a refusal changes nothing", everything(home) == before)

    r = h.bring(home, "20270101-100000/001", "ANNA", running=idle)
    now = {x["slot"]: x["level"] for x in h.saves(user)}
    check("brought back: this save only", r["result"] == "brought" and now == {"ANNA": "wood_11", "BEN": "swamp_60"}, (r, now))
    after = everything(user)
    changed = [n for n, d in everything(home / "save_history" / r["kept"] / "user").items() if after.get(n) != d]
    check("nothing else in the profile changed, no file is left over", changed == [f"{ACCOUNT}/{h.TITLE}/00000001/ANNA/ANNA"] and not [n for n in after if "r3hd_new" in n], changed)
    check("the list knows today's save", [x["level"] for x in h.states(home) if x["now"] and x["slot"] == "ANNA"] == ["wood_11"])
    check("the same again changes nothing", h.bring(home, "20270101-100000/001", "ANNA", running=idle) == {"result": "same"})
    back = next(x for x in h.states(home) if x["level"] == "wood_19")
    h.bring(home, back["id"], "ANNA", running=idle)
    check("bringing back can be taken back", {x["slot"]: x["level"] for x in h.saves(user)}["ANNA"] == "wood_19")

    other = home.with_name("other")
    shutil.copytree(home, other)
    (h.user_of(other) / ACCOUNT).rename(h.user_of(other) / "E030000000000002")
    check("refused: another account", "another account" in str(refused(lambda: h.bring(other, "20270101-100000/001", "ANNA", running=idle))))
    shutil.rmtree(h.user_of(other))
    r = h.bring(other, "20270101-100000/001", "BEN", running=idle)
    check("a lost profile: the save comes back", r["kept"] is None and [x["slot"] for x in h.saves(h.user_of(other))] == ["BEN"], r)

    k = h.Keeper(user, home / "save_history" / "20270103-100000")
    k.look("before the session", final=True)
    k.drop_unstarted()
    check("a game that did not start leaves no copy", not k.history.exists())
    k = h.Keeper(user, home / "save_history" / "20270103-100000")
    k.look("before the session", final=True)
    write(user, "BEN", record("moor_00", 12))
    k.drop_unstarted()
    check("but a copy that differs from the profile stays", (k.history / "000").is_dir())
    run = lambda *a: subprocess.run([sys.executable, "-B", str(TOOLS / "r3hd_saves.py"), *a], capture_output=True, text=True, encoding="utf-8",  # noqa: E731
                                    env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    r = run("list", "--home", str(home))
    check("the command line lists", r.returncode == 0 and len(json.loads(r.stdout)["saves"]) == len(h.states(home)), r.stderr)
    r = run("bring", "--home", str(home), "20270101-100000/099", "ANNA")
    check("the command line refuses with a reason", r.returncode == 2 and json.loads(r.stdout)["result"] == "refused", r.stdout)


def pc_samples():
    """Made-up saves of the PC game, by the converter's own tests."""
    sys.path.insert(0, str(TOOLS / "save_converter"))
    import test_convert
    return test_convert


def pc(home):
    """D-499: a save of the PC game of 2003 goes into one save of today."""
    t, c = pc_samples(), h.converter()
    user, idle = h.user_of(home), lambda: False
    old = c.build_hd(c.fields_from_pc(c.decode_pc(t.encode_pc(t.pc_record(level=b"wood_10")))), options=bytes(range(36)))
    write(user, "ANNA", old)
    write(user, "BEN", record("swamp_60"))
    raw = t.encode_pc(t.pc_record())
    file = home / "one of 2003.sav"
    file.write_bytes(raw)
    f, row = h.read_pc(file)
    check("a PC save: what it holds", row["level"] == f["level"] and row["place"] and row["cages"] == f["env"][0] and row["score"] == f["env"][1], row)
    before = everything(home)
    broken = {"cut": raw[:-9], "HD": old, "text": b"hello, not a save at all", "level": t.encode_pc(t.pc_record(level=b"Nowhere_99")), "empty": b"", "big": bytes(70000)}
    for name, data in broken.items():
        bad = home.with_name("bad.sav")
        bad.write_bytes(data)
        check(f"refused as a PC save: {name}", refused(lambda: h.bring_pc(home, bad, "ANNA", running=idle)))
    for name, slot, busy, words in (("no such player", "CARL", idle, "no save of CARL"), ("a running game", "ANNA", lambda: True, "running"), ("a save of an unknown form", "BEN", idle, "could not be read")):
        check(f"refused: {name}", words in str(refused(lambda: h.bring_pc(home, file, slot, running=busy))))
    check("a refused PC save changes nothing", everything(home) == before)
    r = h.bring_pc(home, file, "ANNA", running=idle)
    after = everything(home)
    new = after[f"profiles/default/user/{ACCOUNT}/{h.TITLE}/00000001/ANNA/ANNA"]
    back, was = c.parse_hd(new), c.parse_hd(old)
    check("the progress of the PC save is there", all(back[k] == f[k] for k in ("env", "level", "level_after_revisit", "max_world", "elements")))
    check("the settings of the save stay", (back["hd_options"], back["hd_menu"]) == (was["hd_options"], was["hd_menu"]))
    changed = [n for n in before if after[n] != before[n]]
    check("nothing else changed, no file is left over", len(changed) == 1 and not [n for n in after if "r3hd_" in n], changed)
    check("the save of before is in the history", (home / "save_history" / r["kept"] / "user" / ACCOUNT / h.TITLE / "00000001" / "ANNA" / "ANNA").read_bytes() == old)
    x = next(x for x in h.states(home) if x["slot"] == "ANNA")
    h.bring(home, r["kept"], "ANNA", running=idle)
    check("and can be brought back", next(x for x in h.saves(user) if x["slot"] == "ANNA")["data"] == old, x)
    r = subprocess.run([sys.executable, "-B", str(TOOLS / "r3hd_saves.py"), "pc", "--home", str(home), str(file)], capture_output=True, text=True)
    check("the command line says what a PC save holds", r.returncode == 0 and json.loads(r.stdout)["save"] == row, r.stdout + r.stderr)


def powershell(home):
    """The Windows keeper's copies are read the same way, and both keepers see the same slots."""
    user = h.user_of(home)
    write(user, "ÇAĞLA", record("Fact_40", 40, 99000, 6))
    write(user, "DORA", record("endgame", 60, 300000, 9, end=1))
    script = (f". '{TOOLS / 'play_savekeeper.ps1'}'; $k = New-SaveKeeper '{user}' '{home / 'save_history' / '20270201-100000'}'; "
              "[void](Update-SaveKeeper $k 'before the session' -Final)")
    for shell in ("powershell", "pwsh"):
        if not shutil.which(shell):
            continue
        shutil.rmtree(home / "save_history", ignore_errors=True)
        r = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], capture_output=True, text=True)
        rows = h.states(home)
        check(f"{shell}: its copies are listed", sorted((x["slot"], x["level"], x["state"], x["now"]) for x in rows) ==
              [("DORA", "endgame", "finished", True), ("ÇAĞLA", "Fact_40", "campaign", True)], (rows, r.stderr[-300:]))
        note = json.loads((home / "save_history/20270201-100000/000/snapshot.json").read_text(encoding="utf-8-sig"))
        k = h.Keeper(user, home / "save_history" / "20270202-100000")
        k.look("before the session", final=True)
        mine = json.loads((k.history / "000/snapshot.json").read_text(encoding="utf-8"))
        slots = lambda n: sorted((s["slot"], s["level"], s["state"], s["highest_world"]) for s in (n["slots"][0] if isinstance(n["slots"][0], list) else n["slots"]))  # noqa: E731
        check(f"{shell}: both notes say the same", slots(note) == slots(mine) and note["reason"] == mine["reason"], (note, mine))
        check(f"{shell}: a time in the player's zone", rows and rows[0]["time"][:4].isdigit() and rows[0]["time"][10] == " ", rows[:1])


def window(home):
    import re
    import tkinter as tk
    from tkinter import messagebox
    import r3hd_saves_window as w
    import r3hd_tool_words as words
    h.game_running = lambda: False
    source = (TOOLS / "r3hd_saves_window.py").read_text(encoding="utf-8") + (TOOLS / "r3hd_saves.py").read_text(encoding="utf-8")
    source = re.sub(r'"\s*\n\s*f?"', "", source)
    rows = json.loads((words.ROOT / "config/settings/saves_tr.json").read_text(encoding="utf-8"))["strings"]
    gone = [k for k in rows if not all(part in source for part in k.split("{}"))]
    check("every Turkish entry belongs to a text of the source", not gone, gone)
    check("every Turkish entry takes over names and numbers", all(k.count("{}") == v.count("{}") for k, v in rows.items()))
    asked = []
    messagebox.askyesno = lambda title, text, **_: asked.append((words.show(title), text)) or True
    for language in ("en", "tr"):
        case = home.with_name("window_" + language)
        shutil.copytree(home, case)
        for p in ("save_history", "sessions"):
            shutil.rmtree(case / p, ignore_errors=True)
        root = tk.Tk()
        a = w.Window(root, case, language)
        words.now.missed.clear()
        root.update()
        check(f"{language}: an empty history says so", a.status.get().startswith("Nothing here" if language == "en" else "Henüz"), a.status.get())
        user = h.user_of(case)
        k = h.Keeper(user, case / "save_history" / "20270101-100000")
        for level, more in (("Intro_10", {}), ("Tower_40", {"cages": 59}), ("wood_11", {"revisit": 1}), ("endgame", {"end": 1})):
            write(user, "ANNA", record(level, **more))
            k.look(final=True)
        a.load()
        check(f"{language}: all saves are in the list", len(a.tree.get_children()) == len(h.states(case)) >= 5, a.tree.get_children())
        a.player.set("ANNA")
        a.fill()
        check(f"{language}: one player's saves", len(a.tree.get_children()) == 4)
        first = a.tree.get_children()[0]
        a.tree.selection_set(first)
        root.update()
        check(f"{language}: today's save cannot be brought back", str(a.button.cget("state")) == "disabled")
        a.tree.selection_set(a.tree.get_children()[2])
        root.update()
        a.ask()
        check(f"{language}: brought back with one question", len(asked) == 1 and next(x for x in h.saves(user) if x["slot"] == "ANNA")["level"] == "Tower_40", asked)
        check(f"{language}: the window says what to do next", "Load" in a.status.get(), a.status.get())
        h.game_running, keep = lambda: True, h.game_running
        a.tree.selection_set(a.tree.get_children()[0])
        a.ask()
        check(f"{language}: a running game is named", ("running" if language == "en" else "çalışıyor") in a.status.get(), a.status.get())
        h.game_running = keep
        t, picked = pc_samples(), []
        from tkinter import filedialog
        file = case / "pc.sav"
        file.write_bytes(t.encode_pc(t.pc_record()))
        filedialog.askopenfilename = lambda **_: picked.append(1) or str(file)
        write(user, "ANNA", h.converter().build_hd(h.read_pc(file)[0]))
        a.player.current(0)
        a.ask_pc()
        check(f"{language}: a PC save needs one player", not picked and len(asked) == 2 and a.status.get().startswith("Choose the player" if language == "en" else "Önce Oyuncu"), a.status.get())
        a.player.set("ANNA")
        a.ask_pc()
        check(f"{language}: a PC save is brought in with one question", len(picked) == 1 and len(asked) == 3 and "Load" in a.status.get(), (a.status.get(), asked))
        file.write_bytes(b"something else")
        a.ask_pc()
        check(f"{language}: another file is refused with a reason", len(asked) == 3 and a.status.get().startswith("Not done" if language == "en" else "Yapılamadı"), a.status.get())
        heads = [a.tree.heading(c[0], "text") for c in w.COLUMNS]
        check(f"{language}: the headings", heads == [rows.get(c[1], c[1]) if language == "tr" else c[1] for c in w.COLUMNS], heads)
        check(f"{language}: no text without a translation", not words.now.missed, words.now.missed)
        root.geometry("640x360")
        root.update()
        cut = [c for c in root.winfo_children()[1].winfo_children() if c.winfo_x() + c.winfo_width() > root.winfo_width()]
        check(f"{language}: the row of buttons fits the smallest window", not cut and a.button.winfo_y() >= 0, cut)
        if os.environ.get("R3HD_PICTURES"):
            root.geometry("980x560")
            root.update()
            shutil.copy("/tmp/fb/Xvfb_screen0", f"{os.environ['R3HD_PICTURES']}/saves_{language}.xwd")   # Xvfb -fbdir /tmp/fb
        asked.clear()
        root.destroy()


def main():
    with tempfile.TemporaryDirectory(prefix="r3hd-saves-") as t:
        home = Path(t) / "home"
        core(home)
        pc(Path(t) / "pc")
        if os.name == "nt":
            powershell(Path(t) / "windows")
        if "--window" in sys.argv:
            window(home)
    print(f"G6P270_SAVES_REGRESSION {'PASS' if all(R) else 'FAIL'} {sum(R)}/{len(R)}")
    return 0 if all(R) else 1


if __name__ == "__main__":
    if "--window" in sys.argv:
        import r3hd_gui_test  # D-519: windows only on a private desktop
        r3hd_gui_test.private(__file__)
    sys.exit(main())
