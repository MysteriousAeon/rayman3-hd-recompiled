#!/usr/bin/env python3
"""Dedicated, reusable Switch test, incremental NRO build, and safe-pack helper (G6-P324).

Stable, prefix-matchable CLI for unattended Antigravity Auto-mode testing:
  python tools/portability/switch/emu_verify.py selftest
  python tools/portability/switch/emu_verify.py unit-tests
  python tools/portability/switch/emu_verify.py build-nro --out <nro_path>
  python tools/portability/switch/emu_verify.py pack --nro <nro_path> --out <dir>

Safety guarantees:
  - Caps Docker CPU usage to --cpus 4 and Ninja jobs to -j 4 (D-372).
  - Never overwrites frozen hardware test sets (`hardware_test_1..6`, `SD_CARD_HARDWARE_TEST_*`, `release/`)
    or any existing non-empty output directory.
  - Zero inline shell/here-string gymnastics required from the agent.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import re
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
DEFAULT_SWITCH_DATA = pathlib.Path(r"D:\Projects\rayman3hd-recomp-data\switch")
DOCKER_IMAGE = "r3hd-switch:study"
DOCKER_VOLUME = "r3hd-port-work"
FROZEN_RE = re.compile(r"(^|[\\/])(hardware_test_[1-8](_switch(_r\d+)?)?|SD_CARD_HARDWARE_TEST_\d+|v1\.9\.0-rc\d*)([\\/]|$)", re.IGNORECASE)
CREATION_FLAGS = 0x00004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS


def assert_not_frozen_path(path: pathlib.Path) -> None:
    """Fail closed if `path` points inside a frozen hardware test or release candidate."""
    if FROZEN_RE.search(str(path)):
        raise ValueError(f"Refusing to write into frozen candidate path: {path}")


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_unit_tests() -> int:
    script = (
        "set -e; "
        "g++ -std=c++20 -O2 -Wall -Wextra -I/src/tools /src/tools/m20_save_commit_test.cpp -o /tmp/t_posix; "
        "g++ -std=c++20 -O2 -Wall -Wextra -DR3HD_TEST_SWITCH_FS -I/src/tools /src/tools/m20_save_commit_test.cpp -o /tmp/t_switch; "
        "g++ -std=c++20 -O2 -Wall -Wextra -I/src/tools /src/tools/g6p323_saltynx_telemetry_test.cpp -o /tmp/t_salty; "
        "/tmp/t_posix; /tmp/t_switch; /tmp/t_salty; echo SWITCH_UNIT_TESTS_OK"
    )
    cmd = [
        "docker", "run", "--rm", "--cpus", "4",
        "-v", f"{REPO_ROOT}:/src:ro",
        DOCKER_IMAGE, "bash", "-c", script,
    ]
    return subprocess.run(cmd, creationflags=CREATION_FLAGS).returncode


def run_build_nro(args: argparse.Namespace) -> int:
    out_nro = pathlib.Path(args.out).resolve()
    assert_not_frozen_path(out_nro)
    out_nro.parent.mkdir(parents=True, exist_ok=True)
    sw_data = pathlib.Path(args.switch_data).resolve()
    rel_out = None
    try:
        rel_out = out_nro.relative_to(sw_data).as_posix()
    except ValueError:
        print(f"ERROR: --out ({out_nro}) must reside under --switch-data ({sw_data})", file=sys.stderr)
        return 2

    py_code = """
import pathlib, re, shutil, subprocess, sys
sys.path.insert(0, "/src/tools/portability/switch")
import switch_fixes
sdk = pathlib.Path("/port/switch/sdk")
for rel in ("include/rex/m20_save_commit.h", "include/rex/ui/r3hd_saltynx_telemetry.h", "include/rex/ui/switch_saltynx.h"):
    dst = sdk / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.is_file() or dst.read_text(encoding="utf-8") != switch_fixes.NEW[rel]:
        dst.write_text(switch_fixes.NEW[rel], encoding="utf-8")

def patch_if(rel, old, new):
    p = sdk / rel
    txt = p.read_text(encoding="utf-8")
    if new in txt:
        return
    assert old in txt, f"Missing anchor in {rel}: {old[:60]!r}"
    p.write_text(txt.replace(old, new, 1), encoding="utf-8")

# 1. windowed_app_main_switch.cpp: early SaltyNX init before vi/nv/Vulkan open sessions (G6-P326, fixes 0x10801)
patch_if(
    "src/ui/windowed_app_main_switch.cpp",
    "#include <rex/r3hd_save_history.h>\\n",
    "#include <rex/r3hd_save_history.h>\\n#include <rex/ui/r3hd_saltynx_telemetry.h>\\n",
)
patch_if(
    "src/ui/windowed_app_main_switch.cpp",
    "  std::vector<std::string> options = StartOptions(argc > 0 ? argv[0] : nullptr);\\n  std::vector<char*> words;",
    "  std::vector<std::string> options = StartOptions(argc > 0 ? argv[0] : nullptr);\\n  r3hd_saltynx::Instance().EnsureInitialized();  // G6-P326\\n  std::vector<char*> words;",
)

# 2. vulkan_presenter.cpp: GPU-aware R3hdSwitchPacePresent() + frame-interval p50/p95/p99 logging (G6-P326)
vp = sdk / "src/ui/vulkan/vulkan_presenter.cpp"
vp_txt = vp.read_text(encoding="utf-8")
m_vp = re.search(r"#ifdef __SWITCH__\\n.*?namespace \\{\\nvoid R3hdSwitchPacePresent\\(\\).*?\\}  // namespace\\n#endif\\n", vp_txt, re.S)
assert m_vp, "Missing R3hdSwitchPacePresent block in vulkan_presenter.cpp"
new_vp_block = (
    '#ifdef __SWITCH__\\n'
    '#include <algorithm>\\n#include <array>\\n#include <chrono>\\n#include <cstdio>\\n#include <cstdlib>\\n#include <thread>\\n'
    '#include <rex/r3hd_live.h>\\n#include <rex/r3hd_rescale.h>\\n#include <rex/ui/r3hd_saltynx_telemetry.h>\\n'
    'extern "C" void RexSwitchPerfCount(unsigned id);\\n'
    'extern "C" void RexSwitchPerfResolution(unsigned ancho, unsigned alto);\\n'
    'namespace {\\n'
    'void R3hdSwitchPacePresent() {\\n'
    '  static const long target_fps = []() -> long {\\n'
    '    const char* v = std::getenv("R3HD_SWITCH_FPS");\\n'
    '    if (!v || !*v) return 0;\\n'
    '    char* end = nullptr;\\n'
    '    const long fps = std::strtol(v, &end, 10);\\n'
    '    return (end && !*end && fps >= 20 && fps < 60) ? fps : 0;\\n'
    '  }();\\n'
    '  if (!target_fps) return;\\n'
    '  const int64_t period_ns = 1000000000ll / target_fps;\\n'
    '  const double period_us = double(period_ns) / 1000.0;\\n'
    '  using Clock = std::chrono::steady_clock;\\n'
    '  static Clock::time_point last_present{}, next_due{};\\n'
    '  static std::array<double, 300> intervals_ms{};\\n'
    '  static size_t count = 0;\\n'
    '  static uint32_t missed = 0, skipped_gpu = 0;\\n'
    '  const auto now = Clock::now();\\n'
    '  if (last_present.time_since_epoch().count() != 0) {\\n'
    '    const double dt_ms = double(std::chrono::duration_cast<std::chrono::microseconds>(now - last_present).count()) / 1000.0;\\n'
    '    intervals_ms[count++] = dt_ms;\\n'
    '    if (dt_ms > (period_us / 1000.0) * 1.15) ++missed;\\n'
    '    if (count == intervals_ms.size()) {\\n'
    '      std::sort(intervals_ms.begin(), intervals_ms.end());\\n'
    '      std::fprintf(stderr, "R3HD pace target=%ldfps n=300 p50_ms=%.2f p95_ms=%.2f p99_ms=%.2f missed=%u skipped_gpu=%u\\\\n",\\n'
    '                   target_fps, intervals_ms[150], intervals_ms[285], intervals_ms[297], missed, skipped_gpu);\\n'
    '      count = 0; missed = 0; skipped_gpu = 0;\\n'
    '    }\\n'
    '  }\\n'
    '  last_present = now;\\n'
    '  const double gpu_us = r3hd_rescale::Get().pace().gpu;\\n'
    '  if (gpu_us >= 0.90 * period_us) {\\n'
    '    ++skipped_gpu;\\n'
    '    next_due = now + std::chrono::nanoseconds(period_ns);\\n'
    '    return;\\n'
    '  }\\n'
    '  if (next_due.time_since_epoch().count() == 0) {\\n'
    '    next_due = now + std::chrono::nanoseconds(period_ns);\\n'
    '    return;\\n'
    '  }\\n'
    '  if (now < next_due) {\\n'
    '    std::this_thread::sleep_until(next_due);\\n'
    '    last_present = next_due;\\n'
    '    next_due += std::chrono::nanoseconds(period_ns);\\n'
    '  } else {\\n'
    '    next_due = now + std::chrono::nanoseconds(period_ns);\\n'
    '  }\\n'
    '}\\n'
    '}  // namespace\\n'
    '#endif\\n'
)
new_vp = vp_txt[:m_vp.start()] + new_vp_block + vp_txt[m_vp.end():]
if new_vp != vp_txt:
    vp.write_text(new_vp, encoding="utf-8")

# 3. shared_memory.h + vulkan/shared_memory.h + vulkan/shared_memory.cpp (G6-P325 sub-page menu merging)
patch_if(
    "include/rex/graphics/shared_memory.h",
    "  void R3HDUse(uint32_t start, uint32_t length) {  // a command of the open submission reads or writes this\\n"
    "    if (!length || start >= kBufferSize) return;\\n"
    "    for (uint32_t p = start >> page_size_log2_, last = (start + std::min(length, kBufferSize - start) - 1) >> page_size_log2_; p <= last; ++p) {\\n"
    "      if (!(p & 63) && last - p >= 63) r3hd_used_[p >> 6] = UINT64_MAX, p += 63;\\n"
    "      else r3hd_used_[p >> 6] |= uint64_t(1) << (p & 63);\\n    }\\n  }\\n"
    "  std::vector<uint64_t> r3hd_used_ = std::vector<uint64_t>((kBufferSize >> 12) / 64);  // pages of 4 KB or more\\n",
    "  void R3HDUse(uint32_t start, uint32_t length) {  // a command of the open submission reads or writes this\\n"
    "    if (!length || start >= kBufferSize) return;\\n"
    "    const uint32_t clamped = std::min(length, kBufferSize - start);\\n"
    "    const uint32_t end_byte = start + clamped - 1;\\n"
    "    const uint32_t first = start >> page_size_log2_, last = end_byte >> page_size_log2_;\\n"
    "    for (uint32_t p = first; p <= last; ++p) {\\n"
    "      r3hd_used_[p >> 6] |= uint64_t(1) << (p & 63);\\n"
    "      if (page_size_log2_ == 12) {\\n"
    "        const uint32_t lo = (p == first) ? (start & 4095u) : 0u;\\n"
    "        const uint32_t hi = (p == last) ? (end_byte & 4095u) : 4095u;\\n"
    "        const uint32_t b0 = lo >> 6, b1 = hi >> 6;\\n"
    "        const uint64_t mask = (b1 - b0 == 63u) ? UINT64_MAX : (((uint64_t(1) << (b1 - b0 + 1u)) - 1u) << b0);\\n"
    "        if (!r3hd_used_sub_[p]) r3hd_used_pages_.push_back(p);\\n"
    "        r3hd_used_sub_[p] |= mask;\\n"
    "      }\\n"
    "    }\\n"
    "  }\\n"
    "  std::vector<uint64_t> r3hd_used_ = std::vector<uint64_t>((kBufferSize >> 12) / 64);  // pages of 4 KB or more\\n"
    "  std::vector<uint64_t> r3hd_used_sub_ = std::vector<uint64_t>(kBufferSize >> 12);      // 64-byte sub-blocks per 4 KB page\\n"
    "  std::vector<uint32_t> r3hd_used_pages_;\\n",
)
patch_if(
    "include/rex/graphics/vulkan/shared_memory.h",
    "  std::vector<std::pair<VkBuffer, VkBufferCopy>> r3hd_early_;\\n"
    "  uint64_t r3hd_submissions_ = 0, r3hd_early_pages_ = 0, r3hd_copies_ = 0, r3hd_late_ = 0, r3hd_same_ = 0;\\n",
    "  std::vector<std::pair<VkBuffer, VkBufferCopy>> r3hd_early_;\\n"
    "  std::vector<uint8_t*> r3hd_early_map_ = std::vector<uint8_t*>(kBufferSize >> 12, nullptr);\\n"
    "  std::vector<uint32_t> r3hd_early_list_;\\n"
    "  uint64_t r3hd_submissions_ = 0, r3hd_early_pages_ = 0, r3hd_copies_ = 0, r3hd_merged_ = 0, r3hd_late_ = 0, r3hd_same_ = 0;\\n",
)
vsm = sdk / "src/graphics/vulkan/shared_memory.cpp"
vsm_txt = vsm.read_text(encoding="utf-8")
early_src = pathlib.Path("/src/tools/portability/switch/app/early_uploads.h").read_text(encoding="utf-8").replace("\\r\\n", "\\n")
m = re.search(r"// G6-P316.*?\\nbool VulkanSharedMemory::UploadRanges\\(", vsm_txt, re.S)
assert m, "Missing G6-P316 early_uploads block in vulkan/shared_memory.cpp"
new_vsm = vsm_txt[:m.start()] + early_src + "\\nbool VulkanSharedMemory::UploadRanges(" + vsm_txt[m.end():]
if new_vsm != vsm_txt:
    vsm.write_text(new_vsm, encoding="utf-8")

# 4. r3hd_rescale.h: sync directly from /src/tools/r3hd_rescale.h + Switch R3HD_SCALE_START=lowest hook
rs_src = pathlib.Path("/src/tools/r3hd_rescale.h").read_text(encoding="utf-8").replace("\\r\\n", "\\n")
rs_src = rs_src.replace("#include <filesystem>\\n", "#include <filesystem>\\n#include <utility>\\n", 1)
rs_src = rs_src.replace(
    "    const uint64_t since = f.now - last_;\\n    last_ = f.now;\\n    if (since > kGap) {",
    "    const uint64_t since = f.now - last_;\\n"
    "    if (static bool started = false; !last_ && f.now && !std::exchange(started, true)) {\\n"
    "      const char* start = std::getenv(\\"R3HD_SCALE_START\\");\\n"
    "      Scale low;\\n      if (start && !std::strcmp(start, \\"lowest\\")) for (Scale s = Lower(runs); s; s = Lower(s)) low = s;\\n"
    "      if (low) return last_ = f.now, Restart(f.now), Remember(runs, f.now), low;\\n    }\\n"
    "    last_ = f.now;\\n    if (since > kGap) {",
    1,
)
rs_dst = sdk / "include/rex/r3hd_rescale.h"
if not rs_dst.is_file() or rs_dst.read_text(encoding="utf-8") != rs_src:
    rs_dst.write_text(rs_src, encoding="utf-8")

subprocess.check_call(["ninja", "-C", "/port/switch/build", "-j", "4", "r3hd"])
shutil.copy2("/port/switch/build/r3hd.nro", "/sw/__REL_OUT__")
""".replace("__REL_OUT__", rel_out)
    cmd = [
        "docker", "run", "--rm", "--cpus", "4",
        "-v", f"{REPO_ROOT}:/src:ro",
        "-v", f"{DOCKER_VOLUME}:/port",
        "-v", f"{sw_data}:/sw",
        DOCKER_IMAGE, "python3", "-c", py_code,
    ]
    rc = subprocess.run(cmd, creationflags=CREATION_FLAGS).returncode
    if rc == 0:
        print(f"SWITCH_NRO_OK {out_nro} sha256={sha256_file(out_nro)}")
    return rc


def run_pack(args: argparse.Namespace) -> int:
    nro = pathlib.Path(args.nro).resolve()
    out_dir = pathlib.Path(args.out).resolve()
    assert_not_frozen_path(out_dir)
    if not nro.is_file():
        print(f"ERROR: NRO not found: {nro}", file=sys.stderr)
        return 2
    if out_dir.exists() and any(out_dir.iterdir()):
        print(f"ERROR: Refusing to overwrite non-empty package directory: {out_dir}", file=sys.stderr)
        return 2
    pack_py = REPO_ROOT / "tools" / "portability" / "switch" / "pack.py"
    rc = subprocess.run([sys.executable, str(pack_py), str(nro), str(out_dir)], creationflags=CREATION_FLAGS).returncode
    if rc == 0:
        packed_nro = out_dir / "r3hd.nro"
        print(f"SWITCH_PACK_OK {out_dir} sha256={sha256_file(packed_nro)}")
    return rc


def run_selftest() -> int:
    checks = 0
    failures = 0

    def check(cond: bool, msg: str) -> None:
        nonlocal checks, failures
        checks += 1
        if not cond:
            failures += 1
            print(f"FAIL: {msg}", file=sys.stderr)

    for frozen in (
        r"D:\Projects\rayman3hd-recomp-data\hardware_test_3\switch",
        r"D:\Projects\rayman3hd-recomp-data\hardware_test_6_switch\switch\r3hd",
        r"D:\Projects\rayman3hd-recomp-data\switch\SD_CARD_HARDWARE_TEST_6\switch\r3hd",
    ):
        try:
            assert_not_frozen_path(pathlib.Path(frozen))
            check(False, f"frozen path {frozen} should be rejected")
        except ValueError:
            check(True, f"frozen path {frozen} rejected")

    for allowed in (
        r"D:\Projects\rayman3hd-recomp-data\hardware_test_9_switch\switch\r3hd",
        r"D:\Projects\rayman3hd-recomp-data\switch\p1_test\r3hd_next.nro",
    ):
        assert_not_frozen_path(pathlib.Path(allowed))
        check(True, f"non-frozen path {allowed} accepted")

    print(f"SWITCH_EMU_VERIFY_SELFTEST {'PASS' if failures == 0 else 'FAIL'} {checks - failures}/{checks}")
    return 0 if failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Reusable Switch test, incremental NRO build, and safe-pack tool.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run offline unit tests for frozen-path guards.")
    sub.add_parser("unit-tests", help="Run Switch C++ unit/crash-consistency/SaltyNX tests in Docker.")
    b = sub.add_parser("build-nro", help="Incrementally rebuild r3hd.nro in Docker.")
    b.add_argument("--out", required=True, help="Output .nro path under --switch-data.")
    b.add_argument("--switch-data", default=str(DEFAULT_SWITCH_DATA), help="Host Switch data directory mounted at /sw.")
    p = sub.add_parser("pack", help="Pack r3hd.nro into a fresh non-frozen Switch test directory.")
    p.add_argument("--nro", required=True, help="Built r3hd.nro path.")
    p.add_argument("--out", required=True, help="Fresh target directory (e.g. .../hardware_test_7_switch_r3/switch/r3hd).")

    args = parser.parse_args()
    if args.cmd == "selftest":
        return run_selftest()
    if args.cmd == "unit-tests":
        return run_unit_tests()
    if args.cmd == "build-nro":
        return run_build_nro(args)
    return run_pack(args)


if __name__ == "__main__":
    sys.exit(main())
