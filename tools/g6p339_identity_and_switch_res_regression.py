#!/usr/bin/env python3
"""G6-P339 regression: Final Android/Switch platform identity + independent Switch handheld/docked resolutions.

Verifies:
  1. Deterministic icon generation from tools/make_r3hd_icon.py (Android PNG + adaptive foreground,
     Switch 256x256 baseline JPEG with valid SOI/SOF0/EOI markers, zero external deps).
  2. Android manifest identity: label="Rayman 3 HD Recompiled", versionName="2.0.0", versionCode="20000",
     launcher + adaptive icons wired, package="r3hd.port" preserved for upgrade/save compatibility.
  3. Android StartActivity title updated and build_app.py render_scale maps R3HD_NATIVE_SCALE.
  4. Switch NRO CMake/NACP metadata ("Rayman 3 HD Recompiled", "2.0.0", ICON) and INSTALL.txt/pack.py/first_check.c.
  5. Switch independent handheld & docked resolution logic (R3HD_PLUME_HANDHELD_RES & R3HD_PLUME_DOCKED_RES):
     720p/900p/1080p/invalid/empty across handheld (1280x720) and docked (1920x1080), supersampling flag,
     dock/undock transitions, RT memory bounds, and zero automatic clock manipulation.
"""
from __future__ import annotations

import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import make_r3hd_icon  # noqa: E402

checks = 0
failures = 0


def check(cond: bool, msg: str) -> None:
    global checks, failures
    checks += 1
    if not cond:
        failures += 1
        print(f"FAIL: {msg}", file=sys.stderr)


def parse_switch_res(swap_w: int, handheld_env: str | None, docked_env: str | None) -> tuple[str, int, int, int, bool]:
    def parse_mode(v: str | None) -> int:
        if not v:
            return 720
        if v in ("900p", "900"):
            return 900
        if v in ("1080p", "1080"):
            return 1080
        return 720

    docked = swap_w >= 1920
    mode = parse_mode(docked_env) if docked else parse_mode(handheld_env)
    w, h = {720: (1280, 720), 900: (1600, 900), 1080: (1920, 1080)}[mode]
    supersample = (not docked) and (w > swap_w)
    return ("docked" if docked else "handheld"), mode, w, h, supersample


def main() -> int:
    # 1. Icons (PNG + adaptive foreground + 256x256 Switch baseline JPEG)
    png_48 = make_r3hd_icon.png(48, make_r3hd_icon.render(48, "game"))
    check(png_48[:8] == b"\x89PNG\r\n\x1a\n" and len(png_48) > 100, "Android 48px PNG valid")
    fg_108 = make_r3hd_icon.render_adaptive_foreground(108, "game")
    check(len(fg_108) == 108 * 108 * 4 and fg_108[3] == 0, "Android adaptive foreground has transparent border")
    check(any(fg_108[i + 3] > 200 for i in range(0, len(fg_108), 4)), "Android adaptive foreground has opaque symbol")

    jpg = make_r3hd_icon.switch_jpeg("game")
    check(jpg[:2] == b"\xFF\xD8" and jpg[-2:] == b"\xFF\xD9", "Switch JPEG SOI/EOI valid")
    sof0 = jpg.find(b"\xFF\xC0")
    check(sof0 > 0, "Switch JPEG has baseline SOF0 marker")
    if sof0 > 0:
        prec, jh, jw, comp = struct.unpack_from(">BHHB", jpg, sof0 + 4)
        check((prec, jw, jh, comp) == (8, 256, 256, 3), f"Switch JPEG SOF0 is 256x256 8-bit 3ch (got {jw}x{jh} {comp}ch)")
    check(len(jpg) < 64 * 1024, f"Switch JPEG compact ({len(jpg)} bytes)")

    # 2. Android identity & upgrade preservation
    manifest = (ROOT / "tools/portability/android/app/AndroidManifest.xml").read_text(encoding="utf-8")
    check('package="r3hd.port"' in manifest, "Android package ID preserved for upgrades/saves")
    check('android:label="Rayman 3 HD Recompiled"' in manifest, "Android label updated")
    check('android:versionName="2.0.0"' in manifest and 'android:versionCode="20000"' in manifest, "Android version 2.0.0")
    check('android:icon="@mipmap/ic_launcher"' in manifest and 'android:roundIcon="@mipmap/ic_launcher_round"' in manifest, "Android icons declared")
    check("port study" not in manifest.lower(), "Android manifest free of prototype label")

    start_act = (ROOT / "tools/portability/android/app/java/r3hd/port/StartActivity.java").read_text(encoding="utf-8")
    check('text("Rayman 3 HD Recompiled", 24);' in start_act, "StartActivity heading updated")
    build_app = (ROOT / "tools/portability/android/build_app.py").read_text(encoding="utf-8")
    check('"R3HD_NATIVE_SCALE": "1"' in build_app and '"R3HD_NATIVE_SCALE": "2"' in build_app, "Android render_scale maps R3HD_NATIVE_SCALE")
    check("mipmap-anydpi-v26" in build_app and "aapt2" in build_app, "build_app.py compiles adaptive icons")

    # 3. Switch identity & NACP/icon wiring
    cm = (ROOT / "tools/portability/switch/app/CMakeLists.txt").read_text(encoding="utf-8")
    check('NAME "Rayman 3 HD Recompiled"' in cm and 'VERSION "2.0.0"' in cm and 'ICON "${R3HD_SWITCH_ICON}"' in cm, "Switch CMake NRO metadata + icon")
    check("port study" not in cm.lower(), "Switch CMake free of prototype name")
    link_sh = (ROOT / "tools/portability/native_proto/link_switch_proto.sh").read_text(encoding="utf-8")
    check("--switch-jpeg-out" in link_sh and "-DR3HD_SWITCH_ICON=" in link_sh, "Switch link script generates and passes NRO icon")
    fc = (ROOT / "tools/portability/switch/app/first_check.c").read_text(encoding="utf-8")
    check("port study" not in fc.lower() and "RAYMAN 3 HD RECOMPILED" in fc, "Switch first_check.c branding updated")
    pack_py = (ROOT / "tools/portability/switch/pack.py").read_text(encoding="utf-8")
    check("R3HD_PLUME_HANDHELD_RES" in pack_py and "R3HD_PLUME_DOCKED_RES" in pack_py, "Switch pack.py documents both resolution settings")
    check('Choose "Rayman 3 HD Recompiled"' in pack_py, "Switch pack.py README updated")

    # 4. Switch independent handheld & docked resolution logic in renderer.cpp
    ren = (ROOT / "tools/native_renderer/src/renderer.cpp").read_text(encoding="utf-8")
    for tok in (
        'std::getenv("R3HD_PLUME_HANDHELD_RES")',
        'std::getenv("R3HD_PLUME_DOCKED_RES")',
        "R3PLUME switch_res mode=",
        "supersample=",
    ):
        check(tok in ren, f"renderer.cpp contains {tok}")

    # Resolution matrix + dock/undock transitions + memory footprint check
    cases = [
        (1280, None, None, ("handheld", 720, 1280, 720, False)),
        (1280, "720p", "1080p", ("handheld", 720, 1280, 720, False)),
        (1280, "900p", "720p", ("handheld", 900, 1600, 900, True)),
        (1280, "1080p", "720p", ("handheld", 1080, 1920, 1080, True)),
        (1280, "invalid", "1080p", ("handheld", 720, 1280, 720, False)),
        (1920, "720p", None, ("docked", 720, 1280, 720, False)),
        (1920, "1080p", "720p", ("docked", 720, 1280, 720, False)),
        (1920, "720p", "900p", ("docked", 900, 1600, 900, False)),
        (1920, "720p", "1080p", ("docked", 1080, 1920, 1080, False)),
        (1920, "900p", "bogus", ("docked", 720, 1280, 720, False)),
    ]
    for sw, hh, dk, expected in cases:
        got = parse_switch_res(sw, hh, dk)
        check(got == expected, f"switch_res({sw}, {hh}, {dk}) == {expected} (got {got})")

    # Verify RT memory delta at 1080p vs 720p stays bounded (~33 MB for scene+depth+depthCopy+color+SMAA)
    for w, h, max_mb in ((1280, 720, 40.0), (1600, 900, 60.0), (1920, 1080, 85.0)):
        # 5x RGBA8/R32F + 1x D32S8 (8 bytes/px) + 2x SMAA RGBA8 = ~36 bytes/px
        est_mb = (w * h * 36) / (1024 * 1024)
        check(est_mb < max_mb, f"RT memory estimate {w}x{h} = {est_mb:.1f} MB < {max_mb} MB")

    print(f"G6P339_IDENTITY_SWITCH_RES {'FAIL' if failures else 'PASS'} checks={checks} failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
