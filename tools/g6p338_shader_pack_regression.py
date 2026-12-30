#!/usr/bin/env python3
"""G6-P338: the graphics file (shader pack) of the native renderer: its format in all three readers, how the setup makes, keeps, renews and
refuses it, the archives for players, and what ties the parts together.

    g6p338_shader_pack_regression.py [--stage PAYLOAD_FOLDER]

With the local game (private/extracted, private/raw) and the pinned DXC (R3HD_DXC_FOLDER or the prototype's checkout) the real preparation runs as
well; without them these checks are named as skipped. C++ needs clang (tools/devenv.bat on Windows), Java a JDK. No window, no game, no device."""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/portability"), str(ROOT / "tools/portability/switch"), str(ROOT / "tools/native_renderer")]
import graphics_file  # noqa: E402
import make_shader_pack as maker  # noqa: E402
import pack_setup  # noqa: E402
import r3hd_intake as intake  # noqa: E402
import setup_device as setup  # noqa: E402

DXC = Path(os.environ.get("R3HD_DXC_FOLDER") or r"D:\Projects\rayman3hd-recomp-data\native_proto\deps\dxc-bin")
GAME = ROOT / "private/extracted/5841123F"
ACCEPTED = "ffbdc20adf5a14f6db6116c65e2a620ffb2600822318b87a71683b9d2349221e"   # the shaders in the pack of native_test_1..5 (426d859e...), without its head
count, failed, skipped = 0, [], []


def check(name, ok, detail=""):
    global count
    count += 1
    if not ok:
        failed.append(name)
        print("FAIL", name, str(detail)[:600])


def refused(call, code):
    try:
        call()
    except intake.Refused as e:
        return e.code == code or print("   got", e)
    return False


def text(p):
    return (ROOT / p).read_text(encoding="utf-8")


def pack(rows=None, *, version=maker.VERSION, recipe=None, size=None, crc=None, tail=b""):
    spirv = b"\x03\x02\x23\x07" + bytes(16)
    rows = rows if rows is not None else [(0, 0, b"a.vsh\0", b"ucode", spirv), (1, 1, b"b.psh\0", b"uc", b""), (2, 0, b"r3_shadow_apply\0", b"", spirv), (2, 0, b"r3_red\0", b"", spirv)]
    pad = lambda b: b + bytes(-len(b) % 4)  # noqa: E731
    body = b"".join(struct.pack("<5I", k, x, len(n), len(u), len(c)) + pad(n) + pad(u) + pad(c) for k, x, n, u, c in rows) + tail
    return (b"R3SP" + struct.pack("<III", version, len(rows), maker.HEAD + len(body) if size is None else size) + bytes(16) + (recipe or maker.recipe())
            + struct.pack("<I", zlib.crc32(body) if crc is None else crc) + bytes(12) + body)


def corpus():
    good, s = pack(), b"\x03\x02\x23\x07" + bytes(16)
    red, shadow, vs, ps = (2, 0, b"r3_red\0", b"", s), (2, 0, b"r3_shadow_apply\0", b"", s), (0, 0, b"a\0", b"", s), (1, 0, b"b\0", b"", s)
    flip = bytearray(good)
    flip[-3] ^= 1
    return {"good": ("ok", good), "empty": ("damaged", b""), "short": ("damaged", b"R3S"), "other": ("damaged", b"PK\3\4" + bytes(200)),
            "head_only": ("damaged", good[:64]), "cut": ("damaged", good[:-8]), "cut_odd": ("damaged", good[:-3]), "longer": ("damaged", good + bytes(4)),
            "one_bit": ("damaged", bytes(flip)), "old_format": ("version", b"R3SP" + struct.pack("<III", 1, 95, 0) + bytes(400)), "newer_format": ("version", pack(version=9)),
            "old_cut": ("version", b"R3SP" + struct.pack("<I", 1)), "recipe": ("recipe", pack(recipe=bytes(16))),
            # right sums, wrong inside: only the two readers that look at every entry
            "no_vertex": ("damaged*", pack([ps, shadow, red])), "no_pass": ("damaged*", pack([vs, ps, red])), "kind": ("damaged*", pack([vs, ps, shadow, red, (3, 0, b"x\0", b"", s)])),
            "no_name": ("damaged*", pack([vs, ps, shadow, red, (0, 0, b"", b"", s)])), "open_name": ("damaged*", pack([vs, ps, shadow, red, (0, 0, b"abcd", b"", s)])),
            "no_spirv": ("damaged*", pack([vs, ps, shadow, red, (0, 0, b"x\0", b"", b"DXBC" + bytes(8))])), "behind_the_end": ("damaged*", pack(tail=struct.pack("<5I", 0, 0, 2, 0xFFFFFFF0, 4))),
            "rest": ("damaged*", pack(tail=bytes(40)))}


def readers(t: Path):
    rows = corpus()
    (t / "packs").mkdir()
    for name, (_, data) in rows.items():
        (t / "packs" / name).write_bytes(data)
        check(f"Python: {name}", (maker.problem(data) or "ok") == rows[name][0].rstrip("*"), maker.problem(data))
    check("Python: a file that is not there", maker.state(t / "none") == "missing")
    files = [str(t / "packs" / n) for n in rows]

    def cpp():
        exe, source = t / "pack.exe", str(ROOT / "tools/g6p338_shader_pack_test.cpp")
        front = ["cmd", "/c", str(ROOT / "tools/devenv.bat")] if os.name == "nt" else []
        if os.name != "nt" and not shutil.which("clang++"):
            return None
        r = subprocess.run([*front, "clang++", "-std=c++20", "-O1", "-Wall", "-Wextra", "-D_CRT_SECURE_NO_WARNINGS", source, "-o", str(exe)], capture_output=True, text=True, errors="replace")
        if r.returncode:
            return r.stdout + r.stderr
        return r.stderr + subprocess.run([str(exe), *files, str(t / "none")], capture_output=True, text=True).stdout

    def java():
        if not shutil.which("javac"):
            return None
        (t / "java/r3hd/port").mkdir(parents=True)
        (t / "java/r3hd/port/Words.java").write_text('package r3hd.port; final class Words { static String of(String s, Object... p) { return s; } }')
        (t / "java/r3hd/port/T.java").write_text('''package r3hd.port;
import java.io.*; import java.nio.file.*; import java.util.*;
public final class T { public static void main(String[] a) throws Exception {
  File to = new File(a[0], "kept"); Files.write(to.toPath(), new byte[] {1, 2, 3});
  for (int i = 1; i < a.length; i++) {
    byte[] b = Files.readAllBytes(Paths.get(a[i])); String p = ShaderPack.problem(b), said = "";
    File at = p.isEmpty() ? new File(a[0], "taken" + i) : to;
    try { ShaderPack.bring(new ByteArrayInputStream(b), at); } catch (IOException e) { said = e.getMessage(); }
    boolean right = p.isEmpty() ? Arrays.equals(Files.readAllBytes(at.toPath()), b) && ShaderPack.ready(at) && said.isEmpty() : to.length() == 3 && !ShaderPack.ready(to) && !said.isEmpty();
    System.out.println("PACK " + a[i] + " " + (p.isEmpty() ? "ok" : p) + " " + right + " " + (new File(at.getPath() + ".new").exists() ? "left" : "clean"));
  }
  System.out.println("GONE " + ShaderPack.ready(new File(a[0], "none")));
} }''')
        source = ROOT / "tools/portability/android/app/java/r3hd/port/ShaderPack.java"
        (t / "classes").mkdir()
        r = subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(t / "classes"), str(source), *map(str, (t / "java/r3hd/port").glob("*.java"))], capture_output=True, text=True)
        if r.returncode:
            return r.stderr
        return subprocess.run(["java", "-cp", str(t / "classes"), "r3hd.port.T", str(t), *files], capture_output=True, text=True).stdout

    with ThreadPoolExecutor(2) as pool:
        said = dict(zip(("C++", "Java"), pool.map(lambda f: f(), (cpp, java))))
    for who, out in said.items():
        if out is None:
            skipped.append(f"{who}: no compiler")
            continue
        for name, (want, _) in rows.items():
            got = next((x[len("PACK ") + len(str(t / "packs" / name)) + 1:].split() for x in out.splitlines() if x.startswith(f"PACK {t / 'packs' / name} ")), [out[-300:]])
            if who == "Java":   # G6-P342: the same verdict on every file, so the app never calls one ready that the game refuses; one word for another recipe
                want = {"recipe": "version"}.get(want, want).rstrip("*")
                check(f"Java: {name}", got == [want, "true", "clean"], got)
            else:
                check(f"C++: {name}", got[0] == want.rstrip("*"), got)
    if said["C++"] is not None:
        check("C++: no file, the mark of a failed start, no warnings", f"{t / 'none'} missing" in said["C++"] and "MARK PASS" in said["C++"] and "warning" not in said["C++"], said["C++"][-400:])
    if said["Java"] is not None:
        check("Java: no file", "GONE false" in said["Java"])


def ties():
    recipe, conf = maker.recipe().hex(), graphics_file.config()
    head, java = text("tools/native_renderer/src/shader_pack.h"), text("tools/portability/android/app/java/r3hd/port/ShaderPack.java")
    check("one recipe: maker, program, app, table", f'kPackRecipe[] = "{recipe}"' in head and f'RECIPE = "{recipe}"' in java and conf["recipe"] == recipe, recipe)
    check("one version", f"kPackVersion = {maker.VERSION};" in head and f"VERSION = {maker.VERSION}," in java)
    check("a result for each release of the intake", set(conf["packs"]) == {r["id"] for r in intake.load_releases()})
    names = {r["from"].rsplit("/", 1)[-1] for rows in conf["dxc"]["systems"].values() for r in rows}
    check("dxil.dll (other licence) is not carried", names == {"dxc.exe", "dxcompiler.dll", "dxc-linux", "libdxcompiler.so"}, names)
    pins = json.loads(text("config/build/toolchain.json"))["native_renderer"]
    check("the build's pins are complete", all(re.fullmatch("[0-9a-f]{40}", pins[n]["commit"]) for n in ("plume", "smaa")) and len(pins["plume"]["submodules"]) == 4)
    bridge, cmake = text("tools/native_renderer/src/app_bridge.cpp"), text("tools/native_renderer/native_renderer.cmake")
    configure = bridge[bridge.index("void Configure("):]
    check("the emulated renderer is the default", '"r3hd_renderer, "xenos"'.replace('"r3', "r3") in bridge and 'if (renderer != "plume" || config.graphics)' in configure)
    order = [configure.index(x) for x in ("pack.problem.empty()", "FailureMarkApplies(", 'LoadGpuPlugin("xenos", "null")', 'WriteLatch("incomplete_startup")')]
    check("pack and mark are looked at before the emulated renderer is given up", order == sorted(order), order)
    check("a private Windows build knows its built-in shaders in both files", re.search(r'title_shaders\.cpp" "\$\{R3NR\}/src/app_bridge\.cpp" APPEND PROPERTY COMPILE_DEFINITIONS R3NR_EMBED', cmake))
    check("only Windows builds shaders of the title in", "R3NR_EMBED" not in "".join(p.read_text(encoding="utf-8") for p in (ROOT / "tools/portability/native_proto").glob("*.sh")))
    for name in ("tools/build_milestone8.bat", "tools/linux/game/CMakeLists.txt"):
        check(f"{name}: no native renderer in the public build", not re.search("native_renderer|R3HD_NATIVE_RENDERER", text(name)))
    from basic_graphics import basic
    check("basic graphics mean the emulated renderer", basic()["env"]["R3HD_RENDERER"] == "xenos")
    sys.path.insert(0, str(ROOT / "tools/portability/android"))
    import build_app
    rows = build_app.settings_rows()
    row = next(r for r in rows if r["key"] == "renderer")
    check("Android: the emulated renderer is the default, and every text has its Turkish", row["default"] == "xenos" and build_app.turkish(rows))
    game = text("tools/portability/android/app/java/r3hd/port/GameActivity.java")
    check("Android: the file is handed over before basic graphics and settings.txt; settings.txt cannot name another one (G6-P342)", game.index('put("R3HD_NATIVE_SHADERS"') < game.index("guard(log,") < game.index("new File(at, Renderer.OWN)")
          and "persons && Renderer.ours(line)" in game)
    import pack as card
    import r3hd_release_audit as audit
    mine = dict(x.split("=", 1) for x in card.native_settings().splitlines() if x and x[0] != "#")
    tested = Path(r"D:\Projects\rayman3hd-recomp-data\native_test_5\switch\switch\r3hd\settings.txt")
    if tested.is_file():
        check("Switch: the settings with the native renderer are those of the console test", mine == dict(x.split("=", 1) for x in tested.read_text(encoding="utf-8").splitlines() if x and x[0] != "#"), mine)
    else:
        skipped.append("settings of native_test_5")
    check("release audit: a pack and a private build are recognized", audit.magic_type(pack()[:64]) == "GAME_SHADERS" and audit.EMBEDDED_SHADERS.decode() in text("tools/native_renderer/src/title_shaders.cpp"))
    check("the mark of a private build is not optimized away", "const volatile char kEmbeddedMark[]" in text("tools/native_renderer/src/title_shaders.cpp"))
    check("setup archives: the same two are refused", pack_setup.forbidden("x/y.dat", pack()) and pack_setup.forbidden("r3hd.nro", b"..." + audit.EMBEDDED_SHADERS + b".") and not pack_setup.forbidden("r3hd.nro", b"NRO"))


def card_setup(t: Path):
    """The Switch card with a made-up game; what makes the pack is replaced, its own checks are in real()."""
    files = {"Default.xex": b"xex" * 50, "psm/a.vsh": b"float4", "GAMEDATAbin/a.bhf": b"abc" * 999}
    manifest = {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in files.items()}
    release = [{"id": "made-up", "content": {"manifest": "none", "manifest_sha256": ""}, "executable": {"sha256": manifest["Default.xex"][1]}, "package": {}}]

    def lay(root, rows):
        for n, b in rows.items():
            (root / n).parent.mkdir(parents=True, exist_ok=True)
            (root / n).write_bytes(b)
        return root

    def part(name):
        rows = {"r3hd.nro": b"program " + name, "settings.txt": b"A=1\nR3HD_VIBRATION=10\n", "settings_native.txt": b"A=1\nR3HD_RENDERER=plume\n"}
        root = lay(t / f"part_{name.decode()}", rows)
        (root / "setup.json").write_text(json.dumps({"schema": 1, "name": "Test", "folder": "switch/r3hd", "content": "content", "free_mb": 1, "yours": ["settings.txt"], "version": "1",
                                                     "graphics": pack_setup.GRAPHICS, "files": {n: [len(b), hashlib.sha256(b).hexdigest()] for n, b in rows.items()}}))
        return setup.program(root)

    good, real, calls = pack(), (intake.load_manifest, graphics_file.make), []
    intake.load_manifest = lambda r: manifest if r["id"] == "made-up" else real[0](r)

    def made(content, rel, target, **k):
        calls.append(rel["id"])
        if target.is_file() and target.read_bytes() == good:
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(good)
        return True

    def fails(*a, **k):
        raise intake.Refused("SHADERS_FAILED", "DXC: x")
    try:
        graphics_file.make = made
        tree, card = lay(t / "tree", files), t / "card"
        card.mkdir()
        home, kw = card / "switch/r3hd", dict(releases=release)
        file, mark = home / "cache" / graphics_file.NAME, home / "cache" / graphics_file.MARK
        r = setup.prepare(card, tree, part=part(b"one"), **kw)
        check("new card: pack, native settings, complete", r["graphics"] == {"state": "new", "on": True} and file.read_bytes() == good and setup.native_on(home, part(b"one")) and setup.verify(card, part=part(b"one"), **kw)["ok"], r)
        lay(home, {"user/save": b"progress", "save_history/1/x": b"old", "cache/plume_failed.flag": b"x", "cache/pipelines.bin": b"cache"})
        r = setup.prepare(card, part=part(b"two"), **kw)
        check("an update without choosing the game: pack kept, saves and other caches stay, the mark of a failed start goes", r["graphics"] == {"state": "kept", "on": True} and r["game"] == "kept"
              and (home / "user/save").read_bytes() == b"progress" and (home / "save_history/1/x").is_file() and (home / "cache/pipelines.bin").is_file() and not mark.exists(), r)
        file.write_bytes(good[:-4])
        v = setup.verify(card, part=part(b"two"), **kw)
        check("a damaged pack is named", not v["ok"] and v["wrong"] == ["the graphics file is missing or cannot be used: damaged"], v)
        r = setup.prepare(card, part=part(b"two"), **kw)
        check("and repaired, the game stays", r["graphics"]["state"] == "new" and r["game"] == "kept" and setup.verify(card, part=part(b"two"), **kw)["ok"])
        (home / "settings.txt").write_bytes(b"R3HD_RENDERER=xenos\nMINE=1\n")
        r = setup.prepare(card, part=part(b"two"), **kw)
        check("the owner's choice of the emulated renderer stays", r["graphics"] == {"state": "kept", "on": False} and r["kept"] == ["settings.txt"] and b"MINE=1" in (home / "settings.txt").read_bytes()
              and b"plume" in (home / "settings_new.txt").read_bytes(), r)
        graphics_file.make = fails
        other = t / "card2"
        other.mkdir()
        r = setup.prepare(other, tree, part=part(b"one"), **kw)
        h2 = other / "switch/r3hd"
        check("no pack possible: the game is complete with the emulated renderer, and the reason is told", r["game"] == "new" and r["graphics"]["state"] == "failed" and not r["graphics"]["on"]
              and "DXC: x" in r["graphics"]["why"][1] and not setup.native_on(h2, part(b"one")) and (h2 / "r3hd.nro").is_file() and (h2 / "content/Default.xex").is_file(), r)
        graphics_file.make = made
        r = setup.prepare(other, part=part(b"one"), **kw)
        check("later it works: the settings change with it", r["graphics"] == {"state": "new", "on": True} and not r["kept"], r)
        check("every reason has a text for people, also in Turkish", all(c in setup.HELP and setup.HELP[c] in text("config/settings/device_setup_tr.json") for c in ("NO_SHADER_TOOLS", "SHADERS_FAILED")))
    finally:
        intake.load_manifest, graphics_file.make = real


def real_game(t: Path):
    if not (GAME / "psm").is_dir() or not DXC.is_dir():
        skipped.append("the real preparation: no local game or no DXC checkout")
        return
    release, conf = intake.load_releases()[0], graphics_file.config()
    want = conf["packs"][release["id"]]
    out = t / "Türkçe klasör ş" / graphics_file.NAME
    check("the real game: written", graphics_file.make(GAME, release, out, dxc=DXC))
    data = out.read_bytes()
    check("exactly the pinned file, usable", hashlib.sha256(data).hexdigest() == want["sha256"] and graphics_file.state(out) == "" and struct.unpack_from("<I", data, 8)[0] == 95)
    check("its shaders are those of the console and phone tests", hashlib.sha256(data[maker.HEAD:]).hexdigest() == ACCEPTED)
    check("again: kept", not graphics_file.make(GAME, release, out, dxc=DXC))
    out.write_bytes(data[:-100])
    old = out.read_bytes()
    stop = setup.Progress(stop=lambda: True)
    check("stopped, wrong compiler, wrong result: what was there stays", refused(lambda: graphics_file.make(GAME, release, out, dxc=DXC, progress=stop), "CANCELLED")
          and refused(lambda: graphics_file.make(GAME, release, out, dxc=t), "PROGRAM_DAMAGED") and out.read_bytes() == old)
    try:
        maker.make(GAME, out, graphics_file.compiler(DXC), force=True, expect="0" * 64)
        check("another result is refused", False)
    except maker.PackError as e:
        check("another result is refused", "differs" in str(e) and out.read_bytes() == old and [p.name for p in out.parent.iterdir()] == [out.name])
    check("repaired", graphics_file.make(GAME, release, out, dxc=DXC) and out.read_bytes() == data)
    changed = t / "changed"
    shutil.copytree(GAME / "psm", changed / "psm")
    victim = next(iter((changed / "psm").iterdir()))
    victim.write_bytes(victim.read_bytes() + b" ")
    check("a changed shader of the game is refused", refused(lambda: graphics_file.make(changed, release, t / "no" / "x.bin", dxc=DXC), "TREE_MISMATCH") and not (t / "no").exists())
    if os.name == "nt":
        env = dict(os.environ, R3HD_DXC_FOLDER=str(DXC))
        for source in [GAME, *[p for p in intake.candidates(ROOT / "private/raw")][:1]]:
            to = t / f"phone_{source.name[:6]}"
            to.mkdir()
            r = subprocess.run([sys.executable, "-B", str(ROOT / "tools/portability/setup_device.py"), "graphics", "--to", str(to), "--source", str(source)], env=env, capture_output=True, text=True)
            check(f"for Android, from {'the package' if source != GAME else 'a folder'}: the same file, nothing else", r.returncode == 0 and [p.name for p in to.iterdir()] == [graphics_file.NAME]
                  and (to / graphics_file.NAME).read_bytes() == data, r.stderr[-300:])


def archives(t: Path, stage: Path):
    if not DXC.is_dir() or not (ROOT / "external/rexglue-sdk/thirdparty/spirv-tools/LICENSE").is_file():
        skipped.append("archives: no DXC checkout or SDK")
        return
    fake = stage is None
    if fake:
        stage = t / "stage"
        for n, b in {"app/python/pythonw.exe": b"py", "app/licenses/Tcl-Tk-LICENSE.txt": b"t"}.items():
            (stage / n).parent.mkdir(parents=True, exist_ok=True)
            (stage / n).write_bytes(b)
        (stage / "payload.json").write_text(json.dumps({"files": {n: {"sha256": hashlib.sha256((stage / n).read_bytes()).hexdigest()} for n in ("app/python/pythonw.exe", "app/licenses/Tcl-Tk-LICENSE.txt")}}))
    made = pack_setup.collect_android(stage, "9", DXC)
    pack_setup.write(made, t / "android.zip", "Top")
    with zipfile.ZipFile(t / "android.zip") as z:
        z.extractall(t / "unpacked")
        check("the compiler for Linux may be started", z.getinfo("Top/app/tools/native_renderer/dxc/linux-x86_64/dxc").external_attr >> 16 & 0o111)
    top = t / "unpacked/Top"
    check("Android archive: guide, start files, licences, no program and no pack", (top / "Make the graphics file.cmd").is_file() and (top / "README.txt").is_file()
          and (top / "app/licenses/DirectXShaderCompiler-LICENSE.txt").is_file() and (top / "app/licenses/SPIRV-Tools-LICENSE.txt").is_file() and setup.program(top / "app/program")["graphics_only"]
          and not list(top.rglob("*.bin")) and not list(top.rglob("dxil*")))
    card = t / "acard"
    for n in ("r3hd.nro", "settings.txt", "settings_native.txt"):
        (card / n).parent.mkdir(exist_ok=True)
        (card / n).write_bytes(n.encode())
    (card / "content").mkdir()
    d = json.loads(pack_setup.collect(card, stage, "9", DXC)["app/program/setup.json"])
    check("Switch archive: knows the pack; without the compiler it is the one from before", d["graphics"] == pack_setup.GRAPHICS and "graphics" not in json.loads(pack_setup.collect(card, stage, "9")["app/program/setup.json"]))
    (card / "cache").mkdir()
    (card / "cache" / graphics_file.NAME).write_bytes(pack())
    try:
        pack_setup.collect(card, stage, "9", DXC)
        check("a pack in the card's folder is refused", False)
    except ValueError as e:
        check("a pack in the card's folder is refused", "made from the game" in str(e), e)
    if (GAME / "psm").is_dir() and os.name == "nt":
        python = sys.executable if fake else str(top / "app/python/python.exe")
        if not Path(python).is_file():
            python = str(top / "app/python/pythonw.exe")
        env = {k: v for k, v in os.environ.items() if k != "R3HD_DXC_FOLDER" and not k.startswith("PYTHON")}
        (t / "made").mkdir()
        r = subprocess.run([python, "-I", "-B", str(top / "app/tools/portability/setup_device.py"), "graphics", "--to", str(t / "made"), "--source", str(GAME)], env=env, capture_output=True, text=True, cwd=t)
        check(f"the unpacked archive makes the pinned file by itself ({'this Python' if fake else 'its own Python'})", graphics_file.state(t / "made" / graphics_file.NAME) == "", (r.returncode, r.stderr[-500:]))


def main() -> int:
    stage = Path(sys.argv[sys.argv.index("--stage") + 1]) if "--stage" in sys.argv else None
    with tempfile.TemporaryDirectory(prefix="r3hd_g6p338_") as d:
        t = Path(d).resolve()
        for n, part in (("readers", readers), ("card", card_setup), ("real", real_game), ("archives", lambda p: archives(p, stage))):
            (t / n).mkdir()
            part(t / n)
        ties()
    for s in skipped:
        print("SKIP", s)
    print(f"G6P338_SHADER_PACK {'FAIL ' + str(len(failed)) if failed else 'PASS'} {count} checks, {len(skipped)} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
