#!/usr/bin/env python3
"""G6-P317 (D-547): RecompLauncher on Linux. Synthetic binaries and game data; no launcher, no network, no game.

    g6p317_recomplauncher_linux_regression.py          Linux with a C compiler
    g6p317_recomplauncher_linux_regression.py ARCHIVE  only: does this Linux package start from the launcher? (any system)

The package is built by the real packager, then set up, started and updated the way RecompLauncher's docs say (docs/DEVELOPERS.md of
elripalda/RecompLauncher, 4bfa190): the first listed program made for the system, in its own folder, without {input:game} when no copy is given."""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "linux")]
import g6p162_recomplauncher_regression as base  # noqa: E402
import r3hd_linux_package as P  # noqa: E402

fails = []
LIMIT = 120   # seconds for one start; the launcher itself has no limit
MANIFEST = P.portable_zip.RECOMPLAUNCHER
STUB = b"""#!/bin/sh
for a in "$@"; do case $a in --user_data_root=*) mkdir -p "${a#*=}"; echo save > "${a#*=}/save.bin";; esac; done
{ printf '%s\\n' "$@"; env; } > "$STUB_OUT"
[ "$STUB_END" = crash ] && kill -SEGV $$
exit "${STUB_END:-0}"
"""


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n{str(detail)[-900:]}"), flush=True)
    fails.extend([] if ok else [name])


def chosen(home, programs, windows):
    """The launcher's rule (profile.rs listed_program): of the listed files that exist, the first made for the system, else the first."""
    there = [p for p in programs if (home / p).is_file()]
    return next((p for p in there if p.lower().endswith((".exe", ".bat", ".cmd", ".msi")) == windows), there[0] if there else None)


def run(home, verb, source=None, *extra, **env):
    meta = json.loads((home / MANIFEST).read_bytes())[verb]
    program = home / chosen(home, meta["program"], False)
    args = [a.replace("{install}", str(home)).replace("{input:game}", str(source)) for a in meta["args"] if source or "{input:game}" not in a]
    (home / "recompdata").mkdir(exist_ok=True)
    scratch = home / ".recomplauncher-tmp"
    if verb == "prepare":
        scratch.mkdir()
        env["TMPDIR"] = str(scratch)
    r = subprocess.run([str(program), *args, *extra], cwd=program.parent, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=LIMIT,
                       env={**os.environ, "RECOMPLAUNCHER": "1", "RECOMPLAUNCHER_DATA": str(home / "recompdata"), **env})
    if verb == "prepare":
        shutil.rmtree(scratch)
    return r.returncode, r.stdout + r.stderr


def archive_starts(path):
    """What was wrong with v1.8.0: no file in the Linux download, so the launcher used the Windows one."""
    with tarfile.open(path) as t:
        members = {m.name.split("/", 1)[1]: m for m in t if "/" in m.name}
        if MANIFEST not in members:
            return check(f"{Path(path).name} has {MANIFEST} at its top", False, "not there")
        raw = t.extractfile(members[MANIFEST]).read()
    meta = json.loads(raw)
    check(f"{Path(path).name} has {MANIFEST} at its top", True)
    for verb in ("start", "prepare"):
        script = [p for p in meta[verb]["program"] if p in members]
        check(f"{verb}: a listed program is in the package and may run", bool(script) and members[script[0]].mode & 0o111, meta[verb]["program"])
    check("the same file as for Windows", raw == P.portable_zip.RECOMPLAUNCHER_SOURCE.read_bytes().replace(b"\r\n", b"\n"))


def build(t):
    P.key_hits = lambda binaries: dict(P.KEY_BOUNDARY)   # stand-ins carry no key
    import r3hd_linux_build as LB
    LB.host_input_problems = lambda build_dir, log: []
    (t / "s.c").write_text("int f(void) { return 0; }\n")
    (t / "m.c").write_text("int main(void) { return 0; }\n")
    for rel in P.BINARIES:
        flags = [str(t / "m.c")] if rel == "bin/r3hd" else ["-shared", "-fPIC", str(t / "s.c")]
        subprocess.check_call(["cc", *flags, "-o", str(t / rel.split("/")[1])])
    P.build(t, t, t / "pkg.tar.gz", "g6p317")
    return t / "pkg.tar.gz"


def release(archive, home, version, releases):
    """The package as a release named version, with synthetic game hashes and a stand-in for the game, unpacked over home as an update is."""
    fresh = home.parent / ("new-" + version)
    with tarfile.open(archive) as z:
        z.extractall(fresh, filter="data")
    top = fresh / P.TOP
    changed = {"bin/r3hd": STUB + b"# " + version.encode() + b"\n",
               "app/config/intake/known_releases.json": P.encoded({"schema": 1, "releases": releases["table"]}),
               "app/reports/milestone1/data/content_manifest.tsv": releases["manifest"]}
    play = top / "app/tools/linux/r3hd_play.py"
    changed["app/tools/linux/r3hd_play.py"] = play.read_bytes().replace(releases["baseline_xex"].encode(), P.digest(base.XEX).encode())
    payload, portable = (json.loads((top / n).read_bytes()) for n in ("payload.json", "portable.json"))
    for rel, data in changed.items():
        (top / rel).write_bytes(data)
        payload["files"][rel] = {"size": len(data), "sha256": P.digest(data), "role": "fixture"}
    payload.update(version=version, payload_id=P.digest(P.encoded(payload["files"])),
                   requires={"release": releases["table"][0]["id"], "executable_sha256": P.digest(base.XEX)})
    (top / "payload.json").write_bytes(P.encoded(payload))
    for rel in (*changed, "payload.json"):
        data = (top / rel).read_bytes()
        portable["files"][rel] = {"size": len(data), "sha256": P.digest(data)}
    (top / "portable.json").write_bytes(P.encoded(portable))
    shutil.copytree(top, home, dirs_exist_ok=True)


def last(text):
    return text.strip().splitlines()[-1]


def test(t):
    archive = build(t)
    archive_starts(archive)
    meta = json.loads(P.portable_zip.RECOMPLAUNCHER_SOURCE.read_bytes())
    win = t / "win"
    for rel in ("app/python/python.exe", "app/python/pythonw.exe", "RecompLauncher.sh"):
        (win / rel).parent.mkdir(parents=True, exist_ok=True)
        (win / rel).write_bytes(b"")
    check("Windows still starts its own Python, also beside the Linux script",
          [chosen(win, meta[v]["program"], True) for v in ("start", "prepare")] == ["app/python/pythonw.exe", "app/python/python.exe"])
    for label, change in (("without the Linux program", lambda m: m["start"].update(program=["app/python/pythonw.exe"])),
                          ("with an argument the start does not know", lambda m: m["settings"][0]["choices"][0].update(args=["--fast"]))):
        bad = json.loads(json.dumps(meta))
        change(bad)
        try:
            P.portable_zip.check_recomplauncher(json.dumps(bad), P.TOP_FILES | set(P.LINUX_APP), platform="linux")
            check("refused: a file " + label, False)
        except ValueError:
            check("refused: a file " + label, True)

    source = t / "Copies [T\u00fcrk\u00e7e]" / "9F00AABBCCDDEEFF"
    source.parent.mkdir()
    source.write_bytes(base.stfs())
    first = base.engine.load_releases()[0]
    listed = f"Default.xex\t{len(base.XEX)}\t{P.digest(base.XEX)}\n".encode()
    releases = {"manifest": listed, "baseline_xex": first["executable"]["sha256"], "table": [
        {"id": "fixture", "package": base.engine.intake.read_header(source), "executable": {"path": "Default.xex", "sha256": P.digest(base.XEX)},
         "content": {"manifest": "reports/milestone1/data/content_manifest.tsv", "manifest_sha256": P.digest(listed), "files": 1, "bytes": len(base.XEX)}}]}
    home = t / "Library [\u0130stanbul]" / "rayman"
    release(archive, home, "9.0.1", releases)
    out_file = t / "game.txt"
    game = {"STUB_OUT": str(out_file)}

    rc, out = run(home, "start", **game)
    check("Play before setup: 2 with the reason", rc == 2 and "PACKAGE_REQUIRED" in out and not out_file.exists(), out)
    wrong = t / "wrong"
    wrong.write_bytes(base.stfs(title=0x12345678))
    rc, out = run(home, "prepare", wrong)
    check("a wrong copy sends the player back to that row", rc == 2 and last(out).startswith("wrong-input game "), out)
    rc, out = run(home, "prepare", source)
    values = base.progress_values(out)
    done = [home / d.replace("{install}/", "") for d in meta["prepare"]["done"]]
    check("setup: progress to 1, every file of done", rc == 0 and values == sorted(values) and values[-1] == 1 and all(d.is_file() for d in done), out)
    check("a new home starts with HD+", json.loads((home / "settings.json").read_bytes())["preset"] == "hdplus", out)
    rc, out = run(home, "prepare")
    check("setup again without the copy", rc == 0 and last(out) == "progress 1.000 Game data verified", out)

    rc, out = run(home, "start", None, "--render-scale=2", "--vsync=on", **game)
    seen = out_file.read_text() if out_file.exists() else ""
    check("Play starts the game with this launch's choices", rc == 0 and "--resolution_scale=2\n" in seen
          and "--vulkan_allow_present_mode_mailbox=false" in seen and "R3HD_DISPLAY_VSYNC=on" in seen, out + seen)
    check("everything stays in the game's folder", f"--user_data_root={home}/profiles/" in seen and f"--cache_root={home}/cache" in seen, seen)
    check("no lock is left", not (home / base.engine.LOCK).exists())
    for end, want in (("crash", 139), ("3", 1), ("2", 1)):
        rc, out = run(home, "start", **game, STUB_END=end)
        check(f"a game that ends with {end} is reported as {want}", rc == want, (rc, out))
    with base.engine.Lock(home):
        rc, out = run(home, "start", **game)
    check("a second start while one runs is refused", rc == 2 and "BUSY" in out, out)

    icon = home / "data/play_icon.ico"
    icon.write_bytes(b"icon")   # what a real package leaves; its thumbnail is not in the synthetic one
    (home / "data/content/Default.xex").write_bytes(b"damaged")
    rc, out = run(home, "prepare", source)
    check("damaged game data is repaired, the game's icon is no obstacle", rc == 0 and (home / "data/content/Default.xex").read_bytes() == base.XEX, out)

    save = home / "profiles/default/user/save.bin"
    settings = (home / "settings.json").read_bytes()
    release(archive, home, "9.0.2", releases)
    rc, out = run(home, "prepare")
    check("update: set up without the copy, save and settings kept", rc == 0 and save.read_bytes() == b"save\n"
          and (home / "settings.json").read_bytes() == settings and base.engine.read_state(home)["version"] == "9.0.2", out)
    rc, out = run(home, "start", **game)
    check("Play after the update", rc == 0, out)
    release(archive, home, "9.0.0", releases)
    rc, out = run(home, "prepare")
    check("an older release over a newer setup is refused", rc == 2 and "PORTABLE_DOWNGRADE" in out, out)
    release(archive, home, "9.0.3", releases)
    check("the newer one repairs it", run(home, "prepare")[0] == 0)

    rc, out = run(home, "start", None, "--open-settings", DISPLAY="", PATH="/usr/bin:/bin")
    check("no Settings window possible: 2 with what to install", rc == 2 and "tkinter" in out, out)
    window = t / "window.py"
    window.write_text("""import sys, types
sys.path.insert(0, sys.argv[1] + '/app/tools')
import r3hd_portable as r
from pathlib import Path
gui = r.linux_tool('r3hd_settings_gui')
play = sys.argv[2] == 'play'
fake = types.SimpleNamespace(gui_available=lambda: True, launch_play=gui.launch_play)
fake.run_settings = lambda home: fake.launch_play(home) and None if play else 0
sys.exit(r.recomplauncher_settings_linux(Path(sys.argv[1]), gui=fake))
""")
    for end, want in (("0", 0), ("3", 1)):
        out_file.unlink(missing_ok=True)
        r = subprocess.run([sys.executable, "-B", str(window), str(home), "play"], env={**os.environ, **game, "STUB_END": end}, timeout=120,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        check(f"Play in the Settings window: waits for the game ({end}) and returns {want}", r.returncode == want and out_file.exists(), r.stdout + r.stderr)
    out_file.unlink(missing_ok=True)
    r = subprocess.run([sys.executable, "-B", str(window), str(home), "close"], env={**os.environ, **game}, timeout=60)
    check("closing the Settings window starts nothing", r.returncode == 0 and not out_file.exists())

    r = subprocess.run([str(home / "RecompLauncher.sh"), "--no-input"], env={**os.environ, **game}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    check("Easy Setup skipped: the script is Play.sh", r.returncode == 0 and out_file.exists(), r.stdout + r.stderr)
    tools = t / "nopython"
    tools.mkdir()
    for n in ("dirname", "sh"):
        (tools / n).symlink_to(shutil.which(n))
    rc, out = run(home, "prepare", PATH=str(tools))
    check("without Python: 2, the reason is the last line", rc == 2 and last(out).startswith("Rayman 3 HD Recompiled needs Python 3.10"), out)
    check("no bytecode in the package", not list((home / "app").rglob("__pycache__")))


def main():
    if len(sys.argv) > 1:
        archive_starts(sys.argv[1])
    elif os.name == "nt":
        sys.exit("the whole test needs Linux; on Windows give it a package")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            test(Path(tmp))
    print("G6P317 " + ("FAIL " + "; ".join(fails) if fails else "PASS"))
    return bool(fails)


if __name__ == "__main__":
    sys.exit(main())
