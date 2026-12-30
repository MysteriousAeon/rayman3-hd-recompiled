#!/usr/bin/env python3
"""G6-P336 automated regression: canonical HD+ parity across Switch, Android, and Plume native renderer.

Verifies:
  1. Complete canonical HD+ profile env set from tools/r3hd_profile_env.py (15 variables).
  2. Vanilla profile preservation (no forced HD+ overrides when Vanilla is selected).
  3. Plume app_bridge.cpp maps canonical R3HD_EDGE_SMOOTHING and R3HD_TEXTURE_FILTER while
     preserving explicit R3HD_NATIVE_AA / R3HD_NATIVE_FILTERING override precedence.
  4. Plume guest_hooks.cpp honors R3HD_RED_CORRECTION, R3HD_LIT_UV_SCROLL, R3HD_LAYER_COORDS,
     and R3HD_HUD_POSITION.
  5. Switch native test-package generator (dev_workflow.py) derives settings.txt from
     r3hd_profile_env.profile_env("hdplus") rather than a minimal stub, and freezes native_test_4.
  6. Switch telemetry (RexSwitchPerfCount/Resolution + SaltyNX retry throttle), optional OSD
     (disabled by default), optional docked 900p/1080p (720p default), Android soft-depth copy
     default, and PR #29 / PR #30 parity hooks are present.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "portability"))

from r3hd_profile_env import profile_env  # noqa: E402
import dev_workflow  # noqa: E402

checks = 0
failures = 0


def check(cond: bool, msg: str) -> None:
    global checks, failures
    checks += 1
    if not cond:
        failures += 1
        print(f"FAIL: {msg}", file=sys.stderr)


def main() -> int:
    hdplus = profile_env("hdplus")
    vanilla = profile_env("vanilla")

    expected_keys = {
        "R3HD_LAYER_COORDS",
        "R3HD_TEXTURE_ORIENT",
        "R3HD_RED_CORRECTION",
        "R3HD_SKY_CLEAR",
        "R3HD_LIT_UV_SCROLL",
        "R3HD_POWER_SWIRL",
        "R3HD_BEAM_COLOR",
        "R3HD_LOCKON_COLOR",
        "R3HD_CROWN_CUTOUT",
        "R3HD_SEAMLESS_LOOPS",
        "R3HD_TEXTURE_FILTER",
        "R3HD_EDGE_SMOOTHING",
        "R3HD_SAVING_BOX",
        "R3HD_COMBO_CLOSE",
        "R3HD_GAMEPLAY_SUBTITLES",
    }
    check(expected_keys.issubset(hdplus.keys()), f"canonical HD+ keys present ({len(hdplus)})")
    check(hdplus["R3HD_POWER_SWIRL"] == "restored", "HD+ power swirl restored")
    check(hdplus["R3HD_COMBO_CLOSE"] == "delayed", "HD+ combo close delayed")
    check(hdplus["R3HD_SKY_CLEAR"] == "background", "HD+ sky clear background")
    check(vanilla["R3HD_POWER_SWIRL"] == "original", "Vanilla preserves original power swirl")
    check(vanilla["R3HD_COMBO_CLOSE"] == "original", "Vanilla preserves original combo close")
    check(vanilla["R3HD_SKY_CLEAR"] == "original", "Vanilla preserves original sky clear")
    check(vanilla["R3HD_TEXTURE_FILTER"] == "original", "Vanilla preserves original texture filter")
    check(vanilla["R3HD_EDGE_SMOOTHING"] == "original", "Vanilla preserves original edge smoothing")

    app_bridge = (ROOT / "tools/native_renderer/src/app_bridge.cpp").read_text(encoding="utf-8")
    for token in (
        'std::getenv("R3HD_NATIVE_AA")',
        'std::getenv("R3HD_EDGE_SMOOTHING")',
        'std::getenv("R3HD_NATIVE_FILTERING")',
        'std::getenv("R3HD_TEXTURE_FILTER")',
        'ApplySetting("plume_aa"',
        'ApplySetting("plume_game_filtering", 1)',
        'ApplySetting("plume_anisotropy", 4)',
        'ApplySetting("plume_anisotropy", 16)',
        'R3PLUME hdplus_settings',
    ):
        check(token in app_bridge, f"app_bridge.cpp contains {token}")
    # Verify explicit R3HD_NATIVE_* override precedes canonical R3HD_* fallback
    check(
        app_bridge.index('std::getenv("R3HD_NATIVE_AA")') < app_bridge.index('std::getenv("R3HD_EDGE_SMOOTHING")'),
        "R3HD_NATIVE_AA takes precedence over R3HD_EDGE_SMOOTHING",
    )
    check(
        app_bridge.index('std::getenv("R3HD_NATIVE_FILTERING")') < app_bridge.index('std::getenv("R3HD_TEXTURE_FILTER")'),
        "R3HD_NATIVE_FILTERING takes precedence over R3HD_TEXTURE_FILTER",
    )

    guest_hooks = (ROOT / "tools/native_renderer/src/guest_hooks.cpp").read_text(encoding="utf-8")
    for token in (
        'FixOn("R3HD_RED_CORRECTION", "bypass")',
        'FixOn("R3HD_LIT_UV_SCROLL", "applied")',
        'FixOn("R3HD_LAYER_COORDS", "separate")',
        'FixOn("R3HD_HUD_POSITION", "edges")',
    ):
        check(token in guest_hooks, f"guest_hooks.cpp contains {token}")

    renderer = (ROOT / "tools/native_renderer/src/renderer.cpp").read_text(encoding="utf-8")
    for token in (
        "RexSwitchPerfResolution(internalW, internalH)",
        "RexSwitchPerfCount(0)",
        "R3HD_PLUME_OSD",
        "BuildPlumeOsd",
        "R3HD_PLUME_HANDHELD_RES",
        "R3HD_PLUME_DOCKED_RES",
        "R3PLUME switch_res",
        "R3PLUME soft_depth=",
        "build_rev=\" R3HD_NATIVE_BUILD_REV",
    ):
        check(token in renderer, f"renderer.cpp contains {token}")

    salty = (ROOT / "tools/portability/switch/app/saltynx_telemetry.h").read_text(encoding="utf-8")
    check("last_retry_tick_" in salty and "19200000ull" in salty, "SaltyNX busy retries rate-limited to >=1s")

    m2_trace = (ROOT / "tools/m2_host/m2_trace.cpp").read_text(encoding="utf-8")
    check("REX_HOOK_RAW(sub_82196290)" in m2_trace and "REX_HOOK_RAW(sub_8218C338)" in m2_trace, "PR #30 hooks present")

    wf_src = (ROOT / "tools/portability/dev_workflow.py").read_text(encoding="utf-8")
    check('from r3hd_profile_env import profile_env' in wf_src, "dev_workflow.py generates Switch settings from profile_env")
    check(dev_workflow.FROZEN_WRITE_RE.search("D:/Projects/rayman3hd-recomp-data/native_test_4/x") is not None, "native_test_4 frozen")
    check(dev_workflow.FROZEN_WRITE_RE.search("D:/Projects/rayman3hd-recomp-data/native_test_5/x") is not None, "native_test_5 frozen")

    print(f"G6P336_HDPLUS_NATIVE_PARITY {'FAIL' if failures else 'PASS'} checks={checks} failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
