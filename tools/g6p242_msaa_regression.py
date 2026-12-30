#!/usr/bin/env python3
"""G6-P242 (D-466) regression: 4x multisampling of the world.

No game run. Parts that need a compiler, the shader compilers or the SDK say so and are skipped without them.

1. Policy: tools/r3hd_msaa.h compiled and driven with the title's frame as recorded, and with frames that differ.
2. Shaders: r3hd_msaa_shaders.h belongs to the present sources; with the compilers it is made again and compared.
3. Patch: every edit is in the SDK once, and replaying it changes nothing.
4. Wiring: settings, launchers, the live change, PC Settings, staging, and that the default is off.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
SDK = ROOT / "external" / "rexglue-sdk"
sys.path.insert(0, str(TOOLS))
import g6p242_msaa_shader_build as shaders  # noqa: E402
import r3hd_settings as rs  # noqa: E402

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


POLICY_TEST = r'''
#include <rex/r3hd_msaa.h>
#include <cstdio>
using namespace r3hd_msaa;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
using S = Policy::Step; using St = Draw::Stencil;
static Draw Make(uint32_t pitch, uint32_t samples, bool color, bool write, St stencil, int mark, bool always = false) {
  Draw d; d.pitch = pitch; d.samples = samples; d.color = color; d.depth_test = true; d.depth_write = write;
  d.depth_always = always; d.stencil = stencil; d.mark = uint8_t(mark); d.color_base = 0; d.depth_base = 0x400;
  return d;
}
static const Draw clear = Make(640, 4, true, true, St::kMark, 0, true), world = Make(1280, 1, true, true, St::kOff, 0),
                  hero = Make(1280, 1, true, true, St::kMark, 2), shade = Make(1280, 1, true, true, St::kOff, 0, true),
                  glow = Make(1280, 1, true, false, St::kOff, 0), hero_glow = Make(1280, 1, true, false, St::kMark, 2);
static Draw Shadow(uint32_t samples) { Draw d = Make(520, samples, false, true, St::kOff, 0, samples == 4); d.depth_base = 0; return d; }
static Draw Hud() { Draw d = glow; d.depth_test = false; return d; }
// one frame; returns the number of multisampled draws
static int Frame(Policy& p, bool on, bool shadows, bool marked) {
  int n = 0; auto draw = [&](const Draw& d) { const S s = p.OnDraw(d, on); n += s != S::kNone; return s; };
  CHECK(draw(clear) == S::kNone); CHECK(draw(clear) == S::kNone);
  const S begin = draw(world); CHECK(begin == (on ? S::kWorld : S::kNone));
  CHECK(draw(marked ? hero : world) == (on ? S::kStay : S::kNone)); CHECK(draw(world) == (on ? S::kStay : S::kNone));
  CHECK(p.active() == on); if (on) CHECK(p.mark() == (marked ? 2 : 0));
  p.OnCopy(); CHECK(!p.active()); p.OnCopy();
  if (shadows) { draw(Shadow(1)); draw(Shadow(4)); draw(Shadow(1)); CHECK(!p.active()); p.OnCopy(); }
  CHECK(draw(shade) == S::kNone);
  CHECK(draw(glow) == (on ? S::kBlend : S::kNone)); CHECK(draw(hero_glow) == (on ? S::kStay : S::kNone));
  CHECK(draw(glow) == (on ? S::kStay : S::kNone));
  p.OnCopy(); CHECK(!p.active());
  CHECK(draw(Hud()) == S::kNone); CHECK(draw(glow) == S::kNone); CHECK(draw(world) == S::kNone);
  p.OnCopy();
  return n;
}
int main() {
  CHECK(!ParseOn(nullptr)); CHECK(!ParseOn("")); CHECK(!ParseOn("off")); CHECK(!ParseOn("1")); CHECK(ParseOn("on"));
  CHECK(StencilUse(false, true, 3, 1, 1, 1, 0) == St::kOff);
  CHECK(StencilUse(true, false, 7, 0, 2, 0, 0xFF) == St::kMark);
  CHECK(StencilUse(true, true, 7, 0, 2, 0, 0xFF) == St::kOther); CHECK(StencilUse(true, false, 3, 0, 2, 0, 0xFF) == St::kOther);
  CHECK(StencilUse(true, false, 7, 0, 2, 0, 0x0F) == St::kOther); CHECK(StencilUse(true, false, 7, 0, 2, 2, 0xFF) == St::kOther);
  { Policy p; CHECK(p.OnDraw(world, true) == S::kNone); CHECK(Frame(p, true, true, true) == 6); CHECK(Frame(p, true, false, false) == 6);
    CHECK(Frame(p, false, true, true) == 0); CHECK(Frame(p, true, true, false) == 6); }
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); CHECK(p.OnDraw(Hud(), true) == S::kNone);      // the interface ends it
    CHECK(p.OnDraw(world, true) == S::kNone); }
  { Policy p; p.OnDraw(clear, true); p.OnDraw(hero, true); Draw d = hero; d.mark = 3;                      // a second mark cannot come back
    CHECK(p.OnDraw(d, true) == S::kNone); CHECK(!p.active()); }
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); Draw d = world; d.stencil = St::kOther;       // a stencil test
    CHECK(p.OnDraw(d, true) == S::kNone); }
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); Draw d = world; d.other_color = true;         // a second colour target
    CHECK(p.OnDraw(d, true) == S::kNone); }
  { Policy p; p.OnDraw(clear, true); Draw d = world; d.color_base = 0x100; CHECK(p.OnDraw(d, true) == S::kNone);  // other memory
    CHECK(p.OnDraw(world, true) == S::kNone); }
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); p.OnCopy(); CHECK(p.OnDraw(glow, true) == S::kNone);  // no shading pass
    CHECK(p.OnDraw(glow, true) == S::kNone); }
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); p.OnCopy(); p.OnDraw(shade, true); p.OnDraw(glow, true);
    CHECK(p.OnDraw(world, true) == S::kNone); }                                                          // depth written later on
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); CHECK(p.OnDraw(world, false) == S::kNone); CHECK(!p.active());  // turned off
    p.OnCopy(); CHECK(p.OnDraw(shade, true) == S::kNone); CHECK(p.OnDraw(glow, true) == S::kNone); }     // and on: from the next clear
  { Policy p; p.OnDraw(clear, true); p.OnDraw(world, true); p.Reset(); CHECK(!p.active()); CHECK(p.OnDraw(world, true) == S::kNone);
    p.OnCopy(); p.OnDraw(shade, true); CHECK(p.OnDraw(glow, true) == S::kNone); }                        // no targets
  { Policy p; Draw d = clear; d.mark = 1; p.OnDraw(d, true); CHECK(p.OnDraw(world, true) == S::kNone); }  // not that clear
  return failures != 0;
}
'''


def policy_checks(tmp: Path) -> None:
    cxx = shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None) \
        or shutil.which("g++")
    if not cxx:
        skipped.append("C++ compiler")
        return
    include = tmp / "include" / "rex"
    include.mkdir(parents=True)
    for name in ("r3hd_msaa.h", "r3hd_live.h"):
        shutil.copyfile(TOOLS / name, include / name)
    source, exe = tmp / "msaa_test.cpp", tmp / "msaa_test.exe"
    # The game's one table of live settings is the runtime's; on Windows that is an exported function.
    source.write_text(POLICY_TEST + "\n#if defined(_WIN32)\nextern \"C\" r3hd_live::Table* R3HDLiveTable() { static r3hd_live::Table t; return &t; }\n#endif\n",
                      encoding="utf-8")
    built = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{tmp / 'include'}",
                            str(source), "-o", str(exe)], capture_output=True, text=True, errors="replace")
    check(built.returncode == 0, "policy test compiles without warnings", built.stderr[-1500:])
    if built.returncode == 0:
        ran = subprocess.run([str(exe)], capture_output=True, text=True)
        check(ran.returncode == 0, "policy test passes", ran.stdout)


def shader_checks() -> None:
    made = text(TOOLS / "r3hd_msaa_shaders.h")
    check(all(line in made.split("\n") for line in shaders.source_lines()), "the compiled shaders belong to the present sources")
    check(all(f" {name}[] = {{" in made for name in (*shaders.PROGRAMS, *shaders.SPIRV)), "every program is there")
    try:
        again = shaders.build()
    except (OSError, subprocess.CalledProcessError) as error:
        skipped.append(f"shader compilers ({type(error).__name__})")
        return
    check(again == made, "compiled again, the shaders are the same")


def patch_checks() -> None:
    if not (SDK / "include" / "rex" / "r3hd_msaa.h").is_file():
        skipped.append("patched SDK")
        return
    import g6p242_msaa_patch as patch
    for name in patch.HEADERS:
        check((SDK / "include/rex" / name).read_bytes() == (TOOLS / name).read_bytes(), f"{name} is installed")
    for rel, edits in patch.EDITS.items():
        source = text(SDK / rel)
        check(all(source.count(after) == 1 for _, after in edits), f"{rel}: every edit is there once",
              [after[:60] for _, after in edits if source.count(after) != 1])


def wiring_checks() -> None:
    settings = rs.load_registry()["settings"]
    entry, edges = settings.get("msaa", {}), settings["edge_smoothing"]
    check(entry.get("values") == ["off", "on"] and entry.get("vanilla") == entry.get("hdplus") == "off" and rs.scope(entry) == "preference",
          "multisampling is a preference and off by default")
    check(edges["values"] == ["original", "corrected", "off"], "the title's own smoothing can be turned off")
    play, linux = text(TOOLS / "play.ps1"), text(TOOLS / "linux" / "r3hd_play.py")
    check("[ValidateSet('off', 'on')][string]$Msaa = 'off'," in play and "Msaa = 'msaa';" in play and "$env:R3HD_MSAA = $Msaa\n" in play
          and "$env:R3HD_MSAA = $savedMsaa\n" in play, "play.ps1 sets and restores R3HD_MSAA")
    check("[ValidateSet('original', 'corrected', 'off')][string]$EdgeSmoothing" in play, "play.ps1 takes all three smoothing values")
    check('"Msaa": "msaa"' in linux and '"R3HD_MSAA": "Msaa"' in linux, "r3hd_play.py maps it")
    check('{"msaa", "R3HD_MSAA", When::kNow}' in text(TOOLS / "m2_host" / "r3hd_live_apply.h"), "it changes while the game runs")
    check('{"msaa", Category::kGraphics}' in text(TOOLS / "m2_host" / "r3hd_settings_page.h"), "PC Settings shows it under Graphics")
    bat = text(TOOLS / "build_milestone8.bat")
    check(bat.count("g6p242_msaa_patch.py ||") == 1 and bat.count("g6p242_msaa_regression.py ||") == 1, "the production build patches and tests it")
    patch = text(TOOLS / "g6p242_msaa_patch.py")
    check("getenv" not in patch + text(TOOLS / "r3hd_msaa_d3d12.h") + text(TOOLS / "r3hd_msaa_vulkan.h"), "no direct read of the environment")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="g6p242_") as folder:
        policy_checks(Path(folder))
    shader_checks()
    patch_checks()
    wiring_checks()
    for name in skipped:
        print(f"SKIPPED without: {name}")
    print(f"G6P242_MSAA_REGRESSION {'PASS' if not failures else 'FAIL'} passed={checks - failures}/{checks}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
