#!/usr/bin/env python3
"""G6-P283 (D-512): the [performance] part of the support report, from synthetic logs in a temporary folder."""
from __future__ import annotations
import re
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import r3hd_installer as eng  # noqa: E402

checks = failures = 0


def check(ok: bool, label: str, detail: object = "") -> None:
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print(f"FAIL {label}  {detail}")


HEAD = "[2026-12-25 02:00:00.000] [info] [gpu] [t1] "


def load(pictures: int, each: float, gpu: float, card: int = 0, other: int = 0, memory: int = 0, budget: int = 0) -> str:
    return (f"{HEAD}R3HD load pictures={pictures} each_ms={each:.2f} wanted_ms=16.67 gpu_ms={gpu:.2f} seconds=10 slow_card={card} "
            f"slow_other={other} memory_mb={memory} budget_mb={budget}\n")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="g6p283_") as tmp:
        folder = Path(tmp)
        check(eng.performance_lines(folder) == [], "no log: nothing is said")
        log = folder / "runtime.log"
        log.write_text(HEAD + "something else\n", encoding="utf-8")
        check(eng.performance_lines(folder) == [], "an older version's log: nothing is said")
        log.write_text(load(600, 16.67, 5.0, memory=700, budget=8000), encoding="utf-8")
        text = "\n".join(eng.performance_lines(folder))
        check("pictures_per_second: 60.0 on average, 60.0 in the slowest ten seconds; wanted 60" in text, "an even run", text)
        check("slow_seconds: 0\n" in text and "graphics_memory_mb: 700 at most; 8000 offered" in text, "nothing was slow", text)
        check("resolution_changes" not in text, "no change, no line")
        (folder / "runtime.1.log").write_text(load(300, 33.33, 31.0, card=9, memory=1500, budget=1600), encoding="utf-8")
        log.write_text(f"{HEAD}R3HD rescale frame=9 from=6x6 to=3x3 halves asked=3x3 retreat=0\n" + load(600, 16.67, 8.0, other=1)
                       + load(0, 0, 0) + HEAD + "R3HD load pictures=broken\n", encoding="utf-8")
        text = "\n".join(eng.performance_lines(folder))
        check("45.0 on average, 30.0 in the slowest" in text, "rotated logs count; broken lines do not", text)
        check("slow_seconds: 10 (9 because of the graphics card, 1 for another reason" in text, "the reasons are told apart", text)
        check("graphics_card_ms: 15.67 for a picture, 31.00 in the heaviest" in text, "the card's time", text)
        check("resolution_changes: 1, the last ones to 1920x1080" in text, "changes of the resolution", text)
        check(str(folder) not in text, "no path in it")
        log.write_text(load(600, 16.67, 0), encoding="utf-8")
        (folder / "runtime.1.log").unlink()
        text = "\n".join(eng.performance_lines(folder))
        check("graphics_card_ms" not in text and "graphics_memory_mb" not in text, "what is not known is left out", text)
        # G6-P297: what worked in the session, and the reader of the one report file of a device test
        check(eng.played_lines(folder) == [], "nothing about levels, saves, sound or buttons: nothing is said")
        opened = "".join(f"{HEAD}M2 vfs_open path=D:\\GamedataBIN\\{n}.lvl result={r}\n" for n, r in (
            ("fix", "00000000"), ("menu_00\\menu_00", "00000000"), ("intro_10\\transit", "00000000"), ("intro_10\\intro_10", "00000000"),
            ("intro_15\\intro_15", "C0000034")))
        log.write_text(opened + f"{HEAD}M20 save commit result=ok size=1\n{HEAD}M4 audio_output frames=4096 nonzero=0 channels=2\n"
                       f"{HEAD}M4 audio_output frames=8192 nonzero=12 channels=2\n{HEAD}R3HD input first=01000 seen=01000\n"
                       f"{HEAD}R3HD input first=20010 seen=21010\n{HEAD}M6 content api=XamContentClose caller=8210419C arg3=1 result=00000000\n"
                       f"{HEAD}M6 content api=XamContentClose caller=820E07F0 arg3=1 result=00000000\n" + load(600, 16.67, 5.0), encoding="utf-8")
        text = "\n".join(eng.played_lines(folder))
        check(text == "\n[played]\nlevels: 2 opened, menu_00, intro_10\nsaves: 1 written\nloads: 1 saved games loaded\nsound: sent\nbuttons: 3 different ones", "levels, saves, sound, buttons", text)
        sys.path.insert(0, str(TOOLS / "portability"))
        import read_report
        report = f"{eng.PRODUCT} support report (format 1)\nversion: 1\nclean_exit: True\ncrash_record: False\ngpu_adapter: Card\n" + text + "\n" + "\n".join(
            eng.performance_lines(folder))
        rows = {what: state for state, what, _ in read_report.read_desktop(report)}
        check([w for w, s in rows.items() if s == "PASS"] == ["graphics driver", "play in a level", "speed", "sound was sent", "controller buttons arrived",
                                                              "saved", "a saved game was loaded", "closed in order", "no crash"] and "FAIL" not in rows.values(), "the reader agrees", rows)
        two = report + "\n" + report.replace("\nloads: 1 saved games loaded", "").replace("clean_exit: True", "clean_exit: False") + "\n"
        rows = {what: (state, said) for state, what, said in read_report.read_sessions(two)}
        check(rows["sessions"][1] == "2" and rows["a saved game was loaded"][0] == "PASS" and rows["closed in order"] == ("FAIL", "False")
              and {w: v[0] for w, v in rows.items() if w != "sessions"} == {w: s for s, w, _ in read_report.read_desktop(report)} | {"closed in order": "FAIL"},
              "two sessions in one file", rows)
        bad = {what: state for state, what, _ in read_report.read_desktop(report.replace("1 written", "0 written, 1 FAILED (x)").replace("crash_record: False", "crash_record: True"))}
        check([w for w, s in bad.items() if s == "FAIL"] == ["saved", "no crash"], "a failed save and a crash are said", bad)
        console = ("R3HD_SWITCH_MEMORY program_mb=3282 of_mb=3285 own_use_mb=1318 own_peak_mb={} own_room_mb=3214 pool_mb=3285 pool_taken_mb=3282 pool_peak_mb=0 view={}\n"
                   "x | fallos/s: lectura emulada {}, manejador SDK 40\nvfs_open path=D:\\GamedataBIN\\menumap\\menumap.lvl result=00000000\n")
        states = lambda *v: {what: state for state, what, _ in read_report.read(console.format(*v))}   # noqa: E731
        good, slow, full = states(1320, "code", 300), states(1320, "mirrors", 90000), states(3200, "code", 300)
        check((good["memory the game asked for"], good["watched memory"], "memory" in good) == ("PASS", "PASS", False), "a console's memory, all of it taken at the start", good)
        check((slow["watched memory"], full["memory the game asked for"]) == ("FAIL", "FAIL"), "slow reads and a full memory are said", (slow, full))
        check(good["play in a level"] != "PASS", "the menu's map is no level", good)
        size = "R3HD rescale frame=9 from={}x{} to={}x{} halves asked=1x1 retreat={} created_ms=1.0 total_ms=900.0 frame_ms=1 gpu_ms=1\n"
        note = "R3HD_DEVICE start={} seconds=9 own_mb=900 own_peak_mb=1100 phone_mb=7200 phone_free_mb=2500 phone_low={} heat={} battery=80 front=1 screen_controls=1 touched={} controllers=0\n"
        phone = ("device Samsung SM-S911B, qcom, Android 16 (36)\n" + note.format(1, 0, 1, "A,START,camera,stick") + note.format(2, 0, 0, "-") + size.format(2, 2, 1, 1, 0)
                 + size.format(1, 1, 2, 2, 0) + load(600, 16.67, 5.0) + "M6 content api=XamContentClose caller=820E07F0 arg3=1 result=00000000\n")
        rows = {what: state for state, what, _ in read_report.read(phone)}
        wanted = ("memory of the device", "heat of the device", "controls on the screen", "a saved game was loaded", "the size of the picture changed while the game ran",
                  "left and came back, or started again")
        check(all(rows[w] == "PASS" for w in wanted) and "memory" not in rows and "first check of the console" not in rows, "a phone's report", rows)
        rows = {what: state for state, what, _ in read_report.read(note.format(1, 1, 3, "A") + size.format(2, 2, 1, 1, 1))}
        check([rows[w] for w in wanted] == ["FAIL", "FAIL", "FAIL", "----", "FAIL", "----"], "a phone's faults are said", rows)
        clock = lambda gpu: {w: s for s, w, _ in read_report.read(f"relojes: CPU 1020.0 MHz, GPU {gpu} MHz, memoria 1331.2 MHz, SoC 51.0 C\n")}["normal clocks"]   # noqa: E731
        check((clock("460.8"), clock("921.6")) == ("PASS", "FAIL"), "an overclocked console is said")
    patch = (TOOLS / "g6p243_live_scale_patch.py").read_text(encoding="utf-8")
    written = set(re.findall(r"(\w+)=\{", patch[patch.index("R3HD load pictures="):patch.index("budget_mb={}") + 12]))
    check(written == {"pictures", "each_ms", "wanted_ms", "gpu_ms", "seconds", "slow_card", "slow_other", "memory_mb", "budget_mb"},
          "the renderer writes the names the report reads", written)
    print(f"G6P283 PERFORMANCE REPORT {'PASS' if not failures else 'FAIL'}: {checks - failures}/{checks}")
    return failures != 0


if __name__ == "__main__":
    sys.exit(main())
