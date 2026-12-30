#!/usr/bin/env python3
"""G6-P259 (D-487): `r3hd_modkit.py sounds` and `music` with sounds made here, against the names in the person's own game files (only read).
python tools/g6p259_music_regression.py"""
import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g6p259_voices_regression as v  # noqa: E402
import r3hd_modkit as kit  # noqa: E402


def refused(code, *a, **k):
    try:
        kit.music(*a, **k)
    except kit.mods.Refusal as x:
        return x.code == code
    return False


def main():
    paths, media, check = {"game": v.ROOT / "private/extracted/5841123F", "home": None}, kit.mods.media, v.check
    every = kit.tracks(paths["game"])
    check("every sound of the game has a name a mod can use", all(media.SOUND_RE.match(r["name"]) for r in media.list_sounds(paths["game"], "")))
    check("the list of a level names its tracks", {r["track"] for r in kit.music(paths, "intro_15")["tracks"]} == {k for k, p in every.items() if any("intro_15" in x[3] for x in p)})
    names = ["MS_CgSw_01Meet", "MV_01IN15_Cine03", "MT_Platform", "MC_FrelonB'N'B"]
    pieces = [p for n in names for p in every[n]]
    total = sum(p[1] for p in pieces)
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        paths.update(root=t / "none/mods", mods=t / "none/mods", cache=t / "cache")
        mod = t / "mod"
        (mod / "fx").mkdir(parents=True)
        (t / "song.wav").write_bytes(v.wav(seconds=20.0, channels=2))
        r = kit.music(paths, ",".join(names), t / "song.wav", mod / "music")
        got = [media.read_wav((mod / "music" / f"{kit.file_stem(p[0])}.wav").read_bytes(), (1, 2), 300.0) for p in pieces]
        check("one file for each piece, as long as the game's", r["pieces"] == len(pieces) and all(abs(g["frames"] / g["rate"] - p[1]) < 0.001 for g, p in zip(got, pieces)))
        song = media.read_wav((t / "song.wav").read_bytes(), (1, 2), 300.0)["pcm"]
        joined = b"".join(g["pcm"] for g in got)
        check("put together again they are the song, begun again at its end", joined == (song * 9)[:len(joined)] and len(joined) > len(song))
        check("the summary says that it starts again", "starts again" in kit.music_text(r) and abs(r["seconds"] - total) < 0.1)
        check("refused: a folder that exists, a name the game does not have, a name twice, no folder",
              refused("EXISTS", paths, names[0], t / "song.wav", mod / "music") and refused("NOT_FOUND", paths, "MX_Nothing", t / "song.wav", t / "x")
              and refused("NOT_FOUND", paths, f"{names[0]},{names[0]}", t / "song.wav", t / "x") and refused("USAGE", paths, names[0], t / "song.wav"))
        effects = [r["name"] for r in media.list_sounds(paths["game"], "") if r["channels"] == 1][:3]
        for n, data in zip(effects, (v.wav(), v.wav(channels=2), v.wav(level=0))):
            (mod / "fx" / f"{n}.wav").write_bytes(data)
        (mod / "fx" / "nothing.wav").write_bytes(v.wav())
        s = kit.voices(paths, mod / "fx", media.ANY, mod / "fx.json")
        text = kit.voices_text(s)
        check("effects: two work, silence is refused, an unknown name is listed", (s["good"], len(s["refused"]), s["unknown"]) == (2, 1, ["nothing.wav"])
              and "No sound of the game" in text and "Still missing" not in text, text)
        for n in ("nothing", effects[2]):
            (mod / "fx" / f"{n}.wav").unlink()
        rows = json.loads((mod / "music.json").read_text()) + json.loads((mod / "fx.json").read_text())
        (mod / "music.json").unlink(), (mod / "fx.json").unlink()
        manifest = {"format": kit.mods.FORMAT, "id": "test.sounds", "name": "s", "version": "1.0.0", "description": "tones",
                    "target": {"title_id": kit.mods.TITLE_ID, "releases": kit.RELEASES, "min_port_version": "1.9.0"}, "overrides": rows}
        (mod / "mod.json").write_text(json.dumps(manifest), encoding="utf-8")
        w = kit.mods.cmd_validate(paths, mod)
        check("the mod is accepted", w["sounds"] == len(rows) and w["voices"] == 0, w)
        text = kit.inspect_text(kit.inspect(paths, [str(mod)]))
        check("inspect counts them and says that a newer version is needed", f"{len(rows)} x sound" in text and "newer than 1.9.0" in text, text)
        kit.mods.cmd_import(paths, mod, enable=True)
        plan = kit.mods.resolve_all(paths)["mods"][0]
        check("all of them get their place", plan["sounds"] == len(rows) and not plan["shadowed"], plan)
        manifest["overrides"].append(rows[0])
        (mod / "mod.json").write_text(json.dumps(manifest), encoding="utf-8")
        try:
            kit.mods.cmd_validate(paths, mod)
            check("the same sound twice is refused", False)
        except kit.mods.Refusal as x:
            check("the same sound twice is refused", x.code == "BAD_MANIFEST" and "twice" in x.detail, x)
    print(f"G6P259_MUSIC {'PASS' if not v.bad else 'FAIL'} {v.n - v.bad}/{v.n}")
    return 1 if v.bad else 0


if __name__ == "__main__":
    sys.exit(main())
