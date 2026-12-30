#!/usr/bin/env python3
"""G6-P343: do the HD+ corrections reach the picture that the native renderer draws? In the headless test emulator (see emu_draw.py), by pixels.

    emu_parity.py OUT [--scenes NAME,NAME] [--renderer plume|xenos] | OUT --overlays        the app under test is already installed (emu_draw.py --install)

One start per scene, straight into its level (D-040, no progression). While the game runs, one correction at a time is switched to the original and back
(R3HD_LIVE_TEST, r3hd_app.h), so both pictures show the same place. A correction counts as visible when the pictures of its two values differ clearly more
than two pictures of the same value do. "restart" scenes compare two starts, for corrections that act when a level is loaded. Pictures stay for a look."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import emu_start as e
from emu_setup import ADB, APP, adb, emu
from emu_draw import lines, raw

FILES = e.FILES
# scene: (level, seconds until the camera stands, {setting: (area x0, x1, y0, y1)})
SCENES = {
    "wood": ("wood_11", 50, {"sky_clear": (0, 1, 0, .4)}),
    "bog": ("swamp_60", 48, {"sky_clear": (0, 1, 0, .5), "layer_coords": (0, 1, 0, .6)}),
    "moor": ("moor_00", 45, {"layer_coords": (0, 1, 0, .6)}),
    "tower": ("tower_10", 32, {"red_correction": (0, 1, 0, 1)}),
    "fact": ("fact_50", 26, {"red_correction": (0, 1, 0, 1)}),
}
STILL = {"moor", "bog"}
# two starts: (level, variable, original, seconds: pictures at these times, charge: the fist is held from then on; below 0: a step forward at that time)
STARTS = {
    "sky": ("wood_11", "R3HD_SKY_CLEAR", "original", (7, 9, 10, 11, 12, 13, 15, 17, 19), 0),
    "filter": ("wood_11", "R3HD_TEXTURE_FILTER", "original", (45,), 0),
    "edges": ("moor_00", "R3HD_EDGE_SMOOTHING", "none", (45,), 0),
    "statues": ("fact_55", "R3HD_TEXTURE_ORIENT", "original", (20, 30, 45), 0),
    "ugly": ("swamp_50", "R3HD_TEXTURE_ORIENT", "original", (20, 30, 45), 0),
    "crown": ("knaar_10", "R3HD_CROWN_CUTOUT", "original", (8, 12, 20, 30, 45), 0),
    "beam": ("menu_20", "R3HD_BEAM_COLOR", "original", (20, 30, 45), 0),
    "swirl": ("menu_20", "R3HD_POWER_SWIRL", "original", tuple(27 + .6 * k for k in range(12)), -26.5),
    "charge": ("menu_20", "R3HD_LIT_UV_SCROLL", "original", (26.3, 26.8, 27.3, 27.8, 28.3, 28.8), 26),
}
CROWNS = ("menu_00", "fact_40", "fact_50", "fact_55", "knaar_10", "knaar_20", "knaar_30", "knaar_45", "knaar_70", "staff")   # g6p127_crown_blend.h
OFF = {"sky_clear": "original", "layer_coords": "original", "red_correction": "original", "texture_filter": "original", "edge_smoothing": "original"}
ON = {"sky_clear": "background", "layer_coords": "separate", "red_correction": "bypass", "texture_filter": "aniso16", "edge_smoothing": "corrected"}
seq = 0


def choose(**values):
    global seq
    seq += 1
    text = f"{seq} " + " ".join(f"{k}={v}" for k, v in values.items()) + " ."
    e.sh(f"echo '{text}' > {FILES}/live.tmp; chmod 666 {FILES}/live.tmp; mv {FILES}/live.tmp {FILES}/live.txt")
    time.sleep(.6)


def difference(a, b, area):
    """Mean difference and the share of points that differ by more than 12 steps, and the mean colour of both."""
    w, h, pa = a
    pb = b[2]
    x0, x1, y0, y1 = area
    total = far = n = 0
    mean = [[0, 0, 0], [0, 0, 0]]
    for y in range(int(h * y0), int(h * y1), 5):
        row = y * w
        for x in range(int(w * x0), int(w * x1), 5):
            i = (row + x) * 4
            d = 0
            for c in (0, 1, 2):
                u, v = pa[i + c], pb[i + c]
                mean[0][c] += u
                mean[1][c] += v
                d = max(d, abs(u - v))
            total += d
            far += d > 12
            n += 1
    return {"mean": round(total / n, 2), "share": round(far / n, 4), "colour": [[round(v / n, 1) for v in m] for m in mean]}


def picture(out, name):
    (out / f"{name}.png").write_bytes(subprocess.run(emu.build_adb_cmd(ADB, "emulator-5572", "exec-out", "screencap", "-p"), capture_output=True).stdout)


def start(level, out, more=()):
    global seq
    seq = 0
    e.stop()
    e.sh(f"rm -f {FILES}/live.txt")
    text = ["R3HD_NATIVE_ROOT_SETS=1", "R3HD_NATIVE_DEBUG=1", "R3HD_SWIRL_TRACE=1", "R3HD_PLUME_RETRY=1", "R3HD_TOUCH=on", "R3HD_NONINTRUSIVE=1",
            f"R3HD_LIVE_TEST=/sdcard/Android/data/{APP}/files/live.txt", f"--cl=-level:{level}", *more]
    e.put(f"{FILES}/settings.txt", ("\n".join(text) + "\n").encode(), out)
    rows = e.game()
    end = time.time() + 60
    while time.time() < end and not lines("first_frame_presented|init_failed|texture_filter anis"):
        time.sleep(1)
    return rows


def overlays(out):
    """Corrections of the game's files: every level that has one must take it. A refusal leaves the picture as the original and is told only in the log."""
    for level in CROWNS:
        rows = []
        start(level, out)
        end = time.time() + 25
        while time.time() < end and not any("crown_cutout file=" + level in r for r in rows):
            time.sleep(1)
            rows = lines("file=[a-z_0-9.]+ (page=.* )?state=")
        e.check(f"{level}: crown_cutout takes the level's file", any(f"crown_cutout file={level}.lvl state=applied" in r for r in rows), [r[-90:] for r in rows if "crown" in r])
        e.check(f"{level}: no correction was refused", rows and not any("state=refused" in r for r in rows), [r[-90:] for r in rows if "refused" in r])
        e.stop()


def compare_starts(out, name, wanted):
    level, key, off, times, charge = STARTS[name]
    seen = {}
    for kind, more in (("hdplus", ()), ("original", (f"{key}={off}",))):
        rows = start(level, out, more)
        began = time.time()
        for at in sorted({14, 24, *times, *([abs(charge)] if charge else [])}):
            time.sleep(max(0, at - (time.time() - began)))
            if at in (14, 24) and name != "sky":   # there the opening flight itself shows it
                e.sh("input swipe 726 50 727 50 150")
            if at == -charge != 0:
                subprocess.Popen(emu.build_adb_cmd(ADB, "emulator-5572", "shell", "input motionevent DOWN 225 515; input motionevent MOVE 225 470; input motionevent MOVE 225 405; sleep 1.5; input motionevent UP 225 405"))
            if charge and at == charge:
                e.sh("input motionevent DOWN 1000 515")   # the touch button X
            if at in times:
                seen[kind, at] = raw()
                picture(out, f"{name}_{at:g}_{kind}_{wanted}")
        e.check(f"{name} {kind}: the renderer is {wanted}", any(f"renderer={wanted}" in r for r in rows), rows[-3:])
        (out / f"{name}_{kind}_{wanted}.log").write_text("\n".join(x[:300] for x in lines("R3PLUME|state=|SkyClear|SWIRL|UVS|M23|M26|M27|HDPLUS|hdplus")), encoding="utf-8")
        e.stop()
    return {str(at): difference(seen["hdplus", at], seen["original", at], (0, 1, 0, 1)) for at in times}


def main():
    a = sys.argv[1:]
    out = Path(a[0]).resolve()
    names = a[a.index("--scenes") + 1].split(",") if "--scenes" in a else list(SCENES)
    out.mkdir(parents=True, exist_ok=True)
    adb("root")
    adb("wait-for-device")
    result = {}
    prefs = f"/data/data/{APP}/shared_prefs"
    wanted = a[a.index("--renderer") + 1] if "--renderer" in a else "plume"
    e.stop()
    e.sh(f"cp -p {prefs}/settings.xml /data/local/tmp/settings.keep; sed -i 's/name=\"renderer\">[a-z]*</name=\"renderer\">{wanted}</' {prefs}/settings.xml")
    try:
        if "--overlays" in a:
            overlays(out)
            names = []
        for name in names:
            if name in STARTS:   # judged by eye from the pictures: two starts are never in step
                result[name] = compare_starts(out, name, wanted)
                continue
            level, wait, settings = SCENES[name]
            rows = start(level, out)
            began = time.time()
            e.check(f"{name}: the renderer is {wanted}", any(f"renderer={wanted}" in r for r in rows), rows[-3:])
            for at in (14, 24):   # START leaves the scenes at the beginning of a level
                time.sleep(max(0, at - (time.time() - began)))
                e.sh("input swipe 726 50 727 50 150")
            time.sleep(max(0, wait - (time.time() - began)))
            if name in STILL:   # the pause menu holds the scene still: what differs then is the correction alone
                e.sh("input swipe 726 50 727 50 150")
                time.sleep(4)
            for key, area in settings.items():
                on1 = raw()
                picture(out, f"{name}_{key}_hdplus")
                on2 = raw()
                choose(**{key: OFF[key]})
                off = raw()
                picture(out, f"{name}_{key}_original")
                choose(**{key: ON[key]})
                on3 = raw()
                same, changed, again = (difference(x, y, area) for x, y in ((on1, on2), (on2, off), (on2, on3)))
                result[f"{name}/{key}"] = {"same_value": same, "other_value": changed, "back": again}
                e.check(f"{name}: {key} changes the picture", changed["mean"] > 1.5 * max(same["mean"], again["mean"]) + .1, result[f"{name}/{key}"])
            (out / f"{name}.log").write_text("\n".join(re.sub(r"^\[\S+ ", "[", x)[:300] for x in lines("live|hdplus|SkyClear|scene clear|red corr|R3HD |M23|M26|SWIRL")), encoding="utf-8")
    finally:
        e.stop()
        e.sh(f"cp -p /data/local/tmp/settings.keep {prefs}/settings.xml; rm -f {FILES}/settings.txt {FILES}/live.txt")
    (out / f"summary_{wanted}.json").write_text(json.dumps({"checks": e.count, "failed": e.failed, "seen": result}, indent=1) + "\n", encoding="utf-8")
    for k, v in result.items():
        print(k, json.dumps(v))
    print(f"EMU_PARITY {'FAIL ' + str(len(e.failed)) if e.failed else 'PASS'} {e.count} checks")
    return 1 if e.failed else 0


if __name__ == "__main__":
    sys.exit(main())
