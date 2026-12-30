#!/usr/bin/env python3
"""Prepares the files of Rayman 3 HD Recompiled for a console, from the owner's own Xbox 360 package: in a folder that is copied to the
console afterwards, or on its memory card. Without a command: the window.      (D-542)

    setup_device.py check SOURCE                       is this the supported game? (a package, an extracted folder, or a folder to search)
    setup_device.py prepare --to FOLDER_OR_CARD [--source SOURCE]      without a source only the program is renewed
    setup_device.py update --to FOLDER --source SOURCE     a small folder for a console that has the game: no game, no saves, no settings.txt
    setup_device.py verify --to FOLDER_OR_CARD         every file of the program and of the game, by its SHA-256
    setup_device.py graphics --to FOLDER --source SOURCE     only the graphics file of the native renderer, for the Android app
    setup_device.py window [--language en|tr]

What is identified, extracted and compared is the work of tools/r3hd_intake.py, as in the Windows and Linux setups; nothing is asked of the
network. The console's part is described by program/setup.json (tools/portability/pack_setup.py): the folder on the card, its files, and which
of them are the owner's to change. So another console needs its own program folder and no change here.

Nothing is written into the folder of the source. A game folder that is on the card already and complete stays as it is; one that is not
complete is only set aside (content_old), never deleted. settings.txt stays when its owner changed it. Saves are never touched.

The graphics file (G6-P338, graphics_file.py) is made here from the game's shaders, for the faster native renderer. When that does not work
the setup is still complete: the game then uses the compatible renderer."""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import graphics_file  # noqa: E402
import jpeg_baseline  # noqa: E402
import r3hd_intake as intake  # noqa: E402

PROGRAM = ROOT / "program"
RECORD = "setup_record.json"
CLUSTER = 128 << 10   # the usual block of a large memory card: 915 files take more room than their sizes say
HELP = {   # code of a refusal -> what it means and what to do
    "NOT_XCONTENT": "This is not an Xbox 360 package. Choose the file that the console or the store made; it has a long name of digits and letters and no ending.",
    "UNREADABLE": "This file cannot be read. Is the drive still connected?",
    "CORRUPT_HEADER": "The package is damaged or was changed. Copy it from the console again.",
    "CORRUPT_PACKAGE": "The package is damaged. Copy it from the console again.",
    "TRUNCATED": "The package is not complete. Copy it from the console again.",
    "UNSUPPORTED_TITLE": "This package belongs to another game.",
    "UNSUPPORTED_CONTENT": "This is an update, a save or another addition, not the game itself.",
    "UNSUPPORTED_VERSION": "This is another release of Rayman 3 HD than the one this program was made from.",
    "NOTHING_FOUND": "There is no Rayman 3 HD in this folder.",
    "AMBIGUOUS": "There is more than one supported package in this folder. Choose the file itself.",
    "TREE_MISMATCH": "This folder does not hold the complete, unchanged game.",
    "SOURCE_CHANGED": "The package changed while it was read. Try again.",
    "OUTPUT_IN_SOURCE": "The chosen place is inside the folder of your game files. Choose another one, so that your own files stay as they are.",
    "NO_PLACE": "The folder does not exist. Is its drive still connected?",
    "SYSTEM_DRIVE": "This is the drive of Windows itself. Choose a folder, for example Documents.",
    "NO_SPACE": "There is not enough free space.",
    "NO_GAME": "The game's files are not there yet. Choose your game as well.",
    "READ_ONLY": "Nothing can be written there. Choose another folder. If it is a memory card: is its lock switch on?",
    "PROGRAM_DAMAGED": "This setup is not complete. Unpack its archive again.",
    "NOT_SET_UP": "There is no Rayman 3 HD Recompiled in this folder yet.",
    "NO_SHADER_TOOLS": "The graphics file cannot be made on this computer. Use one with Windows, or with Linux on an Intel or AMD processor.",
    "SHADERS_FAILED": "The graphics file could not be made.",
    "CANCELLED": "Stopped. What was begun is removed again.",
}
Refused = intake.Refused


class Cancelled(Refused):
    def __init__(self):
        super().__init__("CANCELLED", "stopped by its user")


class Progress:
    """What the intake reports, as one share of the whole: tell(share 0..1, phase, seconds left or None)."""

    def __init__(self, tell=None, stop=None, clock=time.monotonic):
        self.tell, self.stop, self.clock = tell or (lambda *_: None), stop or (lambda: False), clock
        self.plan([("check", 1)])

    def plan(self, phases):
        self.phases, self.name, self.done, self.start, self.last = phases, phases[0][0], 0, self.clock(), -1.0

    def begin(self, name):
        self.name, self.done = name, 0
        self.report(True)

    def add(self, count, files=0):
        self.done += count
        self.report()

    def report(self, now=False):
        if self.stop():
            raise Cancelled()
        t = self.clock()
        if not now and t - self.last < 0.2:
            return
        self.last, whole, before = t, sum(n for _, n in self.phases) or 1, 0
        for name, size in self.phases:
            if name == self.name:
                share = min(1.0, (before + min(self.done, size)) / whole)
                spent = t - self.start
                self.tell(share, name, round(spent * (1 - share) / share) if share > 0.03 and spent > 3 else None)
                return
            before += size


def digest(path: Path) -> str:
    return intake.sha256_file(path)


def program(folder: Path = None) -> dict:
    """The console's part of this setup, complete and unchanged."""
    folder = folder or PROGRAM
    try:
        d = json.loads((folder / "setup.json").read_text(encoding="utf-8"))
        for name, (size, sha) in d["files"].items():
            intake.safe_parts(name)
            if (folder / name).stat().st_size != size or digest(folder / name) != sha:
                raise Refused("PROGRAM_DAMAGED", name)
        intake.safe_parts(d["folder"])
    except (OSError, ValueError, KeyError) as e:
        raise Refused("PROGRAM_DAMAGED", f"{folder}: {e}")
    return dict(d, at=folder)


def place(to: Path, part: dict) -> Path:
    """The program's folder on a card. TO may be the card, a folder for it, or the program's folder itself."""
    to = Path(os.path.abspath(to))
    if not to.is_dir():
        raise Refused("NO_PLACE", str(to))
    if (to / "Windows" / "System32").is_dir():
        raise Refused("SYSTEM_DRIVE", str(to))
    inner = Path(part["folder"]).parts
    return to if tuple(x.lower() for x in to.parts[-len(inner):]) == tuple(x.lower() for x in inner) else to.joinpath(*inner)


def release_of(row, releases):
    return next(r for r in releases if r["id"] == row["release"])


def tree_of(tree: Path, releases: list, progress) -> dict:
    for i, r in enumerate(releases):
        try:
            return intake.verify_tree(tree, r, None, progress, "check")
        except Refused as e:
            if isinstance(e, Cancelled) or i == len(releases) - 1:
                raise


def tree_quick(content: Path, releases: list) -> dict:
    """The release of a game folder that was compared just before: by its program alone."""
    for r in releases:
        size, sha = intake.load_manifest(r)["Default.xex"]
        if (content / "Default.xex").stat().st_size == size and digest(content / "Default.xex") == sha:
            return {"release": r["id"]}
    raise Refused("TREE_MISMATCH", "Default.xex")


def game_state(content: Path, releases: list, progress=None):
    """None: no game there. Otherwise (complete, what is wrong)."""
    if not content.is_dir() or not any(content.iterdir()):
        return None
    if any(p.is_symlink() for p in (content, content.parent)):
        raise Refused("READ_ONLY", f"{content} is a link")
    try:
        tree_of(content, releases, progress)
        return True, ""
    except Cancelled:
        raise
    except Refused as e:
        return False, e.detail


def copy_tree(tree: Path, out: Path, release: dict, progress: Progress) -> None:
    """The game from a folder that is extracted already; compared after the copy like an extraction."""
    manifest, staging = intake.load_manifest(release), out.with_name(out.name + f".partial-{os.getpid()}")
    try:
        progress.begin("extract")
        for rel, (size, _) in sorted(manifest.items()):
            target = staging / "content" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(tree / rel, "rb") as a, open(target, "wb") as b:
                while block := a.read(1 << 20):
                    b.write(block)
                    progress.add(len(block))
        intake.verify_tree(staging / "content", release, manifest, progress)
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def put(data: bytes, target: Path) -> None:
    """A file is there complete or not at all."""
    target.parent.mkdir(parents=True, exist_ok=True)
    new = target.with_name(target.name + ".new")
    with open(new, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(new, target)


def record(home: Path) -> dict:
    try:
        d = json.loads((home / RECORD).read_text(encoding="utf-8"))
        return d if isinstance(d.get("files"), dict) else {"files": {}}
    except (OSError, ValueError, AttributeError):
        return {"files": {}}


def free(path: Path) -> int:
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def native_on(home: Path, part: dict) -> bool:
    """Will the console take the native renderer? The last lines of its settings count, as in the program, and the graphics file that is there."""
    pack = part["graphics"]["file"]
    try:
        rows = [x.strip() for x in (home / "settings.txt").read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return False
    last = {x.split("=", 1)[0]: x.split("=", 1)[1].strip() for x in rows if x.startswith(("R3HD_RENDERER=", "R3HD_NATIVE_SHADERS="))}
    here = last.get("R3HD_NATIVE_SHADERS", "").lower() in ("", *(x + part["folder"] + "/" + pack for x in ("sdmc:/", "/")))
    return last.get("R3HD_RENDERER") == "plume" and here and not graphics_file.state(home / pack)


def with_picture(program: bytes, png: bytes) -> bytes:
    """The program with the game's own picture for the console's menu (G6-P344). Without a usable one it keeps the project's symbol."""
    try:
        return jpeg_baseline.with_picture(program, jpeg_baseline.title_jpeg(png))
    except ValueError:
        return program


def same_program(there: Path, packed: Path) -> bool:
    """Is it the packed program, whatever picture the menu shows?"""
    data = there.read_bytes()
    found = jpeg_baseline.assets(data)
    return found is not None and jpeg_baseline.with_picture(packed.read_bytes(), found[1][0]) == data


def thumbnail(source: Path) -> bytes:
    """The game's small picture from an extracted folder or out of a package; b"" when it cannot be read."""
    try:
        if source.is_dir() and (source / "Thumbnail.png").is_file():
            return (source / "Thumbnail.png").read_bytes()
        from stfs_extract import Stfs
        s = Stfs(str(source))
        try:
            return next((b"".join(s.file_blocks(e)) for e in s.entries() if e["path"] == "Thumbnail.png" and not e["dir"]), b"")
        finally:
            s.f.close()
    except (OSError, KeyError, SystemExit, Refused):
        return b""


def graphics(to: Path, source: Path, *, releases=None, progress=None) -> dict:
    """Only the graphics file, into a folder: the Android app has the game already and takes this file from its owner."""
    to, progress = Path(os.path.abspath(to)), progress or Progress()
    if not to.is_dir():
        raise Refused("NO_PLACE", str(to))
    if source is None:
        raise Refused("NO_GAME", "no source")
    progress.plan([("check", 1 << 20), ("shaders", 95)])
    target = to / graphics_file.NAME
    try:
        new = graphics_file.make_from(Path(os.path.abspath(source)), target, releases=releases, progress=progress)
    except PermissionError as e:
        raise Refused("READ_ONLY", str(e))
    return {"home": str(target), "game": "none", "kept": [], "set_aside": "", "graphics": {"state": "new" if new else "kept", "on": True}}


UPDATE = "Rayman 3 HD Switch update"   # the same name as in the Android app


def update(to: Path, source: Path = None, *, part=None, releases=None, progress=None) -> dict:
    """Only what a new version replaces, in a folder of its own that is copied over the console's (as SwitchSetup.update in the Android app). It holds
    no game, no saves and no settings.txt, so it cannot replace the owner's. Where the game is already, that place is renewed itself."""
    part, releases, progress = part or program(), releases or intake.load_releases(), progress or Progress()
    home = place(to, part)
    if (home / part["content"]).is_dir() and any((home / part["content"]).iterdir()):
        return prepare(to, source, part=part, releases=releases, progress=progress)
    if source is None:
        raise Refused("NO_GAME", "no source")
    source = Path(os.path.abspath(source))
    if source.name.lower() == "default.xex" and source.is_file():
        source = source.parent
    progress.plan([("check", 1 << 20), ("shaders", 95)])
    home = Path(os.path.abspath(to)) / UPDATE / part["folder"]
    own = source if source.is_dir() else source.parent
    if intake.is_within(home.resolve(), own.resolve()):
        raise Refused("OUTPUT_IN_SOURCE", str(home))
    if source.is_dir() and (source / "Default.xex").is_file():
        tree_quick(source, releases)   # refuses anything but the supported game; what is read of it is compared below
    else:
        source = Path(intake.identify(source, releases).get("path", source))
    out, native = {"home": str(home), "game": "update", "kept": [], "set_aside": ""}, part.get("graphics")
    if free(home) < sum(n for n, _ in part["files"].values()) + (16 << 20):
        raise Refused("NO_SPACE", str(home))
    try:
        if native:
            try:
                new = graphics_file.make_from(source, home / native["file"], releases=releases, progress=progress)
                out["graphics"] = {"state": "new" if new else "kept", "on": True}
            except Cancelled:
                raise
            except (Refused, OSError) as e:   # the program is complete without it
                out["graphics"] = {"state": "failed", "why": explain(e)}
                (home / native["file"]).unlink(missing_ok=True)   # of an earlier update
        png = thumbnail(source)
        for name in part["files"]:
            own = native["settings"].get(name, name) if native and out["graphics"]["state"] != "failed" else name
            data, (stem, dot, end) = (part["at"] / own).read_bytes(), name.rpartition(".")
            if name == part.get("picture"):
                data = with_picture(data, png)
            target = home / (f"{stem}_new{dot}{end}" if name in part["yours"] else name)
            put(data, target)
            if target.read_bytes() != data:
                raise Refused("NO_PLACE", f"not the same after writing: {name}")
    except PermissionError as e:
        raise Refused("READ_ONLY", str(e))
    except OSError as e:
        raise Refused("NO_SPACE" if e.errno == 28 else "NO_PLACE", str(e))
    return out


def prepare(to: Path, source: Path = None, *, part=None, releases=None, progress=None) -> dict:
    part, releases, progress = part or program(), releases or intake.load_releases(), progress or Progress()
    home = place(to, part)
    content = home / part["content"]
    size = max(sum(n for n, _ in intake.load_manifest(r).values()) for r in releases)
    progress.plan([("check", size), ("verify", size)])
    src = None
    if source is not None:
        source = Path(os.path.abspath(source))
        if source.name.lower() == "default.xex" and source.is_file():   # the game's program chosen instead of its folder
            source = source.parent
        if (source / "Default.xex").is_file():
            src = dict(tree_of(source, releases, progress), path=str(source.resolve()))
            own = Path(src["path"])
        else:
            src = intake.identify(source, releases)
            src["path"] = str(Path(src.get("path", source)).resolve())
            own = Path(src["path"]).parent
        if src["kind"] == "tree" and content.is_dir() and own == content.resolve():
            src = None   # the card's own copy: nothing to copy
        elif intake.is_within(home.resolve(), own):
            raise Refused("OUTPUT_IN_SOURCE", str(home))
    have = game_state(content, releases, progress)
    out = {"home": str(home), "game": "kept", "kept": [], "set_aside": ""}
    if src is None and (have is None or not have[0]):
        raise Refused("NO_GAME", str(content) + (f": {have[1]}" if have else ""))
    new_game = have is None or not have[0]
    rows = intake.load_manifest(release_of(src, releases)) if new_game else {}
    need = sum(-(-n // CLUSTER) * CLUSTER for n, _ in rows.values()) + sum(n for n, _ in part["files"].values()) + (part["free_mb"] << 20)
    if free(home) < need:
        raise Refused("NO_SPACE", f"{need / 1e9:.1f} GB are needed, {free(home) / 1e9:.1f} GB are free")
    made = [p for p in (home, *home.parents) if not p.exists()]
    try:
        home.mkdir(parents=True, exist_ok=True)
        if new_game:
            staged = home / "content_new"
            for left in [staged, *home.glob("content_new.partial-*")]:   # of an earlier run that was cut off; only this program uses the name
                if left.is_dir() and not left.is_symlink():
                    shutil.rmtree(left)
            progress.plan([("extract", size), ("verify", size)])
            if src["kind"] == "package":
                intake.extract(Path(src["path"]), staged, releases, progress)
            else:
                copy_tree(Path(src["path"]), staged, release_of(src, releases), progress)
            if content.exists() and any(content.iterdir()):
                aside = next(p for p in (home / f"content_old{n or ''}" for n in range(1000)) if not p.exists())
                content.rename(aside)
                out["set_aside"] = str(aside)
            elif content.exists():
                content.rmdir()
            (staged / "content").rename(content)
            shutil.rmtree(staged)
            out["game"] = "new"
        native = part.get("graphics")
        if native:
            progress.plan([("shaders", 95)])
            try:
                release = release_of(tree_quick(content, releases), releases)
                new = graphics_file.make(content, release, home / native["file"], progress=progress)
                out["graphics"] = {"state": "new" if new else "kept"}
            except Cancelled:
                raise
            except (Refused, OSError) as e:   # the game is complete without it
                out["graphics"] = {"state": "failed", "why": explain(e)}
            (home / native["file"]).with_name(graphics_file.MARK).unlink(missing_ok=True)   # setting up again is also a new try
        before, files = record(home)["files"], {}
        for name, (_, sha) in part["files"].items():
            target, was, own = home / name, None, name
            if native and out["graphics"]["state"] != "failed" and name in native["settings"]:
                own = native["settings"][name]   # the settings with the native renderer switched on
                sha = part["files"][own][1]
            if name in part["yours"] and target.is_file():
                was = digest(target)
            if was and was not in (sha, before.get(name), *part.get("former", {}).get(name, ())):   # changed by its owner; former: of test versions, nobody's own
                stem, dot, end = name.rpartition(".")
                put((part["at"] / own).read_bytes(), home / f"{stem}_new{dot}{end}")
                out["kept"].append(name)
                files[name] = before.get(name, "")
                continue
            data = (part["at"] / own).read_bytes()
            if name == part.get("picture"):
                try:
                    data = with_picture(data, (content / "Thumbnail.png").read_bytes())
                except OSError:
                    pass
                sha = hashlib.sha256(data).hexdigest()
            put(data, target)
            files[name] = sha
        if native:
            out["graphics"]["on"] = native_on(home, part)
        put((json.dumps({"schema": 1, "name": part["name"], "version": part["version"], "files": files}, indent=1) + "\n").encode(), home / RECORD)
    except PermissionError as e:
        raise Refused("READ_ONLY", str(e))
    except OSError as e:
        raise Refused("NO_SPACE" if e.errno == 28 else "NO_PLACE", str(e))
    finally:
        for p in made:   # after a stop no empty folders stay behind
            try:
                p.rmdir()
            except OSError:
                break
    bad = [n for n, sha in files.items() if n not in out["kept"] and digest(home / n) != sha]
    if bad:
        raise Refused("NO_PLACE", "not the same after writing: " + ", ".join(bad))
    return out


def verify(to: Path, *, part=None, releases=None, progress=None) -> dict:
    part, releases, progress = part or program(), releases or intake.load_releases(), progress or Progress()
    home = place(to, part)
    if not home.is_dir():
        raise Refused("NOT_SET_UP", str(home))
    size = max(sum(n for n, _ in intake.load_manifest(r).values()) for r in releases)
    progress.plan([("verify", size)])
    wrong = []
    for name, (_, sha) in part["files"].items():
        if not (home / name).is_file():
            wrong.append(f"missing: {name}")
        elif digest(home / name) != sha and name not in part["yours"] and not (name == part.get("picture") and same_program(home / name, part["at"] / name)):
            wrong.append(f"another version or damaged: {name}")
    if part.get("graphics"):
        bad = graphics_file.state(home / part["graphics"]["file"])
        if bad:
            wrong.append(f"the graphics file is missing or cannot be used: {bad}")
    game = game_state(home / part["content"], releases, progress)
    if game is None:
        wrong.append("the game's files are missing")
    elif not game[0]:
        wrong.append(game[1])
    return {"home": str(home), "ok": not wrong, "wrong": wrong}


def explain(e: Exception) -> tuple:
    """(what to tell, the detail for a report)"""
    if isinstance(e, Refused):
        return HELP.get(e.code, "This did not work."), f"{e.code}: {e.detail}"
    return "This did not work.", f"{type(e).__name__}: {e}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="window", choices=("window", "check", "prepare", "update", "verify", "graphics"))
    ap.add_argument("what", nargs="?")
    ap.add_argument("--to")
    ap.add_argument("--source")
    ap.add_argument("--language", choices=("en", "tr"))
    a = ap.parse_args(argv)
    if a.command == "window":
        import setup_device_window
        return setup_device_window.run(a.language)
    if (a.command == "check") != bool(a.what) or (a.command != "check") != bool(a.to):
        ap.error("check needs SOURCE, prepare, update, verify and graphics need --to")
    seen = [""]

    def tell(share, phase, left):
        line = f"{int(share * 100):3d} % {phase}" + (f", about {left} s left" if left is not None else "")
        if line != seen[0]:
            seen[0] = line
            print("\r" + line.ljust(50), end="", file=sys.stderr, flush=True)

    try:
        if a.command == "check":
            r = intake.identify(Path(a.what), intake.load_releases())
            print(f"Supported: {r['release']} ({r['kind']})")
            return 0
        if a.command == "verify":
            r = verify(Path(a.to), progress=Progress(tell))
            print("\nComplete and unchanged." if r["ok"] else "\n" + "\n".join(r["wrong"]))
            return 0 if r["ok"] else 3
        work = {"graphics": graphics, "update": update}.get(a.command, prepare)
        r = work(Path(a.to), Path(a.source) if a.source else None, progress=Progress(tell))
        print("\n" + json.dumps(r, indent=1))
        return 0
    except KeyboardInterrupt:
        print("\n" + HELP["CANCELLED"], file=sys.stderr)
        return 2
    except (Refused, OSError) as e:
        print("\n" + "\n".join(explain(e)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
