#!/usr/bin/env python3
"""M49 (D-088): a small kit for mod authors, on top of the mod engine (tools/r3hd_mods.py). See MODDING.md.

    r3hd_modkit.py template OUT [--id ID] [--entry ENTRY] [--bundles B[,B]] [--find TEXT --text NEW]
    r3hd_modkit.py pack DIR OUT.zip
    r3hd_modkit.py glyphs "CHARACTERS" OUT.json [--release LETTERS]
    r3hd_modkit.py check SOURCE                                 r3hd_mods.py validate, with a short verdict
    r3hd_modkit.py selftest
Common: --home H (an installation; else R3HD_HOME, else the repository layout), --game-dir DIR, --cache DIR
(repository use: always a cache of your own, never private/play/cache), --json.

template  writes a working example mod into the new folder OUT, made only of synthetic data: a texture override whose
          PNG is a drawn test pattern (diagonal stripes, a frame and an arrow pointing up, so the picture's
          orientation can be checked in the game) at the exact size of ENTRY in the person's own game files, and, with
          --find, one text override (the game string TEXT found in fix.lvl -> NEW). The offset and slot hash come from
          the person's game files when the template is made; nothing of the game is copied into the folder. Then the
          folder is validated against those files.
pack      a deterministic .zip of a mod folder (mod.json first, sorted names, fixed time stamps; only the file kinds
          a mod may hold: .json .png .txt .md), validated before it is written.
glyphs    (D-449) ready `glyph` overrides for Latin letters with one accent, stroke or tail (ą č ő ș ů Ł ...) and
          „ ” ; – —, as a JSON list for mod.json's "overrides". Each is put together from the letters and accents of the
          person's own game font, named by position, and small shapes drawn here: no game picture is copied. --release
          adds the glyph-release that gives up letters the translation does not use, for room. Then it checks that the
          glyphs fit the font's picture.
check     validate a folder or .zip (format, names, sizes, every override against the game files) and say why not.

Nothing here installs a mod or writes game data: Settings > Mods > Install .zip (or r3hd_mods.py import) does that.
Standard library only (the installed Python has no extensions). Exit 0 ok, 2 refused, 1 internal error.
"""
import argparse
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_mods as mods  # noqa: E402

DEFAULT_ENTRY = "menu\\mnu_jard.dds"
DEFAULT_BUNDLES = ["GAMEDATAbin/fix"]
PORT_MIN = "0.36.0"
GLYPH_PORT_MIN = "1.8.0"   # D-449: the first port that accepts more than the nine characters of mods.GLYPH_CODES
RELEASES = ["x360-xbla-5841123F-v1"]


def paths_of(a) -> dict:
    return mods.resolve_paths(SimpleNamespace(home=a.home, mods_root=None, cache=a.cache, game_dir=a.game_dir))


def png_bytes(w: int, h: int, rgba: bytes) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def test_pattern(w: int, h: int) -> bytes:
    """Magenta / yellow diagonal stripes, a dark frame and a white arrow pointing to the top edge: synthetic data."""
    out = bytearray()
    band = max(4, min(w, h) // 8)
    for y in range(h):
        for x in range(w):
            nx, ny = (x + 0.5) / w, (y + 0.5) / h
            c = (0xE0, 0x30, 0xC0) if ((x + y) // band) % 2 == 0 else (0xFF, 0xD8, 0x30)
            if min(x, y, w - 1 - x, h - 1 - y) < max(1, min(w, h) // 32):
                c = (0x20, 0x10, 0x40)
            in_head = ny < 0.45 and ny > 0.12 and abs(nx - 0.5) < (ny - 0.12) * 0.75
            in_shaft = 0.45 <= ny < 0.85 and abs(nx - 0.5) < 0.08
            if in_head or in_shaft:
                c = (0xFF, 0xFF, 0xFF)
            out += bytes(c) + b"\xff"
    return bytes(out)


def make_template(paths, out: Path, mod_id: str, entry: str, bundles, find: str = None, new_text: str = None) -> dict:
    if out.exists():
        raise mods.Refusal("EXISTS", f"{out} exists; choose a new folder")
    info = mods.cmd_texture_info(paths, entry)
    hits = [b for b in info["bundles"] if bundles == "all" or b["bundle"] in bundles]
    if not hits:
        raise mods.Refusal("NOT_FOUND", f"{entry}: no such texture entry in {bundles} (r3hd_mods.py texture-info)")
    sizes = {(b["width"], b["height"]) for b in hits}
    if len(sizes) != 1:
        raise mods.Refusal("UNSUPPORTED", f"{entry} has different sizes in {bundles}: name one bundle with --bundles")
    w, h = sizes.pop()
    overrides = [{"type": "texture", "entry": entry, "bundles": bundles, "image": "textures/test_pattern.png"}]
    if find:
        found = mods.cmd_text_find(paths, find)["matches"]
        if len(found) != 1:
            raise mods.Refusal("NOT_FOUND", f"{find!r}: {len(found)} matches in fix.lvl; it must be exactly one")
        overrides.append({"type": "text", "file": "GAMEDATAbin/fix.lvl", "offset": found[0]["offset"],
                          "slot_sha256": found[0]["slot_sha256"], "text": new_text or find.upper()})
    manifest = {"format": 1, "id": mod_id, "name": "Example mod", "version": "1.0.0",
                "description": "An example made by r3hd_modkit.py template: a test pattern on one texture"
                               + (" and one changed text." if find else "."),
                "authors": ["Your name"], "license": "CC0-1.0",
                "target": {"title_id": mods.TITLE_ID, "releases": RELEASES, "min_port_version": PORT_MIN},
                "overrides": overrides}
    (out / "textures").mkdir(parents=True)
    (out / "textures" / "test_pattern.png").write_bytes(png_bytes(w, h, test_pattern(w, h)))
    (out / "mod.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "README.txt").write_text(
        f"{manifest['name']} {manifest['version']}\n\nMade with r3hd_modkit.py template. Replace textures/test_pattern.png"
        f" with your own picture of exactly {w} x {h} pixels (PNG), change the id, name and description in mod.json,"
        " then: r3hd_modkit.py pack THIS_FOLDER my_mod.zip, and install the .zip in Settings > Mods.\n", encoding="utf-8")
    try:
        result = mods.cmd_validate(paths, out)
    except mods.Refusal:
        shutil.rmtree(out, ignore_errors=True)  # a template that does not validate is not left behind
        raise
    return {"out": str(out), "entry": entry, "size": f"{w}x{h}", "overrides": len(overrides), "validate": result}


def pack(paths, src: Path, out: Path) -> dict:
    if not (src / "mod.json").is_file():
        raise mods.Refusal("BAD_PACKAGE", f"{src}: no mod.json")
    names = []
    for p in sorted(src.rglob("*")):
        if p.is_file():
            rel = p.relative_to(src).as_posix()
            if p.suffix.lower() not in mods.ALLOWED_EXT:
                raise mods.Refusal("BAD_PACKAGE", f"{rel}: a mod holds only {', '.join(sorted(mods.ALLOWED_EXT))} files")
            names.append(rel)
    result = mods.cmd_validate(paths, src)
    names.sort(key=lambda n: (n != "mod.json", n))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        for n in names:
            zi = zipfile.ZipInfo(n, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, (src / n).read_bytes())
    os.replace(tmp, out)
    mods.cmd_validate(paths, out)
    return {"out": str(out), "files": len(names), "validate": result}


# D-449: accents by their combining character: the font letters that carry one (small, capital), or a drawn shape.
FONT_MARKS = {"\u0301": "áÁ", "\u0300": "àÀ", "\u0302": "âÂ", "\u0303": "ãÃ", "\u0308": "äÄ"}
# name: (width, height, thickness, [polylines]); a closed line ends where it starts
SHAPES = {
    "\u030c": (13, 7, 3.4, [[(1.8, 1.6), (6.5, 5.2), (11.2, 1.6)]]),                        # caron
    "\u0306": (11, 6, 3.0, [[(1.4, 1.2), (2.8, 3.6), (5.5, 4.6), (8.2, 3.6), (9.6, 1.2)]]),   # breve
    "\u030b": (14, 8, 3.4, [[(2.0, 6.2), (5.4, 1.8)], [(8.4, 6.2), (11.8, 1.8)]]),           # double acute
    "\u030a": (10, 9, 2.4, [[(5 + 3.3 * math.cos(k * math.pi / 8), 4.5 + 3.0 * math.sin(k * math.pi / 8))
                             for k in range(17)]]),                                         # ring
    "\u0304": (12, 4, 3.2, [[(1.6, 2.0), (10.4, 2.0)]]),                                     # macron
    "\u0328": (9, 10, 2.9, [[(6.0, 0.6), (3.0, 3.4), (2.2, 6.0), (4.0, 8.2), (7.4, 7.6)]]),   # ogonek
    "bar": (12, 4, 3.0, [[(1.4, 2.0), (10.6, 2.0)]]),
    "slash": (13, 9, 3.2, [[(1.6, 7.2), (11.4, 1.8)]]),
    "\u2013": (16, 4, 2.8, [[(1.6, 2.0), (14.4, 2.0)]]),
    "\u2014": (26, 4, 2.8, [[(1.6, 2.0), (24.4, 2.0)]]),
}
# Each mark's letters, "base + accented letter" (the installed Python has no unicodedata; the regression compares)
ACCENTED = {
    "\u0300": "AÀ EÈ IÌ OÒ UÙ aà eè iì oò uù NǸ nǹ WẀ wẁ YỲ yỳ",
    "\u0301": "AÁ EÉ IÍ OÓ UÚ YÝ aá eé ií oó uú yý CĆ cć LĹ lĺ NŃ nń RŔ rŕ SŚ sś ZŹ zź GǴ gǵ KḰ kḱ MḾ mḿ PṔ pṕ WẂ wẃ",
    "\u0302": "AÂ EÊ IÎ OÔ UÛ aâ eê iî oô uû CĈ cĉ GĜ gĝ HĤ hĥ JĴ jĵ SŜ sŝ WŴ wŵ YŶ yŷ ZẐ zẑ",
    "\u0303": "AÃ NÑ OÕ aã nñ oõ IĨ iĩ UŨ uũ VṼ vṽ EẼ eẽ YỸ yỹ",
    "\u0304": "AĀ aā EĒ eē IĪ iī OŌ oō UŪ uū YȲ yȳ GḠ gḡ",
    "\u0306": "AĂ aă EĔ eĕ GĞ gğ IĬ iĭ OŎ oŏ UŬ uŭ",
    "\u0307": "CĊ cċ EĖ eė GĠ gġ Iİ ZŻ zż AȦ aȧ OȮ oȯ BḂ bḃ DḊ dḋ FḞ fḟ HḢ hḣ MṀ mṁ NṄ nṅ PṖ pṗ RṘ rṙ SṠ sṡ TṪ tṫ WẆ wẇ XẊ xẋ YẎ yẏ",
    "\u0308": "AÄ EË IÏ OÖ UÜ aä eë iï oö uü yÿ YŸ HḦ hḧ WẄ wẅ XẌ xẍ tẗ",
    "\u030a": "AÅ aå UŮ uů wẘ yẙ",
    "\u030b": "OŐ oő UŰ uű",
    "\u030c": "CČ cč DĎ dď EĚ eě LĽ lľ NŇ nň RŘ rř SŠ sš TŤ tť ZŽ zž AǍ aǎ IǏ iǐ OǑ oǒ UǓ uǔ GǦ gǧ KǨ kǩ jǰ HȞ hȟ",
    "\u0323": "BḄ bḅ DḌ dḍ HḤ hḥ KḲ kḳ LḶ lḷ MṂ mṃ NṆ nṇ RṚ rṛ SṢ sṣ TṬ tṭ VṾ vṿ WẈ wẉ ZẒ zẓ AẠ aạ EẸ eẹ IỊ iị OỌ oọ UỤ uụ YỴ yỵ",
    "\u0326": "SȘ sș TȚ tț",
    "\u0327": "CÇ cç GĢ gģ KĶ kķ LĻ lļ NŅ nņ RŖ rŗ SŞ sş TŢ tţ EȨ eȩ DḐ dḑ HḨ hḩ",
    "\u0328": "AĄ aą EĘ eę IĮ iį UŲ uų OǪ oǫ",
}
PARTS = {pair[1]: (pair[0], mark) for mark, pairs in ACCENTED.items() for pair in pairs.split()}
COMPOSED = {base + mark: ch for ch, (base, mark) in PARTS.items()}


def composed(text: str) -> str:
    """Letters typed with a separate accent, as one character."""
    for pair, ch in COMPOSED.items():
        text = text.replace(pair, ch)
    return text


STROKED = {"ł": ("l", "slash"), "Ł": ("L", "slash"), "đ": ("d", "bar"), "Đ": ("D", "bar"), "ħ": ("h", "bar"),
           "Ħ": ("H", "bar"), "ø": ("o", "slash"), "Ø": ("O", "slash"), "ŧ": ("t", "bar"), "Ŧ": ("T", "bar")}


def draw_shape(name: str) -> list:
    """A shape as the rows of a `bitmap` layer (4x4 samples per pixel)."""
    w, h, t, lines = SHAPES[name]
    segments = [(a, b) for line in lines for a, b in zip(line, line[1:])]

    def inside(px, py):
        for (x0, y0), (x1, y1) in segments:
            dx, dy = x1 - x0, y1 - y0
            k = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / (dx * dx + dy * dy)))
            if (px - x0 - k * dx) ** 2 + (py - y0 - k * dy) ** 2 <= t * t / 4:
                return True
        return False
    top = len(mods.BITMAP_LEVELS) - 1
    return ["".join(mods.BITMAP_LEVELS[round(top * sum(inside(x + (i + .5) / 4, y + (j + .5) / 4)
                                                       for i in range(4) for j in range(4)) / 16)]
                    for x in range(w)) for y in range(h)]


class Font:
    """The person's own game font: records, and where the ink of a letter is. Pictures are only measured."""

    def __init__(self, paths):
        fix = (paths["game"] / "GAMEDATAbin" / "fix.lvl").read_bytes()
        font = mods.read_font(fix)
        if font is None:
            raise mods.Refusal("TARGET_CHANGED", "the game's font is not the supported one")
        bhf, e, self.w, h, fmt = mods.resolve_texture(paths["game"], {"entry": mods.FONT["atlas"],
                                                                      "bundles": [mods.FONT["bundle"]]})[0]
        with open(bhf.with_suffix(".btf"), "rb") as f:
            f.seek(e[2])
            base = f.read(e[1])
        self.img = mods.decode_level(self.w, h, mods.level_rows((base, b""), mods.layout(self.w, h, fmt)[2][0], fmt), fmt)
        self.records = font["ray"]

    def letter(self, ch):
        """(width, height, baseline row, descent, the bands of inked rows [(first, last + 1)]) of a letter's cell."""
        x, y, h, w, _ps, d = self.records[ch.encode("cp1252")[0]][:6]
        d = d - 0x10000 if d > 0x7FFF else d
        ink = [any(self.img[((y + j) * self.w + x + i) * 4 + 3] >= 60 for i in range(w)) for j in range(h)]
        bands, start = [], None
        for j, on in enumerate(ink + [False]):
            if on and start is None:
                start = j
            elif not on and start is not None:
                bands.append((start, j))
                start = None
        return w, h, h - d, d, bands

    def columns(self, ch, rows):
        """The first and last + 1 inked column in some rows of a letter's cell."""
        x, y, _h, w = self.records[ch.encode("cp1252")[0]][:4]
        on = [i for i in range(w) if any(self.img[((y + j) * self.w + x + i) * 4 + 3] >= 60 for j in range(*rows))]
        return (on[0], on[-1] + 1) if on else (0, w)

    def crop(self, ch, rows):
        a, b = self.columns(ch, rows)
        return {"glyph": ch, "crop": [a, rows[0], b, rows[1]]}, b - a, rows[1] - rows[0]


def accented(font: Font, ch: str) -> dict:
    """A `glyph` override for one letter with one accent, stroke or tail."""
    if ch in STROKED:
        base, mark = STROKED[ch]
    elif ch in PARTS:
        base, mark = PARTS[ch]
    else:
        raise mods.Refusal("UNSUPPORTED", f"{ch}: not a Latin letter with one accent: write its 'layers' yourself "
                                          "(a PNG layer takes any drawing)")
    w, h, line, descent, bands = font.letter(base)
    upper = base.isupper()
    if mark == "\u0327" and base in "gGkKlLnNrR":
        mark = "\u0326"                    # Latvian writes these with a comma
    if mark == "\u030c" and base in "dtlL":
        mark = "'"                         # and these take an apostrophe after the letter
    if mark == "\u0326" and base == "g":
        mark = ","                         # its tail is in the way: the comma goes above
    above = mark in FONT_MARKS or mark in "\u030c\u0306\u030b\u030a\u0304\u0307,"
    body = bands[-1] if base in "ij" and above else (bands[0][0], bands[-1][1])
    left, right = font.columns(base, body)
    if mark in FONT_MARKS:
        src = FONT_MARKS[mark][upper]
        layer, mw, mh = font.crop(src, font.letter(src)[4][0])
    elif mark in ("\u0307", "\u0323"):     # a dot: the one of i
        layer, mw, mh = font.crop("i", font.letter("i")[4][0])
    elif mark in ("\u0326", ","):
        layer, mw, mh = font.crop(",", font.letter(",")[4][0])
    elif mark == "'":
        layer, mw, mh = font.crop("'", font.letter("'")[4][0])
    elif mark == "\u0327":
        src = "Ç" if upper else "ç"
        cl, ch_h = font.letter(src)[2], font.letter(src)[1]
        layer, mw, mh = font.crop(src, (cl, ch_h))
    elif mark in SHAPES:
        rows = draw_shape(mark)
        layer, mw, mh = {"bitmap": rows}, len(rows[0]), len(rows)
    else:
        raise mods.Refusal("UNSUPPORTED", f"{ch}: no accent shape for U+{ord(mark):04X}; write its 'layers' yourself")
    centre = (left + right) / 2
    up, down, width = line - body[0], descent, w
    if above:
        a = font.letter("Á" if upper else "á")[4]
        gap = max(1, a[1][0] - a[0][1]) if len(a) > 1 else 2
        x, y = round(centre - mw / 2), -(line - body[0]) - gap - mh
        up = -y
    elif mark == "'":
        x, y = right + 1, -(line - body[0])
        width = max(w, x + mw + 1)
    elif mark == "\u0328":
        x, y = round(right - mw + (0 if base in "aAuUiI" else -(right - left) * 0.2)), -1
    elif mark == "slash":
        x, y = round(centre - mw / 2), round(-(line - body[0]) / 2 - mh / 2)
        if base == "L":
            x = round(left + 2 - mw / 2) + 1
    elif mark == "bar":
        stem = {"d": 0.78, "h": 0.22, "D": 0.2, "t": 0.5}.get(base, 0.5)
        x = round(left + (right - left) * stem - mw / 2)
        y = round(-(line - body[0]) * (0.5 if upper else 0.8)) - mh // 2
    else:                                  # below
        x, y = round(centre - mw / 2), (0 if mark == "\u0327" else 2)
    if not above and mark not in ("'", "slash", "bar"):
        down = max(down, y + mh)
    shift = max(0, -x)
    width = max(width, x + mw) + shift
    layers = [{"glyph": base, "crop": [0, body[0], w, h], "x": shift, "y": up - (line - body[0])},
              layer | {"x": x + shift, "y": up + y}]
    return {"type": "glyph", "char": ch, "width": width, "height": up + down, "descent": down, "layers": layers}


def punctuation(font: Font, ch: str) -> dict:
    if ch in "\u2013\u2014":
        rows = draw_shape(ch)
        return {"type": "glyph", "char": ch, "width": len(rows[0]), "height": 10 + len(rows), "descent": 0,
                "layers": [{"bitmap": rows, "x": 0, "y": 0}]}
    if ch == ";":                          # a full stop at the height of the colon's upper one, over a comma
        (_, _, line, _, bands), rows = font.letter(":"), font.letter(",")[4][0]
        dot, w, _h = font.crop(":", bands[0])
        layer, cw, _h = font.crop(",", rows)
        base, up = font.letter(",")[2], line - bands[0][0]
        return {"type": "glyph", "char": ch, "width": max(w, cw) + 2, "height": up + rows[1] - base,
                "descent": rows[1] - base, "layers": [dot | {"x": 1, "y": 0}, layer | {"x": 1, "y": up + rows[0] - base}]}
    layer, w, h = font.crop(",", font.letter(",")[4][0])          # „ ”: two commas, on the line or at the top
    line, rows = font.letter(",")[2], font.letter(",")[4][0]
    low = ch == "„"
    up, down = (line - rows[0], rows[1] - line) if low else (line - rows[0] + 20, 0)
    return {"type": "glyph", "char": ch, "width": 2 * w + 4, "height": up + max(0, down), "descent": max(0, down),
            "layers": [layer | {"x": 1, "y": 0}, layer | {"x": w + 3, "y": 0}]}


def make_glyphs(paths, chars: str, out: Path, release: str = "") -> dict:
    if out.exists():
        raise mods.Refusal("EXISTS", f"{out} exists; choose a new file")
    chars = list(dict.fromkeys(c for c in composed(chars) if not c.isspace()))
    font = Font(paths)
    present = [c for c in chars if mods.glyph_problem(c) and c.encode("cp1252", "replace")[0] in mods.FONT_CODES - {0x3F}]
    chars = [c for c in chars if c not in present]
    problems = [f"{c}: {p}" for c in chars for p in [mods.glyph_problem(c)] if p]
    if problems or not chars:
        raise mods.Refusal("UNSUPPORTED", "; ".join(problems) or "the game's font has all of these characters")
    ov = [punctuation(font, c) if c in "„”;\u2013\u2014" else accented(font, c) for c in chars]
    if release:
        ov.append({"type": "glyph-release", "chars": release})
    manifest = {"format": 1, "id": "glyphs.check", "name": "glyphs", "version": "1.0.0",
                "target": {"title_id": mods.TITLE_ID, "releases": RELEASES, "min_port_version": PORT_MIN}, "overrides": ov}
    m = mods.parse_manifest({"mod.json": json.dumps(manifest).encode("utf-8")})
    mods.compile_glyphs(m, {}, paths)      # refuses what does not fit the font's picture
    out.write_text(json.dumps(ov, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"out": str(out), "glyphs": len(chars), "already_in_the_font": "".join(present), "min_port_version": GLYPH_PORT_MIN,
            "bytes": {c: f"{b:02X}" for c, b in mods.glyph_chars(m).items()}}


def selftest() -> int:
    checks = []

    def check(name, cond):
        checks.append(bool(cond))
        print(("ok   " if cond else "FAIL ") + name)
    pat = test_pattern(64, 32)
    check("test pattern: size, opaque, arrow at the top centre", len(pat) == 64 * 32 * 4
          and all(pat[i + 3] == 255 for i in range(0, len(pat), 4)) and pat[(10 * 64 + 32) * 4:(10 * 64 + 32) * 4 + 3] == b"\xff\xff\xff")
    png = png_bytes(64, 32, pat)
    check("png: signature and IHDR size", png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (64, 32))
    shapes = {n: draw_shape(n) for n in SHAPES}
    check("glyph shapes: every one has its size and valid levels, and ink that stays inside it",
          all(len(r) == SHAPES[n][1] and all(len(x) == SHAPES[n][0] and set(x) <= set(mods.BITMAP_LEVELS) for x in r)
              and any(mods.BITMAP_LEVELS[-1] in x for x in r) for n, r in shapes.items()))
    check("glyph shapes: a mark of the font is named by letters the font has",
          all(ord(c) in mods.FONT_CODES for v in FONT_MARKS.values() for c in v))
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "m"
        d.mkdir()
        (d / "mod.json").write_text("{}", encoding="utf-8")
        (d / "x.exe").write_bytes(b"MZ")
        try:
            pack({"game": Path(t)}, d, Path(t) / "o.zip")
            refused = False
        except mods.Refusal as e:
            refused = e.code == "BAD_PACKAGE"
        check("pack: refuses a file kind a mod may not hold", refused)
    ok = all(checks)
    print(f"R3HD_MODKIT_SELFTEST {'PASS' if ok else 'FAIL'} checks={len(checks)}")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["template", "pack", "glyphs", "check", "selftest"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--home")
    ap.add_argument("--game-dir")
    ap.add_argument("--cache", help="the encoder cache (default: the installation's cache folder)")
    ap.add_argument("--id", default="example.test-pattern")
    ap.add_argument("--entry", default=DEFAULT_ENTRY)
    ap.add_argument("--bundles", default=",".join(DEFAULT_BUNDLES))
    ap.add_argument("--find")
    ap.add_argument("--release", default="", help="glyphs: letters of the game's font to give up for room")
    ap.add_argument("--text")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):     # D-449: letters a console's code page lacks must not stop the tool
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    if a.cmd == "selftest":
        return selftest()
    try:
        paths = paths_of(a)
        if a.cmd == "template" and len(a.args) == 1:
            bundles = "all" if a.bundles == "all" else [b for b in a.bundles.split(",") if b]
            r = make_template(paths, Path(a.args[0]), a.id, a.entry, bundles, a.find, a.text)
        elif a.cmd == "pack" and len(a.args) == 2:
            r = pack(paths, Path(a.args[0]), Path(a.args[1]))
        elif a.cmd == "glyphs" and len(a.args) == 2:
            r = make_glyphs(paths, a.args[0], Path(a.args[1]), a.release)
        elif a.cmd == "check" and len(a.args) == 1:
            r = {"verdict": "OK", **mods.cmd_validate(paths, Path(a.args[0]))}
        else:
            raise mods.Refusal("USAGE", __doc__.splitlines()[2].strip())
        print(json.dumps(r, indent=1, ensure_ascii=not a.json))
        print(f"R3HD_MODKIT {a.cmd.upper()} OK")
        return 0
    except mods.Refusal as x:
        print(f"R3HD_MODKIT REFUSED {x.code}: {x.detail}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
