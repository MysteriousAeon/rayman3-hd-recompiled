#!/usr/bin/env python3
"""One folder for a round of tests on real devices: a package for each platform, instructions of one page, and an inventory (G6-P309).

    device_test.py make OUT NAME PLAN.json      OUT must be new. PLAN names the files, the source and the tools (see plan() below)
    device_test.py check OUT                    every file is still what the inventory says

The packages are private: they hold translated game code. No game files go in. The desktop packages are the unchanged archives of the release
build with two small scripts beside them, which keep the test in its own folder and join the reports of its sessions into one file."""
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

HERE = {
    "windows-x64": """RAYMAN 3 HD RECOMPILED - test on Windows, about 10 minutes

Everything stays in this folder. The installed game, its saves and its settings are not touched.

1. Copy this folder to the SSD. Double-click "1 START TEST.cmd". The first time it unpacks the game and opens the settings page.
2. Choose your game files, then Play. Start a new game and play the first level until the game has saved.
3. While playing: change Resolution in the settings page once, then go on for a minute.
   If a controller is there, connect it now and press every button once.
4. Close the game. Play again, load the save, close it.
5. Double-click "2 MAKE REPORT.cmd".

Send one file: R3HD_REPORT.txt in this folder. To remove the test, delete this folder.
""",
    "linux-x64": """NOT PART OF THIS ROUND. The package is here so that every platform comes from the same source. If somebody wants to try it:

RAYMAN 3 HD RECOMPILED - test on Linux, about 10 minutes

Everything stays in this folder. The installed game, its saves and its settings are not touched.

1. Copy this folder into your home folder (not a Windows drive). In a terminal there:   sh start-test.sh
   The first time it unpacks the game, then the settings window opens.
2. Choose your game files, then Play. Start a new game and play the first level until the game has saved.
3. While playing: open the pause menu for twenty seconds, change Resolution in the settings window once, go on for a minute.
   If a controller is there, connect it now and press every button once.
4. Close the game. Play again, load the save, close it.
5. In the terminal:   sh make-report.sh

Send one file: R3HD_REPORT.txt in this folder. To remove the test, delete this folder.
""",
    "android": """RAYMAN 3 HD RECOMPILED - test on the Galaxy S23, about 20 minutes, most of it copying

1. Copy the .apk and your own Rayman 3 HD package from the Xbox 360 to the phone. Open the .apk in the phone's file app and allow the
   installation. About 4.5 GB must be free.
2. "Choose the game's package or a ZIP of its files". Wait for "All game files are in place and checked."
3. Play with the controls on the screen: new game, the first level for five minutes, until the game has saved.
   After four minutes the picture gets coarser for twenty seconds. That is a test the app does by itself.
4. Go to the home screen for a minute and come back. Then close the game, start it again and load the save.
5. On the app's first page: "Save a report about a problem".

Send one file: r3hd-report.zip. Also do step 5 when an earlier step failed. Please add one sentence: were the buttons on the screen in the
right place and large enough? Stop if the phone gets hot. To remove the test, remove the app; its saves go with it.
""",
    "switch": """RAYMAN 3 HD RECOMPILED - test on the Switch, about 5 minutes after copying: does the main menu appear?

1. Fill the memory card in ONE of these ways:
   a. A prepared folder: copy the folder "switch" in it to the top of the card. Folders that are there already are merged.
   b. The desktop setup: unpack the .zip on the computer, start "Prepare Switch files.cmd", choose your own Rayman 3 HD package of the
      Xbox 360 and a folder, press "First setup", and copy the folder "switch" from there to the top of the card. Nothing has to be extracted before. The archive's README.txt explains it, in Turkish too.
   c. By hand: the folder "r3hd" here into the folder "switch" of the card, your extracted game files into switch/r3hd/content.
   An earlier test version may stay on the card: a and b keep its saves.
2. The session on the console is in switch/r3hd/READ ME FIRST.txt, from START on.

Send one file: switch/r3hd/R3HD_REPORT.txt. Please add one sentence: did you see the main menu?
""",
    "linux-arm64": """NOT TESTED ON A REAL COMPUTER, AND NO DEVICE FOR IT IN THIS ROUND.
Only for somebody with a 64-bit ARM computer, a Vulkan driver and glibc 2.35 or newer. The steps are those of the folder linux-x64.
""",
    "macos-arm64": """NEVER STARTED ANYWHERE, AND NO DEVICE FOR IT IN THIS ROUND.
Only for somebody with an Apple processor. The READ ME in the archive says how to open it. The first question is whether a picture appears.
""",
}
START_CMD = """@echo off
cd /d "%~dp0"
if not exist game\\Rayman3HDRecompiled-Portable\\Settings.cmd (
  echo Unpacking, please wait...
  md game 2>nul
  "%SystemRoot%\\System32\\tar.exe" -xf "{package}" -C game || (echo The package could not be unpacked. & pause & exit /b 1)
)
cd game\\Rayman3HDRecompiled-Portable
call Settings.cmd
"""
REPORT_CMD = """@echo off
setlocal
cd /d "%~dp0"
set FOUND=
type nul > R3HD_REPORT.txt
for /f "delims=" %%D in ('dir /b /ad /on "game\\Rayman3HDRecompiled-Portable\\sessions" 2^>nul') do (
  if exist "game\\Rayman3HDRecompiled-Portable\\sessions\\%%D\\support_report.txt" (
    type "game\\Rayman3HDRecompiled-Portable\\sessions\\%%D\\support_report.txt" >> R3HD_REPORT.txt
    echo.>> R3HD_REPORT.txt
    set FOUND=1
  )
)
if defined FOUND (echo Done: R3HD_REPORT.txt) else (echo No session was found. Was the game started with "1 START TEST.cmd"?)
if not "%~1"=="quiet" pause
"""
START_SH = """#!/bin/sh
cd "$(dirname "$0")" || exit 1
if [ ! -x game/Rayman3HDRecompiled-Linux/Settings.sh ]; then
  echo "Unpacking, please wait..."
  mkdir -p game && tar xzf "{package}" -C game || {{ echo "The package could not be unpacked."; exit 1; }}
fi
XDG_DATA_HOME="$(pwd)/test-data"; export XDG_DATA_HOME; mkdir -p "$XDG_DATA_HOME"
exec ./game/Rayman3HDRecompiled-Linux/Settings.sh "$@"
"""
REPORT_SH = """#!/bin/sh
cd "$(dirname "$0")" || exit 1
: > R3HD_REPORT.txt
for f in test-data/r3hd/sessions/*/support_report.txt; do
  [ -f "$f" ] && { cat "$f"; echo; } >> R3HD_REPORT.txt
done
if [ -s R3HD_REPORT.txt ]; then echo "Done: R3HD_REPORT.txt"; else echo "No session was found. Was the game started with start-test.sh?"; exit 1; fi
"""


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def text(path: Path, content: str, windows: bool = False) -> None:
    path.write_bytes((content.replace("\n", "\r\n") if windows else content).encode("ascii"))


def make(out: Path, name: str, plan: dict) -> int:
    """plan: {"source": {...}, "tools": {...}, "limits": {platform: [...]}, "platforms": {platform: {"file": path, "evidence": text, "extra": {name: path}}}}"""
    if out.exists():
        sys.exit(f"{out} exists; a set is made once")
    unknown = set(plan["platforms"]) - set(HERE)          # a set may be for one platform only
    if unknown:
        sys.exit(f"unknown platforms: {sorted(unknown)}")
    out.mkdir(parents=True)
    rows = {}
    for platform, item in plan["platforms"].items():
        source, folder = Path(item["file"]), out / platform
        folder.mkdir()
        if source.is_dir():                                   # the card's folder
            shutil.copytree(source, folder / "r3hd")
        else:
            end = "".join(source.suffixes[-2:]) if source.name.endswith(".tar.gz") else source.suffix
            package = f"{name}-{platform}{end}"
            shutil.copyfile(source, folder / package)
            if platform == "windows-x64":
                text(folder / "1 START TEST.cmd", START_CMD.format(package=package), True)
                text(folder / "2 MAKE REPORT.cmd", REPORT_CMD, True)
            elif platform.startswith("linux"):
                text(folder / "start-test.sh", START_SH.format(package=package))
                text(folder / "make-report.sh", REPORT_SH)
        for file, extra in item.get("extra", {}).items():         # further files of a platform, such as the desktop setup of a console
            shutil.copyfile(extra, folder / f"{name}-{file}")
        text(folder / "START HERE.txt", HERE[platform], True)
        rows[platform] = {"evidence": item["evidence"], "limits": plan["limits"].get(platform, []), "files": {
            p.relative_to(out).as_posix(): {"bytes": p.stat().st_size, "sha256": digest(p)} for p in sorted(folder.rglob("*")) if p.is_file()}}
    (out / "INVENTORY.json").write_text(json.dumps({"name": name, "source": plan["source"], "tools": plan["tools"], "limits": plan["limits"].get("all", []),
                                                    "platforms": rows}, indent=1) + "\n", encoding="utf-8")
    lines = [f"{f['sha256']}  {n}" for r in rows.values() for n, f in r["files"].items()] + [f"{digest(out / 'INVENTORY.json')}  INVENTORY.json"]
    (out / "SHA256SUMS.txt").write_bytes(("\n".join(lines) + "\n").encode())
    return check(out)


def check(out: Path) -> int:
    said = {n: h for h, n in (line.split("  ", 1) for line in (out / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines())}
    there = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} - {"SHA256SUMS.txt"}
    wrong = sorted(n for n in said if n in there and digest(out / n) != said[n])
    game = sorted(n for n in there if n.lower().endswith((".xex", ".lvl", ".bik", ".hst", ".bnm")))
    for p in out.rglob("*.zip"):
        game += [f"{p.name}: {n}" for n in zipfile.ZipFile(p).namelist() if n.lower().endswith((".xex", ".lvl", ".bik", ".hst", ".bnm"))]
    print(f"DEVICE_TEST {'FAIL' if wrong or game or said.keys() != there else 'PASS'} files={len(there)} changed={wrong} missing={sorted(said.keys() - there)} "
          f"new={sorted(there - said.keys())} game_files={game}")
    return bool(wrong or game or said.keys() != there)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "make":
        sys.exit(make(Path(sys.argv[2]), sys.argv[3], json.loads(Path(sys.argv[4]).read_text(encoding="utf-8"))))
    if len(sys.argv) == 3 and sys.argv[1] == "check":
        sys.exit(check(Path(sys.argv[2])))
    sys.exit(__doc__)
