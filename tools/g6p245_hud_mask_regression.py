#!/usr/bin/env python3
"""G6-P245 (D-468) regression: generated pictures keep the title's HUD whole.

No game run. Without a compiler, Windows or a patched SDK those parts say so and are skipped.

1. Draw rule: tools/r3hd_hud_mask.h compiled and driven: which draw is changed, and that its registers come back.
2. Generator: its Direct3D shaders on made-up pictures (software device): HUD, surroundings, clear panel, movies.
3. Sources: the compiled mask shader is up to date, and both renderers and generators have the same rule.
4. Patch and wiring: every edit is in the SDK once; both builds patch and test it last.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
SDK = ROOT / "external" / "rexglue-sdk"
sys.path.insert(0, str(TOOLS))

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


DRAW_TEST = r'''
#include <rex/r3hd_hud_mask.h>
#include <cstdio>
#include <vector>
using namespace r3hd_hud_mask;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
int main(int argc, char**) {
  const bool on = argc == 1;  // run once with Frame Generation and once without
  std::vector<uint32_t> r(0x5000); r[kBlendControl0] = kReplace; r[kColorMask] = 0xF;
  Frame f;
  CHECK(!f.Take());
  { Frame::Draw d(f, r.data(), true, 123); CHECK(r[kBlendControl0] == kReplace); }
  { Frame::Draw d(f, r.data(), false, kLastSmoothingPass); CHECK(r[kBlendControl0] == kReplace); }
  CHECK(!f.Take());
  { Frame::Draw d(f, r.data(), true, kLastSmoothingPass); CHECK(r[kBlendControl0] == (on ? kReplaceClearAlpha : kReplace)); }
  CHECK(r[kBlendControl0] == kReplace);
  { Frame::Draw d(f, r.data(), true, kFinalPass); CHECK(r[kColorMask] == (on ? 0x7u : 0xFu)); CHECK(r[kBlendControl0] == kReplace); }
  CHECK(r[kColorMask] == 0xF); CHECK(f.Take() == on); CHECK(!f.Take());
  { Frame::Draw d(f, r.data(), true, kFinalPass); CHECK(r[kColorMask] == 0xF); } CHECK(!f.Take());  // without the smoothing pass
  r[kBlendControl0] = 0x00010106;  // the pass in a form not expected stays as it is
  { Frame::Draw d(f, r.data(), true, kLastSmoothingPass); CHECK(r[kBlendControl0] == 0x00010106); } CHECK(!f.Take());
  r[kBlendControl0] = kReplace; r[kColorMask] = 0x7;
  { Frame::Draw d(f, r.data(), true, kLastSmoothingPass); CHECK(r[kBlendControl0] == kReplace); } CHECK(!f.Take());
  return failures != 0;
}
#if defined(_WIN32)
extern "C" r3hd_live::Table* R3HDLiveTable() { static r3hd_live::Table t; return &t; }
#endif
'''


def compiler() -> str | None:
    fixed = Path(r"C:\Program Files\LLVM\bin\clang++.exe")
    return shutil.which("clang++") or (str(fixed) if fixed.is_file() else None) or shutil.which("g++")


def run(command: list[str], **more) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, errors="replace", **more)


def draw_checks(tmp: Path) -> None:
    cxx = compiler()
    if not cxx:
        skipped.append("C++ compiler")
        return
    include = tmp / "include" / "rex"
    include.mkdir(parents=True)
    for name in ("r3hd_hud_mask.h", "r3hd_live.h"):
        shutil.copyfile(TOOLS / name, include / name)
    source, exe = tmp / "draw_test.cpp", tmp / "draw_test.exe"
    source.write_text(DRAW_TEST, encoding="utf-8")
    built = run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS",
                 f"-I{tmp / 'include'}", str(source), "-o", str(exe)])
    check(built.returncode == 0, "the draw test compiles without warnings", built.stderr[-1500:])
    if built.returncode:
        return
    base = {k: v for k, v in os.environ.items() if k not in ("R3HD_EXP_FRAMEGEN", "R3HD_HUD_MASK")}
    for label, args, env in (("with Frame Generation", [], {"R3HD_EXP_FRAMEGEN": "1"}), ("without it", ["off"], {}),
                             ("switched back", ["off"], {"R3HD_EXP_FRAMEGEN": "1", "R3HD_HUD_MASK": "off"})):
        ran = run([str(exe), *args], env={**base, **env})
        check(ran.returncode == 0, f"the draw rule, {label}", ran.stdout)


def generator_checks(tmp: Path) -> None:
    cxx = compiler()
    if sys.platform != "win32" or not cxx:
        skipped.append("generator on a software device (Windows)")
        return
    import g6p184_framegen_shaders_src as hlsl
    source, exe = tmp / "generator.hlsl", tmp / "generator_test.exe"
    source.write_text(hlsl.HLSL_SOURCE, encoding="utf-8", newline="\n")
    built = run([cxx, "-std=c++20", "-O2", "-D_CRT_SECURE_NO_WARNINGS", str(TOOLS / "g6p245_hud_mask_test.cpp"), "-o", str(exe),
                 "-ld3d11", "-ld3dcompiler"])
    check(built.returncode == 0, "the generator test compiles", built.stderr[-1500:])
    if built.returncode == 0:
        ran = run([str(exe), str(source)])
        check(ran.returncode == 0, "the generator keeps the HUD and moves the world", ran.stdout)
        print("  " + ran.stdout.strip().replace("\n", "\n  "))


def source_checks() -> None:
    import g6p245_hud_mask_shader_build as build
    header = text(TOOLS / "r3hd_hud_mask_shaders.h").split("\n")
    check(all(line in header for line in build.source_lines()), "r3hd_hud_mask_shaders.h was made from this source",
          "run tools/g6p245_hud_mask_shader_build.py")
    rule = "a < 1.5 / 255.0 ? 0.0 : a < 0.5 ? 1.0 / 3.0 : a < 0.95 ? 2.0 / 3.0 : 1.0"
    check(rule in text(TOOLS / "g6p245_hud_mask.hlsl") and rule in text(TOOLS / "r3hd_hud_mask.h"), "both renderers write the same mask")
    for name in ("g6p184_framegen_shaders_src.py", "g6p209_framegen_vulkan_shaders_src.py"):
        source = text(TOOLS / name)
        check(all(source.count(part) == 1 for part in ("min(c0.a, c1.a) > 0.5", "max(c0_static.a, c1_static.a)", "if (hud > 0.5) {",
                                                      "abs(a.a - hud) > 0.1")), f"{name}: the same rule")


def patch_checks() -> None:
    installed = SDK / "include" / "rex" / "r3hd_hud_mask.h"
    if not installed.is_file():
        skipped.append("patched SDK")
        return
    import g6p245_hud_mask_patch as patch
    for name in patch.HEADERS:
        check((SDK / "include" / "rex" / name).read_bytes() == (TOOLS / name).read_bytes(), f"{name} is installed")
    for rel, edits in patch.EDITS.items():
        source = text(SDK / rel)
        check(all(source.count(after) == 1 for _, after in edits), f"{rel}: every edit is there once",
              [after[:60] for _, after in edits if source.count(after) != 1])


def wiring_checks() -> None:
    bat = text(TOOLS / "build_milestone8.bat")
    check(bat.count("g6p245_hud_mask_patch.py ||") == 1 and bat.count("g6p245_hud_mask_regression.py ||") == 1
          and bat.index("g6p245_hud_mask_patch.py") > bat.index("g6p243_live_scale_patch.py"), "the production build patches and tests it")
    check("g6p245_hud_mask_regression.py" in text(TOOLS / "linux" / "r3hd_docker_linux.py"), "the Linux build tests it")
    for name in ("play.ps1", "linux/r3hd_play.py"):
        check("R3HD_HUD_MASK" in text(TOOLS / name), f"{name} keeps the test switch out of a start")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="g6p245_") as folder:
        draw_checks(Path(folder))
        generator_checks(Path(folder))
    source_checks()
    patch_checks()
    wiring_checks()
    print(f"G6-P245 HUD mask regression: {checks - failures}/{checks} passed" + (f"; skipped: {', '.join(skipped)}" if skipped else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
