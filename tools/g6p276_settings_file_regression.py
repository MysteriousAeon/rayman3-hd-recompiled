#!/usr/bin/env python3
"""G6-P276 (D-505): the launcher's "Settings as a file" on a private desktop that no one sees, with synthetic homes: save, use,
a file of another version, another kind of file; English and Turkish. The engine's own checks are in r3hd_installer.py selftest."""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import m43_regression as m  # noqa: E402

fails, count = [], 0


def check(ok, what):
    global count
    count += 1
    if not ok:
        fails.append(what)


with tempfile.TemporaryDirectory() as td:
    t = Path(td)
    (t / "releases.json").write_text("[]")
    home, other = m.m30.make_home(t, "home"), m.m30.make_home(t, "other")
    read = lambda h: json.loads((h / "settings.json").read_text("utf-8"))
    file = t / "my settings.json"
    data = read(home)
    data["preferences"] = dict(data.get("preferences", {}), brightness="120")
    (home / "settings.json").write_text(json.dumps(data), "utf-8")
    code, _, d, log, out = m.observed_run(m.LAUNCHER, home, t, "save", [[f"mod settingsfile save {file}"], ["page advanced", "dump a", "shot a"]])
    check(code == 0 and json.loads(file.read_text("utf-8"))["settings"] == read(home), "the saved file holds the settings")
    code, *_ = m.observed_run(m.LAUNCHER, other, t, "use", [[f"mod settingsfile use {file}"]])
    check(code == 0 and read(other)["preferences"].get("brightness") == "120", "another installation takes them")
    check((other / "settings.json.before-import").is_file(), "its own settings are kept beside them")
    before = (other / "settings.json").read_bytes()
    file.write_text("{}", "utf-8")
    code, _, _, log, _ = m.observed_run(m.LAUNCHER, other, t, "bad", [[f"mod settingsfile use {file}"], ["dump a"]])
    check((other / "settings.json").read_bytes() == before, "another kind of file changes nothing")
    if len(sys.argv) > 1:
        from PIL import Image
        Image.open(out / "a.bmp").save(sys.argv[1])

source = (ROOT / "tools/launcher/r3hd_launcher.cpp").read_text("utf-8")
texts = json.loads((ROOT / "config/settings/ui_strings.json").read_text("utf-8"))
texts = texts.get("strings", texts)
for words in ("Settings as a f&ile...", "&Save my settings to a file...", "&Use settings from a file...", "Your settings were saved to the file."):
    check(f'L"{words}"' in source and texts[words]["tr"] != words, f"in both languages: {words}")

print(f"G6P276_SETTINGS_FILE_REGRESSION {'PASS' if not fails else 'FAIL'} {count - len(fails)}/{count}", *fails, sep="\n  ")
sys.exit(bool(fails))
