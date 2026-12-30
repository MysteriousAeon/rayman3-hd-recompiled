#!/usr/bin/env python3
"""G6-P239 (D-465) regression: damaged voice and movie material and damaged mod plans never harm anything.

usage: python tools/g6p239_damaged_mods_regression.py [CASES [SEED]]

Everything is synthetic and the damage is repeatable (fixed seed). 1: movies, WAV files and sound banks with random
damage reach r3hd_media.py: only its own MediaError may come out, and what it accepts must be consistent. 2: with a C++
compiler, damaged plans reach the runtime's own plan reader and read path (tools/m33_mod_plan_damage_test.cpp)."""
from __future__ import annotations

import io
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import r3hd_media as media  # noqa: E402

EDGES = (0, 1, 2, 3, 4, 65535, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFE, 0xFFFFFFFF)


def damage(r: random.Random, data: bytes) -> bytes:
    b = bytearray(data)
    for _ in range(r.randint(1, 4)):
        at = r.randrange(max(len(b), 1))
        kind = r.randrange(5)
        if kind == 0 and b:
            b[at] = r.randrange(256)
        elif kind == 1 and len(b) >= 4:
            struct.pack_into(r.choice("<>") + "I", b, min(at & ~3, len(b) - 4), r.choice(EDGES))
        elif kind == 2:
            del b[at:at + r.randint(1, 60)]
        elif kind == 3:
            b[at:at] = r.randbytes(r.randint(1, 60))
        elif kind == 4:
            other = r.randrange(max(len(b), 1))
            b[at:at + 8] = b[other:other + 8]
    return bytes(b)


def media_cases(cases: int, seed: int, folder: Path) -> int:
    r = random.Random(seed)
    movie = media.make_movie()
    old = media.bink_header(io.BytesIO(movie), len(movie))
    sounds = folder / media.SOUND_DIR
    sounds.mkdir(parents=True)
    (sounds / "Stream.h00").write_bytes(bytes(4096))
    record = media.make_wave_record(0, 1024, 9984, 22041, ((100, b"A"), (9000, b"B")), b"STREAM.H00")
    bank = media.make_bank([(b"VD_A", {"en": record, "fr": record})])
    wav = media.read_wav(media.make_wav())
    accepted = 0
    for n in range(cases):
        try:
            if n % 3 == 0:
                tracks = r.choice([(1,), (1, 2, 3, 4, 5), ()])
                b = damage(r, media.make_movie(frames=r.randint(1, 9), ids=tracks))
                media.movie_fits(media.scan_movie(io.BytesIO(b), len(b)), old)
            elif n % 3 == 1:
                sound = media.read_wav(damage(r, media.make_wav(frames=r.randint(1500, 4000))))
                assert len(sound["pcm"]) == 2 * sound["frames"], "an accepted sound has all its samples"
            else:
                (sounds / "one.hxx").write_bytes(damage(r, bank))
                assert all(len(change[2]) for change in media.VoicePlacer(folder).add("VD_A", "en", wav)), "no empty change"
            accepted += 1
        except media.MediaError:
            pass
    return accepted


def plan_cases(plans: int, seed: int, folder: Path) -> str:
    fixed = Path(r"C:\Program Files\LLVM\bin\clang++.exe")
    cxx = shutil.which("clang++") or (str(fixed) if fixed.is_file() else None) or shutil.which("g++")
    if not cxx:
        return "SKIPPED without a C++ compiler"
    exe = folder / "plan_damage.exe"
    built = subprocess.run([cxx, "-std=c++20", "-O2", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                            str(TOOLS / "m33_mod_plan_damage_test.cpp"), "-o", str(exe)], capture_output=True, text=True, errors="replace")
    if built.returncode:
        raise SystemExit("G6P239_DAMAGED_MODS_REGRESSION FAIL compile " + built.stderr[-1500:])
    ran = subprocess.run([str(exe), str(seed), str(plans)], capture_output=True, text=True, timeout=300)
    if ran.returncode:
        raise SystemExit("G6P239_DAMAGED_MODS_REGRESSION FAIL " + ran.stdout + ran.stderr)
    return ran.stdout.strip()


def main() -> int:
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 239
    with tempfile.TemporaryDirectory(prefix="g6p239_") as folder:
        accepted = media_cases(cases, seed, Path(folder) / "game")
        print(plan_cases(max(cases // 5, 50), seed, Path(folder)))
    ok = 0 < accepted < cases  # both ways were reached
    print(f"G6P239_DAMAGED_MODS_REGRESSION {'PASS' if ok else 'FAIL'} material={cases} accepted={accepted}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
