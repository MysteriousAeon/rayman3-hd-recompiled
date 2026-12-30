#!/usr/bin/env python3
"""G6-P295 regression: larger subtitles (tools/m2_host/r3hd_subtitle_size.h). No game run.

1. Host test tools/r3hd_subtitle_size_test.cpp: the size that fits, the size codes, the dark box.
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
        with tempfile.TemporaryDirectory(prefix="g6p295_") as folder:
            exe = Path(folder) / "subtitle_size_test.exe"
            built = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                                    str(TOOLS / "r3hd_subtitle_size_test.cpp"), "-o", str(exe)], capture_output=True, text=True, errors="replace")
            check(built.returncode == 0, "host test compiles without warnings", built.stderr[-1500:])
            if built.returncode == 0:
                ran = subprocess.run([str(exe)], capture_output=True, text=True)
                check(ran.returncode == 0 and "R3HD_SUBTITLE_SIZE_TEST PASS" in ran.stdout, "host test passes", ran.stdout)

    trace, play, linux = text("m2_host/m2_trace.cpp"), text("play.ps1"), text("linux/r3hd_play.py")
    hook = trace[trace.index("REX_HOOK_RAW(sub_82225418)"):trace.index("static void SubtitleBox(PPCContext& ctx, uint8_t* base, uint32_t from) {")]
    check(hook.index("return __imp__sub_82225418(ctx, base);") < hook.index("SubtitleMeasure("), "every other text of the title is left alone")
    check("std::memcpy(own, text, sizeof(own));" in hook and "std::memcpy(text, own, sizeof(own));" in hook and "ctx.r1.u64 = stack;" in hook, "the title's text comes back after the call")
    check("std::memcpy(keep, base + r3hd_subsize::kSizeY, 8);" in trace and "std::memcpy(base + r3hd_subsize::kSizeY, keep, 8);" in trace, "and so do the sizes it measures with")
    check("ctx.r4.u32 == r3hd_subsize::SlotOf(M18Load(r3hd_subsize::kVoiceSlot))" in hook, "of the 200 texts only the voices' one grows; menus and hints do not")
    measure = trace[trace.index("static SubtitleText SubtitleMeasure("):trace.index("static float SubtitleOwnSize(")]
    ready, used, back = (measure.index(x) for x in ("M18Store(r3hd_subsize::kScreen, screen);", "  measure(own, size, w, h);", "M18Store(r3hd_subsize::kScreen, shown);"))
    check(ready < used < back and measure.index("std::memcpy(base + r3hd_subsize::kScaleY, scale, 8);") > used,
          "the title's measuring routine gets its screen first: it is empty until a first text was drawn, and the game stopped there")
    check("'r3hd_subtitle_size.h'" in text("m2_prepare.py"), "m2_prepare.py stages the header")

    registry = rs.load_registry()
    entry = registry["settings"].get("subtitle_size", {})
    check(entry.get("values") == ["original", "large", "larger"] and entry.get("scope") == "preference", "the setting")
    check(entry.get("vanilla") == entry.get("hdplus") == "original", "off by default in both presets")
    check("$env:R3HD_SUBTITLE_SIZE = $SubtitleSize\n" in play and "$env:R3HD_SUBTITLE_SIZE = $savedSubtitleSize\n" in play and "SubtitleSize = 'subtitle_size'" in play, "play.ps1 sets and restores it")
    check('"R3HD_SUBTITLE_SIZE": "SubtitleSize"' in linux and '"SubtitleSize": "subtitle_size"' in linux, "r3hd_play.py maps it")
    check('{"subtitle_size", "R3HD_SUBTITLE_SIZE", When::kNow}' in text("m2_host/r3hd_live_apply.h"), "it changes while the game runs")
    check('{"subtitle_size", Category::kAudio}' in text("m2_host/r3hd_settings_page.h"), "it is on the Sound and subtitles page of the game's own settings")
    words = json.loads((ROOT / "config/settings/ui_strings.json").read_text(encoding="utf-8"))
    words = words.get("strings", words)
    for t in (entry.get("label"), entry.get("help"), *entry.get("value_labels", {}).values()):
        check(t in words and words[t].get("tr"), f"Turkish text of {t!r}")
    check("g6p295_subtitle_size_regression.py" in text("build_milestone8.bat") and "g6p295_subtitle_size_regression.py" in text("linux/r3hd_docker_linux.py"), "this regression runs in both builds")
    print(f"R3HD_G6P295 {'FAIL' if failures else 'PASS'} {checks} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
