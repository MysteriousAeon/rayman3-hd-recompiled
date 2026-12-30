#!/usr/bin/env python3
"""G6-P262 (D-489): the Mod Workshop, a window for the mod kit. A mod without a command line and without editing mod.json.

    r3hd_workshop.py [MOD_FOLDER] [--home HOME] [--game-dir DIR]

New or open a mod folder, add your own voices, effects, music, film subtitles, pictures and texts, look at what is in it, take things out,
check it, use it in the game, save it as a .zip to share. Everything is done by the existing tools (r3hd_modkit, r3hd_mods); this file only
copies the person's files into the mod folder and keeps its list of changes. Show puts the game's own beside yours, Undo takes the last step
back, Check marks the rows a problem is about and names the other mods that change the same things (G6-P268).

G6-P277 (D-506): a .zip or a mod of the game can be opened as a new folder, film subtitles are edited in the window, all texts go out and
come back as one table, a mod can name the mods it needs, and Undo still works after the window was closed.

G6-P292 (D-522): Redo; a new mod can start as a translation, voices, sounds or pictures; and a working folder beside the mod holds what
there is to fill in (tables, subtitle files, folders for recordings, pictures and films), all of which comes into the mod with one button.

Nothing of the person's is deleted: a file that is no longer used goes to the folder "<mod folder> - removed" beside it. The game's files are
only read. A mod for the running game counts from its next start.

The window speaks the language chosen in Settings (English, or Turkish from config/settings/workshop_tr.json).
"""
import argparse
import csv
import filecmp
import hashlib
import io
import json
import os
import queue
import re
import shutil
import struct
import sys
import tempfile
import threading
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_modkit as kit  # noqa: E402
import r3hd_mods as mods  # noqa: E402
from r3hd_tool_words import Words, ui_language  # noqa: E402

FILE_KEYS = ("sound", "image", "hires", "video")
KINDS = {"voice": "Voice", "sound": "Sound", "texture": "Picture", "text": "Text", "subtitle": "Subtitle", "subtitle-line": "New subtitle",
         "subtitle-remove": "Subtitle taken out", "movie": "Film", "glyph": "Letter", "glyph-release": "Letters given up"}
LANGUAGES = {"English": "en", "French": "fr", "Spanish": "es", "Italian": "it", "German": "de"}


# ---------------------------------------------------------------------------------------------------------------
# The mod folder

def slug(text: str) -> str:
    """An id from a name: "Eleni's Songs" -> "eleni-s-songs"."""
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "mod"


def key_of(o: dict) -> tuple:
    """Two changes with the same key are for the same thing of the game: the newer one takes the place."""
    t = o["type"]
    if t == "sound":
        return t, o["name"].lower()
    if t == "voice":
        return t, o["line"].lower(), o["language"]
    if t == "text":
        return t, o["offset"]
    if t == "texture":
        return t, o["entry"].lower(), json.dumps(o.get("bundles", "all"))
    if t in ("subtitle", "subtitle-remove"):
        return "subtitle", o["id"]
    if t == "movie":
        return t, o["name"].lower()
    return t, json.dumps(o, sort_keys=True)


def describe(o: dict) -> tuple:
    """(kind, what, file or text) for the list."""
    t = o["type"]
    what = (o.get("line") and f"{o['line']} ({o['language']})") or o.get("name") or o.get("entry") or o.get("id") or \
        (t == "text" and f"at {o['offset']}") or (t == "subtitle-line" and f"{o['movie']} ({o['language']}) {o['start_ms'] / 1000:.1f} s") or \
        o.get("char") or o.get("level") or ""
    return KINDS.get(t, t), str(what), str(next((o[k] for k in FILE_KEYS if k in o), o.get("text", "")))


class Mod:
    """A mod folder: mod.json and the files it names."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        try:
            self.data = json.loads((self.folder / "mod.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as x:
            raise mods.Refusal("BAD_PACKAGE", f"{self.folder / 'mod.json'}: {x}")
        self.moved = []
        if not isinstance(self.data, dict) or not isinstance(self.data.get("overrides"), list) or \
                not all(isinstance(o, dict) and isinstance(o.get("type"), str) for o in self.data["overrides"]):
            raise mods.Refusal("BAD_PACKAGE", f"{self.folder / 'mod.json'} is not the list of a mod")
        self.steps, self.again = self._read_steps()   # for Undo and Redo: (the list to go to, files moved aside, files put in)

    @classmethod
    def new(cls, folder: Path, name: str, author: str = ""):
        folder = Path(folder)
        if folder.exists() and any(folder.iterdir()):
            raise mods.Refusal("EXISTS", f"{folder} is not empty; choose a new folder")
        folder.mkdir(parents=True, exist_ok=True)
        data = {"format": 1, "id": f"{slug(author)}.{slug(name)}" if author.strip() else slug(name), "name": name.strip() or "My mod",
                "version": "1.0.0", "authors": [author.strip() or "Your name"],
                "target": {"title_id": mods.TITLE_ID, "releases": kit.RELEASES, "min_port_version": kit.PORT_MIN}, "overrides": []}
        (folder / "mod.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return cls(folder)

    @classmethod
    def unpack(cls, files: dict, folder: Path):
        """The checked files of a package as a new mod folder; all of them or none."""
        folder = Path(folder)
        if folder.exists() and any(folder.iterdir()):
            raise mods.Refusal("EXISTS", f"{folder} is not empty; choose a new folder")
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".r3hd-workshop-") as td:
            for rel, data in files.items():
                to = Path(td, "mod", *rel.split("/"))
                to.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(data, bytes):
                    to.write_bytes(data)
                else:   # a film, which is never held in memory
                    with open(to, "wb") as f:
                        data.copy(f)
            cls(Path(td, "mod"))
            if folder.exists():
                folder.rmdir()
            os.replace(Path(td, "mod"), folder)
        return cls(folder)

    @property
    def beside(self) -> Path:
        return self.folder.with_name(self.folder.name + " - removed")

    @property
    def work(self) -> Path:
        return self.folder.with_name(self.folder.name + " - working folder")

    def _digest(self) -> str:
        return hashlib.sha256(json.dumps(self.changes, sort_keys=True).encode()).hexdigest()

    def _read_steps(self) -> tuple:
        """The steps of an earlier time, when the list is still the one they led to and no path leaves the two folders."""
        try:
            kept = json.loads((self.beside / "undo.json").read_text(encoding="utf-8"))
            if kept["list"] != self._digest():
                return [], []
            root, aside = self.folder.resolve(), self.beside.resolve()
            both = [], []
            for steps, rows in zip(both, (kept["steps"], kept.get("again", []))):
                for was, moved, put_in in rows:
                    if not isinstance(json.loads(was), list) or not all(root.joinpath(r).resolve().is_relative_to(root) for r in [*put_in, *(m[0] for m in moved)]) \
                            or not all(aside.joinpath(m[1]).resolve().is_relative_to(aside) for m in moved):
                        return [], []
                    steps.append((was, [(rel, self.beside / a) for rel, a in moved], put_in))
            return both
        except (OSError, ValueError, KeyError, TypeError):
            return [], []

    def _keep_steps(self):
        """Undo after the window was closed. The newest steps, as many as fit in 8 MB; without them only Undo is missing."""
        kept, size = {"steps": [], "again": []}, 0
        for name, steps in (("steps", self.steps), ("again", self.again)):
            for was, moved, put_in in reversed(steps[-50:]):
                size += len(was)
                if size > 8 << 20:
                    break
                kept[name].insert(0, [was, [[rel, a.relative_to(self.beside).as_posix()] for rel, a in moved], list(put_in)])
        try:
            if any(kept.values()) or (self.beside / "undo.json").exists():
                self.beside.mkdir(parents=True, exist_ok=True)
                (self.beside / "undo.json").write_text(json.dumps({"list": self._digest(), **kept}), encoding="utf-8")
        except OSError:
            pass

    def needs(self, ids):
        """The mods that must be turned on before this one."""
        self.data["requires"] = sorted(set(ids))
        if not self.data["requires"]:
            del self.data["requires"]
        self.save()

    @property
    def changes(self) -> list:
        return self.data["overrides"]

    def save(self):
        target = self.data.get("target")
        if isinstance(target, dict) and self.changes:   # the oldest version that knows these kinds of changes
            try:
                need, _ = kit.needed_port(self.data)
                if mods.version_key(need) > mods.version_key(str(target.get("min_port_version", kit.PORT_MIN))):
                    target["min_port_version"] = need
            except (KeyError, TypeError, ValueError, AttributeError):
                pass   # a hand-written list with a mistake: "Check" names it
        tmp = self.folder / "mod.json.tmp"
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, self.folder / "mod.json")

    def describe(self, **about):
        """name, version, description, author"""
        if "author" in about:
            self.data["authors"] = [a.strip() for a in about.pop("author").split(",") if a.strip()] or ["Your name"]
        self.data.update({k: v.strip() for k, v in about.items()})
        if not self.data.get("description"):
            self.data.pop("description", None)
        self.save()

    def _set_aside(self, names):
        """Files no change uses any more go beside the mod folder; the mod manager refuses a package with spare sounds."""
        used = {str(o[k]).lower() for o in self.changes for k in FILE_KEYS if k in o}
        for rel in {n for n in names if n.lower() not in used}:
            src = self.folder.joinpath(*rel.split("/"))
            if not src.is_file() or not src.resolve().is_relative_to(self.folder.resolve()):
                continue
            aside = self.beside.joinpath(*rel.split("/"))
            n = 1
            while aside.exists():
                n += 1
                aside = aside.with_name(f"{src.stem} ({n}){src.suffix}")
            aside.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(src, aside)
            self.moved.append((rel, aside))

    def undo(self) -> bool:
        """The list and the files as they were before the last add or remove. What that step had put in goes beside the folder."""
        return self._go(self.steps, self.again)

    def redo(self) -> bool:
        """The step that Undo took back, once more."""
        return self._go(self.again, self.steps)

    def _go(self, steps, other) -> bool:
        if not steps:
            return False
        before, moved, put_in = steps.pop()
        now, back = json.dumps(self.changes), []
        self.data["overrides"], self.moved = [], []   # a list of its own: what is moved now must not come back below
        self._set_aside([rel for rel in put_in])
        for rel, aside in reversed(moved):
            to = self.folder.joinpath(*rel.split("/"))
            if aside.is_file() and not to.exists():
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(aside, to)
                back.append(rel)
        self.data["overrides"] = json.loads(before)
        other.append((now, self.moved, back))
        self.save()
        self._keep_steps()
        return True

    def missing(self, o: dict) -> list:
        """The files a change names that are not in the folder."""
        return [str(o[k]) for k in FILE_KEYS if k in o and not self.folder.joinpath(*str(o[k]).split("/")).is_file()]

    def add(self, rows: list, files: dict = None, instead=()) -> dict:
        """rows: changes; files: {path in the mod: the person's file}; instead: changes to take out first. {"new", "replaced"}"""
        keys = {key_of(o) for o in rows}
        gone = [o for o in self.changes if key_of(o) in keys or any(o is x for x in instead)]
        old = [str(o[k]) for o in gone for k in FILE_KEYS if k in o]
        with tempfile.TemporaryDirectory(dir=self.folder.parent, prefix=".r3hd-workshop-") as td:   # all are readable before anything changes
            staged = {}
            for rel, src in (files or {}).items():
                staged[rel] = Path(td) / str(len(staged))
                shutil.copyfile(src, staged[rel])
            same = {rel for rel, src in staged.items() if self.folder.joinpath(*rel.split("/")).is_file()
                    and filecmp.cmp(src, self.folder.joinpath(*rel.split("/")), shallow=False)}   # the same file again stays where it is
            place = next((i for i, o in enumerate(self.changes) if any(o is x for x in gone)), len(self.changes))
            was, self.moved = json.dumps(self.changes), []
            before = [o for o in self.changes[:place]]
            after = [o for o in self.changes[place:] if not any(o is x for x in gone)]
            self.data["overrides"] = before + after   # so that a file with the same name is set aside, not written over
            self._set_aside([rel for rel in old if rel not in same])
            for rel, src in staged.items():
                if rel in same:
                    continue
                to = self.folder.joinpath(*rel.split("/"))
                to.parent.mkdir(parents=True, exist_ok=True)
                if to.exists():
                    self._set_aside([rel])
                shutil.move(src, to)
        self.data["overrides"] = before + list(rows) + after
        if len(same) == len(staged) and json.dumps(self.changes) == was:
            return {"new": 0, "replaced": 0}   # everything is in the mod already: no step
        self.steps.append((was, self.moved, [rel for rel in staged if rel not in same]))
        self.again = []
        self.save()
        self._keep_steps()
        replaced = len({key_of(o) for o in gone} & keys)
        return {"new": len(rows) - replaced, "replaced": replaced}

    def remove(self, numbers) -> int:
        gone = [self.changes[i] for i in sorted(set(numbers))]
        was, self.moved = json.dumps(self.changes), []
        self.data["overrides"] = [o for o in self.changes if not any(o is x for x in gone)]
        self._set_aside([str(o[k]) for o in gone for k in FILE_KEYS if k in o])
        self.steps.append((was, self.moved, []))
        self.again = []
        self.save()
        self._keep_steps()
        return len(gone)


# ---------------------------------------------------------------------------------------------------------------
# What the buttons do. Each returns the text for the person.

def _count(r: dict, what: str) -> str:
    if not any(r.values()):
        return "Nothing new."
    return f"{r['new']} {what} added" + (f", {r['replaced']} replaced" if r["replaced"] else "") + "."


def add_recordings(paths, mod: Mod, folder: Path, language: str) -> str:
    """Voices (language) or effects and pieces of music (""): the WAV files of a folder, each named like the game's sound."""
    with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
        listing = Path(td) / "rows.json"
        r = kit.voices(paths, Path(folder), language, listing)
        rows = json.loads(listing.read_text(encoding="utf-8"))
    files = {}
    for o in rows:
        src = Path(folder).joinpath(*o["sound"].split("/")[1:])   # the listing begins with the folder's name
        o["sound"] = f"voices/{language}/{o['line']}.wav" if language else f"sounds/{kit.file_stem(o['name'])}.wav"
        files[o["sound"]] = src
    text = kit.voices_text({**r, "written": None, "missing": {}})
    return (_count(mod.add(rows, files), "recordings") if rows else "Nothing was added.") + "\n\n" + text


def add_recording(paths, mod: Mod, name: str, language: str, wav: Path) -> str:
    """One recording, whatever its file is called, for the game's sound `name`."""
    with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
        shutil.copyfile(wav, Path(td) / f"{kit.file_stem(name)}.wav")
        return add_recordings(paths, mod, Path(td), language)


def add_film(paths, mod: Mod, name: str, bik: Path) -> str:
    media = mods.media
    try:
        notes = media.movie_fits(media.MovieFile(Path(bik), Path(bik).stat().st_size).scan(), media.original_movie(paths["game"], name)[1])
    except media.MediaError as x:
        raise mods.Refusal(x.code, f"{Path(bik).name}: {x.detail}")
    rel = f"movies/{name}.bik"
    mod.add([{"type": "movie", "name": name, "video": rel}], {rel: Path(bik)})
    return "\n".join([f"{name} shows your film."] + [f"  note: {n}" for n in notes])


def add_song(paths, mod: Mod, tracks: list, song: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
        r = kit.music(paths, ",".join(tracks), Path(song), Path(td) / "music")
        rows = json.loads(Path(r["written"]).read_text(encoding="utf-8"))
        done = mod.add(rows, {o["sound"]: Path(td).joinpath(*o["sound"].split("/")) for o in rows})
    text = kit.music_text(r).splitlines()
    return _count(done, "pieces of music") + "\n\n" + "\n".join(x for x in text if not x.startswith(("The pieces:", "Overrides")))


SHOWN_WHEN = "They show when Subtitles is on in the game: Help & Options > Audio."   # the title's own option; a new game starts with it off


def add_subtitles(paths, mod: Mod, movie: str, language: str, srt: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
        r = kit.subtitles(paths, movie, Path(srt), language, Path(td) / "rows.json")
        rows = json.loads((Path(td) / "rows.json").read_text(encoding="utf-8"))
    sub = mods.parse_vs_sub((paths["game"] / mods.SUB_FILE).read_bytes())
    ids = {sid for sid, _ in kit.movie_lines(sub, r["movie"], language)}
    old = [o for o in mod.changes if o["type"] in ("subtitle", "subtitle-remove") and o["id"] in ids
           or o["type"] == "subtitle-line" and (o["movie"].lower(), o["language"]) == (r["movie"].lower(), language)]
    mod.add(rows, instead=old)
    return f"{r['movie']} shows your {r['lines']} lines.\n{SHOWN_WHEN}\n\n" + "\n".join(x for x in kit.subtitles_text(r).splitlines() if not x.startswith("Overrides"))


def film_lines(paths, mod: Mod, movie: str, language: str) -> list:
    """[(start ms, end ms, text)] as the film shows them with this mod."""
    sub, rows = mods.parse_vs_sub((paths["game"] / mods.SUB_FILE).read_bytes()), []
    mine = {o["id"]: o for o in mod.changes if o["type"] in ("subtitle", "subtitle-remove") and "id" in o}
    for sid, i in kit.movie_lines(sub, movie, language):
        o, (start, end) = mine.get(sid, {}), sub["cues"][i][2:4]
        if o.get("type") != "subtitle-remove":
            rows.append((o.get("start_ms", start), o.get("end_ms", end), o["text"] if o else sub["strings"][i].decode("cp1252", "replace")))
    rows += [(o["start_ms"], o["end_ms"], o["text"]) for o in mod.changes
             if o["type"] == "subtitle-line" and (o["movie"].lower(), o["language"]) == (movie.lower(), language)]
    return sorted(rows)


def line_notes(rows: list, seconds: float, recs=None) -> list:
    """For each line what a viewer would stumble over, or ""."""
    out = []
    for i, (start, end, text) in enumerate(rows):
        shown, notes = len(text.replace(kit.LINE_CODE, " ")), []
        if i and start < rows[i - 1][1]:
            notes.append("begins before the last one ends")
        if shown * 1000 > (end - start) * kit.READING_SPEED:
            notes.append(f"too fast to read, needs {shown / kit.READING_SPEED:.1f} s")
        if text.count(kit.LINE_CODE) > 1:
            notes.append("more than two rows")
        if recs and kit.wide_rows([("x", text)], recs):
            notes.append("wider than the picture")
        if start >= seconds * 1000:
            notes.append("after the end of the game's film")
        out.append("; ".join(notes))
    return out


def clock(ms: int) -> str:
    return f"{ms // 60000}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def ms_of(text: str) -> int:
    """1:23.4 or 83,4 -> 83400"""
    m = re.fullmatch(r"\s*(?:(\d+):)?(\d+)(?:[.,](\d{1,3}))?\s*", text)
    if not m or m[1] and int(m[2]) > 59:
        raise mods.Refusal("USAGE", f"{text}: a time like 1:23.4 is expected")
    return (int(m[1] or 0) * 60 + int(m[2])) * 1000 + int((m[3] or "0").ljust(3, "0"))


def use_lines(paths, mod: Mod, movie: str, language: str, rows: list) -> str:
    """The edited lines as the film's subtitles. The game's own lines again: the film's changes are taken out."""
    rows = sorted(rows)
    sub = mods.parse_vs_sub((paths["game"] / mods.SUB_FILE).read_bytes())
    have = kit.movie_lines(sub, movie, language)
    trim = lambda text: kit.LINE_CODE.join(x.strip() for x in text.split(kit.LINE_CODE)).strip()  # noqa: E731 - as a .srt file keeps it
    if [(a, b, trim(x)) for a, b, x in rows] == sorted((*sub["cues"][i][2:4], trim(sub["strings"][i].decode("cp1252", "replace"))) for _, i in have):
        ids = {sid for sid, _ in have}
        gone = [i for i, o in enumerate(mod.changes) if o.get("id") in ids and o["type"] in ("subtitle", "subtitle-remove")
                or o["type"] == "subtitle-line" and (o["movie"].lower(), o["language"]) == (movie.lower(), language)]
        if gone:
            mod.remove(gone)
        return f"{movie} shows the game's own lines."
    if not rows:
        raise mods.Refusal("USAGE", "at least one line must stay")
    with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
        (Path(td) / "lines.srt").write_bytes(kit.srt_text(rows).encode("utf-8"))
        return add_subtitles(paths, mod, movie, language, Path(td) / "lines.srt")


TABLE = ("Place", "Language", "Text of the game", "Your text")


def write_table(to: Path, head, rows):
    with open(to, "w", encoding="utf-8-sig", newline="") as f:   # a spreadsheet program opens it with the right letters
        out = csv.writer(f, delimiter=";")
        out.writerow(head)
        out.writerows(rows)


def save_texts(paths, mod: Mod, to: Path) -> str:
    """Every text of the game in one table, with the mod's own in the last column."""
    mine = {o["offset"]: o["text"] for o in mod.changes if o["type"] == "text"}
    rows = [(at, lang, text, mine.get(at, "")) for lang, at, text in game_texts(paths)]
    write_table(to, TABLE, rows)
    return f"{len(rows)} texts are in {to}. Write yours into the last column, save it as CSV and bring it back with \"Use my table\"."


def use_texts(paths, mod: Mod, source: Path) -> str:
    """The table back into the mod: a filled last column is a change, an empty one is the game's own text."""
    try:
        data = Path(source).read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise mods.Refusal("BAD_TABLE", f"{Path(source).name} is not UTF-8: save it as \"CSV UTF-8\"")
    first = data.split("\n", 1)[0]
    rows = list(csv.reader(io.StringIO(data, newline=""), delimiter=max(";,\t", key=first.count)))
    if not rows or len(rows[0]) < 4 or not all(len(r) >= 4 and r[0].strip().isdigit() for r in rows[1:] if any(r)):
        raise mods.Refusal("BAD_TABLE", f"{Path(source).name} is not the table of texts: four columns with the place first are expected")
    fix = (paths["game"] / "GAMEDATAbin" / "fix.lvl").read_bytes()
    texts, made, listed, strange = {at: text for _, at, text in game_texts(paths)}, {}, set(), 0
    for r in rows[1:]:
        if not any(r):
            continue
        at, theirs, yours = int(r[0]), r[2], r[3]
        if at not in texts or texts[at] != theirs:   # another version of the game, or a cell the spreadsheet program changed
            strange += bool(yours)
            continue
        listed.add(at)
        if yours and yours != theirs:
            made[at] = {"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": at, "slot_sha256": mods.sha256_bytes(mods.text_slot(fix, at)), "text": yours}
    old = [o for o in mod.changes if o["type"] == "text" and o["offset"] in listed]
    if not made and not old:
        return "Nothing was added." + (f"\n\n{strange} rows do not fit the texts of your game and were left out." if strange else "")
    r = mod.add(list(made.values()), instead=old)
    gone = len(old) - r["replaced"]
    return _count(r, "texts") + (f" {gone} are the game's own again." if gone else "") + (
        f"\n\n{strange} rows do not fit the texts of your game and were left out." if strange else "")


def recording_sheet(rows: list, mod: Mod, to: Path) -> str:
    """The game's voices or sounds as a table to record from: name of the file, length, where it is heard, what the mod has."""
    spoken = "line" in rows[0]
    key = "line" if spoken else "name"
    have = {}
    for o in mod.changes:
        if o["type"] == ("voice" if spoken else "sound"):
            have.setdefault(o[key].lower(), []).append(o.get("language", "yes"))
    langs = sorted({c for r in rows for c in r["seconds"]}) if spoken else []
    write_table(to, ["File name", *([f"Seconds {c}" for c in langs] or ["Seconds"]), "Levels", "In your mod"],
                [[(r[key] if spoken else kit.file_stem(r[key])) + ".wav", *([r["seconds"].get(c, "") for c in langs] if spoken else [r["seconds"]]),
                  " ".join(r["levels"]), " ".join(have.get(r[key].lower(), []))] for r in rows])
    return f"{len(rows)} sounds are in {to}."


def picture_file(entry: str) -> str:
    """Where a picture of the game stands in a mod or in a folder of pictures: its own path, as PNG."""
    return "/".join(p for p in entry[:-4].replace(chr(92), "/").split("/") if p not in ("", ".", "..")) + ".png"


def picture_places(paths) -> dict:
    """{picture of the game: the bundles that hold it}, in one pass."""
    places = {}
    for b in mods.all_bundles(paths["game"]):
        for e in mods.bhf_entries(b):
            places.setdefault(e[0].lower(), (e[0], []))[1].append(b.relative_to(paths["game"]).with_suffix("").as_posix())
    return {name: sorted(set(bundles)) for name, bundles in places.values()}


def save_pictures(paths, names: list, folder: Path) -> str:
    """Many pictures of the game at once, each at its own path. A file that is there stays: it may be painted over already."""
    places, new, kept = picture_places(paths), 0, 0
    for name in names:
        to = Path(folder).joinpath(*picture_file(name).split("/"))
        if to.exists():
            kept += 1
            continue
        to.parent.mkdir(parents=True, exist_ok=True)
        mods.cmd_texture_export(paths, name, to, places[name][:1])
        new += 1
    return (f"{new} pictures saved." + (f"\n{kept} files were there already and stay as they are." if kept else "")
            + "\nThey come from your game files: use them to paint over, do not publish them.")


def add_pictures(paths, mod: Mod, folder: Path) -> str:
    """Every PNG of a folder that is named like a picture of the game (its path, or its name alone when only one has it)."""
    places, by_path, by_name = picture_places(paths), {}, {}
    for name in places:
        rel = picture_file(name)[:-4].lower()
        by_path[rel] = name
        by_name.setdefault(rel.rsplit("/", 1)[-1], []).append(name)
    rows, files, instead, faults, taken = [], {}, [], [], {}
    for png in sorted(p for p in Path(folder).rglob("*") if p.suffix.lower() == ".png" and p.is_file()):
        rel = png.relative_to(folder).with_suffix("").as_posix().lower()
        same = [by_path[rel]] if rel in by_path else by_name.get(rel.rsplit("/", 1)[-1], [])
        try:
            if not same:
                raise mods.Refusal("NOT_FOUND", "the game has no picture with this name")
            if len(same) > 1:
                raise mods.Refusal("UNSUPPORTED", "several pictures of the game have this name; put it in a folder as the game does")
            if same[0] in taken:
                raise mods.Refusal("UNSUPPORTED", f"{taken[same[0]]} is for the same picture")
            row, file, _ = picture_row(paths, same[0], png, places[same[0]])
        except mods.Refusal as x:
            faults.append(f"{png.relative_to(folder).as_posix()}: {x.detail}")
            continue
        taken[same[0]] = png.relative_to(folder).as_posix()
        rows.append(row)
        files[file] = png
        instead += [o for o in mod.changes if o["type"] == "texture" and o["entry"].lower() == same[0].lower()]
    said = _count(mod.add(rows, files, instead), "pictures") if rows else "Nothing was added."
    return said + ("\n\nNot used:\n" + "\n".join("- " + x for x in faults) if faults else "")


# The working folder: what there is to fill in for a kind of mod, beside the mod itself.
PARTS = {"texts": "Texts", "subtitles": "Film subtitles", "voices": "Voices", "sounds": "Sounds", "pictures": "Pictures", "films": "Films"}
TEMPLATES = {"An empty mod": (), "A translation": ("texts", "subtitles"), "Voices": ("voices", "subtitles"), "Sounds": ("sounds",), "Pictures": ("pictures",)}


def voice_folder(language: str) -> str:
    return f"voices {language}"


def make_work(paths, mod: Mod, parts, language: str) -> str:
    """Tables, subtitle files and folders to fill in. What is there already stays: it may be changed."""
    work, made, kept = mod.work, [], 0

    def table(name, write):
        nonlocal kept
        if (work / name).exists():
            kept += 1
        else:
            write(work / name)
            made.append(name)
    work.mkdir(parents=True, exist_ok=True)
    if "texts" in parts:
        table("texts.csv", lambda to: save_texts(paths, mod, to))
    if "subtitles" in parts:
        (work / "subtitles").mkdir(exist_ok=True)
        for film in mods.media.MOVIES:
            if film not in mods.SUB_NO_LINES:
                rows = film_lines(paths, mod, film, language)
                if rows:
                    table(f"subtitles/{film}-{language}.srt", lambda to: to.write_bytes(kit.srt_text(rows).encode("utf-8")))
    if "voices" in parts:
        (work / voice_folder(language)).mkdir(exist_ok=True)
        table("voices.csv", lambda to: recording_sheet(mods.media.list_voices(paths["game"], ""), mod, to))
    if "sounds" in parts:
        (work / "sounds").mkdir(exist_ok=True)
        table("sounds.csv", lambda to: recording_sheet(mods.media.list_sounds(paths["game"], ""), mod, to))
    for name in ("pictures", "films"):
        if name in parts:
            (work / name).mkdir(exist_ok=True)
    say = {"texts": "texts.csv: write yours into the last column and save it as CSV UTF-8.",
           "subtitles": "subtitles: change the .srt files with any text editor or subtitle program.",
           "voices": f"{voice_folder(language)}: put your WAV files here, named as in voices.csv.",
           "sounds": "sounds: put your WAV files here, named as in sounds.csv.",
           "pictures": "pictures: put PNG pictures here. \"A picture...\" saves those of the game, many at once.",
           "films": "films: put .bik films here, named like the game's film."}
    return "\n".join([f"The working folder is {work}.", *(say[p] for p in PARTS if p in parts), "Then choose \"Bring in my files\"."]
                     + ([f"{kept} files were there already and stay as they are."] if kept else []))


def bring_in(paths, mod: Mod) -> str:
    """Everything of the working folder that is new or changed. A part with a mistake is named; the others still come in."""
    work, said = mod.work, []
    if not work.is_dir():
        raise mods.Refusal("NOT_FOUND", f"there is no folder {work}")

    def part(name, do):
        try:
            text = do()
        except mods.Refusal as x:
            text = f"This did not work: {x.detail}"
        if text:
            said.append(name + ":\n" + text)
    if (work / "texts.csv").is_file():
        part("Texts", lambda: use_texts(paths, mod, work / "texts.csv"))
    films = {n.lower(): n for n in mods.media.MOVIES}

    def lines(srt):
        film, _, language = srt.stem.rpartition("-")
        if film.lower() not in films or language not in LANGUAGES.values():
            raise mods.Refusal("NOT_FOUND", f"{srt.name}: a name like {mods.media.MOVIES[0]}-en.srt is expected")
        film = films[film.lower()]
        rows = sorted(kit.read_srt(srt.read_bytes()))
        there = kit.read_srt(kit.srt_text(film_lines(paths, mod, film, language)).encode("utf-8"))
        return "" if rows == sorted(there) else use_lines(paths, mod, film, language, rows)
    for srt in sorted((work / "subtitles").glob("*.srt")):
        part("Film subtitles", lambda: lines(srt))
    for language in LANGUAGES.values():
        folder = work / voice_folder(language)
        if any(folder.rglob("*.wav")):
            part("Voices", lambda: add_recordings(paths, mod, folder, language))
    if any((work / "sounds").rglob("*.wav")):
        part("Sounds", lambda: add_recordings(paths, mod, work / "sounds", ""))
    if any((work / "pictures").rglob("*.png")):
        part("Pictures", lambda: add_pictures(paths, mod, work / "pictures"))

    def one_film(bik):
        name = films.get(bik.stem.lower())
        if not name:
            raise mods.Refusal("NOT_FOUND", f"{bik.name}: the game has no film with this name")
        had = len(mod.steps)
        text = add_film(paths, mod, name, bik)
        return text if len(mod.steps) > had else ""
    for bik in sorted((work / "films").glob("*.bik")):
        part("Films", lambda: one_film(bik))
    return "\n\n".join(said) or "Nothing new."


def add_picture(paths, mod: Mod, entry: str, png: Path) -> str:
    row, rel, info = picture_row(paths, entry, png)
    mod.add([row], {rel: Path(png)}, [o for o in mod.changes if o["type"] == "texture" and o["entry"].lower() == entry.lower()])
    times = info["times"]
    return f"{entry} is your picture now" + (f", {times} times as large as the game's." if times > 1 else ".") + f" It is in {info['places']} places of the game."


def picture_row(paths, entry: str, png: Path, bundles="all") -> tuple:
    """(the change, its file in the mod, {"times", "places"})"""
    info = mods.cmd_texture_info(paths, entry, bundles)["bundles"]
    sizes = sorted({(b["width"], b["height"]) for b in info})
    data = Path(png).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 24:
        raise mods.Refusal("BAD_IMAGE", f"{Path(png).name} is not a PNG picture")
    size = struct.unpack(">II", data[16:24])
    if not sizes:
        raise mods.Refusal("NOT_FOUND", f"the game has no picture {entry}")
    if len(sizes) > 1:
        raise mods.Refusal("UNSUPPORTED", f"{entry} has several sizes in the game; MODDING.md, \"bundles\", shows how to choose one")
    w, h = sizes[0]
    times = next((k for k in (1, 2, 4, 8) if size == (w * k, h * k)), None)
    if times is None:
        raise mods.Refusal("BAD_IMAGE", f"your picture is {size[0]} x {size[1]}. It must be {w} x {h}, or 2, 4 or 8 times that")
    rel = "textures/" + picture_file(entry)
    row = {"type": "texture", "entry": entry, "bundles": "all", "image": rel} if times == 1 else {"type": "texture", "entry": entry, "hires": rel}
    return row, rel, {"times": times, "places": len(info)}


def add_text(paths, mod: Mod, offset: int, new: str) -> str:
    fix = (paths["game"] / "GAMEDATAbin" / "fix.lvl").read_bytes()
    slot = mods.text_slot(fix, offset)
    row = {"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": offset, "slot_sha256": mods.sha256_bytes(slot), "text": new}
    return _count(mod.add([row]), "text")


def game_texts(paths) -> list:
    """[(language, offset, text)] of the game's own texts a mod can change, each place once."""
    fix, out, seen = (paths["game"] / "GAMEDATAbin" / "fix.lvl").read_bytes(), [], set()
    for lang, (base, n) in kit.text_tables(fix).items():
        for v in struct.unpack_from(f">{n}I", fix, base):
            at = v + mods.REF_BIAS
            if v and at not in seen and fix[at]:
                seen.add(at)
                try:
                    mods.text_slot(fix, at)
                except mods.Refusal:   # a few cannot be changed (control characters, a text inside another): not offered
                    continue
                out.append((lang, at, fix[at:fix.index(b"\0", at)].decode("latin1")))
    return sorted(out, key=lambda t: t[0] != "en")   # English first; the order of the game otherwise


def game_pictures(paths) -> list:
    return sorted({e[0] for b in mods.all_bundles(paths["game"]) for e in mods.bhf_entries(b)}, key=str.lower)


def check(paths, mod: Mod) -> str:
    if not mod.changes:
        raise mods.Refusal("EMPTY", "there is nothing in the mod yet")
    r = mods.cmd_validate(paths, mod.folder)
    return f"This mod works: {r['overrides']} changes in {r['files']} files.\n\n" + kit.inspect_text(kit.inspect(paths, [mod.folder])) + meets_text(meets(paths, mod))


def rows_of(mod: Mod, detail: str) -> list:
    """The rows a refusal is about: named by number (overrides[3]), or by what they change."""
    rows = {int(n) for n in re.findall(r"overrides\[(\d+)\]", detail)}
    if not rows:
        low = detail.lower()
        for i, o in enumerate(mod.changes):
            names = [str(o.get(k, "")) for k in ("line", "name", "entry", "id", *FILE_KEYS)] + ([str(o["offset"])] if o["type"] == "text" and "offset" in o else [])
            if any(len(n) > 3 and n.lower() in low for n in names):
                rows.add(i)
    return sorted(i for i in rows if i < len(mod.changes))


def in_words(mod: Mod, detail: str) -> str:
    """overrides[3] as the person sees it in the list."""
    def row(m):
        i = int(m[1])
        return f"row {i + 1} ({', '.join(describe(mod.changes[i])[:2])})" if i < len(mod.changes) else m[0]
    return re.sub(r"overrides\[(\d+)\]", row, detail)


def meets(paths, mod: Mod) -> dict:
    """The mods that are turned on and change the same things. {"on": how many others, "first": [...] win over this one, "after": [...] lose, "left_out"}"""
    state = mods.load_state(paths)["mods"]
    mod_id = mod.data.get("id")
    order = [(e["id"], mod.folder if e["id"] == mod_id else mods.installed_dir(paths, e["id"])) for e in state if e["enabled"] or e["id"] == mod_id]
    if mod_id not in [i for i, _ in order]:
        order.append((mod_id, mod.folder))   # a new mod comes last, as "Use in the game" puts it
    if len(order) == 1:
        return {"on": 0, "first": [], "after": []}
    r = kit.inspect(paths, [p for _, p in order])
    names = {m["id"]: m.get("name", m["id"]) for m in r["mods"] if "id" in m}
    row = lambda other, c: {"id": other, "name": names.get(other, other), "changes": c["changes"], "example": c["example"], "whole": "left out whole" in c["result"]}  # noqa: E731
    return {"on": len(order) - 1, "first": [row(c["loses_to"], c) for c in r["conflicts"] if c["mod"] == mod_id],
            "after": [row(c["mod"], c) for c in r["conflicts"] if c["loses_to"] == mod_id]}


def meets_text(m: dict) -> str:
    if not m["on"]:
        return ""
    lines = [f"  {x['name']} comes first in the list of mods, so the game uses its version of {x['changes']} things (such as {x['example']})."
             + (" This mod is then left out whole." if x["whole"] else "") for x in m["first"]]
    lines += [f"  This mod comes before {x['name']}: the game uses yours of {x['changes']} things (such as {x['example']})." for x in m["after"]]
    return "\n\n" + (f"With the {m['on']} other mods that are turned on:\n" + "\n".join(lines) if lines else
                     f"It changes nothing that your {m['on']} other mods change.")


def next_version(v: str) -> str:
    n = [int(x) for x in re.findall(r"\d+", v)[:3]]
    return ".".join(map(str, (n + [0, 0, 0])[:2] + [(n + [0, 0, 0])[2] + 1]))


def compare(paths, mod: Mod, o: dict) -> dict:
    """The game's own and yours, side by side: {"what", "game", "yours": a text or the bytes of a PNG or None, "file": yours to open, "facts"}"""
    kind, what, _ = describe(o)
    out = {"kind": kind, "what": what, "game": None, "yours": None, "file": next((mod.folder.joinpath(*str(o[k]).split("/")) for k in FILE_KEYS if k in o), None), "facts": []}
    if mod.missing(o):
        out["facts"].append(f"{', '.join(mod.missing(o))} is missing in the mod's folder.")
    t = o["type"]
    if t == "texture":
        with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
            r = mods.cmd_texture_export(paths, o["entry"], Path(td) / "game.png")
            out["game"] = (Path(td) / "game.png").read_bytes()
        out["facts"].append(f"In the game: {r['width']} x {r['height']}")
        if out["file"].is_file() and out["file"].suffix.lower() == ".png":
            out["yours"] = out["file"].read_bytes()
            out["facts"].append("Yours: {} x {}".format(*struct.unpack(">II", out["yours"][16:24])))
    elif t == "text":
        fix = (paths["game"] / "GAMEDATAbin" / "fix.lvl").read_bytes()
        out["game"], out["yours"] = fix[o["offset"]:fix.index(b"\0", o["offset"])].decode("latin1"), o["text"]
    elif t in ("subtitle", "subtitle-remove", "subtitle-line"):
        sub = mods.parse_vs_sub((paths["game"] / mods.SUB_FILE).read_bytes())
        out["yours"] = o.get("text", "")
        out["yours"] = out["yours"].replace(kit.LINE_CODE, "\n")
        if o.get("id") in sub["ids"]:
            out["game"] = sub["strings"][sub["ids"][o["id"]]].decode("cp1252", "replace").replace(kit.LINE_CODE, "\n")
        out["facts"] += [f"From {o['start_ms'] / 1000:.1f} s to {o['end_ms'] / 1000:.1f} s"] if "start_ms" in o else []
    elif t in ("voice", "sound"):
        rows = mods.media.list_voices(paths["game"], o["line"]) if t == "voice" else mods.media.list_sounds(paths["game"], o["name"])
        r = next((r for r in rows if r.get("line", r.get("name", "")).lower() == what.split(" (")[0].lower()), None)
        if r:
            s = r["seconds"].get(o["language"]) if t == "voice" else r["seconds"]
            out["facts"] += ([f"In the game: {s:.1f} s"] if s else []) + [f"Heard in {', '.join(r['levels'][:8])}" + (" ..." if len(r["levels"]) > 8 else "")]
        if out["file"].is_file():
            rate, channels, data = wav_facts(out["file"])
            out["facts"].append(f"Yours: {data / (2 * channels * rate):.1f} s, {rate} Hz" + (", stereo" if channels == 2 else ""))
    return out


def wav_facts(path: Path) -> tuple:
    import wave
    with wave.open(str(path), "rb") as w:
        return w.getframerate(), w.getnchannels(), w.getnframes() * w.getnchannels() * w.getsampwidth()


def version_taken(to: Path, mod: Mod) -> bool:
    """True when the .zip there is this mod in this very version, but with other content: two different files would carry one version."""
    try:
        files = mods.read_package(Path(to))
        there = json.loads(files["mod.json"])
        return (there.get("id"), there.get("version")) == (mod.data.get("id"), mod.data.get("version")) and \
            {k: mods.member_sha256(v) for k, v in files.items()} != {k: mods.member_sha256(v) for k, v in mods.read_package(mod.folder).items()}
    except (mods.Refusal, OSError, ValueError, KeyError, AttributeError):
        return False


def use_in_game(paths, mod: Mod, replace=False) -> dict:
    import r3hd_level_editor_core as core
    if not mod.changes:
        raise mods.Refusal("EMPTY", "there is nothing in the mod yet")
    r = core.import_mod(mod.folder, paths, replace=replace)
    if r["ok"]:
        r["meets"] = meets(paths, mod)
    return r


# ---------------------------------------------------------------------------------------------------------------
# The window

class Workshop:
    def __init__(self, root, paths, folder=None, now=False, language="en"):
        import tkinter as tk
        from tkinter import ttk as plain
        self.t = t = Words(language)

        class ttk:   # tkinter's own widgets; the text of a new one is translated
            def __getattr__(self, name):
                make = getattr(plain, name)
                return lambda *a, **k: make(*a, **{x: t(v) if x == "text" else v for x, v in k.items()})
        ttk = ttk()
        self.languages = {t(k): v for k, v in LANGUAGES.items()}
        self.tk, self.ttk, self.root, self.paths, self.now = tk, ttk, root, paths, now   # now: tests wait for each job
        self.mod, self.used, self.jobs, self.busy, self.cache, self.small = None, set(), queue.Queue(), False, {}, queue.Queue()
        root.title(t("Rayman 3 HD Recompiled - Mod Workshop"))
        root.minsize(760, 560)
        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        ttk.Button(top, text="New mod...", command=self.ask_new).pack(side="left")
        ttk.Button(top, text="Open mod...", command=self.ask_open).pack(side="left", padx=4)
        self.work_button = ttk.Button(top, text="Working folder...", command=self.ask_work)
        self.work_button.pack(side="left")
        self.where = ttk.Label(top, text="Make a new mod, or open the folder of one.")
        self.where.pack(side="left", padx=8)
        about = ttk.Frame(root, padding=(8, 0))
        about.pack(fill="x")
        self.about = {}
        for i, (k, label) in enumerate((("name", "Name"), ("author", "Author"), ("version", "Version"), ("description", "What it does"))):
            ttk.Label(about, text=label).grid(row=i // 2, column=i % 2 * 2, sticky="w", padx=(0 if i % 2 == 0 else 10, 6), pady=2)
            self.about[k] = tk.StringVar()
            e = ttk.Entry(about, textvariable=self.about[k])
            e.grid(row=i // 2, column=i % 2 * 2 + 1, sticky="ew", pady=2)
            e.bind("<FocusOut>", lambda _e: self.keep_about())
            e.bind("<Return>", lambda _e: self.keep_about())
        self.needs = ttk.Button(about, text="Needs no other mod", command=self.ask_needs)
        self.needs.grid(row=2, column=1, sticky="w", pady=2)
        about.columnconfigure(1, weight=1)
        about.columnconfigure(3, weight=2)
        self.bottom = ttk.Frame(root, padding=8)
        self.bottom.pack(side="bottom", fill="x")
        self.buttons = [ttk.Button(self.bottom, text=x, command=c) for x, c in (("Check", self.cmd_check), ("Use in the game", self.cmd_use),
                                                                               ("Save as .zip...", self.ask_zip), ("Open folder", self.open_folder))]
        for b in self.buttons:
            b.pack(side="left", padx=(0, 4))
        self.status = ttk.Label(self.bottom, text="")
        self.status.pack(side="left", padx=8)
        self.out = tk.Text(root, height=11, wrap="word", state="disabled", font="TkDefaultFont", padx=6, pady=4)
        self.out.pack(side="bottom", fill="x", padx=8)
        mid = ttk.Frame(root, padding=8)
        mid.pack(fill="both", expand=True)
        side = ttk.Frame(mid)
        side.pack(side="right", fill="y", padx=(8, 0))
        ttk.Label(side, text="Add").pack(anchor="w")
        for x, c in (("Voices...", self.ask_voices), ("Sounds...", self.ask_sounds), ("A song...", self.ask_song),
                     ("A film...", self.ask_film), ("Film subtitles...", self.ask_subtitles), ("A picture...", self.ask_picture), ("A text...", self.ask_text)):
            self.buttons.append(ttk.Button(side, text=x, command=c, width=24))
            self.buttons[-1].pack(pady=2)
        self.buttons.append(self.work_button)
        for x, c in (("Take out", self.cmd_remove), ("Show...", self.cmd_show)):
            self.buttons.append(ttk.Button(side, text=x, command=c, width=24))
            self.buttons[-1].pack(side="bottom", pady=2)
        back = ttk.Frame(side)
        back.pack(side="bottom", fill="x", pady=2)
        self.undo_button, self.redo_button = (ttk.Button(back, text=x, command=c, width=10) for x, c in (("Undo", self.cmd_undo), ("Redo", self.cmd_redo)))
        self.buttons += [self.undo_button, self.redo_button]
        self.undo_button.pack(side="left", fill="x", expand=True, padx=(0, 2))
        self.redo_button.pack(side="left", fill="x", expand=True, padx=(2, 0))
        self.list = ttk.Treeview(mid, columns=("kind", "what", "file"), show="headings", selectmode="extended")
        for c, x, w in (("kind", "Kind", 110), ("what", "In the game", 230), ("file", "Yours", 230)):
            self.list.heading(c, text=t(x), anchor="w")
            self.list.column(c, width=w)
        bar = ttk.Scrollbar(mid, command=self.list.yview)
        self.list.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.list.pack(side="left", fill="both", expand=True)
        self.list.bind("<Delete>", lambda _e: self.cmd_remove())
        self.list.bind("<Control-z>", lambda _e: self.cmd_undo())
        self.list.bind("<Control-y>", lambda _e: self.cmd_redo())
        self.list.bind("<Double-1>", lambda e: self.list.identify_row(e.y) and self.cmd_show())
        self.list.bind("<Return>", lambda _e: self.cmd_show())
        self.list.tag_configure("missing", foreground="#b00020")
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.show()
        if folder:
            self.open(folder)
        root.after(80, self.poll)

    # -- work that may take a while runs beside the window ----------------------------------------------------------
    def run(self, label, work, done=None):
        """work() in a thread; its text (or done(result)) in the window. A refusal is shown in plain words."""
        if self.busy:
            return
        self.busy = True
        self.status.config(text=self.t(label))
        self.enable()

        def job():
            try:
                self.jobs.put((done or self.say, work()))
            except mods.Refusal as x:
                self.jobs.put((self.fault, x))
            except OSError as x:
                self.jobs.put((self.say, f"This did not work: {x.strerror or x} ({x.filename or ''})"))
            except Exception as x:  # noqa: BLE001 - the window must stay usable
                self.jobs.put((self.say, f"This did not work ({type(x).__name__}: {x}). Nothing else was changed."))
        if self.now:
            job()
            self.finish()
        else:
            threading.Thread(target=job, daemon=True).start()

    def finish(self):
        try:
            done, result = self.jobs.get_nowait()
        except queue.Empty:
            return
        self.busy = False
        self.status.config(text="")
        self.show()
        done(result)

    def aside(self, work, then):
        """Something small to look at while a dialog stays usable; a failure shows nothing."""
        def job():
            try:
                r = work()
            except (mods.Refusal, OSError, ValueError):
                r = None
            self.small.put((then, r))
        if self.now:
            job()
            self.look()
        else:
            threading.Thread(target=job, daemon=True).start()

    def look(self):
        while not self.small.empty():
            then, r = self.small.get_nowait()
            try:
                then(r)
            except self.tk.TclError:
                pass   # its dialog was closed

    def poll(self):
        self.finish()
        self.look()
        self.root.after(80, self.poll)

    def quit(self):
        if self.busy:   # never in the middle of writing a mod
            self.status.config(text=self.t("One moment, this is still being finished..."))
            return
        self.keep_about()
        self.root.destroy()

    # -- what is shown ----------------------------------------------------------------------------------------------
    def say(self, text):
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        self.out.insert("end", self.t(text))
        self.out.config(state="disabled")

    def fault(self, x):
        """A refusal, with the rows it is about marked in the list."""
        rows = rows_of(self.mod, x.detail) if self.mod else []
        self.say(f"This did not work: {in_words(self.mod, x.detail) if self.mod else x.detail}")
        if rows:
            self.list.selection_set([str(i) for i in rows])
            self.list.see(str(rows[0]))

    def enable(self):
        for b in self.buttons:
            b.config(state="normal" if self.mod and not self.busy else "disabled")
        self.needs.config(state=self.buttons[0]["state"])
        if not (self.mod and self.mod.steps):
            self.undo_button.config(state="disabled")
        if not (self.mod and self.mod.again):
            self.redo_button.config(state="disabled")

    def show(self):
        self.list.delete(*self.list.get_children())
        if self.mod:
            self.where.config(text=str(self.mod.folder))
            for i, o in enumerate(self.mod.changes):
                gone = self.mod.missing(o)
                file = self.t(f"{describe(o)[2]} (missing)") if gone else describe(o)[2]
                self.list.insert("", "end", iid=str(i), tags=("missing",) if gone else (), values=(self.t(describe(o)[0]), self.t.line(describe(o)[1], False), file))
            d = self.mod.data
            for k, v in (("name", d.get("name", "")), ("version", d.get("version", "")), ("description", d.get("description", "")),
                         ("author", ", ".join(map(str, d.get("authors") or [])))):
                self.about[k].set(v)
            n = len(d.get("requires") or [])
            self.needs.config(text=self.t(f"Needs {n} other mods" if n else "Needs no other mod"))
        self.enable()

    def keep_about(self):
        if self.mod and not self.busy:
            now = {k: v.get() for k, v in self.about.items()}
            d = self.mod.data
            if now != {"name": d.get("name", ""), "version": d.get("version", ""), "description": d.get("description", ""),
                       "author": ", ".join(map(str, d.get("authors") or []))}:
                try:
                    self.mod.describe(**now)
                except OSError as x:
                    self.say(f"This did not work: {x}")

    def open(self, folder):
        try:
            self.keep_about()
            self.mod = Mod(folder)
            self.say(f"{len(self.mod.changes)} changes." if self.mod.changes else "Empty. Add something on the right.")
        except mods.Refusal as x:
            self.say(f"This did not work: {x.detail}")
        self.show()

    # -- buttons ----------------------------------------------------------------------------------------------------
    def dialog(self, title):
        w = self.tk.Toplevel(self.root)
        w.title(self.t(title))
        w.transient(self.root)
        f = self.ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        w.bind("<Escape>", lambda _e: w.destroy())
        return w, f

    def ask_folder(self, title):
        from tkinter import filedialog
        d = filedialog.askdirectory(parent=self.root, title=self.t(title))
        return Path(d) if d else None

    def ask_file(self, title, ext, what):
        from tkinter import filedialog
        f = filedialog.askopenfilename(parent=self.root, title=self.t(title), filetypes=[(self.t(what), "*" + ext)])
        return Path(f) if f else None

    def ask_save(self, name, ext):
        from tkinter import filedialog
        f = filedialog.asksaveasfilename(parent=self.root, defaultextension=ext, initialfile=name)
        return Path(f) if f else None

    def ask_new(self):
        w, f = self.dialog("New mod")
        name, author = self.tk.StringVar(), self.tk.StringVar()
        for i, (x, v) in enumerate((("Name of the mod", name), ("Your name", author))):
            self.ttk.Label(f, text=x).grid(row=i, column=0, sticky="w", pady=2)
            e = self.ttk.Entry(f, textvariable=v, width=40)
            e.grid(row=i, column=1, padx=6)
            if i == 0:
                e.focus_set()
        kinds = {self.t(k): v for k, v in TEMPLATES.items()}
        kind, lang = self.tk.StringVar(value=next(iter(kinds))), self.tk.StringVar(value=next(iter(self.languages)))
        for i, (x, v, values) in enumerate((("Start with", kind, kinds), ("Language in the game that you replace", lang, self.languages))):
            self.ttk.Label(f, text=x).grid(row=2 + i, column=0, sticky="w", pady=2)
            self.ttk.Combobox(f, values=list(values), textvariable=v, state="readonly").grid(row=2 + i, column=1, sticky="ew", padx=6)

        def go():
            parent = name.get().strip() and self.ask_folder("Where should the mod's folder be made?")
            if parent:
                w.destroy()
                self.new(parent / re.sub(r'[<>:"/\\|?*]', "", name.get()).strip(" ."), name.get(), author.get(), kinds[kind.get()], self.languages[lang.get()])
        self.ttk.Button(f, text="Choose where...", command=go).grid(row=4, column=1, sticky="e", pady=6)

    def new(self, folder, name, author, parts=(), language="en"):
        try:
            Mod.new(folder, name, author)
        except (mods.Refusal, OSError) as x:
            self.say(f"This did not work: {getattr(x, 'detail', x)}")
            return
        self.open(folder)
        if parts:
            self.run("Making the working folder...", lambda: make_work(self.paths, self.mod, parts, language))

    def ask_work(self):
        """Tick what to work on; bring in what is new."""
        w, f = self.dialog("Working folder")
        self.ttk.Label(f, wraplength=460, text="A folder beside the mod with all there is to fill in: tables, subtitle files, and places for recordings, pictures and films. "
                       "Work on them with your own programs, then bring everything in at once, as often as you like.").pack(anchor="w", pady=(0, 6))
        w.ticks, lang = {}, self.tk.StringVar(value=next(iter(self.languages)))
        for k, label in PARTS.items():
            w.ticks[k] = self.tk.BooleanVar(value=False)
            self.tk.Checkbutton(f, text=self.t(label), variable=w.ticks[k]).pack(anchor="w")
        row = self.ttk.Frame(f)
        row.pack(fill="x", pady=6)
        self.ttk.Label(row, text="Language in the game that you replace").pack(side="left")
        self.ttk.Combobox(row, values=list(self.languages), textvariable=lang, state="readonly", width=12).pack(side="left", padx=6)
        end = self.ttk.Frame(f)
        end.pack(fill="x")

        def make():
            parts = [k for k, v in w.ticks.items() if v.get()]
            if parts:
                code = self.languages[lang.get()]
                w.destroy()
                self.run("Making the working folder...", lambda: make_work(self.paths, self.mod, parts, code))

        def bring():
            w.destroy()
            self.run("Bringing in your files...", lambda: bring_in(self.paths, self.mod))
        w.make, w.bring = make, bring
        self.ttk.Button(end, text="Prepare the ticked", command=make).pack(side="left")
        there = "normal" if self.mod.work.is_dir() else "disabled"
        self.ttk.Button(end, text="Bring in my files", command=bring, state=there).pack(side="right")
        self.ttk.Button(end, text="Open folder", command=lambda: self.open_path(self.mod.work), state=there).pack(side="right", padx=4)

    def ask_open(self):
        w, f = self.dialog("Open mod")
        self.ttk.Label(f, wraplength=460, text="A .zip and a mod of the game are opened as a copy in a new folder; the original stays as it is. "
                       "Ask its author before you share a changed copy.").pack(anchor="w", pady=(0, 6))

        def folder():
            d = self.ask_folder("The folder of a mod (it holds mod.json)")
            if d:
                w.destroy()
                self.open(d)

        def package():
            z = self.ask_file("The .zip of a mod", ".zip", "Mod")
            if z:
                w.destroy()
                self.copy_of(lambda: mods.read_package(z), z.stem)
        self.ttk.Button(f, text="A mod folder...", command=folder, width=40).pack(pady=2)
        self.ttk.Button(f, text="A .zip file...", command=package, width=40).pack(pady=2)
        there = self.installed()
        if there:
            which = self.tk.StringVar(value=next(iter(there)))
            self.ttk.Label(f, text="One of the game's mods").pack(anchor="w", pady=(8, 2))
            self.ttk.Combobox(f, values=list(there), textvariable=which, state="readonly", width=50).pack(fill="x")

            def installed():
                mod_id = there[which.get()]
                w.destroy()
                self.copy_of(lambda: mods.load_installed(self.paths, mod_id), mod_id)
            self.ttk.Button(f, text="Open a copy...", command=installed).pack(anchor="e", pady=4)

    def installed(self) -> dict:
        """{shown name: id} of the mods in the game"""
        out = {}
        try:
            for e in mods.load_state(self.paths)["mods"]:
                try:
                    name = json.loads((mods.installed_dir(self.paths, e["id"]) / "mod.json").read_text(encoding="utf-8")).get("name", e["id"])
                except (OSError, ValueError, AttributeError):
                    name = e["id"]
                out[f"{name} ({e['id']})"] = e["id"]
        except mods.Refusal:
            pass
        return out

    def copy_of(self, read, name, parent=None):
        parent = parent or self.ask_folder("Where should the mod's folder be made?")
        if not parent:
            return
        to, n = Path(parent) / name, 1
        while to.exists():
            n += 1
            to = Path(parent) / f"{name} ({n})"
        self.keep_about()

        def done(mod):
            self.mod = mod
            self.show()
            self.say(f"{len(mod.changes)} changes. This is a copy in {mod.folder}.")
        self.run("Opening the copy...", lambda: Mod.unpack(read(), to), done)

    def ask_needs(self):
        """Mods that must be turned on for this one, from those in the game and those it already names."""
        there = {v: k for k, v in self.installed().items() if v != self.mod.data.get("id")}
        now = [str(x) for x in self.mod.data.get("requires") or []]
        for x in now:
            there.setdefault(x, x)
        w, f = self.dialog("Needs other mods")
        self.ttk.Label(f, wraplength=460, text="Tick the mods this one cannot do without, such as the letters of a translation. The game then leaves "
                       "it out while one of them is missing." if there else "There is no other mod in the game.").pack(anchor="w", pady=(0, 6))
        w.ticks = {}
        for i, name in sorted(there.items(), key=lambda x: x[1].lower())[:32]:
            w.ticks[i] = self.tk.BooleanVar(value=i in now)
            self.tk.Checkbutton(f, text=name, variable=w.ticks[i]).pack(anchor="w")

        def go():
            self.mod.needs(i for i, v in w.ticks.items() if v.get())
            w.destroy()
            self.show()
        w.go = go
        self.ttk.Button(f, text="Use", command=go).pack(anchor="e", pady=(6, 0))

    def ask_voices(self):
        self.once("voices", "Reading the game's voices...", lambda: mods.media.list_voices(self.paths["game"], ""), self.ask_recordings)

    def ask_sounds(self):
        self.once("sounds", "Reading the game's sounds...", lambda: mods.media.list_sounds(self.paths["game"], ""), self.ask_recordings)

    def ask_recordings(self, rows):
        """One WAV for one sound of the game, or a folder of files that have the game's names."""
        spoken = bool(rows) and "line" in rows[0]
        name = "line" if spoken else "name"

        def label(r):
            s = r["seconds"]
            how = f"{s.get('en', next(iter(s.values()))):.1f} s" if spoken else f"{s:.1f} s{', stereo' if r['channels'] == 2 else ''}"
            return f"{r[name]}    {how}    {', '.join(r['levels'][:6])}{' ...' if len(r['levels']) > 6 else ''}"
        w, below, chosen = self.picker(
            "Voices" if spoken else "Sounds", "Search for a name or a level (intro_15). Choose one and give it your recording (WAV, 16-bit"
            + (", mono" if spoken else "") + "), or take a whole folder of WAV files that have these names.", rows, label)
        lang = self.tk.StringVar(value=next(iter(self.languages)))
        if spoken:
            self.ttk.Label(below, text="Heard in").pack(side="left")
            self.ttk.Combobox(below, values=list(self.languages), textvariable=lang, state="readonly", width=10).pack(side="left", padx=6)

        def code():
            return self.languages[lang.get()] if spoken else ""

        def one():
            got = chosen()
            wav = got and self.ask_file("Your recording", ".wav", "WAV, 16-bit")
            if wav:
                c = code()
                w.destroy()
                self.run("Reading the recording...", lambda: add_recording(self.paths, self.mod, got[0][name], c, wav))

        def many():
            d = self.ask_folder("The folder with your recordings")
            if d:
                c = code()
                w.destroy()
                self.recordings(d, c)
        self.ttk.Button(below, text="Use my recording...", command=one).pack(side="right")
        self.ttk.Button(below, text="Take a whole folder...", command=many).pack(side="right", padx=6)

        def sheet():
            to = self.ask_save("recordings.csv", ".csv")
            if to:
                self.run("Saving...", lambda: recording_sheet(rows, self.mod, to))
        self.ttk.Button(below, text="Save as a table...", command=sheet).pack(side="right")

    def ask_film(self):
        w, f = self.dialog("A film")
        film = self.tk.StringVar(value=mods.media.MOVIES[0])
        self.ttk.Label(f, wraplength=420, text="Your film must be a Bink 1 file (.bik). MODDING.md, \"Movies\", says what it has to look like.").pack(anchor="w")
        self.ttk.Combobox(f, values=list(mods.media.MOVIES), textvariable=film, state="readonly").pack(anchor="w", pady=6)

        def go():
            bik = self.ask_file("Your film", ".bik", "Bink")
            if bik:
                name = film.get()
                w.destroy()
                self.run("Reading the film...", lambda: add_film(self.paths, self.mod, name, bik))
        self.ttk.Button(f, text="Use my film...", command=go).pack(anchor="e")

    def recordings(self, folder, language):
        self.run("Reading the recordings...", lambda: add_recordings(self.paths, self.mod, folder, language))

    def picker(self, title, hint, rows, label, multiple=False):
        """A window with a search field over rows; rows are shown with label(row). (window, frame below, selected rows)"""
        w, f = self.dialog(title)
        self.ttk.Label(f, text=hint, wraplength=560).pack(anchor="w")
        find = self.tk.StringVar()
        e = self.ttk.Entry(f, textvariable=find)
        e.pack(fill="x", pady=6)
        mid = self.ttk.Frame(f)
        mid.pack(fill="both", expand=True)
        box = self.tk.Listbox(mid, width=90, height=16, selectmode="extended" if multiple else "browse", exportselection=False)
        bar = self.ttk.Scrollbar(mid, command=box.yview)
        box.config(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        w.box = box
        shown = []

        def fill(*_):
            words = find.get().lower().split()
            shown[:] = [r for r in rows if all(x in label(r).lower() for x in words)][:2000]
            box.delete(0, "end")
            for r in shown:
                box.insert("end", label(r))
        find.trace_add("write", fill)
        fill()
        e.focus_set()
        below = self.ttk.Frame(f)
        below.pack(fill="x", pady=(6, 0))
        return w, below, lambda: [shown[i] for i in box.curselection()]

    def once(self, key, label, work, then):
        """A list of the game that takes a moment is read once."""
        if key in self.cache:
            then(self.cache[key])
            return

        def keep(r):
            self.cache[key] = r
            then(r)
        self.run(label, work, keep)

    def ask_song(self):
        def then(every):
            rows = [(k, len(v), sum(p[1] for p in v), sorted({b for p in v for b in p[3]})) for k, v in every.items()]
            w, below, chosen = self.picker("A song", "Search for a level (intro_15) or a name. Several tracks, chosen with Ctrl, get one long song in their order.",
                                           rows, lambda r: f"{r[0]}    {r[2]:.0f} s    {', '.join(r[3][:6])}{' ...' if len(r[3]) > 6 else ''}", True)

            def go():
                got = chosen()
                song = got and self.ask_file("Your song", ".wav", "WAV, 16-bit")
                if song:
                    w.destroy()
                    self.song([r[0] for r in got], song)
            self.ttk.Button(below, text="Choose your song...", command=go).pack(side="right")
        self.once("tracks", "Reading the game's music...", lambda: kit.tracks(self.paths["game"]), then)

    def song(self, tracks, song):
        self.run("Cutting the song...", lambda: add_song(self.paths, self.mod, tracks, song))

    def ask_subtitles(self):
        w, f = self.dialog("Film subtitles")
        films = [n for n in mods.media.MOVIES if n not in mods.SUB_NO_LINES]
        film, lang = self.tk.StringVar(value=films[0]), self.tk.StringVar(value=next(iter(self.languages)))
        self.ttk.Label(f, wraplength=460, text="Edit the lines here. Or save the game's lines as a .srt file, change them with any subtitle program or text editor, and bring the file back.").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.ttk.Combobox(f, values=films, textvariable=film, state="readonly").grid(row=1, column=0, pady=6, sticky="w")
        self.ttk.Combobox(f, values=list(self.languages), textvariable=lang, state="readonly").grid(row=1, column=1, sticky="w")

        def save():
            from tkinter import filedialog
            to = filedialog.asksaveasfilename(parent=w, defaultextension=".srt", initialfile=f"{film.get()}-{self.languages[lang.get()]}.srt")
            if to:
                m, code = film.get(), self.languages[lang.get()]
                self.run("Saving...", lambda: kit.subtitles_text(kit.subtitles(self.paths, m, None, code, Path(to))))

        def use():
            srt = self.ask_file("Your subtitles", ".srt", "SubRip")
            if srt:
                m, code = film.get(), self.languages[lang.get()]
                w.destroy()
                self.run("Reading the subtitles...", lambda: add_subtitles(self.paths, self.mod, m, code, srt))
        self.ttk.Button(f, text="Save the game's lines...", command=save).grid(row=2, column=0, sticky="w")
        self.ttk.Button(f, text="Use my file...", command=use).grid(row=2, column=1, sticky="e")

        def edit():
            m, code = film.get(), self.languages[lang.get()]
            w.destroy()
            self.run("Reading the subtitles...", lambda: (film_lines(self.paths, self.mod, m, code), mods.media.original_movie(self.paths["game"], m)[1]["seconds"],
                     (mods.read_font((self.paths["game"] / "GAMEDATAbin/fix.lvl").read_bytes()) or {}).get("ray")), lambda r: self.edit_lines(m, code, *r))
        self.ttk.Button(f, text="Edit the lines...", command=edit).grid(row=3, column=0, columnspan=2, sticky="e", pady=(8, 0))

    def edit_lines(self, movie, language, rows, seconds, recs):
        """The lines of a film in a table with fields for the chosen one; what is hard to read is named beside each."""
        w, f = self.dialog(f"{movie} ({language}): the film is {seconds:.1f} s long")
        table = self.ttk.Treeview(f, columns=("start", "end", "text", "note"), show="headings", height=14, selectmode="browse")
        for c, x, n in (("start", "From", 80), ("end", "To", 80), ("text", "Text", 420), ("note", "Note", 260)):
            table.heading(c, text=self.t(x), anchor="w")
            table.column(c, width=n)
        table.tag_configure("note", foreground="#b00020")
        table.pack(fill="both", expand=True)
        one = self.ttk.Frame(f)
        one.pack(fill="x", pady=6)
        start, end = self.tk.StringVar(), self.tk.StringVar()
        for i, (x, v) in enumerate((("From", start), ("To", end))):
            self.ttk.Label(one, text=x).grid(row=i, column=0, sticky="w")
            self.ttk.Entry(one, textvariable=v, width=10).grid(row=i, column=1, padx=6, pady=1)
        text = self.tk.Text(one, width=60, height=2, wrap="word", font="TkDefaultFont")
        text.grid(row=0, column=2, rowspan=2, sticky="ew")
        one.columnconfigure(2, weight=1)
        said = self.ttk.Label(f, text="")
        said.pack(anchor="w")
        w.rows, w.start, w.end, w.text, w.said, before = list(rows), start, end, text, said, []

        def fill(at=None):
            table.delete(*table.get_children())
            for i, (r, note) in enumerate(zip(w.rows, line_notes(w.rows, seconds, recs))):
                table.insert("", "end", iid=str(i), tags=("note",) if note else (), values=(clock(r[0]), clock(r[1]), r[2].replace(kit.LINE_CODE, " / "), self.t(note)))
            if at is not None and w.rows:
                at = str(min(at, len(w.rows) - 1))
                table.selection_set(at)
                table.see(at)

        def chosen():
            return int(table.selection()[0]) if table.selection() else None

        def look(_e=None):
            i = chosen()
            if i is not None:
                start.set(clock(w.rows[i][0])), end.set(clock(w.rows[i][1]))
                text.delete("1.0", "end")
                text.insert("end", w.rows[i][2].replace(kit.LINE_CODE, "\n"))

        def change(work):
            """work(rows) -> (new rows, which one to choose); a mistake is named and nothing changes"""
            try:
                new, at = work(list(w.rows))
            except mods.Refusal as x:
                said.config(text=self.t(x.detail))
                return
            before.append(w.rows)
            w.rows = sorted(new)
            said.config(text="")
            fill(w.rows.index(at) if at in w.rows else None)

        def fields():
            a, b, words = ms_of(start.get()), ms_of(end.get()), kit.LINE_CODE.join(x.strip() for x in text.get("1.0", "end").strip().split("\n"))
            if a >= b:
                raise mods.Refusal("USAGE", "it ends before it begins")
            if not words:
                raise mods.Refusal("USAGE", "the line has no text")
            return a, b, words

        def keep(rows):
            row, i = fields(), chosen()
            if i is not None:
                del rows[i]
            return rows + [row], row

        def add(rows):
            row = fields()
            return rows + [row], row

        def out(rows):
            i = chosen()
            if i is not None:
                del rows[i]
            return rows, rows[min(i or 0, len(rows) - 1)] if rows else None

        by = self.tk.StringVar(value="0.5")

        def move(rows):
            sign, i = -1 if by.get().strip().startswith("-") else 1, chosen() or 0
            n = sign * ms_of(by.get().strip().lstrip("+-"))
            if i < len(rows) and (rows[i][0] + n < 0 or i and n < 0 and rows[i][0] + n < rows[i - 1][1]):
                raise mods.Refusal("USAGE", "the lines would run into the one before")
            rows[i:] = [(a + n, b + n, t) for a, b, t in rows[i:]]
            return rows, rows[i] if rows else None

        def back():
            if before:
                w.rows = before.pop()
                fill()

        def use():
            rows = w.rows
            if any(b[0] < a[1] for a, b in zip(rows, rows[1:])):
                said.config(text=self.t("The game shows one line at a time: a line begins before the last one ends."))
                return
            w.destroy()
            self.run("Changing the subtitles...", lambda: use_lines(self.paths, self.mod, movie, language, rows))
        table.bind("<<TreeviewSelect>>", look)
        bar = self.ttk.Frame(f)
        bar.pack(fill="x")
        for x, c in (("Change this line", lambda: change(keep)), ("Add as a new line", lambda: change(add)), ("Take out", lambda: change(out)), ("Undo", back)):
            self.ttk.Button(bar, text=x, command=c).pack(side="left", padx=(0, 4))
        self.ttk.Label(bar, text="Move from here on by (s)").pack(side="left", padx=(10, 4))
        self.ttk.Entry(bar, textvariable=by, width=6).pack(side="left")
        self.ttk.Button(bar, text="Move", command=lambda: change(move)).pack(side="left", padx=4)
        self.ttk.Button(bar, text="Use these lines", command=use).pack(side="right")
        w.do, w.by, w.use, w.table, w.look = {"keep": lambda: change(keep), "add": lambda: change(add), "out": lambda: change(out), "move": lambda: change(move), "undo": back}, by, use, table, look
        fill(0)
        look()
        self.lines = w

    def ask_picture(self):
        def then(names):
            w, below, chosen = self.picker("A picture", "Choose the game's picture. Save it, paint over it (same size, or 2, 4 or 8 times as large), and bring your PNG back. Several can be chosen with Ctrl or Shift.",
                                           names, str, multiple=True)
            view = self.tk.Label(below.master, bg="#808080", height=1)
            view.pack(before=below, pady=(6, 0))
            w.view, w.wanted, w.after_id = view, None, None

            def read(name):
                with tempfile.TemporaryDirectory(prefix="r3hd-workshop-") as td:
                    mods.cmd_texture_export(self.paths, name, Path(td) / "game.png")
                    return (Path(td) / "game.png").read_bytes()

            def put(name, data):
                if data and name == w.wanted:   # not one chosen before
                    w.picture = self.photo(data, 220)
                    view.config(image=w.picture, height=220, width=460)

            def look(_e=None):
                got = chosen()
                if got:
                    w.wanted = name = got[0]
                    self.aside(lambda: read(name), lambda data: put(name, data))

            def soon(_e=None):   # not for every row while the arrow key is held
                if w.after_id:
                    w.after_cancel(w.after_id)
                w.after_id = w.after(150, look)
            w.box.bind("<<ListboxSelect>>", soon)
            w.look = look

            def save():
                from tkinter import filedialog
                got = chosen()
                if len(got) > 1:
                    folder = self.ask_folder("A folder for the pictures")
                    if folder:
                        self.run("Saving...", lambda: save_pictures(self.paths, got, folder))
                    return
                to = got and filedialog.asksaveasfilename(parent=w, defaultextension=".png", initialfile=Path(got[0].replace("\\", "/")).stem + ".png")
                if to:
                    self.run("Saving...", lambda: "Saved {width} x {height} pixels: {out}\nIt comes from your game files: use it to paint over, do not publish it.".format(
                        **mods.cmd_texture_export(self.paths, got[0], Path(to))))

            def use():
                got = chosen()
                png = got and self.ask_file("Your picture", ".png", "PNG")
                if png:
                    w.destroy()
                    self.run("Reading the picture...", lambda: add_picture(self.paths, self.mod, got[0], png))
            self.ttk.Button(below, text="Save the game's picture...", command=save).pack(side="left")
            def folder():
                source = self.ask_folder("Your folder of pictures")
                if source:
                    w.destroy()
                    self.run("Reading the pictures...", lambda: add_pictures(self.paths, self.mod, source))
            self.ttk.Button(below, text="Use my picture...", command=use).pack(side="right")
            self.ttk.Button(below, text="Use a folder...", command=folder).pack(side="right", padx=6)
        self.once("pictures", "Reading the game's pictures...", lambda: game_pictures(self.paths), then)

    def ask_text(self):
        def then(rows):
            w, below, chosen = self.picker("A text", "Search for a text of the game, choose it and write yours. Leave codes such as \\f0: or \\l as they are.",
                                           rows, lambda r: f"{r[0]}  {r[2]}")
            new = self.tk.StringVar()
            self.ttk.Entry(below, textvariable=new, width=70).pack(side="left", fill="x", expand=True)
            w.new, w.take = new, lambda _e=None: new.set((chosen() or [("", 0, new.get())])[0][2])   # the chosen text, ready to be changed
            w.box.bind("<<ListboxSelect>>", w.take)

            def go():
                got = chosen()
                if got and new.get():
                    text = new.get()
                    w.destroy()
                    self.run("Changing the text...", lambda: add_text(self.paths, self.mod, got[0][1], text))
            self.ttk.Button(below, text="Use my text", command=go).pack(side="right", padx=(6, 0))
            many = self.ttk.Frame(below.master)
            many.pack(fill="x", pady=(8, 0))
            self.ttk.Label(many, text="For a translation: all texts in one table").pack(side="left")

            def bring():
                table = self.ask_file("Your table", ".csv", "CSV")
                if table:
                    w.destroy()
                    self.run("Changing the text...", lambda: use_texts(self.paths, self.mod, table))

            def save():
                to = self.ask_save("texts.csv", ".csv")
                if to:
                    self.run("Saving...", lambda: save_texts(self.paths, self.mod, to))
            self.ttk.Button(many, text="Use my table...", command=bring).pack(side="right")
            self.ttk.Button(many, text="Save the table...", command=save).pack(side="right", padx=6)
        self.once("texts", "Reading the game's texts...", lambda: game_texts(self.paths), then)

    def cmd_remove(self):
        rows = [int(i) for i in self.list.selection()]
        if rows and self.mod and not self.busy:
            self.run("Taking out...", lambda: f"{self.mod.remove(rows)} taken out. Files that are no longer used are in the folder \"{self.mod.folder.name} - removed\" beside the mod.")

    def cmd_undo(self):
        if self.mod and self.mod.steps and not self.busy:
            self.run("Undoing...", lambda: self.mod.undo() and "The last step is undone.")

    def cmd_redo(self):
        if self.mod and self.mod.again and not self.busy:
            self.run("Doing it again...", lambda: self.mod.redo() and "The step is done again.")

    def cmd_show(self):
        rows = [int(i) for i in self.list.selection()]
        if rows and self.mod and not self.busy:
            self.run("Reading...", lambda: compare(self.paths, self.mod, self.mod.changes[rows[0]]), self.show_both)

    def photo(self, data, side=360):
        """A picture for the window, made smaller by a whole number when it is larger than side."""
        image = self.tk.PhotoImage(master=self.root, data=data)
        k = max(1, -(-max(image.width(), image.height()) // side))
        return image.subsample(k) if k > 1 else image

    def show_both(self, r):
        w, f = self.dialog(f"{r['kind']}: {r['what']}")
        w.pictures = []
        both = self.ttk.Frame(f)
        both.pack(fill="both", expand=True)
        for i, (title, what) in enumerate((("In the game", r["game"]), ("Yours", r["yours"]))):
            if what is None:
                continue
            self.ttk.Label(both, text=title).grid(row=0, column=i, sticky="w", padx=6)
            if isinstance(what, bytes):
                try:
                    w.pictures.append(self.photo(what))
                    self.tk.Label(both, image=w.pictures[-1], bg="#808080").grid(row=1, column=i, padx=6, pady=4)
                except self.tk.TclError:
                    self.ttk.Label(both, text="This picture cannot be shown.").grid(row=1, column=i, padx=6, pady=4)
            else:
                box = self.tk.Text(both, width=44, height=6, wrap="word", font="TkDefaultFont", padx=6, pady=4)
                box.insert("end", what)
                box.config(state="disabled")
                box.grid(row=1, column=i, padx=6, pady=4)
        for x in r["facts"]:
            self.ttk.Label(f, text=x, wraplength=640).pack(anchor="w", padx=6)
        if r["file"] and r["file"].is_file():
            self.ttk.Button(f, text="Open my file", command=lambda: self.open_path(r["file"])).pack(anchor="e", pady=(6, 0))
        self.shown = w

    def cmd_first(self):
        self.run("Changing the order...", lambda: mods.cmd_move(self.paths, self.mod.data["id"], "top") and "This mod comes first now. It counts from the game's next start.")

    def cmd_check(self):
        self.keep_about()
        self.run("Checking...", lambda: check(self.paths, self.mod))

    def cmd_use(self):
        self.keep_about()
        mod_id = self.mod.data.get("id")
        self.run("Putting it into the game...", lambda: use_in_game(self.paths, self.mod, mod_id in self.used), self.after_use)

    def after_use(self, r):
        if not r["ok"] and r["code"] == "EXISTS" and self.root.winfo_viewable():
            from tkinter import messagebox
            if messagebox.askyesno(self.t("Replace the mod?"), self.t(f"{r['detail']}\n\nReplace it with this one?"), icon="warning", default="no", parent=self.root):
                self.used.add(r["mod_id"])
                self.cmd_use()
                return
        if r["ok"]:
            self.used.add(r["result"]["id"])
            self.say("The mod is in the game and turned on. It counts from the game's next start. Change something and press the button again to replace it. "
                     "Settings > Mods turns it off." + meets_text(r["meets"]))
            if r["meets"]["first"] and self.root.winfo_viewable():
                from tkinter import messagebox
                if messagebox.askyesno(self.t("Put this mod first?"), self.t(meets_text(r["meets"]).strip() + "\n\nPut this mod first in the list, so that yours is used?"), parent=self.root):
                    self.cmd_first()
        else:
            self.say(f"This did not work: {r['detail']}\n{r.get('advice', '')}")

    def ask_zip(self):
        from tkinter import filedialog
        self.keep_about()
        d = self.mod.data
        to = filedialog.asksaveasfilename(parent=self.root, defaultextension=".zip", initialfile=f"{d.get('id', 'mod')}-{d.get('version', '1.0.0')}.zip")
        if to and version_taken(Path(to), self.mod):
            from tkinter import messagebox
            new = next_version(str(d.get("version", "1.0.0")))
            if messagebox.askyesno(self.t("A new version?"), self.t(f"This file is version {d['version']} with other content. Players tell versions apart by their number.\n\nMake yours version {new}?"),
                                   parent=self.root):
                old = d["version"]
                self.mod.describe(version=new)
                to = Path(to).with_name(Path(to).name.replace(old, new) if old in Path(to).name else f"{Path(to).stem}-{new}.zip")
                self.show()
        if to:
            self.zip(Path(to))

    def zip(self, to):
        self.run("Packing...", lambda: "Saved: {out} ({files} files). It holds only your own files; it can be shared.".format(**kit.pack(self.paths, self.mod.folder, to)))

    def open_folder(self):
        self.open_path(self.mod.folder)

    def open_path(self, path):
        if os.name == "nt":
            os.startfile(path)
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--home", help="installation or portable folder: its data/content and mod folders are used")
    ap.add_argument("--game-dir")
    a = ap.parse_args(argv)
    import tkinter as tk
    from types import SimpleNamespace
    paths = mods.resolve_paths(SimpleNamespace(home=a.home, mods_root=None, cache=None, game_dir=a.game_dir))
    lock = None
    if a.home and os.name == "nt":   # the installer waits while a tool of this folder is open
        from r3hd_level_editor import hold_home_lock, release_home_lock
        lock = hold_home_lock(a.home)
    try:
        root = tk.Tk()
        Workshop(root, paths, a.folder, language=ui_language(a.home) if a.home else "en")
        root.mainloop()
    finally:
        if lock:
            release_home_lock(lock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
