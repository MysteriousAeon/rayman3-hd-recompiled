#!/usr/bin/env python3
"""The Mac program as an app, for a private test on a Mac with an Apple processor (G6-P267).

    pack.py PROGRAM LIBS OUT.tar.gz      LIBS: the folder of libs.sh; libffmpeg.dylib and libmspack.dylib lie beside PROGRAM
    pack.py selftest

An archive and not a folder: it carries the links and the right to run, which a Windows disk does not. The same inputs give the same
bytes. No game data goes in. The program was never started; this makes a test possible, it does not replace one."""
import gzip
import io
import plistlib
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/linux"), str(ROOT / "tools/portability")]
import notices  # noqa: E402
import r3hd_play  # noqa: E402
import r3hd_settings  # noqa: E402
from r3hd_profile_env import profile_env  # noqa: E402

HERE = Path(__file__).resolve().parent
FRAMEWORK = "sdl/SDL3/SDL3.xcframework/macos-arm64_x86_64/SDL3.framework/Versions/A"
VULKAN = "mvk/MoltenVK/MoltenVK/dynamic/dylib/macOS/libMoltenVK.dylib"
APP = "Rayman3HD-test.app/Contents"
SYSTEM = ("/usr/lib/", "/System/Library/")
LGPL = ("libffmpeg.dylib", "libmspack.dylib")   # beside PROGRAM, from link.sh

SETTINGS = """# Rayman 3 HD Recompiled, Mac test build. One NAME=value or --option=value a line; # begins a comment.
# This copy is yours. Delete it to get the original back.
{}
"""

README = """Rayman 3 HD Recompiled: PRIVATE TEST BUILD FOR MAC

Never started on a Mac before you. It may do nothing at all. Please do not pass it on.

Needs: a Mac with an Apple processor, macOS 13 or newer, your own extracted game files (the folder with Default.xex).

1. Unpack this archive with a double click.
2. This build has no Apple certificate, so macOS blocks it when it came over the internet. In Terminal, in the folder you unpacked it to:
       xattr -dr com.apple.quarantine Rayman3HD-test.app
3. Start the app and choose the folder with your game files. They are only read.

Settings: ~/Library/Application Support/Rayman3HD-test/settings.txt (HD+ at first). Keyboard: W A S D, Space, E, Shift, Q, Return.
A controller should work as well.

If it fails, send the newest folder of ~/Library/Application Support/Rayman3HD-test/logs. It holds the log, the options and the kind of
Mac, no saved games and no game files. The paths in it can contain your user name.

What each test answers:
  a) does a window open at all        b) runtime.log: which Vulkan functions are missing, if any
  c) title screen, menu, first level  d) sound, controller, saving      e) speed and heat after ten minutes
"""


def libraries(data: bytes, arch=0x0100000C) -> tuple[list[str], int, bool, list[str]]:
    """(the libraries it loads, oldest macOS as major version, signed?, where @rpath leads) of the ARM64 part of a Mach-O file."""
    if data[:4] in (b"\xca\xfe\xba\xbe",):   # several processors in one file
        n = int.from_bytes(data[4:8], "big")
        parts = [[int.from_bytes(data[8 + 20 * i + 4 * k:12 + 20 * i + 4 * k], "big") for k in range(5)] for i in range(n)]
        part = next((p for p in parts if p[0] == arch), None)
        if not part:
            raise ValueError("no part for Apple processors")
        data = data[part[2]:part[2] + part[3]]
    word = lambda at: int.from_bytes(data[at:at + 4], "little")  # noqa: E731
    if word(0) != 0xFEEDFACF or word(4) != arch:
        raise ValueError("no program for Apple processors")
    at, libs, oldest, signed, paths = 32, [], 0, False, []
    for _ in range(word(16)):
        kind, size = word(at), word(at + 4)
        if kind in (0xC, 0x80000018, 0x8000001F):   # load, load if there, load and pass on
            start = at + word(at + 8)
            libs.append(data[start:data.index(b"\0", start)].decode())
        elif kind == 0x8000001C:
            start = at + word(at + 8)
            paths.append(data[start:data.index(b"\0", start)].decode())
        elif kind == 0x24:
            oldest = word(at + 8) >> 16
        elif kind == 0x32:
            oldest = word(at + 12) >> 16
        elif kind == 0x1D:
            signed = True
        at += size
    return libs, oldest, signed, paths


def settings() -> str:
    keyboard = r3hd_play.resolve_settings("hdplus", None, {}, None)["keyboard"]["args"]
    env = {**profile_env("hdplus"), **{k: v for k, v in r3hd_settings.frame_rate_plan("60", "off")["env"].items() if v}}
    return SETTINGS.format("\n".join([f"{k}={v}" for k, v in sorted(env.items())] + [
        "--gpu_plugin=xenos", "--license_mask=1", "--fullscreen=false", "--resolution_scale=1", "--log_flush_interval=1", "--log_max_files=2",
        "--bind_settings=None", "--bind_debug_overlay=None", "--mnk_mode=true", *keyboard]))


def contents(program: Path, libs: Path) -> dict:
    """{path in the archive: (bytes, may run) or the target of a link}"""
    vulkan = (libs / VULKAN).read_bytes()
    files = {f"{APP}/MacOS/r3hd": (program.read_bytes(), True),
             f"{APP}/MacOS/start": ((HERE / "start.sh").read_bytes().replace(b"\r\n", b"\n").replace(b"@XEX@", r3hd_play.XEX_SHA256.encode()), True),
             f"{APP}/lib/libMoltenVK.dylib": (vulkan, True),   # where the runtime looks first
             f"{APP}/Resources/settings.txt": (settings().encode(), False),
             **{f"{APP}/lib/{n}": ((program.parent / n).read_bytes(), True) for n in LGPL},   # the owner can exchange these two
             **{f"{APP}/Resources/{n}": (b, False) for n, b in notices.collect("macos", {"licenses/MoltenVK-LICENSE.txt": (libs / "mvk/MoltenVK/LICENSE").read_bytes()}).items()},
             f"{APP}/Info.plist": (plistlib.dumps({
                 "CFBundleExecutable": "start", "CFBundleIdentifier": "local.r3hd.mactest", "CFBundleName": "Rayman3HD-test", "CFBundlePackageType": "APPL",
                 "CFBundleShortVersionString": "0", "CFBundleVersion": "0", "LSMinimumSystemVersion": "13.0", "LSArchitecturePriority": ["arm64"],
                 "NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.games"}), False),
             "READ ME FIRST.txt": (README.encode(), False)}
    sdl = libs / FRAMEWORK
    frame = f"{APP}/Frameworks/SDL3.framework"
    for p in sorted(sdl.rglob("*")):
        if p.is_file():
            files[f"{frame}/Versions/A/{p.relative_to(sdl).as_posix()}"] = (p.read_bytes(), p.name == "SDL3")
    files[f"{frame}/Versions/Current"] = "A"
    for name in ("SDL3", "Headers", "Resources"):
        files[f"{frame}/{name}"] = f"Versions/Current/{name}"
    return files


def problems(files: dict) -> list[str]:
    """What would keep the app from starting, as far as the files show it."""
    out = []
    have = {"@rpath/SDL3.framework/Versions/A/SDL3": f"{APP}/Frameworks/SDL3.framework/Versions/A/SDL3", "@rpath/libMoltenVK.dylib": f"{APP}/lib/libMoltenVK.dylib",
            **{f"@rpath/{n}": f"{APP}/lib/{n}" for n in LGPL}}
    for path, what in files.items():
        if isinstance(what, str) or not (path.endswith((".dylib", "/SDL3")) or path.endswith("/MacOS/r3hd")):
            continue
        try:
            libs, oldest, signed, paths = libraries(what[0])
        except ValueError as e:
            out.append(f"{path}: {e}")
            continue
        out += [f"{path}: loads {x}, which is not in the app" for x in libs if not x.startswith(SYSTEM) and have.get(x) not in files]
        if oldest > 13:
            out.append(f"{path}: needs macOS {oldest}")
        if not signed:
            out.append(f"{path}: has no signature, Apple processors refuse it")
        if path.endswith("/MacOS/r3hd") and "@rpath/SDL3.framework/Versions/A/SDL3" not in libs:
            out.append(f"{path}: SDL is not linked")
        elif path.endswith("/MacOS/r3hd") and "@executable_path/../Frameworks" not in paths:
            out.append(f"{path}: does not look for SDL in the app")
        elif path.endswith("/MacOS/r3hd") and not all(f"@rpath/{n}" in libs for n in LGPL):
            out.append(f"{path}: FFmpeg and libmspack are not libraries of their own")
    return out


def write(files: dict, out: Path) -> None:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path, what in sorted(files.items()):
            info = tarfile.TarInfo(path)
            info.mtime = 1700000000
            if isinstance(what, str):
                info.type, info.linkname, info.mode = tarfile.SYMTYPE, what, 0o755
                tar.addfile(info)
            else:
                info.size, info.mode = len(what[0]), 0o755 if what[1] else 0o644
                tar.addfile(info, io.BytesIO(what[0]))
    with open(out, "wb") as f, gzip.GzipFile("", "wb", 6, f, mtime=0) as z:
        z.write(raw.getvalue())


def macho(libs=(), oldest=13, signed=True, arch=0x0100000C, paths=("@executable_path/../Frameworks",)) -> bytes:
    le = lambda *n: b"".join(x.to_bytes(4, "little") for x in n)  # noqa: E731
    cmds = []
    for x in libs:
        text = x.encode() + b"\0"
        text += b"\0" * (-len(text) % 8)
        cmds.append(le(0xC, 24 + len(text), 24, 0, 0, 0) + text)
    for x in paths:
        text = x.encode() + b"\0"
        text += b"\0" * (-(len(text) + 12) % 8)
        cmds.append(le(0x8000001C, 12 + len(text), 12) + text)
    cmds.append(le(0x32, 24, 1, oldest << 16, 0, 0))
    if signed:
        cmds.append(le(0x1D, 16, 0, 0))
    body = b"".join(cmds)
    return le(0xFEEDFACF, arch, 0, 2, len(cmds), len(body), 0, 0) + body


def selftest() -> int:
    ok = []
    sdl, app = "@rpath/SDL3.framework/Versions/A/SDL3", f"{APP}/MacOS/r3hd"
    own = [f"@rpath/{n}" for n in LGPL]
    base = {app: (macho([sdl, *own, "/usr/lib/libSystem.B.dylib"]), True), f"{APP}/Frameworks/SDL3.framework/Versions/A/SDL3": (macho(), True),
            **{f"{APP}/lib/{n}": (macho(), True) for n in LGPL}}
    ok.append(problems(base) == [])
    for bad in (macho(own), macho([sdl]), macho([sdl, *own, "/opt/homebrew/lib/x.dylib"]), macho([sdl, *own], 14), macho([sdl, *own], signed=False), macho([sdl, *own], arch=0x01000007), macho([sdl], paths=()), b"MZ"):
        ok.append(len(problems({**base, app: (bad, True)})) == 1)
    fat = b"\xca\xfe\xba\xbe" + b"".join(x.to_bytes(4, "big") for x in (1, 0x0100000C, 0, 64, len(macho()), 0))
    ok.append(libraries(fat.ljust(64, b"\0") + macho()) == ([], 13, True, ["@executable_path/../Frameworks"]))
    ok.append(len(problems({app: base[app]})) == 3)   # the files of SDL, FFmpeg and libmspack are missing
    text = settings()
    ok.append("R3HD_EDGE_SMOOTHING=corrected" in text and "--mnk_mode=true" in text and all(line.startswith(("#", "--", "R3HD_")) for line in text.splitlines() if line))
    print(f"MACOS_PACK_SELFTEST {'PASS' if all(ok) else 'FAIL'} {sum(ok)}/{len(ok)}")
    return 0 if all(ok) else 1


def main() -> int:
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    files = contents(Path(sys.argv[1]), Path(sys.argv[2]))
    bad = problems(files)
    if bad:
        sys.exit("\n".join(bad))
    write(files, Path(sys.argv[3]))
    print(f"MACOS_PACK OK {len(files)} files, {Path(sys.argv[3]).stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
