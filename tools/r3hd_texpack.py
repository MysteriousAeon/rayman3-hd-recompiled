#!/usr/bin/env python3
"""G6-P203 (D-429): larger-texture pack authoring without per-texture mapping.

  export OUT [--bundles intro_10_2,menu_00_2] [--names wood\\ ...]
      Writes every texture of the game (or of the listed bundles / name prefixes) as an upright PNG under its game
      name, OUT/<dir>/<name>.png, and OUT/textures.json. A name with several different pictures in the game (50 names,
      mostly per-level light maps) gets one file per version, OUT/<dir>/<name>__<bundle>.png, which addresses only the
      bundles holding that version. Names that cannot be addressed are listed, not exported. Game-derived: private.
  build SRC OUT --id ID --name NAME [--version 1.0.0] [--author A] [--compress yes|no] [--max-package-mb 240]
      Upscale (or redraw) the exported pictures by 2, 4 or 8 with any tool, keep the paths (PNG, or DDS BC1 / BC2 /
      BC3 / RGBA8 with the same base name), then `build` makes ready-to-import mod packages from SRC: one `hires`
      override per picture, scale and versions worked out from SRC/textures.json. Pictures it cannot use (not an exact
      2 / 4 / 8 multiple, unreadable, larger than a package file may be, no index entry) are listed in OUT/report.json
      and left out. A pack larger than one mod package may carry is split into ID.part1, ID.part2, ... (each a
      complete mod; import and enable them all, in any order: they never overlap).
      Import: python tools/r3hd_mods.py import OUT/<package> --enable (or the Settings Mods page, Add).

Nothing here changes the game, its saves or the mods folder. Prints one JSON summary.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_mods as rm  # noqa: E402

INDEX = "textures.json"
PIC_EXT = (".png", ".dds")


def safe_rel(entry: str, version=None) -> str:
    """OUT-relative path of an entry (`dir\\name.dds` -> `dir/name.png`; a version adds `__bundle`: a mod's paths
    allow letters, digits, `.`, `_`, `-` and spaces only)."""
    stem = entry.replace("\\", "/")[:-4]
    return f"{stem}{'__' + version if version else ''}.png"


def scan(game: Path, bundles=None, names=None):
    """{entry lower: {blob sha: {"entry", "w", "h", "fmt", "bundles": [stems], "hit": hit}}} and the unaddressable."""
    out, skipped = {}, {}
    want = {b.lower().rsplit("/", 1)[-1] for b in bundles} if bundles else None
    for bhf in rm.all_bundles(game):
        if want and bhf.stem.lower() not in want:
            continue
        lvl = rm.bundle_level_file(bhf)
        with open(bhf.with_suffix(".btf"), "rb") as f:
            for e in rm.bhf_entries(bhf):
                low = e[0].lower()
                if not low.endswith(".dds") or (names and not any(low.startswith(n.lower().replace("/", "\\"))
                                                                  for n in names)):
                    continue
                rec = rm.texture_record(lvl, e[0]) if lvl.is_file() else None
                if not rec:
                    skipped.setdefault(low, []).append(bhf.stem)
                    continue
                w, h, fl = rec
                fmt = "DXT5" if fl & 8 else "DXT1"
                if rm.layout(w, h, fmt)[:2] != (e[1], e[3]):
                    skipped.setdefault(low, []).append(bhf.stem)
                    continue
                f.seek(e[2])
                k = rm.sha256_bytes(f.read(e[1]))
                v = out.setdefault(low, {}).setdefault(k, {"entry": e[0], "w": w, "h": h, "fmt": fmt, "bundles": [],
                                                           "hit": (bhf, e)})
                v["bundles"].append(bhf.relative_to(game).with_suffix("").as_posix())
    return out, skipped


def picture(hit, w, h, fmt) -> bytes:
    bhf, e = hit
    with open(bhf.with_suffix(".btf"), "rb") as f:
        f.seek(e[2])
        raw = rm.swap16(f.read(e[1]))
    pitch = rm.layout(w, h, fmt)[2][0][2]
    bpb = 16 if fmt == "DXT5" else 8
    rows = [raw[j * pitch:j * pitch + ((w + 3) // 4) * bpb] for j in range((h + 3) // 4)]
    return rm.write_png(w, h, rm.decode_level(w, h, rows, fmt))


def cmd_export(game: Path, out: Path, bundles, names):
    found, skipped = scan(game, bundles, names)
    out.mkdir(parents=True, exist_ok=True)
    index, n = {}, 0
    for low, versions in sorted(found.items()):
        multi = len(versions) > 1
        for v in sorted(versions.values(), key=lambda v: sorted(v["bundles"])):
            rel = safe_rel(v["entry"], sorted(v["bundles"])[0].rsplit("/", 1)[-1] if multi else None)
            p = out / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(picture(v["hit"], v["w"], v["h"], v["fmt"]))
            index[rel] = {"entry": v["entry"], "width": v["w"], "height": v["h"], "format": v["fmt"],
                          "bundles": sorted(v["bundles"]) if multi or bundles else "all", "versions": len(versions)}
            n += 1
    (out / INDEX).write_text(json.dumps({"format": 1, "title_id": rm.TITLE_ID, "textures": index,
                                         "not_addressable": {k: sorted(set(v)) for k, v in sorted(skipped.items())
                                                             if k not in found}},
                                        indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"result": "ok", "exported": n, "names": len(found),
            "names_with_versions": sum(1 for v in found.values() if len(v) > 1),
            "not_addressable": sorted(k for k in skipped if k not in found), "out": str(out),
            "note": "game-derived: keep it private"}


def cmd_build(src: Path, out: Path, mod_id, name, version, author, compress, max_mb, paths):
    doc = json.loads((src / INDEX).read_text(encoding="utf-8"))
    index = doc["textures"]
    rows, problems = [], []
    by_stem = {k[:-4].lower(): k for k in index}
    for p in sorted(src.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in PIC_EXT or p.name == INDEX:
            continue
        rel = p.relative_to(src).as_posix()
        key = by_stem.get(rel[:-4].lower())
        if not key:
            problems.append({"file": rel, "problem": "no texture of this name in textures.json"})
            continue
        t = index[key]
        try:
            rm.check_member_name(f"hires/{rel}")
        except rm.Refusal:
            problems.append({"file": rel, "problem": "a mod cannot hold this path (letters, digits, . _ - and spaces "
                                                     "only): rename it as export names it"})
            continue
        size = p.stat().st_size
        try:
            with open(p, "rb") as f:
                head = f.read(256)
            pw, ph, kind = rm.hires_header(head, rel)
            if (pw, ph) == (t["width"], t["height"]):
                continue  # unchanged export: not a larger picture
            scale_log2 = rm.hires_scale(pw, ph, t["width"], t["height"], rel)
        except rm.Refusal as x:
            problems.append({"file": rel, "problem": x.detail})
            continue
        if size > rm.MAX_FILE_BYTES:
            problems.append({"file": rel, "problem": f"{size >> 20} MB; a mod file may have {rm.MAX_FILE_BYTES >> 20} MB"
                             " (save it as DDS BC1 / BC3, or use a smaller scale)"})
            continue
        rows.append((rel, t, size, 1 << scale_log2, kind))
    budget = max_mb << 20
    parts, cur, cur_bytes = [], [], 0
    for r in rows:
        if cur and (cur_bytes + r[2] > budget or len(cur) >= min(rm.MAX_FILES - 1, rm.MAX_OVERRIDES)):
            parts.append(cur)
            cur, cur_bytes = [], 0
        cur.append(r)
        cur_bytes += r[2]
    if cur:
        parts.append(cur)
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for i, part in enumerate(parts, 1):
        pid = mod_id if len(parts) == 1 else f"{mod_id}.part{i}"
        d = out / pid
        if d.exists():
            shutil.rmtree(d)
        overrides = []
        for rel, t, size, scale, kind in part:
            dst = d / "hires" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, dst)
            o = {"type": "texture", "entry": t["entry"], "hires": f"hires/{rel}"}
            if t["bundles"] != "all":
                o["bundles"] = [b for b in t["bundles"]]
            if not compress:
                o["hires_compress"] = False
            overrides.append(o)
        manifest = {"format": 1, "id": pid, "name": name if len(parts) == 1 else f"{name} ({i}/{len(parts)})",
                    "version": version, "authors": [author] if author else [],
                    "description": f"{len(overrides)} larger textures (r3hd_texpack.py)",
                    "target": {"title_id": rm.TITLE_ID, "releases": rm.release_ids(paths),
                               "min_port_version": "0.33.0"},
                    "overrides": overrides}
        (d / "mod.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        made.append({"package": str(d), "id": pid, "textures": len(overrides),
                     "mb": round(sum(r[2] for r in part) / (1 << 20), 1)})
    (out / "report.json").write_text(json.dumps({"packages": made, "problems": problems}, indent=1,
                                                ensure_ascii=False) + "\n", encoding="utf-8")
    return {"result": "ok", "packages": made, "textures": len(rows), "problems": len(problems),
            "report": str(out / "report.json")}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["export", "build"])
    ap.add_argument("args", nargs="+")
    ap.add_argument("--bundles")
    ap.add_argument("--names", nargs="*")
    ap.add_argument("--id")
    ap.add_argument("--name")
    ap.add_argument("--version", default="1.0.0")
    ap.add_argument("--author")
    ap.add_argument("--compress", choices=("yes", "no"), default="yes")
    ap.add_argument("--max-package-mb", type=int, default=240)
    ap.add_argument("--game-dir")
    ap.add_argument("--home")
    ap.add_argument("--mods-root")
    ap.add_argument("--cache")
    a = ap.parse_args()
    paths = rm.resolve_paths(argparse.Namespace(home=a.home, mods_root=a.mods_root, cache=a.cache,
                                                game_dir=a.game_dir))
    try:
        if a.cmd == "export":
            if len(a.args) != 1:
                raise rm.Refusal("USAGE", "export OUT")
            res = cmd_export(paths["game"], Path(a.args[0]), a.bundles.split(",") if a.bundles else None, a.names)
        else:
            if len(a.args) != 2 or not a.id or not a.name:
                raise rm.Refusal("USAGE", "build SRC OUT --id ID --name NAME")
            if not rm.ID_RE.match(a.id):
                raise rm.Refusal("USAGE", f"--id {a.id}: lower-case letters, digits, '.', '_' and '-'")
            if not 16 <= a.max_package_mb <= rm.MAX_TOTAL_BYTES >> 20:
                raise rm.Refusal("USAGE", f"--max-package-mb 16..{rm.MAX_TOTAL_BYTES >> 20}")
            res = cmd_build(Path(a.args[0]), Path(a.args[1]), a.id, a.name, a.version, a.author,
                            a.compress == "yes", a.max_package_mb, paths)
    except rm.Refusal as x:
        res = {"result": "refused", "code": x.code, "detail": x.detail}
    print(json.dumps(res, indent=1, ensure_ascii=True))
    return 0 if res.get("result") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
