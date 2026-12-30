#!/usr/bin/env python3
"""G6-P284 (D-513): "For a slower computer": one step sets six choices; the profile and everything else stay, and nothing is
kept before Save. The launcher runs on a private desktop with a made-up home."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools/linux"))
import r3hd_settings as rs  # noqa: E402

CHOICES = {"render_scale": "1", "msaa": "off", "ultrawide": "off", "frame_gen": "off", "scale_when_slow": "on", "picture_scaling": "sharp"}
fails, count = [], 0


def check(ok, what):
    global count
    count += 1
    if not ok:
        fails.append(what)


reg = rs.load_registry()
for key, value in CHOICES.items():
    s = reg["settings"][key]
    values = [v if isinstance(v, str) else v["value"] for v in s["values"]]
    check(value in values and s["scope"] == "preference", f"{key}={value} exists and does not turn a profile into Custom")
check(reg["slower_computer"] == CHOICES, "the registry holds exactly these")
import r3hd_settings_gui as gui  # noqa: E402
rows = "\n".join(f"SETTING\t{k}\tdisplay\tpreference\tenhancement\t{k}\t\t\tx\tx\tx\nSLOWERPC\t{k}\t{v}" for k, v in CHOICES.items())
with tempfile.TemporaryDirectory() as td:
    model = gui.Model(td, rows + "\nSETTING\tother\tdisplay\tpreference\tenhancement\tother\t\t\ty\ty\ty\n")
    model.for_slower_computer()
    check(model.chosen == {**CHOICES, "other": "y"} and model.dirty, "the Linux window chooses the same and nothing else")
words = json.loads((ROOT / "config/settings/ui_strings.json").read_text("utf-8"))
words = words.get("strings", words)
check("These options will be chosen:" in words and "For a slo&wer computer..." in words, "in Turkish, too")
if os.name == "nt":
    import m43_regression as m
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        (t / "releases.json").write_text("[]")
        home = m.m30.make_home(t, "home")
        file = home / "settings.json"
        code, _, d, log, out = m.observed_run(m.LAUNCHER, home, t, "slower", [["page settings", "profile hdplus", "click save", "page advanced", "click slower", "dump a", "shot a"]])
        first = rs.resolve(reg, settings=rs.load_settings_file(file))["values"]
        check(code == 0 and all(w in json.dumps(d) + str(log) for w in ("These options will be chosen", "Picture Scaling: Sharp")), "it says what it will do")
        check(first["scale_when_slow"] == "off" and first["picture_scaling"] == "smooth", "nothing is kept before Save")
        code, _, d, log, out2 = m.observed_run(m.LAUNCHER, home, t, "slower2", [["page advanced", "click slower", "click save", "dump b"]])
        got = rs.resolve(reg, settings=rs.load_settings_file(file))
        check(code == 0 and all(got["values"][k] == v for k, v in CHOICES.items()), "Save keeps the six choices")
        check(got["preset"] == "hdplus", "the profile stays HD+")
        check({k for k, v in first.items() if got["values"][k] != v} <= set(CHOICES), "nothing else changes")
        if len(sys.argv) > 1:
            from PIL import Image
            Image.open(out / "a.bmp").save(sys.argv[1])
print(f"G6P284_SLOWER_COMPUTER_REGRESSION {'PASS' if not fails else 'FAIL'} {count - len(fails)}/{count}", *fails, sep="\n  ")
sys.exit(bool(fails))
