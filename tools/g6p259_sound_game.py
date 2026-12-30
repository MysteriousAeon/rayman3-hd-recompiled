#!/usr/bin/env python3
"""G6-P259 (D-487): effects and music of a mod, heard in the running game (hidden, HD+, no sound to a device).

usage: g6p259_sound_game.py run TAG [ENTRY] [ambience] | judge TAG [ambience]
ENTRY: a saved game of tools/m12_save_entry.py, default wood_10_human. "ambience" where no music plays while Rayman stands still.

Every piece of music of the level becomes one second of two tones, 500 Hz on the left and 800 Hz on the right; every ambience sound one
second of 1200 Hz. The recorded ten seconds must hold them, each on its side, without the pieces overlapping or leaving holes. In a run
without the mod they are weaker and come and go. The tones are made here; the plan and the recordings are game-derived: private/ only."""
import array
import json
import math
import os
import struct
import sys
from operator import mul
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m12_save_entry as m12  # noqa: E402
import m35_sub_game as m35  # noqa: E402
import r3hd_media as media  # noqa: E402
import r3hd_mods as rm  # noqa: E402
from r3hd_profile_env import profile_env  # noqa: E402

WORK = m12.ROOT / "private" / "work" / "g6p259_sounds"
GAME = m12.ROOT / "private" / "extracted" / "5841123F"
RATE, LEFT, RIGHT, AROUND = 22050, 500, 800, 1200


def tone(*hz) -> bytes:
    rows = [struct.pack(f"<{len(hz)}h", *(int(6000 * math.sin(2 * math.pi * f * i / RATE)) for f in hz)) for i in range(RATE)]
    data, block = b"".join(rows), 2 * len(hz)
    body = b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, len(hz), RATE, RATE * block, block, 16) + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def build(home: Path, level: str) -> Path:
    package = home / "package"
    package.mkdir(parents=True)
    (package / "music.wav").write_bytes(tone(LEFT, RIGHT))
    (package / "around.wav").write_bytes(tone(AROUND))
    rows = [r for r in media.list_sounds(GAME, "") if level in [x.lower() for x in r["levels"]] and r["name"][0] in "MA"]
    paths = {"home": None, "game": GAME, "mods": home / "mods", "cache": home / "cache"}
    (package / "mod.json").write_text(json.dumps({
        "format": rm.FORMAT, "id": "g6p259.sounds", "name": "Sound test", "version": "1.0.0", "description": "Tones.",
        "target": {"title_id": rm.TITLE_ID, "releases": rm.release_ids(paths), "min_port_version": "0.0.1"},
        "overrides": [{"type": "sound", "name": r["name"], "sound": "music.wav" if r["name"][0] == "M" else "around.wav"} for r in rows]}), encoding="utf-8")
    rm.cmd_import(paths, package, enable=True)
    plan = rm.resolve_all(paths, write_plan=paths["cache"])
    print(f"{level}: {sum(r['name'][0] == 'M' for r in rows)} pieces of music, {sum(r['name'][0] == 'A' for r in rows)} ambience sounds,",
          plan["mods"][0]["sounds"], "placed")
    return Path(plan["plan"])


def strength(x, hz, size=2400, step=1200):
    """The strength of one tone in windows of 50 ms, every 25 ms (1.0 = full scale)."""
    turn = [(2 * math.pi * hz * i / 48000, (2 - 2 * math.cos(2 * math.pi * i / size)) / size) for i in range(size)]
    c, s = [math.cos(a) * w for a, w in turn], [math.sin(a) * w for a, w in turn]
    return [math.hypot(sum(map(mul, x[i:i + size], c)), sum(map(mul, x[i:i + size], s))) for i in range(0, len(x) - size, step)]


def share(values, over) -> float:
    return sum(v > over for v in values) / len(values)


def judge(tag: str, expect: str = "music") -> int:
    results, seen = [], {}

    def check(ok, label):
        results.append(bool(ok))
        print("PASS" if ok else "FAIL", label)
    for case in ("off", "mod"):
        run_ = f"g6p259a_{tag}_{case}"
        x = array.array("f", next((m12.RUNS / run_).rglob("audio.f32")).read_bytes())
        channels = len(x) // 480000
        seen[case] = {(side, hz): strength(x[side::channels], hz) for side in (0, 1) for hz in (LEFT, RIGHT, AROUND, 1000)}
        for k, v in seen[case].items():
            print(f"  {case} {'left ' if not k[0] else 'right'} {k[1]:5} Hz: middle {median(v):.4f}, heard {share(v, 0.01):.0%} of the time")
        log = "\n".join(p.read_text(errors="replace") for p in (m12.RUNS / run_).glob("runtime*.log"))
        check(("M33 mods state=active" in log) == (case == "mod") and "[critical]" not in log, f"{case}: the plan {'is' if case == 'mod' else 'is not'} used; no fault")
    m, off = seen["mod"], seen["off"]
    a, b = m[0, LEFT], m[1, RIGHT]
    if expect == "ambience":  # a place without music
        around = list(map(max, m[0, AROUND], m[1, AROUND]))
        check(share(around, 0.002) > 0.9 and median(around) > 4 * median(map(max, off[0, AROUND], off[1, AROUND])), "the ambience's tone is there nearly all the time")
        print(f"G6P259_SOUNDS {'PASS' if all(results) else 'FAIL'} {sum(results)}/{len(results)}")
        return 0 if all(results) else 1
    check(share(a, 0.01) > 0.9 and share(b, 0.01) > 0.9, "the music's tones are there nearly all the time")
    check(median(a) > 8 * median(m[1, LEFT]) and median(b) > 8 * median(m[0, RIGHT]), "left stays left and right stays right")
    # the game's own music has notes of these pitches too, only weaker and not without a pause
    check(median(a) > 4 * median(off[0, LEFT]) and median(b) > 4 * median(off[1, RIGHT]) and share(off[0, LEFT], 0.01) < 0.6 and share(off[1, RIGHT], 0.01) < 0.6,
          "without the mod they are not there like that")
    print(f"G6P259_SOUNDS {'PASS' if all(results) else 'FAIL'} {sum(results)}/{len(results)}")
    return 0 if all(results) else 1


def main() -> int:
    expect = sys.argv.pop() if sys.argv[-1] in ("music", "ambience") else "music"
    if len(sys.argv) == 3 and sys.argv[1] == "judge":
        return judge(sys.argv[2], expect)
    if len(sys.argv) not in (3, 4) or sys.argv[1] != "run" or not m12.NAME_RE.fullmatch(sys.argv[2]):
        raise SystemExit(__doc__)
    tag, entry = sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else "wood_10_human"
    home = WORK / tag
    if home.exists():
        raise SystemExit(f"exists: {home}")
    plan = build(home, m12.load_entry(entry)["level_key"])
    os.environ.update(profile_env("hdplus"))
    steps = home / "steps.txt"
    steps.write_text("wait 45\n", encoding="ascii")
    for case, p in (("off", None), ("mod", plan)):
        m35.one_run(f"g6p259a_{tag}_{case}", steps, entry, p, load=True, audio_after=75)
    return judge(tag, expect)


if __name__ == "__main__":
    sys.exit(main())
