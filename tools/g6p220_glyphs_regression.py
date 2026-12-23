#!/usr/bin/env python3
"""G6-P220 (D-449) regression, no game run: more characters for translations, on the person's own game data.

The font constants of r3hd_mods.py against the real font, the letters of several Latin languages made by
`r3hd_modkit.py glyphs`, letter release, determinism, what stays untouched in the atlas, install / repeat / remove,
conflicts, and the PlayStation prompts drawn on the resulting page (with synthetic button art, so no prompt source is
needed). Everything is written to a temporary folder; game data is only read. Without game data only
the checks that need none run.

usage: g6p220_glyphs_regression.py
"""
import json
import struct
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import r3hd_button_prompts as prompts  # noqa: E402
import r3hd_modkit as kit  # noqa: E402
import r3hd_mods as rm  # noqa: E402

# The installed Python is python311.zip alone: none of CPython's extension modules except Tk's.
NOT_SHIPPED = ("unicodedata", "ctypes", "_ctypes", "_ssl", "_hashlib", "_socket", "_lzma", "_bz2", "_decimal",
               "_elementtree", "pyexpat", "select", "_sqlite3", "_asyncio", "_queue", "_uuid", "_overlapped")
if sys.platform != "win32":     # Linux uses the system's Python, where subprocess itself needs some of these
    NOT_SHIPPED = ("unicodedata", "ctypes", "_ctypes")
LANGUAGES = {"Polish": "ąćęłńśźżĄĆĘŁŃŚŹŻ", "Czech and Slovak": "čďěňřšťůžČŠŽŘ", "Hungarian": "őűŐŰ",
             "Romanian": "ăĂșȘțȚ", "Croatian": "čćđšžČĆĐŠŽ", "Baltic": "āēīūģķļņėįų", "Nordic": "åøÅØ"}
RELEASE = "ÿãîñêâäÚßÝÑÊÛÜ"
NATIVE = {k: (w, h, d, bytes((20 + 20 * i, 60, 200, 255)) * (w * h))
          for i, (k, (w, h, d, _)) in enumerate(prompts.NATIVE_GLYPHS.items())}
results = []


def check(ok, label, info=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'} {label}" + (f" :: {info}" if not ok and info else ""), flush=True)


def refusal(fn):
    try:
        fn()
    except rm.Refusal as x:
        return x.code
    return None


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(errors="backslashreplace")
    wrong = []
    for c in map(chr, range(0x21, 0x110000)):
        old = (unicodedata.category(c)[0] in "MCZ" or unicodedata.bidirectional(c) in ("R", "AL", "AN"))
        new = c != "\\" and bool(rm.glyph_problem(c)) and "already has" not in rm.glyph_problem(c)
        if old != new and c != "\\" and not (new and any(a <= ord(c) <= b for a, b in rm.RIGHT_TO_LEFT)):
            wrong.append(f"U+{ord(c):04X}")
    check(not wrong, "marks, invisible and right-to-left characters are told as unicodedata tells them", (len(wrong), wrong[:20]))
    check(all(unicodedata.normalize("NFD", ch) == base + mark for ch, (base, mark) in kit.PARTS.items())
          and kit.composed("a\u0328Z\u0307") == "ąŻ", "the accent table agrees with unicodedata")
    for tool in ("r3hd_mods.py", "r3hd_modkit.py"):
        code = (f"import sys, runpy; sys.modules.update(dict.fromkeys({NOT_SHIPPED!r})); sys.argv = ['x', 'selftest']; "
                "runpy.run_path(sys.argv.pop() and " + repr(str(TOOLS / tool)) + ", run_name='__main__')")
        code = code.replace("sys.argv.pop() and ", "")
        r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8")
        check(r.returncode == 0 and "SELFTEST PASS" in r.stdout, f"{tool} works without the modules the installed Python lacks",
              r.stderr[-300:])
    game = rm.ROOT / "private" / "extracted" / rm.TITLE_ID
    if not (game / "GAMEDATAbin" / "fix.lvl").is_file():
        print(f"SKIP real-font checks: no game data\nG6P220_GLYPHS {'PASS' if all(results) else 'FAIL'}")
        return 0 if all(results) else 1
    watched = {p: rm.sha256_bytes(p.read_bytes()) for p in (game / "GAMEDATAbin").glob("fix.*") if p.is_file()}
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        paths = {"game": game, "mods": td / "mods", "cache": td / "cache", "home": None}
        fix = (game / "GAMEDATAbin" / "fix.lvl").read_bytes()
        font = rm.read_font(fix)
        check(font["defined"] == rm.FONT_CODES, "the constants list exactly the codes the game's font defines")
        sub = rm.parse_vs_sub((game / rm.SUB_FILE).read_bytes())
        english = set(b"".join(sub["strings"][i] for k, i in sub["ids"].items() if k.startswith("vs.en.")))
        check(not english & rm.RELEASABLE, "no English subtitle uses a letter that can be released")

        def glyphs(chars, release="", name="g"):
            out = td / f"{name}.json"
            out.unlink(missing_ok=True)
            kit.make_glyphs(paths, chars, out, release)
            return json.loads(out.read_text(encoding="utf-8"))

        for lang, chars in LANGUAGES.items():
            ov = glyphs(chars, RELEASE)
            check([o["char"] for o in ov if o["type"] == "glyph"] == list(chars), f"{lang}: every letter is made and fits")
        pl = glyphs(LANGUAGES["Polish"] + "„”–", RELEASE, "pl")
        check(pl == glyphs(LANGUAGES["Polish"] + "„”–", RELEASE, "pl2"), "the same letters give the same overrides")
        check(not any("image" in ly for o in pl if o["type"] == "glyph" for ly in o["layers"]),
              "the overrides name letters by position and hold no picture of the game")
        check(refusal(lambda: glyphs("ǖ")) == "UNSUPPORTED" and refusal(lambda: glyphs("א")) == "UNSUPPORTED"
              and refusal(lambda: glyphs("Ж")) == "UNSUPPORTED", "letters it cannot make are refused, not guessed")
        check(refusal(lambda: glyphs("".join(LANGUAGES.values()))) == "UNSUPPORTED", "more than the atlas holds is refused")

        def mod(mid, ov, **kw):
            d = td / "src" / mid
            d.mkdir(parents=True, exist_ok=True)
            (d / "mod.json").write_text(json.dumps({
                "format": 1, "id": mid, "name": mid, "version": "1.0.0",
                "target": {"title_id": rm.TITLE_ID, "releases": kit.RELEASES, "min_port_version": kit.PORT_MIN},
                "overrides": ov, **kw}), encoding="utf-8")
            return d
        found = rm.cmd_text_find(paths, "Resume Game")["matches"][0]

        def text(t):
            return {"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": found["offset"],
                    "slot_sha256": found["slot_sha256"], "text": t}
        rm.cmd_import(paths, mod("pl.font", pl), enable=True)
        rm.cmd_import(paths, mod("pl.text", [text("Wróć żółw")], requires=["pl.font"]), enable=True)
        out = td / "plan"

        def plan():
            res = rm.resolve_all(paths, write_plan=out)
            states = {x["id"]: (x["state"], x.get("code")) for x in res["mods"]}
            data = Path(res["plan"]).read_bytes() if res.get("plan") else b""
            return states, b"\n".join(ln for ln in data.splitlines() if not ln.startswith(b"# written by"))   # a time
        states, first = plan()
        check({v[0] for v in states.values()} == {"active"}, "font mod and text mod apply together", states)
        check(plan()[1] == first, "repeating the launch gives the same plan")

        # what the atlas looks like now, read the way the prompt tool reads it
        ranges = rm.compile_mod(rm.parse_manifest(rm.load_installed(paths, "pl.font")), {}, paths)
        bhf, e, w, h, fmt = rm.resolve_texture(game, {"entry": rm.FONT["atlas"], "bundles": [rm.FONT["bundle"]]})[0]
        btf = bhf.with_suffix(".btf")
        with open(btf, "rb") as f:
            f.seek(e[2])
            base = f.read(e[1])
        now = bytearray(base)
        for path, off, data, _ in ranges:
            if path == btf and e[2] <= off < e[2] + e[1]:
                now[off - e[2]:off - e[2] + len(data)] = data
        lay = rm.layout(w, h, fmt)[2][0]
        old_img, new_img = (rm.decode_level(w, h, rm.level_rows((bytes(x), b""), lay, fmt), fmt) for x in (base, now))

        def cell(img, rec):
            return b"".join(img[((rec[1] + j) * w + rec[0]) * 4:((rec[1] + j) * w + rec[0] + rec[3]) * 4] for j in range(rec[2]))
        gone = {ord(c) for c in RELEASE}
        kept = [(b, c) for b in rm.FONT["fontray"] + rm.FONT["others"] for c, r in enumerate(rm.font_records(fix, b))
                if r[7] and r[6] == 0 and r[2] and r[3] and not (b in rm.FONT["fontray"] and c in gone)]
        changed = [(hex(b), chr(c)) for b, c in kept
                   if cell(old_img, rm.font_records(fix, b)[c]) != cell(new_img, rm.font_records(fix, b)[c])]
        check(not changed, f"all {len(kept)} other glyph pictures, the buttons included, are unchanged", changed[:8])
        codes = rm.glyph_codes([o["char"] for o in pl if o["type"] == "glyph"], gone)
        new = {}
        for path, off, data, what in ranges:
            if what.startswith("glyph ") and off < rm.FONT["fontray"][0] + 50 + 256 * 14 and off >= rm.FONT["fontray"][0]:
                new[(off - rm.FONT["fontray"][0] - 50) // 14] = struct.unpack(">6H2B", data)
        check(set(new) == set(codes.values()) and all(any(cell(new_img, r)[3::4]) for r in new.values()),
              "every new letter has a record at its code, and ink")
        boxes = [(r[0], r[1], r[0] + r[3], r[1] + r[2]) for r in new.values()]
        check(not any(a is not b and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for a in boxes for b in boxes),
              "the new letters do not overlap each other")

        # PlayStation prompts on that page
        with patch.object(prompts, "read_glyphs", return_value=NATIVE):
            r = prompts.prepare(game, td / "prompts", out / "plan.txt")
        check(r.get("result") == "ok" and "drawn on the mods' atlas" in r.get("reason", ""),
              "PlayStation prompts are drawn on the page with the new letters", r)

        # beside other mods
        rm.cmd_import(paths, mod("es.text", [text("Señal")]), enable=True)
        rm.cmd_move(paths, "es.text", "bottom")
        rm.cmd_set(paths, "pl.text", False)
        states, _ = plan()
        check(states["es.text"] == ("invalid", "CONFLICT") and states["pl.font"][0] == "active",
              "a lower mod that shows a released letter is refused with the reason, the font mod stays", states)
        rm.cmd_move(paths, "es.text", "top")
        states, _ = plan()
        check(states["es.text"][0] == "active" and states["pl.font"] == ("invalid", "CONFLICT"),
              "above it, that mod wins and the font mod is refused whole", states)
        for mid in ("pl.text", "es.text", "pl.font"):
            rm.cmd_remove(paths, mid)
        check(not plan()[1].count(b"range "), "removing the mods leaves nothing applied")
        rm.cmd_import(paths, mod("pl.font", pl), enable=True)
        rm.cmd_import(paths, mod("pl.text", [text("Wróć żółw")], requires=["pl.font"]), enable=True)
        again = plan()[1]
        check(again == first, "installing them again gives the first plan",
              [x for x in zip(first.splitlines(), again.splitlines()) if x[0] != x[1]][:4])
    check(watched == {p: rm.sha256_bytes(p.read_bytes()) for p in watched}, "game data unchanged")
    print(f"G6P220_GLYPHS {'PASS' if all(results) else 'FAIL'} {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
