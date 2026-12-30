#!/usr/bin/env python3
"""D-541, D-542: the console setup (tools/portability/setup_device.py), its archive and the licence texts of the ports.
Made-up game files only.      g6p312_console_setup_regression.py [--window]      (--window: needs a display, Xvfb in the test container)"""
import gc
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(TOOLS / "portability"), str(TOOLS)]
import pack_setup  # noqa: E402
import r3hd_intake as intake  # noqa: E402
import setup_device as setup  # noqa: E402

GAME = {"Default.xex": b"xex" * 50, "GAMEDATAbin/a.bhf": b"abc" * 90000, "sub/deep/b.txt": b""}
MANIFEST = {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in GAME.items()}
RELEASE = [{"id": "made-up", "content": {"manifest": "none", "manifest_sha256": ""}, "executable": {"sha256": ""}, "package": {"title_id": "5841123F", "content_id": "00"}}]
count, failed = 0, []


def check(name, ok, detail=""):
    global count
    count += 1
    if not ok:
        failed.append(name)
        print("FAIL", name, detail)


def refused(call, code):
    try:
        call()
    except intake.Refused as e:
        return e.code == code or print("   got", e)
    return False


def lay(root: Path, files: dict) -> Path:
    for n, b in files.items():
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_bytes(b)
    return root


def everything(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def part(root: Path, text="one") -> dict:
    files = {"r3hd.nro": b"program " + text.encode(), "settings.txt": b"A=1 " + text.encode(), "legal/x.txt": b"x"}
    lay(root, files)
    d = {"schema": 1, "name": "Test console", "folder": "switch/r3hd", "content": "content", "free_mb": 1, "yours": ["settings.txt"], "version": text,
         "files": {n: [len(b), hashlib.sha256(b).hexdigest()] for n, b in files.items()}}
    (root / "setup.json").write_text(json.dumps(d))
    return setup.program(root)


def engine(t: Path):
    one, two = part(t / "p1"), part(t / "p2", "two")
    kw = dict(part=one, releases=RELEASE)
    tree = lay(t / "game", GAME)
    before = everything(tree)
    card = t / "card"
    lay(card, {"Nintendo/save": b"theirs", "switch/other.nro": b"other"})
    home = card / "switch/r3hd"
    check("without a game: refused, and nothing is left", refused(lambda: setup.prepare(card, **kw), "NO_GAME") and not home.exists())
    r = setup.prepare(card, tree, **kw)
    check("a folder with the game: complete", r["game"] == "new" and everything(home / "content") == before, r)
    check("the program's files", (home / "r3hd.nro").read_bytes() == b"program one" and (home / "legal/x.txt").is_file())
    check("other things on the card stay", (card / "Nintendo/save").read_bytes() == b"theirs" and (card / "switch/other.nro").is_file())
    check("nothing half-made is left", not [p for p in card.rglob("*") if "partial" in p.name or p.name.endswith(".new") or p.name == "content_new"])
    check("no path of this computer goes onto the card", str(t).encode() not in b"".join(everything(card).values()) and t.name.encode() not in b"".join(everything(card).values()))
    check("verify: complete", setup.verify(card, **kw)["ok"])
    lay(home, {"user/save": b"progress"})
    r = setup.prepare(card, part=two, releases=RELEASE)
    check("a new program without choosing the game", r["game"] == "kept" and (home / "r3hd.nro").read_bytes() == b"program two" and not r["kept"], r)
    check("settings nobody changed are renewed", (home / "settings.txt").read_bytes() == b"A=1 two")
    (home / "settings.txt").write_bytes(b"A=9")
    for again in range(2):   # the second time as well
        r = setup.prepare(card, **kw)
        check("changed settings stay, the new ones beside them", r["kept"] == ["settings.txt"] and (home / "settings.txt").read_bytes() == b"A=9"
              and (home / "settings_new.txt").read_bytes() == b"A=1 one", (again, r))
    check("saves stay", (home / "user/save").read_bytes() == b"progress")
    check("the program's own folder can be chosen too", setup.place(home, one) == home == setup.place(card, one))
    (home / "content/GAMEDATAbin/a.bhf").write_bytes(b"abd" * 90000)
    v = setup.verify(card, **kw)
    check("verify names a changed file", not v["ok"] and "a.bhf" in v["wrong"][0], v)
    check("damaged and no game chosen: refused", refused(lambda: setup.prepare(card, **kw), "NO_GAME"))
    stop = setup.Progress(stop=lambda: (home / "content_new.partial-x").exists() or bool(list(home.glob("content_new.partial-*"))))
    kept = everything(card)
    check("stopped while it writes", refused(lambda: setup.prepare(card, tree, progress=stop, **kw), "CANCELLED"))
    check("and everything is as before", everything(card) == kept and not list(home.glob("content_new*")))
    lay(home, {"content_new.partial-1/content/x": b"left by a cut off run"})
    r = setup.prepare(card, tree, **kw)
    check("repaired; the old folder is set aside, not deleted", setup.verify(card, **kw)["ok"] and Path(r["set_aside"]).name == "content_old"
          and (home / "content_old/GAMEDATAbin/a.bhf").is_file() and not list(home.glob("content_new*")), r)
    r = setup.prepare(card, home / "content", **kw)
    check("the card's own copy chosen as the source", r["game"] == "kept" and everything(home / "content") == before)
    check("the game's program chosen instead of its folder", setup.prepare(card, tree / "Default.xex", **kw)["game"] == "kept")
    check("a place inside the game folder", refused(lambda: setup.prepare(tree, tree, **kw), "OUTPUT_IN_SOURCE"))
    check("no such card", refused(lambda: setup.prepare(t / "gone", tree, **kw), "NO_PLACE"))
    lay(t / "c", {"Windows/System32/x": b""})
    check("the drive of Windows", refused(lambda: setup.prepare(t / "c", tree, **kw), "SYSTEM_DRIVE"))
    check("nothing set up yet", refused(lambda: setup.verify(t, **kw), "NOT_SET_UP"))
    (t / "file").write_bytes(b"no package")
    (t / "new").mkdir()
    check("another file", refused(lambda: setup.prepare(t / "new", t / "file", **kw), "NOT_XCONTENT") and not any((t / "new").iterdir()))
    (t / "update").write_bytes(intake._fake_header(ctype=0x000B0000))
    check("an update", refused(lambda: setup.prepare(t / "new", t / "update", **kw), "UNSUPPORTED_CONTENT") and not any((t / "new").iterdir()))
    free = setup.free
    setup.free = lambda p: 1000
    check("a full card", refused(lambda: setup.prepare(t / "new", tree, **kw), "NO_SPACE") and not any((t / "new").iterdir()))
    setup.free = free
    real = intake.identify, intake.extract
    package = lay(t / "dump", {"PACKAGE": b"p", "beside": b""}) / "PACKAGE"

    def extract(p, out, releases, progress):
        progress.begin("extract")
        lay(out / "content", GAME)
        return {}
    intake.identify, intake.extract = lambda p, r: {"kind": "package", "release": "made-up", "path": str(package)}, extract
    r = setup.prepare(t / "new", t / "dump", **kw)
    check("a package found in a folder", r["game"] == "new" and everything(t / "new/switch/r3hd/content") == before)
    check("a place beside the package", refused(lambda: setup.prepare(t / "dump", package, **kw), "OUTPUT_IN_SOURCE"))
    intake.identify, intake.extract = real
    check("the owner's files are as before", everything(tree) == before)
    (t / "p1/r3hd.nro").write_bytes(b"cut")
    check("a damaged setup", refused(lambda: setup.program(t / "p1"), "PROGRAM_DAMAGED"))
    seen = []
    p = setup.Progress(lambda *a: seen.append(a), clock=iter(range(1000)).__next__)
    p.plan([("extract", 100), ("verify", 100)])
    p.begin("extract")
    [p.add(10) for _ in range(10)]
    p.begin("verify")
    [p.add(10) for _ in range(10)]
    shares = [s for s, _, _ in seen]
    check("progress only goes forward, to the end", shares == sorted(shares) and shares[-1] == 1.0 and seen[-1][2] == 0, seen[-3:])
    source = (TOOLS / "r3hd_intake.py").read_text(encoding="utf-8") + (TOOLS / "portability/setup_device.py").read_text(encoding="utf-8")
    import re
    codes = set(re.findall(r'Refused\(\s*"([A-Z_]+)"', source)) - {"RELEASE_TABLE_SCHEMA", "MANIFEST_CHANGED", "NOT_A_DIRECTORY", "OUTPUT_EXISTS", "OUTPUT_PARENT_MISSING", "UNSAFE_PATH"}
    check("every reason has a text for people", codes <= set(setup.HELP), codes - set(setup.HELP))


def archive(t: Path):
    card, stage = t / "acard", t / "stage"
    lay(card, {"r3hd.nro": b"N", "settings.txt": b"s", "legal/a.txt": b"l"})
    (card / "content").mkdir()
    rows = lay(stage, {"app/python/pythonw.exe": b"py", "app/python/python311.zip": b"z", "app/licenses/Tcl-Tk-LICENSE.txt": b"t", "app/tools/other.py": b"o"})
    (stage / "payload.json").write_text(json.dumps({"files": {n: {"sha256": hashlib.sha256(b).hexdigest()} for n, b in everything(rows).items()}}))
    pack_setup.write(pack_setup.collect(card, stage, "9"), t / "a.zip", "Top")
    with zipfile.ZipFile(t / "a.zip") as z:
        z.extractall(t / "unpacked")
    top = t / "unpacked/Top"
    part_ = setup.program(top / "app/program")
    check("the archive's own list fits its files", part_["folder"] == "switch/r3hd" and set(part_["files"]) == {"r3hd.nro", "settings.txt", "legal/a.txt"})
    check("start files and guide", (top / pack_setup.START).is_file() and (top / pack_setup.START_SH).is_file() and (top / "README.txt").read_bytes().count(b"\r\n") > 40 and not (top / "app/tools/other.py").exists())
    import subprocess
    run = subprocess.run([sys.executable, "-B", str(top / "app/tools/portability/setup_device.py"), "check", str(t / "file")], capture_output=True, text=True, cwd=t)
    check("the unpacked tools run by themselves", run.returncode == 2 and "not an Xbox 360 package" in run.stderr, run)
    lay(card, {"content/Default.xex": b"x"})
    for name, act in (("game files in the content folder", lambda: None),
                      ("a file of the game under another name", lambda: (shutil.rmtree(card / "content"), lay(card, {"legal/b": GAME["Default.xex"]})))):
        act()
        real = intake.load_releases, intake.load_manifest
        intake.load_manifest = lambda r, f=real[1]: {**f(r), **MANIFEST}
        try:
            pack_setup.collect(card, stage, "9")
            check(name + " is refused", False)
        except ValueError as e:
            check(name + " is refused", "game" in str(e), e)
        intake.load_releases, intake.load_manifest = real


def licences():
    import notices
    if not (notices.SDK / "LICENSE").is_file():
        print("SKIP licences: no SDK folder here")
        return
    for port in notices.NAMES:
        r = notices.collect(port, {"licenses/MoltenVK-LICENSE.txt": b"-"} if port == "macos" else None)
        s = r["THIRD_PARTY_NOTICES.txt"].decode()
        check(f"{port}: FFmpeg, libmspack and how they are exchanged", all(x in s for x in ("0604b464", "30590772", "exchange")) and "licenses/FFmpeg-COPYING.LGPLv2.1.txt" in r)
        check(f"{port}: no words of another package", not any(x in s for x in ("librexruntime.so", "bin/r3hd", "Linux")))
        check(f"{port}: every text is named", all(n in s for n in r if n != "THIRD_PARTY_NOTICES.txt"))
    s = notices.notice("switch")
    check("switch: the console layer's author, commit and licence", "StevensND" in s and "66611e3dc6e53f40807561f1e855f1eda241ef4a" in s)


def window(t: Path):
    import time
    import tkinter as tk
    import r3hd_tool_words as words
    import setup_device_window as w
    rows = json.loads((words.ROOT / "config/settings/device_setup_tr.json").read_text(encoding="utf-8"))["strings"]
    import re
    source = re.sub(r'"\s*\n\s*f?"', "", (TOOLS / "portability/setup_device_window.py").read_text(encoding="utf-8")) + "\n".join(setup.HELP.values()) + (TOOLS / "portability/setup_device.py").read_text(encoding="utf-8")
    gone = [k for k in rows if not all(x in source for x in k.split("{}"))]
    check("every Turkish entry belongs to a text of the source", not gone, gone)
    check("every reason is translated", set(setup.HELP.values()) <= set(rows), set(setup.HELP.values()) - set(rows))
    tree, one = lay(t / "wgame", GAME), part(t / "w1")
    for language in ("en", "tr"):
        card = t / f"wcard_{language}"
        card.mkdir()
        root = tk.Tk()
        a = w.Window(root, language, one, RELEASE)
        words.now.missed.clear()

        def wait():
            end = time.time() + 20
            while a.worker and time.time() < end:
                root.update()
                time.sleep(0.01)
            return a.result
        a.start()
        check(f"{language}: no card chosen", a.worker is None and a.status.get() == words.show("Choose a folder first."))
        a.to.set(str(card))
        a.start()
        check(f"{language}: no game: says so", wait()[0] == "failed" and a.status.get() == words.show(setup.HELP["NO_GAME"]), a.status.get())
        a.source.set(str(tree))
        a.start()
        check(f"{language}: buttons rest while it works", str(a.go.cget("state")) == "disabled" and a.end.cget("text") == words.show("Stop"))
        check(f"{language}: set up", wait()[0] == "done" and (card / "switch/r3hd/content/Default.xex").is_file() and "switch" in a.status.get(), a.status.get())
        a.start("check")
        check(f"{language}: the card is checked", wait()[1]["ok"] and a.status.get() == words.show("Everything is complete and unchanged."), a.status.get())
        (card / "switch/r3hd/content/Default.xex").write_bytes(b"")
        a.start("check")
        check(f"{language}: a damaged card", not wait()[1]["ok"] and "Default.xex" in a.detail.get(), a.detail.get())
        a.start()
        a.close()
        check(f"{language}: Stop stops and the window stays", wait()[0] in ("failed", "done") and root.winfo_exists())
        a.start()
        wait()
        check(f"{language}: no text without a translation", not words.now.missed, words.now.missed)
        a.finish("done", {"game": "new", "kept": ["settings.txt"], "set_aside": "x", "home": "/media/a long name of a person/a long name of a card/switch/r3hd"})   # the longest answer
        root.geometry("560x440")
        root.update()
        cut = [c for f in root.winfo_children() for c in f.winfo_children() if c.winfo_rootx() + c.winfo_width() > root.winfo_rootx() + root.winfo_width() + 1]
        cut += [x for x in a.lines if x.winfo_height() < x.winfo_reqheight()]
        check(f"{language}: everything fits the smallest window", not cut, cut)
        if os.environ.get("R3HD_PICTURES"):
            shutil.copy("/tmp/fb/Xvfb_screen0", f"{os.environ['R3HD_PICTURES']}/setup_{language}.xwd")
        root.destroy()
        del a, root, wait, cut
        gc.collect()   # the toolkit's variables must go in this thread, not in the next window's worker


def main() -> int:
    real = intake.load_manifest
    with tempfile.TemporaryDirectory(prefix="r3hd_setup_") as d:
        t = Path(d).resolve()
        intake.load_manifest = lambda r: MANIFEST if r["id"] == "made-up" else real(r)
        engine(t)
        archive(t)
        if "--window" in sys.argv:
            window(t)
        intake.load_manifest = real
    licences()
    print(f"G6P312_CONSOLE_SETUP {'FAIL ' + str(len(failed)) if failed else 'PASS'} {count} checks")
    return 1 if failed else 0


if __name__ == "__main__":
    if "--window" in sys.argv:
        import r3hd_gui_test  # D-519: windows only on a private desktop
        r3hd_gui_test.private(__file__)
    sys.exit(main())
