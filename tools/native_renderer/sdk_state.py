#!/usr/bin/env python3
"""Which version of the patch chain external/rexglue-sdk has, for build.py and build_linux.py.

Some patches skip a file that has been changed before, so the chain runs only on a clean checkout. After an update of
the repository that changes the chain, the tracked files of the SDK are put back first; its build folder stays.
"""
from pathlib import Path
import hashlib
import subprocess

TOOLS = Path(__file__).resolve().parents[1]
SDK = TOOLS.parent / "external/rexglue-sdk"


def digest(steps: list) -> str:
    """Of the patch scripts in their order, and of the headers in tools/ that they copy into the SDK."""
    h = hashlib.sha256()
    for path in [TOOLS / step for step in steps] + sorted(TOOLS.glob("*.h")):
        h.update(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def current(mark: Path, steps: list) -> bool:
    return mark.is_file() and mark.read_text(encoding="utf-8").strip() == digest(steps)


def record(mark: Path, steps: list):
    mark.write_text(digest(steps) + "\n", encoding="utf-8")


def reset():
    """The pinned state of the tracked files. Only for an SDK that the chain has changed (its mark exists)."""
    print(f"native renderer build: the patches have changed, {SDK.name} is put back to its pinned state")
    for command in (["checkout", "--", "."], ["clean", "-fdq", "-e", "out"]):
        subprocess.run(["git", "-C", str(SDK), "-c", "core.symlinks=false", "-c", "core.autocrlf=false", *command], check=True)
