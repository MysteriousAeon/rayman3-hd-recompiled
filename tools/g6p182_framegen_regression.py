"""Deterministic offline & Settings regression for G6-P182/G6-P183 experimental 120 Hz frame synthesis."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_settings as settings  # noqa: E402
import r3hd_ui_locale as locale  # noqa: E402

checks = 0
failures = 0


def check(cond, name):
    global checks, failures
    checks += 1
    if not cond:
        failures += 1
        print(f"FAIL: {name}")


def main():
    hdr = ROOT / "tools/g6p182_framegen.h"
    patch = ROOT / "tools/g6p182_framegen_patch.py"
    check(hdr.is_file(), "g6p182_framegen.h exists")
    check(patch.is_file(), "g6p182_framegen_patch.py exists")

    hdr_text = hdr.read_text(encoding="utf-8")
    check('r3hd_live::Env("R3HD_EXP_FRAMEGEN")' in hdr_text and 'return fg.text() == "1" &&' in hdr_text,
          "strictly env-gated opt-in (the launch value, or the live one: G6-P221)")
    check("R3HD_EXP_FRAMEGEN_MODE" in hdr_text, "mode override supported")
    check("kMaxSynthGpuBudgetUs" in hdr_text, "GPU budget guard present")
    check("StopPacer()" in hdr_text and "pacer_thread_.join()" in hdr_text, "clean pacer thread teardown")
    check("LoadLibraryW(L\"d3dcompiler_47.dll\")" not in hdr_text, "zero runtime d3dcompiler_47.dll dependency")
    check("D3DCompile(" not in hdr_text, "zero runtime D3DCompile on presentation path")
    check("g6p184_framegen_shaders.h" in hdr_text, "uses precompiled DXBC shaders")
    check("PrewarmPipelines(" in hdr_text, "prewarms PSOs during swapchain connect")
    check("D3D12SerializeRootSignature" in hdr_text, "dynamic D3D12SerializeRootSignature")
    check("BindSources(" not in hdr_text, "zero per-frame CPU descriptor mutation (static orientations)")
    check("NotifyPresentResult(" in hdr_text, "present-result occlusion/V-Sync/device-loss guard wired")
    check("CREATE_WAITABLE_TIMER_HIGH_RESOLUTION" in hdr_text, "high-resolution waitable timer pacer")

    # Verify Phase E Experimental Settings contract (default Off, clearly labeled Experimental,
    # distinguishes 120 Hz presentation from 60 Hz simulation, preserves Vanilla/HD+/Custom)
    reg = settings.load_registry()
    check("frame_gen" in reg["settings"], "frame_gen in settings registry")
    fg = reg["settings"].get("frame_gen", {})
    check(fg.get("group") == "display" and fg.get("scope") == "preference", "frame_gen is Display preference")
    check(fg.get("values") == ["off", "on"], "frame_gen values are off/on")
    check(fg.get("vanilla") == "off" and fg.get("hdplus") == "off", "frame_gen default off in Vanilla and HD+")
    check("install_default" not in fg, "frame_gen never auto-enabled on fresh install")
    check("Experimental" in fg.get("label", ""), "frame_gen clearly labeled Experimental")
    check("60 Hz" in fg.get("help", "") and "120 Hz" in fg.get("help", ""), "help distinguishes 60 Hz sim vs 120 Hz presentation")
    check("latency" in fg.get("help", "").lower() and "artifact" in fg.get("help", "").lower(), "help explains latency and artifacts")
    for preset in ("vanilla", "hdplus", "custom"):
        check(settings.resolve(reg, preset=preset)["values"]["frame_gen"] == "off", f"{preset} resolves frame_gen=off")

    # Verify EN + TR catalog entries
    cat = locale.load()
    for text in (fg.get("label", ""), fg.get("help", "")):
        check(text in cat and set(cat[text]) == {"en", "tr"} and bool(cat[text]["tr"].strip()), f"bilingual catalog entry for {text[:30]}")

    # Verify play.ps1 stable runtime configuration path (default off, sets/clears R3HD_EXP_FRAMEGEN)
    play_text = (ROOT / "tools/play.ps1").read_text(encoding="utf-8")
    check("[ValidateSet('off', 'on')][string]$FrameGen = 'off'" in play_text, "play.ps1 -FrameGen default off")
    check("FrameGen = 'frame_gen'" in play_text, "play.ps1 resolves frame_gen from settings.json")
    check("$env:R3HD_EXP_FRAMEGEN = $(if ($FrameGen -eq 'on') { '1' } else { $null })" in play_text, "play.ps1 sets/clears R3HD_EXP_FRAMEGEN")
    check("'R3HD_EXP_FRAMEGEN_CAPTURE_DIR'" in play_text and "'R3HD_EXP_FRAMEGEN_MODE'" in play_text and "'R3HD_FG_SPIN_US'" in play_text,
          "play.ps1 scrubs dev-only framegen env vars in production play")

    # Verify public_export.json excludes the research harness (D-389; dev repo only)
    pub_path = ROOT / "config/release/public_export.json"
    if pub_path.is_file():
        pub = json.loads(pub_path.read_text(encoding="utf-8"))
        excluded_paths = [p for r in pub["rules"] if r["action"] == "exclude" for p in r["paths"]]
        check("tools/experiments/g6p182_synthesis/*" in excluded_paths, "public_export excludes g6p182_synthesis")

    # Verify SDK replay wiring in build_milestone8.bat
    m8 = (ROOT / "tools/build_milestone8.bat").read_text(encoding="utf-8")
    check("python tools\\g6p182_framegen_patch.py" in m8, "build_milestone8.bat replays g6p182_framegen_patch.py")
    check(m8.index("g6p89_scale32_patch.py") < m8.index("g6p182_framegen_patch.py"),
          "g6p182_framegen_patch.py runs after g6p89_scale32_patch.py")

    # Verify SDK patched files carry anchors
    sdk_pres = ROOT / "external/rexglue-sdk/src/ui/d3d12/d3d12_presenter.cpp"
    if sdk_pres.is_file():
        sp = sdk_pres.read_text(encoding="utf-8")
        check("r3hd_fg::Enabled()" in sp, "d3d12_presenter.cpp patched")
        check("RequestFollowupPaintFromBackend()" in sp, "thread-safe followup paint wired")
        check("NotifyPresentResult(" in sp, "NotifyPresentResult wired in d3d12_presenter.cpp")

    # Verify synthesis probe (dev repo only), unit test, and precompiled shader build sources exist
    if pub_path.is_file():
        check((ROOT / "tools/experiments/g6p182_synthesis/synthesis_probe.cpp").is_file(), "synthesis_probe.cpp exists")
        check((ROOT / "tools/experiments/g6p182_synthesis/synthesis_shaders.h").is_file(), "synthesis_shaders.h exists")
    # G6-P196 continuation: hybrid cadence-loss diagnostics stay bounded, hybrid-only and reported.
    patch_src = (ROOT / "tools/g6p182_framegen_patch.py").read_text(encoding="utf-8")
    scene_hdr = (ROOT / "tools/g6p195_scene_history.h").read_text(encoding="utf-8")
    check("kMaxCadenceEvents = 48" in hdr_text and "cadence_events_logged_ >= kMaxCadenceEvents" in hdr_text,
          "cadence-loss event lines capped per process")
    check('LogCadenceEvent("supersede"' in hdr_text and 'consecutive ? "interval" : "gap"' in hdr_text
          and "if (hybrid && was_locked && !cadence_ok)" in hdr_text, "supersede and lock-loss events logged for hybrid only")
    check('extern "C" void R3HDFGLogCadenceEvent(' in scene_hdr and "R3HD_FG cadence_event kind={}" in patch_src,
          "cadence_event logger declared and installed")
    check("orig_late_p99_us={}" in patch_src and "present_call_max_us={}" in patch_src and "mid_orig_p99_us={}" in patch_src,
          "stats line reports original lateness, Present call and midpoint->original tails")
    check((ROOT / "tools/g6p183_framegen_test.cpp").is_file(), "g6p183_framegen_test.cpp exists")
    # G6-P296 (D-526): the unit test runs, too, and a card without room does not end Frame Generation for the whole run.
    cxx = shutil.which("clang++") or next((str(p) for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None)
    if cxx and sys.platform == "win32":
        with tempfile.TemporaryDirectory(prefix="g6p183_") as folder:
            exe = Path(folder) / "framegen_test.exe"
            built = subprocess.run([cxx, "-std=c++20", "-O1", "-w", "-D_CRT_SECURE_NO_WARNINGS", f"-I{ROOT / 'tools'}",
                                    str(ROOT / "tools/g6p183_framegen_test.cpp"), "-o", str(exe), "-ld3d12", "-ldxgi", "-ldxguid"],
                                   capture_output=True, text=True, errors="replace")
            check(built.returncode == 0, "g6p183_framegen_test.cpp compiles" + built.stderr[-800:])
            if built.returncode == 0:
                ran = subprocess.run([str(exe)], capture_output=True, text=True, errors="replace")
                check(ran.returncode == 0 and "G6P183_FRAMEGEN_UNIT_TEST PASS" in ran.stdout, "g6p183_framegen_test passes" + ran.stdout[-400:])
    for name in ("g6p182_framegen.h", "g6p209_framegen_vulkan.h"):
        text = (ROOT / "tools" / name).read_text(encoding="utf-8")
        check(text.count("room_.Try(gw, gh, now)") == 1 and text.count("room_.Failed(gw, gh, now)") == 1 and text.count("room_.Made();") == 2,
              f"{name}: tries again after the card had no room")
    check((ROOT / "tools/g6p184_framegen_shaders_src.py").is_file(), "g6p184_framegen_shaders_src.py exists")
    check((ROOT / "tools/g6p184_shader_build.py").is_file(), "g6p184_shader_build.py exists")
    check((ROOT / "tools/g6p184_shader_manifest.py").is_file(), "g6p184_shader_manifest.py exists")

    status = "PASS" if failures == 0 else "FAIL"
    print(f"G6P182_FRAMEGEN_REGRESSION {status} checks={checks} failures={failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
