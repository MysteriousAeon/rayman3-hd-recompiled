#!/usr/bin/env python3
"""The generated code of the title for processors with ARM64.

Memory barriers. The title was written for a processor that may show the memory writes of one thread to another thread in a
different order, so it has barrier instructions (sync, lwsync, eieio) wherever that matters, for example before it releases a
lock. rexglue leaves them out: "x86 has strong ordering so this is a no-op". ARM64 has no such order. Without the barriers a
thread could take a lock and still see old data behind it, rarely and at random.

Shorter instructions. rexglue writes vector code for x64. On ARM64 the library SIMDe imitates it, and some of it becomes long
although ARM64 has one instruction for the same thing. guest_arm64.h has those; the results are the same.

This script writes copies of the generated files with both, and guest_arm64.cmake with their names for native_renderer.cmake.
It takes the files of guest_code/drawing_code.py where there are any. All of it is translated game code and must not be shared.

    python tools/native_renderer/arm64/guest_arm64.py PROJECT_FOLDER
    python tools/native_renderer/arm64/guest_arm64.py test COMPILER... -- RUNNER...
        compares guest_arm64.h with the original instructions, for example with a cross compiler and QEMU
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

BARRIER = re.compile(r"^(\t+)// (sync|lwsync|eieio)[ \t]*$", re.M)  # rexglue writes every instruction as a comment
FENCE = {"sync": "seq_cst", "lwsync": "acq_rel", "eieio": "acq_rel"}
VALUE = r"([\w.]+)"
SHORTER = (
    (re.compile(r"\b(VectorMask[LR]|VectorShiftTable[LR])\b"), r"r3arm::\1"),
    (re.compile(r"\brex::ppc::simde_mm_perm_epi8_\("), "r3arm::Permute("),
    (re.compile(r"\brex::ppc::simde_mm_vctsxs\("), "r3arm::ToS32("),
    (re.compile(r"\brex::ppc::simde_mm_cvtepu32_ps_\("), "r3arm::FromU32("),
    (re.compile(rf"std::isnan\({VALUE}\) \? int64_t\(0x80000000U\) : \(\1 >= double\(INT_MAX\)\) \? INT_MAX : "
                r"simde_mm_cvttsd_si32\(simde_mm_load_sd\(&\1\)\)"), r"r3arm::ToS32(\1)"),
    (re.compile(rf"std::isnan\({VALUE}\) \? int64_t\(0x8000000000000000ULL\) : \(\1 > double\(LLONG_MAX\)\) \? LLONG_MAX : "
                r"simde_mm_cvttsd_si64\(simde_mm_load_sd\(&\1\)\)"), r"r3arm::ToS64(\1)"),
)
TEST = r"""
#include <climits>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <random>
#include "guest_arm64.h"
int main() {
  using namespace rex::ppc;
  std::mt19937_64 random(1);
  long wrong = 0;
  auto differ = [&](const auto& a, const auto& b) { wrong += std::memcmp(&a, &b, sizeof a) != 0; };
  for (int i = 0; i < 256; ++i)
    wrong += (VectorMaskL[i] != r3arm::VectorMaskL[i]) + (VectorMaskR[i] != r3arm::VectorMaskR[i]) +
             (VectorShiftTableL[i] != r3arm::VectorShiftTableL[i]) + (VectorShiftTableR[i] != r3arm::VectorShiftTableR[i]);
  const double special[] = {0.0, -0.0, 0.5, -0.5, 2147483646.5, 2147483647.0, 2147483647.5, 2147483648.0, -2147483648.0,
                            -2147483648.5, -2147483649.0, 9223372036854774784.0, 9223372036854775808.0,
                            -9223372036854775808.0, 1e300, -1e300, INFINITY, -INFINITY, NAN, -NAN};
  for (int n = 0; n < 3000000; ++n) {
    alignas(16) uint64_t v[8];
    for (uint64_t& x : v) x = random();
    if (n & 1) for (int i = 0; i < 4; ++i) v[i] &= 0xC1FFFFFFC1FFFFFFull;  // floats near the range of int
    const simde__m128i a = simde_mm_load_si128((simde__m128i*)v), b = simde_mm_load_si128((simde__m128i*)(v + 2)),
                       c = simde_mm_load_si128((simde__m128i*)(v + 4));
    differ(simde_mm_perm_epi8_(a, b, c), r3arm::Permute(a, b, c));
    differ(simde_mm_vctsxs(simde_mm_castsi128_ps(a)), r3arm::ToS32(simde_mm_castsi128_ps(a)));
    differ(simde_mm_cvtepu32_ps_(c), r3arm::FromU32(c));
    double d;
    std::memcpy(&d, v + 6, 8);
    if (n % 3 == 0) d = double(int64_t(v[6])) / double(1ull << (v[7] % 64));
    if (n % 100 == 0) d = special[n / 100 % 20];
    const int64_t s32 = std::isnan(d) ? int64_t(0x80000000U) : (d >= double(INT_MAX)) ? INT_MAX : simde_mm_cvttsd_si32(simde_mm_load_sd(&d));
    const int64_t s64 = std::isnan(d) ? int64_t(0x8000000000000000ULL) : (d > double(LLONG_MAX)) ? LLONG_MAX : simde_mm_cvttsd_si64(simde_mm_load_sd(&d));
    differ(s32, r3arm::ToS32(d));
    differ(s64, r3arm::ToS64(d));
  }
  std::printf(wrong ? "GUEST_ARM64_TEST FAIL %ld results differ\n" : "GUEST_ARM64_TEST OK\n", wrong);
  return wrong != 0;
}
"""


def names_in(path: Path) -> list:
    if not path.is_file():
        return []
    return re.findall(r"\b(\w+\.\d+\.cpp|\w+\.cpp)\b", path.read_text(encoding="utf-8").split("set(", 1)[-1])


def update(path: Path, text: str):
    """Only when something changed, so that a build does not compile it again."""
    data = text.encode("utf-8")
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)


def test(args: list) -> int:
    split = args.index("--") if "--" in args else len(args)
    with tempfile.TemporaryDirectory() as folder:
        source, program = Path(folder) / "test.cpp", Path(folder) / "test"
        source.write_text(TEST, encoding="utf-8")
        command = [*args[:split], "-std=c++23", "-O2", "-ffp-contract=off", f"-I{Path(__file__).parent}", str(source), "-o", str(program)]
        if subprocess.run(command).returncode:
            return 1
        return subprocess.run([*args[split + 1:], str(program)]).returncode


def main() -> int:
    if sys.argv[1:2] == ["test"] and len(sys.argv) > 2:
        return test(sys.argv[2:])
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    generated = Path(sys.argv[1]) / "generated"
    drawing = generated / "drawing"
    changed = set(names_in(drawing / "drawing_code.cmake"))
    out = generated / "arm64"
    out.mkdir(exist_ok=True)
    names, barriers, counts = [], 0, [0] * len(SHORTER)
    for path in sorted((generated / "default").glob("*.cpp")):
        source = drawing / path.name if path.name in changed else path
        text = source.read_bytes().decode("utf-8")
        text, n = BARRIER.subn(lambda m: f"{m[0]}\n{m[1]}std::atomic_thread_fence(std::memory_order_{FENCE[m[2]]});", text)
        barriers += n
        for i, (old, new) in enumerate(SHORTER):
            text, more = old.subn(new, text)
            counts[i] += more
            n += more
        if n:
            # After the first include; more of them follow in the middle of the file.
            text, found = re.subn(r"^(#include [^\n]*\n)", r'\1#include "guest_arm64.h"' + "\n", text, count=1, flags=re.M)
            if not found:
                print(f"GUEST_ARM64 FAIL {path.name} has no #include")
                return 1
            update(out / path.name, text)
            names.append(path.name)
    if not barriers or not all(counts):
        print(f"GUEST_ARM64 FAIL not all instructions found in {generated / 'default'}: {barriers} barriers, {counts}")
        return 1
    for path in out.iterdir():
        if path.name not in [*names, "guest_arm64.cmake"]:
            path.unlink()
    update(out / "guest_arm64.cmake", "# Written by tools/native_renderer/arm64/guest_arm64.py\n"
           "set(R3HD_ARM64_FILES\n  " + "\n  ".join(names) + ")\n")
    print(f"GUEST_ARM64 OK {barriers} barriers, {sum(counts)} shorter instructions in {len(names)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
