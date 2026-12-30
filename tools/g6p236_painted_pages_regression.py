#!/usr/bin/env python3
"""G6-P236: PlayStation buttons on the menu pages whose buttons are part of the picture (tools/r3hd_button_prompts.py).

    python tools/g6p236_painted_pages_regression.py [--game-dir DIR]

Synthetic pages by default: no game data, GPU, controller or window. With the owner's extracted data (default
private/extracted/5841123F, when present) also the real pages' identities, sizes and unchanged surroundings. It proves the
bytes the guest would read, not what a person sees.
"""
import argparse
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_button_prompts as prompts  # noqa: E402
import r3hd_mods as m  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SIDE = 256
A, B = (72., 72., 14., 18.), (184., 72., 14., 18.)   # two discs: confirm, back
AREA = (32, 160, 96, 224)                            # a painted trigger
checks = failures = 0


def check(name, ok):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print("FAIL", name)


def picture(trigger, confirm, back):
    img = bytearray()
    for y in range(SIDE):
        for x in range(SIDE):
            c = (90, 60, 30)
            if AREA[0] + 8 <= x < AREA[2] - 8 and AREA[1] + 8 <= y < AREA[3] - 8:
                c = trigger
            for (cx, cy, rx, ry), colour in ((A, confirm), (B, back)):
                d = ((x + .5 - cx) / rx) ** 2 + ((y + .5 - cy) / ry) ** 2
                if d <= 1:
                    c = colour
                elif d <= 1.4:
                    c = (0, 0, 0)
            img += bytes(c) + b"\xff"
    return bytes(img)


def blobs_of(img, fmt="DXT1"):
    levels = m.layout(SIDE, SIDE, fmt)[2]
    size = 8 if fmt == "DXT1" else 16
    out = [bytearray(max(lv[1] + lv[2] * (lv[4] + (lv[6] + 3) // 4) for lv in levels if lv[0] == i)) for i in (0, 1)]
    w, h = SIDE, SIDE
    for k, lv in enumerate(levels):
        if k:
            w, h, img = m.downsample(w, h, img)
        for by in range((h + 3) // 4):
            for bx in range((w + 3) // 4):
                at = prompts.block_at(lv, fmt, bx, by)
                out[lv[0]][at:at + size] = m.swap16(m.encode_block(img, w, h, bx, by, fmt))
    return bytes(out[0]), bytes(out[1])


GREEN, RED, BLUE, PINK, WHITE, GREY = (0, 200, 0), (200, 0, 0), (120, 150, 240), (250, 90, 120), (240,) * 3, (70,) * 3
XBOX = blobs_of(picture(WHITE, GREEN, RED))
TWIN = blobs_of(picture(GREY, PINK, BLUE))         # as shipped: circle confirms, cross goes back
LEVELS = m.layout(SIDE, SIDE, "DXT1")[2]


def page(blobs, path, start=0):
    return path, ("n", len(blobs[0]), start, len(blobs[1]), start + len(blobs[0])), SIDE, SIDE, "DXT1", LEVELS, blobs


def apply(blobs, ranges, start=0):
    data = bytearray(blobs[0] + blobs[1])
    for _, off, new, _ in ranges:
        data[off - start:off - start + len(new)] = new
    return bytes(data[:len(blobs[0])]), bytes(data[len(blobs[0]):])


def seen(blobs, level):
    lv = LEVELS[level]
    return m.decode_level(lv[5], lv[6], m.level_rows(blobs, lv, "DXT1"), "DXT1")


def near(img, x, y, colour, side=SIDE, limit=24):
    at = (int(y) * side + int(x)) * 4
    return max(abs(img[at + c] - colour[c]) for c in range(3)) <= limit


def synthetic(tmp):
    btf = tmp / "GAMEDATAbin/fix.btf"
    btf.parent.mkdir(parents=True)
    btf.write_bytes(XBOX[0] + XBOX[1])
    btf = btf.resolve()
    area = (AREA, (56, 48, 88, 96), (168, 48, 200, 96))
    ranges = prompts.page_ranges(page(XBOX, btf), page(TWIN, btf), area, ((A, B), (B, A)), page(TWIN, btf))
    new = apply(XBOX, ranges)
    for k in range(4):
        side, s, img = SIDE >> k, 1 << k, seen(new, k)
        check(f"level {k}: trigger taken from the twin", near(img, 64 // s, 192 // s, GREY, side))
        check(f"level {k}: confirm shows the cross disc", near(img, A[0] / s, A[1] / s, BLUE, side))
        check(f"level {k}: back shows the circle disc", near(img, B[0] / s, B[1] / s, PINK, side))
    old, img = seen(XBOX, 0), seen(new, 0)
    inside = lambda x, y: any(r[0] <= x < r[2] and r[1] <= y < r[3] for r in area)  # noqa: E731
    check("every texel outside the areas is unchanged",
          all(old[(y * SIDE + x) * 4:(y * SIDE + x) * 4 + 4] == img[(y * SIDE + x) * 4:(y * SIDE + x) * 4 + 4]
              for y in range(SIDE) for x in range(SIDE) if not inside(x, y)))
    check("sizes unchanged", (len(new[0]), len(new[1])) == (len(XBOX[0]), len(XBOX[1])))
    check("ranges stay inside the page", all(0 <= r[1] and r[1] + len(r[2]) <= len(XBOX[0]) + len(XBOX[1]) for r in ranges))
    whole = apply(XBOX, prompts.page_ranges(page(XBOX, btf), page(TWIN, btf), None, (), None))
    check("a page without areas becomes its twin", whole == TWIN)
    try:
        short = (TWIN[0][:-8], TWIN[1])
        prompts.page_ranges(page(XBOX, btf), page(short, btf), area, (), None)
        check("a twin of another size is refused", False)
    except ValueError:
        check("a twin of another size is refused", True)

    # The rules around a page: known identity, a mod's page, a mod's larger picture.
    rows = (("menu\\one.dds", "1", "menu\\twin.dds", "2", area, ((A, B),)),
            ("menu\\two.dds", "1", "menu\\twin.dds", "2", area, ()))
    pages = {"menu\\one.dds": page(XBOX, btf), "menu\\two.dds": page(XBOX, btf, 1 << 20), "menu\\twin.dds": page(TWIN, btf),
             prompts.LEADERBOARD[0]: page(TWIN, btf)}

    def run(mods=None, plan=None, broken=()):
        def read(game, name, sha):
            if name in broken:
                raise ValueError("menu page identity changed")
            return pages[name]
        with patch.object(prompts, "PAGES", rows), patch.object(prompts, "page_blobs", side_effect=read):
            return prompts.painted_pages(tmp, mods or {}, plan)
    r, state = run()
    check("both pages drawn", list(state.values()) == ["drawn", "drawn"] and r)
    size = len(XBOX[0]) + len(XBOX[1])
    for name, at in (("first byte", 0), ("last byte", size - 1), ("a mip level", len(XBOX[0]) + 64)):
        r, state = run({btf: [(at, b"\x01")]})
        check(f"a mod on the page's {name} keeps the page", state["menu\\one.dds"] == "mod" and state["menu\\two.dds"] == "drawn"
              and all(x[1] >= 1 << 20 for x in r))
    r, state = run({btf: [(size, b"\x01" * 16)]})
    check("a mod right after the page does not", state["menu\\one.dds"] == "drawn")
    plan = tmp / "plan.txt"
    (tmp / m.TEXREPL_NAME).write_text(f"tex DXT1 {SIDE} {SIDE} {m.xxh64(XBOX[0]):016x} x\n", encoding="utf-8")
    r, state = run(plan=plan)
    check("a page with a mod's larger picture keeps its bytes", not r and set(state.values()) == {"mod"})
    (tmp / m.TEXREPL_NAME).write_text(f"tex DXT5 {SIDE} {SIDE} {m.xxh64(XBOX[0]):016x} x\n", encoding="utf-8")
    check("another format's picture is no reason", run(plan=plan)[1]["menu\\one.dds"] == "drawn")
    r, state = run(broken=("menu\\one.dds",))
    check("an unknown page stays Xbox and the other is drawn", "identity" in state["menu\\one.dds"]
          and state["menu\\two.dds"] == "drawn" and r)


def owner(game):
    ranges, state = prompts.painted_pages(game, {}, None)
    check("owner: all pages drawn", set(state.values()) == {"drawn"} and len(state) == len(prompts.PAGES))
    file = (game / "GAMEDATAbin/fix.btf").resolve()
    spans = []
    for name, sha, twin, twin_sha, areas, discs in prompts.PAGES:
        p = prompts.page_blobs(game, name, sha)
        spans.append((p[1][2], p[1][2] + p[1][1]))
        spans.append((p[1][4], p[1][4] + p[1][3]))
        t = prompts.page_blobs(game, twin, twin_sha)
        if areas:
            check(f"owner: {name}: areas and discs on whole blocks inside the page",
                  all(v % 4 == 0 for r in areas for v in r)
                  and all(any(r[0] <= d[0] - d[2] and d[0] + d[2] <= r[2] and r[1] <= d[1] - d[3] and d[1] + d[3] <= r[3]
                              for r in areas) for d, _ in discs))
            # The twin differs from the page only where it is copied: nothing painted was forgotten.
            a, b = (m.decode_level(p[2] // 4, p[3] // 4, m.level_rows(x[6], x[5][2], "DXT1"), "DXT1") for x in (p, t))
            left = [(x, y) for y in range(256) for x in range(256)
                    if max(abs(a[(y * 256 + x) * 4 + c] - b[(y * 256 + x) * 4 + c]) for c in range(3)) > 48
                    and not any(r[0] - 8 <= x * 4 < r[2] + 8 and r[1] - 8 <= y * 4 < r[3] + 8 for r in areas)]
            check(f"owner: {name}: no other painted difference", not left)
    check("owner: every range lies in one of the pages", all(r[0].resolve() == file and any(
        a <= r[1] and r[1] + len(r[2]) <= b for a, b in spans) for r in ranges))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game-dir", type=Path, default=ROOT / "private/extracted/5841123F")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as t:
        synthetic(Path(t))
    present = (a.game_dir / "GAMEDATAbin/fix.btf").is_file()
    if present:
        owner(a.game_dir.resolve())
    print(f"G6P236_PAINTED_PAGES {'FAIL' if failures else 'PASS'} checks={checks} failures={failures} "
          f"owner_data={'yes' if present else 'skipped'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
