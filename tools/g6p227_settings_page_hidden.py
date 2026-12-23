#!/usr/bin/env python3
"""G6-P227 (D-453): the settings page opened from the title's own Help & Options page, in a hidden game.

    python tools/g6p227_settings_page_hidden.py title|pause RUN
    python tools/g6p227_settings_page_hidden.py title RUN last|off

Runs tools/m12_save_entry.py scenario on the genuine save entry `intro_15_start` (hidden window, muted, scoped pad
input, no capture) with config/m12/settings_page_title.txt (title menu) or settings_page_pause.txt (pause menu in
intro_15). The guest's own A on "PC Settings" must open the page; the R3HD_LIVE_TEST file then moves through the page
(`nav:` words) and closes it with its Back; A on the same item opens it a second time; the title then goes on (Load
of intro_15, or the level resumed).

Scheduled pad input (m6input) is given to XamInputGetState directly and does not pass the host input gate, so no pad
input is sent while the page is open; the gate is judged by tools/r3hd_mouse_modes_game.py f4 (real keyboard / mouse
driver). Prints G6P227_SETTINGS_PAGE_HIDDEN PASS|FAIL; M21 / M22 / M23 are judged beside it.

D-454: `last` runs with R3HD_SETTINGS_MENU=last (the D-453 layout, PC Settings sixth; steps settings_page_title_last.txt)
and `off` with R3HD_SETTINGS_MENU=off (no entry: the title's page opened and left, no settings page; steps
settings_page_title_off.txt).
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = {"title": ("config/m12/settings_page_title.txt", "menumap,intro_15"),
         "pause": ("config/m12/settings_page_pause.txt", "menumap,intro_15")}
# (log marker, its occurrence, seconds after it, live test words)
PLAN = [("R3HD page open", 1, 2.0, "nav:down nav:down nav:next nav:previous"),
        ("R3HD page open", 1, 6.0, "nav:back"),
        ("R3HD page open", 2, 3.0, "nav:back")]


def main():
    variant = sys.argv[3] if len(sys.argv) == 4 else "top"
    if (len(sys.argv) not in (3, 4) or sys.argv[1] not in STEPS or not re.fullmatch(r"[A-Za-z0-9_]+", sys.argv[2])
            or variant not in ("top", "last", "off") or (variant != "top" and sys.argv[1] != "title")):
        raise SystemExit(__doc__)
    where, run = sys.argv[1], sys.argv[2]
    steps_file, expect = STEPS[where]
    if variant != "top":
        steps_file = f"config/m12/settings_page_title_{variant}.txt"
    work = ROOT / "private/work/g6p227"
    work.mkdir(parents=True, exist_ok=True)
    live = work / f"{run}.step"
    live.write_text("0 .\n", encoding="ascii")
    env = dict(os.environ, R3HD_LIVE_TEST=str(live))
    env.pop("R3HD_SETTINGS_MENU", None)
    if variant != "top":
        env["R3HD_SETTINGS_MENU"] = variant
    log = ROOT / f"private/work/m6_runs/{run}/runtime.log"
    out = work / f"{run}.out"
    p = subprocess.Popen([sys.executable, "tools/m12_save_entry.py", "scenario", "intro_15_start", run, "--steps",
                          steps_file, "--seconds", "420", "--expect", expect],
                         cwd=ROOT, env=env, stdout=out.open("w"), stderr=subprocess.STDOUT)

    def text():
        parts = sorted(log.parent.glob("runtime.*.log"), key=lambda q: -int(q.name.split(".")[1])) + [log]
        return "".join(q.read_text(encoding="utf-8", errors="replace") for q in parts if q.exists())

    seq = 0
    for marker, nth, delay, words in (PLAN if variant != "off" else []):
        seen = None
        while p.poll() is None:
            if text().count(marker) >= nth:
                seen = seen or time.monotonic()
                if time.monotonic() - seen >= delay:
                    break
            time.sleep(0.1)
        if p.poll() is not None:
            break
        seq += 1
        live.write_text(f"{seq} {words} .\n", encoding="ascii")
    p.wait()
    t, scenario = text(), out.read_text(errors="replace")
    facts = {
        "entry added": f"R3HD settings_menu=added place={variant}" in t,  # D-454: first item, opened without a cursor move
        "chosen twice by the guest's A": t.count("R3HD settings_menu=chosen asked=true") == 2,
        "opened twice from the menu": t.count("R3HD pcset source=menu") == 2 and t.count("R3HD page open") == 2,
        "closed twice by its Back": t.count("R3HD page act=back") == 2 and t.count("R3HD page close") == 2,
        "page navigation acted": t.count("R3HD page act=") == 6,
        "every live step taken": seq == len(PLAN),
        "scenario (loads, exit, save entry)": "M12_SCENARIO PASS" in scenario,
        "haptics suppressed": "M23 haptics policy=suppressed physical_pad_drivers=none" in t,
    }
    if variant == "off":
        facts = {
            "no entry": "R3HD settings_menu=off" in t and "R3HD settings_menu=added" not in t,
            "no page opened": "R3HD page open" not in t and "R3HD settings_menu=chosen" not in t,
            "scenario (loads, exit, save entry)": "M12_SCENARIO PASS" in scenario,
            "haptics suppressed": "M23 haptics policy=suppressed physical_pad_drivers=none" in t,
        }
    for name, ok in facts.items():
        print(f"{'PASS' if ok else 'FAIL'} {name}")
    m = re.search(r"M12_SCENARIO \S+ .*", scenario)
    print(m.group(0) if m else scenario[-300:])
    ok = all(facts.values())
    print(f"G6P227_SETTINGS_PAGE_HIDDEN {'PASS' if ok else 'FAIL'} where={where} menu={variant} run={run}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
