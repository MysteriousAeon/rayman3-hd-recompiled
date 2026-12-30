#!/usr/bin/env python3
"""G6-P259 (D-484): a mod's own subtitle times, new lines and removed lines, seen in the running game (hidden, HD+).

usage: g6p259_subtitle_game.py run TAG | judge TAG

menu10: three SubRip lines take the place of the game's eight. Four pictures are taken where exactly one of "the game's" and "the
mod's" shows a line, so a mod that did nothing, or only changed words, fails every one of them. intro: the game has no subtitle for it;
two lines are added. The words are this tool's own. Built with r3hd_modkit.py's functions, so the whole way from a .srt file is tested.
Mods, plans, pictures and logs are game-derived: private/ only."""
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m12_save_entry as m12  # noqa: E402
import m35_sub_game as m35  # noqa: E402
import r3hd_modkit as kit  # noqa: E402
import r3hd_mods as rm  # noqa: E402
from r3hd_profile_env import profile_env  # noqa: E402

WORK = m12.ROOT / "private" / "work" / "g6p259_subs"
GAME = m12.ROOT / "private" / "extracted" / "5841123F"
SRT = {"menu10": "1\n00:00:02,500 --> 00:00:12,000\nThe first line has\na time of its own.\n\n"
                 "2\n00:00:21,500 --> 00:00:29,400\nThe second one fills a gap.\n\n3\n00:01:10,000 --> 00:01:15,000\nThe third is late.\n",
       "intro": "1\n00:00:03,000 --> 00:00:09,500\nThis movie never had\na subtitle before.\n\n2\n00:00:16,500 --> 00:00:24,000\nNow it has two.\n"}
OTTO = ["wait 6", "frame own", "wait 11.5", "frame games", "wait 5.5", "frame gap", "wait 31", "frame games_2", "wait 3"]
MENU10 = (False, True, False, True)    # a line of the game at about 6, 18, 26 and 57 s (a picture takes a second or so); the mod's are the other way round
INTRO_STEPS = ["wait 5", "frame one", "wait 7", "frame between", "wait 5.5", "frame two", "wait 3"]
INTRO = (True, False, True)            # the mod's lines at about 5, 13 and 20 s


def build(home: Path) -> Path:
    sub = rm.parse_vs_sub((GAME / rm.SUB_FILE).read_bytes())
    changes = [o for movie, text in SRT.items() for o in kit.subtitle_overrides(sub, movie, "en", kit.read_srt(text.encode("utf-8")))]
    package = home / "package"
    package.mkdir(parents=True)
    paths = {"home": None, "game": GAME, "mods": home / "mods", "cache": home / "cache"}
    (package / "mod.json").write_text(json.dumps({
        "format": rm.FORMAT, "id": "g6p259.subtitles", "name": "Subtitle test", "version": "1.0.0", "description": "Own times and lines.",
        "target": {"title_id": rm.TITLE_ID, "releases": rm.release_ids(paths), "min_port_version": "0.0.1"}, "overrides": changes}, indent=1),
        encoding="utf-8")
    rm.cmd_import(paths, package, enable=True)
    return Path(rm.resolve_all(paths, write_plan=paths["cache"])["plan"])


def run(tag: str) -> int:
    home = WORK / tag
    if home.exists():
        raise SystemExit(f"exists: {home}")
    plan = build(home)
    os.environ.update(profile_env("hdplus"))
    otto = m35.OTTO.read_text(encoding="utf-8").splitlines()
    until = next(i for i, ln in enumerate(otto) if ln.startswith("log VIDEOS"))
    steps = home / "otto.txt"
    steps.write_text("\n".join([ln for ln in otto[:until + 1] if not ln.startswith("frame")] + OTTO) + "\n", encoding="ascii")
    for case, p in (("off", None), ("mod", plan)):
        m35.one_run(f"g6p259s_{tag}_{case}", steps, m35.ENTRY, p, load=True)
    # The gallery's first movie is the intro. (After "New Game" on a new profile the game's own Subtitles option is still off.)
    right = otto.index("axis 300 32767")
    steps = home / "intro.txt"
    steps.write_text("\n".join([ln for ln in otto[:right] + otto[right + 4:until] if not ln.startswith("frame")]
                               + [otto[until].replace("menu10", "intro"), *INTRO_STEPS]) + "\n", encoding="ascii")
    for case, p in (("intro_off", None), ("intro", plan)):
        m35.one_run(f"g6p259s_{tag}_{case}", steps, m35.ENTRY, p, load=True)
    return judge(tag)


def judge(tag: str) -> int:
    results, looks = [], WORK / tag / "pictures"
    shutil.rmtree(looks, ignore_errors=True)
    looks.mkdir(parents=True)

    def check(ok, label):
        results.append(bool(ok))
        print("PASS" if ok else "FAIL", label)
    for case, want in (("off", MENU10), ("mod", tuple(not x for x in MENU10)), ("intro_off", (False,) * 3), ("intro", INTRO)):
        run_ = f"g6p259s_{tag}_{case}"
        pictures = m35.frames(run_)
        ink = [m35.banner_ink(p) for p in pictures]
        check(tuple(map(m35.has_subtitle, ink)) == want, f"{case}: a subtitle at the pictures {want}, seen {ink}")
        log = "\n".join(p.read_text(errors="replace") for p in (m12.RUNS / run_).glob("runtime*.log"))
        check(("M33 mods state=active" in log and "file=VS.sub" in log) == (case in ("mod", "intro")), f"{case}: the plan {'is' if case in ('mod', 'intro') else 'is not'} used")
        from PIL import Image
        for i, p in enumerate(pictures):
            Image.open(p).convert("RGB").resize((640, 360)).save(looks / f"{case}_{i}.png")
    print(f"G6P259_SUBTITLES {'PASS' if all(results) and len(results) == 8 else 'FAIL'} {sum(results)}/{len(results)}")
    return 0 if all(results) and len(results) == 8 else 1


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("run", "judge") or not m12.NAME_RE.fullmatch(sys.argv[2]):
        raise SystemExit(__doc__)
    sys.exit((run if sys.argv[1] == "run" else judge)(sys.argv[2]))
