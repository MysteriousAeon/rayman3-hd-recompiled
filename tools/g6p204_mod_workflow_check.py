#!/usr/bin/env python3
"""G6-P204 (D-431): larger textures through the ordinary mod workflow, end to end, without starting the game.

The Settings Mods page and a launch use exactly two things: tools/r3hd_mods.py (import / enable / disable / move /
remove / list) and play.ps1's own Invoke-R3hdModsPlan function plus its statements that turn the result into
R3HD_TEXTURE_REPLACE (taken from play.ps1's syntax tree, as tools/g6p202_texture_game.py does). This check drives that
workflow through a private mods folder with three synthetic mods built from the game's own textures (game-derived:
they stay under private/work/g6p204 and are never committed or distributed):

  A  `g6p204.hires-a`  larger (2x) pictures for menu\\mnu_xb512_en.dds (grid) and menu\\mnu_jard.dds
  B  `g6p204.hires-b`  a larger (2x) picture for menu\\mnu_xb512_en.dds (plain)
  S  `g6p204.same`     an exact-size picture for menu\\mnu_jard.dds, no larger picture (a pre-existing kind of mod)

Checks: install + enable hands a manifest to the launch; the upper mod wins a shared entry and moving a mod changes
the winner; a higher exact-size override covers a lower larger picture (reported); below it, the larger picture is
matched against the bytes the exact-size override produced (new identity); a same-size-only mod still applies with the
feature off (no manifest, R3HD_TEXTURE_REPLACE unset); disabling / removing every larger-texture mod turns the
feature off and removes the manifest; the identification log stays off with standard diagnostics.

--python / --tools / --play test an installed or staged copy (for example a staged payload's app\\python\\python.exe,
app\\tools and app\\tools\\play.ps1: the shipped Python has no PIL and no ctypes). Pictures are drawn by this script's
own Python (PIL).

usage: g6p204_mod_workflow_check.py [--python EXE] [--tools DIR] [--play PS1] [--tag TAG]
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import g6p202_texture_game as tg  # noqa: E402  (PLAYPATH_PS1: play.ps1's own launch-path code)

WORK = ROOT / "private" / "work" / "g6p204" / "workflow"
E1, E2 = "menu\\mnu_xb512_en.dds", "menu\\mnu_jard.dds"
RELEASES = ["x360-xbla-5841123F-v1"]
checks = failures = 0


def check(name, ok, detail=""):
    global checks, failures
    checks += 1
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail and not ok else ""), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--tools", type=Path, default=ROOT / "tools")
    ap.add_argument("--play", type=Path)
    ap.add_argument("--tag", default="repo")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_]+", a.tag):
        ap.error("TAG: letters, digits, underscore")
    play = a.play or a.tools / "play.ps1"
    game = os.environ.get("R3HD_GAME_DIR", str(ROOT / "private" / "extracted" / "5841123F"))
    if not Path(game).is_dir():
        print(f"SKIP no game files at {game} (set R3HD_GAME_DIR)")
        return 0
    from PIL import Image
    base = WORK / a.tag
    if base.exists():
        shutil.rmtree(base)
    src, mods_root, cache = base / "src", base / "home" / "mods", base / "home" / "cache"
    src.mkdir(parents=True)

    def mods(*args):
        r = subprocess.run([a.python, str(a.tools / "r3hd_mods.py"), *args, "--json", "--game-dir", game,
                            "--mods-root", str(mods_root), "--cache", str(cache)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        try:
            return json.loads(r.stdout)
        except ValueError:
            raise SystemExit(f"r3hd_mods.py {args}: {r.stdout[-600:]} {r.stderr[-600:]}")

    ps1 = base / "playpath.ps1"
    text = tg.PLAYPATH_PS1.replace("[ordered]@{ result = $modsOut.result;",
                                   "[ordered]@{ result = $modsOut.result; active = @($modsOut.active); "
                                   "ranges = $modsOut.ranges;")
    assert text != tg.PLAYPATH_PS1
    ps1.write_text(text, encoding="utf-8-sig")
    runs = {"n": 0}

    def launch():
        """What a launch hands the game: play.ps1's own code on this mods folder (no game is started)."""
        runs["n"] += 1
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                            "-Play", str(play), "-Python", a.python, "-Tools", str(a.tools), "-ModsRoot",
                            str(mods_root), "-Cache", str(cache), "-Game", game, "-Stamp", f"g6p204-{runs['n']}"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        try:
            out = json.loads(r.stdout)
        except ValueError:
            raise SystemExit(f"launch path failed: {r.stdout[-800:]} {r.stderr[-800:]}")
        tr = out.get("texture_replace") or ""
        rows = []
        if tr and Path(tr).is_file():
            for line in Path(tr).read_text(encoding="utf-8").splitlines():
                if line.startswith("tex "):
                    f = line.split(" ", 10)   # tex fmt w h hash scale mode xform size mod src
                    rows.append({"w": int(f[2]), "hash": f[4], "scale": int(f[5]), "mod": f[9], "src": f[10]})
        out["rows"] = rows
        return out

    def png(im):
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()

    pics = {}
    for e, key in ((E1, "e1"), (E2, "e2")):
        p = src / f"{key}.orig.png"
        r = mods("texture-export", e, str(p))
        if r.get("result") != "ok":
            raise SystemExit(f"texture-export {e}: {r}")
        pics[key] = Image.open(p).convert("RGBA")
    e2_inverted = Image.merge("RGBA", [*(c.point(lambda v: 255 - v) for c in pics["e2"].split()[:3]),
                                       pics["e2"].split()[3]])

    def make(mid, overrides, files):
        d = src / mid
        (d / "pics").mkdir(parents=True)
        for rel, data in files.items():
            (d / rel).write_bytes(data)
        (d / "mod.json").write_text(json.dumps({
            "format": 1, "id": mid, "name": f"G6-P204 test {mid}", "version": "1.0.0",
            "description": "private synthetic test mod (game-derived; do not distribute)",
            "target": {"title_id": "5841123F", "releases": RELEASES, "min_port_version": "0.33.0"},
            "overrides": overrides}, indent=1) + "\n", encoding="utf-8")
        return d

    A = make("g6p204.hires-a", [{"type": "texture", "entry": E1, "hires": "pics/e1.png"},
                                {"type": "texture", "entry": E2, "hires": "pics/e2.png"}],
             {"pics/e1.png": tg_grid(pics["e1"]), "pics/e2.png": png(pics["e2"].resize((256, 256)))})
    B = make("g6p204.hires-b", [{"type": "texture", "entry": E1, "hires": "pics/e1.png"}],
             {"pics/e1.png": png(pics["e1"].resize((2048, 2048), Image.NEAREST))})
    S = make("g6p204.same", [{"type": "texture", "entry": E2, "image": "pics/e2.png"}],
             {"pics/e2.png": png(e2_inverted)})

    # 1. install + enable
    for d in (A, B):
        r = mods("import", str(d), "--enable")
        check(f"install + enable {d.name}", r.get("result") == "ok", r)
    o = launch()
    top = o.get("active", [None])[0]
    win1 = {r["w"]: r for r in o["rows"]}
    check("launch: a manifest with 2 larger textures is handed over; identification log off",
          o.get("result") == "ok" and o.get("hires") == 2 and len(o["rows"]) == 2 and not o.get("log")
          and (o.get("texture_replace") or "").endswith("texture_replace.txt"), o)
    check("priority: the upper mod wins the shared entry; the other entry comes from the mod that has it",
          win1.get(1024, {}).get("mod") == top and win1.get(128, {}).get("mod") == A.name
          and win1.get(1024, {}).get("scale") == 2, (top, win1))
    # 2. reorder
    other = B.name if top == A.name else A.name
    mods("move", other, "top")
    o = launch()
    win2 = {r["w"]: r for r in o["rows"]}
    check("priority: moving the other mod to the top makes it win the shared entry",
          o.get("active", [None])[0] == other and win2.get(1024, {}).get("mod") == other
          and win2.get(1024, {}).get("hash") == win1.get(1024, {}).get("hash"), win2)
    # 3. an exact-size override above
    r = mods("import", str(S), "--enable")
    mods("move", S.name, "top")
    o = launch()
    lst = mods("list")
    a_row = next((m for m in lst.get("mods", []) if m.get("id") == A.name), {})
    check("a higher exact-size override covers the lower larger picture of the same entry (reported)",
          o.get("hires") == 1 and {r["w"] for r in o["rows"]} == {1024} and o.get("ranges", 0) > 0
          and any(s for s in (a_row.get("shadowed") or [])), (o.get("hires"), o["rows"], a_row.get("shadowed")))
    # 4. the exact-size override below: matched against the bytes it produced
    mods("move", S.name, "bottom")
    o = launch()
    e2 = next((r for r in o["rows"] if r["w"] == 128), {})
    check("below it, the larger picture is drawn on the overridden bytes (a new identity)",
          o.get("hires") == 2 and e2.get("mod") == A.name and e2.get("hash")
          and e2.get("hash") != win1.get(128, {}).get("hash") and o.get("ranges", 0) > 0, (e2, win1.get(128)))
    # 5. only the same-size mod
    for d in (A, B):
        mods("disable", d.name)
    o = launch()
    check("a same-size-only mod still applies; larger textures off: no manifest, R3HD_TEXTURE_REPLACE unset",
          o.get("result") == "ok" and o.get("active") == [S.name] and o.get("ranges", 0) > 0 and not o.get("hires")
          and not o.get("texture_replace") and not (cache / "texture_replace.txt").exists(), o)
    # 6. re-enable, then remove everything
    mods("enable", A.name)
    o = launch()
    check("re-enabling a larger-texture mod hands a manifest over again", o.get("hires") == 2 and o["rows"], o)
    for d in (A, B, S):
        r = mods("remove", d.name)
        check(f"remove {d.name}", r.get("result") == "ok", r)
    o = launch()
    lst = mods("list")
    check("after removal: no mods, no manifest, R3HD_TEXTURE_REPLACE unset",
          not lst.get("mods") and not o.get("active") and not o.get("texture_replace")
          and not (cache / "texture_replace.txt").exists(), (lst.get("mods"), o))
    print(f"G6P204_MOD_WORKFLOW {'PASS' if failures == 0 else 'FAIL'} pass={checks - failures} fail={failures} "
          f"python={Path(a.python).name} tools={a.tools}")
    return 1 if failures else 0


def tg_grid(im):
    """A 2x picture with a magenta grid on its opaque texels (as tools/g6p202_make_test_mods.py draws)."""
    sys.path.insert(0, str(ROOT / "tools"))
    import g6p202_make_test_mods as mk
    return mk.picture(im, 2, True)


if __name__ == "__main__":
    sys.exit(main())
