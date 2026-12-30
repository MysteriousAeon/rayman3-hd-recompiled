#!/usr/bin/env python3
"""G6-P259 (D-482): do larger textures stay inside what a small or crowded graphics card leaves them, in the running game?

  g6p259_texture_room_check.py run [CASE ...]    hidden runs, HD+, no input, one after the other (about 105 s each)
  g6p259_texture_room_check.py judge             the table again, from the logs
  g6p259_texture_room_check.py selftest          the judge on made-up logs; no game

The pictures are made here (one colour each, BC1 or BC3 with all levels), four or eight times the size of the textures of one level. The card is made up with
R3HD_TEXREPL_TEST_CARD_MB, which the renderer reads in hidden runs only; the pictures themselves are real.
"""
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_mods as rm  # noqa: E402
import r3hd_texpack as pack  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GAME, WORK, RUNS = ROOT / "private/extracted/5841123F", ROOT / "private/work/g6p259_texroom", ROOT / "private/work/m6_runs"
LEVEL, SECONDS, PICTURES_MB = "wood_10", 100, 200   # statistics come every 3600 frames: two of them in this time
# name: (made-up card, most MB the pictures may hold at the end). The rule (RoomGuard, LimitBudget): a quarter of the card found at the start for the whole
# run, and at every moment seven eighths of what the card has left. Pictures the game is drawing are never taken away while they are on the screen, so when the
# card shrinks below them ("shrinks"), only the unused ones have to go: some dropped, less held than before.
CASES = {
    "card_as_it_is": (None, 1024),
    "small_512": ("512", 128),
    "tiny_64": ("64", 16),
    "shrinks": ("4096,30,128", None),
    "grows": ("256,30,4096", 64),      # the quarter of the start stays
}


def dds(w: int, h: int, fmt: str, colour: int) -> bytes:
    """One colour with all its levels; `colour` is 16-bit RGB 5:6:5."""
    block = struct.pack("<HHI", colour, colour, 0)
    if fmt == "DXT5":
        block = b"\xff\xff" + bytes(6) + block
    levels, body = 1, []
    a, b = w, h
    while True:
        body.append(block * (max(1, (a + 3) // 4) * max(1, (b + 3) // 4)))
        if a == b == 1:
            break
        a, b, levels = max(1, a // 2), max(1, b // 2), levels + 1
    head = struct.pack("<4s7I44x2I4s5I4I4x", b"DDS ", 124, 0xA1007, h, w, len(body[0]), 0, levels, 32, 4, fmt.encode(), 0, 0, 0, 0, 0,
                       0x401008, 0, 0, 0)
    return head + b"".join(body)


def build(paths) -> dict:
    """The pack for the largest textures of the level; about PICTURES_MB of pictures."""
    mod = WORK / "package"
    found, _ = pack.scan(GAME, [b.stem for b in rm.all_bundles(GAME) if rm.bundle_level_file(b).stem.lower() == LEVEL])
    rows = sorted((v for versions in found.values() for v in versions.values()), key=lambda v: -v["w"] * v["h"])
    mod.mkdir(parents=True)
    total, overrides = 0, []
    for i, v in enumerate(rows):
        scale = next((s for s in (8, 4, 2) if max(v["w"], v["h"]) * s <= 2048), 0)
        if not scale or total > PICTURES_MB << 20:
            continue
        data = dds(v["w"] * scale, v["h"] * scale, v["fmt"], (i * 2654435761 >> 8) & 0xFFFF)
        (mod / f"p{i}.dds").write_bytes(data)
        total += len(data)
        overrides.append({"type": "texture", "entry": v["entry"], "bundles": v["bundles"], "hires": f"p{i}.dds"})
    (mod / "mod.json").write_text(json.dumps({
        "format": rm.FORMAT, "id": "g6p259.texroom", "name": "texture room", "version": "1.0.0", "description": "one colour pictures",
        "target": {"title_id": rm.TITLE_ID, "releases": rm.release_ids(paths), "min_port_version": "0.0.1"}, "overrides": overrides}), encoding="utf-8")
    rm.cmd_import(paths, mod, enable=True)
    return {"pictures": len(overrides), "mb": round(total / (1 << 20), 1)}


def judge(text: str, limit_mb, exit_code: int) -> dict:
    stats = re.findall(r"G6P202 stats (.*)", text[max(0, text.rfind("G6P202 room_mb=")):])   # only what was counted after the last change says anything
    last = dict(re.findall(r"(\w+)=([\d.]+)", stats[-1])) if stats else {}
    rooms = [tuple(map(int, r)) for r in re.findall(r"G6P202 room_mb=(\d+) was_mb=(\d+) card_mb=(\d+) card_used_mb=\d+ pictures_mb=(\d+)", text)]
    r = {"exit": exit_code, "rooms": rooms, "resident_mb": float(last.get("resident_mb", -1)), "peak_mb": float(last.get("peak_mb", -1)),
         **{k: int(last.get(k, -1)) for k in ("matched", "ready", "failed", "refused_budget", "evicted")}}
    r["ok"] = exit_code == 0 and r["ready"] > 0 and r["failed"] == 0 and (
        0 <= r["resident_mb"] <= limit_mb if limit_mb else bool(rooms) and r["evicted"] > 0 and 0 <= r["resident_mb"] < rooms[-1][3])
    return r


def run(case: str) -> dict:
    from r3hd_profile_env import profile_env
    card, limit = CASES[case]
    paths = {"home": None, "game": GAME, "mods": WORK / "mods", "cache": WORK / "cache"}
    if not (WORK / "pack.json").is_file():
        (WORK / "pack.json").write_text(json.dumps(build(paths)), encoding="utf-8")
    name = next(n for n in (f"g6p259tr_{case}_{i}" for i in range(1, 100)) if not (RUNS / n).exists())
    if "r3hd.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq r3hd.exe", "/NH"], capture_output=True, text=True).stdout:
        raise SystemExit("another r3hd.exe is running")
    plan = rm.resolve_all(paths, write_plan=paths["cache"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("R3HD_")}
    env.update(profile_env("hdplus"), R3HD_MODS_PLAN=str(paths["cache"] / rm.PLAN_NAME), R3HD_TEXTURE_REPLACE=str(plan["texture_replace"]), R3HD_TEXTURE_REPLACE_LOG="1")
    if card:
        env["R3HD_TEXREPL_TEST_CARD_MB"] = card
    steps = WORK / f"{name}.steps.txt"
    steps.write_text(f"wait {SECONDS - 6}\n", encoding="ascii")
    with (WORK / f"{name}.driver.log").open("w") as log:
        code = subprocess.run([sys.executable, str(ROOT / "tools/m9_license_run.py"), name, str(steps), "--license-mask", "1", "--seconds", str(SECONDS), "--play",
                               "--test-level", LEVEL, "--user-root", name], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=SECONDS + 200).returncode
    text = "\n".join(p.read_text(errors="replace") for p in (RUNS / name).glob("runtime*.log"))
    return {"case": case, "run": name, "limit_mb": limit, **judge(text, limit, code)}


def show(r: dict):
    print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['case']:14} at the end {r['resident_mb']:6.1f} MB, allowed {r['limit_mb'] or 'what is on the screen'}, most {r['peak_mb']:.1f}, ready {r['ready']}, "
          f"not fitting {r['refused_budget']}, dropped {r['evicted']}, failed {r['failed']}, room {[(a, b) for a, b, _c, _d in r['rooms']]}", flush=True)


def selftest() -> int:
    line = "G6P202 stats hashed=9 hash_us=1 matched=5 ready={} failed={} refused_budget=2 evicted=1 resident_mb={} budget_mb=1024 peak_mb=20.0 prep_ms=1 detached=0 retried=0\n"
    room = "G6P202 room_mb=128 was_mb=1024 card_mb=512 card_used_mb=30 pictures_mb=100\n"
    checks = [judge(room + line.format(3, 0, 100.0), 128, 0)["ok"], judge(room, 128, 0)["ok"] is False, judge(line.format(3, 0, 128.1), 128, 0)["ok"] is False,
              judge(line.format(3, 1, 1.0), 128, 0)["ok"] is False, judge(line.format(0, 0, 0.0), 128, 0)["ok"] is False, judge(line.format(3, 0, 1.0), 128, 3)["ok"] is False,
              judge(line.format(9, 0, 900.0) + line.format(9, 0, 100.0), 128, 0)["ok"], judge(line.format(3, 0, 1.0) + room, 128, 0)["ok"] is False, judge(room + line.format(3, 0, 90.0), None, 0)["ok"], judge(room + line.format(3, 0, 100.0), None, 0)["ok"] is False,
              judge(room + line.format(3, 0, 90.0).replace("evicted=1", "evicted=0"), None, 0)["ok"] is False, judge(room, 1, 0)["rooms"] == [(128, 1024, 512, 100)],
              len(dds(16, 8, "DXT1", 1)) == 128 + 8 * (8 + 2 + 1 + 1 + 1), len(dds(16, 8, "DXT5", 1)) == 128 + 16 * (8 + 2 + 1 + 1 + 1)]
    print(f"G6P259_TEXROOM_SELFTEST {'PASS' if all(checks) else 'FAIL'} {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


def main() -> int:
    what, only = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if what == "selftest":
        return selftest()
    if what not in ("run", "judge") or set(only) - set(CASES):
        raise SystemExit(__doc__)
    result = WORK / "result.json"
    rows = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
    if what == "run":
        for case in only or CASES:
            WORK.mkdir(parents=True, exist_ok=True)
            rows[case] = run(case)
            show(rows[case])
            result.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    else:
        for r in rows.values():
            text = "\n".join(p.read_text(errors="replace") for p in (RUNS / r["run"]).glob("runtime*.log"))
            r["limit_mb"] = CASES[r["case"]][1]
            r.update(judge(text, r["limit_mb"], r["exit"]))
            show(r)
    ok = bool(rows) and all(r["ok"] for r in rows.values())
    print(f"G6P259_TEXROOM {'PASS' if ok else 'FAIL'} {sum(r['ok'] for r in rows.values())}/{len(rows)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
