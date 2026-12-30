#!/usr/bin/env python3
"""G6-P343: does the native renderer really draw, and does its picture come back after the app was away? In the headless test emulator (port 5572, never a
real device), started with -gpu host, whose driver has no push descriptors: R3HD_NATIVE_ROOT_SETS=1 lets the renderer do without. Judged by the pixels of the
screen: advancing counters and "no error" are no proof of a visible picture.

    emu_draw.py APK OUT --level NAME [--away N] [--seconds N] [--set NAME=VALUE ...] [--lock] [--turn] [--replace] [--expect-black]

--away N: N times to the home screen and back. --lock: the screen off and on. --turn: the other landscape side. --replace: another size of the
surface while the game is in front. --expect-black: a program with the fault is expected to fail (proof that this test can see it)."""
import json
import subprocess
import sys
import time
from pathlib import Path

import emu_start as e
from emu_setup import ADB, APP, adb, emu

FILES = e.FILES


def raw():
    b = subprocess.run(emu.build_adb_cmd(ADB, "emulator-5572", "exec-out", "screencap"), capture_output=True, timeout=60).stdout
    w, h = int.from_bytes(b[:4], "little"), int.from_bytes(b[4:8], "little")
    return w, h, b[len(b) - w * h * 4:]


def look(name, out):
    """Brightness (mean of the largest channel) of the picture's middle, where no control of the screen lies, and of its upper band."""
    w, h, px = raw()
    (out / f"{name}.png").write_bytes(subprocess.run(emu.build_adb_cmd(ADB, "emulator-5572", "exec-out", "screencap", "-p"), capture_output=True).stdout)
    points = {}
    for area, (x0, x1, y0, y1) in {"middle": (.3, .7, .2, .8), "sky": (.3, .7, .02, .2)}.items():
        v = [max(px[(y * w + x) * 4:(y * w + x) * 4 + 3]) for y in range(int(h * y0), int(h * y1), 8) for x in range(int(w * x0), int(w * x1), 8)]
        points[area] = {"mean": round(sum(v) / len(v), 1), "black": round(sum(p < 8 for p in v) / len(v), 3)}
    return {"size": [w, h], **points, "px": px}


def moving(out, name):
    """A picture that is not black and that changes: two looks, a second apart."""
    a = look(name, out)
    time.sleep(1)
    b = raw()
    step = 4 * 97
    same = sum(a["px"][i:i + 3] == b[2][i:i + 3] for i in range(0, min(len(a["px"]), len(b[2])), step))
    a["changed"] = round(1 - same / (len(b[2]) // step), 3)
    del a["px"]
    return a


def busy(seconds=3):
    """Processor seconds a second of the title's own thread, the one that hands over the pictures (its number stands in the renderer's perf lines).
    Not of the whole process: sound and clock threads go on while the app is away, more or less of them on every phone."""
    thread = lines("R3PLUME perf: game")[-1].split("[t", 1)[1].split("]", 1)[0]
    text = e.sh(f"P=/proc/$(pidof {APP}:game)/task/{thread}/stat; cat $P; sleep {seconds}; cat $P").splitlines()
    a, b = ([int(x) for x in t.rsplit(")", 1)[-1].split()[11:13]] for t in text[:2])
    return round((sum(b) - sum(a)) / 100 / seconds, 3)


def lines(pattern):
    return e.sh(f"grep -E '{pattern}' {FILES}/r3hd.log 2>/dev/null").splitlines()


def main():
    a = sys.argv[1:]
    apk, out = Path(a[0]).resolve(), Path(a[1]).resolve()
    value = lambda k, d: a[a.index(k) + 1] if k in a else d  # noqa: E731
    level, away, seconds, bad = value("--level", ""), int(value("--away", "0")), int(value("--seconds", "40")), "--expect-black" in a
    more = [a[i + 1] for i, x in enumerate(a) if x == "--set"]
    out.mkdir(parents=True, exist_ok=False)
    adb("root")
    adb("wait-for-device")
    if apk.stat().st_size != int(e.sh(f"stat -c %s $(pm path {APP} | cut -d: -f2) 2>/dev/null").strip() or 0) or "--install" in a:
        said = adb("install", "-r", "-t", apk, timeout=300)
        e.check("installed", "Success" in said, said)
    e.stop()
    text = "\n".join(["R3HD_NATIVE_ROOT_SETS=1", "R3HD_NATIVE_DEBUG=1", "R3HD_PLUME_RETRY=1", *([f"--cl=-level:{level}"] if level else []), *more]) + "\n"
    e.put(f"{FILES}/settings.txt", text.encode(), out)
    e.sh("settings put system accelerometer_rotation 0; input keyevent WAKEUP; wm dismiss-keyguard")
    seen = {}
    try:
        rows = e.game()
        e.check("the native renderer was taken", any("renderer=plume" in r for r in rows), rows[-3:])
        end = time.time() + 90
        while time.time() < end and not lines("first_frame_presented|init_failed"):
            time.sleep(1)
        e.check("the first picture was handed over", bool(lines("first_frame_presented")), lines("R3PLUME")[-6:])
        time.sleep(seconds)
        seen["start"] = moving(out, "start")
        e.check("a visible picture at the start", seen["start"]["middle"]["black"] < .9, seen["start"])

        def back(name):
            seen[name] = s = moving(out, name)
            e.check(f"{name}: the picture is visible again" if not bad else f"{name}: black, as expected of the faulty program", (s["middle"]["black"] < .9) != bad, s)
        seen["playing_busy"] = playing = busy() if away else 0
        for n in range(away):
            e.sh("input keyevent HOME")
            time.sleep(1.5)
            seen[f"away_{n + 1}_busy"] = used = busy()
            e.check(f"away {n + 1}: the game stands still, so nothing happens without the player", used < .01 < .05 < playing, (used, playing))
            e.sh(f"am start -n {APP}/.GameActivity")
            time.sleep(4)
            back(f"away {n + 1}".replace(" ", "_"))
        if away and not bad:   # START opens the pause menu: input arrives, and the game goes on where it was
            w, h, one = raw()
            e.sh("input swipe 726 50 727 50 150")
            time.sleep(3)
            two = look("menu_after_return", out)["px"]
            changed = sum(abs(one[i] - two[i]) > 24 for i in range(0, len(two), 4 * 97)) / (len(two) // (4 * 97))
            seen["menu_changed"] = round(changed, 3)
            e.check("the controls work after coming back", changed > .3, changed)
            e.sh("input swipe 726 50 727 50 150")
            time.sleep(2)
        if "--lock" in a:
            e.sh("input keyevent SLEEP")
            time.sleep(4)
            e.sh("input keyevent WAKEUP; wm dismiss-keyguard")
            time.sleep(4)
            back("lock")
        if "--turn" in a:
            for n, g in enumerate(("-9.81:0:0", "9.81:0:0")):
                adb("emu", "sensor", "set", "acceleration", g)
                time.sleep(4)
                back(f"turn_{n + 1}")
        if "--replace" in a:
            for size in ("1560x720", "reset"):
                e.sh(f"wm size {size}")
                time.sleep(5)
                back(f"surface_{size}")
        e.check("the same program all along", len(lines("R3PLUME init_start")) == 1)
        seen["surfaces"] = lines("R3PLUME (surface|present_failed|swapchain)|ANDROID in_background")
        seen["clears"] = lines("R3PLUME (scene )?clear |SkyClearTest")
    finally:
        adb("pull", f"{FILES}/r3hd.log", out / "r3hd.log")
        e.stop()
        e.sh(f"wm size reset; rm -f {FILES}/settings.txt")
    (out / "summary.json").write_text(json.dumps({"level": level, "checks": e.count, "failed": e.failed, "seen": seen}, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in seen.items() if k not in ("clears", "surfaces")}))
    print(f"EMU_DRAW {'FAIL ' + str(len(e.failed)) if e.failed else 'PASS'} {e.count} checks")
    return 1 if e.failed else 0


if __name__ == "__main__":
    sys.exit(main())
