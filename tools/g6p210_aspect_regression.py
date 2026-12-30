#!/usr/bin/env python3
"""G6-P210 (D-437): offline regression for native 16:10 aspect ratio support.

Verifies:
1. Header & SDK patch presence and anchors (xboxkrnl_video.cpp, ui/presenter.cpp,
   d3d12/command_processor.cpp, vulkan/command_processor.cpp).
2. Midasm hook registration at 0x821C0EFC (Aspect1610ProjectionY) in r3hd_compat.toml
   and implementation in tools/m2_host/m2_trace.cpp.
3. Exact 16:10 / 16:9 / Bink / ultrawide-guard math mirrored from tools/g6p210_aspect.h:
   - 1280x720, 1920x1080, 2560x1440, 3840x2160 -> inactive, y_scale = 1.0, DAR unchanged.
   - 1280x800, 1440x900, 1680x1050, 1920x1200, 2560x1600 -> active, y_scale = 0.9 exactly,
     DAR = W:H, 1:1 square pixels for 3D projection and 2D UI (VS 9814110B04794E2C / PS BD552EAB9088ECFD).
   - Bink active -> 16:9 letterboxed (y_scale = 1.0, DAR unchanged).
   - R3HD_ASPECT_RATIO=16:9 -> inactive even on 1280x800.
   - R3HD_ASPECT_RATIO=16:10 -> forced active (y_scale = 0.9, DAR = 16:10).
   - Non-16:10 ratios (4:3 1024x768, 3:2 1440x960, 21:9 2560x1080) -> inactive in auto mode.
4. Registry & launcher 16:10 window size options (1280x800, 1920x1200, 2560x1600).
5. The top and bottom culling planes follow the 16:10 projection (tools/m2_host/r3hd_aspect_cull.h).
"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "external" / "rexglue-sdk"
checks = []


def check(name: str, cond: bool, detail: str = ""):
    checks.append((name, bool(cond)))
    status = "ok  " if cond else "FAIL"
    print(f"{status} {name}" + (f"  ({detail})" if detail and not cond else ""))


# Pure Python mirror of g6p210_aspect.h math
GUEST_ASPECT = 16.0 / 9.0
MIN_1610 = 1.55
MAX_1610 = 1.65


def is_1610_surface(w: int, h: int) -> bool:
    if w <= 0 or h <= 0:
        return False
    a = w / h
    return MIN_1610 <= a <= MAX_1610


def compute_y_scale(mode: str, w: int, h: int, bink: bool) -> float:
    if bink or mode == "16:9":
        return 1.0
    if mode == "16:10":
        if not is_1610_surface(w, h):
            return 0.9
    elif not is_1610_surface(w, h):
        return 1.0
    if w * 10 == h * 16:
        return 0.9
    return max(0.87, min(0.93, (w / h) / GUEST_ASPECT))


def widen_plane(y: float, z: float, y_scale: float):
    """Mirror of r3hd_aspect_cull::WidenPlane."""
    wide_z = z / y_scale
    n = math.hypot(y, wide_z)
    return (y / n, wide_z / n) if n > 1e-6 else (y, z)


def main() -> int:
    hdr = ROOT / "tools" / "g6p210_aspect.h"
    patch = ROOT / "tools" / "g6p210_aspect_patch.py"
    compat = ROOT / "config" / "rexglue" / "r3hd_compat.toml"
    trace = ROOT / "tools" / "m2_host" / "m2_trace.cpp"
    reg = ROOT / "config" / "settings" / "registry.json"
    play_ps1 = ROOT / "tools" / "play.ps1"

    check("header exists", hdr.is_file())
    check("patch script exists", patch.is_file())
    hdr_txt = hdr.read_text(encoding="utf-8") if hdr.is_file() else ""
    check("header defines 0x82B3C338 Bink handle addr", "0x82B3C338" in hdr_txt)
    check("header defines 2D UI VS/PS hashes",
          "0x9814110B04794E2C" in hdr_txt and "0xBD552EAB9088ECFD" in hdr_txt)

    compat_txt = compat.read_text(encoding="utf-8")
    check("compat hook Aspect1610ProjectionY at 0x821C0EFC",
          "0x821C0EFC" in compat_txt and 'name = "Aspect1610ProjectionY"' in compat_txt)
    trace_txt = trace.read_text(encoding="utf-8")
    check("m2_trace implements Aspect1610ProjectionY",
          "void Aspect1610ProjectionY(PPCRegister& f7)" in trace_txt and
          "R3HDAspectProjectionYScale()" in trace_txt)

    # SDK applied patch verification (when external/rexglue-sdk is present)
    if SDK.is_dir():
        installed = SDK / "include" / "rex" / "g6p210_aspect.h"
        check("SDK header installed", installed.is_file())
        vid = (SDK / "src" / "kernel" / "xboxkrnl" / "xboxkrnl_video.cpp").read_text(encoding="utf-8", errors="replace")
        pres = (SDK / "src" / "ui" / "presenter.cpp").read_text(encoding="utf-8", errors="replace")
        d3d = (SDK / "src" / "graphics" / "d3d12" / "command_processor.cpp").read_text(encoding="utf-8", errors="replace")
        vk = (SDK / "src" / "graphics" / "vulkan" / "command_processor.cpp").read_text(encoding="utf-8", errors="replace")
        check("xboxkrnl_video defines extern C ABI & VdSwap hook",
              "R3HDAspectUpdateSurface" in vid and "R3HDAspectOnSwap" in vid)
        check("ui/presenter wired for surface & display aspect ratio",
              "R3HDAspectUpdateSurface(surface_width, surface_height)" in pres and
              "R3HDAspectApplyDisplayRatio" in pres)
        check("d3d12 command_processor wired for 2D UI aspect counter-scale",
              "R3HDAspectUiYScale(" in d3d)
        check("vulkan command_processor wired for 2D UI aspect counter-scale",
              "R3HDAspectUiYScale(" in vk)

    # Geometry & aspect math verification
    for w, h in [(1280, 720), (1600, 900), (1920, 1080), (2560, 1440), (3840, 2160)]:
        s = compute_y_scale("auto", w, h, False)
        check(f"16:9 {w}x{h} auto inactive (y_scale=1.0)", s == 1.0, f"got {s}")

    for w, h in [(1280, 800), (1440, 900), (1680, 1050), (1920, 1200), (2560, 1600)]:
        s = compute_y_scale("auto", w, h, False)
        # Verify exact 1:1 square pixels: px_x / px_y == 1.0
        # At 16:9, yScale / xScale = 16/9. With yScale' = s * yScale on W x H:
        # px_x = (W/2) * xScale; px_y = (H/2) * (s * (16/9) * xScale)
        pixel_aspect = (w / h) / (s * GUEST_ASPECT)
        check(f"16:10 {w}x{h} auto active (y_scale=0.9, square px=1.0)",
              math.isclose(s, 0.9, abs_tol=1e-7) and math.isclose(pixel_aspect, 1.0, abs_tol=1e-7),
              f"s={s} pa={pixel_aspect}")
        # Verify Bink playback reverts to 16:9 letterboxed
        sb = compute_y_scale("auto", w, h, True)
        check(f"16:10 {w}x{h} Bink reverts to 16:9 (y_scale=1.0)", sb == 1.0, f"got {sb}")

    check("mode=16:9 disables 16:10 on 1280x800", compute_y_scale("16:9", 1280, 800, False) == 1.0)
    check("mode=16:10 forces 0.9 on 1280x720", math.isclose(compute_y_scale("16:10", 1280, 720, False), 0.9))
    for w, h in [(1024, 768), (1440, 960), (2560, 1080), (3440, 1440)]:
        check(f"non-16:10 {w}x{h} stays inactive in auto", compute_y_scale("auto", w, h, False) == 1.0)

    # Culling planes: a point on the edge of the 16:10 picture lies on the widened plane and was outside the 16:9 one
    prep_txt = (ROOT / "tools" / "m2_prepare.py").read_text(encoding="utf-8")
    check("culling plane header exists and is staged by m2_prepare",
          (ROOT / "tools" / "m2_host" / "r3hd_aspect_cull.h").is_file() and "'r3hd_aspect_cull.h'" in prep_txt)
    check("m2_trace hooks sub_821C0DC0 and widens the planes",
          "REX_HOOK_RAW(sub_821C0DC0)" in trace_txt and "r3hd_aspect_cull::WidenCameraPlanes(" in trace_txt)
    refresh = trace_txt.split("REX_HOOK_RAW(sub_8211DAA8)", 1)[-1].split("\n}", 1)[0]
    check("a changed picture shape sets the views up again once, before the title's camera update (E-740)",
          "REX_HOOK_RAW(sub_8211DAA8)" in trace_txt and "R3HDAspectProjectionYScale()" in refresh
          and 0 < refresh.find("taller = g_view_shape.NeedsSetUp(scale)") < refresh.find("sub_82110468(ctx, base)")
          < refresh.find("ctx = saved") < refresh.find("__imp__sub_8211DAA8(ctx, base)"))
    for half_deg in (20.0, 29.0, 40.0):
        t = math.tan(math.radians(half_deg))  # y / z of the frustum edge at 16:9
        for side in (1.0, -1.0):
            y, z = -side * math.cos(math.atan(t)), math.sin(math.atan(t))  # inward unit normal
            wy, wz = widen_plane(y, z, 0.9)
            edge = (side * t / 0.9, 1.0)  # the edge of the 16:10 picture at depth 1
            check(f"culling plane {half_deg:.0f} deg side {side:+.0f} reaches the 16:10 edge",
                  abs(wy * edge[0] + wz * edge[1]) < 1e-6 and y * edge[0] + z * edge[1] < -0.01
                  and math.isclose(math.hypot(wy, wz), 1.0, abs_tol=1e-6))
    check("culling plane unchanged at 16:9", widen_plane(0.8, 0.6, 1.0) == (0.8, 0.6))

    # The C++ the hook runs (the lines above only mirror its arithmetic)
    cxx = shutil.which("clang++") or shutil.which("clang++", path=r"C:\Program Files\LLVM\bin") or shutil.which("g++")
    if cxx:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "aspect_cull_test.exe"
            built = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS",
                                    f"-I{ROOT / 'tools'}", str(ROOT / "tools/r3hd_aspect_cull_test.cpp"), "-o", str(exe)],
                                   capture_output=True, text=True, errors="replace")
            check("culling plane C++ test compiles without warnings", built.returncode == 0, built.stderr[-1500:])
            if built.returncode == 0:
                ran = subprocess.run([str(exe)], capture_output=True, text=True)
                check("culling plane C++ test passes", ran.returncode == 0, ran.stdout[-1500:])
    else:
        print("SKIPPED: culling plane C++ test (no C++ compiler)")

    # Registry and launcher window size checks
    reg_data = json.loads(reg.read_text(encoding="utf-8"))
    ws_vals = reg_data["settings"]["window_size"]["values"]
    for sz in ("1280x800", "1920x1200", "2560x1600"):
        check(f"registry window_size includes {sz}", sz in ws_vals)
    ps1_txt = play_ps1.read_text(encoding="utf-8")
    for sz in ("1280x800", "1920x1200", "2560x1600"):
        check(f"play.ps1 WindowSize includes {sz}", f"'{sz}'" in ps1_txt)

    failed = [n for n, ok in checks if not ok]
    print(f"G6P210_ASPECT_REGRESSION {'PASS' if not failed else 'FAIL'} passed={len(checks)-len(failed)}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
