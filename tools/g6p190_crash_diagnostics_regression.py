#!/usr/bin/env python3
"""G6-P190: Production crash diagnostics and support-report regression (synthetic offline tests).

Tests:
1. play.ps1 -Summarize extraction of GPU adapter, DXGI driver version, swapchain size, startup/shutdown stage,
   Frame Generation runtime summary, and bounded [error]/[critical] lines (including D3D12 device removal / DRED
   surviving past the 15-line last_lines tail).
2. r3hd_installer.py support_report() formatting, stack-frame module basename stripping, 0x40000015 exit code naming,
   privacy redaction (username, computer name, install path, /home/<user>, no minidump, no raw runtime.log), and
   compact report size.
3. Source-level checks for early crash handler wiring, M2Fault recursion guard + snprintf clamp, and DXGI driver patch.

Prints G6P190_CRASH_DIAGNOSTICS_OK on success.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
PLAY = TOOLS / "play.ps1"
sys.path.insert(0, str(TOOLS))
import r3hd_installer as eng  # noqa: E402

failures = []
checks = 0


def check(name, cond, detail=""):
    global checks
    checks += 1
    print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def summarize(session_dir: Path) -> dict:
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PLAY), "-Summarize", str(session_dir)],
        capture_output=True, text=True, timeout=30,
    )
    if r.returncode != 0:
        raise RuntimeError(f"play.ps1 -Summarize failed ({r.returncode}): {r.stderr}")
    return json.loads(r.stdout)


def main():
    saved_env = dict(os.environ)
    try:
        with tempfile.TemporaryDirectory(prefix="g6p190_") as tmp:
            tmp = Path(tmp)

            # 1. Normal 60 Hz session with DXGI adapter + driver + swapchain + orderly exit
            s_ok = tmp / "s_ok"
            s_ok.mkdir()
            (s_ok / "runtime.log").write_text("\n".join([
                "[2026-12-07 10:00:00.001] [info] [core] [t1] M2 host_start",
                "[2026-12-07 10:00:00.049] [info] [gpu] [t1] R3HD_GPU adapter order=high_performance index=0 name=\"Synthetic RTX 9000\" vendor=0x10DE device=0x9999 dedicated_mb=8188 shared_mb=16000 software=0 d3d12_fl11=1",
                "[2026-12-07 10:00:00.049] [info] [gpu] [t1] R3HD_GPU select policy=high_performance windows_app_preference=none order=high_performance fallback=0 found=1",
                "[2026-12-07 10:00:00.050] [info] [gpu] [t1] DXGI adapter: Synthetic RTX 9000 (vendor 0x10DE, device 0x9999)",
                "[2026-12-07 10:00:00.051] [info] [gpu] [t1] DXGI driver: 32.0.15.6214",
                "[2026-12-07 10:00:00.100] [info] [core] [t1] M3 host_swapchain_create size=2560x1440 format=B8G8R8A8_UNORM(87) buffers=3",
                "[2026-12-07 10:00:00.150] [info] [gpu] [t2] M15 draw_scale x=2 y=2 as_requested=true",
                "[2026-12-07 10:00:00.200] [info] [core] [t1] M2 xex_loaded entry=820E13F8",
                "[2026-12-07 10:00:00.210] [info] [core] [t1] M2 runtime_initialized",
                "[2026-12-07 10:00:00.220] [info] [core] [t1] M2 launch_prepared",
                "[2026-12-07 10:00:00.300] [info] [core] [t1] M3 host_present count=1 hresult=00000000 swap_chain=2560x1440",
                "[2026-12-07 10:01:00.000] [info] [core] [t1] Title terminated; hard-exiting process.",
            ]) + "\n", encoding="utf-8")
            c_ok = summarize(s_ok)
            check("census ok: gpu_adapter extracted",
                  c_ok.get("gpu_adapter") == "Synthetic RTX 9000 (vendor 0x10DE, device 0x9999)", str(c_ok))
            check("census ok: gpu_driver extracted", c_ok.get("gpu_driver") == "32.0.15.6214", str(c_ok))
            check("census ok: G6-P199 gpu_selection extracted", c_ok.get("gpu_selection") == "policy=high_performance windows_app_preference=none order=high_performance fallback=0 found=1", str(c_ok))
            check("census ok: swapchain extracted", c_ok.get("swapchain") == "2560x1440", str(c_ok))
            check("census ok: last_stage orderly_exit", c_ok.get("last_stage") == "orderly_exit", str(c_ok))
            check("census ok: no error_lines on clean run", "error_lines" not in c_ok)
            check("census ok: no frame_gen_runtime on 60 Hz run", "frame_gen_runtime" not in c_ok)

            # 2. D3D12 device removal + DRED followed by 25 teardown lines (must survive past last_lines[-15:])
            s_gpu = tmp / "s_gpu"
            s_gpu.mkdir()
            gpu_lines = [
                "[2026-12-07 10:05:00.001] [info] [core] [t1] M2 host_start",
                "[2026-12-07 10:05:00.050] [info] [gpu] [t1] DXGI adapter: Synthetic GPU (vendor 0x1002, device 0x1234)",
                "[2026-12-07 10:05:00.051] [info] [gpu] [t1] DXGI driver: 31.0.24002.92",
                "[2026-12-07 10:05:00.100] [info] [core] [t1] M3 host_swapchain_create size=1920x1080 format=B8G8R8A8_UNORM(87) buffers=3",
                "[2026-12-07 10:05:00.200] [info] [core] [t1] M2 xex_loaded entry=820E13F8",
                "[2026-12-07 10:05:00.210] [info] [core] [t1] M2 runtime_initialized",
                "[2026-12-07 10:05:00.220] [info] [core] [t1] M2 launch_prepared",
                "[2026-12-07 10:05:00.300] [info] [core] [t1] M3 host_present count=1 hresult=00000000 swap_chain=1920x1080",
                "[2026-12-07 10:05:05.000] [error] [gpu] [t2] D3D12 device removed: HRESULT 0x887A0006 - DXGI_ERROR_DEVICE_HUNG",
                "[2026-12-07 10:05:05.001] [error] [gpu] [t2] DRED breadcrumb: completed 42 of 45 ops",
                "[2026-12-07 10:05:05.002] [error] [gpu] [t2] DRED page fault at VA 0x0000000123456000",
            ] + [f"[2026-12-07 10:05:05.{100+i:03d}] [info] [core] [t1] teardown noise line {i}" for i in range(25)]
            (s_gpu / "runtime.log").write_text("\n".join(gpu_lines) + "\n", encoding="utf-8")
            c_gpu = summarize(s_gpu)
            check("census gpu: last_stage presenting", c_gpu.get("last_stage") == "presenting", str(c_gpu))
            check("census gpu: 3 errors counted", c_gpu.get("error") == 3)
            errs = c_gpu.get("error_lines") or []
            check("census gpu: D3D12 device removed preserved in error_lines",
                  len(errs) == 3 and "DXGI_ERROR_DEVICE_HUNG" in errs[0] and "DRED page fault" in errs[2], str(errs))

            # 3. Experimental 120 Hz Frame Generation runtime stats + vsync_refresh_limited
            s_fg = tmp / "s_fg"
            s_fg.mkdir()
            (s_fg / "runtime.log").write_text("\n".join([
                "[2026-12-07 10:10:00.001] [info] [core] [t1] M2 host_start",
                "[2026-12-07 10:10:00.100] [info] [core] [t1] R3HD_FG active=1 mode=flow_hq swapchain=2560x1440 prewarm_us=5120",
                "[2026-12-07 10:10:05.000] [info] [core] [t1] R3HD_FG vsync_refresh_limited=1 call_us=16400 wait_us=15200",
                "[2026-12-07 10:10:10.000] [info] [core] [t1] R3HD_FG shutdown total_orig=300 total_mid=150 skip_budget=2 skip_cadence=10 superseded=1 vsync_lim=1 budget_lock=0",
            ]) + "\n", encoding="utf-8")
            c_fg = summarize(s_fg)
            fg = c_fg.get("frame_gen_runtime") or {}
            check("census fg: active + mode + swapchain",
                  fg.get("active") is True and fg.get("mode") == "flow_hq" and fg.get("swapchain") == "2560x1440", str(fg))
            check("census fg: shutdown totals + vsync_refresh_limited",
                  fg.get("orig") == 300 and fg.get("mid") == 150 and fg.get("skip_budget") == 2
                  and fg.get("vsync_lim") == 1 and fg.get("vsync_refresh_limited") is True and fg.get("shutdown") is True,
                  str(fg))

            # 4. Error line cap (> 8 errors keeps first 4 + last 4)
            s_many = tmp / "s_many"
            s_many.mkdir()
            (s_many / "runtime.log").write_text("\n".join(
                [f"[2026-12-07 10:15:00.{i:03d}] [error] [core] [t1] err_num_{i}" for i in range(15)]
            ) + "\n", encoding="utf-8")
            c_many = summarize(s_many)
            el = c_many.get("error_lines") or []
            check("census errors: capped at 8 (first 4 + last 4)",
                  len(el) == 8 and "err_num_0" in el[0] and "err_num_3" in el[3]
                  and "err_num_11" in el[4] and "err_num_14" in el[7], str(el))

            # 5. support_report() formatting, stack redaction, 0x40000015 exit name, privacy & compact size
            fake_user, fake_pc = "QaDiagUser", "QA-DIAG-PC99"
            os.environ.update(USERNAME=fake_user, COMPUTERNAME=fake_pc, USERPROFILE=rf"C:\Users\{fake_user}")
            home = tmp / f"Rayman {fake_user}"
            stamp = "20261207-102000"
            s_rep = home / "sessions" / stamp
            s_rep.mkdir(parents=True)
            (home / "installer.json").write_text(json.dumps({"schema": 1, "version": "1.5.0"}), encoding="utf-8")
            exe = home / "app" / "bin" / "r3hd.exe"
            (s_rep / "session.json").write_text(json.dumps({
                "session": stamp, "preset": "HD+", "display": "fullscreen", "frame_gen": "on",
                "render_scale": 2, "render_scale_option": "auto",
                "seconds": 4.2, "exit_code": 0x40000015, "exit_hex": "40000015",
                "clean_exit": False, "crash_report": True, "executable_sha256": "cd" * 32,
                "log": {
                    "lines": 80, "warning": 1, "error": 2, "critical": 1, "stub_imports": 0,
                    "draw_scale": {"x": 2, "y": 2, "as_requested": True},
                    "last_stage": "presenting",
                    "gpu_adapter": "Synthetic RTX 9000 (vendor 0x10DE, device 0x9999)",
                    "gpu_driver": "32.0.15.6214",
                    "gpu_selection": "policy=high_performance windows_app_preference=none order=high_performance fallback=0 found=1",
                    "swapchain": "2560x1440",
                    "frame_gen_runtime": {"active": True, "mode": "flow_hq", "orig": 120, "mid": 118,
                                          "skip_budget": 0, "vsync_lim": 0, "budget_lock": 0},
                    "error_lines": [
                        rf"[error] [gpu] D3D12 device removed on {fake_pc} at C:\Users\{fake_user}\AppData\x",
                        "[critical] [core] fatal graphics error",
                    ],
                    "last_lines": [f"[info] shutting down {home}\\cache"],
                },
            }), encoding="utf-8-sig")
            (s_rep / "r3hd_crash.txt").write_text("\n".join([
                "r3hd crash report",
                "time_utc=2026-12-07T10:20:04Z",
                "reason=terminate",
                "code=40000015 flags=00000001 thread=44",
                f"address=00007FF600001234 module={exe} offset=1234",
                "last_entered_function=sub_821E4F10 lr=821E4000 indirect=00000000 sp=70010000",
                "minidump=r3hd_crash.dmp written=1",
                f"stack 0 module={exe} offset=1234",
                rf"stack 1 module=C:\Users\{fake_user}\bin\rexruntime.dll offset=5678",
                r"stack 2 module=C:\Windows\System32\ntdll.dll offset=9ABC",
            ]) + "\n", encoding="utf-8")
            (s_rep / "r3hd_crash.dmp").write_bytes(b"MDMP-PRIVATE-DUMP")

            rep_path = eng.support_report(home, stamp)
            text = rep_path.read_text(encoding="utf-8")
            low = text.lower()
            check("report: 0x40000015 named", "(0x40000015) fatal application exit (abort / terminate)" in text)
            check("report: last_stage surfaced", "last_stage: presenting" in text)
            check("report: gpu_adapter surfaced", "gpu_adapter: Synthetic RTX 9000 (vendor 0x10DE, device 0x9999)" in text)
            check("report: gpu_driver surfaced", "gpu_driver: 32.0.15.6214" in text)
            check("report: G6-P199 gpu_selection surfaced", "gpu_selection: policy=high_performance windows_app_preference=none order=high_performance fallback=0 found=1" in text)
            check("report: swapchain surfaced", "swapchain: 2560x1440" in text)
            check("report: frame_gen_runtime surfaced",
                  "frame_gen_runtime: active=True mode=flow_hq orig=120 mid=118 skip_budget=0 vsync_lim=0 budget_lock=0" in text)
            check("report: [log errors] section present and redacted",
                  "[log errors]" in text and "D3D12 device removed on <NAME>" in text and "fatal graphics error" in text)
            check("report: stack frames reduced to module basenames",
                  "stack 0 module=r3hd.exe offset=1234" in text
                  and "stack 1 module=rexruntime.dll offset=5678" in text
                  and "stack 2 module=ntdll.dll offset=9ABC" in text)
            check("report: redaction (no user/pc/install path/minidump)",
                  fake_user.lower() not in low and fake_pc.lower() not in low
                  and str(home).lower() not in low and "MDMP-PRIVATE-DUMP" not in text)
            check("report: compact size (< 8 KB)", len(text.encode("utf-8")) < 8192, str(len(text.encode("utf-8"))))

        # 6. Source-level invariants
        m2_cpp = (TOOLS / "m2_host" / "m2_trace.cpp").read_text(encoding="utf-8")
        r3hd_h = (TOOLS / "m2_host" / "r3hd_app.h").read_text(encoding="utf-8")
        bm8 = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8")
        check("source: M2Fault has recursion guard", "in_m2_fault" in m2_cpp)
        check("source: M2Fault clamps snprintf length", "sizeof(line) - 1" in m2_cpp)
        check("source: R3hdApp::Create installs early crash handler", "M2InstallEarlyCrashHandler();" in r3hd_h)
        check("source: build_milestone8 wires g6p190_diag_runtime_patch.py", "g6p190_diag_runtime_patch.py" in bm8)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)

    if failures:
        print(f"G6P190_CRASH_DIAGNOSTICS_FAIL {len(failures)}/{checks}")
        sys.exit(1)
    print(f"G6P190_CRASH_DIAGNOSTICS_OK {checks}/{checks}")


if __name__ == "__main__":
    main()
