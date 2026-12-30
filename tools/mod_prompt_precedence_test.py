"""D-448: PlayStation prompts on modded font pages (G6-P54's end-to-end test, extended).

Drives the real `prepare`: a mods plan written by `r3hd_mods.write_plan_files`, the pages as that plan leaves them, the
comparison of the button art, painting, block encoding and the written prompt plan. The pages, the font records and the
prompt glyphs are synthetic (coloured shapes), so no game data, glyph source, GPU, controller or window is used. It
proves what the guest would read, never in-game visual correctness.
"""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import r3hd_button_prompts as prompts
import r3hd_mods as m

SIDE = 512
PAD = m.FONT["others"][0]          # FontPADRay, the copy the title draws
CELLS = {code: (8 + 60 * i, 300, 52, 52) for i, code in enumerate(list(prompts.BUTTONS)[:8])}
CELLS[0x54] = (8, 400, 36, 46)     # x, y, height, width
LETTER = (200, 40, 40, 24)         # a letter cell of the text font
LETTER_2 = (60, 356, 30, 24)       # another, one block below a button
NATIVE = {k: (w, h, d, bytes((20 + 20 * i, 60, 200, 255)) * (w * h))
          for i, (k, (w, h, d, _)) in enumerate(prompts.NATIVE_GLYPHS.items())}


def fill(img, width, rect, colour, inset=0):
    x, y, h, w = rect
    for row in range(y + inset, y + h - inset):
        at = (row * width + x + inset) * 4
        img[at:at + (w - 2 * inset) * 4] = bytes(colour) * (w - 2 * inset)


def region(img, width, rect):
    x, y, h, w = rect
    return b"".join(img[((y + j) * width + x) * 4:((y + j) * width + x + w) * 4] for j in range(h))


def encode(img, w, h, blobs, skip=True):
    """The page's blobs with this picture (as a mod's `texture` override; `skip`: blank blocks keep their bytes)."""
    lay = m.layout(w, h, "DXT5")[2]
    out = [bytearray(blobs[0]), bytearray(blobs[1])]
    cur, lw, lh = bytes(img), w, h
    for i, lv in enumerate(lay):
        if i:
            lw, lh, cur = m.downsample(lw, lh, cur) if i < 3 else (max(lw // 2, 1), max(lh // 2, 1), None)
        if cur is None:
            continue          # the small levels are not looked at here
        for by in range((lh + 3) // 4):
            for bx in range((lw + 3) // 4):
                if skip and not any(cur[((min(4 * by + r, lh - 1)) * lw + 4 * bx) * 4 + 3:
                                        ((min(4 * by + r, lh - 1)) * lw + min(4 * bx + 4, lw)) * 4:4] != b"\0\0\0\0"
                                    for r in range(4)):
                    continue
                at = lv[1] + (lv[4] + (lh + 3) // 4 - 1 - by) * lv[2] + (lv[3] + bx) * 16
                out[lv[0]][at:at + 16] = m.swap16(m.encode_block(cur, lw, lh, bx, by, "DXT5"))
    return bytes(out[0]), bytes(out[1])


def blank(w, h):
    lay = m.layout(w, h, "DXT5")[2]
    block = m.swap16(m.encode_block(b"\xff\xff\xff\0" * 16, 4, 4, 0, 0, "DXT5"))
    n0 = lay[0][2] * ((h + 3) // 4)
    n1 = max(lv[1] + lv[2] * (lv[4] + (lv[6] + 3) // 4) for lv in lay[1:])
    return block * (n0 // 16), block * (n1 // 16)


def build_pages():
    font = bytearray(b"\xff\xff\xff\0" * (SIDE * SIDE))
    for i, r in enumerate(CELLS.values()):
        fill(font, SIDE, r, (60 + 20 * i, 160, 60, 255), 2)      # the Xbox art: one colour each
    for r in (LETTER, LETTER_2):
        fill(font, SIDE, r, (255, 255, 255, 255), 3)
    menu, gen = (bytearray(b"\xff\xff\xff\0" * (1024 * 1024)) for _ in range(2))
    for x0, y0, x1, y1 in prompts.MENU_RECTS:
        fill(menu, 1024, (x0, y0, y1 - y0, x1 - x0), (0, 180, 0, 255), 4)
        fill(gen, 1024, (x0, y0, y1 - y0, x1 - x0), (0, 0, 220, 255), 4)
    f, g = encode(font, SIDE, SIDE, blank(SIDE, SIDE)), encode(menu, 1024, 1024, blank(1024, 1024))
    return f, g, bytes(gen)


FONT, MENU, GEN = build_pages()


def tree_digest(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def stable_text(plan):
    return [ln for ln in Path(plan).read_text(encoding="utf-8").splitlines() if not ln.startswith("# written")]


def record(cell, defined=1, bitmap=0):
    x, y, h, w = cell
    return struct.pack(">6H2B", x, y, h, w, 1, 2, bitmap, defined)


class Home:
    """One synthetic home: game data, user-owned mod packages, a mods cache and a prompt cache."""

    def __init__(self, base):
        self.game = (base / "data/content").resolve()
        (self.game / "GAMEDATAbin").mkdir(parents=True)
        fix = bytearray(0x8000)
        for code, c in CELLS.items():
            fix[PAD + 50 + code * 14:PAD + 64 + code * 14] = record(c)
        self.fix = self.game / "GAMEDATAbin/fix.lvl"
        self.fix.write_bytes(fix)
        self.btf = self.game / "GAMEDATAbin/fix.btf"          # as in the title, one bundle file holds both pages
        self.at = {}
        data = b""
        for name, blobs in (("font", FONT), ("menu", MENU)):
            self.at[name] = (len(data), len(data) + len(blobs[0]))
            data += blobs[0] + blobs[1]
        self.btf.write_bytes(data)
        self.packages = base / "mods"
        self.packages.mkdir()
        (self.packages / "community.zip").write_bytes(b"user-owned community package")
        self.mods_cache, self.prompt_cache = base / "cache/mods", base / "cache/button_prompts"

    def tex(self, name):
        blobs = FONT if name == "font" else MENU
        side = SIDE if name == "font" else 1024
        o1, o2 = self.at[name]
        lay = m.layout(side, side, "DXT5")[2]
        img = m.decode_level(side, side, m.level_rows(blobs, lay[0], "DXT5"), "DXT5")
        return self.btf, (name, len(blobs[0]), o1, len(blobs[1]), o2), side, side, lay, blobs, img

    def page(self, name, blobs, mod="community.font"):
        """The ranges of a `texture` override of a whole page."""
        return [(self.btf, off, data, mod) for off, data in zip(self.at[name], blobs)]

    def plan(self, ranges):
        mods = sorted({r[3] for r in ranges})
        return m.write_plan_files({"cache": self.mods_cache}, self.mods_cache, ranges, [(i, "1") for i in mods]) or None

    def prepare(self, plan):
        pages = {m.FONT["atlas"]: self.tex("font"), "menu\\mnu_xb512_en.dds": self.tex("menu"),
                 "menu\\mnu_gen.dds": (None, None, 1024, 1024, None, None, GEN)}
        with patch.object(prompts, "read_glyphs", return_value=NATIVE), \
                patch.object(m, "read_font", return_value=object()), \
                patch.object(prompts, "texture", side_effect=lambda game, name: pages[name]):
            return prompts.prepare(self.game, self.prompt_cache, plan)

    def seen(self, name, *plans):
        """The page the guest reads: the game's bytes, then the mods plan, then the prompt plan."""
        tex = self.tex(name)
        for p in plans:
            if p:
                tex = prompts.effective_texture(tex, prompts.read_mod_ranges(p))
        return tex[-1]


def translation(clear=(), letters=(LETTER,), extra=()):
    """A font page as a translator exports, edits and packs it: new pictures in letter cells, all blocks encoded."""
    lay = m.layout(SIDE, SIDE, "DXT5")[2]
    img = bytearray(m.decode_level(SIDE, SIDE, m.level_rows(FONT, lay[0], "DXT5"), "DXT5"))
    for r in clear:
        fill(img, SIDE, r, (255, 255, 255, 0))
    for r in letters:
        fill(img, SIDE, r, (255, 255, 255, 0))
        fill(img, SIDE, (r[0] + 4, r[1], r[2], r[3] - 8), (255, 255, 255, 230), 1)
    for r, colour in extra:
        fill(img, SIDE, r, colour, 2)
    return encode(img, SIDE, SIDE, FONT)


def art(img, cell, width=SIDE):
    """The colour in the lower middle of a cell (a shoulder prompt is low: it stands on the text's baseline)."""
    x, y, h, w = cell
    k = ((y + h * 3 // 4) * width + x + w // 2) * 4
    return tuple(img[k:k + 4])


TRANSLATED = translation(letters=(LETTER, LETTER_2))


class Prompts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = Home(self.root / "home")

    def is_playstation(self, img, cells=CELLS):
        for code, kind in prompts.BUTTONS.items():
            got, want = art(img, cells[code]), NATIVE[kind][3][:4]
            self.assertLessEqual(max(abs(a - b) for a, b in zip(got, want)), 8, kind)

    def check_composed(self, ranges, cells=CELLS):
        """Prompts drawn, and every texel outside the button cells exactly as the mods left it."""
        plan = self.home.plan(ranges)
        result = self.home.prepare(plan)
        self.assertEqual(result["reason"], "launch-time; drawn on the mods' atlas")
        before, after = self.home.seen("font", plan), self.home.seen("font", plan, result["plan"])
        self.is_playstation(after, cells)
        inside = bytearray(SIDE * SIDE)
        for x, y, h, w in cells.values():
            for row in range(y, y + h):
                inside[row * SIDE + x:row * SIDE + x + w] = b"\1" * w
        touched = [i for i in range(SIDE * SIDE)
                   if before[i * 4:i * 4 + 4] != after[i * 4:i * 4 + 4] and not inside[i]
                   and max(before[i * 4 + 3], after[i * 4 + 3])]
        self.assertEqual(touched, [], "visible texels outside the button cells changed")
        return plan, result, after

    def refused(self, ranges, what):
        result = self.home.prepare(self.home.plan(ranges))
        self.assertEqual((result["plan"], result["reason"]), ("", f"mod overlap; existing mod retained ({what})"))

    def test_original_page(self):
        result = self.home.prepare(None)
        self.assertEqual(result["reason"], "launch-time")
        self.is_playstation(self.home.seen("font", result["plan"]))
        menu = self.home.seen("menu", result["plan"])
        x0, y0, x1, y1 = prompts.MENU_RECTS[0]
        self.assertGreater(art(menu, (x0, y0, y1 - y0, x1 - x0), 1024)[2], 200)

    def test_whole_page_translation_keeps_letters_and_gets_prompts(self):
        self.assertNotEqual(TRANSLATED[0], FONT[0])
        ranges = self.home.page("font", TRANSLATED)
        _, _, after = self.check_composed(ranges)
        for r in (LETTER, LETTER_2):
            self.assertNotEqual(region(after, SIDE, r), region(self.home.seen("font"), SIDE, r))

    def test_changed_blocks_only(self):
        """The form `glyph` overrides take: whole-page ranges that differ from the game's in a few blocks."""
        blobs = [bytearray(b) for b in FONT]
        lay = m.layout(SIDE, SIDE, "DXT5")[2][0]
        img = bytearray(self.home.seen("font"))
        fill(img, SIDE, (400, 100, 24, 24), (255, 255, 255, 255))
        for by in range(25, 31):
            for bx in range(100, 106):
                at = (SIDE // 4 - 1 - by) * lay[2] + bx * 16
                blobs[0][at:at + 16] = m.swap16(m.encode_block(img, SIDE, SIDE, bx, by, "DXT5"))
        self.check_composed(self.home.page("font", [bytes(b) for b in blobs], "tr.full.dev"))

    def test_letter_in_a_block_shared_with_a_button(self):
        """A block takes both pictures: the mod's letter stays, up to the loss of encoding its edge again."""
        near = (55, 404, 28, 16)                  # Start's cell ends at 54: both are in the blocks at 52
        plan = self.home.plan(self.home.page("font", translation(letters=(near,))))
        result = self.home.prepare(plan)
        before, after = self.home.seen("font", plan), self.home.seen("font", plan, result["plan"])
        self.is_playstation(after)
        box = (near[0], near[1], near[0] + near[3], near[1] + near[2])
        self.assertTrue(prompts.same_art(before, after, SIDE, box, box))
        self.assertNotEqual(stable_text(result["plan"]), stable_text(self.home.prepare(None)["plan"]))

    def test_relocated_button(self):
        """A record moved with its picture: the prompt follows the record, and the freed place stays the mod's."""
        code = 0x63
        new = (300, 100, 52, 52)
        colour = art(self.home.seen("font"), CELLS[code])
        page = translation(letters=(LETTER, CELLS[code]), extra=((new, colour),))
        at = PAD + 50 + code * 14
        ranges = self.home.page("font", page) + [(self.home.fix, at, record(new), "community.font")]
        self.check_composed(ranges, CELLS | {code: new})
        # The record alone (its picture is not there), and a record no glyph can be drawn from, are refused.
        for bad in (record((300, 200, 52, 52)), record(CELLS[code], defined=0), record(CELLS[code], bitmap=1),
                    record((500, 300, 52, 52)), record((8, 300, 52, 40))):
            with self.subTest(record=bad.hex()):
                self.refused([(self.home.fix, at, bad, "community.font")], "cross")

    def test_changed_button_art_is_the_mods(self):
        mine = translation(extra=((CELLS[0x63], (200, 30, 30, 255)), (CELLS[0x31], (200, 30, 30, 255))))
        self.refused(self.home.page("font", mine), "cross, L1")
        self.refused(self.home.page("font", translation(letters=(CELLS[0x54],))), "start")
        # One small mark on one button is already the mod's own art.
        dot = translation(extra=(((30, 320, 9, 9), (255, 255, 255, 255)),))
        self.refused(self.home.page("font", dot), next(iter(prompts.BUTTONS.values())))

    def test_menu_page(self):
        lay = m.layout(1024, 1024, "DXT5")[2]
        img = bytearray(m.decode_level(1024, 1024, m.level_rows(MENU, lay[0], "DXT5"), "DXT5"))
        fill(img, 1024, (200, 100, 40, 40), (255, 0, 0, 255))
        ranges = self.home.page("menu", encode(img, 1024, 1024, MENU))
        plan = self.home.plan(ranges)
        result = self.home.prepare(plan)
        self.assertTrue(result["plan"])
        after = self.home.seen("menu", plan, result["plan"])
        self.assertEqual(region(after, 1024, (200, 100, 40, 40)), region(self.home.seen("menu", plan), 1024, (200, 100, 40, 40)))
        fill(img, 1024, (60, 470, 40, 40), (255, 0, 0, 255))
        self.refused(self.home.page("menu", encode(img, 1024, 1024, MENU)), "menu")

    def test_several_mods(self):
        other = self.home.game / "GAMEDATAbin/other.btf"
        other.write_bytes(bytes(32))
        self.check_composed(self.home.page("font", TRANSLATED) + [(other, 0, b"c" * 16, "community.texture")])
        result = self.home.prepare(self.home.plan([(other, 0, b"c" * 16, "community.texture")]))
        self.assertEqual(result["reason"], "launch-time")

    def test_larger_picture_keeps_its_page(self):
        plan = self.home.plan(self.home.page("font", TRANSLATED))
        row = f"tex DXT5 512 512 {m.xxh64(TRANSLATED[0]):016x} 2 c none 1 community.font x.png"
        manifest = Path(plan).with_name(m.TEXREPL_NAME)
        manifest.write_text(f"R3HD_TEXTURE_REPLACE 2\n{row}\nend 1\n", encoding="utf-8")
        result = self.home.prepare(plan)
        self.assertEqual((result["plan"], result["reason"]),
                         ("", "mod overlap; existing mod retained (larger picture)"))
        manifest.write_text("R3HD_TEXTURE_REPLACE 2\ntex DXT5 64 64 0 2 c none 1 a x.png\nend 1\n", encoding="utf-8")
        self.assertTrue(self.home.prepare(plan)["plan"])

    def test_damaged_mods_plan(self):
        plan = self.home.plan(self.home.page("font", TRANSLATED))
        blob = next(Path(plan).parent.glob("ranges/*.bin"))
        blob.write_bytes(blob.read_bytes()[:-1] + b"\xAA")
        with self.assertRaises(ValueError):
            self.home.prepare(plan)

    def test_drawn_once(self):
        """D-500: the same things give the kept plan; anything changed, damaged or missing is drawn again."""
        source = self.root / "glyphs.json"
        for f in (source, *(self.root / f"{n}.png" for n in prompts.NATIVE_GLYPHS)):
            f.write_bytes(b"1")
        (self.home.game / "GAMEDATAbin/fix.bhf").write_bytes(b"1")
        home, drawn, page = self.home, [], self.home.page("font", TRANSLATED)

        def prepare(game, cache, plan, _source):   # writes a real plan without the slow drawing, which the other tests look at
            drawn.append(prompts.read_mod_ranges(plan))
            return {"result": "ok", "plan": m.write_plan_files({"cache": cache}, cache, page, [("x", "1")]),
                    "reason": "on a mod" if plan else ""}

        def start(plan=None):
            with patch.object(prompts, "prepare", prepare):
                del drawn[:]
                return prompts.prepare_once(home.game, home.prompt_cache, plan, source), len(drawn)

        first, n = start()
        self.assertEqual((n, "kept" in first), (1, False))
        text = Path(first["plan"]).read_bytes()
        again, n = start()
        self.assertEqual((n, again, Path(first["plan"]).read_bytes()), (0, first | {"kept": True}, text))
        blobs = sorted((home.prompt_cache / "ranges").glob("*.bin"))
        for what, change in (("a picture missing", blobs[0].unlink), ("a picture cut", lambda: blobs[1].write_bytes(b"")),
                             ("the plan changed", lambda: Path(first["plan"]).write_bytes(text + b"#")), ("the plan missing", Path(first["plan"]).unlink),
                             ("another symbol", lambda: (self.root / "cross.png").write_bytes(b"2")),
                             ("the game changed", lambda: os.utime(home.game / "GAMEDATAbin/fix.lvl", (1, 1))),
                             ("the record damaged", lambda: (home.prompt_cache / prompts.KEPT).write_text("[1]"))):
            with self.subTest(what):
                change()
                r, n = start()
                self.assertEqual((n, stable_text(r["plan"])), (1, stable_text(first["plan"])))
                self.assertEqual(start()[1], 0)
        plan = home.plan(home.page("font", TRANSLATED))
        modded, n = start(plan)
        self.assertEqual((n, modded["reason"]), (1, "on a mod"))
        plan = home.plan(home.page("font", TRANSLATED))   # the launcher writes the same mods plan at every start, with another time
        self.assertEqual(start(plan)[1], 0)
        blob = next(Path(plan).parent.glob("ranges/*.bin"))
        blob.write_bytes(blob.read_bytes()[:-1] + b"\xAA")
        os.utime(blob, (5, 5))
        with self.assertRaises(ValueError):
            start(plan)

    def cycle(self, home):
        """Install, repeat, remove and reinstall: every state gives one plan, whatever came before."""
        self.home = home
        before = tree_digest(home.packages), tree_digest(home.game)
        vanilla = stable_text(home.prepare(None)["plan"])
        plan = home.plan(home.page("font", TRANSLATED))
        mods = tree_digest(home.mods_cache)
        modded = stable_text(home.prepare(plan)["plan"])
        self.assertEqual(stable_text(home.prepare(plan)["plan"]), modded)
        self.assertEqual(tree_digest(home.mods_cache), mods, "prompt planning must not touch the mods plan")
        self.assertIsNone(home.plan([]))
        self.assertEqual(stable_text(home.prepare(None)["plan"]), vanilla)
        self.assertEqual(stable_text(home.prepare(home.plan(home.page("font", TRANSLATED)))["plan"]), modded)
        self.assertEqual((tree_digest(home.packages), tree_digest(home.game)), before, "user files changed")
        return [ln.split(" ")[1:6] for ln in modded if ln.startswith("range ")]

    def test_installed_and_portable_layouts_agree(self):
        self.assertEqual(self.cycle(Home(self.root / "Program Files/Rayman 3 HD Recompiled")),
                         self.cycle(Home(self.root / "R3HD Portable")))

    @unittest.skipUnless(os.name == "nt", "case-insensitive paths are a Windows property")
    def test_mods_plan_path_case(self):
        upper = Path(str(self.home.btf).upper())
        self.check_composed([(upper, off, data, mod) for _, off, data, mod in self.home.page("font", TRANSLATED)])

    def test_failure_is_reported_not_raised(self):
        out = subprocess.run([sys.executable, str(Path(prompts.__file__)), "--game-dir", str(self.home.game), "--cache",
                              str(self.home.prompt_cache), "--glyph-source", str(self.root / "missing.json")],
                             capture_output=True, text=True, check=False)
        self.assertEqual(json.loads(out.stdout)["result"], "refused")


if __name__ == "__main__":
    unittest.main()
