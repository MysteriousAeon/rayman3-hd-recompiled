#!/usr/bin/env python3
"""G6-P235 regression: texture filtering of the world, the title's own edge smoothing, the box behind "Saving...".

No game run. Parts that need the owner's game data, the decrypted image or a compiler say so and are skipped without them.

1. Header: tools/m2_host/r3hd_picture.h compiled and tested on made-up shaders (all edits or none, exact restore, scale
   changes, reloaded shaders, fail closed).
2. Title: the constants the header looks for are the ones in the shipped shaders' code, and the hooked functions and
   device calls are what the header says.
3. Data: shaderTex\\AreaMap.dds is 85 x 85, which is what the corrected constants describe.
4. Wiring: settings, launchers, live changes, staging, and the renderer publishes its scale.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
GAME = Path(os.environ.get("R3HD_GAME_DIR") or ROOT / "private" / "extracted" / "5841123F")
sys.path.insert(0, str(TOOLS))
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


HEADER_TEST = r'''
#include "m2_host/r3hd_picture.h"
#include <cstdio>
#include <vector>
using namespace r3hd_picture;
static int failures = 0;
#define CHECK(c) do { if (!(c)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
using R = SmoothingEdits::Result;
struct Shaders {
  std::vector<uint8_t> v = std::vector<uint8_t>(kSearch, 0x5A), p = std::vector<uint8_t>(kSearch, 0xA5);
  uint32_t at[kEditCount] = {0x30, 0x60, 0x70, 0x40, 0x514};
  Shaders() {
    for (int k = 0; k < kEditCount; ++k)
      for (uint32_t i = 0; i < kEdits[k].words; ++i) Store(Side(k) + at[k] + 4 * i, kEdits[k].shipped[i]);
  }
  uint8_t* Side(int k) { return kEdits[k].vertex ? v.data() : p.data(); }
  uint32_t Word(int k, int i) { return Load(Side(k) + at[k] + 4 * i); }
};
static bool Near(uint32_t w, double x) { const double d = AsFloat(w) - x; return d < 1e-9 && d > -1e-9; }
int main() {
  CHECK(ParseFilter(nullptr) == -1); CHECK(ParseFilter("") == -1); CHECK(ParseFilter("original") == -1);
  CHECK(ParseFilter("ANISO16") == -1); CHECK(ParseFilter("trilinear") == 0); CHECK(ParseFilter("aniso4") == 3);
  CHECK(ParseFilter("aniso8") == 4); CHECK(ParseFilter("aniso16") == 5);
  CHECK((kSavingBox & 0xFFFFFF) == 0 && (kSavingBoxLight & 0xFFFFFF) == 0 && kSavingBoxLight < kSavingBox);

  Shaders s;
  const Shaders shipped;
  SmoothingEdits e;
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kOriginal, 2, 2) == R::kUnchanged);
  CHECK(s.v == shipped.v && s.p == shipped.p);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kCorrected, 2, 3) == R::kApplied);
  CHECK(Near(s.Word(0, 0), 1.0 / 2560)); CHECK(Near(s.Word(0, 1), 1.0 / 2160));
  CHECK(Near(s.Word(0, 2), -1.0 / 2560)); CHECK(Near(s.Word(0, 3), -1.0 / 2160));
  CHECK(s.Word(1, 0) == 0xBFC00000u); CHECK(Near(s.Word(1, 1), 1.0 / 2160)); CHECK(Near(s.Word(1, 2), -0.25 / 2560));
  CHECK(Near(s.Word(1, 3), 1.0 / 2560)); CHECK(Near(s.Word(2, 1), 1.0 / 2560)); CHECK(Near(s.Word(2, 2), -0.25 / 2160));
  CHECK(s.Word(2, 3) == 0x3F666666u); CHECK(s.Word(3, 0) == 0x3F666666u); CHECK(s.Word(3, 1) == 0x3FC00000u);
  CHECK(AsFloat(s.Word(3, 2)) == 17.0f); CHECK(Near(s.Word(3, 3), 1.0 / 84)); CHECK(s.Word(4, 2) == 0xA103FD00u);
  CHECK(s.Word(4, 0) == 0xC80F8000u && s.Word(4, 1) == 0x0000B100u);
  size_t changed = 0;
  for (size_t i = 0; i < s.v.size(); i += 4) changed += Load(&s.v[i]) != Load(&shipped.v[i]);
  for (size_t i = 0; i < s.p.size(); i += 4) changed += Load(&s.p[i]) != Load(&shipped.p[i]);
  CHECK(changed == 4 + 3 + 2 + 2 + 1);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kCorrected, 2, 3) == R::kUnchanged);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kCorrected, 1, 1) == R::kApplied);   // from the shipped values, not the last ones
  CHECK(s.Word(0, 0) == 0x3A4CCCCDu && s.Word(2, 2) == 0xB9B60B61u);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kOriginal, 1, 1) == R::kRestored);
  CHECK(s.v == shipped.v && s.p == shipped.p);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kOff, 1, 1) == R::kApplied);         // every weight times c250.w, which is 0
  CHECK(s.Word(4, 0) == 0xC80F8000u && s.Word(4, 1) == 0x00001B00u && s.Word(4, 2) == 0xA103FA00u);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kOff, 1, 1) == R::kUnchanged);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kCorrected, 1, 1) == R::kApplied);
  CHECK(s.Word(4, 1) == 0x0000B100u && s.Word(4, 2) == 0xA103FD00u);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kOff, 1, 1) == R::kApplied);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kOriginal, 1, 1) == R::kRestored);
  CHECK(s.v == shipped.v && s.p == shipped.p);
  CHECK(ParseEdges(nullptr) == Edges::kOriginal && ParseEdges("Off") == Edges::kOriginal && ParseEdges("off") == Edges::kOff);
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kCorrected, 3, 3) == R::kApplied);
  s = shipped;                                                          // the title wrote its shaders again, same place
  CHECK(e.Update(s.v.data(), s.p.data(), Edges::kCorrected, 3, 3) == R::kApplied && Near(s.Word(0, 0), 1.0 / 3840));
  Shaders other;                                                        // or elsewhere
  CHECK(e.Update(other.v.data(), other.p.data(), Edges::kCorrected, 3, 3) == R::kApplied && Near(other.Word(0, 0), 1.0 / 3840));
  CHECK(e.Update(nullptr, nullptr, Edges::kCorrected, 3, 3) == R::kUnchanged);       // not loaded yet

  for (int k = 0; k < kEditCount; ++k) {                                // one part missing or there twice: nothing is touched
    Shaders missing; Store(missing.Side(k) + missing.at[k], 0x11223344u);
    const Shaders before = missing;
    SmoothingEdits a;
    CHECK(a.Update(missing.v.data(), missing.p.data(), Edges::kCorrected, 2, 2) == R::kNotFound);
    CHECK(missing.v == before.v && missing.p == before.p);
    CHECK(a.Update(missing.v.data(), missing.p.data(), Edges::kCorrected, 2, 2) == R::kUnchanged);  // said once
    Shaders twice;
    for (uint32_t i = 0; i < kEdits[k].words; ++i) Store(twice.Side(k) + 0x700 + 4 * i, kEdits[k].shipped[i]);
    SmoothingEdits b;
    CHECK(b.Update(twice.v.data(), twice.p.data(), Edges::kCorrected, 2, 2) == R::kNotFound);
  }
  return failures != 0;
}
'''


def header_checks(tmp: Path) -> None:
    cxx = shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None) \
        or shutil.which("g++")
    if not cxx:
        skipped.append("C++ compiler")
        return
    source, exe = tmp / "picture_test.cpp", tmp / "picture_test.exe"
    source.write_text(HEADER_TEST, encoding="utf-8")
    built = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                            str(source), "-o", str(exe)], capture_output=True, text=True, errors="replace")
    check(built.returncode == 0, "header test compiles without warnings", built.stderr[-1500:])
    if built.returncode == 0:
        ran = subprocess.run([str(exe)], capture_output=True, text=True)
        check(ran.returncode == 0, "header test passes", ran.stdout)


def title_checks() -> None:
    image = ROOT / "private" / "work" / "default_image.bin"
    if not image.is_file():
        skipped.append("decrypted image")
        return
    data = image.read_bytes()
    word = lambda a: struct.unpack_from(">I", data, a - 0x82000000)[0]  # noqa: E731

    def calls(start: int, end: int) -> set[int]:
        out = set()
        for a in range(start, end, 4):
            w = word(a)
            if w >> 26 == 18 and w & 3 == 1:
                offset = w & 0x03FFFFFC
                out.add((a + (offset - 0x04000000 if offset & 0x02000000 else offset)) & 0xFFFFFFFF)
        return out
    check({0x8230B220, 0x8230B078} <= calls(0x821C4E70, 0x821C5400), "device start-up sets the filters")
    check({0x8230B220, 0x8230B078} <= calls(0x821DB128, 0x821DB900), "the end-of-frame edge smoothing sets them again")
    check(0x82111D58 in calls(0x82112E98, 0x82113200), "sub_82112E98 draws the box behind the message")


def data_checks() -> None:
    found = next((p for p in (GAME / "Gamedata" / "shaderTex").glob("*") if p.name.lower() == "areamap.dds"), None) \
        if (GAME / "Gamedata" / "shaderTex").is_dir() else None
    if not found:
        skipped.append("owner's game data (shaderTex/AreaMap.dds)")
        return
    head = found.read_bytes()[:128]
    check(head[:4] == b"DDS " and struct.unpack_from("<II", head, 12) == (85, 85), "AreaMap.dds is 85 x 85", struct.unpack_from("<II", head, 12))


def wiring_checks() -> None:
    registry = rs.load_registry()
    names = {"texture_filter": ("TextureFilter", "R3HD_TEXTURE_FILTER", "aniso16"),
             "edge_smoothing": ("EdgeSmoothing", "R3HD_EDGE_SMOOTHING", "corrected"),
             "saving_box": ("SavingBox", "R3HD_SAVING_BOX", "light")}
    play, linux, live = text(TOOLS / "play.ps1"), text(TOOLS / "linux/r3hd_play.py"), text(TOOLS / "m2_host/r3hd_live_apply.h")
    header, trace = text(TOOLS / "m2_host/r3hd_picture.h"), text(TOOLS / "m2_host/m2_trace.cpp")
    for key, (parameter, variable, hd) in names.items():
        entry = registry["settings"].get(key, {})
        check(entry.get("vanilla") == "original" and entry.get("hdplus") == hd and rs.scope(entry) == "preset", f"{key}: Vanilla keeps the original")
        check(f"${parameter} = 'original'," in play and f"{parameter} = '{key}';" in play and f"$env:{variable} = ${parameter}\n" in play
              and f"$env:{variable} = $saved{parameter}\n" in play, f"{key}: play.ps1 sets and restores {variable}")
        check(f'"{parameter}": "{key}"' in linux and f'"{variable}": "{parameter}"' in linux, f"{key}: r3hd_play.py maps it")
        check(f'{{"{key}", "{variable}", When::kNow}}' in live, f"{key}: changes while the game runs")
        check(all(value == "original" or f'"{value}"' in header for value in entry.get("values", [])), f"{key}: the header knows every value")
    check("'r3hd_picture.h'" in text(TOOLS / "m2_prepare.py"), "m2_prepare.py stages the header")
    body = trace[trace.index("// G6-P235: texture filtering of the world"):trace.index("static r3hd_subbg::Mode SubtitleBgModeOnce")]
    check(all(f"REX_HOOK_RAW({f})" in body for f in ("sub_8210DD98", "sub_821F78A0", "sub_821DB128", "sub_82112E98", "sub_821E43E8")),
          "the five hooks are defined")
    check("REX_STORE" not in body and "getenv" not in body, "the hooks write no guest memory of their own and read no environment")
    patch = text(TOOLS / "g6p221_live_settings_patch.py")
    check(patch.count("draw_scale_x2.store(") == 2 and "draw_scale_x2" in text(TOOLS / "r3hd_live.h"), "both renderers publish their scale")
    check("g6p235_picture_regression.py" in text(TOOLS / "build_milestone8.bat"), "this regression runs in the production build")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="g6p235_") as folder:
        header_checks(Path(folder))
    title_checks()
    data_checks()
    wiring_checks()
    for name in skipped:
        print(f"SKIPPED without: {name}")
    print(f"G6P235_PICTURE_REGRESSION {'PASS' if not failures else 'FAIL'} passed={checks - failures}/{checks}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
