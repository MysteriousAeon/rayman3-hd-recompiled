#!/usr/bin/env python3
"""G6-P232 regression: the ultrawide view (tools/m2_host/r3hd_ultrawide.h, tools/g6p210_aspect.h). No game run.

1. Host test tools/r3hd_ultrawide_test.cpp: when the wider view is on, planes, the interface's vertices.
2. Title: the 2D draws lie in the address range the hook checks, use one vertex format, and nothing else does.
3. Launchers: the factor for the picture's columns, the same in play.ps1 and r3hd_play.py.
4. Wiring: off by default everywhere, live, one decision for the title, the presenter and the interface.
"""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path[:0] = [str(TOOLS), str(TOOLS / "linux")]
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


def host_test() -> None:
    cxx = shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None) \
        or shutil.which("g++")
    if not cxx:
        skipped.append("C++ compiler")
        return
    with tempfile.TemporaryDirectory(prefix="g6p232_") as folder:
        exe = Path(folder) / "ultrawide_test.exe"
        built = subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}",
                                str(TOOLS / "r3hd_ultrawide_test.cpp"), "-o", str(exe)], capture_output=True, text=True, errors="replace")
        check(built.returncode == 0, "host test compiles without warnings", built.stderr[-1500:])
        if built.returncode == 0:
            ran = subprocess.run([str(exe)], capture_output=True, text=True)
            check(ran.returncode == 0 and "R3HD_ULTRAWIDE_TEST PASS" in ran.stdout, "host test passes", ran.stdout)


def title_checks() -> None:
    image = ROOT / "private" / "work" / "default_image.bin"
    if not image.is_file():
        skipped.append("decrypted image")
        return
    data = image.read_bytes()
    word = lambda a: struct.unpack_from(">I", data, a - 0x82000000)[0]  # noqa: E731
    first, end = 0x821E2768, 0x821E7900

    def calls_to(target: int, start: int, stop: int) -> list[int]:
        found = []
        for a in range(start, stop, 4):
            w = word(a)
            if w >> 26 == 18 and w & 3 == 1:
                offset = w & 0x03FFFFFC
                if (a + (offset - 0x04000000 if offset & 0x02000000 else offset)) & 0xFFFFFFFF == target:
                    found.append(a)
        return found
    binds = calls_to(0x8230BC28, first, end)
    check(len(binds) == 14, "fourteen stream bindings in the 2D range", [f"{a:08X}" for a in binds])
    # li r7,36 within the instructions that set the call up. The one at 821E7278 has another format; the hook leaves its draw alone.
    other = [a for a in binds if not any(word(b) == 0x38E00024 for b in range(a - 48, a, 4))]
    check(other == [0x821E7278], "all but one bind 36-byte vertices", [f"{a:08X}" for a in other])
    draws, fans = calls_to(0x823266E0, first, end), calls_to(0x823262C8, first, end)
    check(len(draws) == 13 and len(fans) == 1, "thirteen quad draws and one fan", ([f"{a:08X}" for a in draws], [f"{a:08X}" for a in fans]))
    for a in draws + fans:
        check(any(a - 0x60 <= b < a for b in binds) or a - max((b for b in binds if b < a), default=0) < 0x200,
              f"{a:08X} draws what its own function bound")
    pages = [a for a in calls_to(0x821E30E0, 0x82130000, 0x82140000)]
    check({0x82133448, 0x821334D0, 0x82133558, 0x82133618, 0x821367B8, 0x82138820, 0x821388A8} <= {max((b for b in range(a - 0x140, a, 4) if word(b) == 0x7D8802A6), default=0) for a in pages}
          and all(0x82133000 <= a < 0x8213A000 for a in pages), "the menu's pictures, its seven painted pages among them, lie in the menu's range")
    check(len(calls_to(0x82326228, 0x821C9DD0, 0x821CA180)) == 3 and calls_to(0x82323978, 0x821C9DD0, 0x821CA180) == [0x821CA168],
          "the loading screen: background, text and bar, then the frame is shown, all in one function")
    users = calls_to(0x8227AC50, 0x82270000, 0x82280000)
    check(len(users) == 5 and word(0x822717C8) == 0x48009488 and struct.unpack_from(">f", data, 0x5DC0)[0] == 100.0,
          "five calls and one jump (822717C8) take the place of a scene point, in percent", [f"{a:08X}" for a in users])


COLUMNS = [(1, 1280, 720), (2, 2560, 1440), (3, 3840, 2160), (1, 1280, 800), (2, 1920, 1200), (2, 2560, 1080), (2, 3440, 1440),
           (3, 3840, 1600), (2, 5120, 1440), (3, 7680, 2160), (1, 2560, 1080), (3, 3440, 1440), (1, 0, 0), (1, 1720, 720)]
WANT_AUTO = [1, 2, 3, 1, 2, 2, 3, 3, 4, 4, 2, 3, 1, 2]
WANT_SET = [1, 2, 3, 1, 2, 3, 3, 4, 4, 4, 2, 4, 1, 2]


def launcher_checks() -> None:
    import r3hd_play
    for want, auto in ((WANT_AUTO, True), (WANT_SET, False)):
        got = [r3hd_play.wide_columns(scale, (w, h), auto) for scale, w, h in COLUMNS]
        check(got == want, f"r3hd_play.py columns, auto={auto}", got)
    play = text(TOOLS / "play.ps1")
    body = re.search(r"^function Get-WideColumns\(.*?^}\n", play, re.M | re.S)
    check(bool(body), "play.ps1 has Get-WideColumns")
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if not body or not shell:
        skipped.append("PowerShell")
        return
    script = body.group(0) + "\n" + "\n".join(f"Get-WideColumns {s} {w} {h} ${str(a).lower()}" for a in (True, False) for s, w, h in COLUMNS)
    ran = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True)
    check([int(x) for x in ran.stdout.split()] == WANT_AUTO + WANT_SET, "play.ps1 gives the same columns", ran.stdout + ran.stderr[-500:])
    check("if ($Ultrawide -eq 'on' -and -not $scale32)" in play and '"--draw_resolution_scale_x=$columns"' in play, "play.ps1 passes them on")


def wiring_checks() -> None:
    entry = rs.load_registry()["settings"].get("ultrawide", {})
    check(entry.get("vanilla") == entry.get("hdplus") == "off" and rs.scope(entry) == "preference", "off in every profile")
    play, linux = text(TOOLS / "play.ps1"), text(TOOLS / "linux/r3hd_play.py")
    check("$env:R3HD_ULTRAWIDE = $Ultrawide\n" in play and "$env:R3HD_ULTRAWIDE = $savedUltrawide\n" in play, "play.ps1 sets and restores it")
    check('"R3HD_ULTRAWIDE": "Ultrawide"' in linux and '"Ultrawide": "ultrawide"' in linux, "r3hd_play.py maps it")
    check('{"ultrawide", "R3HD_ULTRAWIDE", When::kNow}' in text(TOOLS / "m2_host/r3hd_live_apply.h"), "it changes while the game runs")
    patch, trace = text(TOOLS / "g6p210_aspect_patch.py"), text(TOOLS / "m2_host/m2_trace.cpp")
    check(patch.count("s.WideChoice()") == 1 and patch.count("PackWide(bink || prev || page ? 1.0f : s.last_wide") == 1
          and patch.count("R3HDAspectFrameShape() << g6p210::kShapeShift") == 1 and patch.count("R3HDAspectStampFrame(&writable") == 1,
          "one decision, and the screen shows a frame in the shape it was drawn with")
    check(patch.count("w, h, bink || page, ") == 1 and "s.page_drawn.exchange(false" in patch and trace.count("R3HDAspectPage();") == 2
          and "REX_HOOK_RAW(sub_821C9DD0) {\n  R3HDAspectPage();\n  __imp__sub_821C9DD0(ctx, base);" in trace,
          "a painted page and the loading screen give a 16:9 picture until a frame without one")
    check(trace.count("g_view_width.Build(R3HDAspectWide())") == 1 and "g_view_width.NeedsSetUp(wide)" in trace, "a change sets the views up again")
    check("  if (scene_limits) {" in trace and trace.count("R3HDAspectSceneLimit(r3hd_ultrawide::SceneLimit(reinterpret_cast<const char*>(base + r3hd_native120::kLevelNameAddr)));") == 1
          and trace.index("R3HDAspectSceneLimit(r3hd") < trace.index("g_view_width.NeedsSetUp(wide)")
          and patch.count("s.scene_limit.load(") == 1 and 'std::getenv("R3HD_ULTRAWIDE_SCENES")' in trace,
          "the limit of a scene is known before the frame asks for its shape, and can be switched off")
    levels = ROOT / "private/extracted/5841123F/GAMEDATAbin"
    named = re.findall(r'^    \{"(\w+)", k\d+x9\},', text(TOOLS / "m2_host/r3hd_ultrawide.h"), re.M)
    check(len(named) == 3, "the scenes with a limit", named)
    if levels.is_dir():
        check(all((levels / name / f"{name}.lvl").is_file() for name in named), "each of them is a level of the game", named)
    else:
        skipped.append("game files")
    check("'r3hd_ultrawide.h'" in text(TOOLS / "m2_prepare.py"), "m2_prepare.py stages the header")
    check("g6p232_ultrawide_regression.py" in text(TOOLS / "build_milestone8.bat"), "this regression runs in the production build")
    json.loads((ROOT / "config/settings/ui_strings.json").read_bytes())


def main() -> int:
    host_test()
    title_checks()
    launcher_checks()
    wiring_checks()
    for name in skipped:
        print(f"SKIPPED without: {name}")
    print(f"G6P232_ULTRAWIDE_REGRESSION {'PASS' if not failures else 'FAIL'} passed={checks - failures}/{checks}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
