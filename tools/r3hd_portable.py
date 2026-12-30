#!/usr/bin/env python3
"""Portable first-run preparation; uses the installed application's existing home layout.

Packaged at app/tools/r3hd_portable.py. No registry, shortcut, network or migration.
The top-level command files call this before the unchanged native launcher.
"""
import argparse
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import struct
import sys

# The pinned embedded Python deliberately omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_installer as engine

# D-126: fixed paths, never a manifest-controlled exemption or a DLL search path.
# LX-4 (E-375): the Linux package is the same portable layout; its replaceable LGPL libraries are shared objects.
LINUX = os.name != "nt"
REPLACEABLE_LGPL = (frozenset(("bin/libffmpeg.so", "bin/libmspack.so")) if LINUX
                    else frozenset(("bin/ffmpeg.dll", "bin/mspack.dll")))
HOME_DIRS = ("profiles", "cache", "sessions", "save_history", "mods")


MACHINES = {62: ("x86-64", ("x86_64", "amd64")), 183: ("ARM64", ("aarch64", "arm64"))}   # ELF number: name, names of uname


def game_machine(home):
    """The processor type the packaged game was made for (its ELF header); x86-64 when it cannot be read."""
    try:
        with (home / "bin" / "r3hd").open("rb") as f:
            number = struct.unpack_from("<H", f.read(20), 18)[0]
    except (OSError, struct.error):
        number = 62
    return number if number in MACHINES else 62


def check_lgpl_so(path, rel):
    number = game_machine(path.parents[1])
    name = MACHINES[number][0]
    if not path.is_file():
        raise engine.Refusal("PORTABLE_LGPL_MISSING", f"{rel}: restore the original or supply a compatible Linux {name} shared library")
    # Structural check only (ELF64, little-endian, ET_DYN, the game's processor); symbols and ABI are judged by the loader/runtime.
    with path.open("rb") as f:
        head = f.read(20)
    if (len(head) != 20 or head[:4] != b"\x7fELF" or head[4] != 2 or head[5] != 1
            or struct.unpack_from("<H", head, 16)[0] != 3 or struct.unpack_from("<H", head, 18)[0] != number):
        raise engine.Refusal("PORTABLE_LGPL_FORMAT", f"{rel}: expected a Linux {name} ELF shared library; restore the original or rebuild it")


def check_platform_linux(requires=None, number=62):
    machine = os.uname().machine.lower()
    if not sys.platform.startswith("linux") or machine not in MACHINES[number][1] or sys.maxsize <= 2 ** 32:
        raise engine.Refusal("UNSUPPORTED_OS", f"{sys.platform} {machine}: this package needs Linux on {MACHINES[number][0]}")
    if sys.version_info < (3, 10):
        raise engine.Refusal("UNSUPPORTED_OS", "Python 3.10 or newer is required")
    check_linux_baseline(requires or {}, linux_runtime_versions)


def _version(text):
    return tuple(int(x) for x in re.findall(r"\d+", text or "")) or (0,)


def linux_runtime_versions():
    """B7 (E-378): this system's glibc version and the newest GLIBCXX_ version its libstdc++.so.6 provides."""
    glibc = (os.confstr("CS_GNU_LIBC_VERSION") or "").split()[-1:] or [None]
    glibcxx = None
    try:
        import ctypes
        ctypes.CDLL("libstdc++.so.6")
        with open("/proc/self/maps", encoding="utf-8", errors="replace") as maps:
            path = next((line.split(None, 5)[5].strip() for line in maps
                         if len(line.split(None, 5)) == 6 and "libstdc++.so.6" in line), None)
        if path:
            with open(path, "rb") as f:
                found = set(re.findall(rb"GLIBCXX_(\d+\.\d+(?:\.\d+)?)\x00", f.read()))
            glibcxx = max((v.decode() for v in found), key=_version, default=None)
    except OSError:
        pass
    return {"glibc": glibc[0], "glibcxx": glibcxx}


def check_linux_baseline(requires, versions):
    """Refuse early, with the versions, when the system is older than the package's recorded floor (payload.json
    requires.glibc / requires.glibcxx) instead of letting the loader fail with "version GLIBC_x not found"."""
    need = {k: requires.get(k) for k in ("glibc", "glibcxx") if requires.get(k)}
    if not need:
        return
    have = versions()
    old = [f"{'glibc' if k == 'glibc' else 'libstdc++ (GLIBCXX)'} {v} or newer (this system: {have.get(k) or 'not found'})"
           for k, v in need.items() if not have.get(k) or _version(have[k]) < _version(v)]
    if old:
        raise engine.Refusal("UNSUPPORTED_OS", "This Linux Experimental build needs " + " and ".join(old) +
                             ". Use a current distribution (see app/README-LINUX.txt, REQUIREMENTS).")


def desktop_message(text, run=subprocess.run):
    """E-379: a message a person started from the application menu can see (no terminal): kdialog, zenity or
    notify-send when present; always printed too."""
    print(text, file=sys.stderr)
    for argv in (["kdialog", "--error", text], ["zenity", "--error", "--text", text],
                 ["notify-send", "Rayman 3 HD Recompiled", text]):
        if shutil.which(argv[0]):
            try:
                run(argv, timeout=600, check=False)
                return argv[0]
            except (OSError, subprocess.SubprocessError):
                pass
    return None


def ask_preset(log, ask=input):
    """E-377: the installer's preset page for a new Linux home (Windows shows it in setup, and the portable ZIP opens
    the Settings window). Same choices and names (registry preset_ui, "HD+ (Recommended)"); Enter keeps the
    installer's preselection, HD+ since G6-P176 (D-392). Custom starts on Vanilla, as the installer does;
    ./Settings.sh changes it."""
    ui = engine.presets.load_registry().get("preset_ui", {})
    keys = ("vanilla", "hdplus", "custom")
    default = str(keys.index(engine.presets.FRESH_PRESET) + 1)
    log("How should the game look? You can change this at any time with ./Settings.sh.")
    for i, k in enumerate(keys, 1):
        log(f"  {i}  {ui.get(k, {}).get('name', k)} - {ui.get(k, {}).get('text', '')}")
    while True:
        answer = ask(f"Preset (1-3, Enter = {default}): ").strip()
        if answer in ("", "1", "2", "3"):
            return keys[int(answer or default) - 1]


def check_lgpl_dll(path, rel):
    if LINUX:
        return check_lgpl_so(path, rel)
    if not path.is_file():
        raise engine.Refusal("PORTABLE_LGPL_MISSING", f"{rel}: restore the original or supply a compatible Windows x64 DLL")
    # Structural check only; exports, ABI, decoder support and dependencies are judged by the loader/runtime.
    try:
        with path.open("rb") as f:
            head = f.read(64)
            if len(head) != 64 or head[:2] != b"MZ":
                raise ValueError()
            offset = struct.unpack_from("<I", head, 60)[0]
            if offset > path.stat().st_size - 26:
                raise ValueError()
            f.seek(offset)
            pe = f.read(26)
            if (pe[:4] != b"PE\0\0" or struct.unpack_from("<H", pe, 4)[0] != 0x8664
                    or not struct.unpack_from("<H", pe, 22)[0] & 0x2000
                    or struct.unpack_from("<H", pe, 24)[0] != 0x20B):
                raise ValueError()
    except (ValueError, struct.error):
        raise engine.Refusal("PORTABLE_LGPL_FORMAT", f"{rel}: expected a Windows x64 PE32+ DLL; restore the original or rebuild it") from None


def is_reserved_name(name):
    """A name that Windows does not allow or gives to a device, such as NUL or COM1.txt."""
    if hasattr(ntpath, "isreserved"):  # Python 3.13; its predecessor below is gone in 3.15
        return ntpath.isreserved(name)
    return PureWindowsPath(name).is_reserved()


def safe_path(rel):
    if not isinstance(rel, str):
        return False
    try:
        parts = engine.intake.safe_parts(rel)
    except engine.intake.Refused:
        return False
    return not any(is_reserved_name(part) for part in parts)


def reject_links(paths):
    pending = list(paths)
    while pending:
        path = pending.pop()
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if getattr(info, "st_file_attributes", 0) & 0x400 or path.is_symlink():
            raise engine.Refusal("PORTABLE_LINK", "Linked files/directories are unsupported; use an independent copy")
        if path.is_dir():
            pending.extend(path.iterdir())


def check_files(home):
    package = engine.read_json(home / "portable.json")
    if package.get("schema") != 1 or package.get("data_model") != "beside-application":
        raise engine.Refusal("PORTABLE_DAMAGED", "Unsupported portable manifest; extract a fresh ZIP")
    for rel, info in package["files"].items():
        if not safe_path(rel) or not (home / rel).resolve().is_relative_to(home):
            raise engine.Refusal("PORTABLE_DAMAGED", "Unsafe manifest path")
        p = home / rel
        if rel in REPLACEABLE_LGPL:
            check_lgpl_dll(p, rel)
            continue
        if not p.is_file() or p.stat().st_size != info["size"] or engine.sha256(p) != info["sha256"]:
            raise engine.Refusal("PORTABLE_DAMAGED", f"{rel}: extract a fresh ZIP; keep your user files")
    # Unlisted program files can change DLL/tool loading. Mutable user files are outside these directories.
    actual = {p.relative_to(home).as_posix() for folder in ("app", "bin")
              for p in (home / folder).rglob("*") if p.is_file()}
    expected = {p for p in package["files"] if p.startswith(("app/", "bin/"))}
    if actual - expected - {"bin/install.json"}:
        raise engine.Refusal("PORTABLE_DAMAGED", "Unlisted program files; extract into a new folder")
    return engine.load_payload(home, verify=False)


def check_portable_recovery(home):
    """Only the existing portable transaction may be recovered in a managed home."""
    journal = home / engine.TXN
    staging = list(home.glob(".staging-*"))
    old = list(home.glob(".old-*"))
    if any(not re.fullmatch(r"\.(staging|old)-[0-9]+", path.name) for path in staging + old):
        raise engine.Refusal("PORTABLE_RECOVERY", "Unexpected transaction folder; keep it and check the portable home")
    reject_links([journal, home / (engine.TXN + ".tmp"), *staging, *old])
    if journal.exists() and not journal.is_file():
        raise engine.Refusal("PORTABLE_RECOVERY", "Expected a portable transaction journal file")
    if journal.is_file():
        record = engine.read_json(journal)
        allowed = {"data", "settings.json", engine.STATE, engine.HOME_MARK}
        if (not isinstance(record, dict) or record.get("schema") != engine.SCHEMA
                or record.get("state") not in ("committing", "committed")
                or not re.fullmatch(r"\.staging-[0-9]+", str(record.get("staging")))
                or record.get("old") != record["staging"].replace(".staging-", ".old-", 1)
                or not isinstance(record.get("items"), list)
                or any(not isinstance(item, str) or item not in allowed for item in record["items"])):
            raise engine.Refusal("PORTABLE_RECOVERY", "Invalid portable transaction journal; preserve it for recovery")


def check_managed_home(home):
    # A directory named settings.json must not be mistaken for a missing settings file.
    for names, is_directory in ((HOME_DIRS + ("data", "data/content"), True),
                                (("settings.json", engine.STATE, engine.HOME_MARK, "data/intake.json"), False)):
        for name in names:
            path = home / name
            if path.exists() and not (path.is_dir() if is_directory else path.is_file()):
                raise engine.Refusal("PORTABLE_LAYOUT", f"Unexpected item at {name}; preserve it and check the portable home")


def check_managed_data_replacement(home, release):
    data = home / "data"
    if not data.is_dir():
        return
    content = data / "content"
    manifest = engine.intake.load_manifest(release)
    if (any(p.name not in {"content", "intake.json", "play_icon.ico"} for p in data.iterdir())
            or any(p.is_file() and p.relative_to(content).as_posix() not in manifest for p in content.rglob("*"))):
        raise engine.Refusal("PORTABLE_DATA_FILES", "Preserve the unrecognized files under data/ outside this home before importing again")


# G6-P170 (D-387): refusals about the copy the RecompLauncher player picked (or its absence); Easy Setup reopens the row.
INPUT_CODES = frozenset(("PACKAGE_REQUIRED", "RELEASE_MISMATCH", "NOT_XCONTENT", "UNSUPPORTED_TITLE",
                         "UNSUPPORTED_VERSION", "UNSUPPORTED_CONTENT", "CORRUPT_HEADER", "TRUNCATED", "CORRUPT_PACKAGE",
                         "TREE_MISMATCH", "NOTHING_FOUND", "AMBIGUOUS", "UNREADABLE", "SOURCE_CHANGED", "NOT_A_DIRECTORY"))


def input_refusal(exc):
    exc.wrong_input = exc.code in INPUT_CODES
    return exc


class LauncherProgress(engine.Progress):
    """G6-P170 (D-387): RecompLauncher's `progress <0-1> <text>` lines from the engine's real byte progress (D-068).
    The shown fraction never decreases; staging is mapped into 0.05-0.95 so the commit and the final check stay below 1."""

    def __init__(self, out=print):
        super().__init__(emit=self._line)
        self.out, self.shown, self.label = out, 0.0, ""

    def say(self, fraction, text):
        self.shown = max(self.shown, min(1.0, fraction))
        self.out(f"progress {self.shown:.3f} {text}", flush=True)

    def _line(self, line):
        kind, _, rest = line.partition(" ")
        if kind == "R3HD_STEP":
            self.label = rest.partition(" ")[2]
        elif kind == "R3HD_PROGRESS":
            self.say(0.05 + 0.9 * int(rest.split(" ", 1)[0]) / 1000, self.label)


def recorded_settings(previous):
    """G6-P176 (D-392): the settings an earlier preparation of this home recorded (installer.json), if they still
    resolve; None for a new home or an unusable record."""
    data = previous.get("settings") if isinstance(previous, dict) else None
    if not isinstance(data, dict):
        return None
    try:
        engine.presets.resolve(engine.presets.load_registry(), settings=data)
    except engine.presets.Refused:
        return None
    return data


def prepare(home, source=None, *, releases=None, ask=False, log=print, preset=None, managed=False, progress=None):
    home = home.resolve()
    # User-data junctions could silently share saves with another copy. Refuse rather than follow them.
    paths = (*engine.USER_ITEMS, "data", "app", "bin")
    if managed:
        paths += ("cache", "portable.json", "payload.json", engine.STATE, engine.HOME_MARK, engine.LOCK)
    reject_links(home / name for name in paths)
    payload = check_files(home)
    if LINUX:
        check_platform_linux(payload.get("requires") if isinstance(payload, dict) else None, game_machine(home))
    else:
        engine.check_platform(vc_dir=home / "bin")  # Validate the pinned application-local CRT.
        if sys.getwindowsversion().build < 18362:
            raise engine.Refusal("UNSUPPORTED_OS", "Portable UTF-8 paths require Windows 10 version 1903 or newer")
    engine.check_not_running(home if managed else None)
    # Never fall back to an installed home or system user-data folder on access failure.
    with engine.Lock(home):
        if managed:
            check_portable_recovery(home)
        engine.recover(home, log)
        if managed:
            check_managed_home(home)
        previous = engine.read_state(home)
        same_payload = previous is not None and previous["payload_id"] == payload["payload_id"]
        if previous and (previous.get("distribution") != "portable" or not (same_payload or managed)):
            raise engine.Refusal("PORTABLE_UPDATE_REQUIRED", "Extract a fresh ZIP into a new folder; copy user files explicitly")
        # G6-P170 (D-387): a managed update reconciles only the same or a newer version, as the installer (DOWNGRADE).
        if (managed and previous and not same_payload and previous.get("version") != payload["version"]
                and engine.version_key(payload["version"]) < engine.version_key(previous["version"])):
            raise engine.Refusal("PORTABLE_DOWNGRADE", f"This folder was set up by {previous['version']}, which is newer "
                                 f"than {payload['version']}. Reinstall {previous['version']} or newer; nothing was changed")
        releases = releases if releases is not None else engine.load_releases()
        release = engine.required_release(payload, releases)
        src = None
        if managed and source is not None:
            try:
                # G6-P170 (D-387): the package file, or a verified extracted folder (its Default.xex at the top).
                tree = source.is_dir() and (source / "Default.xex").is_file()
                if (not source.is_absolute() or not (source.is_file() or tree) or source.resolve().is_relative_to(home)
                        or home.is_relative_to(source.resolve())):
                    raise engine.Refusal("PACKAGE_REQUIRED", "Choose the original Xbox 360 package file, or its verified "
                                         "extracted folder, outside this installation")
                src = engine.check_source(source, releases)
                if src["kind"] not in ("package", "tree") or src["release"] != release["id"]:
                    raise engine.Refusal("RELEASE_MISMATCH", "The selected copy does not match this application")
            except engine.Refusal as e:
                raise input_refusal(e)
        # Hash all game files, including same-size corruption, before any launch.
        data = engine.data_state(home, release, full=True)
        if data["state"] != "ok" and source is None and ask:
            log("Game data is missing or damaged. Supply your legally obtained Xbox 360 Rayman 3 HD package")
            log("or its verified extracted content folder. Nothing is downloaded. Blank cancels.")
            answer = input("Package / content path: ").strip().strip('"')
            source = Path(answer) if answer else None
        if data["state"] != "ok" and source is None:
            remedy = "use Set Up Again and select your Xbox 360 package" if managed else "run Play.cmd and supply your package"
            raise input_refusal(engine.Refusal("PACKAGE_REQUIRED", f"Game data {data['state']}; {remedy}"))
        s = engine.settings_state(home)
        if s["state"] == "invalid":
            raise engine.Refusal("SETTINGS_INCOMPATIBLE", s.get("detail", "Keep settings.json and repair it explicitly"))
        recorded = recorded_settings(previous) if s["state"] == "missing" else None
        if preset not in ("vanilla", "hdplus", "custom"):  # E-379: the Linux setup window passes its choice
            # G6-P176 (D-392): a new home starts with HD+; an explicit choice (the Linux setup window, the
            # RecompLauncher setup option) wins. Only a missing settings.json of a home never set up is written.
            preset = (ask_preset(log) if LINUX and ask and s["state"] == "missing" and recorded is None
                      else engine.presets.FRESH_PRESET)
        if s["state"] == "ok":
            settings = engine.presets.load_settings_file(home / "settings.json")
        elif recorded is not None:
            # G6-P176 (D-392): a home that was set up before keeps its recorded profile when settings.json was
            # deleted, as the installer's repair does; Set Up Again never turns it into the fresh default.
            settings = recorded
        else:
            settings = engine.settings_from_args(preset, "vanilla" if preset == "custom" else None, (), False, home,
                                                 fresh=True)
        if same_payload and data["state"] == "ok" and s["state"] == "ok":
            if LINUX:
                engine.write_play_icon(home)  # E-379: kept when present; made while the package is still there
            if managed:
                for folder in HOME_DIRS:
                    (home / folder).mkdir(exist_ok=True)
            return {"home": str(home), "data": "verified", "version": payload["version"]}
        staging = home / f".staging-{os.getpid()}"
        staging.mkdir()
        try:
            items = []
            if data["state"] != "ok":
                if managed:
                    check_managed_data_replacement(home, release)
                if src is None:
                    src = engine.check_source(Path(source), releases)
                if src["release"] != release["id"]:
                    raise engine.Refusal("RELEASE_MISMATCH", "Package does not match this application")
                if progress is not None:
                    content = release["content"]
                    phases = ([("extract", content["bytes"], content["files"])] if src["kind"] == "package" else
                              [("check", content["bytes"], content["files"]), ("copy", content["bytes"], content["files"])])
                    progress.plan(phases + [("verify", content["bytes"], content["files"])])
                try:
                    record = engine.stage_data(src, staging / "data", release, releases, log, progress)
                except engine.Refusal as e:
                    raise input_refusal(e) if managed else e
                items.append("data")
            else:
                record = engine.read_json(home / "data" / "intake.json")
            if s["state"] == "missing":
                engine.write_json(staging / "settings.json", settings)
                items.append("settings.json")
            state = engine.new_state(payload, record, settings, previous)
            state["distribution"] = "portable"
            engine.write_json(staging / engine.STATE, state)
            engine.write_json(staging / engine.HOME_MARK, engine.home_mark())
            items += [engine.STATE, engine.HOME_MARK]
            engine.commit(home, staging, items, log)
        except BaseException:
            # Retain an interrupted journal for the engine's recovery, never erase its evidence.
            if not (home / engine.TXN).exists():
                engine.rmtree(staging)
            raise
        for folder in HOME_DIRS:
            (home / folder).mkdir(exist_ok=True)
        if LINUX:  # E-379: the game's own icon from the person's package, as the Windows installer writes it
            engine.write_play_icon(home)
            # E-380: this start installed (setup's Finish page follows); a ready home returns above without the key
            return {"home": str(home), "data": "verified", "version": payload["version"], "installed": True}
        return {"home": str(home), "data": "verified", "version": payload["version"]}


def clear_r3hd_overrides():
    # Explicit home is insufficient: play.ps1 gives individual environment paths higher precedence.
    for key in list(os.environ):
        if key.upper().startswith("R3HD_"):
            del os.environ[key]


def linux_tool(name):
    """A module of app/tools/linux. RecompLauncher starts Python isolated (-I), so its folder is added here."""
    import importlib
    folder = str(Path(__file__).resolve().parent / "linux")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return importlib.import_module(name)


def unix_exit(code):
    """What RecompLauncher expects from a game on Linux: 0, or 128 plus the signal that ended it, or 1 for any other end."""
    return 0 if code == 0 else 128 - code if code < 0 else 1


def recomplauncher_play_linux(home, *, dry_run=False, render_scale=None, vsync=None):
    """D-547: r3hd_play.py in this process, which ends with the game. 2 only while no game was started, as on Windows (D-388)."""
    player = linux_tool("r3hd_play")
    args = ["--home", str(home)] + (["--dry-run"] if dry_run else [])
    for name, value in (("render_scale", render_scale), ("display_vsync", vsync)):
        if value is not None:
            args += ["--set", f"{name}={value}"]
    started, launch = [], player.launch

    def launch_and_note(plan, bin_dir):
        code = launch(plan, bin_dir)
        started.append(code)
        return code

    player.launch = launch_and_note
    try:
        code = player.main(args)
    finally:
        player.launch = launch
    return unix_exit(started[0]) if started else code


def recomplauncher_settings_linux(home, *, dry_run=False, gui=None):
    """D-547: the Settings window; its Play button starts Play.sh and closes it. This waits for that game, so the launcher sees the whole
    session. No lock is held: the window's Save takes it."""
    gui = gui or linux_tool("r3hd_settings_gui")
    if dry_run:
        print("R3HD_PORTABLE SETTINGS DRY RUN", flush=True)
        return 0
    if not gui.gui_available():
        desktop_message("The Settings window needs Python's tkinter (e.g. the 'tk' or 'python3-tk' package) and a display. Install it, or set "
                        "When you press Play back to Start the game.")
        return 2
    games, launch = [], gui.launch_play

    def launch_and_keep(where):
        games.append(launch(where))
        return games[-1]

    gui.launch_play = launch_and_keep
    try:
        code = gui.run_settings(home)
    finally:
        gui.launch_play = launch
    return (0 if games[-1].wait() == 0 else 1) if games else code or 0


def recomplauncher_play(home, *, dry_run=False, render_scale=None, vsync=None):
    if LINUX:
        return recomplauncher_play_linux(home, dry_run=dry_run, render_scale=render_scale, vsync=vsync)
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    args = [str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(home / "app/tools/play.ps1"), "-UserHome", str(home), "-RecompLauncher"]
    if dry_run:
        args.append("-DryRun")
    if render_scale is not None:
        args += ["-RenderScale", render_scale]
    if vsync is not None:
        args += ["-VSync", vsync]
    # The native Settings launcher exits after detecting the game process. Wait for the
    # session supervisor here so RecompLauncher observes the actual end of the session.
    return subprocess.call(args, cwd=home, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


class WindowsProcesses:
    """G6-P177 (D-393): the few process calls the Settings relay needs to follow one exact session supervisor.
    Built on _winapi, which every CPython for Windows has, including the embeddable runtime this package ships
    (it has no ctypes). Observation only: nothing is enumerated, terminated, signalled or matched by name."""
    SYNCHRONIZE, QUERY_LIMITED, WAIT_TIMEOUT, INFINITE = 0x00100000, 0x1000, 0x102, 0xFFFFFFFF

    def __init__(self):
        import _winapi
        self.w = _winapi

    def open(self, pid):
        """A handle that pins this process's identity (no PID reuse while it is held), or None."""
        try:
            return self.w.OpenProcess(self.SYNCHRONIZE | self.QUERY_LIMITED, False, pid) or None
        except OSError:
            return None

    def running(self, handle):
        return self.w.WaitForSingleObject(handle, 0) == self.WAIT_TIMEOUT

    def wait(self, handle):
        self.w.WaitForSingleObject(handle, self.INFINITE)
        try:
            return self.w.GetExitCodeProcess(handle)
        except OSError:
            return None

    def close(self, handle):
        self.w.CloseHandle(handle)


def session_supervisor(session):
    """The supervisor_pid play.ps1 records in a session's launch.json before it starts the game, or None while the
    file is not there or not complete yet."""
    try:
        pid = json.loads((session / "launch.json").read_bytes().decode("utf-8-sig")).get("supervisor_pid")
    except (OSError, ValueError, AttributeError):
        return None
    return pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None


def recomplauncher_settings(home, *, dry_run=False, popen=None, procs=None, sleep=None, out=print):
    """G6-P176 (D-392), G6-P177 (D-393): the player's "When you press Play: Open Rayman Settings" choice. This home's
    Settings window opens instead of the game; nothing is held while it is open, so its Save works as usual.

    The relay follows only sessions of this installation: every sessions/<stamp> folder that appears in this home
    while the window runs (and once more after it ends) names its play.ps1 supervisor in launch.json, which the
    window's Play button starts (r3hd_launcher.cpp StartGame). The relay opens that exact process as soon as the
    record appears, while it is still running; a session whose session.json is already written has ended and is not
    followed, so a reused process ID is never waited for. The window closes itself once the game exists. If a
    supervisor is still running then, the relay waits for those exact processes and returns the latest session's own
    result: 0 for a clean game exit, 1 otherwise (play.ps1's exit contract). Closing the window without a running game
    ends with 0; a window that cannot read the home ends with 2. No r3hd.exe, of this or another installation, is
    looked up by name or waited for."""
    if LINUX:
        return recomplauncher_settings_linux(home, dry_run=dry_run)
    import time
    exe = home / "app" / "r3hd_launcher.exe"
    if not exe.is_file():
        raise engine.Refusal("PORTABLE_DAMAGED", "app/r3hd_launcher.exe is missing; use Set Up Again")
    if dry_run:
        out(f"R3HD_PORTABLE SETTINGS DRY RUN {exe}", flush=True)
        return 0
    procs = procs or WindowsProcesses()
    wait = sleep or time.sleep
    sessions = home / "sessions"

    def stamps():
        try:
            return {p.name for p in sessions.iterdir() if p.is_dir()}
        except OSError:
            return set()

    before = stamps()
    # A GUI program: no console. The window finds this home from its own location (app/..).
    window = (popen or subprocess.Popen)([str(exe)], cwd=home, stdin=subprocess.DEVNULL)
    followed = {}  # session stamp -> handle of its running supervisor, or None once known to have ended

    def collect():
        for stamp in sorted(stamps() - before - followed.keys()):
            pid = session_supervisor(sessions / stamp)
            if pid is None:
                continue  # not written yet: looked at again on the next pass
            handle = procs.open(pid)
            if handle is not None and (sessions / stamp / "session.json").exists():
                procs.close(handle)  # that session had already ended; the ID may belong to another process now
                handle = None
            followed[stamp] = handle

    try:
        while window.poll() is None:
            collect()
            wait(0.2)
        collect()
        if window.returncode not in (0, None) and not followed:
            return 2  # the window could not read this installation: nothing started
        live = [(stamp, h) for stamp, h in followed.items() if h is not None and procs.running(h)]
        if not live:
            return 0  # closed without a running game; a failed start was shown in the window itself
        results = {stamp: procs.wait(h) for stamp, h in live}
        return 0 if results[max(results)] == 0 else 1
    finally:
        for handle in followed.values():
            if handle is not None:
                procs.close(handle)


def recomplauncher_prepare(home, source, out=print, preset=None):
    """The SDK prepare step (D-380; G6-P170, D-387): progress lines, then 0; or the reason printed last, as a
    `wrong-input game <reason>` line when it is about the selected copy, then 2. One stream keeps the order.
    G6-P176 (D-392): preset is the setup screen's profile option; it applies only to a new home."""
    progress = LauncherProgress(out)
    try:
        progress.say(0, "Checking the portable installation and game data")
        prepare(home, source, managed=True, log=lambda line: out(line, flush=True), progress=progress, preset=preset)
        progress.say(1, "Game data verified")
        return 0
    except (engine.Refusal, OSError, ValueError, KeyError) as exc:
        out(f"Rayman 3 HD Recompiled: {exc}", flush=True)
        advice = engine.ADVICE.get(exc.code) if isinstance(exc, engine.Refusal) else None
        if getattr(exc, "wrong_input", False):
            out(f"wrong-input game {advice or exc.detail}", flush=True)
        elif advice:
            out(advice, flush=True)
        return 2


def recomplauncher_main(argv, home):
    parser = argparse.ArgumentParser(description="Rayman 3 HD Recompiled RecompLauncher entry point")
    actions = parser.add_subparsers(dest="action", required=True)
    setup = actions.add_parser("prepare")
    setup.add_argument("--source", type=Path)
    # G6-P176 (D-392): the setup screen's profile option (prepare.options); used only for a new home.
    setup.add_argument("--first-profile", choices=("vanilla", "hdplus"))
    play = actions.add_parser("play")
    play.add_argument("--dry-run", action="store_true")
    play.add_argument("--render-scale", choices=("auto", "1", "1.5", "2", "3"))
    play.add_argument("--vsync", choices=("off", "on"))
    play.add_argument("--open-settings", action="store_true")  # G6-P176: the player's launch choice
    args = parser.parse_args(argv)
    clear_r3hd_overrides()
    # G6-P170: RecompLauncher reads the step's lines as UTF-8; a path in a reason must never stop the report itself.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if args.action == "prepare":
        return recomplauncher_prepare(home, args.source, preset=args.first_profile)
    try:
        prepare(home, managed=True)
        if args.open_settings:
            # The Settings window saves through the home lock and refuses while setup holds it, so no lock is held
            # here; RecompLauncher counts this relay as the running game, which keeps its own setup and Play out.
            if (home / engine.TXN).exists():
                raise engine.Refusal("PORTABLE_RECOVERY", "An interrupted setup must be recovered before Play. Try again.")
            return recomplauncher_settings(home, dry_run=args.dry_run)
        # Keep portable preparation out while the session supervisor is using this home.
        with engine.Lock(home):
            if (home / engine.TXN).exists():
                raise engine.Refusal("PORTABLE_RECOVERY", "An interrupted setup must be recovered before Play. Try again.")
            return recomplauncher_play(home, dry_run=args.dry_run, render_scale=args.render_scale, vsync=args.vsync)
    except (engine.Refusal, OSError, ValueError, KeyError) as exc:
        print(f"Rayman 3 HD Recompiled: {exc}", file=sys.stderr, flush=True)
        return 2


def main():
    home = Path(__file__).resolve().parents[2]
    if sys.argv[1:2] == ["recomplauncher"]:
        return recomplauncher_main(sys.argv[2:], home)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("play", "settings", "prepare", "level-editor", "mod-workshop"))
    ap.add_argument("--source", type=Path)
    ap.add_argument("--no-input", action="store_true")
    ap.add_argument("--console", action="store_true", help="Linux: the console questions, not the Settings window")
    a = ap.parse_args()
    try:
        clear_r3hd_overrides()
        gui = None
        if LINUX and not a.console and not a.no_input:
            sys.path.insert(0, str(Path(__file__).resolve().parent / "linux"))
            import r3hd_settings_gui
            gui = r3hd_settings_gui if r3hd_settings_gui.gui_available() else None
        # E-379: a start from the application menu has no terminal. E-380: with a display, the first start is the
        # setup window (Windows setup's pages) from a terminal too; the console questions are the fallback.
        terminal = not LINUX or sys.stdin is not None and sys.stdin.isatty()
        action, window = a.action, False
        try:
            result = prepare(home, a.source, ask=not a.no_input and terminal and gui is None)
        except engine.Refusal as e:
            if not (LINUX and e.code == "PACKAGE_REQUIRED" and a.action != "prepare" and not a.no_input):
                raise
            if gui is None:
                desktop_message("Rayman 3 HD Recompiled needs your game data. Run ./Play.sh in a terminal, or "
                                "install Python's tkinter (e.g. the 'tk' package) for the setup window.")
                raise
            done = gui.run_setup(home, prepare)
            if done is None:
                return 2
            (result, action), window = done, True
            result = dict(result or {}, installed=True)
        if LINUX and result.get("installed") and a.action != "prepare":
            # E-380: a start that installed ends on setup's Finish page; nothing starts unless the person chooses.
            if not window:  # the console questions installed (no window): the Finish page in the terminal
                sys.path.insert(0, str(Path(__file__).resolve().parent / "linux"))
                import r3hd_settings_gui as finish
                action = finish.finished_choice() if terminal and not a.no_input else None
            if action is None:
                print("R3HD_PORTABLE READY " + json.dumps(result, ensure_ascii=True))
                return 0
            a.action = action
        print("R3HD_PORTABLE READY " + json.dumps(result, ensure_ascii=True))
        print(f"LGPL replacement policy: {' and '.join(sorted(REPLACEABLE_LGPL))} may differ from the shipped hashes. "
              "Preparation checks file format only; loading and runtime use determine compatibility. "
              "If loading fails, check exports/dependencies or restore your saved originals.", flush=True)
        if LINUX and a.action in ("level-editor", "mod-workshop"):
            print(f"The {a.action.replace('-', ' ')} is part of the Windows edition only.", file=sys.stderr)
            return 2
        if LINUX and a.action != "prepare":
            # LX-4: the Linux launcher reads this home (bin, data/content, settings.json, mods, profiles); Settings is
            # the engine's console configuration until a Linux Settings window exists. Same engine, same files.
            tools = Path(__file__).resolve().parent
            if a.action == "play":
                args = [sys.executable, "-B", str(tools / "linux" / "r3hd_play.py"), "--home", str(home)]
            elif gui is not None:  # E-379: the Settings window; the console stays the fallback (--console)
                return gui.run_settings(home)
            else:
                args = [sys.executable, "-B", str(tools / "r3hd_installer.py"), "configure", "--home", str(home)]
            return subprocess.call(args, cwd=home)
        if a.action != "prepare":
            args = [str(home / "app" / "r3hd_launcher.exe")]
            if a.action == "play":
                args.append("--play")
            elif a.action == "level-editor":  # G6-P31 (D-287): the same entry as the installed Start menu item
                args.append("--level-editor")
            elif a.action == "mod-workshop":  # G6-P262 (D-489)
                args.append("--mod-workshop")
            return subprocess.call(args, cwd=home)
        return 0
    except (engine.Refusal, OSError, ValueError, EOFError) as e:
        print(f"Portable startup stopped: {e}\nUse a writable extracted folder. No installed-copy data was changed.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
