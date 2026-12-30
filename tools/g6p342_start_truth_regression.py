#!/usr/bin/env python3
"""G6-P342: what the phone test of v200_rc3 found, so that it does not come back.
    g6p342_start_truth_regression.py [--apk APK] [--switch-setup ZIP] [--windows-exe EXE] [--pack GOOD.bin --old-pack FORMAT1.bin]

An old settings.txt that leads the game to an old graphics file; an app that says "ready" while the game refuses; a fallback that nobody sees; a
card's settings.txt of a test version; the picture of the game; landscape. With --apk, --switch-setup and --windows-exe the icons inside the real
packages are read; with --pack the real Switch program of the setup archive judges five cards in the stand-in for its system (hzn.py, about a
minute). The app itself is judged in the emulator: tools/portability/android/emu_start.py. No window, no game start."""
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/portability"), str(ROOT / "tools/portability/android")]
import g6p340_android_setup_regression as setup340  # noqa: E402
import graphics_file  # noqa: E402
import jpeg_baseline  # noqa: E402
import make_r3hd_icon as icons  # noqa: E402
import pack_setup  # noqa: E402
import r3hd_intake as intake  # noqa: E402
import setup_device as setup  # noqa: E402

DATA, GAME = Path(r"D:\Projects\rayman3hd-recomp-data"), ROOT / "private/extracted/5841123F"
APP = ROOT / "tools/portability/android/app/java/r3hd/port"
check, skipped = setup340.check, setup340.skipped
PLUME = "/sdcard/Android/data/r3hd.port/files/native_renderer_shaders.bin"


def text(p):
    return (ROOT / p).read_text(encoding="utf-8")


def argument(name):
    return Path(sys.argv[sys.argv.index(name) + 1]).resolve() if name in sys.argv else None


def starts(t, java):
    head = "[2026-12-28 21:00:00.000] [info] [core] [t1] "
    rows = {
        "ok": (head + "R3PLUME shader_pack=ok shaders=95 id=a\n" + head + "R3PLUME renderer=plume (native, no GPU emulation)\n", "native|", "used the native"),
        "phone": (head + f'R3PLUME fallback=xenos reason="shader_pack_version" path="{PLUME}": x\n' + head + "R3PLUME renderer=xenos\n", "compatible|shader_pack_version|", "of another version"),
        "recipe": (head + 'R3PLUME fallback=xenos reason="shader_pack_recipe" path="x": x\n' + head + "R3PLUME renderer=xenos\n", "compatible|shader_pack_recipe|", "of another version"),
        "mark": (head + 'R3PLUME fallback=xenos reason="previous_failure: device_lost" latch="x"\n' + head + "R3PLUME renderer=xenos\n", "compatible|previous_failure: device_lost|", "earlier start"),
        "chosen": (head + "R3PLUME renderer=xenos\n", "compatible||", "used the compatible renderer."),
        "failed": (head + "R3PLUME renderer=plume (native, no GPU emulation)\n" + head + 'R3PLUME init_failed reason="Vulkan: x" next_launch_fallback=xenos\n', "failed|Vulkan: x|", "failed: Vulkan: x"),
        "black": (head + "R3PLUME renderer=plume (native, no GPU emulation)\n" + head + 'R3PLUME render_check_failed reason="all_black_scene" drawn_frames=9\n', "failed|all_black_scene|", "all_black_scene"),
        "none": ("nothing\n", "unknown||", "")}
    for n, (s, _, _) in rows.items():
        (t / n).write_text(s, encoding="utf-8")
    said = java("start", *[t / n for n in rows], t / "not there").splitlines()
    for line, (n, (_, begins, has)) in zip(said, rows.items()):
        check(f"the start '{n}' is told as it was", line.startswith(begins) and has in line and (has or line.endswith("||")), line)
    check("no log: nothing is claimed", said[-1] == "unknown||", said[-1])
    source = "".join(text(f"tools/native_renderer/src/{n}.cpp") for n in ("app_bridge", "renderer"))
    check("the game still writes these lines", all(x in source for x in ('R3PLUME renderer=xenos', 'R3PLUME renderer=plume', 'R3PLUME fallback=xenos reason=\\"shader_pack_{}\\"', 'R3PLUME fallback=xenos reason=\\"previous_failure: {}\\"',
                                                                         'R3PLUME init_failed reason=\\"{}\\"', 'R3PLUME render_check_failed reason=\\"')))


def old_settings(t, java):
    rows = {"test version": (f"R3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS={PLUME}\n", True), "its rgba variant, Windows lines": (f"R3HD_RENDERER=plume\r\nR3HD_NATIVE_SHADERS={PLUME}\r\nR3HD_NATIVE_TEXTURES=rgba\r\n", True),
            "a person's own": ("# mine\nR3HD_TOUCH=off\n--resolution_scale=2\n", False), "only spoken of": (f"# R3HD_NATIVE_SHADERS={PLUME}\nR3HD_TOUCH=off\n", False)}
    for i, real in enumerate(sorted(DATA.glob("native_test_*/android/settings_plume*.txt"))):
        rows[f"the real one {real.parent.parent.name} {real.name}"] = (real.read_text(encoding="utf-8"), True)
    folders = []
    for i, (s, _) in enumerate(rows.values()):
        (t / str(i)).mkdir()
        (t / str(i) / "settings.txt").write_bytes(s.encode())
        folders.append(t / str(i))
    (t / "0/settings_of_test_version.txt").write_text("an earlier one")
    said = java("own", *folders, t).splitlines()
    for line, at, (n, (s, test)) in zip(said, folders, rows.items()):
        names = sorted(p.name for p in at.iterdir())
        want = ["settings_of_test_version.txt", "settings_of_test_version_2.txt"] if at.name == "0" else ["settings_of_test_version.txt"] if test else ["settings.txt"]
        check(f"settings.txt, {n}: {'set aside, nothing deleted' if test else 'stays'}", line == ("true true" if test else "false false") and names == want and (at / want[-1]).read_bytes() == s.encode(), (line, names))
    game, start = (APP / "GameActivity.java").read_text(encoding="utf-8"), (APP / "StartActivity.java").read_text(encoding="utf-8")
    check("the app alone names the renderer and the graphics file", "persons && Renderer.ours(line)" in game and "read(in, true)" in game and 'environment.put("R3HD_NATIVE_SHADERS", StartActivity.shaders(this).getPath())' in game)
    check("what is asked for and what is used are told apart: on the screen, on the first page, in the report", "This start uses the compatible renderer: %s" in game and "renderer_asked=%s renderer=%s" in game
          and "Renderer.last(" in start and '": renderer used "' in start)
    check("the graphics file can always be made again", "Make the graphics file again" in start and "if (!there) {" not in start)
    check("SDL does not decide the side of the screen", "setOrientationBis(int w, int h, boolean resizable, String hint) {\n        setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);" in game.replace("\r\n", "\n"))


def picture(t):
    """A made-up picture of the same kind as the game's: 64 x 64, RGB, every kind of row filter."""
    import zlib
    size, rgb = 64, bytes((x * 4 if c == 0 else y * 4 if c == 1 else (x ^ y) * 4) & 255 for y in range(64) for x in range(64) for c in range(3))
    raw, before = b"", bytes(192)
    for y in range(size):
        row, how = rgb[y * 192:(y + 1) * 192], y % 5
        line = bytearray()
        for i, v in enumerate(row):
            a, b, c = row[i - 3] if i > 2 else 0, before[i], before[i - 3] if i > 2 else 0
            p = a + b - c
            line.append((v - (0, a, b, (a + b) // 2, min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2])[how]) & 255)
        raw, before = raw + bytes([how]) + line, row
    part = lambda n, d: struct.pack(">I", len(d)) + n + d + struct.pack(">I", zlib.crc32(n + d))  # noqa: E731
    png = b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")
    check("the small PNG is read", jpeg_baseline.rgb_of_png(png) == (64, rgb))
    for n, bad in {"cut": png[:-40], "a palette": png[:25] + b"\x03" + png[26:], "no picture": b"x" * 99}.items():
        try:
            jpeg_baseline.rgb_of_png(bad)
            check(f"PNG refused: {n}", False)
        except (ValueError, struct.error):
            check(f"PNG refused: {n}", True)
    jpg = jpeg_baseline.title_jpeg(png)
    check("256 x 256 baseline JPEG", jpg[:2] == b"\xff\xd8" and jpg[-2:] == b"\xff\xd9" and struct.pack(">HBHHB", 17, 8, 256, 256, 3) in jpg and b"\xff\xc0" in jpg)
    if (GAME / "Thumbnail.png").is_file():
        data = (GAME / "Thumbnail.png").read_bytes()
        check("the game's own picture is one that this reads", jpeg_baseline.title_jpeg(data)[:2] == b"\xff\xd8")
        ico = next(iter(ROOT.glob("private/work/final_ux_101/runtime_local/data/play_icon.ico")), None)
        if ico:
            try:
                from PIL import Image
                check("it is the picture of Windows' Play icon", Image.open(io.BytesIO(data)).convert("RGB").tobytes() == Image.open(ico).convert("RGB").tobytes())
            except ImportError:
                skipped.append("Play icon: no Pillow")
    return png, jpg


def cards(t, java, png, jpg):
    """The app and the setup for the computer, on the same cards: a test version's settings go, the owner's stay, and neither promises what the console refuses."""
    from g6p338_shader_pack_regression import pack as good_pack
    game = {"Default.xex": b"xex" * 50, "Thumbnail.png": png}
    tree = setup340.lay(t / "game", game)
    tsv = t / "list"
    tsv.write_text("".join(f"{n}\t{len(b)}\t{setup340.sha(b)}\n" for n, b in sorted(game.items())), encoding="utf-8")
    pack, shot = t / "pack.bin", t / "picture.jpg"
    pack.write_bytes(good_pack())
    shot.write_bytes(jpg)
    former = b"R3HD_RENDERER=xenos\nTEST=1\n"
    code = b"\0" * 16 + b"NRO0" + b"\0" * 4 + struct.pack("<I", 0x100) + bytes(range(256))[0x1C:]
    menu = lambda picture: b"ASET" + struct.pack("<I6Q", 0, 56, len(picture), 56 + len(picture), 3, 0, 0) + picture + b"nac"  # noqa: E731
    files = {"r3hd.nro": code + menu(b"\xff\xd8own symbol"), "settings.txt": b"A=1\n", "settings_native.txt": b"A=1\nR3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS=sdmc:/switch/r3hd/cache/native_renderer_shaders.bin\n"}
    z = setup340.archive(t / "one.zip", files, part={"picture": "r3hd.nro", "former": {"settings.txt": [setup340.sha(former)]}})
    root = setup340.lay(t / "part", files)
    with zipfile.ZipFile(z) as f:
        (root / "setup.json").write_bytes(f.read("Top/app/program/setup.json"))
    part = setup.program(root)
    manifest = {n: (len(b), setup340.sha(b)) for n, b in game.items()}
    release = [{"id": "made-up", "content": {"manifest": "none", "manifest_sha256": ""}, "executable": {"sha256": manifest["Default.xex"][1]}, "package": {}}]
    real = intake.load_manifest, graphics_file.make
    intake.load_manifest = lambda r: manifest if r["id"] == "made-up" else real[0](r)
    graphics_file.make = lambda content, rel, target, **k: (target.parent.mkdir(parents=True, exist_ok=True), target.write_bytes(good_pack()))[1] > 0

    def both(name, before):
        out = []
        for who in ("app", "pc"):
            card = t / f"{name}_{who}"
            setup340.lay(card / "switch/r3hd", {"content/" + n: b for n, b in game.items()} | before)
            if who == "app":
                said = java("card", z, card, "", tsv, tree, pack, "-", shot)
                on, kept = " native=true " in said, "kept=settings.txt" in said
            else:
                said = setup.prepare(card, part=part, releases=release)
                on, kept = said["graphics"]["on"], said["kept"] == ["settings.txt"]
            home = card / "switch/r3hd"
            out.append((on, kept, (home / "settings.txt").read_bytes(), (home / "r3hd.nro").read_bytes(), said))
            check(f"{name}, {who}: the prepared program is found right with its other picture", not [x for x in setup.verify(card, part=part, releases=release)["wrong"] if "r3hd.nro" in x])
        return out
    try:
        for a in both("new", {}):
            found = jpeg_baseline.assets(a[3])
            check("new card: native, and the program itself has the game's picture for the console's menu", a[:3] == (True, False, files["settings_native.txt"]) and a[3][:256] == code
                  and found[1][0][:3] == b"\xff\xd8\xff" and found[1][0] != b"\xff\xd8own symbol" and found[1][1:] == [b"nac", b""] and a[3] == code + menu(found[1][0]), a[4])
        for a in both("former", {"settings.txt": former, "cache/plume_failed.flag": b"x", "cache/" + graphics_file.NAME: b"R3SP\x01\0\0\0old", "user/save": b"s"}):
            check("card of a test version: its settings and its old graphics file are replaced", a[:3] == (True, False, files["settings_native.txt"]), a[4])
        own = b"R3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS=sdmc:/old/place.bin\n"
        for a in both("own", {"settings.txt": own}):
            check("the owner's settings stay; no promise when they lead to another file", a[:3] == (False, True, own), a[4])
        own = b"MINE=1\nR3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS=sdmc:/switch/r3hd/cache/native_renderer_shaders.bin\n"
        for a in both("right", {"settings.txt": own}):
            check("the owner's settings that lead to the right file: native", a[:3] == (True, True, own), a[4])
        home = t / "right_pc/switch/r3hd"
        (home / "cache" / graphics_file.NAME).write_bytes(good_pack()[:-4])
        check("a damaged file on the card: no promise", not setup.native_on(home, part))
    finally:
        intake.load_manifest, graphics_file.make = real
    listed = pack_setup.CONSOLES["r3hd.nro"]
    check("the console's description names the picture and the settings of the test versions", listed["picture"] == "r3hd.nro" and len(listed["former"]["settings.txt"]) == 4)
    for p in sorted(DATA.glob("native_test_*/switch/switch/r3hd/settings.txt")):
        check(f"{p.parts[-5]}: its settings.txt is known", hashlib.sha256(p.read_bytes()).hexdigest() in listed["former"]["settings.txt"])


def packages(apk, archive, exe):
    game = lambda n: icons.png(n, icons.render(n, "game"))  # noqa: E731
    if apk:
        with zipfile.ZipFile(apk) as z:
            names = [n for n in z.namelist() if "ic_launcher" in n]
            from_apk = {}
            for n in names:
                for d, px, fg in (("-mdpi", 48, 108), ("-hdpi", 72, 162), ("-xhdpi", 96, 216), ("-xxhdpi", 144, 324), ("-xxxhdpi", 192, 432)):
                    if d + "-" in n and n.endswith(".png"):
                        from_apk[n] = (z.read(n), fg if "foreground" in n else px, "foreground" in n)

            def pixels(b):
                from PIL import Image
                i = Image.open(io.BytesIO(b)).convert("RGBA")
                b = i.tobytes()   # aapt2 forgets the colour of what cannot be seen
                return i.size[0], [b[k:k + 4] if b[k + 3] else b"" for k in range(0, len(b), 4)]
            try:
                same = lambda a, b: pixels(a) == pixels(b)  # noqa: E731
                wrong = [n for n, (b, px, fg) in from_apk.items() if not same(b, icons.png(px, icons.render_adaptive_foreground(px, "game") if fg else icons.render(px, "game")))]
                like = [n for n, (b, px, fg) in from_apk.items() if same(b, icons.png(px, icons.render_adaptive_foreground(px, "settings") if fg else icons.render(px, "settings")))]
                check("Android: 15 pictures, each the symbol of the game program and none that of Settings", len(from_apk) == 15 and not wrong and not like, (len(from_apk), wrong, like))
            except ImportError:
                skipped.append("Android icons: no Pillow")
            check("Android: the adaptive icon, round and not", sum(n.endswith(".xml") and "anydpi" in n for n in names) == 2, names)
            code = z.read("classes.dex")
            check("Android: the packaged code has the corrections", all(x in code for x in (b"settings_of_test_version.txt", b"This start uses the compatible renderer: %s", b"Thumbnail.png", b"setOrientationBis")))
            check("Android: no picture of the game inside", not any(n.lower().endswith("thumbnail.png") for n in z.namelist())
                  and (not (GAME / "Thumbnail.png").is_file() or setup340.sha((GAME / "Thumbnail.png").read_bytes()) not in {setup340.sha(z.read(n)) for n in z.namelist()}))
    if archive:
        with zipfile.ZipFile(archive) as z:
            top = z.namelist()[0].split("/")[0] + "/app/"
            nro, part = z.read(top + "program/r3hd.nro"), json.loads(z.read(top + "program/setup.json"))
            at = struct.unpack_from("<I", nro, 0x18)[0]
            off, size = struct.unpack_from("<QQ", nro, at + 8)
            check("Switch: the program's own picture is the symbol of the game program", nro[at:at + 4] == b"ASET" and nro[at + off:at + off + size] == icons.switch_jpeg("game") != icons.switch_jpeg("settings"))
            check("Switch: the setup brings the maker of the real picture, and no picture", part["picture"] == "r3hd.nro" and top + "tools/jpeg_baseline.py" in z.namelist() and not any(n.endswith("r3hd.jpg") for n in z.namelist()))
            check("Switch: the program tells when it cannot use the native renderer", b"The native renderer is chosen but cannot be used." in nro and b"build_rev=v2.0.0 " in nro)
    if exe:
        check("Windows: the game program has the same symbol, not that of Settings", game(256) in (b := exe.read_bytes()) and icons.png(256, icons.render(256, "settings")) not in b)


def console(t, archive, good, old):
    """The real program of the archive, on five cards, up to its own word about the graphics file."""
    emu = DATA / "switch/emu"
    if not (archive and good and old and (emu / "site/unicorn").is_dir() and GAME.is_dir()):
        skipped.append("the Switch program itself (--switch-setup, --pack, --old-pack)")
        return
    data = good.read_bytes()
    bad = bytearray(data)
    bad[len(bad) // 2] ^= 1
    mark = f"device_lost\npack={data[16:32].hex()}-{data[48:52].hex()}\nbuild=v2.0.0\n".encode()
    cases = {"right": (data, None, "R3PLUME shader_pack=ok shaders=95", "native check: usable"), "test version": (old.read_bytes(), None, 'reason="shader_pack_version"', "belongs to another version"),
             "missing": (None, None, 'reason="shader_pack_missing"', "is missing"), "damaged": (bytes(bad), None, 'reason="shader_pack_damaged"', "is damaged"),
             "mark": (data, mark, 'reason="previous_failure: device_lost"', "failed at an earlier start: device_lost")}
    with zipfile.ZipFile(archive) as z:
        top = z.namelist()[0].split("/")[0] + "/app/program/"
        rows = {n: z.read(top + n) for n in ("r3hd.nro", "button_pictures.bin", "settings_basic.txt", "settings_native.txt")}
    rows["settings.txt"] = rows["settings_native.txt"]

    def one(item):
        name, (pack, flag, _, _) = item
        card = t / name.replace(" ", "_")
        home = setup340.lay(card / "switch/r3hd", rows | ({"cache/" + graphics_file.NAME: pack} if pack else {}) | ({"cache/plume_failed.flag": flag} if flag else {}))
        env = dict(os.environ, PYTHONPATH=str(emu / "site"))
        subprocess.run([sys.executable, "-B", str(ROOT / "tools/portability/switch/hzn.py"), str(home / "r3hd.nro"), str(card), "--content", str(GAME), "--seconds", "45"], cwd=emu, env=env,
                       capture_output=True, timeout=200, creationflags=0x00004000 if os.name == "nt" else 0)
        return (home / "R3HD_REPORT.txt").read_text(encoding="utf-8", errors="replace")
    with ThreadPoolExecutor(3) as pool:
        for (name, (_, _, said, page)), report in zip(cases.items(), pool.map(one, cases.items())):
            check(f"the console's program, graphics file {name}: its verdict", said in report and ("R3PLUME renderer=plume" if name == "right" else "R3PLUME renderer=xenos") in report,
                  [x for x in report.splitlines() if "R3PLUME" in x][:4])
            check(f"the console's program, graphics file {name}: its page says the same", page in report and ("native check: page" in report) == (name != "right"), [x for x in report.splitlines() if "native check" in x])


def main():
    apk, archive, exe, good, old = map(argument, ("--apk", "--switch-setup", "--windows-exe", "--pack", "--old-pack"))
    with tempfile.TemporaryDirectory(prefix="r3hd_g6p342_") as d:
        t = Path(d).resolve()
        for n in ("starts", "own", "cards", "console"):
            (t / n).mkdir()
        java = setup340.Java(t)
        starts(t / "starts", java)
        old_settings(t / "own", java)
        png, jpg = picture(t)
        cards(t / "cards", java, png, jpg)
        packages(apk, archive, exe)
        console(t / "console", archive, good, old)
    for s in skipped:
        print("SKIP", s)
    print(f"G6P342_START_TRUTH {'FAIL ' + str(len(setup340.failed)) if setup340.failed else 'PASS'} {setup340.count} checks, {len(skipped)} skipped")
    return 1 if setup340.failed else 0


if __name__ == "__main__":
    sys.exit(main())
