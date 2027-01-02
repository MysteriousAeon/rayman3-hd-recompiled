"""Correct Hoodlum Outfits (tools/m2_host/r3hd_enemy_outfits.cpp): the setting in both launchers and in every build, and the
code itself on a small piece of memory. Never starts the game."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import m2_prepare as prepare  # noqa: E402
import r3hd_settings as settings  # noqa: E402

count, failed = 0, 0

CONTEXT = """#pragma once
#include <cstdint>
struct PPCRegister { uint32_t u32; };
struct PPCContext { PPCRegister r3, r4, r5; };
"""
LIVE = """#pragma once
#include <string>
inline std::string g_live;
namespace r3hd_live {
struct Value {  // as in tools/r3hd_live.h: c_str() is null when the setting is unset
  std::string text_;
  const char* c_str() const { return text_.empty() ? nullptr : text_.c_str(); }
  const std::string& text() const { return text_; }
};
inline Value Env(const char*) { return {g_live}; }
template <class T> struct Cached { template <class F> T Get(F f) { return f(); } };
}
"""


def check(what, ok, seen=""):
    global count, failed
    count += 1
    if not ok:
        failed += 1
        print("FAIL", what, str(seen)[:900])


def text(name):
    return (TOOLS / name).read_text(encoding="utf-8")


def profiles():
    reg = settings.load_registry()
    value = lambda *a, **k: settings.resolve(reg, *a, **k)["values"]["enemy_outfits"]  # noqa: E731
    check("Vanilla keeps the Xbox 360 look, HD+ corrects it", (value("vanilla"), value("hdplus")) == ("original", "separate"))
    for base in ("vanilla", "hdplus"):
        for v in ("original", "separate"):
            check(f"Custom from {base} can choose {v}", value(settings=settings.make_settings(reg, "custom", base, [f"enemy_outfits={v}"])) == v)


def wiring():
    play, linux = text("play.ps1"), text("linux/r3hd_play.py")
    for token in ("[ValidateSet('original', 'separate')][string]$EnemyOutfits = 'original'", "EnemyOutfits = 'enemy_outfits'",
                  "$env:R3HD_ENEMY_OUTFITS = $EnemyOutfits", "$env:R3HD_ENEMY_OUTFITS = $savedEnemyOutfits", "enemy_outfits = $EnemyOutfits"):
        check("play.ps1: " + token, token in play)
    check("the Linux launcher passes it on", '"EnemyOutfits": "enemy_outfits"' in linux and '"R3HD_ENEMY_OUTFITS": "EnemyOutfits"' in linux)
    check("it can change while the game runs", '{"enemy_outfits", "R3HD_ENEMY_OUTFITS", When::kNow}' in text("m2_host/r3hd_live_apply.h"))
    # Without the file the game still links: the title's own functions are used and the setting does nothing.
    project = prepare.add_host_sources("add_executable(r3hd\n    src/main.cpp\n)\n")
    check("the Windows project gets it once", project.count("src/r3hd_enemy_outfits.cpp") == 1 and prepare.add_host_sources(project) == project, project)
    check("every source of the project is copied", {n[4:] for n in prepare.HOST_SOURCES} <= set(prepare.HOST_FILES))
    check("the quick build takes new files too", "m2_prepare.HOST_FILES" in text("native_renderer/build.py") and "add_host_sources" in text("native_renderer/build.py"))
    for name in ("m2_prepare.py", "linux/game/CMakeLists.txt", "portability/switch/app/CMakeLists.txt", "portability/macos/link.sh"):
        check(f"{name} builds the file", "r3hd_enemy_outfits" in text(name))


def behaviour():
    cxx = os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++")
    llvm = Path(r"C:\Program Files\LLVM\bin\clang++.exe")
    if not cxx and llvm.exists():
        cxx = str(llvm)
    if not cxx:
        return print("SKIPPED without: a C++ compiler")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "rex/ppc").mkdir(parents=True)
        (d / "rex/ppc/context.h").write_text(CONTEXT)
        (d / "rex/r3hd_live.h").write_text(LIVE)
        exe = d / "test.exe"
        r = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", f"-I{d}", f"-I{TOOLS}", str(TOOLS / "r3hd_enemy_outfits_test.cpp"), "-o", str(exe)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("the test compiles without a warning", r.returncode == 0 and "warning" not in r.stderr, r.stderr)
        if r.returncode == 0:
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            check("the test passes", r.returncode == 0, r.stdout)


profiles()
wiring()
behaviour()
print("R3HD_ENEMY_OUTFITS_REGRESSION", "FAIL" if failed else "PASS", f"checks={count}")
sys.exit(failed != 0)
