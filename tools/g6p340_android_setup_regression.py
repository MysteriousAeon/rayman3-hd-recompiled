#!/usr/bin/env python3
"""G6-P340: what the Android app does without a computer, compared with the setup for the computer: the converted shader texts, the graphics file, and
the Switch's folder on a memory card.          g6p340_android_setup_regression.py [--archive SWITCH_SETUP.zip] [--whole-game]

The app's own Java runs here on the computer's Java; a folder stands for the card. --archive: the real setup archive; --whole-game: with the complete
local game (4 GB for a while). Android's own file chooser is only in the emulator and on a phone. No window, no game start."""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/portability"), str(ROOT / "tools/native_renderer"), str(ROOT / "tools/portability/android")]
import graphics_file  # noqa: E402
import make_shader_pack as maker  # noqa: E402
import port_game_shaders as port  # noqa: E402
import r3hd_intake as intake  # noqa: E402
import setup_device as setup  # noqa: E402

DATA = Path(r"D:\Projects\rayman3hd-recomp-data")
JAR = DATA / "android/apptools/platform/android.jar"
DXC = Path(os.environ.get("R3HD_DXC_FOLDER") or DATA / "native_proto/deps/dxc-bin")
GAME = ROOT / "private/extracted/5841123F"
JAVA = ROOT / "tools/portability/android/app/java/r3hd/port"
count, failed, skipped = 0, [], []


def check(name, ok, detail=""):
    global count
    count += 1
    if not ok:
        failed.append(name)
        print("FAIL", name, str(detail)[:700])


def sha(b):
    return hashlib.sha256(b).hexdigest()


def tree(p, skip=()):
    return {f.relative_to(p).as_posix(): sha(f.read_bytes()) for f in sorted(p.rglob("*")) if f.is_file() and f.name not in skip}


def lay(root, rows):
    for n, b in rows.items():
        (root / n).parent.mkdir(parents=True, exist_ok=True)
        (root / n).write_bytes(b)
    return root


class Java:
    def __init__(self, t):
        self.classes = t / "classes"
        self.classes.mkdir()
        files = [JAVA / f"{n}.java" for n in ("ShaderPort", "ShaderMaker", "ShaderPack", "SwitchSetup", "Place", "Json", "Importer", "GamePackage", "Words", "Renderer")]
        r = subprocess.run(["javac", "-nowarn", "-encoding", "UTF-8", "-cp", str(JAR), "-d", str(self.classes), *map(str, files), str(ROOT / "tools/portability/android/test/SetupTest.java")],
                           capture_output=True, text=True)
        check("the app's parts compile", r.returncode == 0, r.stderr)

    def __call__(self, *a):
        r = subprocess.run(["java", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-cp", str(self.classes), "r3hd.port.SetupTest", *map(str, a)], capture_output=True, text=True, encoding="utf-8")
        return r.stdout.strip() or r.stderr[-700:]


def shaders(t, java):
    if not (GAME / "psm").is_dir():
        skipped.append("shaders: no local game")
        return
    said = java("texts", GAME / "psm", t / "java").splitlines()
    rows = port.convert(str(GAME / "psm"), str(t / "python"))
    want = [f"{maker.KINDS[k]} {n} {sha(u)} {Path(f).name if f else '-'} {x}" for k, n, u, f, x in rows]
    check("the same shaders, microcode and marks in the same order", said == want, said[:3])
    a, b = ({p.relative_to(t / d).as_posix(): p.read_bytes() for p in (t / d).rglob("*.hlsl")} for d in ("python", "java"))
    check("every converted text is the same, byte for byte", len(a) == 81 and a == b, [k for k in a if a[k] != b.get(k)][:5])
    if not DXC.is_dir():
        skipped.append("graphics file: no DXC")
        return
    libs, exe = t / "libs", graphics_file.compiler(DXC)   # the desktop's compiler under the names in the app
    libs.mkdir()
    shutil.copy2(exe, libs / "libdxc.so")
    lib = next(p for p in (exe.with_name("dxcompiler.dll"), DXC / "lib/x64/libdxcompiler.so") if p.is_file())
    shutil.copy2(lib, libs / lib.name)
    expect = graphics_file.config()["packs"][intake.load_releases()[0]["id"]]["sha256"]
    args = (libs, ROOT / "tools/native_renderer", GAME / "psm")
    out = t / "out" / graphics_file.NAME
    out.parent.mkdir()
    said = java("shaders", *args, expect, out)
    check("the app makes the pinned graphics file, and leaves nothing else", said == "MADE true false" and sha(out.read_bytes()) == expect and [p.name for p in out.parent.iterdir()] == [out.name], said)
    out.write_bytes(b"before")
    said = java("shaders", *args, "0" * 64, out)
    check("another result is refused; what was there stays", said.startswith("NOT false the result differs") and out.read_bytes() == b"before", said)
    said = java("shaders", t / "java", *args[1:], expect, out)
    check("a compiler that does not start is told", said.startswith("NOT false") and out.read_bytes() == b"before", said)
    broken = shutil.copytree(GAME / "psm", t / "psm")
    victim = next(p for p in broken.iterdir() if p.name.lower() == "shadowmap.psh")
    victim.write_bytes(victim.read_bytes().replace(b"psmain", b"psmain(", 1))
    said = java("shaders", libs, args[1], broken, expect, out)
    check("a damaged shader is refused", said.startswith("NOT false") and out.read_bytes() == b"before", said)


def archive(at, files, **more):
    part = {"schema": 1, "name": "Nintendo Switch", "folder": "switch/r3hd", "content": "content", "free_mb": 1, "yours": ["settings.txt"],
            "graphics": {"file": "cache/" + graphics_file.NAME, "settings": {"settings.txt": "settings_native.txt"}}, "version": "2.0.0",
            "files": {n: [len(b), sha(b)] for n, b in files.items()}}
    part.update(more.pop("part", {}))
    with zipfile.ZipFile(at, "w") as z:
        for n, b in {**files, **more.pop("instead", {})}.items():
            z.writestr("Top/app/program/" + n, b)
        z.writestr("Top/app/program/setup.json", json.dumps(part))
        z.writestr("Top/app/config/native_renderer/shader_pack.json", json.dumps({"recipe": more.get("recipe") or maker.recipe().hex()}))
    return at


def cards(t, java):
    game = {"Default.xex": b"xex" * 50, "psm/a.vsh": b"float4", "GAMEDATAbin/a.bhf": b"abc" * 9999, "GAMEDATAbin/World/Ü.bin": b""}
    tree_ = lay(t / "game", game)
    tsv = t / "list"
    tsv.write_text("".join(f"{n}\t{len(b)}\t{sha(b)}\n" for n, b in sorted(game.items())), encoding="utf-8")
    from g6p338_shader_pack_regression import pack as good_pack
    pack = t / "pack.bin"
    pack.write_bytes(good_pack())
    one = {"r3hd.nro": b"NRO one", "settings.txt": b"A=1\n", "settings_native.txt": b"A=1\nR3HD_RENDERER=plume\n", "legal/x.txt": b"legal"}
    two = {**one, "r3hd.nro": b"NRO two", "settings_native.txt": b"A=2\nR3HD_RENDERER=plume\n"}
    z1, z2 = archive(t / "one.zip", one), archive(t / "two.zip", two)
    manifest = {n: (len(b), sha(b)) for n, b in game.items()}
    release = [{"id": "made-up", "content": {"manifest": "none", "manifest_sha256": ""}, "executable": {"sha256": manifest["Default.xex"][1]}, "package": {}}]
    real, intake.load_manifest = intake.load_manifest, lambda r: manifest if r["id"] == "made-up" else real(r)

    def part(files, name):
        root = lay(t / name, files)
        with zipfile.ZipFile(z1 if files is one else z2) as z:
            (root / "setup.json").write_bytes(z.read("Top/app/program/setup.json"))
        return setup.program(root)

    p1, p2 = part(one, "part1"), part(two, "part2")

    def run(z, card, chosen="", pack_=pack, stop="-"):
        return java("card", z, card, chosen, tsv, tree_, pack_ or "-", stop)

    def pc(card, p):   # what the setup for the computer says about this card
        return setup.verify(card, part=p, releases=release)

    try:
        card = t / "card"
        card.mkdir()
        said, home = run(z1, card), card / "switch/r3hd"
        check("new card: complete, native, and the setup for the computer agrees", said.startswith("DONE home=switch/r3hd new=true native=true kept= aside= no= ") and said.endswith("percent=100") and pc(card, p1)["ok"], (said, pc(card, p1)))
        check("nothing else is left on it", {p.name for p in home.iterdir()} == {"content", "cache", "legal", "r3hd.nro", "settings.txt", "settings_native.txt", "setup_record.json"}, list(home.iterdir()))
        lay(home, {"user/save": b"progress", "cache/plume_failed.flag": b"x", "cache/pipelines.bin": b"c"})
        said = run(z2, card)
        check("update: the game is kept, saves and caches stay, the mark of a failed start goes", " new=false native=true kept= " in said and pc(card, p2)["ok"] and (home / "user/save").read_bytes() == b"progress"
              and (home / "cache/pipelines.bin").is_file() and not (home / "cache/plume_failed.flag").exists() and b"A=2" in (home / "settings.txt").read_bytes(), said)
        (home / "settings.txt").write_bytes(b"R3HD_RENDERER=xenos\nMINE=1\n")
        said = run(z1, card)
        check("the owner's settings stay, the new ones are beside them", " native=false kept=settings.txt " in said and b"MINE" in (home / "settings.txt").read_bytes() and (home / "settings_new.txt").read_bytes() == one["settings_native.txt"], said)
        (home / "content/GAMEDATAbin/a.bhf").write_bytes(b"abd" * 9999)
        said = run(z1, card)
        check("a damaged game is set aside and copied again", " new=true " in said and " aside=content_old " in said and (home / "content_old/GAMEDATAbin/a.bhf").is_file() and pc(card, p1)["ok"] is True
              and (home / "user/save").is_file(), said)

        cut = t / "cut"
        cut.mkdir()
        said = run(z1, cut, stop="content_new/GAMEDATAbin/a.bhf")
        check("stopped in the middle: no game appears", said.startswith("REFUSED Stopped") and not (cut / "switch/r3hd/content").exists() and (cut / "switch/r3hd/content_new/Default.xex").is_file(), said)
        first = (cut / "switch/r3hd/content_new/Default.xex").stat().st_mtime_ns
        said = run(z1, cut)
        check("the next run goes on with what is right", " new=true " in said and pc(cut, p1)["ok"] and (cut / "switch/r3hd/content/Default.xex").stat().st_mtime_ns == first and not (cut / "switch/r3hd/content_new").exists(), said)

        for chosen, below in (("switch", "r3hd"), ("Switch/", "r3hd"), ("my/switch/r3hd", "."), ("Documents/Card", "switch/r3hd"), ("nintendoswitch", "switch/r3hd")):
            to = t / ("c_" + sha(chosen.encode())[:6])
            to.mkdir()
            said = run(z1, to, chosen)
            check(f"chosen folder {chosen!r}: the program goes to {below}", (to / below / "r3hd.nro").is_file() and said.startswith("DONE"), said)

        to = t / "nopack"
        to.mkdir()
        said = run(z1, to, pack_=None)
        check("without a graphics file: complete with the compatible renderer, and told", " native=false " in said and "no=there is no graphics file" in said and (to / "switch/r3hd/settings.txt").read_bytes() == one["settings.txt"], said)
        said = run(z1, to)
        check("later with one: the settings follow", " native=true kept= " in said and pc(to, p1)["ok"], said)
        to = t / "versions"
        to.mkdir()
        said = run(archive(t / "other.zip", one, recipe="0" * 32), to)
        check("an archive of another version of the renderer gets no graphics file of this one", "different versions" in said and not (to / "switch/r3hd/cache").exists() and " native=false " in said, said)

        # G6-P343: an update made in a folder of the phone, copied over the console's folder by hand
        def update(z, to, chosen="Documents", pack_=pack, more=()):
            return java("update", z, to, chosen, tsv, tree_, pack_ or "-", "-", *more)

        phone, console = t / "phone", t / "console"
        phone.mkdir(), console.mkdir()
        run(z1, console)
        there = console / "switch/r3hd"
        lay(there, {"user/save": b"progress", "settings.txt": b"MINE=1\n", "r3hd.jpg": b"mine"})
        said, new = update(z2, phone), phone / "Rayman 3 HD Switch update/switch"
        got = tree(new)
        check("update for copying: the program, the graphics file and the new default settings, nothing else", said.startswith("DONE home=Documents/Rayman 3 HD Switch update/switch ") and said.endswith("percent=100")
              and set(got) == {"r3hd/" + n for n in ("r3hd.nro", "settings_new.txt", "settings_native.txt", "legal/x.txt", "cache/" + graphics_file.NAME)}
              and (new / "r3hd/settings_new.txt").read_bytes() == two["settings_native.txt"], (said, sorted(got)))
        shutil.copytree(new, console / "switch", dirs_exist_ok=True)
        seen = pc(console, p2)
        check("copied over the console's folder: new program, own settings, saves, picture and game stay", (there / "r3hd.nro").read_bytes() == b"NRO two" and (there / "settings.txt").read_bytes() == b"MINE=1\n"
              and (there / "user/save").read_bytes() == b"progress" and (there / "r3hd.jpg").read_bytes() == b"mine" and all((there / "content" / n).read_bytes() == b for n, b in game.items()) and seen["ok"], seen)
        shot = t / "shot.jpg"
        shot.write_bytes(b"\xff\xd8\xffthe game's")
        code = b"\0" * 16 + b"NRO0" + b"\0" * 4 + b"\0\2\0\0" + b"c" * (512 - 28)
        menu = lambda p: b"ASET" + struct.pack("<I6Q", 0, 56, len(p), 56 + len(p), 3, 0, 0) + p + b"nac"  # noqa: E731
        z3 = archive(t / "three.zip", {**one, "r3hd.nro": code + menu(b"symbol")}, part={"picture": "r3hd.nro"})
        (t / "phone3").mkdir()
        said = update(z3, t / "phone3", more=[shot])
        check("the program of an update has the game's own picture for the menu, and is the same otherwise", said.startswith("DONE") and
              (t / "phone3/Rayman 3 HD Switch update/switch/r3hd/r3hd.nro").read_bytes() == code + menu(shot.read_bytes()), said)
        said = update(z1, phone, pack_=None)
        check("a second update in the same folder; without a graphics file none of an old version stays", said.startswith("DONE") and "no=there is no graphics file" in said and not (new / "r3hd/cache" / graphics_file.NAME).exists()
              and (new / "r3hd/r3hd.nro").read_bytes() == b"NRO one" and (new / "r3hd/settings_new.txt").read_bytes() == one["settings.txt"], said)

        bad = t / "bad"
        bad.mkdir()
        cases = {"a changed program": archive(t / "b1.zip", one, instead={"r3hd.nro": b"NRO onE"}), "a name outside": archive(t / "b2.zip", {**one, "../x": b"x"}),
                 "another place": archive(t / "b3.zip", one, part={"folder": "../.."}), "another content": archive(t / "b4.zip", one, part={"content": "../user"})}
        with zipfile.ZipFile(t / "b5.zip", "w") as z:
            z.writestr("a.txt", "x")
        cases["some ZIP"] = t / "b5.zip"
        for what, z in cases.items():
            for made in (run(z, bad), update(z, bad)):
                check(f"refused before anything is written: {what}", made.startswith("REFUSED Problem written=0 ") and not list(bad.iterdir()), made)
        wrong = lay(t / "wrong", {**game, "psm/a.vsh": b"float5"})
        said = java("card", z1, bad, "", tsv, wrong, pack, "-")
        check("a damaged copy in the app never becomes a game on the card", said.startswith("REFUSED Problem") and "psm/a.vsh" in said and not (bad / "switch/r3hd/content").exists(), said)
    finally:
        intake.load_manifest = real


def whole(t, java, real_archive, whole_game):
    if real_archive is None:
        skipped.append("the real archive (--archive)")
        return
    with zipfile.ZipFile(real_archive) as z:
        z.extractall(t / "archive")
    top = next((t / "archive").iterdir())
    part = setup.program(top / "app/program")
    if not whole_game or not GAME.is_dir():
        skipped.append("the whole game (--whole-game)")
        return
    release = intake.load_releases()[0]
    tsv = t / "content.tsv"
    tsv.write_text("".join(f"{n}\t{s}\t{h}\n" for n, (s, h) in sorted(intake.load_manifest(release).items())), encoding="utf-8")
    pack = t / graphics_file.NAME
    graphics_file.make(GAME, release, pack, dxc=DXC)
    card = t / "card"
    card.mkdir()
    said = java("card", real_archive, card / "", "switch", tsv, GAME, pack, "-")
    home = card / "r3hd"
    check("the real archive and game: complete", said.startswith("DONE home=r3hd new=true native=true"), said)
    (card / "switch").mkdir()
    home.rename(card / "switch/r3hd")
    home = card / "switch/r3hd"
    seen = setup.verify(card, part=part)
    check("the setup for the computer finds nothing wrong", seen["ok"], seen)
    want = dict(part["files"])
    got = tree(home, ("setup_record.json",))
    listed = {n: h for n, (_, h) in part["files"].items() if n != "settings.txt"}
    listed["settings.txt"] = want["settings_native.txt"][1]
    listed.update({"content/" + n: h for n, (_, h) in intake.load_manifest(release).items()})
    listed["cache/" + graphics_file.NAME] = sha(pack.read_bytes())
    check("exactly the files of the setup for the computer", got == listed, (len(got), len(listed), sorted(set(got) ^ set(listed))[:5]))


def ties():
    import build_app
    rows = build_app.settings_rows()
    check("every text has its Turkish", len(build_app.turkish(rows)) > 150)
    with tempfile.TemporaryDirectory() as d:
        build_app.assets(Path(d) / "a")
        a = Path(d) / "a"
        check("the app carries the headers and the checksum of the tested result", {p.name for p in (a / "shaders").iterdir()} == {p.name for p in (ROOT / "tools/native_renderer/shaders").glob("*.hlsli")}
              and (a / "shader_pack.txt").read_text().strip() == graphics_file.config()["packs"][intake.load_releases()[0]["id"]]["sha256"])
    source = (JAVA / "ShaderPort.java").read_text(encoding="utf-8")
    old = [x for rows_ in port.FIXES.values() for x in rows_]
    check("every correction of the original is in the app", source.count('{"r3') == len(old))
    made = (JAVA / "ShaderMaker.java").read_text(encoding="utf-8")
    check("the compiler's options are the original's", all(f'"{f}"' in made for f in maker.FLAGS[:-1]) and '"-fvk-invert-y"' in made and all(f'"{e}"' in made for e in maker.ENTRY.values()))
    manifest = (ROOT / "tools/portability/android/app/AndroidManifest.xml").read_text(encoding="utf-8")
    check("the app asks for no storage and no network", "STORAGE" not in manifest and "INTERNET" not in manifest and 'extractNativeLibs="true"' in manifest)
    script = (ROOT / "tools/portability/native_proto/build_android_dxc.sh").read_text(encoding="utf-8")
    check("the compiler's source is pinned", "COMMIT=416fab6b5c4ba956a320d9131102304da995edfc" in script)


def main():
    archive_ = Path(sys.argv[sys.argv.index("--archive") + 1]).resolve() if "--archive" in sys.argv else None
    with tempfile.TemporaryDirectory(prefix="r3hd_g6p340_") as d:
        t = Path(d).resolve()
        java = Java(t)
        for n, f in (("shaders", shaders), ("cards", cards), ("whole", lambda p, j: whole(p, j, archive_, "--whole-game" in sys.argv))):
            (t / n).mkdir()
            f(t / n, java)
        ties()
    for s in skipped:
        print("SKIP", s)
    print(f"G6P340_ANDROID_SETUP {'FAIL ' + str(len(failed)) if failed else 'PASS'} {count} checks, {len(skipped)} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
