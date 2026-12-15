#!/usr/bin/env python3
"""G6-P202 (D-428): synthetic high-resolution test mods for the hidden game runs, built from the game's own texture.

Everything written here is game-derived and stays under private/work/g6p202 (never committed or distributed).
For ENTRY (default the main-menu frame texture menu\\mnu_xb512_en.dds, 1024x1024 DXT5) and SCALE (2, 4 or 8):

  plain   the exported texture enlarged SCALE x by nearest neighbour: rendered, it must match the game's own
          texture (same UVs, orientation, alpha, colour; only block-compression noise and texel-edge filtering differ)
  grid    the same with a 2-texel magenta grid every 8 guest texels drawn on its opaque texels (alpha unchanged): a
          pattern only a larger texture can show; rendered, the texture's regions change and nothing else does
  big     (SCALE 8 by default) a grid picture for the budget test: larger than a 64 MB budget

Then for each CASE a mods folder and the compiled plan directory (plan.txt / texture_replace.txt) are written by
tools/r3hd_mods.py exactly as a launch does, plus derived manifests:
  refused  the grid manifest with its `end` count altered (the runtime must refuse it whole)
  sizechg  the grid manifest with the picture's recorded size altered (the entry must fail; the game's texture stays)
  budget   the big manifest with budget_mb 64 (the load must be refused for the budget; the game's texture stays)

Level set (--level-set IDENT_JSON): one mod `g6p202.level-grid` with a GREEN grid (the rarest hue in the night
forest of intro_10: about 300 pixels a frame) at 2x on every wood\\ texture a log-mode run identified, so a frame of
the level shows the larger textures whatever the camera does. Case `level`.

usage: g6p202_make_test_mods.py TAG [--entry ENTRY] [--scale 4] [--level-set IDENT_JSON]
Prints a JSON summary with each case's plan directory.
"""
import argparse
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
WORK = ROOT / "private" / "work" / "g6p202"
RELEASES = ["x360-xbla-5841123F-v1"]


def mods(margs, *extra):
    r = subprocess.run([sys.executable, str(TOOLS / "r3hd_mods.py"), *extra, "--json", *margs], cwd=ROOT,
                       capture_output=True, text=True)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise SystemExit(f"r3hd_mods.py {' '.join(extra)}: {r.stdout[-500:]} {r.stderr[-500:]}")
    if out.get("result") != "ok":
        raise SystemExit(f"r3hd_mods.py {' '.join(extra)} refused: {out}")
    return out


def picture(orig, scale, grid, colour=(255, 0, 255)):
    from PIL import Image
    big = orig.resize((orig.width * scale, orig.height * scale), Image.NEAREST)
    if grid:
        px = big.load()
        step, width = 8 * scale, 2
        for y in range(big.height):
            on_row = (y % step) < width
            for x in (range(big.width) if on_row else
                      [c for k in range(0, big.width, step) for c in range(k, k + width)]):
                r, g, b, a = px[x, y]
                if a:
                    px[x, y] = (*colour, a)
    buf = io.BytesIO()
    big.save(buf, "PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def make_level_mod(root: Path, ident_json: Path):
    """The level set: every distinct wood\\ entry of a log-mode run's matches, green grid, 2x."""
    from PIL import Image
    d = root / "g6p202.level-grid"
    if d.exists():
        shutil.rmtree(d)
    (d / "pics").mkdir(parents=True)
    entries = sorted({w[0].split(":", 1)[1] for s, w in json.loads(ident_json.read_text())["matched"]
                      if w and w[0].split(":", 1)[1].lower().startswith("wood\\")})
    overrides, kept = [], []
    for i, entry in enumerate(entries):
        exported = root / f"level_{i}.orig.png"
        try:  # entries without a unique texture record cannot be overridden: skipped
            mods([], "texture-export", entry, str(exported))
        except SystemExit:
            continue
        kept.append(entry)
        rel = f"pics/t{i}.png"
        (d / rel).write_bytes(picture(Image.open(exported).convert("RGBA"), 2, True, (0, 255, 0)))
        overrides.append({"type": "texture", "entry": entry, "hires": rel})
    (d / "mod.json").write_text(json.dumps({
        "format": 1, "id": "g6p202.level-grid", "name": "G6-P202 test level-grid", "version": "1.0.0",
        "description": "private synthetic hires test (game-derived; do not distribute)",
        "target": {"title_id": "5841123F", "releases": RELEASES, "min_port_version": "0.33.0"},
        "overrides": overrides}, indent=1) + "\n", encoding="utf-8")
    return d, kept


def make_mod(root: Path, mid, entry, rel, data, extra=None):
    d = root / mid
    if d.exists():
        shutil.rmtree(d)
    (d / "pics").mkdir(parents=True)
    (d / "pics" / rel).write_bytes(data)
    o = {"type": "texture", "entry": entry, "hires": f"pics/{rel}"}
    o.update(extra or {})
    (d / "mod.json").write_text(json.dumps({
        "format": 1, "id": mid, "name": f"G6-P202 test {mid}", "version": "1.0.0",
        "description": "private synthetic hires test (game-derived; do not distribute)",
        "target": {"title_id": "5841123F", "releases": RELEASES, "min_port_version": "0.33.0"},
        "overrides": [o]}, indent=1) + "\n", encoding="utf-8")
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--entry", default="menu\\mnu_xb512_en.dds")
    ap.add_argument("--scale", type=int, default=4, choices=(2, 4, 8))
    ap.add_argument("--big-scale", type=int, default=8, choices=(2, 4, 8))
    ap.add_argument("--level-set", type=Path, help="a log-mode run's *_ident.json (tools/g6p202_texture_game.py ident)")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_]+", a.tag):
        ap.error("TAG: letters, digits, underscore")
    from PIL import Image
    base = WORK / a.tag
    if base.exists():
        shutil.rmtree(base)
    src = base / "src"
    src.mkdir(parents=True)
    exported = src / "orig.png"
    info = mods([], "texture-export", a.entry, str(exported))
    orig = Image.open(exported).convert("RGBA")
    out = {"entry": a.entry, "width": info["width"], "height": info["height"], "format": info["format"],
           "scale": a.scale, "cases": {}}
    pics = {"plain": picture(orig, a.scale, False), "grid": picture(orig, a.scale, True),
            "big": picture(orig, a.big_scale, True)}
    for case, data in pics.items():
        mod = make_mod(src, f"g6p202.{case}", a.entry, f"{case}.png", data)
        home = base / case
        margs = ["--mods-root", str(home / "mods"), "--cache", str(home / "cache")]
        mods(margs, "import", str(mod), "--enable")
        plan = mods(margs, "plan", "--out", str(home / "plan çğ"))   # a non-ASCII plan path, as M33 tests
        out["cases"][case] = {"plan_dir": str(home / "plan çğ"), "hires": plan.get("hires"),
                              "texture_replace": plan.get("texture_replace"), "bytes": len(data)}
    grid_tr = Path(out["cases"]["grid"]["texture_replace"]).read_text(encoding="utf-8")
    big_tr = Path(out["cases"]["big"]["texture_replace"]).read_text(encoding="utf-8")

    def derived(case, text):
        d = base / case / "plan çğ"
        d.mkdir(parents=True, exist_ok=True)
        (d / "texture_replace.txt").write_bytes(text.encode("utf-8"))
        out["cases"][case] = {"plan_dir": str(d)}
    derived("refused", re.sub(r"^end (\d+)$", lambda m: f"end {int(m.group(1)) + 1}", grid_tr, flags=re.M))
    derived("sizechg", re.sub(r"^(tex \S+ \d+ \d+ [0-9a-f]{16} \d [cu]) (\d+) ",
                              lambda m: f"{m.group(1)} {int(m.group(2)) + 1} ", grid_tr, flags=re.M))
    derived("budget", re.sub(r"^budget_mb \d+$", "budget_mb 64", big_tr, flags=re.M))
    if a.level_set:
        mod, entries = make_level_mod(src, a.level_set)
        home = base / "level"
        margs = ["--mods-root", str(home / "mods"), "--cache", str(home / "cache")]
        mods(margs, "import", str(mod), "--enable")
        plan = mods(margs, "plan", "--out", str(home / "plan çğ"))
        out["cases"]["level"] = {"plan_dir": str(home / "plan çğ"), "hires": plan.get("hires"),
                                 "mods_root": str(home / "mods"), "entries": entries}
    (base / "cases.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))   # ASCII: any console code page


if __name__ == "__main__":
    main()
