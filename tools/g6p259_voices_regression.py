#!/usr/bin/env python3
"""G6-P259: `r3hd_modkit.py voices` with tones made here, against the line names in the person's own game files (only read).
python tools/g6p259_voices_regression.py"""
import array
import json
import math
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_modkit as kit  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
bad = n = 0


def check(name, ok, seen=""):
    global bad, n
    n, bad = n + 1, bad + (not ok)
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"   {str(seen).encode('ascii', 'backslashreplace').decode()}"))


def wav(seconds=2.0, level=6000, lead=0.0, tail=0.0, rate=22050, channels=1, cut=32767):
    a = array.array("h", [0] * int(lead * rate))
    a.extend(max(-cut, min(cut, int(level * math.sin(i * 0.12)))) for i in range(int(seconds * rate)))
    a.extend([0] * int(tail * rate))
    data = array.array("h", [v for v in a for _ in range(channels)]).tobytes()
    body = b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * 2 * channels, 2 * channels, 16) + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def main():
    paths = {"game": ROOT / "private/extracted/5841123F", "home": None}
    rows = kit.mods.media.list_voices(paths["game"], "")
    pick = [r["line"] for r in rows if 1.5 < r["seconds"].get("en", 0) < 2.5][:12]
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        paths.update(root=t / "none/mods", mods=t / "none/mods", cache=t / "cache")
        mod, rec = t / "mod", t / "mod" / "recordings"
        (rec / "deep").mkdir(parents=True)
        sounds = [wav(), wav(level=60000), wav(level=600), wav(lead=0.8), wav(tail=1.5), wav(seconds=9), wav(), wav(level=8000)]
        for line, data in zip(pick, sounds):
            (rec / f"{line}.wav").write_bytes(data)
        (rec / f"{pick[8].lower()}.WAV").write_bytes(wav())
        (rec / f"{pick[9]}.wav").write_bytes(wav(channels=2))
        (rec / f"{pick[10]}.wav").write_bytes(wav(level=0))
        (rec / "deep" / f"{pick[0]}.wav").write_bytes(wav())
        (rec / "VD_Nobody_01.wav").write_bytes(wav())
        r = kit.voices(paths, rec, "en", mod / "voices.json")
        noted = {line: [x.split(": ", 1)[1] for x in r["notes"] if x.startswith(line + ".")] for line in pick}
        check("nine recordings work, one of them with a differently written name", r["good"] == 9 and r["files"] == 13, r)
        check("a name the game does not have is listed", r["unknown"] == ["VD_Nobody_01.wav"], r["unknown"])
        check("stereo, silence and a second file for a line are refused", len(r["refused"]) == 3 and "mono" in str(r["refused"]) and "no sound" in str(r["refused"])
              and "same line" in str(r["refused"]), r["refused"])
        check("good ordinary recordings get no remark", not (noted[pick[6]] or noted[pick[7]]), noted)
        check("cut-off peaks", any("cut off" in x for x in noted[pick[1]]), noted)
        check("only the cut one is called cut off", sum("cut off" in x for x in r["notes"]) == 1, r["notes"])
        check("much quieter than the others", any("20 dB quieter" in x for x in noted[pick[2]]), noted)
        check("silence at the start and at the end", "begins with 0.8 s of silence" in noted[pick[3]] and any("ends with 1.5" in x for x in noted[pick[4]]), noted)
        check("far longer than the game's", any("9.0 s, the game's is" in x for x in r["notes"]), r["notes"])
        missing = {x for v in r["missing"].values() for x in v}
        check("every other line is missing, none of the good ones", len(missing) == r["lines"] - 9 and pick[9] in missing and pick[0] not in missing, len(missing))
        text = kit.voices_text(r)
        check("the summary names each group", all(x in text for x in ("9 of the game's", "Not usable", "No line of the game", "Listen to these", "Still missing", "Overrides")), text)
        overrides = json.loads((mod / "voices.json").read_text(encoding="utf-8"))
        check("paths in the overrides start at the mod's folder", all((mod / o["sound"]).is_file() for o in overrides) and len(overrides) == 9, overrides)
        for f in ("voices.json", f"recordings/{pick[9]}.wav", f"recordings/{pick[10]}.wav", f"recordings/{pick[0]}.wav", "recordings/VD_Nobody_01.wav"):
            (mod / f).unlink()
        (mod / "mod.json").write_text(json.dumps({"format": kit.mods.FORMAT, "id": "test.voices", "name": "v", "version": "1.0.0", "description": "tones",
            "target": {"title_id": kit.mods.TITLE_ID, "releases": kit.RELEASES, "min_port_version": "1.9.0"}, "overrides": overrides}), encoding="utf-8")
        try:
            kit.mods.cmd_validate(paths, mod)
            ok = True
        except kit.mods.Refusal as x:
            ok = x
        check("the mod check accepts a mod made of them", ok is True, ok)
        empty = t / "empty"
        empty.mkdir()
        e = kit.voices(paths, empty, "de")
        check("an empty folder: nothing works, all lines missing", e["good"] == 0 and e["memory"] is None and "0 of the game's" in kit.voices_text(e), e["good"])
        for name, args in (("no such folder", (t / "nowhere", "en")), ("no such language", (rec, "tr"))):
            try:
                kit.voices(paths, *args)
                refused = False
            except kit.mods.Refusal:
                refused = True
            check(f"refused: {name}", refused)
    print(f"G6P259_VOICES {'PASS' if not bad else 'FAIL'} {n - bad}/{n}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
