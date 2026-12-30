#!/usr/bin/env python3
"""G6-P259: `r3hd_modkit.py inspect` on packages made here from drawn pictures and generated sound, against the person's own game files
(only read). Checks what it says about versions, memory, lengths, unused files, missing mods and meeting changes, and that it
installs nothing.   python tools/g6p259_inspect_regression.py"""
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_media as media  # noqa: E402
import r3hd_modkit as kit  # noqa: E402

ROOT, LINE = Path(__file__).resolve().parents[1], "VD_IN15_Murf_01_00"
bad = n = 0


def check(name, ok, seen=""):
    global bad, n
    n, bad = n + 1, bad + (not ok)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"   {seen}"))


def package(at: Path, mod_id, port, overrides, files, **more):
    at.mkdir()
    (at / "mod.json").write_text(json.dumps({
        "format": 1, "id": mod_id, "name": mod_id, "version": "1.0.0", "authors": ["test"], "license": "CC0-1.0", "description": "test",
        "target": {"title_id": kit.mods.TITLE_ID, "releases": kit.RELEASES, "min_port_version": port}, "overrides": overrides, **more}))
    for name, data in files.items():
        (at / name).parent.mkdir(exist_ok=True)
        (at / name).write_bytes(data)
    return str(at)


def main():
    with tempfile.TemporaryDirectory() as t:
        t, empty = Path(t), Path(t) / "mods"
        paths = dict(kit.paths_of(type("A", (), {"home": None, "cache": str(t / "cache"), "game_dir": None})), mods=empty)
        info = kit.mods.cmd_texture_info(paths, kit.DEFAULT_ENTRY)["bundles"][0]
        w, h = info["width"], info["height"]
        tex = {"type": "texture", "entry": kit.DEFAULT_ENTRY, "bundles": [info["bundle"]]}
        voice = {"type": "voice", "line": LINE, "language": "en", "sound": "v/a.wav"}
        big, small = (kit.png_bytes(w * k, h * k, bytes((90, 60, 200, 255)) * (w * h * k * k)) for k in (4, 1))
        a = package(t / "a", "test.a", "0.36.0", [dict(tex, hires="p/big.png"), voice],
                    {"p/big.png": big, "p/idle.png": small, "v/a.wav": media.make_wav(22050 * 40)}, requires=["test.absent"])
        b = package(t / "b", "test.b", "1.9.0", [dict(tex, image="p/s.png"), voice], {"p/s.png": small, "v/a.wav": media.make_wav(2000)})
        c = package(t / "c", "test.c", "1.7.0", [dict(tex, hires="p/big.png")], {"p/big.png": big})
        broken = package(t / "d", "test.d", "1.7.0", [dict(tex, image="p/s.png")], {"p/s.png": big})
        r = kit.inspect(paths, [a, b, c, broken, a])
        A, B, C, D, again = r["mods"]
        notes = " | ".join(A["notes"])
        check("the needed version follows the voice, and a manifest that says less is named", A["needs_port"] == "1.9.0"
              and "min_port_version is 0.36.0" in notes and "min_port_version" not in " ".join(B["notes"]), A)
        check("a file no change uses, and a missing required mod", "p/idle.png" in notes and "test.absent" in notes, notes)
        check("a recording much longer than the game's line", f"{LINE}.en: 40.0 s" in notes and not any(LINE in x for x in B["notes"]), notes)
        want = round(w * h * 16 * (0.5 if info["format"] == "DXT1" else 1) * 4 / 3 / (1 << 20), 1)
        check("the memory of the larger picture", C["larger_pictures"]["worst_level_mb"] == want, (C, want))
        check("the voice's share of its level", A["voices"]["lines"] == 1 and A["voices"]["fullest_level_mib"] == 1.7, A.get("voices"))
        check("a picture of the wrong size is refused with its reason, the others go on", "refused" in D and str(w * 4) in D["refused"], D)
        check("the same mod twice", "twice" in again["refused"], again)
        met = {(x["mod"], x["loses_to"]) for x in r["conflicts"]}
        check("the packages that meet, the first in the list wins", met == {("test.b", "test.a"), ("test.c", "test.a")}, r["conflicts"])
        check("a package alone meets nothing", kit.inspect(paths, [c])["conflicts"] == [])
        fix = (paths["game"] / "GAMEDATAbin/fix.lvl").read_bytes()
        base, count = kit.text_tables(fix)["en"]
        slots = []
        for v in struct.unpack_from(f">{count}I", fix, base):
            try:
                slots += [(v + kit.mods.REF_BIAS, kit.mods.text_slot(fix, v + kit.mods.REF_BIAS))] if v else []
            except kit.mods.Refusal:    # one text is no plain string
                pass
        plain = [(p, x) for p, x in slots if not kit.codes_of(x) and 30 < x.index(b"\0") < 40][:2]
        coded = next((p, x) for p, x in slots if kit.codes_of(x))
        texts = [{"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": p, "slot_sha256": kit.mods.sha256_bytes(x), "text": new}
                 for (p, x), new in zip([*plain, coded], ("Short", "W" * 30, "No code"))]
        T, = kit.inspect(paths, [package(t / "t", "test.t", "0.36.0", texts, {})])["mods"]
        seen = " | ".join(T.get("notes", []))
        check("texts: how many of the game's, a lost code is named, too wide is named, a shorter text is not", T.get("texts", {}).get("en", {})
              .get("changed") == 3 and "'No code'" in seen and "1 texts have a line wider" in seen and "WWW" in seen and "Short" not in seen, T)
        check("nothing is installed", not empty.exists())
        p = subprocess.run([sys.executable, str(ROOT / "tools/r3hd_modkit.py"), "inspect", b, "--json", "--cache", str(t / "cache")], capture_output=True)
        check("--json is one JSON document and the closing line", p.returncode == 0 and json.loads(p.stdout.decode().rsplit("R3HD_MODKIT", 1)[0])
              ["mods"][0]["id"] == "test.b", p.stdout[-300:])
    print(f"G6P259_INSPECT_REGRESSION {'FAIL' if bad else 'PASS'} {n - bad}/{n}")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
