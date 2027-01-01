#!/usr/bin/env python3
"""PlayStation button prompts in a copy of the user's own game files, for the PS4 port.

usage: patch_ps4_prompts.py --game-dir FOLDER --out-dir FOLDER

  1. The button characters of the font (A/B/X/Y/LB/RB/LT/RT/START in texts\\typoray3.dds) are drawn here.
  2. The pause page (menu\\mnu_xb512_en.dds) and the pages with painted buttons (how to play, art book, leaderboard) get
     the PlayStation pictures that the game's own files already hold, as tools/r3hd_button_prompts.py does on Windows.
  3. Only here: the page "Default Options" gets the game's own PlayStation controller. That picture goes back with cross;
     the game goes back with circle, so its symbol is exchanged as on the other pages.

The game folder is only read. Every changed file is written whole to --out-dir, at the same place as in the game folder.
"""
import argparse
import shutil
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# Reuse r3hd_mods DXT5 codec and font/texture helpers from upstream repo.
UPSTREAM_TOOLS = Path(__file__).resolve().parents[3] / "tools"
sys.path.insert(0, str(UPSTREAM_TOOLS))
import r3hd_mods as m
import r3hd_button_prompts as bp


CONTROLLER_PAGE = (
    "menu\\controller_x360.dds", "4ddd0f097ced75e390ebb15dfec742a1a92ebccecce318c077e60118898c131b",
    "menu\\controller_ps3.dds", "c34ab490aa4cc84e18db9ca86e0d9d3de93b8337b32bc7877223419cd79970e8",
    ((0, 0, 1024, 1024),), ((bp.CROSS, bp.CIRCLE),))


def make_face_button(kind: str, w: int = 49, h: int = 49) -> bytes:
    """Render a 4x supersampled glossy DualShock 4 face button icon."""
    S = 4
    W, H = w * S, h * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    cx, cy = W / 2.0, H / 2.0
    r = min(W, H) * 0.45

    # Outer drop shadow + dark glossy DS4 button body
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(18, 20, 26, 245), outline=(140, 148, 165, 255), width=S * 2)
    r_in = r - S * 3
    d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=(32, 36, 46, 255))

    stroke = int(S * 3.4)
    ir = r * 0.50

    if kind == "cross":
        col = (105, 175, 255, 255)  # PlayStation Blue Cross
        d.line([cx - ir, cy - ir, cx + ir, cy + ir], fill=col, width=stroke)
        d.line([cx + ir, cy - ir, cx - ir, cy + ir], fill=col, width=stroke)
    elif kind == "circle":
        col = (255, 102, 102, 255)  # PlayStation Red Circle
        cr = ir * 1.05
        d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], outline=col, width=stroke)
    elif kind == "square":
        col = (232, 130, 210, 255)  # PlayStation Pink Square
        sr = ir * 0.92
        d.rectangle([cx - sr, cy - sr, cx + sr, cy + sr], outline=col, width=stroke)
    elif kind == "triangle":
        col = (80, 220, 165, 255)  # PlayStation Green Triangle
        tr = ir * 1.15
        pts = [
            (cx, cy - tr * 0.95),
            (cx - tr * 0.92, cy + tr * 0.72),
            (cx + tr * 0.92, cy + tr * 0.72),
        ]
        d.polygon(pts, outline=col)
        # Thicken polygon edges cleanly
        for i in range(3):
            p0, p1 = pts[i], pts[(i + 1) % 3]
            d.line([p0, p1], fill=col, width=stroke)
            d.ellipse([p0[0] - stroke / 2, p0[1] - stroke / 2, p0[0] + stroke / 2, p0[1] + stroke / 2], fill=col)

    out = img.resize((w, h), Image.Resampling.LANCZOS)
    return out.tobytes()


def make_pill_button(label: str, w: int, h: int, trigger: bool = False) -> bytes:
    """Render a 4x supersampled DualShock 4 shoulder/trigger/options button."""
    S = 4
    W, H = w * S, h * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    pad = S * 2
    rad = int(min(W, H) * (0.36 if trigger else 0.42))
    d.rounded_rectangle(
        [pad, pad, W - pad, H - pad],
        radius=rad,
        fill=(28, 32, 42, 245),
        outline=(175, 185, 200, 255),
        width=S * 2,
    )

    # Pillow's own font (10.1 or newer), so that every computer draws the same picture
    font_size = int(H * (0.46 if len(label) <= 2 else 0.34))
    font = ImageFont.load_default(font_size)

    bbox = d.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (W - tw) / 2.0 - bbox[0]
    ty = (H - th) / 2.0 - bbox[1]
    d.text((tx, ty), label, fill=(245, 248, 255, 255), font=font)

    out = img.resize((w, h), Image.Resampling.LANCZOS)
    return out.tobytes()


def build_glyphs():
    glyphs = {}
    for name in ("cross", "circle", "square", "triangle"):
        w, h, descent, _ = bp.NATIVE_FACES[name]
        glyphs[name] = (w, h, descent, make_face_button(name, w, h))
    for name in ("L1", "R1", "L2", "R2"):
        w, h, descent, _ = bp.NATIVE_SHOULDERS[name]
        glyphs[name] = (w, h, descent, make_pill_button(name, w, h, trigger=("2" in name)))
    w, h, descent, _ = bp.NATIVE_START["start"]
    glyphs["start"] = (w, h, descent, make_pill_button("OPT", w, h, trigger=False))
    return glyphs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()

    game = args.game_dir.resolve()
    fix_lvl = (game / "GAMEDATAbin/fix.lvl").read_bytes()
    if m.read_font(fix_lvl) is None:
        raise RuntimeError("FontPADRay not found in fix.lvl")
    records = m.font_records(fix_lvl, m.FONT["others"][0])

    glyphs = build_glyphs()
    font_tex = bp.texture(game, m.FONT["atlas"])
    menu_tex = bp.texture(game, "menu\\mnu_xb512_en.dds")
    ps_tex = bp.texture(game, "menu\\mnu_gen.dds")

    # 1. Paint PS4 glyphs into typoray3.dds
    font_img = bytearray(font_tex[-1])
    cells = []
    for code, kind in bp.BUTTONS.items():
        c = bp.cell(records[code], font_tex[2])
        assert c is not None, f"missing glyph cell for {kind}"
        cells.append(c)
        bp.paint_shoulder(
            font_img, font_tex[2], records[code], glyphs[kind],
            bp.shoulder_placement if code in bp.SHOULDERS else bp.glyph_placement,
        )
    ranges = bp.sparse_ranges(font_tex, font_img, cells)

    # 2. Copy PlayStation controller diagram from mnu_gen.dds -> mnu_xb512_en.dds
    menu_img = bytearray(menu_tex[-1])
    for x0, y0, x1, y1 in bp.MENU_RECTS:
        for y in range(y0, y1):
            a, b = (y * menu_tex[2] + x0) * 4, (y * menu_tex[2] + x1) * 4
            menu_img[a:b] = ps_tex[-1][a:b]
    ranges += bp.sparse_ranges(menu_tex, menu_img, bp.MENU_RECTS)
    # 3. The painted pages. One that is not the known page keeps its Xbox buttons.
    bp.PAGES += (CONTROLLER_PAGE,)
    pages, state = bp.painted_pages(game, {}, None)
    ranges = bp.coalesce(ranges + pages)

    out = args.out_dir.resolve()
    if out == game:
        raise SystemExit("--out-dir must not be the game folder")
    files = {}
    for path, off, data, _ in ranges:
        files.setdefault(Path(path).resolve(), []).append((off, data))
    for path, parts in sorted(files.items()):
        target = out / path.relative_to(game)
        target.parent.mkdir(parents=True, exist_ok=True)
        new = target.with_name(target.name + ".new")
        shutil.copyfile(path, new)
        with new.open("r+b") as f:
            for off, data in parts:
                f.seek(off)
                f.write(data)
        new.replace(target)
        print(f"{path.relative_to(game).as_posix()}: {len(parts)} places, {sum(len(d) for _, d in parts)} bytes")
    for name, what in state.items():
        if what != "drawn":
            print(f"kept as it is: {name} ({what})")


if __name__ == "__main__":
    main()
