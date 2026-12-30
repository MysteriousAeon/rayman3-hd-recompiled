#!/usr/bin/env python3
"""The basic graphics of D-510 for the ports, which have no launcher: what a start uses after two starts in a row that ended before the first
picture. From the project's own registry, so a port cannot drift from the PC."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def basic() -> dict:
    """{"env": {name: value}, "args": [option]}; both count after everything else. An empty value takes the variable away."""
    sys.path[:0] = [p for p in (str(ROOT / "tools"), str(ROOT / "tools/linux")) if p not in sys.path]
    import r3hd_play
    import r3hd_settings
    registry = r3hd_settings.load_registry()
    values = r3hd_settings.safe_values(registry)
    variable = {v: k for k, v in r3hd_play.ENV_FROM_PARAM.items()}
    env = dict(r3hd_settings.frame_rate_plan("60", values.pop("frame_gen"))["env"])
    args = [f"--resolution_scale={values.pop('render_scale')}"]
    env.update({variable[registry["settings"][k]["launcher"]]: v for k, v in values.items()})
    env["R3HD_RENDERER"] = "xenos"   # G6-P338: the native renderer is a choice of the settings that basic graphics take back
    return {"env": dict(sorted(env.items())), "args": args}


if __name__ == "__main__":
    print(json.dumps(basic(), indent=1))
