#!/usr/bin/env python3
"""Fetches the two dependencies of the native renderer at the commits pinned in config/build/toolchain.json:

  external/plume  render API (Direct3D 12 and Vulkan), MIT; plume_d3d12.patch and plume_vulkan.patch are applied to it
  external/smaa   shader and lookup tables of the anti-aliasing, MIT

An existing checkout is only accepted at its pin; it is never reset or deleted. May run again.

    python tools/native_renderer/fetch.py [--check]
"""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_bootstrap as boot  # noqa: E402  (git helpers and refusals of the SDK checkout)

PATCHES = [  # patch, file and text that show that it has been applied
    ("plume_d3d12.patch", "plume_d3d12.h", "lastCloseResult"),
    ("plume_vulkan.patch", "CMakeLists.txt", "PLUME_NATIVE_SURFACE_ENABLED"),
]


def fetch(pin: dict, check: bool):
    path, want = ROOT / pin["path"], pin["commit"]
    if not path.exists():
        if check:
            raise boot.Refusal("NOT_FETCHED", f"{pin['path']}: run python tools/native_renderer/fetch.py")
        path.parent.mkdir(exist_ok=True)
        boot.git("clone", "--no-checkout", pin["repository"], str(path), capture=False)
        boot.git("-C", str(path), "checkout", "--detach", want, capture=False)
    head = boot.head_of(path)
    if head != want:
        raise boot.Refusal("PIN_MISMATCH", f"{pin['path']} is at {head or 'no commit'}, the build is pinned to {want}")
    subs = pin.get("submodules", {})
    if any(boot.head_of(path / name) != commit for name, commit in subs.items()):
        if check:
            raise boot.Refusal("SUBMODULES", f"{pin['path']}: submodules are missing")
        boot.git("-C", str(path), "submodule", "update", "--init", "--depth", "1", *subs, capture=False)
        for name, commit in subs.items():
            if boot.head_of(path / name) != commit:
                raise boot.Refusal("SUBMODULE_PIN_MISMATCH", f"{pin['path']}/{name}")
    print(f"native renderer: {pin['path']} at {want[:12]}")


def main() -> int:
    check = "--check" in sys.argv[1:]
    try:
        pins = boot.manifest()["native_renderer"]
        for name in ("plume", "smaa"):
            fetch(pins[name], check)
        plume = ROOT / pins["plume"]["path"]
        for patch, file, mark in PATCHES:
            if mark in (plume / file).read_text(encoding="utf-8"):
                continue
            if check:
                raise boot.Refusal("PLUME_NOT_PATCHED", f"{patch}: run python tools/native_renderer/fetch.py")
            r = subprocess.run(["git", "-C", str(plume), "apply", "--ignore-whitespace", str(HERE / patch)])
            if r.returncode:
                raise boot.Refusal("PLUME_PATCH", f"{patch} does not apply")
            print("native renderer: applied", patch)
    except boot.Refusal as e:
        print(f"NATIVE_RENDERER_FETCH FAIL {e}")
        return 2
    print("NATIVE_RENDERER_FETCH OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
