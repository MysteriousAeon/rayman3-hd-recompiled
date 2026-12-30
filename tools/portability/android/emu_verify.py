#!/usr/bin/env python3
"""Dedicated, isolated headless Android emulator verification runner (G6-P324).

Stable, prefix-matchable CLI for unattended Antigravity Auto-mode testing:
  python tools/portability/android/emu_verify.py selftest
  python tools/portability/android/emu_verify.py verify --apk <path> [--runs 3] [--port 5572] [--out <dir>]

Safety guarantees:
  - Always boots an isolated headless test emulator on an explicit console port (default 5572:
    emulator-5572) with -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot-save
    at BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW.
  - Explicitly passes `-s emulator-<port>` to EVERY adb command and fails closed if the target
    serial is not an `emulator-NNNN` serial. Physical phones attached over USB/Wi-Fi are never targeted.
  - Preserves existing AVD snapshots and refuses to overwrite non-empty evidence directories.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import time

DEFAULT_DATA_ROOT = pathlib.Path(r"D:\Projects\rayman3hd-recomp-data\android")
SERIAL_RE = re.compile(r"^emulator-\d{4}$")
CREATION_FLAGS = 0x08004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW


def validate_emulator_port(port: int) -> str:
    """Validate an Android emulator console port (even, 5554..5584) and return its exact ADB serial."""
    if not isinstance(port, int) or port < 5554 or port > 5584 or (port % 2) != 0:
        raise ValueError(f"Emulator port must be an even integer in 5554..5584, got {port!r}")
    serial = f"emulator-{port}"
    assert_emulator_serial(serial)
    return serial


def assert_emulator_serial(serial: str) -> None:
    """Fail closed unless `serial` is strictly an Android emulator serial (`emulator-NNNN`)."""
    if not SERIAL_RE.fullmatch(serial):
        raise ValueError(f"Refusing non-emulator ADB serial {serial!r}; physical devices are forbidden")


def build_adb_cmd(adb_path: pathlib.Path, serial: str, *args: str) -> list[str]:
    """Build an ADB command guaranteed to target only `serial` (`emulator-NNNN`)."""
    assert_emulator_serial(serial)
    return [str(adb_path), "-s", serial, *args]


def parse_run_log(text: str) -> dict[str, object]:
    """Extract key runtime verification signals from an Android `r3hd.log`."""
    return {
        "lines": len(text.splitlines()),
        "audio_2ch": "submitting 2 ch" in text,
        "music_splice_on": "R3HD music_splice=on" in text,
        "seamless_loops": "R3HD_SEAMLESS_LOOPS mode=seamless" in text,
        "gameplay_subtitles_all": "M44 gameplay_subtitles mode=all" in text,
        "plume_selected": "R3PLUME renderer=plume" in text,
        "plume_ready": "R3PLUME GPU:" in text or "R3PLUME shaders:" in text,
        "reached_menu": "SkyClearTest level=menumap" in text,
        "reached_gameplay": ("SkyClearTest level=intro_" in text or "SkyClearTest level=wood_" in text),
        "guest_fault": "Unhandled guest access violation" in text,
        "aaudio_disconnected": "AAUDIO_ERROR_DISCONNECTED" in text,
    }


def check_fresh_out_dir(out_dir: pathlib.Path) -> None:
    """Refuse to overwrite an existing non-empty evidence directory."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise RuntimeError(f"Refusing to overwrite non-empty output directory: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)


def run_verify(args: argparse.Namespace) -> int:
    serial = validate_emulator_port(args.port)
    apk = pathlib.Path(args.apk).resolve()
    if not apk.is_file():
        print(f"ERROR: APK not found: {apk}", file=sys.stderr)
        return 2

    data_root = pathlib.Path(args.data_root)
    tools = data_root / "tools"
    avd_home = data_root / "avd"
    emu_bin = tools / "emulator" / ("emulator.exe" if os.name == "nt" else "emulator")
    adb_bin = data_root / "apptools" / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
    if not emu_bin.is_file() or not adb_bin.is_file():
        print(f"ERROR: Missing emulator ({emu_bin}) or adb ({adb_bin})", file=sys.stderr)
        return 2

    out_dir = pathlib.Path(args.out).resolve()
    check_fresh_out_dir(out_dir)

    env = os.environ.copy()
    env["ANDROID_SDK_ROOT"] = str(tools)
    env["ANDROID_AVD_HOME"] = str(avd_home)
    env["ANDROID_USER_HOME"] = str(avd_home / "home")

    def adb(*adb_args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        cmd = build_adb_cmd(adb_bin, serial, *adb_args)
        return subprocess.run(
            cmd, env=env, capture_output=True, text=True, timeout=timeout, creationflags=CREATION_FLAGS
        )

    emu_cmd = [
        str(emu_bin),
        "-avd",
        args.avd,
        "-port",
        str(args.port),
        "-no-window",
        "-no-audio",
        "-no-boot-anim",
        "-gpu",
        "swiftshader_indirect",
        "-no-snapshot-save",
    ]
    emu_log = open(out_dir / "emulator.log", "w", encoding="utf-8")
    emu = subprocess.Popen(emu_cmd, env=env, stdout=emu_log, stderr=subprocess.STDOUT, creationflags=CREATION_FLAGS)
    summary: dict[str, object] = {"serial": serial, "apk": str(apk), "avd": args.avd, "runs": []}
    ok_all = True
    try:
        print(f"Booting isolated headless emulator {serial} (AVD={args.avd})...", flush=True)
        deadline = time.time() + args.boot_timeout
        booted = False
        while time.time() < deadline:
            if emu.poll() is not None:
                raise RuntimeError(f"Emulator exited early with code {emu.returncode}")
            r = adb("shell", "getprop", "sys.boot_completed")
            if r.returncode == 0 and r.stdout.strip() == "1":
                pm = adb("shell", "pm", "path", "android")
                if pm.returncode == 0 and "package:" in pm.stdout:
                    booted = True
                    break
            time.sleep(3)
        if not booted:
            raise RuntimeError(f"Emulator {serial} boot timed out after {args.boot_timeout}s")

        inst = adb("install", "-r", "-t", str(apk), timeout=240)
        if inst.returncode != 0:
            raise RuntimeError(f"APK install failed ({inst.returncode}): {inst.stdout} {inst.stderr}")
        adb("root")
        time.sleep(2)
        adb("wait-for-device", timeout=60)

        log_path = "/sdcard/Android/data/r3hd.port/files/r3hd.log"
        settings_path = "/sdcard/Android/data/r3hd.port/files/settings.txt"
        shader_dest = "/sdcard/Android/data/r3hd.port/files/native_renderer_shaders.bin"
        if getattr(args, "shader_pack", None):
            sp = pathlib.Path(args.shader_pack).resolve()
            if not sp.is_file():
                raise RuntimeError(f"Shader pack not found: {sp}")
            adb("shell", "mkdir", "-p", "/sdcard/Android/data/r3hd.port/files")
            pr = adb("push", str(sp), shader_dest, timeout=120)
            if pr.returncode != 0:
                raise RuntimeError(f"Failed to push shader pack: {pr.stdout} {pr.stderr}")
        if getattr(args, "renderer", None) == "plume":
            adb("shell", "mkdir", "-p", "/sdcard/Android/data/r3hd.port/files")
            cfg = f"R3HD_RENDERER=plume\nR3HD_NATIVE_SHADERS={shader_dest}\n"
            tmp_cfg = out_dir / "settings.txt"
            tmp_cfg.write_text(cfg, encoding="utf-8")
            adb("push", str(tmp_cfg), settings_path)
        elif getattr(args, "renderer", None) == "xenos":
            adb("shell", "rm", "-f", settings_path)

        for run_idx in range(1, args.runs + 1):
            adb("shell", "am", "force-stop", "r3hd.port")
            time.sleep(2)
            adb("shell", "rm", "-f", log_path)
            adb("logcat", "-c")
            st = adb("shell", "am", "start", "-n", "r3hd.port/.GameActivity")
            t0 = time.time()
            info: dict[str, object] = {}
            while time.time() - t0 < args.run_timeout:
                log_text = adb("shell", "cat", log_path).stdout
                info = parse_run_log(log_text)
                if info["guest_fault"] or (info["reached_menu"] and info["seamless_loops"]):
                    break
                pid = adb("shell", "pidof", "r3hd.port:game").stdout.strip()
                if time.time() - t0 > 15 and not pid:
                    break
                time.sleep(3)
            log_text = adb("shell", "cat", log_path).stdout
            (out_dir / f"run{run_idx}_r3hd.log").write_text(log_text, encoding="utf-8", errors="replace")
            info = parse_run_log(log_text)
            info["run"] = run_idx
            info["elapsed_s"] = round(time.time() - t0, 1)
            info["start_rc"] = st.returncode
            run_pass = bool(
                info["audio_2ch"]
                and info["music_splice_on"]
                and info["seamless_loops"]
                and info["reached_menu"]
                and not info["guest_fault"]
            )
            if not run_pass:
                lc = adb("logcat", "-d", "-v", "time").stdout
                (out_dir / f"run{run_idx}_logcat.txt").write_text(lc[-100000:], encoding="utf-8", errors="replace")
            info["pass"] = run_pass
            summary["runs"].append(info)
            print(f"Run {run_idx}/{args.runs}: pass={run_pass} {info}", flush=True)
            if not run_pass:
                ok_all = False
                break
        if getattr(args, "renderer", None):
            adb("shell", "rm", "-f", settings_path)
        adb("shell", "am", "force-stop", "r3hd.port")
    finally:
        try:
            adb("emu", "kill", timeout=15)
        except Exception:
            pass
        try:
            emu.wait(timeout=15)
        except Exception:
            emu.terminate()
        emu_log.close()
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"Emulator {serial} stopped cleanly. Summary: {out_dir / 'summary.json'}", flush=True)
    return 0 if ok_all else 1


def run_selftest() -> int:
    checks = 0
    failures = 0

    def check(cond: bool, msg: str) -> None:
        nonlocal checks, failures
        checks += 1
        if not cond:
            failures += 1
            print(f"FAIL: {msg}", file=sys.stderr)

    # 1. Port & serial validation (must accept only even 5554..5584 and emulator-NNNN)
    check(validate_emulator_port(5572) == "emulator-5572", "valid port 5572 -> emulator-5572")
    for bad_port in (5553, 5555, 5586, 0, -1):
        try:
            validate_emulator_port(bad_port)
            check(False, f"bad port {bad_port} should fail")
        except ValueError:
            check(True, f"bad port {bad_port} rejected")

    for bad_serial in ("R5CW301234X", "192.168.1.50:5555", "emulator-5554;rm", "", "emulator-55"):
        try:
            assert_emulator_serial(bad_serial)
            check(False, f"physical/bad serial {bad_serial!r} should fail")
        except ValueError:
            check(True, f"physical/bad serial {bad_serial!r} rejected")

    # 2. ADB command always includes -s emulator-NNNN first
    cmd = build_adb_cmd(pathlib.Path("adb.exe"), "emulator-5572", "shell", "getprop")
    check(cmd == ["adb.exe", "-s", "emulator-5572", "shell", "getprop"], "build_adb_cmd pins -s emulator-5572")

    # 3. Log parser detects both pass and fault signatures
    good_log = (
        "audio endpoint 'System': 2 ch, 48000 Hz; submitting 2 ch\n"
        "R3HD music_splice=on\n"
        "R3HD_SEAMLESS_LOOPS mode=seamless\n"
        "M44 gameplay_subtitles mode=all state=applied\n"
        "SkyClearTest level=menumap background=false\n"
    )
    parsed = parse_run_log(good_log)
    check(
        parsed["audio_2ch"]
        and parsed["seamless_loops"]
        and parsed["reached_menu"]
        and not parsed["guest_fault"],
        "good log parsed accurately",
    )
    bad_log = good_log + "Unhandled guest access violation: read of guest 0x0000006C\n"
    check(parse_run_log(bad_log)["guest_fault"] is True, "guest fault detected")

    print(f"ANDROID_EMU_VERIFY_SELFTEST {'PASS' if failures == 0 else 'FAIL'} {checks - failures}/{checks}")
    return 0 if failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Isolated headless Android emulator verification tool.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run offline unit tests for safety guards and log parsing.")
    v = sub.add_parser("verify", help="Run isolated headless FMV-to-menu verification on an emulator APK.")
    v.add_argument("--apk", required=True, help="Path to emulator-built APK (e.g. hwtest5_emu.apk).")
    v.add_argument("--out", required=True, help="Fresh output directory for run logs and summary.json.")
    v.add_argument("--runs", type=int, default=3, help="Number of consecutive FMV-to-menu transitions (default: 3).")
    v.add_argument("--port", type=int, default=5572, help="Dedicated even emulator console port 5554..5584 (default: 5572).")
    v.add_argument("--avd", default="study", help="AVD name (default: study).")
    v.add_argument("--data-root", default=str(DEFAULT_DATA_ROOT), help="Android tools/AVD root directory.")
    v.add_argument("--boot-timeout", type=int, default=180, help="Boot timeout in seconds.")
    v.add_argument("--run-timeout", type=int, default=150, help="Per-run timeout in seconds.")
    v.add_argument("--renderer", choices=("xenos", "plume"), default=None, help="Optional renderer override via settings.txt.")
    v.add_argument("--shader-pack", default=None, help="Optional native_renderer_shaders.bin to push before launch.")

    args = parser.parse_args()
    if args.cmd == "selftest":
        return run_selftest()
    return run_verify(args)


if __name__ == "__main__":
    sys.exit(main())
