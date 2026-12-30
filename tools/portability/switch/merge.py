#!/usr/bin/env python3
"""The runtime for the Switch study: the console's platform layer of nfsmw-nx put into this project's patched ReXGlue SDK.

    merge.py BASE NX OURS OUT      four folders: SDK v0.10.0; the sdk folder of StevensND/nfsmw-nx at NX_PIN; the patched SDK with the
                                   ARM64 corrections; the result

All three come from the same SDK version, so each file is a three-way merge. Kept from this project: everything that carries its fixes
(audio, XMA, kernel, overlays, renderer, file devices). Taken from NX: how the console starts, waits, maps memory, shows a window and plays
sound. Its author published this layer first (2026-09-27) and gives it under the SDK's BSD-3 licence, "so they can be reused by other ports"
(README.md and THIRD_PARTY_NOTICES.md there; the rest of that repository is GPL-3 and is not used). Until 2026-12-26 the same files came from
the fork nx-mod/rexglue-sdk-nx, whose own additions name sources without a licence; none of them is needed here (D-541)."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

NX_PIN = "66611e3dc6"
NOT_USED = re.compile(r"src/ui/switch_(saltynx|sysclk)\.cpp")                 # clients of other console tools (D-541)
PARTS = ("src", "include", "cmake", "resources", "switch_compat")
FILES = ("CMakeLists.txt", "LICENSE", "thirdparty/CMakeLists.txt", "thirdparty/FFmpeg/config.h",
         "thirdparty/FFmpeg/config_switch_aarch64.h")
OURS = re.compile(r"src/audio/xma_|src/audio/sdl/|include/rex/audio/(xma|sdl)|src/kernel/xam/|src/kernel/xboxkrnl/xboxkrnl_(audio|audio_xma|io)\.cpp"
                  r"|(src|include/rex)/codegen/|(src|include/rex)/(ui|graphics)/vulkan/|resources/|(src|include/rex)/ui/overlay/|(src|include/rex)/filesystem/devices/|src/system/xam/"
                  r"|(src|include/rex)/system/(xevent|xfile)\.|include/rex/ppc|(src|include/rex)/(ui|graphics)/.*(presenter|primitive_processor|command_processor)\."
                  r"|(src|include/rex)/filesystem/(virtual_file_system|file)\.|(src|include/rex)/input/input_system\.|(src|include/rex)/ui/imgui_drawer\.")
THEIRS = {"cmake/rexglue_install.cmake", "src/audio/CMakeLists.txt"}   # where both sides changed the same lines
BOTH_FIRST = {"src/core/threading_posix.cpp"}                          # first such place: both; the others: ours
MINE = {"src/system/xthread.cpp"}                                      # both made the same warning come once: ours
CONFLICT = re.compile(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", re.S)


def files(root: Path) -> set[str]:
    out = {f for f in FILES if (root / f).is_file()}
    for part in PARTS:
        out |= {p.relative_to(root).as_posix() for p in (root / part).rglob("*") if p.is_file()}
    return out


def read(root: Path, name: str):
    p = root / name
    return p.read_bytes().replace(b"\r\n", b"\n") if p.is_file() else None


def three_way(name: str, base: bytes, nx: bytes, ours: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as t:
        paths = []
        for label, data in (("ours", ours), ("base", base), ("nx", nx)):
            (Path(t) / label).write_bytes(data)
            paths.append(str(Path(t) / label))
        r = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True)
    if r.returncode == 0:
        return r.stdout
    if not 0 < r.returncode < 128:
        sys.exit(f"{name}: git merge-file failed: {r.stderr.decode()}")
    if name not in THEIRS | BOTH_FIRST | MINE:
        sys.exit(f"{name}: {r.returncode} places changed on both sides, and no rule for them")
    seen = 0

    def pick(m):
        nonlocal seen
        seen += 1
        return m[2] if name in THEIRS else m[1] + m[2] if name in BOTH_FIRST and seen == 1 else m[1]
    return CONFLICT.sub(pick, r.stdout.decode()).encode()


def merge(base: Path, nx: Path, ours: Path):
    for name in sorted(files(base) | files(nx) | files(ours)):
        b, n, o = read(base, name), read(nx, name), read(ours, name)
        if n == b or OURS.match(name):
            result = o
        elif o == b or o == n:
            result = n
        elif None in (b, n, o):
            sys.exit(f"{name}: added or removed on one side and changed on the other")
        else:
            result = three_way(name, b, n, o)
        if result is not None and not NOT_USED.match(name):
            yield name, result


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    base, nx, ours, out = map(Path, sys.argv[1:])
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty")
    count = 0
    for name, data in merge(base, nx, ours):
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
        count += 1
    print(count, "files")
