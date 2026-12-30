#!/usr/bin/env python3
"""G6-P344 (D-575): the setup archives as a person gets them: unpacked, started with their own start file, up to a complete folder for the console.

    g6p344_setup_start_regression.py ARCHIVE.zip WORK [--source GAME_PACKAGE] [--only start,window,words]

ARCHIVE is the Switch setup or the Android graphics setup of a release. WORK is a new or empty folder; the test makes its folders in it.
start:  the start file opens the real window (seen on the screen by its title, owned by the archive's Python); what keeps it from opening is told.
window: the archive's own window, run by the archive's Python, with the owner's package: choose, first setup, check, update.      (needs --source)
words:  the start file with words behind it does the same without a window.      (needs --source)
Windows uses a private desktop (tools/r3hd_gui_test.py), Linux a screen of its own (R3HD_PRIVATE_DISPLAY). Before G6-P344 the start file ended at
once with code 0 and without a word, and the tests of the setup's functions could not see that."""
import argparse
import ctypes
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
WINDOWS = os.name == "nt"
TITLES = ("Rayman 3 HD Recompiled - Console Setup", "Rayman 3 HD Recompiled - Konsol Kurulumu")   # in the language of the computer
UPDATE = "Rayman 3 HD Switch update"
count, failed = 0, []

DRIVER = r'''
import json, sys, time, traceback
from pathlib import Path
tools, source, out, language = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4]
sys.path.insert(0, str(tools / "portability"))
import tkinter as tk
from tkinter import filedialog
import setup_device as setup
import setup_device_window as w
part, said = setup.program(), {}
root = tk.Tk()
a = w.Window(root, language, part)
root.report_callback_exception = lambda *e: said.setdefault("errors", []).append("".join(traceback.format_exception(*e))[-900:])
filedialog.askopenfilename = lambda **k: source
filedialog.askdirectory = lambda **k: place

def press(button, seconds=900):
    button.invoke()
    end = time.time() + seconds
    while a.worker and time.time() < end:
        root.update()
        time.sleep(.01)
    root.update()
    return {"status": a.status.get(), "detail": a.detail.get(), "result": repr(a.result)[:1500], "kind": a.result and a.result[0]}

def chooser(text):
    found = []
    def look(x):
        for c in x.winfo_children():
            if c.winfo_class() == "TButton" and str(c.cget("text")) == w.words.show(text):
                found.append(c)
            look(c)
    look(root)
    return found[0]

root.update()
said["visible"] = bool(root.winfo_viewable())
place = str(out / "Prepared files"); Path(place).mkdir()
said["nothing"] = press(a.go)["status"]
chooser("File...").invoke(); chooser("Choose...").invoke()
said["chosen"] = [a.source.get(), a.to.get()]
said["first"] = press(a.go)
if not a.only_graphics:
    said["check"] = press(a.test)
    place = str(out / "Small update"); Path(place).mkdir()
    chooser("Choose...").invoke()
    said["update"] = press(a.renew)
said["missed"] = sorted(w.words.now.missed)
Path(out / "said.json").write_text(json.dumps(said), encoding="utf-8")
root.destroy()
'''


def check(name, ok, detail=""):
    global count
    count += 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(detail)[-1500:], flush=True)
    if not ok:
        failed.append(name)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def titles() -> list:
    """(title, process, window) of every window on this test's own screen."""
    out = []
    if WINDOWS:
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        u.GetThreadDesktop.restype = ctypes.c_void_p

        def one(h, _):
            t, pid = ctypes.create_unicode_buffer(300), ctypes.c_ulong()
            u.GetWindowTextW(ctypes.c_void_p(h), t, 300)
            u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(pid))
            if t.value and u.IsWindowVisible(ctypes.c_void_p(h)):
                out.append((t.value, pid.value, h))
            return 1
        u.EnumDesktopWindows(ctypes.c_void_p(u.GetThreadDesktop(k.GetCurrentThreadId())), kind(one), None)
        return out
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    x.XDefaultRootWindow.restype = ctypes.c_ulong
    d = x.XOpenDisplay(None)
    if not d:
        return out
    d = ctypes.c_void_p(d)
    todo = [x.XDefaultRootWindow(d)]
    while todo:
        w = todo.pop()
        root, parent, kids, n, name = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint(), ctypes.c_char_p()
        if x.XFetchName(d, ctypes.c_ulong(w), ctypes.byref(name)) and name.value:
            out.append((name.value.decode("utf-8", "replace"), 0, w))
        if x.XQueryTree(d, ctypes.c_ulong(w), ctypes.byref(root), ctypes.byref(parent), ctypes.byref(kids), ctypes.byref(n)):
            todo += [kids[i] for i in range(n.value)]
    x.XCloseDisplay(d)
    return out


def command(top: Path, *words):
    start = next(top.glob("*.cmd" if WINDOWS else "*.sh"))
    if not WINDOWS:
        return ["sh", str(start), *map(str, words)]
    line = " ".join(f'"{x}"' for x in (start, *words))
    return f'cmd.exe /d /s /c "{line}"'   # as a double click does it


def launch(top, *words, seconds=900, env=None):
    r = subprocess.run(command(top, *words), stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds, cwd=top.parent, env=env)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def end_all(p):
    """Only what this test started."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    elif p.poll() is None:
        os.killpg(p.pid, 9)


def opens(top: Path):
    p = subprocess.Popen(command(top), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=top.parent, start_new_session=not WINDOWS)
    seen, end = [], time.time() + 60
    while time.time() < end and p.poll() is None and not seen:
        time.sleep(.2)
        seen = [x for x in titles() if x[0] in TITLES]
    time.sleep(1)
    check("the start file opens the setup's window, and it stays", seen and p.poll() is None, (seen, p.poll(), titles(), p.stdout.read() if p.poll() is not None else ""))
    if not seen:
        end_all(p)
        return
    if WINDOWS:
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h, name, n = k.OpenProcess(0x1000, 0, seen[0][1]), ctypes.create_unicode_buffer(600), ctypes.c_ulong(600)
        k.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, name, ctypes.byref(n))
        k.CloseHandle(ctypes.c_void_p(h))
        check("the window belongs to the archive's own Python", os.path.samefile(name.value, top / "app/python/python.exe"), name.value)
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(seen[0][2]), 0x0010, None, None)   # its own close button
        try:
            check("closed: the start file ends without an error", p.wait(20) == 0, p.returncode)
        except subprocess.TimeoutExpired:
            check("closed: the start file ends without an error", False, "still there")
            end_all(p)
    else:
        end_all(p)
        p.wait(20)


def troubles(top: Path, work: Path):
    """What a person sees when it does not start."""
    alone = work / "only the start file"
    alone.mkdir()
    shutil.copy2(next(top.glob("*.cmd" if WINDOWS else "*.sh")), alone)
    rc, said = launch(alone, seconds=30)
    check("started without the rest of the archive: says so", rc == 1 and "unpack the whole archive" in said, (rc, said))
    victim = top / "app/tools/r3hd_tool_words.py"
    victim.rename(victim.with_suffix(".gone"))
    rc, said = launch(top, seconds=60)
    victim.with_suffix(".gone").rename(victim)
    check("a missing part: the reason is on the screen and the code is not 0", rc == 1 and "r3hd_tool_words" in said and "did not start or ended with an error" in said and "add them to a report" in said, (rc, said))
    if not WINDOWS:
        rc, said = launch(top, seconds=60, env={k: v for k, v in os.environ.items() if k != "DISPLAY"})
        check("no screen: the reason and the way without a window", rc == 1 and "display" in said.lower() and "Without a window:" in said, (rc, said))
        fake = work / "fake"
        fake.mkdir()
        (fake / "python3").write_text(f'#!/bin/sh\ncase "$*" in *"import tkinter"*) exit 1;; esac\nexec {shutil.which("python3")} "$@"\n')
        (fake / "python3").chmod(0o755)
        rc, said = launch(top, seconds=60, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"})
        check("without Tk: names the package and the way without a window", rc == 1 and "python3-tk" in said and "Without a window:" in said, (rc, said))
        bare = work / "bare"
        bare.mkdir()
        for n in ("sh", "dirname"):
            (bare / n).symlink_to(shutil.which(n))
        rc, said = launch(top, seconds=60, env={"PATH": str(bare)})
        check("without Python: says so", rc == 1 and "Python 3 is needed" in said, (rc, said))


def console(top: Path, home: Path, name: str, small=False):
    """The folder for the console, looked at without the setup's own code."""
    part = json.loads((top / "app/program/setup.json").read_text(encoding="utf-8"))
    pins = json.loads((top / "app/config/native_renderer/shader_pack.json").read_text(encoding="utf-8"))["packs"]
    pack = home / "cache/native_renderer_shaders.bin"
    check(f"{name}: the graphics file is the pinned one, made here", pack.is_file() and sha(pack) in {v["sha256"] for v in pins.values()}, pack)
    wrong = []
    for n in part["files"]:
        if n == "r3hd.nro":
            continue
        own = "settings_native.txt" if n == "settings.txt" else n
        p = home / ("settings_new.txt" if n == "settings.txt" and small else n)
        if not p.is_file() or sha(p) != part["files"][own][1]:
            wrong.append(n)
    check(f"{name}: every file of the program, native settings", not wrong, wrong)
    there, packed = (home / "r3hd.nro").read_bytes(), (top / "app/program/r3hd.nro").read_bytes()
    at = struct.unpack_from("<I", packed, 0x18)[0]

    def menu(b):
        r = struct.unpack_from("<6Q", b, at + 8)
        return [b[at + x:at + x + n] for x, n in zip(r[::2], r[1::2])]
    a, b = menu(there), menu(packed)
    check(f"{name}: the program's code is untouched; name and version too", there[:at + 8] == packed[:at + 8] and a[1:] == b[1:])
    size = struct.unpack(">HH", a[0][a[0].index(b"\xff\xc0") + 5:][:4])
    check(f"{name}: the picture inside the program is a 256 x 256 JPEG and no longer the project's symbol", a[0][:2] == b"\xff\xd8" and a[0][-2:] == b"\xff\xd9" and size == (256, 256) and a[0] != b[0], size)
    settings = (home / ("settings_new.txt" if small else "settings.txt")).read_text(encoding="utf-8").splitlines()
    active = [x for x in settings if x and not x.startswith("#")]
    check(f"{name}: 720p in both modes and no numbers on the screen", not [x for x in active if x.startswith("R3HD_PLUME_")] and "R3HD_NATIVE_SCALE=1" in active and "R3HD_RENDERER=plume" in active, active)
    if small:
        check(f"{name}: no settings.txt, no saves, no game", not any((home / n).exists() for n in ("settings.txt", "user", "content")))
        return a[0]
    rows = [x.split("\t") for x in next((top / "app").rglob("content_manifest*.tsv")).read_text(encoding="utf-8").splitlines() if x]
    bad = [n for n, _, want in rows if not (home / "content" / n).is_file() or sha(home / "content" / n) != want]
    check(f"{name}: all {len(rows)} files of the game, by SHA-256", len(rows) > 900 and not bad and sum(p.is_file() for p in (home / "content").rglob("*")) == len(rows), bad[:5])
    return a[0]


def window(top, work, source, graphics):
    out = work / "from the window"
    out.mkdir()
    driver = work / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    python = [str(top / "app/python/python.exe"), "-I", "-B"] if WINDOWS else ["python3", "-B"]
    r = subprocess.run([*python, str(driver), str(top / "app/tools"), str(source), str(out), "tr" if WINDOWS else "en"], capture_output=True, timeout=1500)
    if not (out / "said.json").is_file():
        check("the window works", False, r.stdout + r.stderr)
        return
    said = json.loads((out / "said.json").read_text(encoding="utf-8"))
    check("window: visible, no error in it, every text translated", said["visible"] and not said.get("errors") and not said["missed"], said)
    check("window: asks for a folder first; the choosers take the game and the folder", said["nothing"] and said["chosen"] == [str(source), str(out / "Prepared files")], (said["nothing"], said["chosen"]))
    check("window: the first button does its work", said["first"]["kind"] == "done", said["first"])
    if graphics:
        pins = json.loads((top / "app/config/native_renderer/shader_pack.json").read_text(encoding="utf-8"))["packs"]
        made = out / "Prepared files/native_renderer_shaders.bin"
        check("window: the graphics file is the pinned one", made.is_file() and sha(made) in {v["sha256"] for v in pins.values()})
        return
    check("window: check and update do theirs", said["check"]["kind"] == "done" and "'ok': True" in said["check"]["result"] and said["update"]["kind"] == "done", (said["check"], said["update"]))
    one = console(top, out / "Prepared files/switch/r3hd", "first setup")
    two = console(top, out / "Small update" / UPDATE / "switch/r3hd", "update", small=True)
    check("the same picture both times", one == two)
    # copied over a console's folder that somebody has played with
    home = out / "Prepared files/switch/r3hd"
    own = {"settings.txt": b"R3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS=sdmc:/switch/r3hd/cache/native_renderer_shaders.bin\nR3HD_PLUME_OSD=1\n", "user/save": b"progress"}
    for n, b in own.items():
        (home / n).parent.mkdir(exist_ok=True)
        (home / n).write_bytes(b)
    (home / "r3hd.nro").write_bytes(b"old")
    shutil.copytree(out / "Small update" / UPDATE / "switch", out / "Prepared files/switch", dirs_exist_ok=True)
    rc, text = launch(top, "verify", "--to", out / "Prepared files")
    check("the update copied over it: settings and saves stay, and the start file's own check finds everything right", rc == 0 and "Complete and unchanged." in text and all((home / n).read_bytes() == b for n, b in own.items()), (rc, text))


def words(top, work, source, graphics):
    out = work / "with words"
    out.mkdir()
    rc, text = launch(top, "graphics" if graphics else "prepare", "--source", source, "--to", out)
    check("start file with words: done", rc == 0, (rc, text))
    if not graphics:
        console(top, out / "switch/r3hd", "with words")
    empty = work / "empty"
    empty.mkdir()
    rc, text = launch(top, "check", empty)
    check("start file with words: a refusal has a reason and its own code", rc == 2 and "There is no Rayman 3 HD" in text, (rc, text))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archive", type=Path)
    ap.add_argument("work", type=Path)
    ap.add_argument("--source", type=Path)
    ap.add_argument("--only", default="start,window,words")
    a = ap.parse_args()
    work = a.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if any(work.iterdir()):
        sys.exit(f"{work} is not empty")
    place = work / "a new folder (1)"
    with zipfile.ZipFile(a.archive) as z:
        z.extractall(place)
    top = next(place.iterdir())
    graphics = "graphics_only" in (top / "app/program/setup.json").read_text(encoding="utf-8")
    steps = a.only.split(",")
    if "start" in steps:
        opens(top)
        troubles(top, work)
    for name, act in (("window", window), ("words", words)):
        if name in steps:
            if a.source:
                act(top, work, a.source.resolve(), graphics)
            else:
                print("SKIP", name, "no --source")
    for p in list(work.iterdir()):   # all of it was made by this run: the folder was empty
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    print(f"G6P344_SETUP_START {'FAIL ' + str(failed) if failed else 'PASS'} {count} checks", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    import r3hd_gui_test
    r3hd_gui_test.private(__file__, timeout=1700)
    if not r3hd_gui_test.allowed():
        sys.exit("no private screen: xvfb-run with R3HD_PRIVATE_DISPLAY")
    sys.exit(main())
