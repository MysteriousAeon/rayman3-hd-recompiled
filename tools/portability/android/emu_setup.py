#!/usr/bin/env python3
"""G6-P340: the setup inside the Android app, from its buttons, in the headless emulator.
    emu_setup.py APK OUT [--card SWITCH_SETUP.zip] [--running]      (--running: the emulator is there already and stays)
It makes the graphics file from the game that the emulator's app holds and compares it with the pinned one; with --card it also prepares the
console's folder through Android's own file chooser and lets the setup for the computer check a copy. Only emulator-5572 is ever addressed;
no window, no sound. The emulator's snapshot is not saved."""
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "tools"), str(ROOT / "tools/portability")]
import emu_verify as emu  # noqa: E402
import graphics_file  # noqa: E402
import r3hd_intake as intake  # noqa: E402

DATA = emu.DEFAULT_DATA_ROOT
SERIAL = emu.validate_emulator_port(5572)
ADB = DATA / "apptools/platform-tools/adb.exe"
APP = "r3hd.port"
CARD_IMAGE = DATA / "card_g6p340.img"   # tools/emulator/mksdcard.exe 5G: a memory card with FAT32; with --running the emulator has its own -sdcard
DONE = ("The graphics file is in place. The next start uses the native renderer; the settings can change that.",
        "The graphics file could not be made. The game uses the compatible renderer. (%s)", "That did not work: %s")
CARD = ("The console's folder is complete and checked: %s", "That did not work: %s", "Stopped.", "This is not the setup archive for the Nintendo Switch.",
        "Not enough free space there: %s MB are needed, %s MB are free.", "A file is not the same after writing: %s. The storage may be damaged.",
        "The setup archive is damaged or incomplete. Get it again. (%s)", "The app's own copy of the game is damaged: %s",
        "This folder does not keep the names of files as they are. Choose another folder.")


def adb(*a, timeout=120, check=False):
    r = subprocess.run(emu.build_adb_cmd(ADB, SERIAL, *map(str, a)), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=emu.CREATION_FLAGS)
    if check and r.returncode:
        raise RuntimeError(f"adb {a}: {r.stdout}{r.stderr}")
    return r.stdout


def screen():
    """[(text, x, y)] of everything with a text or a description"""
    adb("shell", "rm", "-f", "/data/local/tmp/ui.xml")
    adb("shell", "uiautomator", "dump", "/data/local/tmp/ui.xml")
    s = adb("shell", "cat", "/data/local/tmp/ui.xml")
    rows = []
    for n in ET.fromstring(s[s.index("<"):]).iter("node") if "<hierarchy" in s else ():
        t = n.get("text") or n.get("content-desc")
        if t:
            b = [int(x) for x in re.findall(r"\d+", n.get("bounds"))]
            rows.append((t, (b[0] + b[2]) // 2, (b[1] + b[3]) // 2))
    return rows


def wait(pattern, seconds=60):
    end = time.time() + seconds
    while True:
        rows = screen()
        for row in rows:
            if re.search(pattern, row[0], re.I | re.S):
                return row
        if time.time() > end:
            raise RuntimeError(f"no {pattern!r} on the screen: {[r[0] for r in rows]}")
        time.sleep(1)


def tap(pattern, seconds=60, scroll=True):
    try:
        row = wait(pattern, 4 if scroll else seconds)
    except RuntimeError:
        if not scroll:
            raise
        for _ in range(6):
            adb("shell", "input", "swipe", "600", "500", "600", "200", "300")
            try:
                row = wait(pattern, 2)
                break
            except RuntimeError:
                continue
        else:
            raise
    adb("shell", "input", "tap", row[1], row[2])
    time.sleep(1.5)


def words(*texts):
    """a pattern for texts of the app in English or Turkish, whichever the emulator has"""
    tr = json.loads((HERE / "app/words_tr.json").read_text(encoding="utf-8"))
    return "|".join("^" + ".*".join(re.escape(p) for p in t.split("%s")).replace("%%", "%") for x in texts for t in (x, tr[x]))


def main():
    apk, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    card = Path(sys.argv[sys.argv.index("--card") + 1]).resolve() if "--card" in sys.argv else None
    emu.check_fresh_out_dir(out)
    env = dict(os.environ, ANDROID_SDK_ROOT=str(DATA / "tools"), ANDROID_AVD_HOME=str(DATA / "avd"), ANDROID_USER_HOME=str(DATA / "avd/home"))
    result, log = {}, open(out / "emulator.log", "w", encoding="utf-8")
    p = None if "--running" in sys.argv else subprocess.Popen([str(DATA / "tools/emulator/emulator.exe"), "-avd", "study", "-port", "5572", "-no-window", "-no-audio", "-no-boot-anim", "-gpu", "swiftshader_indirect",
                          "-no-snapshot-save", *(["-sdcard", str(CARD_IMAGE)] if CARD_IMAGE.is_file() else [])], env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=emu.CREATION_FLAGS)
    try:
        end = time.time() + 180
        while adb("shell", "getprop", "sys.boot_completed").strip() != "1" or "package:" not in adb("shell", "pm", "path", "android"):
            if time.time() > end or (p and p.poll() is not None):
                raise RuntimeError("the emulator did not start")
            time.sleep(2)
        said = adb("install", "-r", "-t", apk, timeout=240)
        if "Success" not in said:
            raise RuntimeError("install: " + said)
        adb("root")
        time.sleep(2)
        adb("wait-for-device")
        data = f"/data/data/{APP}"
        result["abi"] = adb("shell", "getprop", "ro.product.cpu.abilist").strip()
        result["free_kb"] = adb("shell", "df", "-k", "/data").split()[-3]
        adb("shell", "am", "force-stop", APP)
        adb("shell", "am", "force-stop", "com.google.android.documentsui")
        adb("shell", f"rm -f {data}/no_backup/{graphics_file.NAME}")
        adb("logcat", "-c")
        adb("shell", "am", "start", "-n", APP + "/.StartActivity")
        t = time.time()
        wait("Rayman", 120)   # right after its start the emulator is busy with itself
        tap(words("Make the graphics file") + "$")
        result["graphics"] = wait(words(*DONE), 600)[0]
        result["graphics_s"] = round(time.time() - t, 1)
        result["left"] = adb("shell", f"ls {data}/cache").split()
        adb("pull", f"{data}/no_backup/{graphics_file.NAME}", out / "made.bin")
        want = graphics_file.config()["packs"][intake.load_releases()[0]["id"]]["sha256"]
        result["identical"] = (out / "made.bin").is_file() and intake.sha256_file(out / "made.bin") == want
        (out / "made.bin").unlink(missing_ok=True)   # made from the game
        phone = "--phone" in sys.argv   # G6-P343: the ordinary way, into the phone's own Documents; without it the memory card in the emulator
        if card and result["identical"]:
            adb("shell", "rm -f /sdcard/Download/switch-setup.zip")
            volume = "phone" if phone else next((v for v in adb("shell", "ls", "/storage").split() if re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}", v)), "")
            if not volume:   # a snapshot from before the card hides it: start the emulator with -no-snapshot
                raise RuntimeError("the emulator has no memory card")
            top = "/sdcard/Documents" if phone else "/storage/" + volume
            adb("shell", f"rm -rf {top}/switch '{top}/Rayman 3 HD Switch update'; mkdir -p {top}" + ("" if phone else "/switch"))
            adb("push", card, "/sdcard/Download/switch-setup.zip", timeout=300, check=True)
            adb("shell", "content", "call", "--uri", "content://media", "--method", "scan_volume", "--arg", "external_primary")

            def choose(kind):
                tap(words("Prepare the files for a Nintendo Switch"))
                tap("(?i)" + words(kind) + "$", scroll=False)
                time.sleep(3)
                if not any("switch-setup.zip" in r[0] for r in screen()):   # the chooser may open somewhere else
                    tap("Show roots", scroll=False)
                    tap("^Downloads?$", scroll=False)
                tap("^switch-setup.zip", scroll=False)
                time.sleep(3)
                if not phone:   # on the phone the chooser is already in Documents
                    tap("Show roots", scroll=False)
                    tap("^SD ?CARD$", scroll=False)
                    tap("^switch$")
                tap("Use this folder", scroll=False)
                tap("^Allow$", scroll=False)
            choose("First setup")
            t = time.time()
            result["card"] = wait(words(*CARD), 1500)[0]
            result["card_s"] = round(time.time() - t, 1)
            result["card_kb"] = adb("shell", "du", "-sk", f"{top}/switch/r3hd").split()[0]
            (out / "card").mkdir()
            adb("pull", f"{top}/switch", out / "card/switch", timeout=900)
            if phone:
                choose("Update")
                t = time.time()
                result["update"] = wait(words("The update is complete and checked: %s"), 600)[0]
                result["update_s"] = round(time.time() - t, 1)
                adb("pull", f"{top}/Rayman 3 HD Switch update/switch", out / "card/update", timeout=300)
            adb("shell", f"rm -rf {top}/switch '{top}/Rayman 3 HD Switch update' /sdcard/Download/switch-setup.zip")
    except Exception as e:
        result["error"] = str(e)[:1500]
    finally:
        (out / "logcat.txt").write_text(adb("logcat", "-d", "-v", "time")[-200000:], encoding="utf-8")
        if p:
            adb("emu", "kill")
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.terminate()
        log.close()
    if card and (out / "card").is_dir():
        import shutil
        import tempfile
        import zipfile
        import setup_device as setup
        import jpeg_baseline
        with tempfile.TemporaryDirectory() as t, zipfile.ZipFile(card) as z:
            z.extractall(t)
            part = setup.program(next(Path(t).iterdir()) / "app/program")
            seen = setup.verify(out / "card", part=part)
            own = jpeg_baseline.assets((part["at"] / "r3hd.nro").read_bytes())[1][0]
            pictures = [jpeg_baseline.assets((out / "card" / n / "r3hd.nro").read_bytes())[1][0] for n in ("switch/r3hd", "update/r3hd") if (out / "card" / n).is_dir()]
            result["picture_ok"] = len(set(pictures)) == 1 and pictures[0] != own and pictures[0][:3] == b"\xff\xd8\xff"   # the game's own, inside the program
            (out / "menu.jpg").write_bytes(pictures[0])
            if (out / "card/update").is_dir():   # copied over a console's folder that has saves and changed settings
                there, new = out / "card/switch/r3hd", out / "card/update/r3hd"
                result["update_files"] = sorted(p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file() and "legal" not in p.parts)
                (there / "user").mkdir()
                (there / "user/save").write_bytes(b"progress")
                (there / "settings.txt").write_bytes(b"R3HD_RENDERER=plume\nMINE=1\n")
                (there / "r3hd.nro").write_bytes(b"old")
                shutil.copytree(new, there, dirs_exist_ok=True)
                after = setup.verify(out / "card", part=part)
                result["update_ok"] = bool(after["ok"]) and (there / "user/save").read_bytes() == b"progress" and b"MINE" in (there / "settings.txt").read_bytes() and not (new / "settings.txt").exists() and not (new / "content").exists()
        result["desktop_check"] = {k: v for k, v in seen.items() if k in ("ok", "problems", "native", "graphics")} or str(seen)[:800]
        result["desktop_ok"] = bool(seen["ok"])
        shutil.rmtree(out / "card")
    ok = "error" not in result and result.get("identical") and (not card or result.get("desktop_ok") and result.get("picture_ok")) and (not card or not phone or result.get("update_ok"))
    (out / "summary.json").write_text(json.dumps(result, indent=1, default=str) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1, default=str))
    print("EMU_SETUP", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
