"""The changes the translated game and the runtime need on ARM64, applied to private copies only (E-760).

    python3 arm64_fixes.py sdk SDK_COPY [SDK_SOURCES]   the runtime: rounding, and FFmpeg as a library of its own as on x86-64
    python3 arm64_fixes.py game GENERATED_COPY [N,N...]   the translated sources (all, or only these file numbers)
    python3 arm64_fixes.py selftest

Not part of any build of the game. Every change also compiles, and does the same as before, on x86-64, except `convert`,
which corrects a result there too.
  rounding  the runtime reads the rounding mode back with x86's numbering; ARM numbers "up" and "down" the other way round
  minmax    vminfp / vmaxfp give a flushed number, never a denormal operand unchanged
  nearest   fctid rounds as the console's rounding mode says; SIMDe's portable code always rounds a half away from zero
  negated   fnmadd / fnmsub give -0 for an exact zero; Clang 19 and GCC 13 both merge the sign into the ARM instruction and
            get +0 (checks/fnmsub_zero.cpp shows it)
  barriers  sync, lwsync and eieio become fences: x86 keeps this order by itself, ARM does not
  convert   a number of exactly 2^63 gives the largest integer, not the smallest
  cleanup   not about ARM: sub_82171558 of the original game lists what it can release in a table of 100 entries and has no
            check for the end. A very slow start brought 181 together (E-760). It stops at 100 now; the rest is found by
            the next pass, because nothing has been taken off the game's own list yet
"""
import re
import sys
from pathlib import Path

ROUNDING = (b"  static constexpr size_t HostToGuest[] = {kRoundNearest, kRoundDown, kRoundUp, kRoundTowardZero};",
            b"#if defined(__aarch64__) || defined(_M_ARM64)\n"
            b"  static constexpr size_t HostToGuest[] = {kRoundNearest, kRoundUp, kRoundDown, kRoundTowardZero};\n#else\n"
            b"  static constexpr size_t HostToGuest[] = {kRoundNearest, kRoundDown, kRoundUp, kRoundTowardZero};\n#endif")
HELPER = b"""#include <atomic>
#if defined(__aarch64__)
static inline simde__m128 r3hd_flushed(simde__m128 v) { return simde_mm_mul_ps(v, simde_mm_set1_ps(1.0f)); }
#else
#define r3hd_flushed(v) (v)
#endif
static inline double r3hd_minus(double v) {
#if defined(__aarch64__)
  __asm__("" : "+w"(v));  // keeps the sign change apart from the multiply-add
#endif
  return -v;
}
static inline int64_t r3hd_cvtsd_si64(simde__m128d v) {
#if defined(__aarch64__)
  return vcvtd_s64_f64(vget_lane_f64(vrndi_f64(vdup_n_f64(simde_mm_cvtsd_f64(v))), 0));
#else
  return simde_mm_cvtsd_si64(v);
#endif
}
static inline simde__m128 r3hd_min_ps(simde__m128 a, simde__m128 b) { return simde_mm_min_ps(r3hd_flushed(a), r3hd_flushed(b)); }
static inline simde__m128 r3hd_max_ps(simde__m128 a, simde__m128 b) { return simde_mm_max_ps(r3hd_flushed(a), r3hd_flushed(b)); }
"""
FFMPEG = (b'elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_SYSTEM_PROCESSOR MATCHES "x86_64|AMD64")',
          b'elseif(CMAKE_SYSTEM_NAME MATCHES "^(Linux|Android)$" AND CMAKE_SYSTEM_PROCESSOR MATCHES "x86_64|AMD64|aarch64")')
# With FFmpeg as a library of its own every av* function is kept, and one of them needs this file of FFmpeg.
IDCT = (b"        ${FFMPEG_DIR}/libavcodec/aarch64/simple_idct_neon.S\n", b"        ${FFMPEG_DIR}/libavcodec/aarch64/idctdsp_init_aarch64.c\n"
        b"        ${FFMPEG_DIR}/libavcodec/aarch64/simple_idct_neon.S\n")
CLEANUP = (b"\tctx.r26.s64 = ctx.r26.s64 + 1;\nloc_821715DC:\n",
           b"\tctx.r26.s64 = ctx.r26.s64 + 1;\n\tif (ctx.r26.u32 >= 100) goto loc_821715E8;\nloc_821715DC:\n")
FENCES = {b"sync": b"seq_cst", b"lwsync": b"acq_rel", b"eieio": b"acq_rel"}


# "a+" starts to read at the beginning on Windows and glibc, but at the end on Android, macOS and the Switch. There the stored shaders and
# pipelines looked like a file without a header and were thrown away at every start.
APPEND = (b"  return fopen(path.c_str(), std::string(mode).c_str());\n",
          b"  FILE* file = fopen(path.c_str(), std::string(mode).c_str());\n"
          b"  if (file && mode.find('a') != mode.npos && mode.find('+') != mode.npos) fseek(file, 0, SEEK_SET);\n  return file;\n")
# At most 8 seconds before the first picture: a slow chip would show nothing for a minute. A change of the picture's size makes them all again in
# the middle of play: at most 2 seconds. What is missing is made when it is first drawn.
LIMIT = [
    (b"  ShutdownShaderStorage();\n  {\n    std::lock_guard<std::mutex> lock(creation_request_lock_);\n    startup_loading_ = false;\n  }\n\n  auto shader_storage_root",
     b"  static bool r3hd_again = false;\n  const double r3hd_limit = r3hd_again ? 2.0 : 8.0;\n  r3hd_again = true;\n"
     b"  const auto r3hd_begin = std::chrono::steady_clock::now();\n  const auto r3hd_seconds = [r3hd_begin] {\n"
     b"    return std::chrono::duration<double>(std::chrono::steady_clock::now() - r3hd_begin).count();\n  };\n"
     b"  ShutdownShaderStorage();\n  {\n    std::lock_guard<std::mutex> lock(creation_request_lock_);\n    startup_loading_ = false;\n  }\n\n  auto shader_storage_root"),
    (b"                            &created_pipeline_count]() {\n      while (true) {\n",
     b"                            &created_pipeline_count, &r3hd_seconds, r3hd_limit]() {\n      while (r3hd_seconds() < r3hd_limit) {\n"),
    (b"                created_pipeline_count.load(), pipeline_creations.size());\n",
     b"                created_pipeline_count.load(), pipeline_creations.size());\n    REXGPU_INFO(\"R3HD first_pipelines made={} of={} seconds={:.1f}\",\n"
     b"                created_pipeline_count.load(), pipeline_creations.size(), r3hd_seconds());\n"),
    (b"#include <algorithm>\n", b"#include <algorithm>\n#include <chrono>\n"),
]


def game(data: bytes):
    """(new text, number of changes) of one translated source file."""
    counts = [0, 0, 0, 0, 0, 0]
    if b"DEFINE_REX_FUNC(sub_82171558)" in data and CLEANUP[1] not in data:
        if data.count(CLEANUP[0]) != 1:
            raise SystemExit("the cleanup function is not as expected")
        data, counts[5] = data.replace(*CLEANUP), 1
    data, counts[0] = re.subn(rb"\bsimde_mm_(min|max)_ps\(", rb"r3hd_\1_ps(", data)
    data, counts[1] = re.subn(rb"(?m)^(\s*// (sync|lwsync|eieio) *\r?\n)",
                              lambda m: m[1] + b"\tstd::atomic_thread_fence(std::memory_order_" + FENCES[m[2]] + b");\n", data)
    data, counts[2] = re.subn(rb"\.f64 > double\(LLONG_MAX\)\)", rb".f64 >= double(LLONG_MAX))", data)
    data, counts[3] = re.subn(rb"\bsimde_mm_cvtsd_si64\(", rb"r3hd_cvtsd_si64(", data)
    data, counts[4] = re.subn(rb"(?<![\w)])-std::fma(\([^;\n]*?\))(?=[);])", rb"r3hd_minus(std::fma\1)", data)
    if counts[0] or counts[1] or counts[3] or counts[4]:
        end = data.rindex(b"\n", 0, data.index(b"DEFINE_REX_FUNC(")) + 1
        data = data[:end] + HELPER + data[end:]
    return data, counts


def sdk(root: Path, original: Path):
    """Files are written only when their text changes, so a second build compiles nothing twice."""
    changed = 0
    for name, pairs in {"include/rex/ppc/context.h": [ROUNDING], "thirdparty/CMakeLists.txt": [FFMPEG, IDCT],
                        "src/core/filesystem_posix.cpp": [APPEND],
                        "src/graphics/vulkan/pipeline_cache.cpp": LIMIT}.items():
        data = (original / name).read_bytes().replace(b"\r\n", b"\n")
        for old, new in pairs:
            if new not in data:
                if data.count(old) != 1:
                    raise SystemExit(f"{name} is not as expected")
                data = data.replace(old, new)
        if not (root / name).is_file() or (root / name).read_bytes() != data:
            (root / name).write_bytes(data)
            changed += 1
    return f"{changed} files changed"


def selftest():
    source = (b"#include \"r3hd_init.h\"\n\nDEFINE_REX_FUNC(sub_1) {\n\t// lwsync \n\tx = simde_mm_min_ps(a, b);\n\t// sync \n\t// isync \n"
              b"\ty = (ctx.f1.f64 > double(LLONG_MAX)) ? LLONG_MAX : simde_mm_cvtsd_si64(z);\n\tq = double(float(-std::fma(a, b, -c)));\n\tw = -std::fma(a, b, c);\n}\n")
    out, counts = game(source)
    cleanup = b"DEFINE_REX_FUNC(sub_82171558) {\n" + CLEANUP[0] + b"loc_821715E8:\n\treturn;\n}\n"
    guarded = game(cleanup)
    ok = [counts == [1, 2, 1, 1, 2, 0], b"double(float(r3hd_minus(std::fma(a, b, -c))));" in out, b"w = r3hd_minus(std::fma(a, b, c));" in out, b": r3hd_cvtsd_si64(z)" in out, out.count(b"memory_order_acq_rel);") == 1, out.count(b"memory_order_seq_cst);") == 1,
          b"x = r3hd_min_ps(a, b)" in out, b">= double(LLONG_MAX)" in out, out.index(b"r3hd_flushed") < out.index(b"DEFINE_REX_FUNC"),
          game(b"DEFINE_REX_FUNC(sub_1) {}\n") == (b"DEFINE_REX_FUNC(sub_1) {}\n", [0, 0, 0, 0, 0, 0]),
          guarded[1][5] == 1 and guarded[0] == cleanup.replace(*CLEANUP), game(guarded[0])[1][5] == 0]
    print("ARM64_FIXES_SELFTEST", "PASS" if all(ok) else "FAIL", sum(ok), "/", len(ok))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["selftest"]:
        sys.exit(selftest())
    if len(sys.argv) < 3 or sys.argv[1] not in ("sdk", "game"):
        sys.exit(__doc__)
    if sys.argv[1] == "sdk":
        sys.exit(print("runtime", sdk(Path(sys.argv[2]), Path(sys.argv[-1]))))
    only, total = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None, [0, 0, 0, 0, 0, 0]
    for path in sorted(Path(sys.argv[2]).glob("r3hd_recomp.*.cpp")):
        if only is None or path.name.split(".")[1] in only:
            text, counts = game(path.read_bytes())
            total = [a + b for a, b in zip(total, counts)]
            if any(counts):
                path.write_bytes(text)
    print("minmax", total[0], "barriers", total[1], "convert", total[2], "nearest", total[3], "negated", total[4], "cleanup", total[5])
