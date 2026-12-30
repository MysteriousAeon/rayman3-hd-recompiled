#!/usr/bin/env python3
"""r3hd_profile_env.py [hdplus|vanilla] : the environment variables of a profile, for tests that start the game directly.

A game started without play.ps1 or r3hd_play.py is Vanilla. Comparisons use HD+ unless Vanilla itself is the question, so:
    env $(python tools/r3hd_profile_env.py) python tools/m9_license_run.py ...
Values come from config/settings/registry.json, names from the Linux launcher's table (the same as play.ps1's).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "linux")]
import r3hd_play  # noqa: E402
import r3hd_settings  # noqa: E402


def profile_env(preset="hdplus"):
    """{variable: value} of the profile settings that differ between Vanilla and HD+ or are active HD corrections."""
    registry = r3hd_settings.load_registry()
    keys = {s["launcher"]: (k, s) for k, s in registry["settings"].items() if s.get("launcher")}
    values = r3hd_settings.resolve(registry, preset=preset)["values"]
    out = {}
    for variable, parameter in r3hd_play.ENV_FROM_PARAM.items():
        key, setting = keys[parameter]
        if setting["vanilla"] != setting["hdplus"] or (
            setting.get("category") == "hd_correction" and values[key] != "original"
        ):
            out[variable] = values[key]
    return out


if __name__ == "__main__":
    preset = sys.argv[1] if len(sys.argv) > 1 else "hdplus"
    if preset not in ("hdplus", "vanilla"):
        sys.exit(__doc__)
    print(" ".join(f"{k}={v}" for k, v in profile_env(preset).items()))
