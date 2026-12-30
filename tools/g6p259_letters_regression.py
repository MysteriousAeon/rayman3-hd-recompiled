#!/usr/bin/env python3
"""G6-P259: `r3hd_modkit.py letters` with texts written here, against the font in the person's own game files (only read). What the
planner says must be what the real font builder does.   python tools/g6p259_letters_regression.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_modkit as kit  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
bad = n = 0


def check(name, ok, seen=""):
    global bad, n
    n, bad = n + 1, bad + (not ok)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"   {str(seen).encode('ascii', 'backslashreplace').decode()}"))


def main():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        paths = {"game": ROOT / "private/extracted/5841123F", "home": t / "none", "root": t / "none/mods", "cache": t / "cache"}

        def text(name, value):
            (t / name).write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
            return t / name
        en = kit.letters(paths, [text("en.txt", "Hello world!")])
        check("English needs nothing", en["fits"] and not (en["ready"] or en["give_up"] or en["impossible"] or en["type_instead"]), en)
        pl = kit.letters(paths, [text("pl.json", {"a": "Zażółć gęślą jaźń", "b": ["ZAŻÓŁĆ GĘŚLĄ JAŹŃ", "„it\u2019s”"]})], t / "pl.out")
        check("Polish from a JSON file: all letters are made and fit, and the curly apostrophe has a substitute",
              set("ąćęłńśźżĄĆĘŁŃŚŹŻ„”") == set(pl["ready"]) and pl["fits"] and not pl["give_up"] and pl["type_instead"] == {"\u2019": "'"}, pl)
        check("the written overrides are the ones glyphs makes", {o["char"] for o in json.loads((t / "pl.out").read_text(encoding="utf-8"))} == set(pl["ready"]))
        many = kit.letters(paths, [text("many.txt", "ČŘŠŽĚŇŤĎŮĄĆĘŁŃŚŹŻŐŰĂȘȚ ăąćčďęěłńňőřśšťůűźżžșț é")], t / "many.out")
        check("many letters: some of the game's have to go, never one the text uses", many["fits"] and many["give_up"] and "é" not in many["give_up"], many)
        try:
            kit.make_glyphs(paths, many["ready"], t / "less", many["give_up"][:-1])
            fewer = True
        except kit.mods.Refusal:
            fewer = False
        check("one letter less given up, and the real builder refuses", not fewer)
        tr = kit.letters(paths, [text("tr.txt", "Pijamalı hasta yağız şoföre İĞNE ŞIK…")])
        check("Turkish works with old port versions", tr["fits"] and tr["min_port_version"] == kit.PORT_MIN and set(tr["ready"]) == set("ıİğĞşŞ…"), tr)
        ru = kit.letters(paths, [text("ru.txt", "Съешь ещё")])
        check("Cyrillic: letters that look Latin are named, the others need a drawing", ru["type_instead"].get("С") == "C" and "ъ" in ru["draw_yourself"] and ru["estimated"], ru)
        ar = kit.letters(paths, [text("ar.txt", "\u0645\u0631 ok")])
        check("Arabic is called impossible", set(ar["impossible"]) == {"\u0645", "\u0631"}, ar)
        cjk = kit.letters(paths, [text("cjk.txt", "".join(map(chr, range(0x4E00, 0x4E00 + 150))))])
        check("150 Chinese characters do not fit, and that is said", not cjk["fits"] and not cjk["give_up"], cjk)
        mod = t / "mod"
        mod.mkdir()
        (mod / "mod.json").write_text(json.dumps({"format": 1, "id": "test.l", "name": "l", "version": "1.0.0", "authors": ["test"], "license": "CC0-1.0",
                                                  "description": "t", "target": {"title_id": kit.mods.TITLE_ID, "releases": kit.RELEASES, "min_port_version": "1.8.0"},
                                                  "overrides": json.loads((t / "pl.out").read_text(encoding="utf-8")) + [
                                                      {"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": 0x9000, "slot_sha256": "0" * 64, "text": "gęś ů"}]}))
        own = kit.letters(paths, [mod])
        check("a mod's own letters are counted with the ones its texts still need", own["in_the_mod"] == "ęś" and own["ready"] == "ů" and own["fits"], own)
        check("only the asked files were written", sorted(p.name for p in t.glob("*.out")) == ["many.out", "pl.out"] and not (t / "none").exists())
    print(f"G6P259_LETTERS_REGRESSION {'FAIL' if bad else 'PASS'} {n - bad}/{n}")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
