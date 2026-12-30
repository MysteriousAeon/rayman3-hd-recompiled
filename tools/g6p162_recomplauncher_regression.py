#!/usr/bin/env python3
"""Windows-only manifest, STFS, portable ZIP and dry-run coverage.

Supply an offline copy of the official SDK schema and a retained portable ZIP
for the pinned redistributable Python and CRT files only. Test payloads contain
synthetic game files and non-executable runtime markers.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

import r3hd_installer as engine
import r3hd_portable as portable
import r3hd_portable_zip as pack
from r3hd_portable_lgpl_regression import pe_fixture

# G6-P162 retained schema (2026-11-26) and the live revision retrieved for G6-P170 (2026-12-05).
SDK_SHA256S = {"934a222fad604a6bd3e76929a72e62f40e58290a735c4ffda1b94c26b9fd5dbd",
               "f4278dd536a746367b8346be8aa5f5654ca6b6eb261383e1577d5747b5b03d34",
               # G6-P200: live 2026-12-12; vs f4278dd5 only description text and two optional properties
               # (games[].console, retroachievements); the manifest validates unchanged
               "2aa7108f445df95a85c143f6dac6a1bd1eeea22589dfefd1d5865dfa6cc66144",
               # G6-P228: live 2026-12-22; vs f4278dd5 the mods section changed shape and optional keys were added, none of
               # them used by our manifest
               "910331c85fa9881d1c1d3df2038d2f6bc072519f8a9d367194aad43a893b0cb2",
               # G6-P317: live 2026-12-27 (SDK 4bfa190); start.opens and system.linux of our manifest are in it
               "86898398101fd92e2379006f10064bf5eb741dd3f166851c3019aa835ef5b614"}
XEX = b"Synthetic executable content, used only for the intake hashes."
SCRIPT = "app/tools/play.ps1"
TEST_FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0


def stfs(title=0x5841123F, content_type=0x000D0000, version=1):
    """A three-block LIVE volume with a real STFS directory/hash table and one file."""
    header = bytearray(0xA000)
    header[:4] = b"LIVE"
    for off, value in ((0x340, 0x971A), (0x344, content_type), (0x354, 1), (0x358, version),
                       (0x35C, 1), (0x360, title), (0x395, 2)):
        struct.pack_into(">I", header, off, value)
    header[0x379:0x379 + 8] = b"\x24\0\1\1\0\0\0\0"
    entry = bytearray(0x1000)
    entry[:11] = b"Default.xex"
    entry[0x28:0x32] = b"\x0b\1\0\0\1\0\0\1\0\0"
    struct.pack_into(">HI", entry, 0x32, 0xFFFF, len(XEX))
    data = XEX.ljust(0x1000, b"\0")
    table = bytearray(0x1000)
    for offset, block in ((0, entry), (0x18, data)):
        table[offset:offset + 0x18] = hashlib.sha1(block).digest() + b"\x80\xff\xff\xff"
    header[0x381:0x395] = hashlib.sha1(table).digest()
    header[0x32C:0x340] = hashlib.sha1(header[0x344:]).digest()
    return bytes(header + table + entry + data)


def fixture_zip(root, archive, releases, version, output, *, enabled=True):
    stage = root / ("stage-" + version)
    payload = stage / "payload"
    definition = engine.read_json(pack.ROOT / "config/release/payload.json")
    crt = engine.read_json(pack.ROOT / "config/release/portable_crt.json")["files"]
    files = {rel: b"synthetic package member\n" for rel in pack.defined_members()}
    for dest, source in definition["app_files"].items():
        files[dest] = (pack.ROOT / source).read_bytes().replace(b"\r\n", b"\n")
    files["bin/r3hd.exe"] = b"activeCodePage test marker; not executable " + version.encode()
    for rel in portable.REPLACEABLE_LGPL:
        files[rel] = pe_fixture()
    files[SCRIPT] = files[SCRIPT].replace(releases["baseline_xex"].encode(), pack.digest(XEX).encode())
    files["app/config/intake/known_releases.json"] = pack.encoded({"schema": 1, "releases": releases["table"]})
    files["app/reports/milestone1/data/content_manifest.tsv"] = releases["manifest"]
    packaged_python = {"app/python/" + name for name in definition["python"]["files"]}
    packaged_python |= {"app/python/python311.zip", "app/python/python311._pth", "app/python/pythonw.exe"}
    crt_dir = stage / "crt"
    crt_dir.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        for rel in packaged_python:
            files[rel] = z.read(pack.TOP + "/" + rel)
        for name in crt:
            (crt_dir / name).write_bytes(z.read(pack.TOP + "/bin/" + name))
    entries = {}
    for rel, data in files.items():
        path = payload / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entries[rel] = {"size": len(data), "sha256": pack.digest(data), "role": "fixture"}
    engine.write_json(payload / "payload.json", {"schema": engine.SCHEMA, "version": version,
                      "payload_id": pack.digest(pack.encoded(entries)), "files": entries,
                      "requires": {"release": releases["table"][0]["id"], "executable_sha256": pack.digest(XEX)}})
    with zipfile.ZipFile(stage / f"r3hd-lgpl-source-{version}.zip", "w") as z:
        z.writestr("r3hd-lgpl-source/MANIFEST.json", pack.encoded({"program_version": version}))
    inert_keys = pack.encoded({"unresolved": [], "files": [
        {"file": "bin/rexruntime.dll", "hits": {"xe_xex2_retail_key": 1}}]})
    allow, binaries, pins = pack.audit.load_payload_rules(pack.audit.DEFAULT_PAYLOAD_ALLOWLIST, pack.audit.DEFAULT_PAYLOAD_DEF)
    pins = {name: pin for name, pin in pins.items() if name in packaged_python}
    # Fake native payload members cannot pass the production payload/key checks.
    # The ZIP writer and checker (members, hashes, pinned Python/CRT, game hash
    # exclusions, profile and launch script) still run on the actual fixture bytes.
    with patch.object(pack.audit, "audit_payload", return_value={"verdict": "PASS"}), \
            patch.object(pack.audit, "load_payload_rules", return_value=(allow, binaries, pins)), \
            patch.object(pack.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, inert_keys)):
        pack.build(stage, output, "g6p162-test", crt_dir, recomplauncher=enabled)
    return output


def progress_values(out):
    return [float(line.split(" ", 2)[1]) for line in out.splitlines() if line.startswith("progress ")]


def last_line(out):
    lines = out.strip().splitlines()
    return lines[-1] if lines else ""


def invoke(home, config, verb, source=None, *extra):
    command = config[verb]
    args = [part.replace("{install}", str(home)).replace("{input:game}", str(source))
            for part in command["args"] if source is not None or "{input:game}" not in part]
    if verb == "start":
        args.append("--dry-run")  # This harness has no runtime-launch path.
    env = dict(os.environ, RECOMPLAUNCHER="1", RECOMPLAUNCHER_DATA=str(home / "recompdata"),
               R3HD_GAME_DIR=str(home.parent / "ignored inherited override"))
    result = subprocess.run([str(home / command["program"][0]), *args, *extra],
                            cwd=home / "app/python", env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=90, creationflags=TEST_FLAGS)
    return result.returncode, (result.stdout + result.stderr).decode("utf-8", "replace")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--python-zip", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, help="Also validate an audited private RecompLauncher ZIP")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("The regression needs Windows PowerShell and the Windows portable runtime")
    from jsonschema import Draft7Validator

    passed = []

    def check(name, condition, detail=""):
        if not condition:
            raise AssertionError(f"{name}\n{detail}")
        passed.append(name)
        print("PASS " + name, flush=True)

    schema_bytes = args.schema.read_bytes()
    check("official schema revision", pack.digest(schema_bytes) in SDK_SHA256S)
    schema = json.loads(schema_bytes)
    Draft7Validator.check_schema(schema)
    meta = engine.read_json(pack.RECOMPLAUNCHER_SOURCE)
    Draft7Validator(schema).validate(meta)
    check("format 1 passes official Draft-07 schema", meta["format"] == 1)
    base_release = engine.load_releases()[0]
    check("extensionless original LIVE/STFS slot has the target title ID",
          meta["inputs"][0]["formats"] == [{"type": "file"}, {"type": "folder"}]
          and meta["inputs"][0]["check"]["ids"] == [base_release["package"]["title_id"]]
          and base_release["package"]["magic"] == "LIVE")
    check("backup and logs stay scoped to the portable home",
          meta["saves"] == ["{install}/profiles"] and meta["folders"]["logs"] == [{"path": "{install}/sessions"}]
          and "config" not in meta)
    check("windowless Play interpreter, hidden Prepare interpreter and pre-start exit message",
          meta["start"]["program"] == ["app/python/pythonw.exe", "RecompLauncher.sh"]
          and meta["prepare"]["program"] == ["app/python/python.exe", "RecompLauncher.sh"] and meta["start"]["opens"] == "game"
          and set(meta["exit_codes"]) == {"2"})
    check("G6-P176: one unticked Vanilla setup option and a direct-Play default with an opt-in Settings choice",
          [o["args"] for o in meta["prepare"]["options"]] == [["--first-profile=vanilla"]]
          and meta["prepare"]["options"][0]["default"] is False
          and meta["settings"][0]["choices"][0] == {"label": "Start the game", "args": []}
          and meta["settings"][0]["choices"][1]["args"] == ["--open-settings"] and "actions" not in meta)

    with tempfile.TemporaryDirectory(prefix="g6p162_") as tmp:
        root = Path(tmp)
        copies = root / "Copies [Türkçe 東京]"
        copies.mkdir()
        if args.candidate:
            candidate_library = root / "Candidate [İstanbul 東京]"
            check("exact candidate passes the production archive audit", pack.check(args.candidate)["result"] == "PASS")
            with zipfile.ZipFile(args.candidate) as z:
                z.extractall(candidate_library)
            candidate = candidate_library / pack.TOP
            shipped = engine.read_json(candidate / pack.RECOMPLAUNCHER)
            Draft7Validator(schema).validate(shipped)
            check("candidate manifest matches the verified format 1 contract", shipped == meta)
            wrong_title = copies / "extensionless wrong title"
            wrong_title.write_bytes(stfs(title=0x12345678))
            rc, out = invoke(candidate, shipped, "prepare", wrong_title)
            check("exact candidate rejects a wrong title through packaged Python",
                  rc == 2 and "UNSUPPORTED_TITLE" in out and not (candidate / engine.STATE).exists(), out)
            rc, out = invoke(candidate, shipped, "start")
            check("exact candidate Play preflight refuses missing content",
                  rc == 2 and "PACKAGE_REQUIRED" in out and "DRY RUN" not in out
                  and not (candidate / "sessions").exists(), out)
        source = copies / "9F00AABBCCDDEEFF"
        source.write_bytes(stfs())
        package_header = engine.intake.read_header(source)
        game_manifest = f"Default.xex\t{len(XEX)}\t{pack.digest(XEX)}\n".encode()
        releases = {"manifest": game_manifest, "baseline_xex": base_release["executable"]["sha256"], "table": [
            {"id": "fixture-live-5841123f", "package": package_header,
             "content": {"manifest": "reports/milestone1/data/content_manifest.tsv",
                         "manifest_sha256": pack.digest(game_manifest), "files": 1, "bytes": len(XEX)},
             "executable": {"path": "Default.xex", "sha256": pack.digest(XEX)}}]}
        check("header and extractor fixture are synthetic", source.stat().st_size < 65536 and package_header["header_hash_ok"])
        library = root / "Library [İstanbul 東京]"
        archive = fixture_zip(root, args.python_zip, releases, "9.0.1", root / "first.zip")
        with zipfile.ZipFile(archive) as z:
            check("manifest in the unwrapped ZIP root", z.read(pack.TOP + "/" + pack.RECOMPLAUNCHER)
                  == pack.RECOMPLAUNCHER_SOURCE.read_bytes().replace(b"\r\n", b"\n"))
            for name in ("Play.cmd", "Settings.cmd", "Level Editor.cmd", "Mod Workshop.cmd"):
                action = {"Play.cmd": "play", "Settings.cmd": "settings", "Level Editor.cmd": "level-editor", "Mod Workshop.cmd": "mod-workshop"}[name]
                check(f"standalone {name} unchanged", z.read(pack.TOP + "/" + name) == pack.command(action))
            check("ZIP excludes packages, game data, profiles and settings",
                  not any(n.split("/")[1] in {"data", "profiles", "mods", "settings.json", "recompdata"} for n in z.namelist()))
            z.extractall(library)
        home = library / pack.TOP
        for name, content, reason in (("invalid", b"bad", "NOT_XCONTENT"),
                                      ("wrong title", stfs(title=0x12345678), "UNSUPPORTED_TITLE"),
                                      ("update", stfs(content_type=0x000B0000), "UNSUPPORTED_CONTENT"),
                                      ("wrong release", stfs(version=2), "UNSUPPORTED_VERSION"),
                                      ("corrupt block", stfs()[:-1] + b"X", "CORRUPT_PACKAGE")):
            bad = copies / name
            bad.write_bytes(content)
            rc, out = invoke(home, meta, "prepare", bad)
            check(f"{name} refused before any install state with the reason last as wrong-input",
                  rc == 2 and reason in out and not (home / engine.STATE).exists()
                  and last_line(out).startswith("wrong-input game "), out)
        for name, source_arg in (("missing argument", None), ("missing file", copies / "missing"),
                                 ("folder", copies), ("relative path", Path("../outside"))):
            rc, out = invoke(home, meta, "prepare", source_arg)
            check(f"{name} refused without prompting",
                  rc == 2 and "PACKAGE_REQUIRED" in out and not (home / engine.STATE).exists()
                  and last_line(out).startswith("wrong-input game "), out)
        rc, out = invoke(home, meta, "prepare", source)
        check("manifest command extracts and validates STFS", rc == 0 and "progress 1" in out
              and (home / "data/content/Default.xex").read_bytes() == XEX and source.read_bytes() == stfs(), out)
        values = progress_values(out)
        check("prepare reports real, never decreasing progress from 0 to 1",
              values[0] == 0 and values[-1] == 1 and values == sorted(values) and any(0 < v < 1 for v in values)
              and "Extracting the game files from your package" in out and "wrong-input" not in out, out)
        check("completion files exist together", all((home / p.removeprefix("{install}/")).is_file()
                                                     for p in meta["prepare"]["done"]))
        fresh = engine.read_json(home / "settings.json")
        check("G6-P176: a fresh managed setup starts with HD+ and gameplay subtitles, recorded in the state",
              fresh["preset"] == "hdplus" and engine.settings_state(home)["values"]["gameplay_subtitles"] == "all"
              and engine.read_state(home)["settings"] == fresh, json.dumps(fresh))
        vanilla_library = root / "Vanilla library [東京]"
        with zipfile.ZipFile(archive) as z:
            z.extractall(vanilla_library)
        vanilla_home = vanilla_library / pack.TOP
        rc, out = invoke(vanilla_home, meta, "prepare", source, *meta["prepare"]["options"][0]["args"])
        chosen = engine.read_json(vanilla_home / "settings.json") if rc == 0 else {}
        check("G6-P176: the ticked setup option makes a fresh setup Vanilla, without HD+ subtitles",
              rc == 0 and chosen.get("preset") == "vanilla"
              and engine.settings_state(vanilla_home)["values"]["gameplay_subtitles"] == "original", out)
        engine.rmtree(vanilla_library)

        settings = engine.presets.make_settings(
            engine.presets.load_registry(), "vanilla",
            keep_preferences={"render_scale": "1", "display_vsync": "off", "display": "windowed",
                              "game_language": "fr", "gameplay_subtitles": "all"},
            keyboard={"layout": "original_pc", "keys": {"a": ["E", "Return"]}},
            controller={"buttons": {"a": "b", "b": "a"}})
        engine.write_json(home / "settings.json", settings)
        user_files = ("settings.json", "profiles/default/user/ save", "save_history/backup/ save", "mods/keep.txt",
                      "sessions/old/log.txt", "unknown.txt")
        for rel in user_files[1:]:
            path = home / rel
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(rel, encoding="utf-8")
        before = {rel: (home / rel).read_bytes() for rel in user_files}
        prepared = (home / "data/intake.json", home / "data/content/Default.xex", home / engine.STATE)
        stamps = [p.stat().st_mtime_ns for p in prepared]
        rc, out = invoke(home, meta, "prepare")
        check("repeat setup with no original leaves prepared files untouched",
              rc == 0 and [p.stat().st_mtime_ns for p in prepared] == stamps, out)
        rc, out = invoke(home, meta, "prepare", None, *meta["prepare"]["options"][0]["args"])
        check("G6-P176: Set Up Again with the profile option never replaces an existing profile",
              rc == 0 and (home / "settings.json").read_bytes() == before["settings.json"], out)
        rc, out = invoke(home, meta, "start", None, "--open-settings")
        check("G6-P176: the Settings choice opens this home's Settings program instead of the supervisor",
              rc == 0 and "R3HD_PORTABLE SETTINGS DRY RUN" in out and str(home / "app" / "r3hd_launcher.exe") in out
              and "internal" not in out, out)
        rc, out = invoke(home, meta, "start")
        check("real supervisor dry-run uses saved 720p/V-Sync and portable paths",
              rc == 0 and "DRY RUN" in out and "1280x720 internal" in out and "v-sync     : off" in out
              and "profiles\\default\\user" in out.replace("/", "\\") and "ignored inherited override" not in out
              and "--keybind_a=E" in out and "game lang  : fr" in out, out)
        by_id = {s["id"]: s for s in meta["settings"]}
        overrides = [*by_id["render_scale"]["choices"][3]["args"], *by_id["vsync"]["choices"][2]["args"]]
        rc, out = invoke(home, meta, "start", None, *overrides)
        check("1080p and V-Sync overrides flow through the actual settings resolver",
              rc == 0 and "1920x1080 internal" in out and "v-sync     : on" in out, out)
        check("dry runs preserve all user bytes and create no session",
              all((home / rel).read_bytes() == raw for rel, raw in before.items())
              and len(list((home / "sessions").iterdir())) == 1)
        with engine.Lock(home):
            rc, out = invoke(home, meta, "prepare")
            check("concurrent setup is refused while the home lock is held", rc == 2 and "BUSY" in out, out)
            rc, out = invoke(home, meta, "start")
            check("Play is refused while setup holds the home lock", rc == 2 and "BUSY" in out and "DRY RUN" not in out, out)
            rc, out = invoke(home, meta, "start", None, "--open-settings")
            check("G6-P176: the Settings choice is refused while setup holds the home lock",
                  rc == 2 and "BUSY" in out and "DRY RUN" not in out, out)
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.restype = ctypes.c_void_p
        mutex = kernel.CreateMutexW(None, True, r"Local\Rayman3HDRecompPlay")
        try:
            rc, out = invoke(home, meta, "start")
            check("a second start during a held Play mutex is refused before start with 2",
                  rc == 2 and "already starting or playing" in out and "DRY RUN" not in out, out)
        finally:
            kernel.ReleaseMutex(ctypes.c_void_p(mutex))
            kernel.CloseHandle(ctypes.c_void_p(mutex))
        # G6-P171 (D-388): a refusal inside play.ps1 before the game process exists ends with 2 under RecompLauncher
        # (the launcher's exit_codes message) and stays 1 in every other mode. Dry runs: no game can start.
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        for managed, expected in ((True, 2), (False, 1)):
            direct = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                     str(home / "app/tools/play.ps1"), "-UserHome", str(home), "-DryRun",
                                     "-Profile", "not a name", *(["-RecompLauncher"] if managed else [])],
                                    cwd=home, stdin=subprocess.DEVNULL, capture_output=True, timeout=90,
                                    creationflags=TEST_FLAGS)
            out = (direct.stdout + direct.stderr).decode("utf-8", "replace")
            check(f"a play.ps1 refusal before start returns {expected} {'under RecompLauncher' if managed else 'otherwise'}",
                  direct.returncode == expected and "Profile must be a simple name" in out and "DRY RUN" not in out
                  and (not managed or "Rayman 3 HD Recompiled: Profile must be a simple name" in out), out)
        check("refused starts create no session", len(list((home / "sessions").iterdir())) == 1)

        exit_probe = root / "Exit probe [İstanbul 東京]"
        exit_script = exit_probe / SCRIPT
        exit_script.parent.mkdir(parents=True)
        exit_script.write_text("param([string]$UserHome, [switch]$RecompLauncher, [switch]$DryRun)\n"
                               "$expected = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.FullName\n"
                               "if ($RecompLauncher -and $DryRun -and $expected -ieq $UserHome) { exit 37 }\n"
                               'Write-Output "expected=$expected; home=$UserHome; managed=$RecompLauncher; dry=$DryRun"\n'
                               "exit 38\n", encoding="ascii")
        relay = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                 "from r3hd_portable import recomplauncher_play; "
                 "raise SystemExit(recomplauncher_play(Path(sys.argv[2]), dry_run=True))")
        result = subprocess.run([str(home / "app/python/python.exe"), "-I", "-B", "-c", relay,
                                 str(home / "app/tools"), str(exit_probe)], capture_output=True,
                                timeout=90, creationflags=TEST_FLAGS)
        check("relay passes the literal portable home and propagates exit 37",
              result.returncode == 37, (result.stdout + result.stderr).decode("utf-8", "replace"))

        newer = fixture_zip(root, args.python_zip, releases, "9.0.2", root / "second.zip")
        content_stamp = prepared[1].stat().st_mtime_ns
        previous_state = (home / engine.STATE).read_bytes()
        with zipfile.ZipFile(newer) as z:
            z.extractall(library)  # Synthetic overlay of released files only, as documented by the SDK.
            (home / "Play.cmd").write_bytes(b"partial archive update")
            rc, out = invoke(home, meta, "prepare")
            check("incomplete archive overlay refuses reconciliation and preserves state",
                  rc == 2 and "Play.cmd" in out and (home / engine.STATE).read_bytes() == previous_state
                  and prepared[1].stat().st_mtime_ns == content_stamp
                  and all((home / rel).read_bytes() == raw for rel, raw in before.items()), out)
            z.extract(pack.TOP + "/Play.cmd", library)
        rc, out = invoke(home, meta, "prepare")
        check("managed update reconciles the new verified payload without reimport",
              rc == 0 and engine.read_state(home)["version"] == "9.0.2"
              and prepared[1].stat().st_mtime_ns == content_stamp, out)
        check("managed update preserves all user bytes", all((home / rel).read_bytes() == raw for rel, raw in before.items()))
        (home / "settings.json").unlink()
        rc, out = invoke(home, meta, "prepare")
        check("G6-P176: a deleted settings.json of a set-up home is restored from its record, not the fresh default",
              rc == 0 and engine.read_json(home / "settings.json") == json.loads(before["settings.json"])
              and engine.read_json(home / "settings.json")["preset"] == "vanilla", out)
        (home / "settings.json").write_bytes(before["settings.json"])
        check("recovered overlay keeps the root manifest and standalone Play",
              engine.read_json(home / pack.RECOMPLAUNCHER) == meta
              and (home / "Play.cmd").read_bytes() == pack.command("play"))
        current_state = (home / engine.STATE).read_bytes()
        with zipfile.ZipFile(archive) as z:
            z.extract(pack.TOP + "/bin/r3hd.exe", library)  # one program file of the older release
        rc, out = invoke(home, meta, "prepare")
        check("mixed program files from two releases are refused without a state change",
              rc == 2 and "PORTABLE_DAMAGED" in out and "bin/r3hd.exe" in out
              and (home / engine.STATE).read_bytes() == current_state
              and all((home / rel).read_bytes() == raw for rel, raw in before.items()), out)
        with zipfile.ZipFile(archive) as z:
            z.extractall(library)  # the complete older release over the newer one
        rc, out = invoke(home, meta, "prepare")
        check("managed downgrade is refused and changes nothing",
              rc == 2 and "PORTABLE_DOWNGRADE" in out and (home / engine.STATE).read_bytes() == current_state
              and prepared[1].stat().st_mtime_ns == content_stamp
              and all((home / rel).read_bytes() == raw for rel, raw in before.items()), out)
        rc, out = invoke(home, meta, "start")
        check("Play refuses the downgraded folder before the supervisor",
              rc == 2 and "PORTABLE_DOWNGRADE" in out and "DRY RUN" not in out, out)
        with zipfile.ZipFile(newer) as z:
            z.extractall(library)
        rc, out = invoke(home, meta, "prepare")
        check("restoring the newer release recovers without reimport",
              rc == 0 and (home / engine.STATE).read_bytes() == current_state
              and prepared[1].stat().st_mtime_ns == content_stamp, out)
        settings_path = home / "settings.json"
        settings_path.write_bytes(b"unreadable settings")
        rc, out = invoke(home, meta, "prepare")
        check("invalid existing settings are preserved and refused",
              rc == 2 and "SETTINGS_INCOMPATIBLE" in out and settings_path.read_bytes() == b"unreadable settings", out)
        settings_path.write_bytes(before["settings.json"])

        prepared[1].write_bytes(b"\0" * len(XEX))
        rc, out = invoke(home, meta, "start")
        check("damaged extracted files stop Play before the supervisor", rc == 2 and "PACKAGE_REQUIRED" in out
              and "DRY RUN" not in out, out)
        broken_state = (home / engine.STATE).read_bytes()
        rc, out = invoke(home, meta, "prepare", copies / "corrupt block")
        check("failed repair preserves previous installation and user state",
              rc == 2 and (home / engine.STATE).read_bytes() == broken_state
              and prepared[1].read_bytes() == b"\0" * len(XEX)
              and all((home / rel).read_bytes() == raw for rel, raw in before.items()), out)
        unmanaged_data = home / "data/content/preserve.txt"
        unmanaged_data.write_bytes(b"user file inside data")
        rc, out = invoke(home, meta, "prepare", source)
        check("repair refuses to replace unrecognized content",
              rc == 2 and "PORTABLE_DATA_FILES" in out and unmanaged_data.read_bytes() == b"user file inside data", out)
        unmanaged_data.unlink()
        interrupt = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                     "import r3hd_portable as p; p.prepare(Path(sys.argv[2]),Path(sys.argv[3]),managed=True)")
        env = dict(os.environ, R3HD_INSTALL_FAULT="kill:commit:data")
        kill = subprocess.run([str(home / "app/python/python.exe"), "-B", "-c", interrupt, str(home / "app/tools"),
                               str(home), str(source)], env=env, creationflags=TEST_FLAGS, capture_output=True, timeout=90)
        check("interrupted commit leaves recovery evidence", kill.returncode != 0 and (home / engine.TXN).is_file()
              and not prepared[1].exists(), kill.stderr.decode("utf-8", "replace"))
        rc, out = invoke(home, meta, "prepare", source)
        check("next prepare recovers the interrupted commit and repairs content",
              rc == 0 and "rolling back" in out and not (home / engine.TXN).exists() and prepared[1].read_bytes() == XEX, out)
        check("recovery preserves all user bytes", all((home / rel).read_bytes() == raw for rel, raw in before.items()))

        extracted = copies / "Extracted copy [東京]"
        extracted.mkdir()
        (extracted / "Default.xex").write_bytes(XEX)
        rc, out = invoke(home, meta, "prepare", home / "data/content")
        check("a game folder inside the portable home is refused as the selected copy",
              rc == 2 and "PACKAGE_REQUIRED" in out and last_line(out).startswith("wrong-input game "), out)
        (extracted / "extra.bin").write_bytes(b"not part of the release")
        rc, out = invoke(home, meta, "prepare", extracted)
        check("an extracted folder that differs from the release is refused",
              rc == 2 and "TREE_MISMATCH" in out and last_line(out).startswith("wrong-input game "), out)
        (extracted / "extra.bin").unlink()
        prepared[1].write_bytes(bytes(1) * len(XEX))
        rc, out = invoke(home, meta, "prepare", extracted)
        values = progress_values(out)
        check("verified extracted folder repairs the game data with real progress",
              rc == 0 and prepared[1].read_bytes() == XEX and (extracted / "Default.xex").read_bytes() == XEX
              and values == sorted(values) and values[-1] == 1 and "Copying your game files" in out
              and engine.read_json(home / "data/intake.json")["source"]["kind"] == "tree", out)
        check("folder repair preserves all user bytes", all((home / rel).read_bytes() == raw for rel, raw in before.items()))

        outside = library / "outside.txt"
        outside.write_bytes(b"outside the portable home")
        journal = home / engine.TXN
        engine.write_json(journal, {"schema": engine.SCHEMA, "state": "committing",
                                   "staging": ".staging-1", "old": ".old-1", "items": ["../outside.txt"]})
        rc, out = invoke(home, meta, "prepare")
        check("journal traversal refused and left for explicit recovery",
              rc == 2 and "PORTABLE_RECOVERY" in out and outside.read_bytes() == b"outside the portable home"
              and journal.is_file(), out)
        journal.unlink()
        portable_manifest = engine.read_json(home / "portable.json")
        portable_manifest["files"]["../outside.txt"] = {"size": outside.stat().st_size, "sha256": engine.sha256(outside)}
        engine.write_json(home / "portable.json", portable_manifest)
        rc, out = invoke(home, meta, "prepare")
        check("portable manifest traversal refused", rc == 2 and "Unsafe manifest path" in out, out)
        portable_manifest["files"].pop("../outside.txt")
        engine.write_json(home / "portable.json", portable_manifest)
        settings_path.unlink()
        settings_path.mkdir()
        nested = settings_path / "keep.txt"
        nested.write_bytes(b"keep file under settings directory")
        rc, out = invoke(home, meta, "prepare")
        check("unexpected settings directory and its contents are preserved", rc == 2
              and "PORTABLE_LAYOUT" in out and nested.read_bytes() == b"keep file under settings directory", out)

        legacy = fixture_zip(root, args.python_zip, releases, "9.0.3", root / "default.zip", enabled=False)
        with zipfile.ZipFile(legacy) as z:
            check("default packaging remains standalone", pack.TOP + "/" + pack.RECOMPLAUNCHER not in z.namelist())
    print(f"G6P162_RECOMPLAUNCHER PASS checks={len(passed)} game_starts=0", flush=True)


if __name__ == "__main__":
    main()
