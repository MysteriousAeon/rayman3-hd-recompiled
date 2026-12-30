#!/usr/bin/env python3
"""G6-P262 (D-489): the Mod Workshop with the person's own extracted game files, which are only read. A window that is never shown.

    python tools/r3hd_isolated_run.py --log LOG --report REPORT.json -- python -B tools/g6p262_workshop_regression.py [--en | --tr] [GAME_FOLDER]
        G6P262_WORKSHOP PASS n/n

On Windows only on that private desktop (D-425): even a window that is never shown can disturb a game on the person's own.

Generated tones, pictures and texts; a temporary folder stands for the installation. Whether the game plays a mod is checked elsewhere
(g6p259_sound_game.py).
"""
import array
import json
import math
import re
import sys
import tempfile
import tkinter as tk
import wave
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_workshop as ws  # noqa: E402

kit, mods = ws.kit, ws.mods
ROOT = Path(__file__).resolve().parents[1]
bad = done = 0


def check(name, ok, detail=""):
    global bad, done
    done += 1
    bad += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}{'' if ok else ' :: ' + str(detail)[:600]}", flush=True)


def tone(path, seconds, hz=440, rate=22050):
    path.parent.mkdir(parents=True, exist_ok=True)
    a = array.array("h", (int(9000 * math.sin(2 * math.pi * hz * i / rate)) for i in range(int(seconds * rate))))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(a.tobytes())
    return path


def main() -> int:
    only = [sys.argv.pop(i)[2:] for i in range(len(sys.argv) - 1, 0, -1) if sys.argv[i] in ("--en", "--tr")]
    game = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "private" / "extracted" / mods.TITLE_ID
    if not (game / "GAMEDATAbin" / "fix.lvl").is_file():
        print(f"SKIP: no game files in {game}")
        return 2
    unreadable = ws.Words("tr")
    for k, v in json.loads((ROOT / "config/settings/workshop_tr.json").read_text(encoding="utf-8"))["strings"].items():
        numbers = [str(i) for i in range(k.count("{}"))]
        if sorted(set(re.findall(r"\{(\d)\}", v))) != numbers or unreadable.line(k.replace("{}", "7"), False) != v.format(*["7"] * len(numbers)):
            check("a Turkish text takes over every name and number", False, k)
    for language in only or ("en", "tr"):   # the same work in both languages; what was said is compared in English
        print(f"-- {language}", flush=True)
        use(game, language)
    with tempfile.TemporaryDirectory() as td:
        got = [ws.ui_language(td)]
        for text in ('{"schema": 2, "preset": "hdplus", "preferences": {"ui_language": "tr"}}', "{"):
            (Path(td) / "settings.json").write_text(text, encoding="utf-8")
            got.append(ws.ui_language(td))
        said = "An installed mod already uses the id a.b: 'My mod' version 1.0.0 (enabled, imported from a folder named 'My Mod'). Nothing was changed."
        check("the question before a mod is replaced is Turkish", unreadable(said) == "a.b kimliğini kurulu bir mod zaten kullanıyor: 'My mod', sürüm 1.0.0 "
              "(açık, 'My Mod' adlı klasörden alındı). Hiçbir şey değiştirilmedi.", unreadable(said))
        check("a mistake behind a file's name is Turkish", unreadable("  a.wav: not a WAV file") == "  a.wav: bir WAV dosyası değil", unreadable("  a.wav: not a WAV file"))
        check("the language of the Settings; English without or with unreadable ones", got == ["en", "tr", "en"], got)
    print(f"G6P262_WORKSHOP {'PASS' if not bad else 'FAIL'} {done - bad}/{done}")
    return 1 if bad else 0


def use(game, language):
    before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in game.rglob("*") if p.is_file()}
    with tempfile.TemporaryDirectory(prefix="r3hd-workshop-test-") as td:
        td = Path(td)
        paths = mods.resolve_paths(SimpleNamespace(home=str(td / "home"), mods_root=None, cache=None, game_dir=str(game)))
        root = tk.Tk()
        root.withdraw()
        w = ws.Workshop(root, paths, now=True, language=language)
        english, show = [""], w.say
        w.say = lambda text: (english.__setitem__(0, str(text)), show(text))
        said = lambda: english[0]  # noqa: E731
        check("without a mod nothing can be added", all(str(b["state"]) == "disabled" for b in w.buttons))
        w.new(td / "My Mod", "Eleni's Songs", "Ada Örnek")
        m = w.mod
        check("a new mod has an id the mod manager accepts", bool(m) and bool(mods.ID_RE.match(m.data["id"])), m and m.data["id"])
        w.cmd_check()
        check("an empty mod is named as empty", "nothing in the mod" in said(), said())

        index = mods.media.voice_index(game)
        voice = [n for n, c in index if c == "en"][:2]
        sound = next(n for n, c in index if c == mods.media.ANY and not n.startswith("M") and n.lower() != "vide")   # "vide": silence, in two spellings
        for n in voice:
            tone(td / "rec" / f"{n}.wav", 1.0)
        tone(td / "rec" / "nothing_like_this.wav", 1.0)
        w.recordings(td / "rec", "en")
        check("voices: two are added, the unknown one is named", len(m.changes) == 2 and "nothing_like_this" in said(), said())
        first = [m.folder / o["sound"] for o in m.changes]
        old = {p.name: p.read_bytes() for p in first}
        tone(td / "rec" / f"{voice[0]}.wav", 0.5, 600)
        w.recordings(td / "rec", "en")
        aside = m.folder.with_name(m.folder.name + " - removed")
        check("again: replaced, not doubled, and the old recording is kept beside the mod", len(m.changes) == 2
              and [p.name for p in first if p.read_bytes() != old[p.name]] == [f"{voice[0]}.wav"]
              and {p.name: p.read_bytes() for p in aside.rglob("*.wav")} == {f"{voice[0]}.wav": old[f"{voice[0]}.wav"]}, said())
        w.run("", lambda: ws.add_recording(paths, m, voice[1], "fr", td / "rec" / "nothing_like_this.wav"))
        check("one recording with any file name, for another language", len(m.changes) == 3 and m.changes[-1]["language"] == "fr", said())
        w.list.selection_set("2")
        w.cmd_remove()
        w.cmd_check()
        check("a mod without a description passes the check", "This mod works" in said(), said())
        w.recordings(td / "rec", "")
        check("the same folder as effects: nothing fits, nothing changes", len(m.changes) == 2 and "Nothing was added" in said(), said())
        tone(td / "fx" / f"{kit.file_stem(sound)}.wav", 0.5)
        w.recordings(td / "fx", "")
        check("an effect is added", len(m.changes) == 3 and m.changes[-1] == {"type": "sound", "name": sound, "sound": m.changes[-1]["sound"]}, m.changes)

        track, pieces = min(kit.tracks(game).items(), key=lambda kv: (len(kv[1]) < 2, sum(p[1] for p in kv[1])))
        w.song([track], tone(td / "song.wav", 5))
        check("a song: every piece of the track", len(m.changes) == 3 + len(pieces) and "pieces of music added" in said(), said())
        w.song([track], tone(td / "song.wav", 6, 300))
        check("another song for the same track takes its place", len(m.changes) == 3 + len(pieces) and "replaced" in said(), said())

        film = next(n for n in mods.media.MOVIES if n not in mods.SUB_NO_LINES and kit.subtitles(paths, n, None, "en")["game_lines"] > 2)
        kit.subtitles(paths, film, None, "en", td / "game.srt")
        rows = kit.read_srt((td / "game.srt").read_bytes())
        (td / "mine.srt").write_text(kit.srt_text([(a, b, "Hello") for a, b, _ in rows[:-1]]), encoding="utf-8")
        w.run("", lambda: ws.add_subtitles(paths, m, film, "en", td / "mine.srt"))
        n = len(m.changes)
        check("subtitles: one line less than the game", sum(o["type"] == "subtitle-remove" for o in m.changes) == 1, said())
        w.run("", lambda: ws.add_subtitles(paths, m, film, "en", td / "mine.srt"))
        check("the same subtitles again change nothing", len(m.changes) == n, said())

        (td / "no.bik").write_bytes(b"not a film")
        w.run("", lambda: ws.add_film(paths, m, "kna60", td / "no.bik"))
        check("a file that is no film is refused", "did not work" in said() and len(m.changes) == n, said())
        source = mods.media.original_movie(game, "Logo_ESRB")[0]
        w.run("", lambda: ws.add_film(paths, m, "Logo_ESRB", source))
        check("a film that fits is added", m.changes[-1]["type"] == "movie", said())
        w.list.selection_set(str(len(m.changes) - 1))
        w.cmd_remove()

        names = ws.game_pictures(paths)
        pic = "menu\\mnu_jard.dds"
        info = mods.cmd_texture_info(paths, pic)["bundles"][0]
        size = info["width"], info["height"]
        check("the list of pictures has it", pic in [x.lower() for x in names] and len(names) > 1000, len(names))
        (td / "p.png").write_bytes(kit.png_bytes(*size, kit.test_pattern(*size)))
        w.run("", lambda: ws.add_picture(paths, m, pic, td / "p.png"))
        check("a picture of the game's size", m.changes[-1].get("image", "").endswith("mnu_jard.png"), said())
        big = size[0] * 2, size[1] * 2
        (td / "p2.png").write_bytes(kit.png_bytes(*big, kit.test_pattern(*big)))
        w.run("", lambda: ws.add_picture(paths, m, pic, td / "p2.png"))
        check("twice as large takes its place", "hires" in m.changes[-1] and sum(o["type"] == "texture" for o in m.changes) == 1, said())
        (td / "p3.png").write_bytes(kit.png_bytes(50, 50, kit.test_pattern(50, 50)))
        n, keep = len(m.changes), (m.folder / "mod.json").read_bytes()
        w.run("", lambda: ws.add_picture(paths, m, pic, td / "p3.png"))
        check("a wrong size is refused with the right ones; the mod stays", "It must be" in said() and (m.folder / "mod.json").read_bytes() == keep, said())

        # G6-P285: many pictures at once
        some = [x for x in names if x.lower() == pic] + [x for x in names if x.lower().startswith("menu\\")][:3]
        some = list(dict.fromkeys(some))
        w.run("", lambda: ws.save_pictures(paths, some, td / "pics"))
        check("several pictures are saved at their own paths", all((td / "pics" / ws.picture_file(x)).is_file() for x in some) and f"{len(some)} pictures saved" in said(), said())
        painted = td / "pics" / ws.picture_file(some[0])
        painted.write_bytes(kit.png_bytes(*big, kit.test_pattern(*big)))
        w.run("", lambda: ws.save_pictures(paths, some, td / "pics"))
        check("saving again keeps what was painted", painted.read_bytes() == kit.png_bytes(*big, kit.test_pattern(*big)) and "stay as they are" in said(), said())
        (td / "pics" / "no such picture.png").write_bytes(painted.read_bytes())
        (td / "pics" / ws.picture_file(some[1])).write_bytes(kit.png_bytes(50, 50, kit.test_pattern(50, 50)))
        had, steps = [dict(o) for o in m.changes], len(m.steps)
        w.run("", lambda: ws.add_pictures(paths, m, td / "pics"))
        got = {o["entry"].lower() for o in m.changes if o["type"] == "texture"}
        check("a folder of pictures comes in at once", got == {x.lower() for x in some if x != some[1]} and len(m.steps) == steps + 1, said())
        check("the ones that do not fit are named with the reason", "Not used:" in said() and "no picture with this name" in said() and "It must be" in said(), said())
        m.undo()
        check("Undo takes all of them back", [dict(o) for o in m.changes] == had)

        texts = ws.game_texts(paths)
        lang, at, _ = next(t for t in texts if t[2] == "Resume Game")
        w.run("", lambda: ws.add_text(paths, m, at, "Play On"))
        w.run("", lambda: ws.add_text(paths, m, at, "Go On"))
        check("a text, changed twice, is one change", [o["text"] for o in m.changes if o["type"] == "text"] == ["Go On"], said())
        w.about["description"].set("Tones instead of songs")
        w.cmd_check()
        check("the whole mod passes the check", "This mod works" in said(), said())
        check("description and needed version are in mod.json", m.data["description"] == "Tones instead of songs"
              and m.data["target"]["min_port_version"] == mods.MEDIA_PORT, m.data["target"])

        w.list.selection_set("0")
        gone = m.folder / m.changes[0]["sound"]
        w.cmd_remove()
        check("take out: the change and its file leave the mod", len(m.changes) == n and not gone.exists(), (len(m.changes), n, said()))
        w.cmd_use()
        state = mods.load_state(paths)["mods"]
        check("use in the game: installed and on", "in the game and turned on" in said() and state[0]["id"] == m.data["id"] and state[0]["enabled"], said())
        w.list.selection_set("0")
        w.cmd_remove()
        w.cmd_use()
        plan = mods.resolve_all(paths)["mods"]
        check("used again after a change: replaced without a question", len(plan) == 1 and "turned on" in said(), said())
        # G6-P268: Show, Undo, rows a problem is about, other mods, versions
        ndx = lambda t: next(i for i, o in enumerate(m.changes) if o["type"] == t)  # noqa: E731
        kinds = sorted({o["type"] for o in m.changes})
        for t in kinds:
            w.list.selection_set(str(ndx(t)))
            w.shown = None
            w.cmd_show()
            r = ws.compare(paths, m, m.changes[ndx(t)])
            check(f"Show: {t}", w.shown is not None and bool(r["facts"] or r["game"] is not None or r["yours"] is not None) and (t != "texture" or len(w.shown.pictures) == 2)
                  and (t not in ("text", "subtitle") or r["game"] and r["yours"]), (r["facts"], said()))
            if w.shown:
                w.shown.destroy()
        files = lambda: {p.relative_to(m.folder).as_posix(): p.read_bytes() for p in m.folder.rglob("*") if p.is_file() and p.name != "mod.json"}  # noqa: E731
        before_step, list_before = files(), json.dumps(m.changes)
        w.list.selection_set(*[str(i) for i in range(len(m.changes))])
        w.cmd_remove()
        gone = not m.changes and not files()
        w.cmd_undo()
        check("Undo: everything taken out is back, list and files", gone and json.dumps(m.changes) == list_before and files() == before_step, said())
        w.cmd_redo()
        again = not m.changes and not files() and not m.again
        w.open(m.folder)
        w.cmd_undo()
        kept = len(ws.Mod(m.folder).again)
        m = w.mod
        check("Redo: taken out again; Undo and Redo also after reopening", again and json.dumps(m.changes) == list_before and files() == before_step and kept == 1, (again, kept, said()))
        v = next(o for o in m.changes if o["type"] == "sound")
        w.run("", lambda: ws.add_recording(paths, m, v["name"], "", tone(td / "again" / "x.wav", 0.7, 700)))
        changed = files() != before_step
        w.cmd_undo()
        check("Undo: a replaced recording is the old one again", changed and files() == before_step and json.dumps(m.changes) == list_before, said())
        w.cmd_redo()
        new_one = files() != before_step and (m.folder / v["sound"]).read_bytes() == (td / "again" / "x.wav").read_bytes()
        steps = len(m.steps)
        w.run("", lambda: ws.add_recording(paths, m, v["name"], "", td / "again" / "x.wav"))
        check("Redo: the new recording; the same file once more is no step", new_one and len(m.steps) == steps and "Nothing new" in said(), said())
        w.cmd_undo()
        w.run("", lambda: ws.add_recording(paths, m, v["name"], "", tone(td / "again" / "y.wav", 0.8, 800)))
        check("a new step ends Redo", not m.again and str(w.redo_button["state"]) == "disabled")
        w.cmd_undo()
        hidden = m.folder.joinpath(*v["sound"].split("/"))
        hidden.rename(td / "hidden.wav")
        w.show()
        at = str(m.changes.index(v))
        red = w.list.item(at, "tags")
        w.list.selection_remove(*w.list.selection())
        w.cmd_check()
        check("a missing file: its row is marked, Check names and selects it", "missing" in red and w.list.selection() == (at,) and str(int(at) + 1) in said() and "overrides[" not in said()
              and w.t("Sound") + ", " + v["name"] in w.t(said()),
              (red, w.list.selection(), said()))
        (td / "hidden.wav").rename(hidden)
        w.show()
        other = ws.Mod.new(td / f"Other {language}", "Other", "Someone")
        ws.add_recording(paths, other, v["name"], "", tone(td / "other" / "x.wav", 0.5, 300))
        ws.add_recording(paths, other, v["name"], "", tone(td / "other" / "x.wav", 0.6, 300))
        first = ws.use_in_game(paths, other)
        r = ws.meets(paths, m)
        check("two mods for one sound: the later one hears that the first wins", first["ok"] and first["meets"]["first"][0]["id"] == m.data["id"] and r["after"][0]["id"] == other.data["id"]
              and not r["first"], (first, r))
        mods.cmd_move(paths, other.data["id"], "top")
        w.cmd_check()
        lost = ws.meets(paths, m)["first"]
        w.cmd_first()
        check("...and can be put first", lost and "Other" in lost[0]["name"] and not ws.meets(paths, m)["first"], (lost, said()))
        mods.cmd_remove(paths, other.data["id"])
        w.zip(td / "v.zip")
        same = ws.version_taken(td / "v.zip", m)
        w.list.selection_set("0")
        w.cmd_remove()
        check("a second file of one version with other content is noticed", not same and ws.version_taken(td / "v.zip", m) and ws.next_version("1.0.9") == "1.0.10" and ws.next_version("2") == "2.0.1", same)
        w.cmd_undo()
        w.zip(td / "share.zip")
        with zipfile.ZipFile(td / "share.zip") as z:
            check("the .zip holds the list and the files", json.loads(z.read("mod.json"))["id"] == m.data["id"] and len(z.namelist()) > 3, z.namelist())
        n = len(m.changes)
        w.open(td / "My Mod")
        check("opened again it is the same", len(w.mod.changes) == n and w.about["author"].get() == "Ada Örnek", n)
        # G6-P277 (D-506): undo after reopening, a .zip and an installed mod as a copy, needs, lines, tables
        w.open(td / "My Mod")
        w.list.selection_set("0")
        was = json.dumps(w.mod.changes)
        w.cmd_remove()
        w.open(td / "My Mod")
        w.cmd_undo()
        check("undo works after the window was closed", json.dumps(w.mod.changes) == was and not any(w.mod.missing(o) for o in w.mod.changes), said())
        kept = json.loads((w.mod.beside / "undo.json").read_text("utf-8"))
        (w.mod.beside / "undo.json").write_text(json.dumps({**kept, "steps": [["[]", [["../../x", "y"]], []]]}), "utf-8")
        check("undo notes that leave the mod's folder are not followed", ws.Mod(td / "My Mod").steps == [])
        whole = {k: mods.member_sha256(v) for k, v in mods.read_package(td / "share.zip").items()}
        w.copy_of(lambda: mods.read_package(td / "share.zip"), "copy", td)
        check("a .zip opens as a copy with the same content", w.mod.folder == td / "copy" and
              {k: mods.member_sha256(v) for k, v in mods.read_package(td / "copy").items()} == whole, said())
        w.copy_of(lambda: mods.read_package(td / "share.zip"), "copy", td)
        check("a second copy gets its own folder", w.mod.folder == td / "copy (2)", w.mod.folder)
        w.cmd_use()
        shown = w.installed()
        mod_id = w.mod.data["id"]
        w.copy_of(lambda: mods.load_installed(paths, mod_id), "from the game", td)
        check("a mod of the game opens as a copy", mod_id in shown.values() and w.mod.folder == td / "from the game" and w.mod.data["id"] == mod_id, (shown, said()))
        w.mod.describe(name="Second")
        w.mod.data["id"] = "second.one"
        w.ask_needs()
        top = [c for c in root.winfo_children() if isinstance(c, tk.Toplevel)][-1]
        top.withdraw()
        top.ticks[mod_id].set(True)
        top.go()
        check("a mod names the mod it needs", w.mod.data["requires"] == [mod_id] and "1" in w.needs["text"], w.mod.data.get("requires"))
        w.cmd_check()
        check("...and still passes the check", "This mod works" in said(), said())
        w.mod.needs([])
        check("no needs: the list is as before", "requires" not in w.mod.data)

        own = ws.film_lines(paths, w.mod, film, "en")
        check("the lines of the film as the mod shows them", [r[2] for r in own] == ["Hello"] * (len(rows) - 1), own[:3])
        w.edit_lines(film, "en", own, 9999, mods.read_font((game / "GAMEDATAbin/fix.lvl").read_bytes())["ray"])
        e = w.lines
        e.withdraw()

        def line(a, b, words):
            e.start.set(a), e.end.set(b)
            e.text.delete("1.0", "end")
            e.text.insert("end", words)
        line(ws.clock(own[0][0]), ws.clock(own[0][1]), "First\nrow")
        e.do["keep"]()
        check("one line is changed", e.rows[0] == (*own[0][:2], "First" + kit.LINE_CODE + "row") and len(e.rows) == len(own), e.rows[:2])
        line("1:00", "0:30", "x")
        e.do["add"]()
        check("a line that ends before it begins is refused", len(e.rows) == len(own) and e.said["text"])
        last = e.rows[-1][1]
        line(ws.clock(last + 1000), ws.clock(last + 1100), "A long line that nobody can read in a tenth of a second")
        e.do["add"]()
        check("a new line, too fast to read", len(e.rows) == len(own) + 1 and e.table.set(str(len(own)), "note"), e.rows[-1])
        e.table.selection_set("1")
        e.by.set("0.25")
        at = [r[0] for r in e.rows]
        e.do["move"]()
        check("the lines move from the chosen one on", [r[0] for r in e.rows] == at[:1] + [x + 250 for x in at[1:]], e.rows[:3])
        e.do["undo"]()
        check("...and back", [r[0] for r in e.rows] == at)
        want = list(e.rows)
        e.use()
        check("the edited lines are the film's", ws.film_lines(paths, w.mod, film, "en") == want, said())
        n = sum(o["type"].startswith("subtitle") for o in w.mod.changes)
        w.run("", lambda: ws.use_lines(paths, w.mod, film, "en", rows))
        check("the game's own lines again leave no change", n and not any(o["type"].startswith("subtitle") for o in w.mod.changes), said())
        check("times are read as people write them", [ws.ms_of(x) for x in ("1:23.4", "83,4", "7")] == [83400, 83400, 7000] and ws.clock(83400) == "1:23.400")

        w.run("", lambda: ws.save_texts(paths, w.mod, td / "texts.csv"))
        import csv
        table = list(csv.reader(open(td / "texts.csv", encoding="utf-8-sig", newline=""), delimiter=";"))
        w.run("", lambda: ws.use_texts(paths, w.mod, td / "texts.csv"))
        before_texts = [o for o in w.mod.changes if o["type"] == "text"]
        check("the table of texts: all of them; unchanged it changes nothing", len(table) == len(ws.game_texts(paths)) + 1 and
              [r[3] for r in table[1:] if r[3]] == [o["text"] for o in before_texts], (len(table), before_texts))
        picks = [i for i in range(1, len(table)) if not table[i][3] and 4 < len(table[i][2]) and table[i][2].isalpha()][:3]
        for i in picks[:2]:
            table[i][3] = "Abcd"
        table[picks[2]][2:] = ["another text", "Abcd"]
        ws.write_table(td / "mine.csv", table[0], table[1:])
        (td / "mine.csv").write_text("\ufeff" + "\r\n".join(",".join('"' + c.replace('"', '""') + '"' for c in r) for r in table), encoding="utf-8", newline="")
        w.run("", lambda: ws.use_texts(paths, w.mod, td / "mine.csv"))
        check("two texts come back, the row that does not fit is counted", sum(o["type"] == "text" for o in w.mod.changes) == len(before_texts) + 2 and "1 rows" in said(), said())
        w.cmd_check()
        check("...and the mod passes the check", "This mod works" in said(), said())
        for i in picks[:2]:
            table[i][3] = ""
        ws.write_table(td / "mine.csv", table[0], table[1:])
        w.run("", lambda: ws.use_texts(paths, w.mod, td / "mine.csv"))
        check("an emptied row is the game's own text again", [o for o in w.mod.changes if o["type"] == "text"] == before_texts and "2 are" in said(), said())
        (td / "bad.csv").write_text("a;b\n1;2\n", encoding="utf-8")
        w.run("", lambda: ws.use_texts(paths, w.mod, td / "bad.csv"))
        check("another table is refused", "not the table of texts" in said(), said())
        w.run("", lambda: ws.recording_sheet(mods.media.list_voices(game, ""), w.mod, td / "rec.csv"))
        sheet = list(csv.reader(open(td / "rec.csv", encoding="utf-8-sig", newline=""), delimiter=";"))
        check("the recording table names every voice", len(sheet) == len(mods.media.list_voices(game, "")) + 1 and sheet[1][0].endswith(".wav"), sheet[:2])
        # G6-P292 (D-522): a template, the working folder, everything in at once
        w.new(td / "Mine", "Mine", "Ada", tuple(ws.PARTS), "fr")
        work = w.mod.work
        parts = {p.name for p in work.iterdir()}
        check("a template makes the working folder; the mod stays empty", parts == {"texts.csv", "subtitles", "voices.csv", "voices fr", "sounds.csv", "sounds", "pictures", "films"}
              and not w.mod.changes and "Bring in my files" in said(), (parts, said()))
        w.run("", lambda: ws.bring_in(paths, w.mod))
        check("untouched, nothing comes in", not w.mod.changes and not w.mod.steps, said())
        table = list(csv.reader(open(work / "texts.csv", encoding="utf-8-sig", newline=""), delimiter=";"))
        at = next(i for i in range(1, len(table)) if table[i][1] == "fr" and 6 < len(table[i][2]) and table[i][2].isalpha())
        table[at][3] = "Abc"
        ws.write_table(work / "texts.csv", table[0], table[1:])
        srt = work / "subtitles" / f"{film}-fr.srt"
        lines = kit.read_srt(srt.read_bytes())
        srt.write_bytes(kit.srt_text([(a, b, "Salut") for a, b, _ in lines]).encode())
        tone(work / "voices fr" / f"{voice[0]}.wav", 1.0)
        tone(work / "sounds" / f"{kit.file_stem(sound)}.wav", 0.5)
        to = work / "pictures" / ws.picture_file(some[0])
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(kit.png_bytes(*big, kit.test_pattern(*big)))
        (work / "films" / "nothing.bik").write_bytes(b"x")
        w.run("", lambda: ws.bring_in(paths, w.mod))
        kinds = {o["type"] for o in w.mod.changes}
        check("everything comes in at once, the wrong film is named", kinds == {"text", "subtitle", "voice", "sound", "texture"} and "nothing.bik" in said()
              and all(o.get("language", "fr") == "fr" for o in w.mod.changes), (kinds, said()))
        steps, was = len(w.mod.steps), json.dumps(w.mod.changes)
        w.run("", lambda: ws.bring_in(paths, w.mod))
        check("once more: nothing new, no step", len(w.mod.steps) == steps and json.dumps(w.mod.changes) == was, said())
        tone(work / "voices fr" / f"{voice[0]}.wav", 0.6, 500)
        w.run("", lambda: ws.bring_in(paths, w.mod))
        check("one changed recording: one step", len(w.mod.steps) == steps + 1 and "1 replaced" in said(), said())
        w.run("", lambda: ws.make_work(paths, w.mod, ["texts", "subtitles"], "fr"))
        check("prepared again: what was changed stays", "stay as they are" in said() and kit.read_srt(srt.read_bytes())[0][2] == "Salut", said())
        w.cmd_check()
        check("...and the mod passes the check", "This mod works" in said(), said())
        w.ask_work()
        top = [c for c in root.winfo_children() if isinstance(c, tk.Toplevel)][-1]
        top.withdraw()
        top.bring()
        check("the window brings in, too", len(w.mod.steps) == steps + 1 and "Nothing" in said(), said())
        mods.cmd_remove(paths, mod_id)
        w.open(td / "My Mod")
        (td / "broken").mkdir()
        (td / "broken" / "mod.json").write_text("{", encoding="utf-8")
        w.open(td / "broken")
        check("a broken mod.json is explained, the open mod stays", "did not work" in said() and w.mod.folder == td / "My Mod", said())
        # every dialog can be built
        for open_it in (w.ask_new, w.ask_open, w.ask_work, w.ask_needs, w.ask_voices, w.ask_sounds, w.ask_song, w.ask_film, w.ask_subtitles, w.ask_picture, w.ask_text):
            tops = len([c for c in root.winfo_children() if isinstance(c, tk.Toplevel)])
            open_it()
            new = [c for c in root.winfo_children() if isinstance(c, tk.Toplevel)]
            for c in new:
                c.withdraw()
            check(f"dialog {open_it.__name__}", len(new) == tops + 1, said())
            if open_it == w.ask_picture:
                new[-1].box.selection_set(0)
                new[-1].look()
                check("the chosen picture is shown", getattr(new[-1], "picture", None) is not None)
            if open_it == w.ask_text:
                new[-1].box.selection_set(0)
                new[-1].take()
                check("the chosen text is ready to be changed, English first", new[-1].new.get() == texts[0][2] and texts[0][0] == "en", new[-1].new.get())
            for c in new:
                c.destroy()
        w.quit()
        if language == "tr":
            check("Turkish: nothing of the window or the reports is left in English", not [x for x in w.t.missed
                  if " " in x and not x.startswith(("Eleni's Songs", "Second", "Mine"))], sorted(w.t.missed))
    now = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in game.rglob("*") if p.is_file()}
    check("the game's files are as before", before == now, [p.name for p in {**before, **now} if before.get(p) != now.get(p)][:5])


if __name__ == "__main__":
    import r3hd_gui_test  # D-519: windows only on a private desktop
    r3hd_gui_test.private(__file__)
    sys.exit(main())
