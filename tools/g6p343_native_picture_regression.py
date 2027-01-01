#!/usr/bin/env python3
"""G6-P343: what the phone test of v200_rc4 found must not come back: a black picture after the home screen, a black sky in the Clearleaf Forest, and a setup
for the Switch that asked for a card reader. Ties in the sources and, with --apk and --switch-setup, in the programs. What is really on the screen is
judged in the emulator (tools/portability/android/emu_draw.py for coming back, emu_parity.py for each correction, emu_setup.py --phone for the setup).

    g6p343_native_picture_regression.py [--apk APK] [--switch-setup ZIP]"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
SRC, APP = ROOT / "tools/native_renderer/src", ROOT / "tools/portability/android/app/java/r3hd/port"
count, failed = 0, []

# Where each correction of HD+ takes effect when the native renderer draws. "title": in the title's own code or memory, before any renderer; "file": in the bytes
# of a file that the title reads; "native": the emulated renderer does it on the GPU, so the native one needs its own. A new correction has to be put here.
ACTS = {
    "R3HD_SKY_CLEAR": ("title, native", None), "R3HD_POWER_SWIRL": ("title", None), "R3HD_COMBO_CLOSE": ("title", None), "R3HD_ENEMY_OUTFITS": ("title", None), "R3HD_SAVING_BOX": ("title", None),
    "R3HD_SEAMLESS_LOOPS": ("title", None), "R3HD_GAMEPLAY_SUBTITLES": ("title", None),
    "R3HD_TEXTURE_ORIENT": ("file", None), "R3HD_BEAM_COLOR": ("file", None), "R3HD_LOCKON_COLOR": ("file", None), "R3HD_CROWN_CUTOUT": ("file", None),
    "R3HD_RED_CORRECTION": ("native", "guest_hooks.cpp"), "R3HD_LIT_UV_SCROLL": ("native", "guest_hooks.cpp"), "R3HD_LAYER_COORDS": ("native", "guest_hooks.cpp"),
    "R3HD_TEXTURE_FILTER": ("native", "app_bridge.cpp"), "R3HD_EDGE_SMOOTHING": ("native", "app_bridge.cpp"),
}


def check(what, ok, seen=""):
    global count
    count += 1
    if not ok:
        failed.append(what)
        print("FAIL", what, str(seen)[:900])


def body(text, head):
    """A function of a source file from its first line to the brace in the first column."""
    at = text.find(head)
    return "" if at < 0 else text[at:text.find("\n}", at)]


def sources():
    from r3hd_profile_env import profile_env
    text = {n: (SRC / n).read_text(encoding="utf-8").replace("\r\n", "\n") for n in ("guest_hooks.cpp", "renderer.cpp", "app_bridge.cpp", "gpu_vulkan.cpp")}
    hooks, renderer, bridge = text["guest_hooks.cpp"], text["renderer.cpp"], text["app_bridge.cpp"]
    check("every correction of HD+ has a known place", set(ACTS) == set(profile_env("hdplus")), set(ACTS) ^ set(profile_env("hdplus")))
    for name, (_, where) in ACTS.items():
        check(f"{name} is read by the native renderer", where is None or f'"{name}"' in text[where])

    # the sky: several clears a frame, and the title's own scene clear counts, whatever came before it
    clear = body(hooks, "void OnClear(PPCContext& c)")
    call = re.search(r"constexpr uint32_t kSceneClearCall = (0x[0-9A-F]{8});", hooks)
    check("the scene's own clear wins over an earlier one of the frame", call and call.group(1) == "0x8210DDC8" and "(g_clearSeen && uint32_t(c.lr) != kSceneClearCall)" in clear, clear)
    check("it still has to be a whole clear of the scene's colour", "c.r4.u32 || !(c.r6.u32 & 0xFu)" in clear and "!= 1280u) return" in clear)
    check("Clear is seen before the title goes on, and hooked once", hooks.count("REX_HOOK_RAW(sub_82325150)") == 1 and "if (g_plumeOn) OnClear(ctx);" in hooks)

    # coming back
    submit, keep, take, drop = (body(renderer, h) for h in ("void SubmitFrame(", "  bool KeepSurface(", "  bool TakeSurface(", "  void DropSurface("))
    check("the title stands still while the app is away", "WaitWhileAway()" in submit, submit[:400])
    check("the surface is given back and taken anew", keep and take and drop and "ReleaseSurface(" in drop and "AcquireSurface()" in take, (bool(keep), bool(take), bool(drop)))
    check("nothing of the old surface is in use when it goes", "WaitForPresents()" in drop and "vkDeviceWaitIdle" in text["gpu_vulkan.cpp"])
    check("a failed acquire or present leads to a new surface", renderer.count("surfaceBad = true") >= 2)
    check("the surface is Java's present one, not SDL's kept pointer", "getNativeSurface" in bridge and "ANativeWindow_fromSurface" in bridge)
    check("the app hears of both ways", all(x in bridge for x in ("SDL_EVENT_DID_ENTER_FOREGROUND", "SDL_EVENT_WILL_ENTER_BACKGROUND")))

    java = {n: (APP / f"{n}.java").read_text(encoding="utf-8") for n in ("StartActivity", "Work", "SwitchSetup", "CardPlace")}
    check("the setup for the Switch starts with a folder on the phone", "Prepare the files for a Nintendo Switch" in java["StartActivity"] and 'CARD, "Documents")' in java["StartActivity"])
    check("an update for copying never looks at or writes settings, saves or the game", '"_new"' in java["SwitchSetup"] and "UPDATE" in java["SwitchSetup"] and "s.update(" in java["Work"])
    guide = (ROOT / "tools/portability/switch/INSTALL.txt").read_text(encoding="utf-8")
    check("the guide says the same in both languages", all(x in guide for x in ("The memory card can stay in the console", "SD kartı konsoldan çıkarmanız gerekmez", "\"Prepare Switch files.cmd\"", "Rayman 3 HD Switch update", "USB Tools")))


def constant_defaults():
    """The NDK's clang 21 (C++23) reads a reference parameter with a constant default as that default, whatever the caller passes. HD+ crown_cutout was
    refused in nine of its ten levels because of it, with every setting right. Nobody may add another one; the known one is taken out for Android."""
    sys.path.insert(0, str(ROOT / "tools/portability/android"))
    import android_fixes
    shape = re.compile(r"const\s+[\w:<>]+\s*&\s*\w+\s*=\s*(k\w+)\s*[,)]")
    texts = {p: p.read_text(encoding="utf-8", errors="replace") for d in ("tools/m2_host", "tools/native_renderer/src", "tools", "external/rexglue-sdk/include", "external/rexglue-sdk/src")
             for p in ((ROOT / d).glob("*.*") if d == "tools" else (ROOT / d).rglob("*.*")) if p.suffix in (".h", ".cpp", ".hpp", ".inl")}
    found = {(p.name, m[1]) for p, t in texts.items() for m in shape.finditer(t) if re.search(r"constexpr[^;=]*\b" + m[1] + r"\b", t)}
    check("no constant as the default of a reference but the known one", found == {("g6p127_crown_blend.h", "kMenu00CrownRecord")}, found)
    name = "include/rex/g6p127_crown_blend.h"
    text = android_fixes.change((ROOT / "tools/g6p127_crown_blend.h").read_text(encoding="utf-8"), android_fixes.CHANGES[name])
    check("Android's copy has no such default", not shape.search(text))


def program(name, data):
    check(f"{name}: the program has this renderer", b"R3PLUME scene clear color" in data and b"build_rev=v2.0.0 " in data)
    for n, (_, where) in ACTS.items():
        check(f"{name}: {n}", n.encode() in data)


def main():
    value = lambda k: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else None  # noqa: E731
    sources()
    constant_defaults()
    if value("--apk"):
        with zipfile.ZipFile(value("--apk")) as z:
            so, dex = z.read("lib/arm64-v8a/libr3hd.so"), z.read("classes.dex")
            rest = b"".join(z.read(n) for n in z.namelist() if n.endswith(".so"))
        program("Android", rest)
        check("Android: coming back is in the program", all(x in so for x in (b"surface_given_back", b"surface_taken", b"getNativeSurface")))
        check("Android: the setup into a folder of the phone", b"Rayman 3 HD Switch update/" in dex and b"Prepare the files for a Nintendo Switch" in dex)
    if value("--switch-setup"):
        with zipfile.ZipFile(value("--switch-setup")) as z:
            top = "Rayman3HD-Switch-setup/app/program/"
            program("Switch", z.read(top + "r3hd.nro"))
            from r3hd_profile_env import profile_env
            lines = dict(x.split("=", 1) for x in z.read(top + "settings_native.txt").decode().splitlines() if x.startswith("R3HD_"))
            lighter = {k for k, v in profile_env("hdplus").items() if lines.get(k) != v}
            check("Switch: its settings are HD+ but for the two lighter ones", lighter == {"R3HD_TEXTURE_FILTER", "R3HD_EDGE_SMOOTHING"}, lighter)
    print(f"G6P343_NATIVE_PICTURE {'FAIL ' + str(len(failed)) if failed else 'PASS'} {count} checks")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
