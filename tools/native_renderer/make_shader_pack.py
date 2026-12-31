#!/usr/bin/env python3
"""Makes the shader pack of the native renderer for Vulkan from the player's own game (see src/title_shaders.h).

The title's shaders are part of the game, so a program for other people must not contain them, not even converted. This
script runs on the player's computer: port_game_shaders.py converts them, DXC compiles them to SPIR-V, and the result goes
into the cache folder of the game home. The pack is private data like the game itself: never share it.

    python3 make_shader_pack.py GAME_FOLDER PACK_FILE [--dxc PATH] [--force]
    python3 make_shader_pack.py --check PACK_FILE
    ... --target ps4        for the PlayStation 4 port: ps4/shaders/ goes before shaders/, and the recipe is another one

GAME_FOLDER is the extracted game (with psm/). Nothing happens when the pack already fits the game and this version.
DXC: --dxc, the environment variable R3HD_DXC, dxc/dxc next to this script (Linux package), or `dxc` in PATH. Its
libdxcompiler.so is found next to it, in ../lib, or in ../../lib/x64 (the layout of renderbag/dxc-bin).

Format 2, little-endian, a head of 64 bytes: "R3SP", version, number of shaders, size of the file; 16 bytes key (recipe and
the game's shaders); 16 bytes recipe; CRC-32 of everything behind the head; 12 bytes 0. Then for every shader five numbers
(kind 0 = vertex, 1 = pixel, 2 = pass; extra; sizes of name, microcode, SPIR-V) and the three blocks, each padded to a
multiple of 4. The same game, recipe and DXC give the same file on every computer.

The recipe stands for the conversion and the shared headers. The renderer takes only a pack of its own recipe
(src/shader_pack.h, and app/java/r3hd/port/ShaderPack.java for Android), so a pack of another version is noticed before the
emulated renderer is given up. After a change: `make_shader_pack.py --recipe` and the three places that
tools/g6p338_shader_pack_regression.py names.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import port_game_shaders as port  # noqa: E402

VERSION = 2  # kVersion in src/shader_pack.h; also to be raised when exact() changes
HEAD = 64
FLAGS = ["-spirv", "-fspv-target-env=vulkan1.0", "-fvk-use-dx-layout", "-Wno-ignored-attributes", f"-I{HERE}"]
TARGETS = ("", "ps4")  # "": every other system
KINDS = {"vs": 0, "ps": 1, "pass": 2}
ENTRY = {"vs": "R3VSMain", "ps": "R3PSMain", "pass": "PSMain"}


class PackError(Exception):
    pass


def fail(text):
    raise PackError(text)


def find_dxc(given):
    for path in (given, os.environ.get("R3HD_DXC"), HERE / "dxc/dxc", shutil.which("dxc")):
        if path and Path(path).is_file():
            return Path(path).resolve()
    fail("DXC (DirectX Shader Compiler) not found; use --dxc")


def folders(target=""):
    """Where the shaders find their headers, in this order. A target of TARGETS has headers of its own before the common ones."""
    if target not in TARGETS:
        fail(f"no target {target}")
    return ([HERE / target] if target else []) + [HERE]


def recipe(target=""):
    """What decides whether a pack fits a renderer: the conversion, its options and the shared headers. Nothing of the game."""
    h = hashlib.sha256(repr((VERSION, FLAGS[:-1], sorted(ENTRY.items()))).encode())
    for path in [Path(port.__file__), *sorted((HERE / "shaders").glob("*.hlsli"), key=lambda p: p.name)]:
        data = path.read_bytes().replace(b"\r\n", b"\n")  # a checkout of Windows is the same recipe
        h.update(f"{path.name}:{len(data)}:".encode() + data)
    for path in sorted((folders(target)[0] / "shaders").glob("*.hlsli"), key=lambda p: p.name) if target else []:
        data = path.read_bytes().replace(b"\r\n", b"\n")
        h.update(f"{target}/{path.name}:{len(data)}:".encode() + data)
    return h.digest()[:16]


def parallel(work, count):
    """[work(0), work(1), ...] on all processors; the first error stops the rest. The players' Python has no concurrent.futures."""
    results, errors, rows, lock = [None] * count, [], iter(range(count)), threading.Lock()

    def run():
        while not errors:
            with lock:
                i = next(rows, None)
            if i is None:
                return
            try:
                results[i] = work(i)
            except BaseException as e:  # noqa: BLE001 - raised again below
                errors.append(e)
    threads = [threading.Thread(target=run) for _ in range(min(count, os.cpu_count() or 1))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return results


def key(psm, target=""):
    """The recipe and the title's shaders. In an order that does not depend on the system."""
    h = hashlib.sha256(recipe(target))
    for path in sorted((p for p in psm.iterdir() if p.is_file()), key=lambda p: p.name.lower()):
        data = path.read_bytes()
        h.update(f"{path.name.lower()}:{len(data)}:".encode() + data)
    return h.digest()[:16]


def exact(spirv):
    """Marks every sum and product of a vertex shader as NoContraction, so that the driver leaves the order and the
    rounding alone. The title draws the same triangles several times with different shaders; they meet only if every shader
    gets the same position. DXC keeps `precise` for a part of them only (see R3MulMVP)."""
    words = struct.unpack(f"<{len(spirv) // 4}I", spirv)
    done, results, first_type, i = set(), [], None, 5
    while i < len(words):
        length, op = words[i] >> 16, words[i] & 0xFFFF
        if op == 71 and words[i + 2] == 42:  # OpDecorate, NoContraction
            done.add(words[i + 1])
        elif 19 <= op <= 39 and first_type is None:  # OpType*: the decorations end here
            first_type = i
        elif op in (129, 131, 133, 142, 145, 148):  # OpFAdd, FSub, FMul, VectorTimesScalar, MatrixTimesVector, Dot
            results.append(words[i + 2])
        i += length
    marks = [w for r in results if r not in done for w in (3 << 16 | 71, r, 42)]
    words = words[:first_type] + tuple(marks) + words[first_type:]
    return struct.pack(f"<{len(words)}I", *words)


def problem(data, want_recipe=None):
    """"" for a complete pack of this recipe, otherwise damaged, version or recipe. The same rules as src/shader_pack.h."""
    if len(data) < 8 or data[:4] != b"R3SP":
        return "damaged"
    if struct.unpack_from("<I", data, 4)[0] != VERSION:
        return "version"
    if len(data) < HEAD or len(data) % 4:
        return "damaged"
    count, size = struct.unpack_from("<II", data, 8)
    if size != len(data) or zlib.crc32(data[HEAD:]) != struct.unpack_from("<I", data, 48)[0]:
        return "damaged"
    at, kinds, passes = HEAD, [0, 0, 0], set()
    for _ in range(count):
        if len(data) - at < 20:
            return "damaged"
        kind, _, name, ucode, code = struct.unpack_from("<5I", data, at)
        at += 20
        sizes = [n + -n % 4 for n in (name, ucode, code)]
        if kind > 2 or not name or sum(sizes) > len(data) - at or data[at + name - 1] != 0:
            return "damaged"
        if code and (code % 4 or data[at + sizes[0] + sizes[1]:][:4] != b"\x03\x02\x23\x07"):
            return "damaged"
        kinds[kind] += 1
        if kind == 2 and code:
            passes.add(data[at:at + name - 1])
        at += sum(sizes)
    if at != len(data) or not kinds[0] or not kinds[1] or not {b"r3_shadow_apply", b"r3_red"} <= passes:
        return "damaged"
    return "" if data[32:48] == (want_recipe or recipe()) else "recipe"


def state(pack, target=""):
    """"" (usable), missing, damaged, version or recipe."""
    try:
        return problem(Path(pack).read_bytes(), recipe(target))
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "damaged"


def current(pack, want, target=""):
    try:
        data = Path(pack).read_bytes()
    except OSError:
        return False
    return not problem(data, recipe(target)) and data[16:32] == want


def make(game, pack, dxc=None, force=False, expect=None, step=None, target=""):
    """Returns True when the pack was written, False when it was up to date. An earlier pack stays until the new one is
    complete and checked. expect: the SHA-256 that the file must have. step: called for each shader, may raise to stop."""
    if not Path(game).is_dir():
        fail(f"no folder {game}")
    psm = next((p for p in Path(game).iterdir() if p.name.lower() == "psm" and p.is_dir()), None)
    if psm is None:
        fail(f"no psm folder in {game}")
    pack, want = Path(pack), key(psm, target)
    flags = [*FLAGS[:-1], *(f"-I{f}" for f in folders(target))]
    if not force and current(pack, want, target):
        return False
    dxc = find_dxc(dxc)
    env = dict(os.environ)
    libs = [str(d) for d in (dxc.parent, dxc.parent.parent / "lib",
                                dxc.parent.parent.parent / "lib" / dxc.parent.name) if d.is_dir()]
    env["LD_LIBRARY_PATH"] = os.pathsep.join(libs + [v for v in [env.get("LD_LIBRARY_PATH")] if v])
    quiet = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}  # no console for each shader
    with tempfile.TemporaryDirectory(prefix="r3hd_shaders_") as tmp:
        try:
            entries = port.convert(str(psm), tmp)
        except (SystemExit, port.PortError, OSError, struct.error) as e:
            fail(f"conversion: {e}")

        def compile_one(i):
            if step:
                step()
            kind, name, _, file, _ = entries[i]
            if file is None:
                return b""
            out = Path(tmp) / f"{i}.spv"
            stage = ["-T", "vs_6_0", "-fvk-invert-y"] if kind == "vs" else ["-T", "ps_6_0"]
            try:
                r = subprocess.run([str(dxc), *flags, *stage, "-E", ENTRY[kind], "-Fo", str(out), file], env=env,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=120, **quiet)
            except (OSError, subprocess.TimeoutExpired) as e:
                fail(f"DXC: {name}: {e}")
            if r.returncode or not out.is_file():
                fail(f"DXC: {name}: {(r.stderr or r.stdout).strip()[:2000]}")
            return exact(out.read_bytes()) if kind == "vs" else out.read_bytes()

        codes = parallel(compile_one, len(entries))
    pad = lambda b: b + bytes(-len(b) % 4)
    data = []
    for (kind, name, ucode, _, extra), code in zip(entries, codes):
        text = name.encode("latin-1") + b"\0"
        data += [struct.pack("<5I", KINDS[kind], extra, len(text), len(ucode), len(code)), pad(text), pad(ucode), pad(code)]
    data = b"".join(data)
    data = (b"R3SP" + struct.pack("<III", VERSION, len(entries), HEAD + len(data)) + want + recipe(target)
            + struct.pack("<I", zlib.crc32(data)) + bytes(12) + data)
    if problem(data, recipe(target)):
        fail("the result is not complete")
    if expect and hashlib.sha256(data).hexdigest() != expect:
        fail("the result differs from the tested one")
    pack.parent.mkdir(parents=True, exist_ok=True)
    part = pack.with_name(pack.name + ".part")
    try:
        with open(part, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if part.read_bytes() != data:
            fail("the file is not the same after writing")
        os.replace(part, pack)
    finally:
        part.unlink(missing_ok=True)
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game", type=Path, nargs="?")
    ap.add_argument("pack", type=Path, nargs="?")
    ap.add_argument("--check", type=Path, metavar="PACK_FILE")
    ap.add_argument("--recipe", action="store_true")
    ap.add_argument("--dxc")
    ap.add_argument("--target", choices=TARGETS[1:], default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.recipe:
        print(recipe(a.target).hex())
        return
    if a.check:
        bad = state(a.check, a.target)
        print(f"NATIVE_RENDERER_PACK {'FAIL ' + bad if bad else 'OK complete'} {a.check}")
        sys.exit(1 if bad else 0)
    if not a.game or not a.pack:
        ap.error("GAME_FOLDER and PACK_FILE are needed")
    try:
        written = make(a.game, a.pack, a.dxc, a.force, target=a.target)
    except PackError as e:
        raise SystemExit(f"NATIVE_RENDERER_PACK FAIL {e}")
    print(f"NATIVE_RENDERER_PACK OK {'written' if written else 'up to date'} {a.pack}")


if __name__ == "__main__":
    main()
