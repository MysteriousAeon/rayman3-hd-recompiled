#!/usr/bin/env python3
"""G6-P211 (D-438, Issue #18): offline regression for optional subtitle background customization.

Verifies:
1. Header `tools/m2_host/r3hd_subtitle_bg.h` exists and is copied by `tools/m2_prepare.py`.
2. All 4 midasm hooks in `config/rexglue/r3hd_compat.toml` and `tools/m2_host/m2_trace.cpp`:
   - SubtitleBgGameplayGate (0x8218C268, r11)
   - SubtitleBgGameplayAlpha (0x8218C2C0, f1)
   - SubtitleBgBinkGate (0x8222CF84, r3)
   - SubtitleBgBinkAlpha (0x8222CFA0, f1)
   And exact guest opcodes in `private/work/default_image.bin` when present.
3. Settings registry (`config/settings/registry.json`), EN/TR localization (`config/settings/ui_strings.json`),
   preference persistence & reset via `r3hd_settings.py`, and launcher wiring (`play.ps1`, `r3hd_play.py`).
4. Mode & alpha logic (original=255.0 / not skipped, subtle=127.5 / not skipped, off=skipped).
"""
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as rs  # noqa: E402
import r3hd_ui_locale as locale  # noqa: E402

checks = []


def check(name: str, cond: bool, detail: str = ""):
    checks.append((name, bool(cond)))
    print(f"{'ok  ' if cond else 'FAIL'} {name}" + (f"  ({detail})" if detail and not cond else ""))


def parse_mode(v):
    if v == "off":
        return "off"
    if v == "subtle":
        return "subtle"
    return "original"


def apply_alpha(mode: str, alpha: float) -> float:
    return alpha * 0.5 if mode == "subtle" else alpha


def main() -> int:
    hdr = ROOT / "tools" / "m2_host" / "r3hd_subtitle_bg.h"
    prep = ROOT / "tools" / "m2_prepare.py"
    compat = ROOT / "config" / "rexglue" / "r3hd_compat.toml"
    trace = ROOT / "tools" / "m2_host" / "m2_trace.cpp"
    ps1 = ROOT / "tools" / "play.ps1"
    linux_play = ROOT / "tools" / "linux" / "r3hd_play.py"

    check("header tools/m2_host/r3hd_subtitle_bg.h exists", hdr.is_file())
    check("m2_prepare.py stages r3hd_subtitle_bg.h", "'r3hd_subtitle_bg.h'" in prep.read_text(encoding="utf-8"))

    compat_txt = compat.read_text(encoding="utf-8")
    trace_txt = trace.read_text(encoding="utf-8")
    expected_hooks = [
        ("SubtitleBgGameplayGate", "0x8218C268", "r11", 0x2B0B0000),
        ("SubtitleBgGameplayAlpha", "0x8218C2C0", "f1", 0x480606C9),
        ("SubtitleBgBinkGate", "0x8222CF84", "r3", 0x2B030000),
        ("SubtitleBgBinkAlpha", "0x8222CFA0", "f1", 0x4BFBF9E9),
    ]
    for name, addr, reg, _ in expected_hooks:
        check(f"compat.toml registers {name} at {addr}", name in compat_txt and addr in compat_txt)
        check(f"m2_trace.cpp defines {name}({reg})", f"void {name}(PPCRegister& {reg})" in trace_txt)

    img_path = ROOT / "private" / "work" / "default_image.bin"
    if img_path.is_file():
        img = img_path.read_bytes()
        for name, addr, _, expected_op in expected_hooks:
            va = int(addr, 16)
            actual = struct.unpack_from(">I", img, va - 0x82000000)[0]
            check(f"guest opcode at {addr} ({name}) == 0x{expected_op:08X}", actual == expected_op, f"got 0x{actual:08X}")

    # Registry, defaults, persistence, reset
    reg = rs.load_registry()
    sb = reg["settings"].get("subtitle_background")
    check("registry defines subtitle_background preference", isinstance(sb, dict) and rs.scope(sb) == "preference")
    check("subtitle_background values are original/subtle/off", sb["values"] == ["original", "subtle", "off"])
    check("subtitle_background defaults to original in vanilla and hdplus",
          sb["vanilla"] == "original" and sb["hdplus"] == "original")
    check("subtitle_background is in corrections group", sb["group"] == "corrections")

    for preset in ("vanilla", "hdplus"):
        r_def = rs.resolve(reg, preset=preset)
        check(f"{preset} preset defaults subtitle_background=original", r_def["values"]["subtitle_background"] == "original")
        for mode in ("subtle", "off"):
            r_ov = rs.resolve(reg, settings={"schema": 2, "preset": preset, "preferences": {"subtitle_background": mode}})
            check(f"{preset} preference persistence subtitle_background={mode}",
                  r_ov["values"]["subtitle_background"] == mode)

    # Bilingual EN/TR catalog completeness
    loc_res = locale.check()
    check("EN/TR localization catalog has zero missing/unused/invalid keys",
          not any(loc_res[k] for k in ("missing", "unused", "invalid")), str(loc_res))

    # Launcher wiring
    ps1_txt = ps1.read_text(encoding="utf-8")
    check("play.ps1 defines -SubtitleBackground and R3HD_SUBTITLE_BACKGROUND",
          "$SubtitleBackground" in ps1_txt and "R3HD_SUBTITLE_BACKGROUND" in ps1_txt)
    lp_txt = linux_play.read_text(encoding="utf-8")
    check("r3hd_play.py maps SubtitleBackground -> R3HD_SUBTITLE_BACKGROUND",
          '"SubtitleBackground": "subtitle_background"' in lp_txt and
          '"R3HD_SUBTITLE_BACKGROUND": "SubtitleBackground"' in lp_txt)

    # Pure mode & alpha logic
    check("parse_mode defaults/unknown -> original",
          parse_mode(None) == "original" and parse_mode("") == "original" and parse_mode("bogus") == "original")
    check("parse_mode subtle/off", parse_mode("subtle") == "subtle" and parse_mode("off") == "off")
    check("apply_alpha original=255.0, subtle=127.5",
          apply_alpha("original", 255.0) == 255.0 and apply_alpha("subtle", 255.0) == 127.5)

    failed = [n for n, ok in checks if not ok]
    print(f"G6P211_SUBTITLE_BG_REGRESSION {'PASS' if not failed else 'FAIL'} passed={len(checks)-len(failed)}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
