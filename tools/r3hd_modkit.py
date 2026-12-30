#!/usr/bin/env python3
"""M49 (D-088): a small kit for mod authors, on top of the mod engine (tools/r3hd_mods.py). See MODDING.md.

    r3hd_modkit.py template OUT [--id ID] [--entry ENTRY] [--bundles B[,B]] [--find TEXT --text NEW]
    r3hd_modkit.py pack DIR OUT.zip
    r3hd_modkit.py glyphs "CHARACTERS" OUT.json [--release LETTERS]
    r3hd_modkit.py letters FILE [FILE ...] [--write OUT.json]   which letters a translation needs, and whether they fit
    r3hd_modkit.py voices FOLDER [--language en] [--write OUT.json]   your recordings: names, sound, length, missing lines
    r3hd_modkit.py sounds FOLDER [--write OUT.json]             the same for your own effects and pieces of music
    r3hd_modkit.py music [TEXT] | NAME TRACK.wav --write FOLDER  the game's music; one of its tracks replaced by yours
    r3hd_modkit.py subtitles MOVIE [FILE.srt] [--language en] [--write OUT]   a movie's subtitles to and from a SubRip file
    r3hd_modkit.py inspect SOURCE [SOURCE ...]                  what mods change and need, and where they meet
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
letters   before the work starts: reads texts (.txt, .csv, .json, or the folder or .zip of a mod) and says which letters the game's
          font has, which ones "glyphs" can make, which need a drawing of your own, and which can be typed another way or
          never work. Then it tries them in the font's picture and names the fewest letters to give up when room is short.
          --write saves the overrides as "glyphs" does. Reads only.
voices    a folder of your own recordings, each named like its line (VD_IN15_Murf_01_00.wav): files no line of the game has the name of,
          recordings the game cannot take, cut-off peaks, silence, long pauses, recordings much quieter or louder than the
          others, lengths far from the game's, the memory, and the lines of each level that are still missing. --write saves
          the overrides for the good ones. Reads only; the game's own voices are neither decoded nor copied.
sounds    the same for effects and music, each file named like the game's sound (r3hd_media.py sounds lists the names).
music     the game puts its music together from short pieces. Without a track: the tracks, their pieces, length and levels. With
          one (or several names with commas, for one long piece): cuts your WAV into pieces as long as the game's, starts it again when it is too short, and writes them with
          their overrides into a new folder.
subtitles the game's subtitles of a movie as a SubRip file (.srt), which every subtitle program opens; with FILE.srt, the overrides that
          make the movie show that file: other times, more or fewer lines. It names lines too fast to read, with more than two rows,
          at the same time as another, or after the movie's end. --write saves the result.
inspect   what each package changes, how much of the game's text it covers, the oldest port version it needs, the memory of its larger pictures and voices, voice
          lines much longer than the game's, texts wider than in every language of the game or without its button and colour codes, movie subtitles too fast to read, files no change names, missing required mods, and which changes of the
          packages meet (give them in the order of the mod list: the first wins). Lines to read; --json for tools.
check     validate a folder or .zip (format, names, sizes, every override against the game files) and say why not.

Nothing here installs a mod or writes game data: Settings > Mods > Install .zip (or r3hd_mods.py import) does that.
Standard library only (the installed Python has no extensions). Exit 0 ok, 2 refused, 1 internal error.
"""
import argparse
import array
import json
import math
import os
import re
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
    if ch == "\u0131":                     # the i without its dot
        w, h, _line, descent, bands = font.letter("i")
        return {"type": "glyph", "char": ch, "width": w, "height": h - bands[-1][0], "descent": descent,
                "layers": [{"glyph": "i", "crop": [0, bands[-1][0], w, h], "x": 0, "y": 0}]}
    if ch == "\u2026":
        layer, w, h = font.crop(".", font.letter(".")[4][0])
        return {"type": "glyph", "char": ch, "width": 3 * w + 8, "height": h, "descent": 0,
                "layers": [layer | {"x": 1 + k * (w + 3), "y": 0} for k in range(3)]}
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
    ov = [ready_glyph(font, c) for c in chars]
    if release:
        ov.append({"type": "glyph-release", "chars": release})
    manifest = {"format": 1, "id": "glyphs.check", "name": "glyphs", "version": "1.0.0",
                "target": {"title_id": mods.TITLE_ID, "releases": RELEASES, "min_port_version": PORT_MIN}, "overrides": ov}
    m = mods.parse_manifest({"mod.json": json.dumps(manifest).encode("utf-8")})
    mods.compile_glyphs(m, {}, paths)      # refuses what does not fit the font's picture
    out.write_text(json.dumps(ov, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"out": str(out), "glyphs": len(chars), "already_in_the_font": "".join(present), "min_port_version": GLYPH_PORT_MIN,
            "bytes": {c: f"{b:02X}" for c, b in mods.glyph_chars(m).items()}}


MARKS_READY = "„”;\u2013\u2014\u0131\u2026"
TYPED = {"\u2019": "'", "\u2018": "'", "\u201a": ",", "“": '"', "«": '"', "»": '"', "\u00a0": "a space", "\u202f": "a space", "\u2009": "a space",
         "\u2011": "-", "\u2212": "-", "\ufb01": "fi", "\ufb02": "fl"}
# Letters of the Cyrillic and Greek alphabets that look like a Latin one: typing that one costs no room.
TYPED.update(zip("АВЕКМНОРСТХаеорсухіјѕІЈЅΑΒΕΖΗΙΚΜΝΟΡΤΥΧοα", "ABEKMHOPCTXaeopcyxijsIJSABEZHIKMNOPTYXoa"))
DRAWN = (27, 30), (21, 23)   # width and height assumed for a letter the author has to draw: capital, small


def ready_glyph(font: Font, ch: str) -> dict:
    return punctuation(font, ch) if ch in MARKS_READY else accented(font, ch)


def texts_of(paths, sources: list) -> tuple:
    """(all texts, the glyph and glyph-release overrides already there) of text files and mods."""
    texts, own = [], []

    def strings(v):
        if isinstance(v, str):
            texts.append(v)
        elif isinstance(v, (list, dict)):
            for x in v.values() if isinstance(v, dict) else v:
                strings(x)
    for src in map(Path, sources):
        try:
            if src.is_dir() or src.suffix.lower() == ".zip":
                m = mods.parse_manifest(mods.read_package(src))
                texts.extend(o["text"] for o in m["overrides"] if isinstance(o.get("text"), str))
                own.extend(o for o in m["overrides"] if o["type"] in ("glyph", "glyph-release"))
            else:
                raw = src.read_text(encoding="utf-8-sig")
                strings(json.loads(raw)) if src.suffix.lower() == ".json" else texts.append(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise mods.Refusal("BAD_FILE", f"{src}: not a readable UTF-8 text file ({type(e).__name__})")
    return texts, own


def fewest(ordered: list, fits) -> list:
    """The shortest beginning of `ordered` for which fits() is true, None when not even all of it is enough."""
    if fits([]):
        return []
    if not fits(ordered):
        return None
    low, high = 0, len(ordered)          # low does not fit, high does
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (low, mid) if fits(ordered[:mid]) else (mid, high)
    return ordered[:high]


def letters(paths, sources: list, write=None) -> dict:
    texts, own = texts_of(paths, sources)
    text = composed("\n".join(texts))
    count = {}
    for c in text:
        if not c.isspace() or c in TYPED:
            count[c] = count.get(c, 0) + 1
    have = {o["char"]: o for o in own if o["type"] == "glyph"}
    released = {c for o in own if o["type"] == "glyph-release" for c in o["chars"]}
    out = {"letters_used": len(count), "in_the_font": "", "in_the_mod": "", "ready": "", "draw_yourself": "", "type_instead": {}, "impossible": {}}
    font, glyphs = Font(paths), []
    for c in sorted(count, key=lambda c: (-count[c], c)):
        if c in TYPED and c not in have:
            out["type_instead"][c] = TYPED[c]
        elif c in have:
            out["in_the_mod"] += c
        elif c in "\\":
            continue                       # begins the game's own commands in a text
        elif not mods.glyph_problem(c):
            try:
                glyphs.append(ready_glyph(font, c))
                out["ready"] += c
            except mods.Refusal:
                w, h = DRAWN[not c.isupper()]
                glyphs.append({"char": c, "width": w, "height": h, "layers": []})
                out["draw_yourself"] += c
        elif c.encode("cp1252", "replace")[0] in mods.FONT_CODES and c not in released and c in c.encode("cp1252", "replace").decode("cp1252"):
            out["in_the_font"] += c
        else:
            out["impossible"][c] = "the mod itself gives this letter up" if c in released else mods.glyph_problem(c)
    glyphs += have.values()
    fix = (paths["game"] / "GAMEDATAbin" / "fix.lvl").read_bytes()

    def fits(give_up):
        gone = frozenset(ord(c) for c in released | set(give_up))
        try:
            mods.glyph_codes([g["char"] for g in glyphs], gone)
            f = mods.read_font(fix, gone)
            need = [(g["char"], g["width"], g["height"]) for g in glyphs if not (
                g["layers"] and mods.compose_glyph(dict(g, layers=[ly for ly in g["layers"] if "image" not in ly]), f, font.img, {}, font.w, gone)[1])]
            mods.place_glyphs(f, font.img, font.w, need)
            return True
        except mods.Refusal:
            return False
    # The largest unused letters first: they free the most room for the fewest letters.
    spare = sorted((chr(c) for c in mods.RELEASABLE if chr(c) not in count and chr(c) not in released),
                   key=lambda c: (-font.records[ord(c)][2] * font.records[ord(c)][3], c))
    give = fewest(spare, fits) if glyphs else []
    out["fits"] = give is not None
    out["give_up"] = "".join(give or [])
    out["estimated"] = bool(out["draw_yourself"])
    if glyphs:
        out["min_port_version"] = PORT_MIN if not (give or released) and all(g["char"] in mods.GLYPH_CODES for g in glyphs) else GLYPH_PORT_MIN
    if write and out["ready"] and give is not None:
        out["written"] = make_glyphs(paths, out["ready"], write, out["give_up"])["out"]
    return out


def letters_text(r: dict) -> str:
    lines = [f"{r['letters_used']} different characters; {len(r['in_the_font'])} are in the game's font"]
    if r["in_the_mod"]:
        lines.append(f"  the mod already adds: {r['in_the_mod']}")
    if r["ready"]:
        lines.append(f"  \"glyphs\" can make: {r['ready']}")
    if r["draw_yourself"]:
        lines.append(f"  you have to draw: {r['draw_yourself']}   (their room is estimated)")
    same = "".join(c for c, new in r["type_instead"].items() if new.isalpha() and len(new) == 1)
    if same:
        lines.append(f"  type the Latin letters that look the same: {same}  ->  {''.join(r['type_instead'][c] for c in same)}")
    lines += [f"  type {new} instead of {c!a} ({c})" for c, new in r["type_instead"].items() if c not in same]
    lines += [f"  impossible: {c!a} {why}" for c, why in r["impossible"].items()]
    if not r["fits"]:
        lines.append("  NO ROOM, even when every letter that could go is given up: use fewer or smaller letters")
    elif r["give_up"]:
        lines.append(f"  they fit when you give up these letters: --release \"{r['give_up']}\"   (the mod then needs Game language = English)")
    elif r["ready"] or r["draw_yourself"] or r["in_the_mod"]:
        lines.append("  they fit beside the game's own letters")
    if r.get("min_port_version"):
        lines.append(f"  needs port version {r['min_port_version']} or newer")
    if r.get("written"):
        lines.append(f"  written: {r['written']}")
    return "\n".join(lines)


# The first port version that understands each kind of change; older ones refuse the whole package.
HIRES_PORT = "1.7.0"
LARGE_PICTURES_MB = 512   # a quarter of a 2 GB graphics card: more than this in one level is worth a note (D-478, D-482)
VOICE_STRETCH = 1.3       # a line this much longer than the game's may run past its scene


def needed_port(m: dict) -> tuple:
    """(version, why) the package's own changes need, from their types alone."""
    out = [(PORT_MIN, "")]
    for o in m["overrides"]:
        t = o["type"]
        if t in ("voice", "movie", "sound"):
            out.append((mods.MEDIA_PORT, "voices and movies"))
        elif t == "glyph-release" or t == "glyph" and o["char"] not in mods.GLYPH_CODES:
            out.append((GLYPH_PORT_MIN, "letters beyond the first nine"))
        elif t == "texture" and "hires" in o:
            out.append((HIRES_PORT, "larger pictures"))
    return max(out, key=lambda x: mods.version_key(x[0]))


def picture_bytes(h: dict) -> int:
    """Memory of one larger picture with its smaller copies, as EstimateHostBytes in tools/g6p202_texture_replace.h."""
    if h["kind"] != "png":
        return h["bytes"]
    w, hh = h["w"] << h["scale_log2"], h["h"] << h["scale_log2"]
    base = w * hh * 4 if not h["compress"] or w % 4 or hh % 4 else w * hh // 2 if h["fmt"] == "DXT1" else w * hh
    return base + base // 3


def picture_report(hires: list) -> dict:
    """The larger pictures of one package: how many, and the memory of the level that needs the most of them."""
    per = {}
    for h in hires:
        n = Path(h["btf"]).stem
        per[n] = per.get(n, 0) + picture_bytes(h)
    shared = sum(v for k, v in per.items() if k.lower() == "fix")
    levels = {k: v + shared for k, v in per.items() if k.lower() != "fix"}
    worst = max(levels or {"fix": shared}, key=(levels or {"fix": shared}).get)
    return {"pictures": len({(h["rel"]) for h in hires}), "places": len(hires), "worst_level": worst,
            "worst_level_mb": round((levels or {"fix": shared})[worst] / (1 << 20), 1)}


SILENT, CLIPPED, LEVEL_APART = 330, 8, 8.0   # a sample below 1 % is silence; equal samples at the top; dB from the author's usual level


def voice_report(game: Path, m: dict) -> tuple:
    """({lines, seconds, longest level MiB}, notes): each recording's length against the game's own line."""
    media, notes, load, total = mods.media, [], {}, 0.0
    index = media.voice_index(game)
    for v in m["_voices"]:
        recs, secs = media.find_line(index, v["line"], v["language"]), v["wav"]["frames"] / v["wav"]["rate"]
        w = media.wave_record(recs[0][2])
        old = w["length"] / w["rate"]
        total += secs
        if secs > old * VOICE_STRETCH and secs - old > 0.5:
            notes.append(f"{mods.sound_label(v['line'], v['language'])}: {secs:.1f} s, the game's is {old:.1f} s: listen to it in its scene")
        for bank in {r[0].stem for r in recs}:
            copies = 1 if v["language"] else w["channels"] / v["wav"]["channels"]   # an effect takes the original's channels
            load[bank, v["language"]] = load.get((bank, v["language"]), 0) + round(len(v["wav"]["pcm"]) * copies)
    worst = max(load, key=load.get)
    return {"lines": len(m["_voices"]), "seconds": round(total, 1), "fullest_level": worst[0],
            "fullest_level_mib": round(load[worst] / (1 << 20), 1), "level_limit_mib": media.LEVEL_BUDGET >> 20}, notes


def sound_report(wav: dict) -> dict:
    """{peak, level: dB below the loudest possible, lead, tail: seconds of silence, clipped}: of one recording, level over its louder half."""
    a = array.array("h", wav["pcm"])
    if sys.byteorder == "little":
        a.byteswap()
    second = wav["rate"] * wav["channels"]
    size, high, low = max(1, second // 50), max(a), min(a)
    blocks = [a[i:i + size] for i in range(0, len(a), size)]
    loud = [max(max(x), -min(x)) > SILENT for x in blocks]
    if True not in loud:
        return {"silent": True}
    mean = sorted(sum(map(abs, x)) / len(x) for x in blocks)[len(blocks) // 2:]
    return {"silent": False, "peak": max(high, -low), "level": round(20 * math.log10(max(1.0, sum(mean) / len(mean)) / 32768), 1),
            "lead": round(loud.index(True) * size / second, 2), "tail": round(loud[::-1].index(True) * size / second, 2),
            "clipped": sum(a.count(v) for v in {high, low} if abs(v) >= 30000) > CLIPPED}


def file_stem(name: str) -> str:
    """The file name for a sound: five pieces of music have an apostrophe, which a file of a mod may not have."""
    return name.replace("'", "_")


def voices(paths, folder: Path, language: str, write=None) -> dict:
    media, game = mods.media, paths["game"]
    if not folder.is_dir():
        raise mods.Refusal("NOT_FOUND", f"{folder} is not a folder")
    if language not in media.LANGUAGES and language != media.ANY:   # ANY: effects and music, which have no language
        raise mods.Refusal("USAGE", f"--language is one of {', '.join(media.LANGUAGES)}")
    index = media.voice_index(game)
    lines = {file_stem(n).lower(): n for n, code in index if code == language}
    if not lines:
        raise mods.Refusal("NO_GAME_DATA", f"no voice lines of the language {language} in {game}")
    files = sorted((f for f in folder.rglob("*") if f.is_file() and f.suffix.lower() == ".wav"), key=lambda f: f.relative_to(folder).as_posix().lower())
    good, refused, unknown, notes = {}, [], [], []
    for f in files:
        rel, line = f.relative_to(folder).as_posix(), lines.get(file_stem(f.stem).lower())
        if not line:
            unknown.append(rel)
            continue
        if line in good:
            refused.append(f"{rel}: {good[line]['file']} is the same line")
            continue
        try:
            media.find_line(index, line, language)
            wav = media.read_wav(f.read_bytes()) if language else media.read_wav(f.read_bytes(), (1, 2), media.MAX_SOUND_SECONDS)
        except media.MediaError as x:
            refused.append(f"{rel}: {x.detail}")
            continue
        kept = {**wav, "pcm": range(len(wav["pcm"]))}   # voice_report needs the length only; the sound itself may go
        got = {"line": line, "language": language, "wav": kept, "file": rel, **sound_report(wav)}
        if got["silent"]:
            refused.append(f"{rel}: no sound in it")
            continue
        good[line] = got
    levels = sorted(v["level"] for v in good.values())
    usual = levels[len(levels) // 2] if len(levels) >= 5 and language else None   # effects differ on purpose
    for v in good.values():
        if v["clipped"]:
            notes.append(f"{v['file']}: the loudest parts are cut off (too loud when it was recorded or saved)")
        if usual is not None and abs(v["level"] - usual) > LEVEL_APART:
            notes.append(f"{v['file']}: {abs(v['level'] - usual):.0f} dB {'louder' if v['level'] > usual else 'quieter'} than your usual recording")
        for key, most, where in (("lead", 0.5, "begins"), ("tail", 1.0, "ends")):
            if v[key] > most:
                notes.append(f"{v['file']}: {where} with {v[key]:.1f} s of silence")
    memory, missing = None, {}
    if good:
        memory, long = voice_report(game, {"_voices": list(good.values())})
        notes += long
        over = memory["fullest_level_mib"] > memory["level_limit_mib"]
        if over:
            notes.append(f"{memory['fullest_level']}: {memory['fullest_level_mib']} MiB of recordings; a level can hold {memory['level_limit_mib']}")
    for (name, code), recs in index.items():
        if code == language and name not in good:
            for bank in {x[0].stem for x in recs}:
                missing.setdefault(bank, []).append(name)
    if write:
        at = write.resolve().parent
        inside = folder.resolve().is_relative_to(at)
        base = folder.resolve().relative_to(at).as_posix() if inside else folder.name
        rows = [{**({"type": "voice", "line": v["line"], "language": language} if language else {"type": "sound", "name": v["line"]}), "sound": (f"{base}/" if base != "." else "") + v["file"]} for v in good.values()]
        write.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"verdict": "OK", "language": language, "files": len(files), "good": len(good), "lines": len(lines), "unknown": unknown, "refused": refused, "notes": notes,
            "memory": memory, "missing": {k: sorted(missing[k]) for k in sorted(missing)}, "written": str(write) if write else None}


def voices_text(r: dict) -> str:
    out = [f"{r['good']} of the game's {r['lines']} " + (f"lines ({r['language']})" if r["language"] else "sounds") + f" have a recording that works; {r['files']} WAV files read"]
    if r["memory"]:
        out.append(f"{r['memory']['seconds'] / 60:.1f} minutes; the fullest level, {r['memory']['fullest_level']}, holds {r['memory']['fullest_level_mib']} of {r['memory']['level_limit_mib']} MiB")
    for title, rows in (("Not usable:", r["refused"]), (f"No {'line' if r['language'] else 'sound'} of the game has this name (r3hd_media.py {'voices' if r['language'] else 'sounds'} lists them):", r["unknown"]), ("Listen to these:", r["notes"])):
        if rows:
            out += [title] + [f"  {x}" for x in rows]
    if r["missing"] and r["language"]:
        out.append("Still missing, by level (--json names all):")
        out += [f"  {k}: {len(v)} ({', '.join(v[:3])}{', ...' if len(v) > 3 else ''})" for k, v in r["missing"].items()]
    if r["written"]:
        out.append(f"Overrides for mod.json: {r['written']}")
    return "\n".join(out)


def tracks(game: Path) -> dict:
    """{track: [(piece, seconds, channels, banks)]} of the game's music. A track is the pieces with one name and running numbers, in their order."""
    out = {}
    for (name, code), recs in mods.media.voice_index(game).items():
        if code == mods.media.ANY and name.startswith("M"):
            w, m = mods.media.wave_record(recs[0][2]), re.fullmatch(r"(.*?)[_-]*(\d*)", name)
            out.setdefault(m[1], []).append((int(m[2] or 0), name, w["length"] / w["rate"], w["channels"], sorted({r[0].stem for r in recs})))
    return {k: [x[1:] for x in sorted(v)] for k, v in sorted(out.items())}


def music(paths, name: str, track=None, write=None) -> dict:
    media, every = mods.media, tracks(paths["game"])
    if track is None:
        rows = [{"track": k, "pieces": len(v), "seconds": round(sum(p[1] for p in v), 1), "levels": sorted({b for p in v for b in p[3]})}
                for k, v in every.items() if name.lower() in k.lower() or any(name.lower() == b.lower() for p in v for b in p[3])]
        return {"verdict": "OK", "tracks": rows}
    keys = []   # several names, with commas: the tracks one after the other, as one long piece
    for one in name.split(","):
        key = next((k for k in every if k.lower() == one.strip().lower().rstrip("_-")), None)
        if key is None or key in keys:
            raise mods.Refusal("NOT_FOUND", f"{one} is named twice" if key else f"no track of the game is named {one} (music without a WAV lists them)")
        keys.append(key)
    if write is None or write.exists():
        raise mods.Refusal("EXISTS" if write else "USAGE", f"--write names a new folder for the pieces{f'; {write} exists' if write else ''}")
    try:
        wav = media.read_wav(track.read_bytes(), (1, 2), 3600.0)
    except media.MediaError as x:
        raise mods.Refusal(x.code, f"{track.name}: {x.detail}")
    size, whole, at, rows, load = 2 * wav["channels"], wav["frames"], 0.0, [], {}
    write.mkdir(parents=True)
    for piece, seconds, _, banks in (p for k in keys for p in every[k]):
        first, last = round(at * wav["rate"]), round((at + seconds) * wav["rate"])
        data, i = bytearray(), first
        while i < last:   # the track begins again where it ends
            n = min(last - i, whole - i % whole)
            data += wav["pcm"][i % whole * size:(i % whole + n) * size]
            i += n
        data[0::2], data[1::2] = data[1::2], data[0::2]   # a WAV holds the low byte first
        head = b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, wav["channels"], wav["rate"], wav["rate"] * size, size, 16) + b"data"
        (write / f"{file_stem(piece)}.wav").write_bytes(b"RIFF" + struct.pack("<I", len(head) + 4 + len(data)) + head + struct.pack("<I", len(data)) + data)
        rows.append({"type": "sound", "name": piece, "sound": f"{write.name}/{file_stem(piece)}.wav"})
        for b in banks:
            load[b] = load.get(b, 0) + len(data)
        at += seconds
    listing = write.with_name(write.name + ".json")
    listing.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    return {"verdict": "OK", "track": ", ".join(keys), "pieces": len(rows), "seconds": round(at, 1), "yours": round(whole / wav["rate"], 1),
            "fullest_level_mib": round(max(load.values()) / (1 << 20), 1), "level_limit_mib": media.LEVEL_BUDGET >> 20,
            "folder": str(write), "written": str(listing)}


def music_text(r: dict) -> str:
    if "tracks" in r:
        return "\n".join([f"{t['track']}: {t['pieces']} piece{'s' if t['pieces'] > 1 else ''}, {t['seconds']} s; levels {', '.join(t['levels'][:6])}"
                          + (f" and {len(t['levels']) - 6} more" if len(t["levels"]) > 6 else "") for t in r["tracks"]] + [f"{len(r['tracks'])} tracks"])
    out = [f"{r['track']}: {r['pieces']} pieces, {r['seconds']} s together; your track has {r['yours']} s"]
    if r["yours"] < r["seconds"] - 0.5:
        out.append("It is shorter, so it starts again from the beginning.")
    elif r["yours"] > r["seconds"] + 0.5:
        out.append(f"Its last {r['yours'] - r['seconds']:.1f} s have no place.")
    if r["fullest_level_mib"] > r["level_limit_mib"]:
        out.append(f"TOO LARGE: {r['fullest_level_mib']} MiB in one level, which can hold {r['level_limit_mib']}. Save your track with 22050 Hz, as the game does.")
    out += ["The game may repeat pieces or play them in another order; your track then jumps with it. Listen to it in the level.",
            f"The pieces: {r['folder']}", f"Overrides for mod.json: {r['written']}"]
    return "\n".join(out)


# The game's texts (RE_NOTES "M34"): the pointer at LANG_PTR of fix.lvl leads to five language entries (u32 pointer to the table,
# u16 capacity, u16 handles), in this order; table entries are string pointers (offset - REF_BIAS), 0 for none.
LANG_PTR = 0x58
LANGS = ("fr", "en", "es", "it", "de")
CAPACITY, HANDLES = 0x4ED, 0x4A4   # the two u16 of an entry; the second is the number of handles in use
CODE_RE = re.compile(r"\\(?:f\d+:|c\d+:\d+:\d+:|z\d+:|hm?\d+:|j[clr]|l)")


def text_tables(fix: bytes) -> dict:
    """{language: (table offset, entries)}; refuses a layout other than the shipped one."""
    def bad(why):
        return mods.Refusal("TARGET_CHANGED", why)
    if len(fix) < LANG_PTR + 4:
        raise bad("fix.lvl is too short")
    arr = struct.unpack_from(">I", fix, LANG_PTR)[0] + mods.REF_BIAS
    out = {}
    for i, lang in enumerate(LANGS):
        if arr + 8 * i + 8 > len(fix):
            raise bad("the language list is outside fix.lvl")
        ptr, cap, n = struct.unpack_from(">IHH", fix, arr + 8 * i)
        if (cap, n) != (CAPACITY, HANDLES) or ptr + mods.REF_BIAS + 4 * n > len(fix):
            raise bad(f"language {lang}: {n} entries at {ptr + mods.REF_BIAS:#x}; not the supported text tables")
        out[lang] = (ptr + mods.REF_BIAS, n)
    return out


def text_width(enc: bytes, recs) -> list:
    """Drawn width of each line (sum of glyph widths; in-band codes skipped)."""
    s = enc.decode("latin1")
    s = CODE_RE.sub(lambda mo: "\n" if mo.group() == "\\l" else "", s)
    return [sum(recs[ord(c)][3] for c in line if recs[ord(c)][7]) for line in s.split("\n")]


def codes_of(b: bytes) -> list:
    """The in-band codes a string must keep (line breaks may change)."""
    return sorted(c for c in CODE_RE.findall(b.decode("latin1")) if c != "\\l")


def text_report(fix: bytes, m: dict, glyphs: dict) -> tuple:
    """How many of the game's texts a mod replaces; the replacements that lose a button or colour, and those wider than the same
    text in each of the game's five languages (one of those a third wider than the English is normal, so that is no measure)."""
    font, new = mods.read_font(fix), {o["offset"]: o["text"] for o in m["overrides"] if o["type"] == "text"}
    report, same = {}, {}
    for lang, (base, n) in text_tables(fix).items():
        places = {h: v + mods.REF_BIAS for h, v in enumerate(struct.unpack_from(f">{n}I", fix, base)) if v and fix[v + mods.REF_BIAS]}
        done = sum(p in new for p in places.values())
        if done:
            report[lang] = {"changed": done, "of": len(places)}
        for h, p in places.items():
            same.setdefault(h, set()).add(p)
    if report:      # a few texts are shared by all languages: they do not make a mod a translation of each
        most = max(v["changed"] for v in report.values())
        report = {k: v for k, v in report.items() if v["changed"] * 20 >= most}
    if not font:
        return report, []

    def original(at):
        try:
            slot = mods.text_slot(fix, at)
        except mods.Refusal:
            return b""
        return slot[:slot.index(b"\0")]
    recs, lost, wide = list(font["ray"]), [], []
    for o in m["overrides"]:
        if o["type"] == "glyph" and o["char"] in glyphs:
            recs[glyphs[o["char"]]] = (0, 0, o["height"], o["width"], 1, o["descent"], 0, 1)
    others = {}
    for group in same.values():
        for p in group & new.keys():
            others.setdefault(p, set()).update(group)
    for at, text in new.items():
        old, enc = original(at), mods.encode_text(text, glyphs, font["defined"])
        gone = sorted(set(c for c in codes_of(old) if codes_of(enc).count(c) < codes_of(old).count(c)))
        if gone:
            lost.append(f"{text[:40]!r}: the original also holds {' '.join(gone)} (a button, colour, size or alignment)")
        have, room = max(text_width(enc, recs)), max(max(text_width(original(p), font["ray"])) for p in others.get(at, {at}) | {at})
        if have > room:
            wide.append((have - room, f"{text[:40]!r}: {have} pixels wide, at most {room} in the game's own languages"))
    wide.sort(reverse=True)
    notes = lost[:5] + ([f"{len(lost) - 5} more texts lose such a code"] if len(lost) > 5 else [])
    if wide:
        notes.append(f"{len(wide)} texts have a line wider than this text in each of the game's languages; look at them in the game. The widest:")
        notes += [w for _n, w in wide[:5]]
    return report, notes


SRT_TIME = re.compile(r"^\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})(?:\s.*)?$")
LINE_CODE = "\\l"          # the game's code for a line break
READING_SPEED = 24        # characters a second: faster than every English subtitle of the game (at most 23.2, half below 13)


# Seen in the running game (E-774): it never breaks a row by itself. Measured in the font's own units, 1.46 of them a pixel at 1280.
SUB_BAND, SUB_SCREEN = 1250, 1860      # the dark band behind a movie subtitle; the whole screen


def row_width(text: str, recs, glyphs=None) -> int:
    """Drawn width of one row of a subtitle. A letter the font lacks counts as wide as an n: its mod is not known here."""
    glyphs = glyphs or {}
    codes = [glyphs.get(c, ord(c)) for c in CODE_RE.sub("", text)]
    return sum(recs[c if c < 256 and recs[c][7] else ord("n")][3] for c in codes)


def wide_rows(rows: list, recs, glyphs=None) -> list:
    """Notes on movie subtitles that leave the dark band or the screen: [(name, text)] -> [text]."""
    out = []
    for name, text in rows:
        parts = text.split(LINE_CODE)
        width, part = max((row_width(p, recs, glyphs), p) for p in parts)
        if width <= SUB_BAND:
            continue
        words = part.split(" ")
        cuts = [(max(row_width(" ".join(half), recs, glyphs) for half in (words[:i], words[i:])), i) for i in range(1, len(words))]
        best = min(cuts, default=(width, 0))
        hint = f'; a line break after "{" ".join(words[max(0, best[1] - 2):best[1]])}" makes it fit' if len(parts) == 1 and best[0] <= SUB_BAND else ""
        out.append(f"{name}: a row is {'cut off at both sides of the screen' if width > SUB_SCREEN else 'wider than the dark band behind it'} "
                   f"({width * 100 // SUB_BAND} % of the band){hint}")
    return out[:5] + ([f"{len(out) - 5} more subtitles are too wide"] if len(out) > 5 else [])


def subtitle_report(sub: dict, overrides: list, recs=None, glyphs=None) -> tuple:
    """How many of the game's movie subtitles a mod replaces, those that are gone before one can read them, and too wide ones."""
    done, quick = {}, []
    for o in overrides:
        i = sub["ids"].get(o.get("id")) if o["type"] == "subtitle" else None
        if i is not None:
            language, _movie, start, end = sub["cues"][i][:4]
            start, end = o.get("start_ms", start), o.get("end_ms", end)
            done[language] = done.get(language, 0) + 1
            speed = len(o["text"]) * 1000 / (end - start)
            if speed > READING_SPEED:
                quick.append((speed, o["id"], (end - start) / 1000, len(o["text"]), int((end - start) * READING_SPEED / 1000)))
    total = {}
    for c in sub["cues"]:
        total[c[0]] = total.get(c[0], 0) + 1
    notes = [f"{sid}: {n} characters in {t:.1f} s, faster than any line of the game; up to {best} are readable"
             for _speed, sid, t, n, best in sorted(quick, reverse=True)[:5]]
    if len(quick) > 5:
        notes.append(f"{len(quick) - 5} more subtitles are too fast to read")
    if recs:
        notes += wide_rows([(o.get("id") or f"{o['movie']} {o['start_ms'] / 1000:.1f} s", o["text"]) for o in overrides
                            if o["type"] in ("subtitle", "subtitle-line")], recs, glyphs)
    return {lang: {"changed": n, "of": total[lang]} for lang, n in sorted(done.items())}, notes


def read_srt(data: bytes) -> list:
    """[(start ms, end ms, text)] of a SubRip file, in time order; a line break becomes the game's code for one."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise mods.Refusal("BAD_SRT", "the file is not UTF-8: save it with that encoding")
    rows, block = [], []
    for n, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n") + [""], 1):
        if line.strip():
            block.append((n, line.strip()))
            continue
        if not block:
            continue
        at = 0 if "-->" in block[0][1] else 1
        m = SRT_TIME.match(block[at][1]) if at < len(block) else None
        if not m:
            raise mods.Refusal("BAD_SRT", f"line {block[0][0]}: a number, a line like 00:00:27,173 --> 00:00:31,969 and the text are expected")
        t = [int(x) for x in m.groups()]
        start, end = (((t[i] * 60 + t[i + 1]) * 60 + t[i + 2]) * 1000 + int(m[i + 4].ljust(3, "0")) for i in (0, 4))
        words = r"\l".join(re.sub(r"</?[a-zA-Z][^>]*>|\{\\[^}]*\}", "", x).strip() for _, x in block[at + 1:]).strip()
        if start >= end:
            raise mods.Refusal("BAD_SRT", f"line {block[at][0]}: it ends before it begins")
        if words:
            rows.append((start, end, words))
        block = []
    if not rows:
        raise mods.Refusal("BAD_SRT", "no subtitles in the file")
    return sorted(rows)


def srt_text(rows: list) -> str:
    def clock(ms):
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    return "\n".join(f"{i}\n{clock(a)} --> {clock(b)}\n{t.replace(LINE_CODE, chr(10))}\n" for i, (a, b, t) in enumerate(rows, 1))


def movie_lines(sub: dict, movie: str, language: str) -> list:
    """[(id, index)] of the game's lines for a movie in one language, in the table's order, which is time order."""
    want = f"vs.{language}.{mods.sub_movie(movie)}."
    return [(sid, i) for sid, i in sub["ids"].items() if sid.startswith(want)]


def subtitle_overrides(sub: dict, movie: str, language: str, rows: list) -> list:
    """The changes that make a movie show exactly `rows`: the game's lines in order, then new ones, or the spare ones removed."""
    out, have = [], movie_lines(sub, movie, language)
    for (sid, i), row in zip(have, rows):
        o = {"type": "subtitle", "id": sid, "source_sha256": mods.sub_hash(sub, i), "text": row[2]}
        if row[:2] != tuple(sub["cues"][i][2:4]):
            o.update(start_ms=row[0], end_ms=row[1])
        out.append(o)
    out += [{"type": "subtitle-line", "movie": movie, "language": language, "start_ms": a, "end_ms": b, "text": t} for a, b, t in rows[len(have):]]
    return out + [{"type": "subtitle-remove", "id": sid, "source_sha256": mods.sub_hash(sub, i)} for sid, i in have[len(rows):]]


def subtitles(paths, movie: str, source, language: str, write=None) -> dict:
    """Without a file: the game's lines of a movie as SubRip. With one: the overrides that show it, checked for reading time and length."""
    names = {n.lower(): n for n in mods.media.MOVIES if n not in mods.SUB_NO_LINES}
    if movie.lower().removesuffix(".bik") not in names:
        raise mods.Refusal("USAGE", f"the movie is one of {', '.join(names.values())}")
    movie = names[movie.lower().removesuffix(".bik")]
    if language not in mods.SUB_LANGS.values():
        raise mods.Refusal("USAGE", f"--language is one of {', '.join(mods.SUB_LANGS.values())}")
    f = paths["game"] / mods.SUB_FILE
    if not f.is_file():
        raise mods.Refusal("NO_GAME_DATA", f"{mods.SUB_FILE} is missing")
    sub = mods.parse_vs_sub(f.read_bytes())
    seconds = mods.media.original_movie(paths["game"], movie)[1]["seconds"]
    have, notes = movie_lines(sub, movie, language), []
    if source is None:
        rows = [(*sub["cues"][i][2:4], sub["strings"][i].decode("cp1252", "replace")) for _, i in have]
        out, kinds = srt_text(rows), {}
    else:
        rows = read_srt(source.read_bytes())
        made = subtitle_overrides(sub, movie, language, rows)
        kinds = {k: sum(o["type"] == k for o in made) for k in mods.SUB_TYPES}
        out = json.dumps(made, indent=1, ensure_ascii=False) + "\n"
        for (_, end, _), (start, _, _) in zip(rows, rows[1:]):
            if start < end:
                raise mods.Refusal("SUBTITLE_OVERLAP", f"the line at {start / 1000:.3f} s begins before the one before it ends ({end / 1000:.3f} s); "
                                   "the game shows one line at a time")
        for start, end, text in rows:
            shown = len(text.replace(LINE_CODE, " "))
            if shown * 1000 / (end - start) > READING_SPEED:
                notes.append(f"{start / 1000:.1f} s: {shown} characters in {(end - start) / 1000:.1f} s, faster than any line of the game")
            if text.count(LINE_CODE) > 1:
                notes.append(f"{start / 1000:.1f} s: {text.count(LINE_CODE) + 1} rows; the game's own subtitles have one or two")
        font = mods.read_font((paths["game"] / "GAMEDATAbin/fix.lvl").read_bytes())
        if font:
            notes += wide_rows([(f"{a / 1000:.1f} s", t) for a, _, t in rows], font["ray"])
        late = [a for a, _, _ in rows if a >= seconds * 1000]
        if late:
            notes.append(f"{len(late)} lines begin after the end of the game's movie ({seconds:.1f} s): right only for a longer movie of your own")
    if write:
        write.write_bytes(out.encode("utf-8"))
    return {"verdict": "OK", "movie": movie, "language": language, "seconds": round(seconds, 1), "game_lines": len(have), "lines": len(rows),
            "changes": kinds, "notes": notes, "written": str(write) if write else None, "text": None if write else out}


def subtitles_text(r: dict) -> str:
    c = r["changes"]
    out = [f"{r['movie']} ({r['language']}): the game has {r['game_lines']} lines in {r['seconds']} s"]
    if c:
        out.append(f"your file has {r['lines']}: {c['subtitle']} take the place of the game's, {c['subtitle-line']} are new, "
                   f"{c['subtitle-remove']} of the game's are removed")
    out += [f"  note: {n}" for n in r["notes"]]
    out.append(f"{'Overrides for mod.json' if c else 'SubRip file'}: {r['written']}" if r["written"] else r["text"])
    return "\n".join(out)


def overlaps(rows: list) -> list:
    """[(mod, other, how many, example)] of the changes of a mod that an earlier one in the list makes too. rows =
    [(id, [(file, first, end, what)])] in the order of the list; the earlier mod wins."""
    import bisect
    seen, out = {}, {}
    for mid, ranges in rows:
        mine = {}
        for path, a, b, what in ranges:
            for lo, hi, other in seen.get(path, ()) if len(seen.get(path, ())) < 64 else _near(seen[path], a, b, bisect):
                if lo < b and a < hi:
                    n, ex = out.get((mid, other), (0, what))
                    out[mid, other] = (n + 1, ex)
                    break
            mine.setdefault(path, []).append((a, b, mid))
        for path, r in mine.items():
            seen[path] = sorted(seen.get(path, []) + r)
    return [(k[0], k[1], n, ex) for k, (n, ex) in out.items()]


def _near(rows: list, a: int, b: int, bisect) -> list:
    """The rows that can touch a..b: ranges of one mod never overlap, so the ones that begin before b, from the last."""
    longest = max(hi - lo for lo, hi, _ in rows)
    return rows[bisect.bisect_left(rows, (a - longest,)):bisect.bisect_left(rows, (b,))]


def is_exit(model: str) -> bool:
    """Whether a model of the game is the object that opens the next level."""
    return model.split("^", 1)[0].replace("/", "\\").rsplit("\\", 1)[-1].removesuffix(".rul") == mods.LEVEL_EXIT


def subtitle_font(paths, m: dict) -> tuple:
    """(the font's glyph records with a mod's own letters, {letter: its byte}), or (None, None) when the font is not known."""
    font = mods.read_font((paths["game"] / "GAMEDATAbin/fix.lvl").read_bytes())
    if not font:
        return None, None
    codes, recs = mods.glyph_chars(m) | mods.required_glyphs(m, paths), list(font["ray"])
    for o in m["overrides"]:
        if o["type"] == "glyph" and o["char"] in codes:
            recs[codes[o["char"]]] = (0, 0, o["height"], o["width"], 1, o["descent"], 0, 1)
    return recs, codes


def inspect(paths, sources: list) -> dict:
    """What each package changes, what it needs, what may surprise its players, and where the packages meet. Reads
    only: nothing is installed. The order is the order of the mod list (the first wins)."""
    out, rows, films, manifests, opened = [], [], [], {}, []
    for src in sources:
        r = {"source": Path(src).name}
        out.append(r)
        try:
            files = mods.read_package(Path(src))
            m = mods.parse_manifest(files)
        except mods.Refusal as x:
            r["refused"] = f"{x.code}: {x.detail}"
            continue
        if m["id"] in manifests:
            r.update(id=m["id"], refused=f"EXISTS: {m['id']} is in the list twice")
            continue
        manifests[m["id"]] = m
        opened.append((r, m, files))
    for r, m, files in opened:
        counts = {}
        for o in m["overrides"]:
            k = "larger texture" if o["type"] == "texture" and "hires" in o else o["type"]
            counts[k] = counts.get(k, 0) + 1
        r.update(id=m["id"], name=m["name"], version=m["version"], changes=counts, notes=[])
        need, why = needed_port(m)
        r["needs_port"] = max(need, m["target"]["min_port_version"], key=mods.version_key)
        if mods.version_key(m["target"]["min_port_version"]) < mods.version_key(need) and why:
            r["notes"].append(f"min_port_version is {m['target']['min_port_version']}, but {why} need {need}: older "
                              "versions refuse the mod without this reason")
        for rid in m.get("requires", []):
            if rid not in manifests and not mods.installed_dir(paths, rid).is_dir():
                r["notes"].append(f"needs the mod {rid}, which is neither in this list nor installed")
        exits = sorted({o["level"] for o in m["overrides"] if o["type"] == "actor-position" and is_exit(o["model"])})
        if exits:
            r["notes"].append(f"moves the exit of {', '.join(exits)}: in four of five test levels a moved exit did not open the next level, so play to the end of the level before you share this")
        if mods.changes_game_logic(m):
            r["notes"].append("changes game logic: the game awards no new achievements while it is on")
        used = {o["image"] for o in m["overrides"] if "image" in o} | {o[k] for o in m["overrides"]
                for k in ("hires", "sound", "video") if k in o} | {ly["image"] for o in m["overrides"]
                for ly in o.get("layers", ()) if "image" in ly}
        idle = sorted(f for f in files if f.lower().endswith((".png", ".dds", ".wav", ".bik")) and f not in used)
        if idle:
            r["notes"].append(f"{len(idle)} files are named by no change: {', '.join(idle[:5])}" + (" ..." if len(idle) > 5 else ""))
        try:
            ranges = mods.compile_mod(m, files, paths, manifests)
            r["ranges"] = len(ranges)
            if m["_hires"]:
                r["larger_pictures"] = p = picture_report([dict(h, bytes=len(files[h["rel"]])) for h in m["_hires"]])
                if p["worst_level_mb"] > LARGE_PICTURES_MB:
                    r["notes"].append(f"{p['worst_level']} needs up to {p['worst_level_mb']:.0f} MB of larger pictures; a "
                                      "card with less than four times that shows some of them as the game's own")
            if m["_voices"]:
                r["voices"], notes = voice_report(paths["game"], m)
                r["notes"] += notes
            if any(o["type"] == "text" for o in m["overrides"]):
                r["texts"], notes = text_report((paths["game"] / "GAMEDATAbin/fix.lvl").read_bytes(), m,
                                                mods.glyph_chars(m) | mods.required_glyphs(m, paths))
                r["notes"] += notes
            if any(o["type"] in mods.SUB_TYPES for o in m["overrides"]):
                r["subtitles"], notes = subtitle_report(
                    mods.parse_vs_sub((paths["game"] / mods.SUB_FILE).read_bytes()), m["overrides"], *subtitle_font(paths, m))
                r["notes"] += notes
                if any("start_ms" in o or o["type"] == "subtitle-remove" for o in m["overrides"]):
                    r["notes"].append("its own times or number of movie subtitles: a version newer than 1.9.0 is needed")
            if counts.get("sound"):
                r["notes"].append("effects or music: a version newer than 1.9.0 is needed")
            r["notes"] += m["_notes"]
            own = mods.glyph_chars(m)
            if own:
                free = len(mods.GLYPH_POOL) + len(own.released) - sum(1 for c in own if mods.own_code(c) is None)
                r["letters"] = {"added": "".join(sorted(own)), "released": len(own.released), "codes_left": free}
        except (mods.Refusal, mods.media.MediaError) as x:
            r["refused"] = f"{x.code}: {x.detail}"
            continue
        rows.append((m["id"], [(str(p), a, a + len(d), w) for p, a, d, w in ranges if not (m["_subs"] and p.name == Path(mods.SUB_FILE).name)]
                     + [(f"larger picture {h['btf']}", h["o1"], h["o1"] + h["s1"], f"larger {h['entry']}") for h in m["_hires"]]
                     + [(f"movie {v['name']}", 0, 1, v["name"]) for v in m["_movies"]]
                     + [(f"voice {mods.sound_label(v['line'], v['language'])}", 0, 1, v["line"]) for v in m["_voices"]]))
        films.append((m["id"], [(f"subtitles {lang} {movie}", 0, 1, f"subtitles of {mods.film_name(movie)}, {lang}") for lang, movie in m["_subs"]]))
    meet = overlaps(rows)
    linked = {m["id"] for _, m, _ in opened if m.get("_linked")}
    return {"mods": out, "conflicts": [{"mod": a, "loses_to": b, "changes": n, "example": ex, "result":
                                        f"{a} is left out whole" if a in linked else f"{b}'s version of these is used"}
                                       for a, b, n, ex in meet]
            + [{"mod": a, "loses_to": b, "changes": n, "example": ex, "result": f"{b}'s version of these is used"} for a, b, n, ex in overlaps(films)]}


def inspect_text(r: dict) -> str:
    """The report as lines a person reads."""
    out = []
    for m in r["mods"]:
        out.append(f"{m.get('name', m['source'])} {m.get('version', '')}".strip())
        if "changes" in m:
            out.append("  changes: " + ", ".join(f"{n} x {k}" for k, n in sorted(m["changes"].items())))
            out.append(f"  needs version {m['needs_port']} of the port or newer")
        if "refused" in m:
            out.append(f"  CANNOT BE USED: {m['refused']}")
        if "larger_pictures" in m:
            p = m["larger_pictures"]
            out.append(f"  larger pictures: {p['pictures']}; up to {p['worst_level_mb']} MB in one level ({p['worst_level']})")
        if "voices" in m:
            v = m["voices"]
            out.append(f"  voices and sounds: {v['lines']}, {v['seconds']} s; at most {v['fullest_level_mib']} of "
                       f"{v['level_limit_mib']} MiB in one level ({v['fullest_level']})")
        if m.get("texts"):
            out.append("  the game's texts: " + ", ".join(f"{v['changed']} of {v['of']} ({k})" for k, v in m["texts"].items()))
        if "subtitles" in m:
            out.append("  movie subtitles: " + ", ".join(f"{v['changed']} of {v['of']} ({k})" for k, v in m["subtitles"].items()))
        if "letters" in m:
            g = m["letters"]
            out.append(f"  letters: {g['added']}; {g['released']} released; the game's text has codes for "
                       f"{g['codes_left']} more (the room in the font picture is the other limit)")
        out += [f"  note: {n}" for n in m.get("notes", [])]
    for c in r["conflicts"]:
        out.append(f"{c['mod']} and {c['loses_to']} change the same {c['changes']} (such as {c['example']}): {c['result']}")
    if sum("ranges" in m for m in r["mods"]) > 1 and not r["conflicts"]:
        out.append("These mods change nothing in common.")
    return "\n".join(out)


def selftest() -> int:
    checks = []

    def check(name, cond):
        checks.append(bool(cond))
        print(("ok   " if cond else "FAIL ") + name)
    try:
        mods.resolve_texture(Path("no such folder"), {"entry": "menu\\mnu_jard.dds"})
        code = ""
    except mods.Refusal as x:
        code = x.code
    check("without game files the refusal names them, not the texture", code == "NO_GAME_DATA" and code in mods.ADVICE)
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
    V = {"type": "voice"}
    check("inspect: the version a package needs follows its changes",
          [needed_port({"overrides": o})[0] for o in ([], [{"type": "texture", "image": "a"}], [{"type": "texture", "hires": "a"}],
           [{"type": "glyph", "char": "\u0131"}], [{"type": "glyph", "char": "\u0105"}], [{"type": "glyph-release"}, V])]
          == [PORT_MIN, PORT_MIN, "1.7.0", PORT_MIN, "1.8.0", "1.9.0"])
    pic = {"btf": "GAMEDATAbin/wood_10.btf", "w": 256, "h": 256, "scale_log2": 2, "kind": "png", "compress": True, "fmt": "DXT1", "rel": "a"}
    check("inspect: picture memory as the runtime counts it (DXT1, DXT5, uncompressed), the shared bundle in every level",
          [picture_bytes(dict(pic, **k)) for k in ({}, {"fmt": "DXT5"}, {"compress": False}, {"kind": "dds-bc", "bytes": 77})]
          == [699050, 1398101, 5592405, 77]
          and picture_report([pic, dict(pic, btf="GAMEDATAbin/fix.btf", rel="b")]) == {"pictures": 2, "places": 2,
                                                                                    "worst_level": "wood_10", "worst_level_mb": 1.3})
    sub = {"ids": {"vs.en.1.0": 0, "vs.en.1.1": 1, "vs.fr.1.0": 2}, "cues": [("en", 1, 0, 1000), ("en", 1, 1000, 3000), ("fr", 1, 0, 1000)]}
    lines = [{"type": "subtitle", "id": "vs.en.1.0", "text": "x" * 25}, {"type": "subtitle", "id": "vs.en.1.1", "text": "x" * 48}, {"type": "text"}]
    check("inspect: a subtitle that is gone before one can read it is named, one at the limit is not",
          subtitle_report(sub, lines) == ({"en": {"changed": 2, "of": 2}}, ["vs.en.1.0: 25 characters in 1.0 s, faster than any line of the "
                                                                          "game; up to 24 are readable"]))
    recs = [(0, 0, 0, 10, 0, 0, 0, 32 <= c < 127) for c in range(256)]
    words = " ".join(["abcdefghi"] * 13)                    # 129 letters of 10 units
    got = wide_rows([("fits", "x" * 125), ("two", "x" * 125 + LINE_CODE + "y" * 125), ("band", words), ("screen", "x" * 187), ("own", "\u011e" * 126)],
                    recs, {"\u011e": 65})
    check("subtitles: a row wider than the band or the screen is named, with the break that makes it fit; codes and rows are not counted together",
          [n.split(":")[0] for n in got] == ["band", "screen", "own"] and "band behind it" in got[0] and 'after "abcdefghi abcdefghi"' in got[0]
          and "cut off" in got[1] and "break" not in got[1] and row_width("\\f1:ab\u0416", recs) == 30)
    srt = "\ufeff1\r\n00:00:01,500 --> 00:00:03,000\r\n<i>Over</i> the hill!\r\nNow.\r\n\r\n\r\n00:01:00.5 --> 01:00:00,000 X1:10\r\n{\\an8}Ğ\r\n"
    got = read_srt(srt.encode("utf-8"))
    check("subtitles: a SubRip file is read: byte order mark, tags, a missing number, a point in the time, two rows",
          got == [(1500, 3000, "Over the hill!" + LINE_CODE + "Now."), (60500, 3600000, "\u011e")])
    check("subtitles: writing and reading back gives the same lines", read_srt(srt_text(got).encode("utf-8")) == got)

    def srt_refused(b):
        try:
            return bool(read_srt(b)) and False
        except mods.Refusal as e:
            return e.code == "BAD_SRT"
    check("subtitles: a file that is not UTF-8, not SubRip, empty or ends before it begins is refused",
          all(map(srt_refused, (b"1\n00:00:01,0 --> 00:00:02,0\n\xd0\n", b"[Events]\nDialogue: x", b"", b"1\n00:00:02,0 --> 00:00:01,0\nx"))))
    raw = lambda a, b: struct.pack("<B3x4I", 1, 42, a, b, 0)  # noqa: E731
    table = {"ids": {"vs.en.42.0": 0, "vs.en.42.1": 1, "vs.fr.42.0": 2, "vs.en.8.0": 3}, "strings": [b"a", b"b", b"c", b"d"],
             "cues": [("en", 42, 5, 9, 0, raw(5, 9)), ("en", 42, 10, 20, 1, raw(10, 20)), ("fr", 42, 5, 9, 2, b""), ("en", 8, 5, 9, 3, b"")]}
    more = subtitle_overrides(table, "menu10", "en", [(5, 9, "A"), (11, 20, "B"), (30, 40, "C")])
    less = subtitle_overrides(table, "menu10", "en", [(5, 9, "A")])
    check("subtitles: the game's lines are used first, times are written only where they differ, spare lines go, new ones are added",
          [(o["type"], o.get("id"), o.get("start_ms")) for o in more] == [("subtitle", "vs.en.42.0", None), ("subtitle", "vs.en.42.1", 11), ("subtitle-line", None, 30)]
          and [(o["type"], o["id"]) for o in less] == [("subtitle", "vs.en.42.0"), ("subtitle-remove", "vs.en.42.1")])
    tried = []
    check("letters: the fewest letters are given up, none when there is room, and a hopeless case is said",
          [fewest(list("abcdefgh"), lambda g, n=n: tried.append(g) or len(g) >= n) for n in (0, 1, 5, 8, 9)]
          == [[], ["a"], list("abcde"), list("abcdefgh"), None] and len(tried) < 25)
    check("inspect: a level exit is known by its model's name, a similar name is not",
          [is_exit(x) for x in ("a\\NIN_m_ChangeMap\\NIN_m_ChangeMap.rul^x:y", "NIN_m_ChangeMap", "a\\b\\NIN_m_ChangeMap2.rul^x:y")] == [True, True, False])
    many = [("f", 10 * i, 10 * i + 5, f"m{i}") for i in range(200)]
    check("inspect: two packages meet only where their ranges do, and the first in the list wins",
          overlaps([("a", [("f", 0, 4, "x")]), ("b", [("f", 4, 8, "y"), ("g", 0, 4, "z")])]) == []
          and overlaps([("a", [("f", 0, 4, "x")]), ("b", [("f", 3, 8, "y")])]) == [("b", "a", 1, "y")]
          and overlaps([("a", many), ("b", [("f", 1994, 2100, "q"), ("f", 5, 10, "gap")])]) == [("b", "a", 1, "q")])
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
    ap.add_argument("cmd", choices=["template", "pack", "glyphs", "letters", "voices", "sounds", "music", "subtitles", "inspect", "check", "selftest"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--home")
    ap.add_argument("--game-dir")
    ap.add_argument("--cache", help="the encoder cache (default: the installation's cache folder)")
    ap.add_argument("--id", default="example.test-pattern")
    ap.add_argument("--entry", default=DEFAULT_ENTRY)
    ap.add_argument("--bundles", default=",".join(DEFAULT_BUNDLES))
    ap.add_argument("--find")
    ap.add_argument("--release", default="", help="glyphs: letters of the game's font to give up for room")
    ap.add_argument("--write", type=Path, help="letters, voices, subtitles: save the result")
    ap.add_argument("--language", default="en", help="voices, subtitles: en, fr, es, it or de")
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
        elif a.cmd == "letters" and a.args:
            r = letters(paths, a.args, a.write)
            if not a.json:
                print(letters_text(r))
                print("R3HD_MODKIT LETTERS OK")
                return 0
        elif a.cmd == "voices" and len(a.args) == 1:
            r = voices(paths, Path(a.args[0]), a.language, a.write)
            if not a.json:
                print(voices_text(r))
                print("R3HD_MODKIT VOICES OK")
                return 0
        elif a.cmd == "sounds" and len(a.args) == 1:
            r = voices(paths, Path(a.args[0]), mods.media.ANY, a.write)
            if not a.json:
                print(voices_text(r))
                print("R3HD_MODKIT SOUNDS OK")
                return 0
        elif a.cmd == "music" and len(a.args) <= 2:
            r = music(paths, a.args[0] if a.args else "", Path(a.args[1]) if len(a.args) == 2 else None, a.write)
            if not a.json:
                print(music_text(r))
                print("R3HD_MODKIT MUSIC OK")
                return 0
        elif a.cmd == "subtitles" and len(a.args) in (1, 2):
            r = subtitles(paths, a.args[0], Path(a.args[1]) if len(a.args) == 2 else None, a.language, a.write)
            if not a.json:
                print(subtitles_text(r))
                print("R3HD_MODKIT SUBTITLES OK")
                return 0
        elif a.cmd == "inspect" and a.args:
            r = inspect(paths, a.args)
            if not a.json:
                print(inspect_text(r))
                print("R3HD_MODKIT INSPECT OK")
                return 0
        elif a.cmd == "check" and len(a.args) == 1:
            r = {"verdict": "OK", **mods.cmd_validate(paths, Path(a.args[0]))}
        else:
            raise mods.Refusal("USAGE", __doc__.splitlines()[2].strip())
        print(json.dumps(r, indent=1, ensure_ascii=not a.json))
        print(f"R3HD_MODKIT {a.cmd.upper()} OK")
        return 0
    except mods.Refusal as x:
        print(f"R3HD_MODKIT REFUSED {x.code}: {x.detail}")
        if x.code in mods.ADVICE:
            print(mods.ADVICE[x.code])
        return 2


if __name__ == "__main__":
    sys.exit(main())
