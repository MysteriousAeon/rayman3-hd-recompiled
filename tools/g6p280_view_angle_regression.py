#!/usr/bin/env python3
"""G6-P280 regression: a wider field of view (tools/m2_host/r3hd_view_angle.h). No game run.

1. Host test tools/r3hd_view_angle_test.cpp: how much wider, the culling planes, the title's own angles put back.
2. The hook, the setting and every place that carries it.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import r3hd_settings as rs  # noqa: E402

checks = failures = 0


def check(ok, label, detail=""):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
        print(f"FAIL {label}  {detail}")


def text(path):
    return (TOOLS / path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def main():
    cxx = shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None) or shutil.which("g++")
    if cxx:
        with tempfile.TemporaryDirectory(prefix="g6p280_") as folder:
            exe = Path(folder) / "view_angle_test.exe"
            built = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                                    str(TOOLS / "r3hd_view_angle_test.cpp"), "-o", str(exe)], capture_output=True, text=True, errors="replace")
            check(built.returncode == 0, "host test compiles without warnings", built.stderr[-1500:])
            if built.returncode == 0:
                ran = subprocess.run([str(exe)], capture_output=True, text=True)
                check(ran.returncode == 0 and "R3HD_VIEW_ANGLE_TEST PASS" in ran.stdout, "host test passes", ran.stdout)

    trace, play, linux = text("m2_host/m2_trace.cpp"), text("play.ps1"), text("linux/r3hd_play.py")
    hook = trace[trace.index("REX_HOOK_RAW(sub_821C0DC0)"):trace.index("REX_EXTERN(__imp__sub_8211DAA8);")]
    check(hook.index("wider_view(") < hook.index("__imp__sub_821C0DC0(ctx, base)") and "perspective ? base + camera : nullptr" in hook, "only the title's 3D cameras, before their set-up")
    check("M18Load(film + r3hd_view_angle::kFilmCamera) ? 1.0f : factor" in trace, "film scenes keep their view")
    check("g_view_angle.NeedsSetUp(view)" in trace and "if (taller || wider || further) {" in trace, "a change while the camera holds still is shown at once")
    check("'r3hd_view_angle.h'" in text("m2_prepare.py"), "m2_prepare.py stages the header")

    registry = rs.load_registry()
    entry = registry["settings"].get("field_of_view", {})
    check(entry.get("values") == ["original", "wide10", "wide20", "wide30"] and entry.get("scope") == "preference", "the setting")
    check(entry.get("vanilla") == entry.get("hdplus") == "original", "off by default in both presets")
    check("$env:R3HD_FIELD_OF_VIEW = $FieldOfView\n" in play and "$env:R3HD_FIELD_OF_VIEW = $savedFieldOfView\n" in play and "FieldOfView = 'field_of_view'" in play, "play.ps1 sets and restores it")
    check('"R3HD_FIELD_OF_VIEW": "FieldOfView"' in linux and '"FieldOfView": "field_of_view"' in linux, "r3hd_play.py maps it")
    check('{"field_of_view", "R3HD_FIELD_OF_VIEW", When::kNow}' in text("m2_host/r3hd_live_apply.h"), "it changes while the game runs")
    check('{"field_of_view", Category::kDisplay}' in text("m2_host/r3hd_settings_page.h"), "it is on the Display page of the game's own settings")
    words = json.loads((ROOT / "config/settings/ui_strings.json").read_text(encoding="utf-8"))
    words = words.get("strings", words)
    for t in (entry.get("label"), entry.get("help"), *entry.get("value_labels", {}).values()):
        check(t in words and words[t].get("tr"), f"Turkish text of {t!r}")
    check("g6p280_view_angle_regression.py" in text("build_milestone8.bat") and "g6p280_view_angle_regression.py" in text("linux/r3hd_docker_linux.py"), "this regression runs in both builds")
    print(f"R3HD_G6P280 {'FAIL' if failures else 'PASS'} {checks} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
