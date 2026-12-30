#!/usr/bin/env python3
"""G6-P341: in the headless test emulator (port 5572, never a real device): does an installed test version with its game and saves come over to the
permanent key without being removed? Start the emulator with -read-only, so nothing stays.

    emu_migrate.py TEST.apk MIGRATION.apk RELEASE.apk        all for the emulator's processor; TEST with the test key
    emu_migrate.py --update OLD.apk NEW.apk DIAGNOSTIC.apk   G6-P342: all with the permanent key; the next version over the last one, and the
                                                             diagnostic package over it and back"""
import subprocess
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
from emu_setup import ADB, SERIAL, adb, emu  # noqa: E402

APP, bad = "r3hd.port", []


def check(name, ok, detail=""):
    print("PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        bad.append(name)


def state():
    """Every file of the app with size and time, the content of all but the game's files, and the account that owns them."""
    a, b = f"/data/data/{APP}", f"/data/media/0/Android/data/{APP}"
    rows = adb("shell", f"cd /; find {a} {b} -type f ! -path '*/cache/*' ! -path '*/code_cache/*' ! -name '*.log' -exec stat -c '%n %s %Y %u' {{}} + | sort")
    sums = adb("shell", f"find {a} {b} -type f ! -path '{b}/files/content/*' ! -path '*/cache/*' ! -path '*/code_cache/*' ! -name '*.log' -exec sha256sum {{}} + | sort")
    return rows, sums


def install(apk):
    """adb tells a refusal on its error output."""
    r = subprocess.run(emu.build_adb_cmd(ADB, SERIAL, "install", "-r", apk), capture_output=True, text=True, errors="replace", timeout=240, creationflags=emu.CREATION_FLAGS)
    return r.stdout + r.stderr


def update(old, new, diagnostic):
    adb("root")
    adb("wait-for-device")
    said = install(old)
    check("the version before is installed", "Success" in said, said)
    adb("shell", "am", "force-stop", APP)
    before = state()
    check("there is a complete game", before[0].count(f"/data/media/0/Android/data/{APP}/files/content/") == 914, before[0].count("\n"))
    for name, apk, version in (("the new version", new, "2.0.0"), ("the diagnostic package over it", diagnostic, "2.0.0-DIAGNOSTIC"), ("the new version again", new, "2.0.0")):
        said = install(apk)
        shown = adb("shell", "dumpsys", "package", APP).replace("\r", "")
        check(f"{name}: installed as an update, every file is unchanged", "Success" in said and state() == before and f"versionName={version}\n" in shown, said)
    print("EMU_UPDATE", "FAIL" if bad else "PASS")
    return bool(bad)


def main():
    if sys.argv[1] == "--update":
        return update(*sys.argv[2:5])
    test, migration, release = sys.argv[1:4]
    adb("root")
    adb("wait-for-device")
    print("Android", adb("shell", "getprop", "ro.build.version.release").strip())
    said = install(test)
    check("the test version is installed", "Success" in said, said)
    adb("shell", "am", "force-stop", APP)
    adb("shell", f"mkdir -p /data/data/{APP}/files/g6p341; echo a-save-of-the-person > /data/data/{APP}/files/g6p341/mark")
    before = state()
    check("there is a complete game and something to keep", before[0].count(f"/data/media/0/Android/data/{APP}/files/content/") == 914 and "g6p341/mark" in before[1], before[0].count("\n"))
    # 915 game files; SoundBin.log falls out with the logs
    print("compared by content:", before[1].count("\n"), "files")
    said = install(release)
    check("Android refuses the permanent key directly and leaves all as it was", "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in said and state() == before, said)
    for name, apk in (("migration package", migration), ("release package over it", release)):
        said = install(apk)
        check(f"{name}: installed as an update", "Success" in said, said)
        check(f"{name}: every file is unchanged", state() == before)
    said = install(test)
    check("afterwards the test key is refused", "INSTALL_FAILED" in said, said)
    shown = adb("shell", "dumpsys", "package", APP)
    check("the installed version is the release", "versionName=2.0.0\n" in shown.replace("\r", ""), shown[:300])
    print("EMU_MIGRATE", "FAIL" if bad else "PASS")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
