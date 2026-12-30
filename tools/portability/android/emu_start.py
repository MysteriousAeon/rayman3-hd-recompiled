#!/usr/bin/env python3
"""G6-P342: does the packaged app hand the right graphics file to the game, does the game take it, and does the screen say what really happened? In the
headless test emulator (port 5572, never a real device; start it with -read-only, so nothing stays).

    emu_start.py APK OUT [--old FORMAT1.bin] [--only contract|screen]       APK for the emulator's processor, with the signature of the installed one

contract: every state of the graphics file, by the verdict of the game's own program (R3PLUME lines), which it gives before any Vulkan call; so a
picture of the native renderer, which this emulator's graphics driver cannot make, is not needed and is not claimed.
screen: landscape with the rotation lock on, on a tall phone's screen; background and back; the other landscape side."""
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import graphics_file  # noqa: E402
from emu_setup import APP, adb, emu, screen, words  # noqa: E402

FILES, INNER, NAME = f"/data/media/0/Android/data/{APP}/files", f"/data/data/{APP}/no_backup", graphics_file.NAME
TEST = f"R3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS=/sdcard/Android/data/{APP}/files/{NAME}\n"   # native_test_1 to 5
count, failed, seen = 0, [], {}


def check(name, ok, detail=""):
    global count
    count += 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(detail)[:600], flush=True)
    if not ok:
        failed.append(name)


def sh(text, **k):
    return adb("shell", text, **k).replace("\r", "")


def stop():
    sh(f"am force-stop {APP}")


def put(path, data, out):
    """As the app's own file, whoever wrote it; None: not there."""
    if data is None:
        sh(f"rm -f {path}")
        return
    f = out / "piece"
    f.write_bytes(data)
    adb("push", f, "/data/local/tmp/piece", check=True)
    sh(f"cp /data/local/tmp/piece {path}; chown $(stat -c %u:%g {path.rsplit('/', 1)[0]}) {path}; chmod 660 {path}")
    f.unlink()


def game(seconds=50):
    """Starts the game and waits for its word about the renderer."""
    sh(f"rm -f {FILES}/r3hd.log; am start -n {APP}/.GameActivity")
    end = time.time() + seconds
    while time.time() < end:
        rows = [x for x in sh(f"grep R3PLUME {FILES}/r3hd.log 2>/dev/null").splitlines()]
        if any("R3PLUME renderer=" in x for x in rows):
            return rows
        time.sleep(.7)
    return []


def page(seconds=20):
    """What the app's first page says, all of it."""
    sh(f"am start -n {APP}/.StartActivity")
    time.sleep(2)
    rows, end = [], time.time() + seconds
    while time.time() < end and not any("Rayman 3 HD Recompiled" == r[0] for r in rows):
        rows = screen()
    texts = [r[0] for r in rows]
    adb("shell", "input", "swipe", "600", "600", "600", "150", "300")
    return texts + [r[0] for r in screen()]


def says(texts, *wanted):
    return all(any(re.search(words(w), t.strip()) for t in texts) for w in wanted)


def contract(out, good, old):
    bad = bytearray(good)
    bad[len(bad) // 2] ^= 1
    mark, last = f"device_lost\npack={good[16:32].hex()}-{good[48:52].hex()}\nbuild=v2.0.0\n", "The last start used the compatible renderer instead of the native one: %s"
    cases = [   # name, the app's own file, settings.txt, mark; what the game says; what the page says afterwards
        ("fresh: the file made in the app", good, None, None, "ok", None),
        ("upgrade with the settings.txt and the old file of a test version", good, TEST, None, "ok", None),
        ("the same with its RGBA variant", good, TEST + "R3HD_NATIVE_TEXTURES=rgba\n", None, "ok", None),
        ("a person's own settings.txt cannot switch the renderer or the file", good, f"R3HD_RENDERER=xenos\nR3HD_NATIVE_SHADERS=/sdcard/{NAME}\nR3HD_NATIVE_SCALE=2\n", None, "ok", None),
        ("no graphics file", None, None, None, "shader_pack_missing", "there is no graphics file"),
        ("a damaged one", bytes(bad), None, None, "shader_pack_damaged", "the graphics file is damaged"),
        ("one of the test versions in the app's own place", old, None, None, "shader_pack_version", "the graphics file is of another version"),
        ("the mark of a failed start", good, None, mark, "previous_failure: device_lost", "the native renderer failed at an earlier start"),
        ("the mark of another version", good, None, mark.replace("v2.0.0", "v2.0.0-rc1"), "ok", None)]
    if old is None:
        cases = [c for c in cases if "test versions" not in c[0]]
    put(f"{FILES}/{NAME}", old, out)
    for name, file, settings, flag, want, why in cases:
        stop()
        sh(f"rm -f {FILES}/settings*.txt; mkdir -p /data/data/{APP}/cache/r3hd; chown $(stat -c %u:%g /data/data/{APP}/cache) /data/data/{APP}/cache/r3hd")
        put(f"{INNER}/{NAME}", file, out)
        put(f"{FILES}/settings.txt", settings.encode() if settings else None, out)
        put(f"/data/data/{APP}/cache/r3hd/plume_failed.flag", flag.encode() if flag else None, out)
        rows = game()
        seen[name] = [re.sub(r"^\[.*?\] (\[.*?\] )*", "", x)[:260] for x in rows[:6]]
        text = "\n".join(rows)
        if want == "ok":
            check(f"{name}: the game takes it", "R3PLUME shader_pack=ok shaders=95" in text and "renderer=plume" in text, text)
        else:
            check(f"{name}: refused by the game", f'fallback=xenos reason="{want}"' in text and "renderer=xenos" in text, text)
        if settings:
            left = sh(f"cd {FILES}; ls settings*").split()
            check(f"{name}: settings.txt", left == (["settings_of_test_version.txt"] if "/files/" in settings else ["settings.txt"]), left)
        if "own settings" in name:
            check(f"{name}: its other lines count", "scale=2" in text, text)
        time.sleep(2)
        line = sh(f"tail -1 {FILES}/r3hd-device.log")
        if why:
            stop()   # the page of an app that has just been stopped reads the log anew
            texts = page()
            check(f"{name}: the page tells the renderer that was used and why", says(texts, last) and any(re.search(words(why).replace("^", ""), t) for t in texts), texts)
            usable = file == good
            check(f"{name}: the page calls the file {'right' if usable else 'not usable'}, and can make it", says(texts, "Native renderer: chosen, and its graphics file is right") == usable
                  and says(texts, "Make the graphics file again" if usable else "Make the graphics file"), texts)
        seen[name].append(line.strip()[-120:])
    stop()
    sh(f"rm -f {FILES}/settings*.txt /data/data/{APP}/cache/r3hd/plume_failed.flag")
    put(f"{INNER}/{NAME}", good, out)


def window():
    s = sh("dumpsys window displays | grep -E 'cur=|mCurrentRotation|mRotation='; dumpsys activity activities | grep -E 'requestedOrientation|topResumedActivity'")
    cur = re.search(r"cur=(\d+)x(\d+)", s)
    turn = re.search(r"ROTATION_(\d+)|mRotation=(\d)", s)
    return int(cur[1]), int(cur[2]), (turn[1] or str(int(turn[2]) * 90)) if turn else "", re.findall(r"topResumedActivity.*?/(\S+)", s)[:1]


def surface():
    s = sh(f"tail -1 {FILES}/r3hd-device.log")
    return (re.search(r"surface=(\d+x\d+)", s) or [0, ""])[1]


def layout(out, good):
    """A phone as tall as the Galaxy S23, held upright, with the rotation lock on."""
    picture = lambda n: (out / f"{n}.png").write_bytes(__import__("subprocess").run(emu.build_adb_cmd(__import__("emu_setup").ADB, "emulator-5572", "exec-out", "screencap", "-p"), capture_output=True).stdout)  # noqa: E731
    try:
        sh("wm size 720x1560; wm density 320; settings put system accelerometer_rotation 0; settings put system user_rotation 0")
        stop()
        sh(f"rm -f {FILES}/settings*.txt; am start -n {APP}/.StartActivity")
        time.sleep(4)
        w = window()
        check("the first page stays upright", w[0] < w[1], w)
        picture("page")
        game()
        time.sleep(5)
        w = window()
        seen["game"] = w
        check("the game is in landscape with the rotation lock on", w[0] == 1560 and w[1] == 720, w)
        asked = sh("dumpsys activity activities | grep -B40 -A40 GameActivity | grep -o 'requestedOrientation=[A-Z_]*'")
        check("it asks for either landscape side, whatever the lock says", "SCREEN_ORIENTATION_SENSOR_LANDSCAPE" in asked and "FULL_USER" not in asked, asked)
        picture("game")
        first = w[2]
        sh("input keyevent HOME")
        time.sleep(3)
        w = window()
        check("behind: the home screen is upright", w[0] < w[1], w)
        sh(f"am start -n {APP}/.GameActivity")
        time.sleep(4)
        w = window()
        check("back in front: landscape again", w[:2] == (1560, 720), w)
        time.sleep(18)   # the notes come every 20 seconds
        check("the controls cover the whole landscape surface", surface() == "1560x720", surface())
        turned = {}
        for a in ("9.81:0:0", "-9.81:0:0"):
            adb("emu", "sensor", "set", "acceleration", a)
            time.sleep(4)
            turned[a] = window()
        seen["turned"] = turned
        check("turned round: the other landscape side, the same size", {t[:2] for t in turned.values()} == {(1560, 720)} and len({t[2] for t in turned.values()}) == 2, (first, turned))
        picture("turned")
        adb("emu", "sensor", "set", "acceleration", "0:9.81:0")
        time.sleep(3)
        check("held upright: still landscape", window()[:2] == (1560, 720), window())
        stop()
        sh(f"am start -n {APP}/.StartActivity")
        time.sleep(3)
        w = window()
        check("the first page afterwards is upright again", w[0] < w[1], w)
    finally:
        stop()
        sh("wm size reset; wm density reset")


def main():
    apk, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    old = Path(sys.argv[sys.argv.index("--old") + 1]).read_bytes() if "--old" in sys.argv else None
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    emu.check_fresh_out_dir(out)
    adb("root")
    adb("wait-for-device")
    said = adb("install", "-r", "-t", apk, timeout=240)
    check("installed over the one that was there", "Success" in said, said)
    adb("pull", f"{INNER}/{NAME}", out / "good.bin")
    good = (out / "good.bin").read_bytes()
    (out / "good.bin").unlink()   # made from the game
    check("the emulator's app has made its graphics file (emu_setup.py)", graphics_file.maker.problem(good) == "")
    sh(f"am start -n {APP}/.StartActivity")
    time.sleep(2)
    if only != "screen":
        contract(out, good, old)
    if only != "contract":
        layout(out, good)
    (out / "summary.json").write_text(json.dumps({"checks": count, "failed": failed, "seen": seen}, indent=1, default=str) + "\n", encoding="utf-8")
    print(f"EMU_START {'FAIL ' + str(len(failed)) if failed else 'PASS'} {count} checks")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
