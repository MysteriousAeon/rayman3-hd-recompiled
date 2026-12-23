#!/usr/bin/env python3
"""G6-P218 (D-447, Issue #20) regression: XMA stream end / start position and the seamless-loops correction; G6-P228 (D-457): exact
starts of queued music segments.

No game run. Parts that need the patched SDK build, the extracted game data or a compiler say so and are skipped without them.

1. Patch: every edit of tools/g6p218_xma_stream_end_patch.py is in the SDK tree exactly once, and the chain ends with it.
2. Title: the six hook sites carry the expected instructions, and the hooks touch registers only.
3. Header: tools/m2_host/r3hd_seamless_loops.h compiled and tested on synthetic formats (accept, refuse, fail closed).
4. Settings and launcher wiring (seamless in both presets, D-457); the music splice is staged, built and writes no guest memory.
5. Data: every wave of the banks declares a region the correction accepts.
6. Decoder: the SDK's real XmaContext plays bank waves; legacy loses the end, the fix does not, and corrected one-shots and
   loops are sample-identical to the declared region; a spliced one-shot is the same region after exactly the asked delay. Decoded samples stay in a temporary folder and are deleted.
"""
from __future__ import annotations

import array
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
SDK = ROOT / "external" / "rexglue-sdk"
GAME = Path(os.environ.get("R3HD_GAME_DIR") or ROOT / "private" / "extracted" / "5841123F")
sys.path[:0] = [str(TOOLS), str(TOOLS / "experiments" / "modding_feasibility")]
import g6p218_xma_stream_end_patch as patch  # noqa: E402
import r3hd_settings as rs  # noqa: E402

LEAD_IN = 384
checks = failures = 0
skipped: list[str] = []


def check(ok: bool, label: str, detail: object = "") -> None:
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print(f"FAIL {label}  {detail}")


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


# --- 1. patch -----------------------------------------------------------------------------------------------------
def patch_checks() -> None:
    bat = text(TOOLS / "build_milestone8.bat")
    steps = [line.split("\\")[1].split(".py")[0] for line in bat.splitlines() if line.startswith("python tools\\")]
    before_sdk = bat[:bat.index("cmake -S external/rexglue-sdk")]
    check("g6p218_xma_stream_end_patch.py || exit /b 1" in before_sdk, "the patch is replayed before the SDK configure")
    check(steps.index("g6p218_xma_stream_end_patch") > steps.index("g6p215_renderdoc_noload_patch"), "replayed after G6-P215")
    check("g6p218_seamless_loops_regression.py" in bat, "this regression runs in the production build")
    source = SDK / "src" / "audio" / "xma_context.cpp"
    if not source.is_file() or "G6-P218" not in text(source):
        skipped.append("patched SDK tree")
        return
    for rel, edits in patch.EDITS.items():
        tree = text(SDK / rel)
        for _, new in edits:
            check(tree.count(new) == 1, f"{rel}: edit applied exactly once", new[:70])


# --- 2. title -----------------------------------------------------------------------------------------------------
def title_checks() -> None:
    compat, trace = text(ROOT / "config/rexglue/r3hd_compat.toml"), text(TOOLS / "m2_host/m2_trace.cpp")
    body = trace[trace.index("static r3hd_seamless::Region SeamlessRegion"):trace.index("static r3hd_subbg::Mode SubtitleBgModeOnce")]
    for name, site in (("SeamlessPlayRegion", "0x82173534"), ("SeamlessLoopBegin", "0x82173548"), ("SeamlessLoopLength", "0x82173550"),
                       ("SeamlessFormatLoopBegin", "0x8217404C"), ("SeamlessFormatLoopLength", "0x82174050"),
                       ("SeamlessFormatLoopCount", "0x82174054")):
        check(f'address = {site}\nname = "{name}"\n' in compat, f"{name} hooks {site}")
        check(f"void {name}(" in body, f"{name} is defined")
    check(not any(word in body for word in ("REX_STORE", "memcpy", "store_and_swap")), "the hooks write no guest memory")
    image = ROOT / "private" / "work" / "default_image.bin"
    if not image.is_file():
        skipped.append("decrypted image")
        return
    data = image.read_bytes()
    for address, word, what in ((0x82173534, 0x952B0004, "stwu r9, 4(r11)"), (0x82173548, 0x91210064, "stw r9, 0x64(r1)"),
                                (0x82173550, 0x91210068, "stw r9, 0x68(r1)"), (0x8217356C, 0x392000FF, "li r9, 0xff"),
                                (0x8217520C, 0x4BFFE2F5, "bl 0x82173500"), (0x82173FE8, 0x39600000, "li r11, 0"),
                                (0x8217404C, 0x917E0028, "stw r11, 0x28(r30)"), (0x82174050, 0x917E002C, "stw r11, 0x2c(r30)"),
                                (0x82174054, 0x997E0030, "stb r11, 0x30(r30)"), (0x82174058, 0x88DF0035, "lbz r6, 0x35(r31)")):
        got = struct.unpack_from(">I", data, address - 0x82000000)[0]
        check(got == word, f"{address:08X} is `{what}`", f"{got:08X}")


# --- 3. header ----------------------------------------------------------------------------------------------------
HEADER_TEST = r'''
#include "m2_host/r3hd_seamless_loops.h"
#include <cstdio>
#include <vector>
using namespace r3hd_seamless;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
static_assert(kRecordLoopBegin == 44 && kRecordLoopLength == 48);
static void Put(uint8_t* p, uint32_t v, int n) { while (n--) { p[n] = uint8_t(v); v >>= 8; } }
struct Fmt { uint8_t b[52] = {}; Fmt(uint32_t enc, uint32_t lb, uint32_t ll) {
  Put(b, 0x166, 2); Put(b + 16, 34, 2); Put(b + 24, enc, 4); Put(b + 40, lb, 4); Put(b + 44, ll, 4); } };
static bool Is(Region r, uint32_t a, uint32_t b, uint32_t c, uint32_t d) {
  return r.play_begin == a && r.play_length == b && r.loop_begin == c && r.loop_length == d; }
int main() {
  CHECK(!ParseEnabled(nullptr)); CHECK(!ParseEnabled("")); CHECK(!ParseEnabled("original")); CHECK(!ParseEnabled("Seamless"));
  CHECK(ParseEnabled("seamless"));
  CHECK(Is(DeclaredRegion(Fmt(4096, 384, 3328).b, false), 384, 3328, 0, 0));
  CHECK(Is(DeclaredRegion(Fmt(4096, 384, 3328).b, true), 384, 0, 384, 3328));
  CHECK(Is(DeclaredRegion(Fmt(4096, 384, 3712).b, true), 384, 0, 384, 3712));   // no tail padding
  for (Fmt f : {Fmt(4096, 384, 3840), Fmt(4096, 0, 4096), Fmt(4096, 384, 0), Fmt(4096, 384, 100), Fmt(256, 384, 128),
                Fmt(4096, 384, 0xFFFFFF80)})
    for (bool loop : {false, true}) CHECK(Is(DeclaredRegion(f.b, loop), 0, 0, 0, 0));
  Fmt other(4096, 384, 3328); Put(other.b, 1, 2); CHECK(Is(DeclaredRegion(other.b, true), 0, 0, 0, 0));
  Fmt ext(4096, 384, 3328); Put(ext.b + 16, 22, 2); CHECK(Is(DeclaredRegion(ext.b, true), 0, 0, 0, 0));

  std::vector<uint8_t> memory(0x1000);
  const uint8_t* base = memory.data() - 0x40000000ll;
  const uint32_t sound = 0x40000100, descriptor = 0x40000200, format = 0x40000300, bytes = 6144;
  Put(&memory[0x118], descriptor, 4); Put(&memory[0x210], bytes << 1 | 1, 4); Put(&memory[0x218], format, 4);
  std::memcpy(&memory[0x300], Fmt(4096, 384, 3328).b, 52);
  CHECK(Is(ForSubmission(base, kCallerReturn, sound, bytes, true), 384, 0, 384, 3328));
  CHECK(Is(ForSubmission(base, kCallerReturn, sound, bytes, false), 0, 0, 0, 0));       // loop flag differs
  CHECK(Is(ForSubmission(base, kCallerReturn, sound, bytes + 2048, true), 0, 0, 0, 0));  // another buffer
  CHECK(Is(ForSubmission(base, 0x82174D30, sound, bytes, true), 0, 0, 0, 0));            // another caller
  CHECK(Is(ForSubmission(base, kCallerReturn, 0, bytes, true), 0, 0, 0, 0));
  CHECK(Is(ForSubmission(base, kCallerReturn, sound + 1, bytes, true), 0, 0, 0, 0));
  Put(&memory[0x210], bytes << 1, 4);
  CHECK(Is(ForSubmission(base, kCallerReturn, sound, bytes, false), 384, 3328, 0, 0));
  Put(&memory[0x218], 0, 4); CHECK(Is(ForSubmission(base, kCallerReturn, sound, bytes, false), 0, 0, 0, 0));
  return failures != 0;
}
'''


def compiler() -> str | None:
    return shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None)


def header_checks(tmp: Path) -> None:
    cxx = compiler() or shutil.which("g++")
    if not cxx:
        skipped.append("C++ compiler")
        return
    unit = tmp / "splice_test.exe"
    built = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{TOOLS}", str(TOOLS / "r3hd_music_splice_test.cpp"),
                            "-o", str(unit)], capture_output=True, text=True, errors="replace")
    check(built.returncode == 0, "music splice test compiles without warnings", built.stderr[-1500:])
    if built.returncode == 0:
        ran = subprocess.run([str(unit)], capture_output=True, text=True)
        check(ran.returncode == 0, "music splice test passes", ran.stdout[-1500:])
    source, exe = tmp / "header_test.cpp", tmp / "header_test.exe"
    source.write_text(HEADER_TEST, encoding="utf-8")
    built = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                            str(source), "-o", str(exe)], capture_output=True, text=True, errors="replace")
    check(built.returncode == 0, "header test compiles without warnings", built.stderr[-1500:])
    if built.returncode == 0:
        ran = subprocess.run([str(exe)], capture_output=True, text=True)
        check(ran.returncode == 0, "header test passes", ran.stdout)


# --- 4. settings --------------------------------------------------------------------------------------------------
def settings_checks() -> None:
    registry = rs.load_registry()
    entry = registry["settings"].get("seamless_loops", {})
    check(entry.get("values") == ["original", "seamless"] and rs.scope(entry) == "preset" and entry.get("category") == "hd_correction",
          "seamless_loops is a preset HD correction")
    for preset, value in (("vanilla", "seamless"), ("hdplus", "seamless")):
        check(rs.resolve(registry, preset=preset)["values"]["seamless_loops"] == value, f"{preset} resolves seamless_loops={value}")
    play, linux = text(TOOLS / "play.ps1"), text(TOOLS / "linux/r3hd_play.py")
    check("[ValidateSet('original', 'seamless')][string]$SeamlessLoops = 'seamless'" in play
          and "SeamlessLoops = 'seamless_loops'" in play and "$env:R3HD_SEAMLESS_LOOPS = $SeamlessLoops" in play
          and "$env:R3HD_SEAMLESS_LOOPS = $savedSeamlessLoops" in play, "play.ps1 sets and restores R3HD_SEAMLESS_LOOPS")
    check('"SeamlessLoops": "seamless_loops"' in linux and '"R3HD_SEAMLESS_LOOPS": "SeamlessLoops"' in linux, "r3hd_play.py maps it")
    check("'R3HD_XMA_STREAM_END'" in play.split("$saved = @{}")[0] and '"R3HD_XMA_STREAM_END"' in linux,
          "play sessions never inherit the decoder's diagnostic switch")
    prepare, splice = text(TOOLS / "m2_prepare.py"), text(TOOLS / "m2_host/r3hd_music_splice.cpp")
    check("'r3hd_seamless_loops.h'" in prepare, "m2_prepare.py stages the header")
    check(all(f"'r3hd_music_splice{e}'" in prepare for e in (".cpp", ".h", "_policy.h")) and "src/r3hd_music_splice.cpp" in prepare
          and "r3hd_music_splice.cpp" in text(TOOLS / "linux/game/CMakeLists.txt"), "the music splice is built on Windows and Linux")
    check(not any(word in splice for word in ("REX_STORE", "memcpy", "store_and_swap", "memset")), "the music splice writes no guest memory")
    stop = splice[splice.index("R3HD_WRAP(82161C70)"):splice.index("R3HD_WRAP(82174FB0)")]
    check("OnStop(it->second.draining, it->second.cut, base[sound + 12] != 0)" in stop and stop.count("return;") == 1
          and "if (stop == Stop::kIgnore) return;" in stop, "a stop is ignored only for a sound that plays out (E-735)")
    check("'R3HD_MUSIC_SPLICE'" in play.split("$saved = @{}")[0] and '"R3HD_MUSIC_SPLICE"' in linux,
          "play sessions never inherit the splice's diagnostic switch")
    check("'R3HD_DEV_MOVIES'" in play.split("$saved = @{}")[0] and '"R3HD_DEV_MOVIES"' in linux,
          "play sessions never inherit the movie prototype's switch (G6-P223)")


# --- 5. data ------------------------------------------------------------------------------------------------------
def load_waves() -> list[dict]:
    """The XMA waves of the sound banks: position, format and declared region."""
    from hx_index import parse
    folder = GAME / "GAMEDATAbin" / "WORLD" / "SOUND"
    waves: dict[tuple, dict] = {}
    for bank in sorted(folder.glob("*.[hH][xX][xX]")) if folder.is_dir() else []:
        data, _, entries, _ = parse(str(bank))
        for e in entries:
            if "WaveFileIdObj" not in e["cls"]:
                continue
            r = data[e["off"]:e["off"] + e["size"]]
            at = 4 + struct.unpack_from(">I", r)[0] + 8
            offset, size, _ = struct.unpack_from(">III", r, at)
            tag, channels, rate, _, _, _, extension = struct.unpack_from(">HHIIHHH", r, at + 17)
            _, _, encoded, _, _, _, begin, length = struct.unpack_from(">HIIIIIII", r, at + 35)
            container = "STATIC.HSX" if "Static" in e["cls"] else "STREAM.H00" if b"H00" in r[-10:].upper() else "STREAM.H01"
            waves[e["cuuid"]] = dict(file=folder / container, offset=offset, size=size, tag=tag, extension=extension,
                                     stereo=channels == 2, rate=rate, encoded=encoded, begin=begin, length=length)
    return list(waves.values())


def data_checks(waves: list[dict]) -> None:
    # Tag 5 is the banks' own "XMA2"; the loader writes 0x166.
    bad = [w for w in waves if not (w["tag"] == 5 and w["extension"] == 34 and w["begin"] == LEAD_IN and w["length"]
                                    and w["length"] % 128 == 0 and w["encoded"] % 512 == 0
                                    and 0 <= w["encoded"] - w["begin"] - w["length"] <= 384)]
    check(len(waves) > 7000 and not bad, "every bank wave declares a region the correction accepts", (len(waves), bad[:2]))


# --- 6. decoder ---------------------------------------------------------------------------------------------------
def build_decoder(tmp: Path) -> Path | None:
    cxx, library = compiler(), SDK / "out" / "win-amd64" / "Release" / "rexruntime.lib"
    if os.name != "nt" or not cxx or not library.is_file() or not os.environ.get("INCLUDE"):
        skipped.append("decoder test (Windows build environment with the SDK libraries)")
        return None
    exe, generated = tmp / "stream_test.exe", SDK / "out" / "build" / "win-amd64" / "include"
    third = ("fmt/include", "simde", "spdlog/include", "sdl3/include", "FFmpeg", "tomlplusplus/include", "tracy/public")
    command = [cxx, "-O2", "-std=c++23", "-march=x86-64-v2", "-fno-strict-aliasing", "-fno-char8_t", "-w", "-D_DLL", "-D_MT", "-Xclang",
               "--dependent-lib=msvcrt", "-DNOMINMAX", "-DREX_HAS_D3D12=1", "-DREX_PLATFORM_WINDOWS=1", "-DSPDLOG_HEADER_ONLY",
               "-DFMT_HEADER_ONLY", "-DSPDLOG_FMT_EXTERNAL", "-DWIN32_LEAN_AND_MEAN", "-D_CRT_SECURE_NO_WARNINGS",
               '-DREXGLUE_BUILD_CONFIG="Release"', f"-I{SDK / 'include'}", f"-I{generated}",
               *[f"-I{SDK / 'thirdparty' / t}" for t in third], str(TOOLS / "g6p218_xma_stream_test.cpp"),
               str(SDK / "src/audio/xma_context.cpp"), "-o", str(exe), f"-L{library.parent}", "-lrexruntime", "-lffmpeg"]
    built = subprocess.run(command, capture_output=True, text=True, errors="replace")
    check(built.returncode == 0, "decoder test builds from the patched SDK source", built.stderr[-1500:])
    if built.returncode:
        return None
    for dll in library.parent.glob("*.dll"):
        shutil.copyfile(dll, tmp / dll.name)
    return exe


def frame_offsets(data: bytes) -> list[int]:
    out = []
    for at in range(0, len(data), 2048):
        packet = data[at:at + 2048]
        bits, value = (((packet[0] & 3) << 13) | (packet[1] << 5) | (packet[2] >> 3)) + 32, int.from_bytes(packet, "big")
        for _ in range(packet[0] >> 2):
            out.append(at * 8 + bits)
            if bits + 15 <= 16384:
                bits += (value >> (16384 - bits - 15)) & 0x7FFF
    return out


def decoder_checks(waves: list[dict], tmp: Path) -> None:
    exe = build_decoder(tmp)
    if not exe:
        return

    def play(data: bytes, wave: dict, mode: str, loops=(0, 0, 0, 0, 0), start=0, decode=4, limit=1 << 30, splice=()):
        (tmp / "in.xma").write_bytes(data)
        rate = wave["rate"]
        rate_id = 0 if rate <= 24000 else 1 if rate <= 32000 else 2 if rate <= 44100 else 3
        ring = 20 if wave["stereo"] else 9  # what the title allocates
        env = dict(os.environ, R3HD_XMA_STREAM_END=mode)
        ran = subprocess.run([str(exe), str(tmp / "in.xma"), str(tmp / "out.pcm"), *map(str, (int(wave["stereo"]), rate_id, *loops,
                              start, decode, ring, limit, *splice))], capture_output=True, text=True, env=env)
        line = next((x for x in ran.stdout.splitlines() if x.startswith("samples=")), "samples=-1 stale=-1 error=-1")
        pcm = array.array("h", (tmp / "out.pcm").read_bytes())
        return pcm, [int(part.split("=")[1]) for part in line.split()]

    groups: dict[tuple, list[dict]] = {}
    for w in sorted(waves, key=lambda w: (str(w["file"]), w["offset"])):
        if 4096 <= w["length"] and w["size"] <= 120000:
            groups.setdefault((w["stereo"], w["encoded"] - w["begin"] - w["length"]), []).append(w)
    check(len(groups) >= 7, "samples cover mono and stereo and every tail length", sorted(groups))
    for (stereo, tail), members in sorted(groups.items()):
        for w in (members[0], members[len(members) // 2], members[-1]):
            with w["file"].open("rb") as f:
                f.seek(w["offset"])
                data = f.read(w["size"])
            where = f"{w['file'].name}+{w['offset']:X} stereo={stereo} tail={tail}"
            ch, n, offsets = 1 + stereo, w["length"], frame_offsets(data)
            legacy, (got, stale, error) = play(data, w, "legacy")
            check(512 <= w["encoded"] - got <= 1024 and stale > 0 and not error, f"{where}: the unpatched end loses samples", (got, stale, error))
            whole, (got, stale, error) = play(data, w, "fixed")
            check(got == w["encoded"] and not stale and not error, f"{where}: the whole wave plays once", (got, stale, error))
            check(whole[:len(legacy)] == legacy, f"{where}: earlier samples are unchanged")
            content = whole[LEAD_IN * ch:(LEAD_IN + n) * ch]
            last = LEAD_IN + n - 128
            end, sub = offsets[last >> 9], last >> 7 & 3
            # The title's XAudio2 for PlayBegin + PlayLength: one loop onto the last frame, the extra 128 samples are dropped.
            once, (got, stale, error) = play(data, w, "fixed", (1, offsets[-1], end, sub, 3), start=3)
            check(got == n + 128 and not stale and not error and once[:n * ch] == content, f"{where}: one-shot is the declared region",
                  (got, n, stale, error))
            # G6-P228: the submission starts `head` samples earlier, the decoder drops `skip` of them: the region, `delay` later.
            for delay in (0, 1, 129, 300, 383):
                head = (delay + 127) // 128 * 128
                late, (got, stale, error) = play(data, w, "fixed", (1, offsets[-1], end, sub, 3), start=(LEAD_IN - head) // 128,
                                                 splice=(head - delay, head, n))
                check(got == head + n + 128 and not stale and not error and late[delay * ch:(delay + n) * ch] == content
                      and not any(late[:delay * ch]) and not any(late[(delay + n) * ch:]), f"{where}: spliced {delay} samples later",
                      (got, stale, error))
            loop, _ = play(data, w, "fixed", (254, offsets[0], end, sub, 3), start=3, limit=3 * n + 2048)
            check(loop[:n * ch] == content, f"{where}: first repetition is the declared region")
            # The codec's overlap makes the head of later repetitions follow the loop's own end; from then on they are identical.
            check(loop[(n + 512) * ch:2 * n * ch] == content[512 * ch:] and loop[n * ch:2 * n * ch] == loop[2 * n * ch:3 * n * ch],
                  f"{where}: the loop period is the declared length")


def main() -> int:
    patch_checks()
    title_checks()
    settings_checks()
    with tempfile.TemporaryDirectory(prefix="g6p218_") as folder:
        tmp = Path(folder)
        header_checks(tmp)
        waves = load_waves()
        if waves:
            data_checks(waves)
            decoder_checks(waves, tmp)
        else:
            skipped.append("extracted sound banks")
    print(f"G6P218_SEAMLESS_LOOPS_REGRESSION {'FAIL' if failures else 'PASS'} checks={checks} failures={failures}"
          + (f" skipped={'; '.join(skipped)}" if skipped else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
