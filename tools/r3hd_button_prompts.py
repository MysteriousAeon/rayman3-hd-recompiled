"""D-199: build a private, sparse, launch-time PlayStation texture plan.

No game files or profiles are written. Reuses M33's codec/plan format; all generated
pixels remain in the requested private/user cache. D-202 native glyph assets use
a complete native private source; accepted shoulders and separate menu art are kept.
"""
import argparse
import json
import math
import os
import struct
import sys
from pathlib import Path

# The packaged interpreter's ._pth omits the script directory. Use only the installed sibling tools.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_mods as m  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

IDENTITIES = {
    "texts\\typoray3.dds": "c835eacf29b274f99949fbcb42600227257c5476106ca00b8ee287bdc044dcbf",
    "menu\\mnu_xb512_en.dds": "8c89fbd3a5d8dabfdedc9befd636e874be1010868393c4cf5eaad7335ca1387b",
    "menu\\mnu_gen.dds": "56a1df97865ef9b75046a2714f44a5c959e97717b33672342e005d79bc224c84",
}
# D-200: metadata only. Native proprietary pixels are supplied privately, never embedded.
NATIVE_SHOULDERS = {
    "L1": (70, 35, 5, "6992eb169915eedc2ba986e103ae41b732fb150756af6520ee628974454e03f7"),
    "R1": (70, 34, 6, "19a3fc7c9d16659abbf4e37148be2836d668ef3bb238c4cb2c1b0663fe121720"),
    "L2": (62, 50, 13, "809510f84c6b1860232672ee5132a9e647f757fcdd871677d1bb942eb8a91c01"),
    "R2": (63, 49, 13, "901f6e9ad0c71d63e508a76a7814019649e2c10b059f261100e7e1177550b8c9"),
}
NATIVE_FACES = {
    "cross": (49, 49, 12, "9698ed8530474f0b64d37d95e0f62c99f66fb0bff005f9aeed5cb0c569043f10"),
    "circle": (50, 49, 12, "d66af60168242d62e1a2551ef25f42862dd9be3d7cbcef93d21b63f5308e16c6"),
    "square": (51, 49, 12, "69f4094f4682a5fc0a0d3be2888a6dff55b9337046a6244499d32ea5f44c726b"),
    "triangle": (49, 49, 12, "42c534c7900ff8671df81035e0258ee2320212917214de9b65c4ea0fdc1f96e9"),
}
NATIVE_START = {
    "start": (46, 28, 2, "928ba6b9e8ed77372a820d0ae3b9724d639ad466e572a8a7cbe191ffbf543578"),
}
NATIVE_GLYPHS = NATIVE_SHOULDERS | NATIVE_FACES | NATIVE_START
# Original physical-position codes in FontPADRay copy 1. These are NOT ASCII A/B/X/Y.
FACES = {0x63: "cross", 0x61: "circle", 0x62: "square", 0x64: "triangle"}
SHOULDERS = {0x31: "L1", 0x32: "R1", 0x33: "L2", 0x34: "R2"}
BUTTONS = FACES | SHOULDERS | {0x54: "start"}
MENU_RECTS = ((44, 456, 160, 572), (644, 492, 760, 628), (748, 620, 804, 952))
# G6-P236: menu pages whose buttons are painted into the picture. The game's own files hold a PlayStation twin of each
# page, never shown, and equal to the shown page outside the buttons (measured). The twins confirm with circle and go
# back with cross; the game here confirms with cross and goes back with circle, so those two discs are exchanged.
# Everything is taken from the owner's files at launch: (page, SHA-256, twin, SHA-256, copied areas, discs).
LEADERBOARD = ("menu\\leaderboard_background_ps3.dds", "abe2c1c3c9fb3f7d21ee15c3e9d933ef72ec2ffb13e9085d8d9410899f9e4119")
# Disc centre and radii, texels, up to the middle of the black rim. Both sources are on the leaderboard twin.
CROSS, CIRCLE = (786.5, 909.5, 19.5, 36.0), (520.5, 909.5, 19.5, 36.0)
PAGES = (
    ("menu\\howtoplay_x360_p1.dds", "20db97396e45ade319c1174348ac72bea060be39f0cc96eec2b5803bc65058c7",
     "menu\\howtoplay_ps3_p1.dds", "7abc92beeedbacd99a4f9a5b3289c80584cd88f2cc9fedaeb5b7ccc2e83ff9f8",
     ((64, 448, 144, 576), (848, 496, 928, 624), (764, 868, 812, 952)), ((CROSS, CIRCLE),)),
    ("menu\\howtoplay_x360_p2.dds", "53b6fc93ab2f018bcd7483ae60f8f30ca575e0814ad1bf50d3fd78e9dabfafe2",
     "menu\\howtoplay_ps3_p2.dds", "43261ba46044ff65c2b231a5e20907b7abe9befec62009e3483c5459b03a0873",
     ((64, 448, 144, 576), (848, 496, 928, 624), (764, 868, 812, 952)), ((CROSS, CIRCLE),)),
    ("artbook\\artbook_x360_background.dds", "8f4880c74dd9672fab23a40a18b78b16a01c46c9b3f089a42572aba4bf7ec8c5",
     "artbook\\artbook_ps3_background.dds", "fdc5ebf09aea7f627e00e33e9ebb850d93c1854e085859a8a47bd0d7ba027677",
     ((752, 880, 808, 960),), (((783.0, 917.0, 17.5, 29.5), CIRCLE),)),
    ("menu\\leaderboard_background.dds", "51e7e4f63e7ae48a31d77c64a76a0124ec9f7b927c7088b90584b909b8120773",
     *LEADERBOARD,
     ((96, 864, 160, 952), (320, 864, 368, 952), (496, 864, 544, 952), (592, 144, 688, 224), (764, 864, 812, 952)),
     ((CROSS, CIRCLE), (CIRCLE, CROSS))),
    ("artbook\\artbook_lt.dds", "8e6d4bd8ac84346ade8d996b18ec1b9d0239859997ec9e2f0325573d898501ee",
     "artbook\\artbook_l2.dds", "9cbca832d61ca964be556104c6692f00ed2f73d00ad77e6aeca811329285d672", None, ()),
    ("artbook\\artbook_rt.dds", "2784f4831be19187c2bf01e95c25b1d6595ca5a2e89d63ffd4697a30eaa74268",
     "artbook\\artbook_r2.dds", "30275c8f4a36dab268a82b428ef59d7dbf6641b601b0e3d3313fb87b1aa69602", None, ()),
)
# D-448: how far a mod's button art may be from the game's and still be the game's: the loss of encoding the page again,
# per texel, alpha-weighted (measured: largest texel 28, largest cell mean 0.51; an edited cell is far above both).
SAME_TEXEL, SAME_MEAN = 48, 2.0

def texture(game, name):
    bhf, entry, w, h, fmt = m.resolve_texture(game, {
        "entry": name, "bundles": ["GAMEDATAbin/fix"]})[0]
    expected_side = 512 if name == m.FONT["atlas"] else 1024
    if (w, h, fmt) != (expected_side, expected_side, "DXT5"):
        raise ValueError("target texture dimensions or format changed")
    with bhf.with_suffix(".btf").open("rb") as f:
        f.seek(entry[2]); base = f.read(entry[1])
        f.seek(entry[4]); mip = f.read(entry[3])
    if m.sha256_bytes(base + mip) != IDENTITIES[name]:
        raise ValueError("target texture identity changed")
    lay = m.layout(w, h, fmt)[2]
    image = m.decode_level(w, h, m.level_rows((base, mip), lay[0], fmt), fmt)
    return bhf.with_suffix(".btf"), entry, w, h, lay, (base, mip), image


def read_shoulders(source=None):
    """Historical four-shoulder verifier, retained for D-200 comparisons only."""
    return _read_native(source or os.environ.get("R3HD_PS3_PROMPT_SOURCE") or
                        ROOT / "assets/playstation_prompts/shoulders.json", NATIVE_SHOULDERS,
                        1, "r3hd-private-ps3-shoulders")


def read_glyphs(source=None):
    return _read_native(source or os.environ.get("R3HD_PS3_PROMPT_SOURCE") or
                        ROOT / "assets/playstation_prompts/glyphs.json", NATIVE_GLYPHS,
                        2, "r3hd-private-ps3-button-glyphs")


def _read_native(source, identities, schema, kind):
    source = Path(source)
    if source.stat().st_size > 16384:
        raise ValueError("oversized native glyph manifest")
    manifest = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema") != schema or manifest.get("kind") != kind:
        raise ValueError("invalid native glyph manifest")
    glyphs = {}
    for name, (w, h, descent, sha) in identities.items():
        path = source.parent / f"{name}.png"
        if path.stat().st_size > 65536:
            raise ValueError("oversized native glyph image")
        data = path.read_bytes()
        if len(data) < 24 or struct.unpack_from(">II", data, 16) != (w, h):
            raise ValueError("native glyph dimensions changed")
        pw, ph, rgba = m.read_png(data)
        if (pw, ph) != (w, h) or m.sha256_bytes(rgba) != sha:
            raise ValueError("native glyph pixels changed")
        glyphs[name] = (w, h, descent, rgba)
    return glyphs


def shoulder_placement(rect, native):
    """Fit native proportions and baseline inside immutable Xbox cell/metrics."""
    _, _, h, w, _, descent = rect[:6]
    sw, sh, sd = native[:3]
    scale = min(1.0, (w - 2) / sw, (h - 2) / sh)
    tw, th = max(1, round(sw * scale)), max(1, round(sh * scale))
    left = (w - tw) // 2
    top = min(h - th, max(0, round(h - descent - (sh - sd) * scale)))
    return left, top, tw, th


def resize_native(sw, sh, rgba, tw, th):
    if (sw, sh) == (tw, th):
        return rgba
    out = bytearray(tw * th * 4)
    for y in range(th):
        y0, y1 = y * sh / th, (y + 1) * sh / th
        for x in range(tw):
            x0, x1 = x * sw / tw, (x + 1) * sw / tw
            alpha, area, color = 0.0, 0.0, [0.0] * 3
            for sy in range(int(y0), math.ceil(y1)):
                for sx in range(int(x0), math.ceil(x1)):
                    weight = (min(x1, sx + 1) - max(x0, sx)) * (min(y1, sy + 1) - max(y0, sy))
                    at = (sy * sw + sx) * 4
                    area += weight
                    a = weight * rgba[at + 3]
                    alpha += a
                    for c in range(3):
                        color[c] += a * rgba[at + c]
            at = (y * tw + x) * 4
            out[at:at + 4] = bytes([round(v / alpha) if alpha else 255 for v in color] + [round(alpha / area)])
    return bytes(out)


def glyph_placement(rect, native):
    """Native faces/Start already fit: no artificial inset or upscaling."""
    _, _, h, w, _, descent = rect[:6]
    sw, sh, sd = native[:3]
    scale = min(1.0, w / sw, h / sh)
    tw, th = max(1, round(sw * scale)), max(1, round(sh * scale))
    return ((w - tw) // 2, min(h - th, max(0, round(h - descent - (sh - sd) * scale))), tw, th)


def paint_shoulder(img, width, rect, native, placement=shoulder_placement):
    x0, y0, h, w = rect[:4]
    left, top, tw, th = placement(rect, native)
    pixels = resize_native(native[0], native[1], native[3], tw, th)
    for y in range(h):
        at = ((y0 + y) * width + x0) * 4
        img[at:at + w * 4] = b"\xff\xff\xff\0" * w
    for y in range(th):
        at = ((y0 + top + y) * width + x0 + left) * 4
        img[at:at + tw * 4] = pixels[y * tw * 4:(y + 1) * tw * 4]


def sparse_ranges(tex, img, rectangles):
    path, entry, w, h, lay, blobs, original = tex
    # Only touched compression blocks, preserving every other base/mip block exactly.
    changed = {(x, y) for x0, y0, x1, y1 in rectangles
               for y in range(y0, y1) for x in range(x0, x1)}
    prev, pw, ph = img, w, h
    ranges = []
    for i, lv in enumerate(lay):
        lw, lh = lv[5:7]
        if i:
            cur = bytearray(m.decode_level(lw, lh, m.level_rows(blobs, lv, "DXT5"), "DXT5"))
            changed = {(x // 2, y // 2) for x, y in changed if x // 2 < lw and y // 2 < lh}
            for x, y in changed:
                for c in range(4):
                    cur[(y * lw + x) * 4 + c] = (sum(prev[(min(y * 2 + dy, ph - 1) * pw +
                        min(x * 2 + dx, pw - 1)) * 4 + c] for dy in (0, 1) for dx in (0, 1)) + 2) // 4
        else:
            cur = img
        for bx, by in sorted({(x // 4, y // 4) for x, y in changed}, key=lambda b: (b[1], b[0])):
            off = lv[1] + (lv[4] + (lh + 3) // 4 - 1 - by) * lv[2] + (lv[3] + bx) * 16
            block = m.swap16(m.encode_block(cur, lw, lh, bx, by, "DXT5"))
            if block != blobs[lv[0]][off:off + 16]:
                absolute = (entry[2] if lv[0] == 0 else entry[4]) + off
                ranges.append((path, absolute, block, "r3hd.button-prompts"))
        prev, pw, ph = cur, lw, lh
    return ranges


def coalesce(ranges):
    out = []
    for path, off, data, mid in sorted(ranges, key=lambda r: (str(r[0]), r[1])):
        if out and out[-1][0] == path and out[-1][1] + len(out[-1][2]) == off:
            p, o, b, mid = out[-1]; out[-1] = (p, o, b + data, mid)
        else:
            out.append((path, off, data, mid))
    return out


def read_mod_ranges(plan):
    """{game file: [(offset, replacement bytes)]} of a mods plan (D-448). Raises when a replacement is not the one the
    plan names: the prompts are composed on these bytes, so they must be what the runtime will serve."""
    files, out = [], {}
    if not plan:
        return out
    for line in Path(plan).read_text(encoding="utf-8").splitlines():
        if line.startswith("file "):
            files.append(Path(line.split(" ", 2)[2]).resolve())
        elif line.startswith("range "):
            _, index, offset, size, _, _, _, blob = line.split(" ", 7)
            data = Path(blob).read_bytes()
            if len(data) != int(size) or m.sha256_bytes(data)[:32] != Path(blob).stem:
                raise ValueError("mods plan replacement damaged")
            out.setdefault(files[int(index)], []).append((int(offset), data))
    return out


def overlay(data, start, ranges):
    """`data` (the file's bytes from `start`) with the ranges over it; the same object when none touches it."""
    out = None
    for offset, new in ranges:
        lo, hi = max(offset, start), min(offset + len(new), start + len(data))
        if lo < hi:
            out = bytearray(data) if out is None else out
            out[lo - start:hi - start] = new[lo - offset:hi - offset]
    return data if out is None else bytes(out)


def effective_texture(tex, mods):
    """The page as the guest reads it with the mods applied. Its dimensions, format and place are the game's own: a
    texture override must have the entry's exact size."""
    path, entry, w, h, lay, blobs, _ = tex
    ranges = mods.get(path.resolve(), ())
    new = (overlay(blobs[0], entry[2], ranges), overlay(blobs[1], entry[4], ranges))
    if new == blobs:
        return tex
    return path, entry, w, h, lay, new, m.decode_level(w, h, m.level_rows(new, lay[0], "DXT5"), "DXT5")


def same_art(old, new, width, a, b):
    """Whether the region `b` of `new` shows the region `a` of `old` (x0, y0, x1, y1), up to encoding loss."""
    if (a[2] - a[0], a[3] - a[1]) != (b[2] - b[0], b[3] - b[1]):
        return False
    total = 0
    for y in range(a[3] - a[1]):
        i, j = ((a[1] + y) * width + a[0]) * 4, ((b[1] + y) * width + b[0]) * 4
        n = (a[2] - a[0]) * 4
        p, q = old[i:i + n], new[j:j + n]
        if p == q:
            continue
        for k in range(0, n, 4):
            u, v = p[k + 3], q[k + 3]
            d = max(abs(u - v), *(abs(p[k + c] * u - q[k + c] * v) // 255 for c in range(3)))
            if d > SAME_TEXEL:
                return False
            total += d
    return total <= SAME_MEAN * (a[2] - a[0]) * (a[3] - a[1])


def cell(record, side):
    """A glyph record's atlas region, or None when the record cannot draw from this page."""
    x, y, h, w, _, _, bitmap, defined = record
    ok = defined and not bitmap and w >= 3 and h >= 3 and x + w <= side and y + h <= side
    return (x, y, x + w, y + h) if ok else None


def larger_picture(plan, tex, fmt="DXT5"):
    """Whether a mod also replaces this page with a larger picture (D-428). The runtime finds that picture by the hash
    of the bytes the guest reads, so a page whose bytes the mods own must then stay as they made it."""
    manifest = Path(plan).with_name(m.TEXREPL_NAME)
    if not manifest.is_file():
        return False
    want = ["tex", fmt, str(tex[2]), str(tex[3]), f"{m.xxh64(m.read_part(tex[5][0], tex[2], tex[3], fmt)):016x}"]
    return any(line.split(" ", 5)[:5] == want for line in manifest.read_text(encoding="utf-8").splitlines())


def page_blobs(game, name, sha):
    """(texture file, entry, width, height, format, levels, (base, mips)) of one page, without decoding it."""
    bhf, entry, w, h, fmt = m.resolve_texture(game, {"entry": name, "bundles": ["GAMEDATAbin/fix"]})[0]
    with bhf.with_suffix(".btf").open("rb") as f:
        f.seek(entry[2]); base = f.read(entry[1])
        f.seek(entry[4]); mip = f.read(entry[3])
    if m.sha256_bytes(base + mip) != sha:
        raise ValueError("menu page identity changed")
    return bhf.with_suffix(".btf"), entry, w, h, fmt, m.layout(w, h, fmt)[2], (base, mip)


def block_at(level, fmt, bx, by):
    """Place of an upright block in its blob (the storage order is bottom row first, as in sparse_ranges)."""
    return level[1] + (level[4] + (level[6] + 3) // 4 - 1 - by) * level[2] + (level[3] + bx) * (16 if fmt == "DXT5" else 8)


def block_area(page, level, x0, y0, x1, y1):
    """RGBA of whole blocks [x0, x1) x [y0, y1): the picture a texture of just these blocks would have."""
    size, blob = 16 if page[4] == "DXT5" else 8, page[6][level[0]]
    rows = []
    for by in reversed(range(y0, y1)):
        at = block_at(level, page[4], x0, by)
        rows.append(m.swap16(blob[at:at + (x1 - x0) * size]))
    return bytearray(m.decode_level((x1 - x0) * 4, (y1 - y0) * 4, rows, page[4]))


def paint_disc(img, x0, y0, width, height, target, source, source_origin, source_size, scale):
    """Put the source's disc over the target's (centre, radii in texels of the full page), bilinear, rim untouched."""
    (tx, ty, trx, tr_y), (sx, sy, srx, sry) = target, source[1]
    pixels, (ox, oy), (sw, sh) = source[0], source_origin, source_size
    for y in range(height):
        for x in range(width):
            u, v = ((x0 + x + .5) * scale - tx) / trx, ((y0 + y + .5) * scale - ty) / tr_y
            if u * u + v * v > 1:
                continue
            fx, fy = (sx + u * srx) / scale - ox - .5, (sy + v * sry) / scale - oy - .5
            ix, iy = math.floor(fx + 1e-6), math.floor(fy + 1e-6)
            ax, ay = max(0., fx - ix), max(0., fy - iy)
            for c in range(3):
                def px(i, j):
                    return pixels[(min(max(j, 0), sh - 1) * sw + min(max(i, 0), sw - 1)) * 4 + c]
                img[(y * width + x) * 4 + c] = round((px(ix, iy) * (1 - ax) + px(ix + 1, iy) * ax) * (1 - ay) +
                                                     (px(ix, iy + 1) * (1 - ax) + px(ix + 1, iy + 1) * ax) * ay)


def page_ranges(page, twin, areas, discs, leaderboard):
    """Replacement blocks that turn a page into its PlayStation twin: compressed blocks copied as they are, only the
    exchanged discs decoded and encoded again."""
    path, entry, w, h, fmt, levels, blobs = page
    if (w, h, fmt, len(blobs[0]), len(blobs[1])) != (twin[2], twin[3], twin[4], len(twin[6][0]), len(twin[6][1])):
        raise ValueError("menu page twin has another layout")
    start = (entry[2], entry[4])
    if areas is None:
        return [(path, start[i], twin[6][i], "r3hd.button-prompts") for i in (0, 1) if twin[6][i]]
    size, out = 16 if fmt == "DXT5" else 8, []
    for k, level in enumerate(levels):
        scale = 1 << k
        new = {}
        for x0, y0, x1, y1 in areas:
            for by in range(y0 // scale // 4, (min(-(-y1 // scale), level[6]) + 3) // 4):
                for bx in range(x0 // scale // 4, (min(-(-x1 // scale), level[5]) + 3) // 4):
                    at = block_at(level, fmt, bx, by)
                    new[at] = twin[6][level[0]][at:at + size]
        for target, source in discs if k < 5 else ():  # smaller levels: the disc is a texel wide
            def blocks(e):
                return (max(0, int((e[0] - e[2]) / scale) // 4), max(0, int((e[1] - e[3]) / scale) // 4),
                        int((e[0] + e[2]) / scale) // 4 + 1, int((e[1] + e[3]) / scale) // 4 + 1)
            bx0, by0, bx1, by1 = blocks(target)
            sx0, sy0, sx1, sy1 = blocks(source)
            img = block_area(twin, level, bx0, by0, bx1, by1)
            art = block_area(leaderboard, leaderboard[5][k], sx0, sy0, sx1, sy1)
            width, height = (bx1 - bx0) * 4, (by1 - by0) * 4
            paint_disc(img, bx0 * 4, by0 * 4, width, height, target, (art, source), (sx0 * 4, sy0 * 4),
                       ((sx1 - sx0) * 4, (sy1 - sy0) * 4), scale)
            for by in range(by0, by1):
                for bx in range(bx0, bx1):
                    new[block_at(level, fmt, bx, by)] = m.swap16(
                        m.encode_block(img, width, height, bx - bx0, by - by0, fmt))
        out += [(path, start[level[0]] + at, data, "r3hd.button-prompts") for at, data in new.items()
                if data != blobs[level[0]][at:at + size]]
    return out


def painted_pages(game, mods, mods_plan):
    """(ranges, {page: "drawn", "mod" or why not}). A page a mod touched in any way stays exactly as the mod made it, and
    a page that is not the known one stays Xbox: neither may cost the person the other prompts."""
    ranges, state = [], {}
    for name, sha, twin, twin_sha, areas, discs in PAGES:
        try:
            page = page_blobs(game, name, sha)
            path, entry, w, h, fmt, _, blobs = page
            touched = any(offset < entry[i] + len(b) and entry[i] < offset + len(data)
                          for i, b in ((2, blobs[0]), (4, blobs[1])) for offset, data in mods.get(path.resolve(), ()))
            if touched or mods_plan and larger_picture(mods_plan, (path, entry, w, h, None, blobs), fmt):
                state[name] = "mod"
                continue
            source = page_blobs(game, *LEADERBOARD) if discs else None
            ranges += page_ranges(page, page_blobs(game, twin, twin_sha), areas, discs, source)
            state[name] = "drawn"
        except (OSError, ValueError, KeyError, IndexError, m.Refusal) as e:
            state[name] = str(e)
    return ranges, state


def prepare(game, cache, mods_plan=None, shoulder_source=None):
    """D-448: the prompts are drawn on the pages as the enabled mods leave them. The mods keep every texel outside the
    game's own button art; where a mod changed that art, the mod has priority and no prompt is drawn at all."""
    native = read_glyphs(shoulder_source)
    fix_path = game / "GAMEDATAbin/fix.lvl"
    fix = fix_path.read_bytes()
    if m.read_font(fix) is None:
        raise ValueError("font identity changed")
    mods = read_mod_ranges(mods_plan)
    base = m.FONT["others"][0]
    original = m.font_records(fix, base)
    records = m.font_records(overlay(fix, 0, mods.get(fix_path.resolve(), ())), base)

    game_font, game_menu = texture(game, m.FONT["atlas"]), texture(game, "menu\\mnu_xb512_en.dds")
    font, menu = effective_texture(game_font, mods), effective_texture(game_menu, mods)
    cells, changed = {}, []
    for code, kind in BUTTONS.items():
        old, new = cell(original[code], font[2]), cell(records[code], font[2])
        if new is None or (font is not game_font or old != new) and not same_art(game_font[-1], font[-1], font[2], old, new):
            changed.append(kind)
        cells[code] = new
    if menu is not game_menu and not all(same_art(game_menu[-1], menu[-1], menu[2], r, r) for r in MENU_RECTS):
        changed.append("menu")
    kept = {"result": "ok", "plan": ""}
    if changed:
        return kept | {"reason": f"mod overlap; existing mod retained ({', '.join(changed)})"}
    if any(page is not own and larger_picture(mods_plan, page) for page, own in ((font, game_font), (menu, game_menu))):
        return kept | {"reason": "mod overlap; existing mod retained (larger picture)"}

    img = bytearray(font[-1])
    for code, kind in BUTTONS.items():
        paint_shoulder(img, font[2], records[code], native[kind],
                       shoulder_placement if code in SHOULDERS else glyph_placement)
    ranges = sparse_ranges(font, img, list(cells.values()))
    ps = texture(game, "menu\\mnu_gen.dds")
    img = bytearray(menu[-1])
    for x0, y0, x1, y1 in MENU_RECTS:
        for y in range(y0, y1):
            a, b = (y * menu[2] + x0) * 4, (y * menu[2] + x1) * 4
            img[a:b] = ps[-1][a:b]
    ranges += sparse_ranges(menu, img, MENU_RECTS)
    pages, state = painted_pages(game, mods, mods_plan)
    ranges = coalesce(ranges + pages)
    plan = m.write_plan_files({"cache": cache}, cache, ranges, [("r3hd.button-prompts", "1")])
    modded = font is not game_font or menu is not game_menu
    return {"result": "ok", "plan": plan, "ranges": len(ranges), "pages": state,
            "reason": "launch-time; drawn on the mods' atlas" if modded else "launch-time"}


# ------------------------------------------------------------------------------------------------- D-500: the same artwork is drawn once

KEPT = "kept.json"


def stamp(path):
    s = Path(path).stat()
    return [str(path), s.st_size, s.st_mtime_ns]


def inputs(game, cache, mods_plan, source):
    """Everything the artwork is made from. Our own files by content, the game's and the mods' by place, size and time; the pictures of a mod are
    named by their content. The runtime compares the game's bytes under every range again, so a stale plan could not show a wrong picture."""
    source = Path(source or os.environ.get("R3HD_PS3_PROMPT_SOURCE") or ROOT / "assets/playstation_prompts/glyphs.json")
    own = [Path(__file__).resolve(), Path(m.__file__).resolve(), source, *(source.parent / f"{n}.png" for n in NATIVE_GLYPHS)]
    mods = []
    if mods_plan:
        for line in Path(mods_plan).read_text(encoding="utf-8").splitlines():
            if not line.startswith("#"):   # the first line of notes holds the time
                mods.append([line, stamp(line.split(" ", 7)[7])[1:]] if line.startswith("range ") else line)
        larger = Path(mods_plan).with_name(m.TEXREPL_NAME)
        mods.append(larger.read_text(encoding="utf-8") if larger.is_file() else "")
    return m.sha256_bytes(json.dumps([str(cache), [m.sha256_bytes(f.read_bytes()) for f in own],
                                      [stamp(game / "GAMEDATAbin" / n) for n in ("fix.lvl", "fix.bhf", "fix.btf")], mods]).encode())


def whole(plan):
    """Whether the plan and every picture it names are still there, in their right size."""
    sizes = {e.name: e.stat().st_size for e in os.scandir(Path(plan).parent / "ranges")}
    text = Path(plan).read_bytes()
    rows = [line.split(" ", 7) for line in text.decode("utf-8").splitlines() if line.startswith("range ")]
    return m.sha256_bytes(text), bool(rows) and all(sizes.get(Path(r[7]).name) == int(r[3]) for r in rows)


def prepare_once(game, cache, mods_plan=None, shoulder_source=None):
    """prepare(), or what it made at an earlier start from the same things. Drawing takes seconds, at every start."""
    record, key = cache / KEPT, inputs(game, cache, mods_plan, shoulder_source)
    try:
        old = json.loads(record.read_text(encoding="utf-8"))
        if old["key"] == key and (not old["result"]["plan"] or whole(old["result"]["plan"]) == (old["plan"], True)):
            return old["result"] | {"kept": True}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    record.unlink(missing_ok=True)
    result = prepare(game, cache, mods_plan, shoulder_source)
    try:
        cache.mkdir(parents=True, exist_ok=True)
        temp = record.with_name(f"{KEPT}.{os.getpid()}")
        temp.write_text(json.dumps({"key": key, "plan": whole(result["plan"])[0] if result["plan"] else "", "result": result}), encoding="utf-8")
        os.replace(temp, record)
    except OSError:
        pass   # it is drawn again next time
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game-dir", type=Path, required=True)
    ap.add_argument("--cache", type=Path, required=True)
    ap.add_argument("--mods-plan")
    ap.add_argument("--glyph-source", "--shoulder-source", dest="shoulder_source", type=Path,
                    help="native glyph manifest; else R3HD_PS3_PROMPT_SOURCE, then installed resources")
    args = ap.parse_args()
    try:
        result = prepare_once(args.game_dir.resolve(), args.cache.resolve(), args.mods_plan, args.shoulder_source)
    except (OSError, ValueError, KeyError, IndexError, m.Refusal) as e:
        result = {"result": "refused", "plan": "", "reason": str(e)}
    print(json.dumps(result))
