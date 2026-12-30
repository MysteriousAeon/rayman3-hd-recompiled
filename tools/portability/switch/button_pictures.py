#!/usr/bin/env python3
"""G6-P318 (D-548): button_pictures.bin for the console port: the console's button names, drawn here with lines and circles, for the places
where the title's pictures show an Xbox button.

    button_pictures.py GAME_FOLDER OUT.bin

Buttons go by their place on the pad, so where the title says A (the lower one) the console's pad says B, and so on. The title's files are
read for places and check numbers only: OUT holds our own texels and none of the title's (see app/button_pictures.h)."""
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_button_prompts as p  # noqa: E402
import r3hd_mods as m  # noqa: E402

DARK, EDGE, INK = (46, 47, 51), (12, 12, 14), (245, 245, 245)
SHINE = (92, 94, 100)


def arc(cx, cy, rx, ry, a, b, n=8):
    return [(cx + rx * math.cos(math.radians(a + (b - a) * i / n)), cy + ry * math.sin(math.radians(a + (b - a) * i / n))) for i in range(n + 1)]


# lines in a box one high; y goes down; (width, lines)
LETTERS = {
    "A": (.78, [[(0, 1), (.39, 0), (.78, 1)], [(.14, .66), (.64, .66)]]),
    "B": (.62, [[(0, 0), (0, 1)], [(0, 0), (.33, 0), *arc(.33, .235, .24, .235, -90, 90), (0, .47)],
                [(0, .47), (.35, .47), *arc(.35, .735, .27, .265, -90, 90), (0, 1)]]),
    "X": (.70, [[(0, 0), (.70, 1)], [(.70, 0), (0, 1)]]),
    "Y": (.72, [[(0, 0), (.36, .5), (.72, 0)], [(.36, .5), (.36, 1)]]),
    "L": (.52, [[(0, 0), (0, 1), (.52, 1)]]),
    "R": (.62, [[(0, 1), (0, 0), (.34, 0), *arc(.34, .26, .26, .26, -90, 90), (0, .52)], [(.32, .52), (.62, 1)]]),
    "Z": (.62, [[(0, 0), (.62, 0), (0, 1), (.62, 1)]]),
    "+": (.80, [[(0, .5), (.80, .5)], [(.40, .1), (.40, .9)]]),
    "-": (.80, [[(0, .5), (.80, .5)]]),
}


def near(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0., min(1., ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def words(text, cx, cy, height, squeeze, bold=.085):
    """A test: is this texel (centre of the page's picture, `squeeze` = texel width of what is one unit wide) in the text?"""
    gap = .30
    total = sum(LETTERS[c][0] for c in text) + gap * (len(text) - 1)
    lines, at = [], -total / 2
    for c in text:
        lines += [((at + a[0], a[1] - .5), (at + b[0], b[1] - .5)) for line in LETTERS[c][1] for a, b in zip(line, line[1:]) if math.dist(a, b) > 1e-6]
        at += LETTERS[c][0] + gap
    reach = total / 2 + bold

    def inside(x, y):
        u, v = (x - cx) / squeeze / height, (y - cy) / height
        return abs(u) <= reach and abs(v) <= .5 + bold and any(near(u, v, a, b) <= bold for a, b in lines)
    return inside


def disc(text, cx, cy, rx, ry, squeeze):
    """Colour of a texel's point, or None outside. rx, ry: with the black edge."""
    ink = words(text, cx, cy, ry * 1.04, squeeze)

    def at(x, y):
        d = math.hypot((x - cx) / rx, (y - cy) / ry)
        if d > 1:
            return None
        if d > .90:
            return EDGE
        if d > .80:
            return SHINE
        return INK if ink(x, y) else DARK
    return at


def plate(text, x0, y0, x1, y1, squeeze, ty=None, height=None, corner=6):
    height = height or min((y1 - y0) * .5, (x1 - x0) / squeeze * (.62 if len(text) == 1 else .44))
    ink = words(text, (x0 + x1) / 2, (y0 + y1) / 2 if ty is None else ty, height, squeeze, .10)

    def at(x, y):
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return None
        sx = (corner - min((x - x0) / squeeze, (x1 - x) / squeeze)) / corner  # rounded corners in picture units
        sy = (corner - min(y - y0, y1 - y)) / corner
        if sx > 0 and sy > 0 and math.hypot(sx, sy) > 1:
            return None
        edge = min((x - x0) / squeeze, (x1 - x) / squeeze, y - y0, y1 - y)
        if edge < 2.2 or (sx > 0 and sy > 0 and math.hypot(sx, sy) > 1 - 2.2 / corner):
            return EDGE
        if edge < 4.4:
            return SHINE
        return INK if ink(x, y) else DARK
    return at


def draw(at, box, whole):
    """{(x, y): (r, g, b, alpha, ours)} for the box. whole: the box becomes ours, clear where nothing is drawn (a character of the font)."""
    out, n = {}, 5
    for y in range(box[1], box[3]):
        for x in range(box[0], box[2]):
            hits = [c for j in range(n) for i in range(n) if (c := at(x + (i + .5) / n, y + (j + .5) / n))]
            part = len(hits) / (n * n)
            colour = tuple(round(sum(c[k] for c in hits) / len(hits)) for k in range(3)) if hits else (255, 255, 255)
            if whole:
                out[x, y] = (*colour, round(255 * part), 255)
            elif hits:
                out[x, y] = (*colour, 255, round(255 * part))
    return out


def half(texels, w, h):
    """The next smaller picture."""
    out = {}
    for x, y in {(x // 2, y // 2) for x, y in texels}:
        if x >= w or y >= h:
            continue
        four = [texels.get((2 * x + i, 2 * y + j), (0, 0, 0, 0, 0)) for j in (0, 1) for i in (0, 1)]
        ours = sum(t[4] for t in four)
        if ours:
            out[x, y] = (*(round(sum(t[c] * t[4] for t in four) / ours) for c in range(4)), round(ours / 4))
    return out


def records(entry, w, h, fmt, levels, blobs, texels):
    size, out = 16 if fmt == "DXT5" else 8, []
    for k, level in enumerate(levels):
        if k:
            texels = half(texels, *level[5:7])
        for bx, by in sorted({(x // 4, y // 4) for x, y in texels}):
            at = p.block_at(level, fmt, bx, by)
            old = blobs[level[0]][at:at + size]
            check = 2166136261
            for b in old:
                check = (check ^ b) * 16777619 & 0xFFFFFFFF
            # the title's blocks have their lowest row first
            body = b"".join(bytes(texels.get((bx * 4 + tx, by * 4 + 3 - ty), (0, 0, 0, 0, 0))) for ty in range(4) for tx in range(4))
            out.append(struct.pack("<QII", (entry[2] if level[0] == 0 else entry[4]) + at, check, size) + body)
    return out


# The title's picture is 1024 texels for the width of a 16:9 screen, and as many for its height.
WIDE = 9 / 16
LOWER, RIGHT, LEFT, UPPER = "B", "A", "Y", "X"   # what the console's pad has where an Xbox pad has A, B, X, Y


def pages(game):
    fix = (game / "GAMEDATAbin/fix.lvl").read_bytes()
    if m.read_font(fix) is None:
        raise ValueError("font identity changed")
    font = m.font_records(fix, m.FONT["others"][0])
    path, entry, w, h, levels, blobs, _ = p.texture(game, m.FONT["atlas"])
    texels = {}
    kinds = {code: {"cross": LOWER, "circle": RIGHT, "square": LEFT, "triangle": UPPER, "start": "+",
                    "L1": "L", "R1": "R", "L2": "ZL", "R2": "ZR"}[kind] for code, kind in p.BUTTONS.items()}
    start = font[0x54]
    back = {r[:4]: c for c, r in enumerate(font) if r[7] and not r[6] and r[1] == start[1] and r[2] == start[2] and 0 < start[0] - r[0] <= 60}
    if len(back) != 1:   # several characters may show the same picture
        raise ValueError("the picture of the Back button is not where it was")
    kinds[next(iter(back.values()))] = "-"
    for code, name in kinds.items():
        box = p.cell(font[code], w)
        x0, y0, x1, y1 = box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if name in "ABXY+-":
            r = min(x1 - x0, y1 - y0) / 2 - 1
            art = disc(name, cx, cy, r, r, 1)
        else:
            tall = y1 - y0 > x1 - x0
            art = plate(name, x0 + 1.5, y0 + 1.5, x1 - 1.5, y1 - 1.5, 1, y1 - 19 if tall else None, 18 if tall else 24)
        texels |= draw(art, box, True)
    yield entry, w, h, "DXT5", levels, blobs, texels

    def painted(name, sha, arts):
        _, entry, w, h, fmt, levels, blobs = p.page_blobs(game, name, sha)
        texels = {}
        for art, box in arts:
            texels |= draw(art, box, False)
        return entry, w, h, fmt, levels, blobs, texels

    def round_one(name, cx, cy, rx=21.5, ry=38):
        return disc(name, cx, cy, rx, ry, WIDE), (int(cx - rx) - 1, int(cy - ry) - 1, int(cx + rx) + 2, int(cy + ry) + 2)

    def flat(name, x0, y0, x1, y1, squeeze=WIDE, tall=True, height=25):
        return (plate(name, x0, y0, x1, y1, squeeze, y1 - 27 if tall else None, height if tall else 26),
                (int(x0) - 1, int(y0) - 1, int(x1) + 2, int(y1) + 2))
    menu = "menu\\mnu_xb512_en.dds"
    yield painted(menu, p.IDENTITIES[menu], [
        flat("ZL", 98.5, 453, 132.5, 561), flat("ZR", 677.5, 503, 712.5, 611),
        round_one(RIGHT, 776, 658), round_one(LOWER, 776, 742), round_one(UPPER, 776, 826), round_one(LEFT, 776, 910)])
    sha = {n: s for n, s, *_ in p.PAGES}
    for n in ("menu\\howtoplay_x360_p1.dds", "menu\\howtoplay_x360_p2.dds"):
        yield painted(n, sha[n], [flat("ZL", 95.5, 459, 129.5, 567), flat("ZR", 862.5, 503, 897, 611), round_one(RIGHT, 786, 910)])
    n = "artbook\\artbook_x360_background.dds"
    yield painted(n, sha[n], [round_one(RIGHT, 783, 917, 18.5, 31.5)])
    n = "menu\\leaderboard_background.dds"
    yield painted(n, sha[n], [round_one(LEFT, 128, 910), round_one(UPPER, 347.5, 910), round_one(LOWER, 520, 910), round_one(RIGHT, 786, 910),
                              flat("R", 608, 155.5, 673, 214, WIDE, False)])
    for n, name, x0 in (("artbook\\artbook_lt.dds", "ZL", 60), ("artbook\\artbook_rt.dds", "ZR", 25)):
        yield painted(n, sha[n], [flat(name, x0 - .5, 25, x0 + 40.5, 102.5, 1, height=17)])


def make(game: Path) -> bytes:
    rows = sorted((r for page in pages(game) for r in records(*page)), key=lambda r: struct.unpack_from("<Q", r)[0])
    return b"R3HDBTN1" + struct.pack("<I", len(rows)) + b"".join(rows)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    data = make(Path(sys.argv[1]))
    Path(sys.argv[2]).write_bytes(data)
    print(f"{(len(data) - 12) // 96} blocks, {len(data) >> 10} KB")
