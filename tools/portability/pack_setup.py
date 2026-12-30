#!/usr/bin/env python3
"""The desktop setup of a console port as one archive (D-542):      pack_setup.py CARD STAGE OUT.zip VERSION [DXC]
The maker of the graphics file for the Android app (G6-P338):        pack_setup.py --android STAGE OUT.zip VERSION DXC

    CARD     the console's folder as its packer makes it (tools/portability/switch/pack.py), with an empty content folder
    STAGE    the Windows package's payload folder: its private Python is used, unchanged and checked
In Windows a double click on "Prepare Switch files.cmd" starts it; Linux and macOS use their own Python 3 with prepare_switch_files.sh.
    DXC      a checkout of the compiler's repository that config/native_renderer/shader_pack.json pins; without it the card has no native renderer
No game data goes in: a content folder with anything in it is refused, and so is any file of the game by its name and size."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))
import graphics_file  # noqa: E402
import r3hd_intake as intake  # noqa: E402

DATE = (2026, 1, 1, 0, 0, 0)
FORMER = [   # settings.txt of the test cards (native_test_1 to 5) and of the candidates v200_rc1 to rc3: nobody's own, so a new setup replaces them
    "0786daab4967b62f44b1a783bbc67d6c41d4e5c7ff478ba63bd78a8c4519dd57", "9b4d8cb336478bd5fa96c2ac3087145d99588578bd3ea1a84afd906477c7a5e0",
    "99a5f651fdf93b06f8bc25c4cb0d181535b20cafe58c12e3f0406178bc1b0da4", "21208c94f37208f2e874b0e09ea3783942603966aa6b4bfb68571e2c8a087f56"]
CONSOLES = {"r3hd.nro": {"name": "Nintendo Switch", "folder": "switch/r3hd", "content": "content", "free_mb": 1024, "yours": ["settings.txt"],
                         "picture": "r3hd.nro",   # the program that gets the game's own picture for the menu, on the owner's device (G6-P344)
                         "former": {"settings.txt": FORMER}}}
GRAPHICS = {"file": "cache/" + graphics_file.NAME, "settings": {"settings.txt": "settings_native.txt"}}
TOOLS = ("tools/portability/setup_device.py", "tools/portability/setup_device_window.py", "tools/portability/graphics_file.py", "tools/native_renderer/make_shader_pack.py",
         "tools/native_renderer/port_game_shaders.py", "config/native_renderer/shader_pack.json", "tools/r3hd_intake.py", "tools/stfs_extract.py", "tools/jpeg_baseline.py",
         "tools/r3hd_tool_words.py", "config/settings/device_setup_tr.json", "config/intake/known_releases.json")
CMD = """@echo off
rem Starts the setup with its own Python. Nothing is installed on this computer. With words behind it, it works without a window: --help
rem python.exe and not pythonw.exe: what goes wrong is then written here, and this window stays (G6-P344).
setlocal
if not exist "%~dp0app\\python\\python.exe" goto unpack
if not "%~1"=="" goto words
echo The setup opens in its own window. Leave this one open until you have finished.
"%~dp0app\\python\\python.exe" -I -B "%~dp0app\\tools\\portability\\setup_device_window.py"
if "%errorlevel%"=="0" exit /b 0
echo.
echo The setup did not start or ended with an error. The lines above say why; please add them to a report.
echo If files are missing, unpack the whole archive again, into a new folder.
pause
exit /b 1
:words
"%~dp0app\\python\\python.exe" -I -B "%~dp0app\\tools\\portability\\setup_device.py" %*
exit /b %errorlevel%
:unpack
echo Please unpack the whole archive first, then start this file again.
pause
exit /b 1
"""
START, START_SH = "Prepare Switch files.cmd", "prepare_switch_files.sh"
SH = """#!/bin/sh
# Linux on an Intel or AMD processor; needs Python 3.9 or newer. Elsewhere (macOS, Linux on ARM) it is not tested, and it cannot make the graphics
# file of the native renderer there. With words behind it, it works without a window: sh prepare_switch_files.sh --help
here=$(cd "$(dirname "$0")" && pwd) || exit 1
tool="$here/app/tools/portability/setup_device.py"
[ -f "$tool" ] || { echo "Please unpack the whole archive first, then start this file again."; exit 1; }
command -v python3 >/dev/null || { echo "Python 3 is needed (package python3)."; exit 1; }
python3 -c "import sys; sys.exit(sys.version_info < (3, 9))" || { echo "Python 3.9 or newer is needed. This is $(python3 -V)."; exit 1; }
if [ $# -gt 0 ]; then exec python3 -B "$tool" "$@"; fi
other="Without a window:  sh prepare_switch_files.sh prepare --source YOUR_GAME --to FOLDER"
python3 -c "import tkinter" 2>/dev/null || { echo "The window needs Tk (package python3-tk)."; echo "$other"; exit 1; }
python3 -B "$here/app/tools/portability/setup_device_window.py" && exit 0
echo
echo "The setup did not start or ended with an error. The lines above say why; please add them to a report."
echo "$other"
exit 1
"""


def text(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def forbidden(name: str, data: bytes) -> str:
    """Why a file must not go to anybody: made from the game's shaders."""
    if data[:4] == b"R3SP" or name.rsplit("/", 1)[-1] == graphics_file.NAME:
        return "a graphics file"
    return "a program with the game's shaders" if b"R3PLUME private build: shaders of the title" in data and name.endswith((".nro", ".so", ".exe", ".dll")) else ""


def python_files(stage: Path) -> dict:
    files = {}
    for name, sha in payload_rows(stage).items():
        if not name.startswith("app/python/") and name != "app/licenses/Tcl-Tk-LICENSE.txt":
            continue
        data = (stage / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"{name} is not the file the payload lists")
        if "scene_gl" not in name:
            files[name] = data
    if "app/python/pythonw.exe" not in files:
        raise ValueError(f"{stage} has no private Python")
    return files


def tools() -> dict:
    files = {"app/" + name: text(ROOT / name) for name in TOOLS}
    for r in intake.load_releases():
        files["app/" + r["content"]["manifest"]] = text(ROOT / r["content"]["manifest"])
    files["app/licenses/Rayman3HDRecompiled-LICENSE.txt"] = text(ROOT / "LICENSE")
    return files


def checked(files: dict) -> dict:
    game = {(size, sha) for r in intake.load_releases() for size, sha in intake.load_manifest(r).values() if size}
    bad = [n for n, d in files.items() if (len(d), hashlib.sha256(d).hexdigest()) in game]
    if bad:
        raise ValueError("files of the game: " + ", ".join(bad))
    bad = [f"{n} ({why})" for n, d in files.items() if (why := forbidden(n, d))]
    if bad:
        raise ValueError("made from the game: " + ", ".join(bad))
    return files


def collect_android(stage: Path, version: str, dxc: Path) -> dict:
    part = {"schema": 1, "name": "Android", "folder": "android", "graphics_only": True, "files": {}, "yours": [], "version": version}
    files = {**tools(), **python_files(stage), **{"app/" + n: d for n, d in graphics_file.package_files(dxc).items()}}
    files["app/program/setup.json"] = (json.dumps(part, indent=1) + "\n").encode()
    files["Make the graphics file.cmd"] = CMD.replace("\n", "\r\n").encode()
    files["make_graphics_file.sh"] = SH.replace(START_SH + " prepare", "make_graphics_file.sh graphics").replace(START_SH, "make_graphics_file.sh").encode()
    files["README.txt"] = text(HERE / "android/GRAPHICS_FILE.txt").replace(b"\n", b"\r\n")
    return checked(files)


def collect(card: Path, stage: Path, version: str, dxc: Path = None) -> dict:
    console = next((v for k, v in CONSOLES.items() if (card / k).is_file()), None)
    if console is None:
        raise ValueError(f"{card} is no console's folder")
    if any((card / console["content"]).rglob("*")):
        raise ValueError("the content folder is not empty: game files never go into a package")
    native = {}
    if dxc is not None:
        if not (card / "settings_native.txt").is_file():
            raise ValueError("the console's folder has no settings_native.txt")
        native = {"graphics": GRAPHICS}
    files, listed = {}, {}
    for p in sorted(card.rglob("*")):
        if p.is_file():
            data, name = p.read_bytes(), p.relative_to(card).as_posix()
            listed[name] = [len(data), hashlib.sha256(data).hexdigest()]
            files["app/program/" + name] = data
    files["app/program/setup.json"] = (json.dumps({"schema": 1, **console, **native, "version": version, "files": listed}, indent=1) + "\n").encode()
    files.update({**tools(), **python_files(stage)})
    if dxc is not None:
        files.update({"app/" + n: d for n, d in graphics_file.package_files(dxc).items()})
    files[START] = CMD.replace("\n", "\r\n").encode()
    files[START_SH] = SH.encode()
    files["README.txt"] = text(HERE / "switch/INSTALL.txt").replace(b"\n", b"\r\n")
    return checked(files)


def payload_rows(stage: Path) -> dict:
    d = json.loads((stage / "payload.json").read_text(encoding="utf-8"))["files"]
    return {r["path"]: r["sha256"] for r in d} if isinstance(d, list) else {k: v["sha256"] for k, v in d.items()}


def write(files: dict, out: Path, top: str) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(f"{top}/{name}", DATE)
            info.compress_type, info.create_system = zipfile.ZIP_DEFLATED, 3
            info.external_attr = (0o755 if name.endswith((".sh", "/dxc")) else 0o644) << 16
            z.writestr(info, data)


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6) or (sys.argv[1] == "--android" and len(sys.argv) != 6):
        sys.exit(__doc__)
    if sys.argv[1] == "--android":
        made, top = collect_android(Path(sys.argv[2]), sys.argv[4], Path(sys.argv[5])), "Rayman3HD-Android-graphics"
    else:
        made, top = collect(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[4], Path(sys.argv[5]) if len(sys.argv) == 6 else None), "Rayman3HD-Switch-setup"
    write(made, Path(sys.argv[3]), top)
    print(f"PACK_SETUP OK {len(made)} files, {Path(sys.argv[3]).stat().st_size >> 20} MB")
