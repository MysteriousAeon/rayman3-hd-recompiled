#!/usr/bin/env python3
"""The Android app: SDL's own Java classes and this folder's, the native libraries, no game data. Without --sign it is a private development
package, signed with a test key of this computer. --sign release uses the permanent key (signing.py) and checks the result against
config/release/android_signing.json; --sign migrate makes the private package that carries an installed test version over to the permanent key.

  build_app.py TOOLS SDL_JAVA LIBS OUT.apk
      TOOLS     the folder of get_tools.py (build-tools, platform)
      SDL_JAVA  thirdparty/SDL3/android-project/app/src/main/java of the SDK sources
      LIBS      the folder of libs.sh"""
import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent)]
import notices  # noqa: E402
import signing  # noqa: E402
NEEDED = ("libr3hd.so", "librexruntime.so", "librexgpu-xenos.so", "libffmpeg.so", "libmspack.so", "libc++_shared.so")
COMPILER = ("libdxc.so", "libdxcompiler.so")   # tools/portability/native_proto/build_android_dxc.sh
SYSTEM = {"libc.so", "libm.so", "libdl.so", "liblog.so", "libandroid.so", "libOpenSLES.so", "libaaudio.so", "libvulkan.so", "libEGL.so", "libGLESv2.so", "libz.so"}
EXE = ".exe" if os.name == "nt" else ""


def java_home() -> Path:
    """The JDK's own folder, as java reports it (only java and javac may be on the search path)."""
    p = subprocess.run(["java", "-XshowSettings:properties", "-version"], capture_output=True, text=True, errors="replace")
    return Path(next(line.split("=", 1)[1].strip() for line in p.stderr.splitlines() if line.strip().startswith("java.home =")))


def run(*cmd):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace")
    if p.returncode:
        sys.exit(f"{Path(str(cmd[0])).name} failed\n{(p.stdout + p.stderr)[-3000:]}")
    return p.stdout


def put(z: zipfile.ZipFile, name: str, data: bytes) -> None:
    """A file without this computer's time, so that the same sources and libraries give the same package."""
    row = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
    row.compress_type, row.external_attr, row.create_system = zipfile.ZIP_DEFLATED, 0o644 << 16, 3
    z.writestr(row, data, compresslevel=6)


def library_problem(path: Path) -> str:
    """Why Android could not load it: another machine, or parts not aligned for devices with 16 KB pages."""
    d = path.read_bytes()[:4096]
    if d[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", d, 18)[0] != 183:
        return "not an ARM64 library"
    off, size, count = struct.unpack_from("<Q", d, 32)[0], *struct.unpack_from("<HH", d, 54)
    for i in range(count):
        kind = struct.unpack_from("<I", d, off + i * size)[0]
        if kind == 1 and struct.unpack_from("<Q", d, off + i * size + 48)[0] < 16384:
            return "a part is not aligned to 16 KB"
    return ""


def needs(path: Path) -> set:
    """The libraries this one asks the loader for."""
    d = path.read_bytes()
    off, size, count = struct.unpack_from("<Q", d, 32)[0], *struct.unpack_from("<HH", d, 54)
    parts = [struct.unpack_from("<IIQQQQQQ", d, off + i * size) for i in range(count)]
    at = lambda v: next(v - p[3] + p[2] for p in parts if p[0] == 1 and p[3] <= v < p[3] + p[5])  # noqa: E731
    dyn = next(p for p in parts if p[0] == 2)
    rows = [struct.unpack_from("<QQ", d, o) for o in range(dyn[2], dyn[2] + dyn[5], 16)]
    text = at(next(v for t, v in rows if t == 5))
    return {d[text + v:d.index(b"\0", text + v)].decode() for t, v in rows if t == 1}


def settings_rows() -> list:
    """The app's settings page: [{group, key, label, help, default, options: [{value, label, env?, args?}]}], from the project's own registry and
    launcher tables, so the phone cannot drift from the PC. The defaults are HD+."""
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/linux")]
    import r3hd_play
    import r3hd_settings
    from r3hd_profile_env import profile_env
    registry = r3hd_settings.load_registry()["settings"]
    variable = {v: k for k, v in r3hd_play.ENV_FROM_PARAM.items()}

    def row(group, key, label, default, *options, help=""):
        out = {"group": group, "key": key, "label": label, "help": help, "default": default,
               "options": [{"value": v, "label": text, **{k: x for k, x in more.items() if x}} for v, text, more in options]}
        if default not in [o["value"] for o in out["options"]]:
            sys.exit(f"the setting {key} has no value {default}")
        return out

    def registered(group, key, *numbers, follow=False):
        """A setting of the PC version with its own names and explanation; numbers: the choices of a range; follow: what the picture says is the start."""
        s = registry[key]
        name = variable[s["launcher"]]
        if numbers and not all(s["range"]["min"] <= n <= s["range"]["max"] for n in numbers):
            sys.exit(f"the setting {key} does not reach {numbers}")
        rows = [(str(n), f"{n} %", {"env": {name: str(n)}}) for n in numbers] or [(v, s["value_labels"][v], {"env": {name: v}}) for v in s["values"]]
        if follow:
            rows.insert(0, ("picture", "As under Picture", {}))
        return row(group, key, s["label"], "picture" if follow else str(s["hdplus"]), *rows, help=s["help"])

    rate = lambda limit, fg: {"env": {k: v for k, v in r3hd_settings.frame_rate_plan(limit, fg)["env"].items() if v}}  # noqa: E731
    names = {"en": "English", "fr": "French", "es": "Spanish", "it": "Italian", "de": "German"}
    look, play, pad, touch, app = "Picture and sound", "Game", "Controls", "Controls on the screen", "App"
    return [
        row(look, "profile", "Picture", "hdplus", ("hdplus", "HD+ (corrected)", {"env": profile_env("hdplus")}),
            ("vanilla", "Vanilla (as on the Xbox 360)", {"env": profile_env("vanilla")})),
        row(look, "renderer", "Renderer", "xenos", ("xenos", "Compatible (as before)", {"env": {"R3HD_RENDERER": "xenos"}}),
            ("plume", "Native (faster, needs the graphics file)", {"env": {"R3HD_RENDERER": "plume"}}),
            help="Without a usable graphics file, or after a start that failed, the game uses the compatible renderer by itself. Multisampling, Picture Scaling, Lower Resolution When Slow and Brightness act only with the compatible renderer."),
        row(look, "render_scale", "Rendering resolution", "1",
            ("1", "720p (1x, original)", {"args": ["--resolution_scale=1"], "env": {"R3HD_NATIVE_SCALE": "1"}}),
            ("2", "1440p (2x)", {"args": ["--resolution_scale=2"], "env": {"R3HD_NATIVE_SCALE": "2"}}),
            ("3", "2160p (3x)", {"args": ["--resolution_scale=3"], "env": {"R3HD_NATIVE_SCALE": "3"}}),
            help="Higher values are sharper and need a much faster graphics chip."),
        row(look, "frames", "Frames per second", "60", ("60", "60", rate("60", "off")), ("120", "120 with Frame Generation (experimental)", rate("120", "on"))),
        registered(look, "msaa"),
        registered(look, "texture_filter", follow=True),
        registered(look, "edge_smoothing", follow=True),
        row(look, "ultrawide", registry["ultrawide"]["label"], "on",
            ("off", registry["ultrawide"]["value_labels"]["off"], {"env": {"R3HD_ULTRAWIDE": "off", "R3HD_ASPECT_RATIO": "16:9"}}),
            ("on", registry["ultrawide"]["value_labels"]["on"], {"env": {"R3HD_ULTRAWIDE": "on", "R3HD_ASPECT_RATIO": "auto"}}),
            help=registry["ultrawide"]["help"]),
        registered(look, "field_of_view"),
        registered(look, "picture_scaling"),
        registered(look, "scale_when_slow"),
        registered(look, "brightness", 60, 80, 90, 100, 110, 120, 135, 150),
        registered(look, "mono_sound"),
        row(play, "language", "Game language", "en", *((k, names[k], {"args": [f"--user_language={n}"]}) for k, n in r3hd_play.GAME_LANGUAGE_ID.items())),
        registered(play, "gameplay_subtitles", follow=True),
        registered(play, "subtitle_background"),
        registered(play, "subtitle_size"),
        registered(pad, "controller_camera_sensitivity", 20, 40, 60, 80, 100),
        registered(pad, "controller_invert_camera"),
        registered(pad, "controller_left_deadzone", 10, 15, 20, 30, 40, 50),
        registered(pad, "controller_right_deadzone", 10, 15, 20, 30, 40, 50),
        registered(pad, "controller_vibration", 0, 25, 50, 75, 100),
        registered(pad, "controller_prompts"),
        row(touch, "touch_size", "Size of the touch controls", "100", *((str(n), f"{n} %", {}) for n in (80, 90, 100, 115, 130))),
        row(touch, "touch_opacity", "Strength of the touch controls", "100", *((str(n), f"{n} %", {}) for n in (40, 70, 100, 150))),
        row(touch, "touch_camera", "Camera by touch", "stick", ("stick", "Hold and push", {}), ("swipe", "Swipe", {})),
        row(touch, "touch_rumble", "The phone vibrates like a controller", "on", ("off", "Off", {}), ("on", "On", {}), help="Vibration Strength sets how strongly."),
        row(touch, "touch_tick", "Short vibration for each touch button", "off", ("off", "Off", {}), ("on", "On", {})),
        row(app, "app_language", "Language of the app", "auto", ("auto", "As on the device", {}), ("en", "English", {}), ("tr", "T\u00fcrk\u00e7e", {})),
    ]


def turkish(rows: list, words: dict = None, code: str = None) -> dict:
    """assets/tr.json: every text of the app, from the PC version's own translation and app/words_tr.json. A missing or unused text is an error."""
    words = json.loads((HERE / "app/words_tr.json").read_text(encoding="utf-8")) if words is None else words
    known = {k: v["tr"] for k, v in json.loads((ROOT / "config/settings/ui_strings.json").read_text(encoding="utf-8"))["strings"].items() if v.get("tr")}
    code = "".join(p.read_text(encoding="utf-8") for p in sorted((HERE / "app/java").rglob("*.java"))) if code is None else code
    used = {json.loads(f'"{s}"') for s in re.findall(r'Words\.of\(\s*(?:[^",()]+ \? )?"((?:[^"\\]|\\.)*)"', code)}
    for r in rows:
        used |= {r["group"], r["label"], r["help"], *(o["label"] for o in r["options"])} - {""}
    same = {s for s in used if not re.search("[A-Za-z]{2}", s)} | {"T\u00fcrk\u00e7e"}
    out = {s: words.get(s) or known.get(s) for s in used - same}
    problems = [f"no Turkish: {s}" for s, t in out.items() if not t] + [f"not used: {s}" for s in words if s not in used]
    problems += [f"other places for values: {s}" for s, t in out.items() if t and s.count("%s") != t.count("%s")]
    if problems:
        sys.exit("\n".join(sorted(problems)))
    return dict(sorted(out.items()))


def assets(folder: Path) -> None:
    """What the app reads: the settings page, its Turkish and the list of game files (names, sizes and SHA-256 only, no content)."""
    folder.mkdir(parents=True)
    rows = settings_rows()
    (folder / "settings.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    sys.path.insert(0, str(HERE.parent))
    from basic_graphics import basic
    (folder / "basic.json").write_text(json.dumps(basic(), indent=1), encoding="utf-8")
    (folder / "tr.json").write_text(json.dumps(turkish(rows), indent=1, ensure_ascii=False), encoding="utf-8")
    sys.path.insert(0, str(ROOT / "tools"))
    import r3hd_intake
    rows = r3hd_intake.load_manifest(r3hd_intake.load_releases()[0])
    if len({p.lower() for p in rows}) != len(rows):
        sys.exit("two game files differ only in upper and lower case")
    release = r3hd_intake.load_releases()[0]["id"]   # G6-P340: what ShaderMaker needs to make the graphics file on the phone
    table = json.loads((ROOT / "config/native_renderer/shader_pack.json").read_text(encoding="utf-8"))
    (folder / "shader_pack.txt").write_text(table["packs"][release]["sha256"] + "\n", encoding="utf-8")
    (folder / "shaders").mkdir()
    for p in sorted((ROOT / "tools/native_renderer/shaders").glob("*.hlsli")):
        (folder / "shaders" / p.name).write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
    (folder / "content.tsv").write_bytes("".join(f"{p}\t{size}\t{sha}\n" for p, (size, sha) in sorted(rows.items())).encode())


def resources(folder: Path) -> None:
    """Deterministic launcher + adaptive icons from tools/make_r3hd_icon.py (MIT Fluent SVG, zero game art)."""
    sys.path.insert(0, str(ROOT / "tools"))
    import make_r3hd_icon  # noqa: E402

    densities = [("mdpi", 48, 108), ("hdpi", 72, 162), ("xhdpi", 96, 216), ("xxhdpi", 144, 324), ("xxxhdpi", 192, 432)]
    for name, px, fg_px in densities:
        d = folder / f"mipmap-{name}"
        d.mkdir(parents=True, exist_ok=True)
        icon_png = make_r3hd_icon.png(px, make_r3hd_icon.render(px, "game"))
        (d / "ic_launcher.png").write_bytes(icon_png)
        (d / "ic_launcher_round.png").write_bytes(icon_png)
        (d / "ic_launcher_foreground.png").write_bytes(
            make_r3hd_icon.png(fg_px, make_r3hd_icon.render_adaptive_foreground(fg_px, "game"))
        )
    anydpi = folder / "mipmap-anydpi-v26"
    anydpi.mkdir(parents=True, exist_ok=True)
    adaptive_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/ic_launcher_background" />\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n'
        '</adaptive-icon>\n'
    )
    (anydpi / "ic_launcher.xml").write_text(adaptive_xml, encoding="utf-8")
    (anydpi / "ic_launcher_round.xml").write_text(adaptive_xml, encoding="utf-8")
    values = folder / "values"
    values.mkdir(parents=True, exist_ok=True)
    (values / "colors.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">#1D5E9A</color>\n</resources>\n',
        encoding="utf-8",
    )


PRIVATE = "ACCEPTANCE-ONLY-"   # how the name of a file begins that has the permanent signature and must never be published


def manifest(out: Path, mark: str) -> Path:
    """The app's manifest; a private variant says so in its name and version, where the device shows them."""
    text = (HERE / "app/AndroidManifest.xml").read_text(encoding="utf-8")
    if mark:
        for old, new in (('android:label="Rayman 3 HD Recompiled"', f'android:label="R3HD {mark} (not for release)"'), ('android:versionName="2.0.0"', f'android:versionName="2.0.0-{mark}"')):
            if text.count(old) != 1:
                sys.exit(f"the manifest has no {old}")
            text = text.replace(old, new)
    out.write_text(text, encoding="utf-8")
    return out


def certificates(java: Path, jar: Path, apk: Path) -> list:
    """SHA-256 of the certificates this package is signed with now, as Android checks them."""
    text = run(java, "-jar", jar, "verify", "--min-sdk-version", "33", "--print-certs", apk)
    return re.findall(r"certificate SHA-256 digest: ([0-9a-f]{64})", text)


def sign(java: Path, jar: Path, test_key: Path, how: str, aligned: Path, out: Path) -> None:
    test = ["--ks", test_key, "--ks-pass", "pass:android"]
    if how == "test":
        run(java, "-jar", jar, "sign", *test, "--out", out, aligned)
        run(java, "-jar", jar, "verify", "--min-sdk-version", "30", out)
        return
    secret, want = signing.password(), signing.config()["certificate_sha256"]
    real = ["--ks", signing.home() / signing.STORE, "--ks-key-alias", signing.ALIAS, "--ks-pass", f"env:{signing.VARIABLE}"]
    if how == "release":
        signing.tool([java, "-jar", jar, "sign", *real, "--out", out, aligned], secret)
    else:   # Android's proof of a changed key: the test key itself vouches for the permanent one
        line = out.with_suffix(".lineage")
        signing.tool([java, "-jar", jar, "rotate", "--out", line, "--old-signer", *test, "--set-rollback", "false", "--new-signer", *real], secret)
        signing.tool([java, "-jar", jar, "sign", "--lineage", line, "--rotation-min-sdk-version", "30", *test, "--next-signer", *real, "--out", out, aligned], secret)
    run(java, "-jar", jar, "verify", "--min-sdk-version", "30", out)
    if certificates(java, jar, out) != [want]:
        sys.exit("the package is not signed with the permanent key alone")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tools", type=Path)
    ap.add_argument("sdl_java", type=Path)
    ap.add_argument("libs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--dxc", type=Path, required=True, help="the shader compiler for this kind of processor: libdxc.so (a program) and libdxcompiler.so")
    ap.add_argument("--debug-log", action="store_true", help="for the acceptance session: the same app with the native renderer's measurements in its log (R3HD_NATIVE_DEBUG=1)")
    ap.add_argument("--device-test", action="store_true", help="for a test round: the size of the picture changes once by itself after four minutes")
    ap.add_argument("--sign", choices=("test", "release", "migrate"), default="test")
    a = ap.parse_args(argv)
    mark = "MIGRATION" if a.sign == "migrate" else "DIAGNOSTIC" if a.sign == "release" and (a.debug_log or a.device_test) else ""
    if bool(mark) != a.out.name.startswith(PRIVATE) and a.sign != "test":
        sys.exit(f"only a private variant, and each of them, has a name that begins with {PRIVATE}")
    bt, jar = a.tools / "build-tools", a.tools / "platform/android.jar"
    where = {**{n: a.libs / n for n in NEEDED}, **{n: a.dxc / n for n in COMPILER}}
    for name, p in where.items():
        why = library_problem(p) if p.is_file() else "missing"
        if why:
            sys.exit(f"{name}: {why}")
    absent = sorted({n for p in where.values() for n in needs(p)} - set(where) - SYSTEM)
    if absent:
        sys.exit("the libraries need " + ", ".join(absent) + ", which are neither packed nor a part of Android")
    jdk = java_home() / "bin"
    key = a.tools / "study.keystore"
    if not key.is_file():   # a key for this computer's test packages only
        run(jdk / f"keytool{EXE}", "-genkeypair", "-keystore", key, "-storepass", "android", "-keypass", "android", "-alias", "study", "-keyalg", "RSA",
            "-keysize", "2048", "-validity", "10000", "-dname", "CN=port study")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.out.parent) as t:
        t = Path(t)
        sources = sorted([*a.sdl_java.rglob("*.java"), *(HERE / "app/java").rglob("*.java")])
        (t / "list").write_text("\n".join('"' + str(p.resolve()).replace("\\", "/") + '"' for p in sources))
        run(jdk / f"javac{EXE}", "-nowarn", "-source", "11", "-target", "11", "-encoding", "UTF-8", "-cp", jar, "-d", t / "classes", f"@{t / 'list'}")
        run(jdk / f"jar{EXE}", "cf", t / "classes.jar", "-C", t / "classes", ".")
        run(jdk / f"java{EXE}", "-cp", bt / "lib/d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "30", "--lib", jar, "--output", t, t / "classes.jar")
        assets(t / "assets")
        for name, data in notices.collect("android").items():   # shown by the app's Licences button
            (t / "assets/legal" / name).parent.mkdir(parents=True, exist_ok=True)
            (t / "assets/legal" / name).write_bytes(data)
        if a.device_test or a.debug_log:
            (t / "assets/device_test.txt").write_text("R3HD_NATIVE_DEBUG=1\n" if a.debug_log else "R3HD_SCALE_TRIAL=240\n")
        resources(t / "res")
        run(bt / f"aapt2{EXE}", "compile", "--dir", t / "res", "-o", t / "res.zip")
        run(bt / f"aapt2{EXE}", "link", "-I", jar, "--manifest", manifest(t / "AndroidManifest.xml", mark), "-A", t / "assets", "-o", t / "base.apk", t / "res.zip")
        with zipfile.ZipFile(t / "base.apk", "a", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            put(z, "classes.dex", (t / "classes.dex").read_bytes())
            for name, p in where.items():
                put(z, f"lib/arm64-v8a/{name}", p.read_bytes())
        run(bt / f"zipalign{EXE}", "-f", "-P", "16", "4", t / "base.apk", t / "aligned.apk")
        sign(jdk / f"java{EXE}", bt / "lib/apksigner.jar", key, a.sign, t / "aligned.apk", t / "signed.apk")
        shutil.move(t / "signed.apk", a.out)
    print("app", a.out, a.out.stat().st_size >> 20, "MB")


if __name__ == "__main__":
    main()
