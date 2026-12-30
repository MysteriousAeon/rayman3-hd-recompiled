#!/usr/bin/env python3
"""D-497: the history of the saves, and bringing an earlier one back.

The game keeps one file per player name and writes over it at every level. The launchers copy the whole profile to
HOME/save_history/<session>/NNN/user before a game and after each change: tools/play_savekeeper.ps1 on Windows, Keeper here on Linux, in the
same form. This program lists what is there and puts one save back. It only copies files the game itself wrote; it never edits one, and the
profile as it was is copied into the same history first, so bringing back can be taken back.

    r3hd_saves.py list --home HOME                       every different state of every save, newest first, as JSON
    r3hd_saves.py bring --home HOME ID SLOT              ID is <session>/<NNN>
    r3hd_saves.py pc --home HOME FILE [SLOT]             a save of the PC game of 2003 (D-499); without SLOT only what it holds
"""
import argparse
import datetime
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

TITLE = "5841123F"
SAVE_SIZE, HEADER_SIZE = 510, 328
SESSION = re.compile(r"\d{8}-\d{6}")
WORLDS = {"intro": "The Fairy Council", "wood": "Clearleaf Forest", "swamp": "The Bog of Murk", "moor": "The Land of the Livid Dead",
          "knaar": "The Desert of the Knaaren", "flash": "The Longest Shortcut", "sea": "The Summit Beyond the Clouds",
          "mount": "The Summit Beyond the Clouds", "fact": "Hoodlum Headquarters", "tower": "The Tower of the Leptys", "lept": "The Tower of the Leptys"}
AFTER = {"menu_00": "intro", "sk8_00": "intro", "menu_10": "wood", "sk8_10": "wood", "menu_20": "moor", "sk8_20": "moor", "menu_30": "knaar"}


class Refused(Exception):
    pass


def user_of(home, profile="default") -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", profile):
        raise Refused(f"not a profile name: {profile}")
    return Path(home) / "profiles" / profile / "user"


# ------------------------------------------------------------------------------------------------- keeping (Linux)

def fingerprint(user: Path) -> list:
    """What play_savekeeper.ps1 compares: names, sizes and times. Empty without a profile."""
    rows = []
    for p in sorted(user.rglob("*")) if user.is_dir() else []:
        try:
            if p.is_file():
                s = p.stat()
                rows.append((p.relative_to(user).as_posix(), s.st_size, s.st_mtime_ns))
        except OSError:
            rows.append((p.name, -1, 0))   # being rewritten: another look will differ
    return rows


class Keeper:
    """Copies the profile when it has changed and then stayed the same for one look. Only reads the profile."""

    def __init__(self, user: Path, history: Path):
        self.user, self.history, self.index, self.last, self.pending = Path(user), Path(history), 0, None, None
        self.created = not self.history.exists()

    def snapshot(self, reason: str) -> Path:
        to = self.history / f"{self.index:03d}"
        self.index += 1   # a failed copy keeps its number; without snapshot.json it counts as incomplete
        to.mkdir(parents=True)
        shutil.copytree(self.user, to / "user")
        about = {"index": self.index - 1, "reason": reason, "time": datetime.datetime.now().astimezone().isoformat(),
                 "slots": [{"slot": r["slot"], "level": r["level"], "state": r["state"], "highest_world": r["world"]} for r in saves(to / "user")]}
        (to / "snapshot.json").write_text(json.dumps(about, indent=1) + "\n", encoding="utf-8")
        return to

    def look(self, reason="changed during the session", final=False) -> bool:
        now = fingerprint(self.user)
        if not now or now == self.last:
            self.pending = None
            return False
        if final or now == self.pending:
            self.snapshot(reason)
            self.last, self.pending = now, None
            return True
        self.pending = now
        return False

    def drop_unstarted(self):
        """The game did not start: the copy taken for it says nothing new. Only what this session made is removed."""
        if self.created and self.index == 1 and fingerprint(self.user) == self.last and [p.name for p in self.history.iterdir()] == ["000"]:
            shutil.rmtree(self.history)
            self.index = 0


# ------------------------------------------------------------------------------------------------- reading

def slot_files(user: Path) -> list:
    """(account, player name, save file, header file) of every save in a profile."""
    out = []
    for content in sorted(user.glob(f"*/{TITLE}/00000001")):
        for slot in sorted(p for p in content.iterdir() if p.is_dir()):
            out.append((content.parent.parent.name, slot.name, slot / slot.name, content.parent / "Headers" / "00000001" / f"{slot.name}.header"))
    return out


def world_of(level: str) -> str:
    low = level.lower()
    return WORLDS.get(AFTER.get(low, low.partition("_")[0]), "")


def read_save(path: Path):
    """What one save holds, or None when it does not have the form of every save of this game. The form proves no more than that."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    level = data[152:184].split(b"\0", 1)[0].decode("latin-1") if len(data) == SAVE_SIZE else ""
    if data[:4] != b"AAAA" or not re.fullmatch(r"[A-Za-z0-9_]+", level):
        return None
    word = lambda at: struct.unpack_from(">I", data, at)[0]  # noqa: E731
    state = "finished" if word(104) else "hub_unfinished" if level.lower() == "endgame" else "revisit" if word(132) else "campaign"
    return {"level": level, "place": world_of(level), "cages": word(8), "score": word(12), "world": word(108), "state": state, "data": data}


def saves(user: Path) -> list:
    rows = []
    for account, name, save, header in slot_files(user):
        r = read_save(save)
        if r and header.is_file() and header.stat().st_size == HEADER_SIZE:
            rows.append({"slot": name, "account": account, "save": save, "header": header, **r})
    return rows


def states(home, profile="default") -> list:
    """Every different state of every save, newest first. Of the same state only the oldest copy is named: that is when it was reached."""
    home, found, seen = Path(home), [], set()
    now = {(r["account"], r["slot"]): r["data"] for r in saves(user_of(home, profile))}
    history = home / "save_history"
    for session in sorted(p for p in history.iterdir() if p.is_dir() and SESSION.fullmatch(p.name)) if history.is_dir() else []:
        if owner(home, session.name) not in (profile, None):
            continue
        for snap in sorted(p for p in session.iterdir() if (p / "snapshot.json").is_file() and (p / "user").is_dir()):
            for r in saves(snap / "user"):
                key = (r["account"], r["slot"], r["data"])
                if key in seen:
                    continue
                seen.add(key)
                found.append({"id": f"{session.name}/{snap.name}", "time": taken(snap), "now": now.get(key[:2]) == r["data"],
                              **{k: r[k] for k in ("slot", "account", "level", "place", "cages", "score", "state")}})
    return found[::-1]


def owner(home: Path, session: str):
    """The profile a session belongs to; None when its record is gone (records are fewer than histories): there is only one in normal use."""
    for name in ("launch.json", "session.json"):
        try:
            return json.loads((home / "sessions" / session / name).read_text(encoding="utf-8-sig")).get("profile") or "default"
        except (OSError, ValueError, AttributeError):
            pass
    return None


def taken(snap: Path) -> str:
    """When the copy was made, as local time to the second."""
    try:
        text = json.loads((snap / "snapshot.json").read_text(encoding="utf-8-sig"))["time"]
        return re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", text)[0].replace("T", " ")
    except (OSError, ValueError, KeyError, TypeError):
        return datetime.datetime.strptime(snap.parent.name, "%Y%m%d-%H%M%S").isoformat(" ")


# ------------------------------------------------------------------------------------------------- bringing back

def game_running() -> bool:
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq r3hd.exe", "/NH"], capture_output=True, text=True, check=False, creationflags=0x08000000).stdout
        except OSError:
            return True   # cannot tell
        return "r3hd.exe" in out.lower()
    for exe in Path("/proc").glob("[0-9]*/exe"):
        try:
            if os.readlink(exe).removesuffix(" (deleted)").endswith("/r3hd"):
                return True
        except OSError:
            pass   # another person's program, or it has just ended
    return False


def put(source: Path, target: Path):
    """A copy beside the target, on the disk, then in its place in one step."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".r3hd_new")
    with open(temp, "wb") as f:
        f.write(source.read_bytes())
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, target)


def keep_today(home: Path, user: Path, reason: str) -> Path:
    """Today's profile goes into the history like any other state."""
    stamp = datetime.datetime.now()
    while (home / "save_history" / stamp.strftime("%Y%m%d-%H%M%S")).exists():
        stamp += datetime.timedelta(seconds=1)
    kept = Keeper(user, home / "save_history" / stamp.strftime("%Y%m%d-%H%M%S")).snapshot(reason)
    if {n: s.read_bytes() for _, n, s, _ in slot_files(user) if s.is_file()} != {n: s.read_bytes() for _, n, s, _ in slot_files(kept / "user") if s.is_file()}:
        raise Refused("today's saves could not be copied first; nothing was changed")
    return kept


def bring(home, ident: str, slot: str, profile="default", running=None) -> dict:
    """Puts one save of the history in the place of today's. Everything is checked before the first change."""
    home, user = Path(home), user_of(home, profile)
    session, _, number = ident.partition("/")
    if not SESSION.fullmatch(session) or not re.fullmatch(r"\d{3,}", number):
        raise Refused(f"not in the history: {ident}")
    source = home / "save_history" / session / number
    if not (source / "snapshot.json").is_file():
        raise Refused(f"not in the history: {ident}")
    if owner(home, session) not in (profile, None):
        raise Refused("this save belongs to another profile")
    row = next((r for r in saves(source / "user") if r["slot"] == slot), None)
    if not row:
        raise Refused(f"there is no complete save of {slot} at that time")
    accounts = [p.name for p in user.glob("*") if (p / TITLE).is_dir()]
    if accounts not in ([], [row["account"]]):
        raise Refused("this save belongs to another account")
    if (running or game_running)():
        raise Refused("the game is running. Close it first")
    pairs = [(f, user / f.relative_to(source / "user")) for f in (row["header"], row["save"])]
    if all(b.is_file() and a.read_bytes() == b.read_bytes() for a, b in pairs):
        return {"result": "same"}
    kept = keep_today(home, user, "before an earlier save was brought back") if accounts else None
    for a, b in pairs:
        put(a, b)
    if any(a.read_bytes() != b.read_bytes() for a, b in pairs):
        raise OSError("the save does not read back as written")
    return {"result": "brought", "slot": slot, "level": row["level"], "kept": f"{kept.parent.name}/{kept.name}" if kept else None}


# ------------------------------------------------------------------------------------------------- a save of the PC game of 2003 (D-499)

def converter():
    """tools/save_converter/convert.py, the checks and the form of both saves (E-341, E-342)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "save_converter"))
    try:
        import convert
    finally:
        del sys.path[0]
    return convert


def read_pc(path) -> tuple:
    """(what the converter reads from it, what it holds as one row of the list). Refuses what is not a sound PC save."""
    c = converter()
    try:
        raw = c.read_small(Path(path), "input")
        if raw[:4] == c.HD_MAGIC:
            raise Refused("this is a save of Rayman 3 HD, not of the PC game")
        f = c.fields_from_pc(c.decode_pc(raw))
        c.validate(f)
    except c.SaveError as e:
        raise Refused(f"this is not a save of the PC game that can be used ({' '.join(str(e).split())})") from None
    return f, {"level": f["level"], "place": world_of(f["level"]), "cages": f["env"][0], "score": f["env"][1],
               "state": "finished" if f["end_of_game"] else "revisit" if f["revisit"][0] else "campaign"}


def bring_pc(home, path, slot: str, profile="default", running=None) -> dict:
    """Puts the progress of a PC save into one save of today, which keeps its own settings. The PC file is only read."""
    c, home, user = converter(), Path(home), user_of(home, profile)
    f, row = read_pc(path)
    today = next((r for r in saves(user) if r["slot"] == slot), None)
    if not today:
        raise Refused(f"the game has no save of {slot} yet")
    if (running or game_running)():
        raise Refused("the game is running. Close it first")
    try:
        old = c.parse_hd(today["data"])
        new = c.build_hd(f, old["hd_menu"], old["hd_options"])
        back = c.parse_hd(new)
    except c.SaveError as e:
        raise Refused(f"the save of {slot} could not be read ({' '.join(str(e).split())})") from None
    if len(new) != SAVE_SIZE or any(back[k] != f[k] for k in ("env", "key_algo", "end_of_game", "max_world", "revisit", "level", "level_after_revisit", "elements")):
        raise Refused("the PC save did not come out whole; nothing was changed")
    kept = keep_today(home, user, "before a save of the PC game was brought in")
    temp = today["save"].with_name(today["save"].name + ".r3hd_pc")
    try:
        temp.write_bytes(new)
        put(temp, today["save"])
    finally:
        temp.unlink(missing_ok=True)
    if today["save"].read_bytes() != new:
        raise OSError("the save does not read back as written")
    return {"result": "brought", "slot": slot, "level": row["level"], "kept": f"{kept.parent.name}/{kept.name}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("list", "bring", "pc"):
        p = sub.add_parser(name)
        p.add_argument("--home", required=True)
        p.add_argument("--profile", default="default")
        if name == "bring":
            p.add_argument("id")
            p.add_argument("slot")
        if name == "pc":
            p.add_argument("file")
            p.add_argument("slot", nargs="?")
    a = ap.parse_args(argv)
    try:
        if a.command == "list":
            out = {"result": "ok", "saves": states(a.home, a.profile)}
        elif a.command == "bring":
            out = bring(a.home, a.id, a.slot, a.profile)
        else:
            out = bring_pc(a.home, a.file, a.slot, a.profile) if a.slot else {"result": "ok", "save": read_pc(a.file)[1]}
    except (Refused, OSError) as e:
        print(json.dumps({"result": "refused", "detail": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
