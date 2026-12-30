#!/usr/bin/env python3
"""Auditable, narrowly scoped workflow runner extending G6-P324 (G6-P329).

Consolidates recurring native-renderer prototype builds, artifact/log inspection,
and offline regression checks behind stable, prefix-matchable entry points:

  python tools/portability/dev_workflow.py selftest
  python tools/portability/dev_workflow.py native-android-build [--relink-only]
  python tools/portability/dev_workflow.py native-android-pack [--variant emu|device] [--name <apk>]
  python tools/portability/dev_workflow.py native-switch-build
  python tools/portability/dev_workflow.py native-switch-link
  python tools/portability/dev_workflow.py native-switch-inspect [--check-nvk] [--addr 0x...]
  python tools/portability/dev_workflow.py native-shader-pack
  python tools/portability/dev_workflow.py native-pack-test --name native_test_N --apk <apk> --rev <rev>
  python tools/portability/dev_workflow.py verify-manifests --names native_test_1 ...
  python tools/portability/dev_workflow.py inspect-artifact --path <file>
  python tools/portability/dev_workflow.py inspect-log --path <file> [--mode general|adreno|plume]
  python tools/portability/dev_workflow.py regressions

Security boundaries (fail-closed):
  - No arbitrary shell strings, no privileged Docker flags, no host-network mounts.
  - Docker images strictly restricted to ALLOWLISTED_DOCKER_IMAGES; volume fixed to r3hd-port-work.
  - All read/write paths strictly restricted to REPO_ROOT or APPROVED_DATA_ROOT.
  - Frozen candidates (hardware_test_1..9*, SD_CARD_HARDWARE_TEST_*, v1.9.0-rc*, release/,
    private/raw/, external/, generated/) are strictly blocked from any write operation.
  - Caps Docker CPU usage to --cpus 4 and launches child processes at BELOW_NORMAL_PRIORITY_CLASS (D-372).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
APPROVED_DATA_ROOT = pathlib.Path(r"D:\Projects\rayman3hd-recomp-data")
NATIVE_PROTO_ROOT = APPROVED_DATA_ROOT / "native_proto"
ANDROID_DATA_ROOT = APPROVED_DATA_ROOT / "android"
ALLOWLISTED_DOCKER_IMAGES = frozenset({"r3hd-cross:24.04", "r3hd-switch:study", "r3hd-noble:24.04"})
ALLOWLISTED_DOCKER_VOLUME = "r3hd-port-work"
DXC_DOCKER_VOLUME = "r3hd-dxc-android"
ALLOWLISTED_PROTO_SCRIPTS = frozenset({
    "build_android_proto.sh",
    "build_android_dxc.sh",
    "link_android_proto.sh",
    "build_switch_proto.sh",
    "link_switch_proto.sh",
    "apply_plume_patch.sh",
})
SHADER_PACK_NAME = "native_renderer_shaders_v2.bin"  # beside the format 1 file of native_test_1..5
REPO_PROTO_SCRIPTS_DIR = REPO_ROOT / "tools" / "portability" / "native_proto"
CREATION_FLAGS = 0x00004000 if os.name == "nt" else 0  # BELOW_NORMAL_PRIORITY_CLASS

FROZEN_WRITE_RE = re.compile(
    r"(^|[\\/])(hardware_test_\d+(_(switch|android)(_r\d+)?)?|native_test_[12345]|SD_CARD_HARDWARE_TEST_\d+|"
    r"v200_rc[123456]|v1\.\d+\.\d+-rc\d*|release|raw|external|generated)([\\/]|$)",
    re.IGNORECASE,
)


def _is_within(path: pathlib.Path, root: pathlib.Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def assert_approved_read_path(path: pathlib.Path) -> pathlib.Path:
    """Allow reading only within REPO_ROOT or APPROVED_DATA_ROOT."""
    resolved = path.resolve()
    if not (_is_within(resolved, REPO_ROOT) or _is_within(resolved, APPROVED_DATA_ROOT)):
        raise ValueError(f"Refusing path outside approved roots: {resolved}")
    return resolved


def assert_approved_write_path(path: pathlib.Path) -> pathlib.Path:
    """Allow writing only inside REPO_ROOT/private/work or NATIVE_PROTO_ROOT, never frozen paths."""
    resolved = path.resolve()
    if FROZEN_WRITE_RE.search(str(resolved)):
        raise ValueError(f"Refusing write into protected/frozen path: {resolved}")
    allowed_write_roots = (REPO_ROOT / "private" / "work", NATIVE_PROTO_ROOT)
    if not any(_is_within(resolved, r) for r in allowed_write_roots):
        raise ValueError(f"Refusing write outside approved prototype/work roots: {resolved}")
    return resolved


def build_docker_cmd(image: str, script_rel_proto: str, mount_src_alias: bool = False) -> list[str]:
    """Construct a fixed, non-privileged Docker command running a version-controlled repo script."""
    if image not in ALLOWLISTED_DOCKER_IMAGES:
        raise ValueError(f"Refusing non-allowlisted Docker image: {image!r}")
    if script_rel_proto not in ALLOWLISTED_PROTO_SCRIPTS:
        raise ValueError(f"Refusing non-allowlisted prototype script: {script_rel_proto!r}")
    cmd = [
        "docker",
        "run",
        "--rm",
        "--cpus",
        "4",
        "-v",
        f"{REPO_ROOT.as_posix()}:/repo:ro",
    ]
    if mount_src_alias:
        cmd.extend(["-v", f"{REPO_ROOT.as_posix()}:/src:ro"])
    if image == "r3hd-switch:study":
        cmd.extend(["-v", f"{(APPROVED_DATA_ROOT / 'switch').as_posix()}:/sw:ro"])
    cmd.extend([
        "-v",
        f"{NATIVE_PROTO_ROOT.as_posix()}:/proto",
        "-v",
        f"{ALLOWLISTED_DOCKER_VOLUME}:/port",
        image,
        "bash",
        f"/repo/tools/portability/native_proto/{script_rel_proto}",
    ])
    return cmd


def _run(cmd: list[str]) -> int:
    print("RUN:", " ".join(cmd), flush=True)
    return subprocess.run(cmd, creationflags=CREATION_FLAGS).returncode


def cmd_native_android_build(args: argparse.Namespace) -> int:
    if not args.relink_only:
        rc = _run(build_docker_cmd("r3hd-cross:24.04", "build_android_proto.sh"))
        if rc != 0:
            return rc
    return _run(build_docker_cmd("r3hd-cross:24.04", "link_android_proto.sh"))


def cmd_android_dxc_build(_args: argparse.Namespace) -> int:
    """The shader compiler of the Android app (G6-P340), in a volume of its own; the renderer's build volume is only read (NDK)."""
    cmd = build_docker_cmd("r3hd-cross:24.04", "build_android_dxc.sh")
    at = cmd.index(f"{ALLOWLISTED_DOCKER_VOLUME}:/port")
    cmd[at:at + 1] = [f"{ALLOWLISTED_DOCKER_VOLUME}:/port:ro", "-v", f"{DXC_DOCKER_VOLUME}:/dxc"]
    return _run(cmd)


def resolve_apk_output(variant: str, name: str | None) -> tuple[pathlib.Path, pathlib.Path]:
    if variant not in ("emu", "device"):
        raise ValueError(f"Unsupported Android variant: {variant!r}")
    libs_dir = NATIVE_PROTO_ROOT / ("libs_android_emu" if variant == "emu" else "libs_android_device")
    apk_name = name or ("hwtest_native_emu.apk" if variant == "emu" else "r3hd-native-device.apk")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.apk", apk_name):
        raise ValueError(f"Refusing non-simple APK filename: {apk_name!r}")
    out_apk = assert_approved_write_path(NATIVE_PROTO_ROOT / apk_name)
    return libs_dir, out_apk


def cmd_native_android_pack(args: argparse.Namespace) -> int:
    libs_dir, out_apk = resolve_apk_output(args.variant, args.name)
    if out_apk.exists() and not args.overwrite:
        print(f"ERROR: Refusing to overwrite existing APK without --overwrite: {out_apk}", file=sys.stderr)
        return 2
    cmd = [
        sys.executable,
        str(REPO_ROOT / "tools" / "portability" / "android" / "build_app.py"),
        str(ANDROID_DATA_ROOT / "apptools"),
        str(REPO_ROOT / "external" / "rexglue-sdk" / "thirdparty" / "SDL3" / "android-project" / "app" / "src" / "main" / "java"),
        str(libs_dir),
        str(out_apk),
        "--dxc",
        str(NATIVE_PROTO_ROOT / "dxc_android" / "arm64-v8a"),
    ]
    return _run(cmd)


def cmd_native_switch_build(_args: argparse.Namespace) -> int:
    return _run(build_docker_cmd("r3hd-switch:study", "build_switch_proto.sh", mount_src_alias=True))


def cmd_native_switch_link(_args: argparse.Namespace) -> int:
    rc = _run(build_docker_cmd("r3hd-switch:study", "link_switch_proto.sh", mount_src_alias=True))
    if rc != 0:
        return rc
    nro = NATIVE_PROTO_ROOT / "switch_nro" / "r3hd_native_proto.nro"
    return inspect_artifact_file(nro)


def inspect_artifact_file(path: pathlib.Path) -> int:
    resolved = assert_approved_read_path(path)
    if not resolved.is_file():
        print(f"ERROR: Artifact not found: {resolved}", file=sys.stderr)
        return 2
    data = resolved.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    magic = data[0x10:0x14] if len(data) >= 0x14 and data[0x10:0x14] == b"NRO0" else data[:4]
    print(f"ARTIFACT {resolved.name} size={len(data)} magic={magic!r} sha256={sha256}")
    scan_data = data
    if resolved.suffix.lower() == ".apk":
        with zipfile.ZipFile(resolved) as zf:
            if "lib/arm64-v8a/libr3hd.so" in zf.namelist():
                scan_data = zf.read("lib/arm64-v8a/libr3hd.so")
                print(f"  embedded lib/arm64-v8a/libr3hd.so size={len(scan_data)}")
    if resolved.suffix.lower() in (".nro", ".so", ".apk"):
        for marker in (
            b"R3PLUME renderer=plume",
            b"R3PLUME renderer=xenos",
            b"VK_NN_vi_surface",
            b"VK_KHR_push_descriptor",
            b"native_renderer_shaders.bin",
            b"R3PLUME present_rect=",
            b"R3PLUME soft_tex",
            b"R3PLUME soft_depth=",
            b"R3PLUME hdplus_settings",
            b"R3PLUME tex_mode=",
            b"Vulkan global functions missing",
        ):
            print(f"  marker {marker.decode()}: {marker in scan_data}")
        m_rev = re.search(rb"build_rev=[A-Za-z0-9_.-]+", scan_data)
        print(f"  build_rev: {m_rev.group(0).decode() if m_rev else 'NONE'}")
    return 0


def validate_hex_addr(addr: str) -> str:
    if not re.fullmatch(r"0x[0-9a-fA-F]{1,12}", addr):
        raise ValueError(f"Refusing non-hex address: {addr!r}")
    return addr


def cmd_native_switch_inspect(args: argparse.Namespace) -> int:
    addrs = [validate_hex_addr(a) for a in (args.addr or [])]
    parts: list[str] = []
    if args.check_nvk or not addrs:
        parts.append(
            "echo '=== Switch NVK & detach audit ==='; "
            "/opt/devkitpro/devkitA64/bin/aarch64-none-elf-objdump -d -C --disassemble=vkGetInstanceProcAddr /port/switch/build/r3hd | head -n 16; "
            "echo -n 'switch_no_vulkan refs: '; grep -c 'switch_no_vulkan' /port/switch/build/r3hd.map || true; "
            "echo -n 'libvulkan.a refs: '; grep -c 'libvulkan.a' /port/switch/build/r3hd.map || true; "
            "echo -n 'libnvk.a refs: '; grep -c 'libnvk.a' /port/switch/build/r3hd.map || true; "
            "echo -n 'detach refs in libnative_renderer_switch.a: '; "
            "/opt/devkitpro/devkitA64/bin/aarch64-none-elf-nm -u /proto/build_switch_nr/libnative_renderer_switch.a | grep -ci detach || true"
        )
    if addrs:
        joined = " ".join(addrs)
        parts.append(
            f"echo '=== addr2line ==='; /opt/devkitpro/devkitA64/bin/aarch64-none-elf-addr2line -e /port/switch/build/r3hd -f -i -C {joined}"
        )
        first = int(addrs[0], 16)
        start = max(0, first - 0x40)
        stop = first + 0x40
        parts.append(
            f"echo '=== disasm around {addrs[0]} ==='; /opt/devkitpro/devkitA64/bin/aarch64-none-elf-objdump -d -C --start-address={hex(start)} --stop-address={hex(stop)} /port/switch/build/r3hd"
        )
    cmd = [
        "docker", "run", "--rm", "--cpus", "4",
        "-v", f"{ALLOWLISTED_DOCKER_VOLUME}:/port:ro",
        "-v", f"{NATIVE_PROTO_ROOT.as_posix()}:/proto:ro",
        "r3hd-switch:study", "bash", "-c", "; ".join(parts),
    ]
    return _run(cmd)


def verify_manifest_dir(name: str) -> tuple[int, int]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise ValueError(f"Refusing non-simple package directory name: {name!r}")
    pkg_dir = assert_approved_read_path(APPROVED_DATA_ROOT / name)
    manifest = pkg_dir / "SHA256SUMS.txt"
    if not manifest.is_file():
        raise FileNotFoundError(f"Missing SHA256SUMS.txt in {pkg_dir}")
    ok = total = 0
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        total += 1
        expected, rel = line.split("  ", 1)
        target = assert_approved_read_path(pkg_dir / rel)
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"SHA-256 mismatch for {name}/{rel}: expected {expected}, got {actual}")
        ok += 1
    return ok, total


def cmd_verify_manifests(args: argparse.Namespace) -> int:
    for name in args.names:
        ok, total = verify_manifest_dir(name)
        print(f"{name}: SHA256SUMS PASS {ok}/{total}")
    return 0


def resolve_test_package_dir(name: str) -> pathlib.Path:
    if not re.fullmatch(r"native_test_[0-9]+", name):
        raise ValueError(f"Refusing non-standard native test package name: {name!r}")
    dst = (APPROVED_DATA_ROOT / name).resolve()
    if FROZEN_WRITE_RE.search(str(dst)):
        raise ValueError(f"Refusing write into protected/frozen package: {dst}")
    if dst.exists():
        raise ValueError(f"Refusing to overwrite existing test package: {dst}")
    return dst


def cmd_native_shader_pack(_args: argparse.Namespace) -> int:
    """The maintainer's own shader pack for private test packages, by the same code as the players' setup."""
    sys.path.insert(0, str(REPO_ROOT / "tools" / "portability"))
    import graphics_file  # noqa: E402

    out = assert_approved_write_path(NATIVE_PROTO_ROOT / SHADER_PACK_NAME)
    release = graphics_file.intake.load_releases()[0]
    try:
        new = graphics_file.make(REPO_ROOT / "private" / "extracted" / "5841123F", release, out, dxc=NATIVE_PROTO_ROOT / "deps" / "dxc-bin")
    except graphics_file.Refused as e:
        print(f"ERROR: {e.code}: {e.detail}", file=sys.stderr)
        return 2
    print(f"NATIVE_SHADER_PACK OK {'written' if new else 'up to date'} {out} sha256={hashlib.sha256(out.read_bytes()).hexdigest()}")
    return 0


def cmd_native_pack_test(args: argparse.Namespace) -> int:
    dst = resolve_test_package_dir(args.name)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.apk", args.apk):
        raise ValueError(f"Refusing non-simple APK name: {args.apk!r}")
    apk_src = assert_approved_read_path(NATIVE_PROTO_ROOT / args.apk)
    nro_src = assert_approved_read_path(NATIVE_PROTO_ROOT / "switch_nro" / "r3hd_native_proto.nro")
    shader_src = assert_approved_read_path(NATIVE_PROTO_ROOT / SHADER_PACK_NAME)
    ref_pkg = assert_approved_read_path(APPROVED_DATA_ROOT / "native_test_4")
    for p in (apk_src, nro_src, shader_src):
        if not p.is_file():
            print(f"ERROR: Missing source artifact: {p}", file=sys.stderr)
            return 2
    sys.path.insert(0, str(REPO_ROOT / "tools" / "portability"))
    import graphics_file  # noqa: E402

    bad = graphics_file.state(shader_src)
    if bad:  # the programs of this source would refuse it and use Xenos
        print(f"ERROR: Shader pack {shader_src} is not usable ({bad}); run native-shader-pack first", file=sys.stderr)
        return 2

    (dst / "android").mkdir(parents=True)
    (dst / "switch" / "switch" / "r3hd" / "cache").mkdir(parents=True)
    shutil.copy2(apk_src, dst / "android" / args.apk)
    shutil.copy2(shader_src, dst / "android" / "native_renderer_shaders.bin")
    for cfg in ("settings_plume.txt", "settings_plume_rgba.txt", "settings_xenos.txt"):
        if (ref_pkg / "android" / cfg).is_file():
            shutil.copy2(ref_pkg / "android" / cfg, dst / "android" / cfg)
    shutil.copy2(nro_src, dst / "switch" / "switch" / "r3hd" / "r3hd.nro")
    shutil.copy2(shader_src, dst / "switch" / "switch" / "r3hd" / "cache" / "native_renderer_shaders.bin")
    # G6-P336: Generate canonical HD+ Switch settings.txt from tools/r3hd_profile_env.py
    # instead of copying an older minimal stub, so Switch native renderer has full HD+ parity.
    sys.path.insert(0, str(REPO_ROOT / "tools"))
    from r3hd_profile_env import profile_env  # noqa: E402

    switch_env = dict(profile_env("hdplus"))
    switch_env.update({
        "R3HD_RENDERER": "plume",
        "R3HD_NATIVE_SHADERS": "sdmc:/switch/r3hd/cache/native_renderer_shaders.bin",
        "R3HD_NATIVE_SCALE": "1",
        "R3HD_BUTTONS": "place",
        "R3HD_VIBRATION": "10",
        "R3HD_TEXTURE_FILTER": "aniso4",
        "R3HD_EDGE_SMOOTHING": "none",
    })
    switch_settings_lines = [
        "# Rayman 3 HD Recompiled — Native Vulkan Renderer (Switch Erista, canonical HD+ profile)",
        "# Generated from tools/r3hd_profile_env.py (HD+) + documented Switch accommodations.",
        "# Opt-out to Xenos: change R3HD_RENDERER=plume -> xenos (saves in user/ are preserved).",
        "# Optional docked-only resolution (default 720p): uncomment 900p or 1080p below.",
        "# R3HD_PLUME_DOCKED_RES=900p",
        "# R3HD_PLUME_DOCKED_RES=1080p",
        "# Optional built-in FPS + resolution overlay (disabled by default): uncomment below.",
        "# R3HD_PLUME_OSD=1",
        "# Optional edge smoothing (default none for handheld perf): set R3HD_EDGE_SMOOTHING=corrected",
    ] + [f"{k}={v}" for k, v in sorted(switch_env.items())]
    (dst / "switch" / "switch" / "r3hd" / "settings.txt").write_text(
        "\n".join(switch_settings_lines) + "\n", encoding="utf-8"
    )

    (dst / "android" / "READ ME FIRST (Galaxy S23).txt").write_text(
        f"Rayman 3 HD Recompiled — {args.name} (Galaxy S23)\nBuild revision: {args.rev}\n"
        f"Install android/{args.apk}, keep native_renderer_shaders.bin and settings_plume.txt, clear stale plume_failed.flag, and export report zip.\n",
        encoding="utf-8",
    )
    (dst / "switch" / "READ ME FIRST (Switch Erista).txt").write_text(
        f"Rayman 3 HD Recompiled — {args.name} (Switch Erista)\nBuild revision: {args.rev}\n"
        f"Copy switch/switch/r3hd/r3hd.nro to /switch/r3hd/r3hd.nro, clear stale plume_failed.flag, launch via hbmenu, and collect /switch/r3hd/R3HD_REPORT.txt.\n",
        encoding="utf-8",
    )

    files = sorted(p for p in dst.rglob("*") if p.is_file() and p.name != "SHA256SUMS.txt")
    lines = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(dst).as_posix()}" for f in files]
    (dst / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, total = verify_manifest_dir(args.name)
    print(f"PACKED {dst} SHA256SUMS PASS {ok}/{total}")
    return 0


def cmd_inspect_artifact(args: argparse.Namespace) -> int:
    return inspect_artifact_file(pathlib.Path(args.path))


def cmd_inspect_log(args: argparse.Namespace) -> int:
    resolved = assert_approved_read_path(pathlib.Path(args.path))
    if not resolved.is_file():
        print(f"ERROR: Log file not found: {resolved}", file=sys.stderr)
        return 2
    lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
    print(f"LOG {resolved.name} lines={len(lines)} mode={args.mode}")
    if args.mode == "adreno":
        keys = ("DXGI adapter:", "DXGI driver:", "Direct3D 12", "M3 host_swapchain", "R3HD display_vsync", "M15 rt_create", "M15 present", "SkyClearTest", "M3 swap ")
    elif args.mode == "plume":
        keys = ("R3PLUME", "SkyClearTest", "submitting 2 ch", "R3HD_SEAMLESS_LOOPS", "Unhandled guest access violation")
    else:
        keys = ("[error]", "[critical]", "R3PLUME", "R3HD ", "SkyClearTest")
    matches = [(i, l) for i, l in enumerate(lines, 1) if any(k in l for k in keys)]
    print(f"Matches: {len(matches)} (showing up to {args.limit})")
    for i, l in matches[: args.limit]:
        print(f"{i:5d}: {l}")
    return 0


def cmd_regressions(_args: argparse.Namespace) -> int:
    import shutil

    checks = [
        [sys.executable, str(REPO_ROOT / "tools" / "r3hd_disk_preflight.py"), "selftest"],
        [sys.executable, str(REPO_ROOT / "tools" / "portability" / "android" / "emu_verify.py"), "selftest"],
        [sys.executable, str(REPO_ROOT / "tools" / "portability" / "switch" / "emu_verify.py"), "selftest"],
        [sys.executable, str(REPO_ROOT / "tools" / "portability" / "arm64_fixes.py"), "selftest"],
        [sys.executable, str(REPO_ROOT / "tools" / "m27_settings_regression.py")],
        [sys.executable, str(REPO_ROOT / "tools" / "r3hd_stage.py"), "selftest"],
        [sys.executable, str(REPO_ROOT / "tools" / "r3hd_vulkan_parity_regression.py")],
        [sys.executable, str(REPO_ROOT / "tools" / "g6p272_upscale_regression.py")],
        [sys.executable, str(REPO_ROOT / "tools" / "r3hd_release_audit.py"), "git"],
    ]
    if shutil.which(os.environ.get("CXX", "clang++")):
        checks.append([sys.executable, str(REPO_ROOT / "tools" / "g6p318_switch_controls_regression.py")])
    for cmd in checks:
        rc = _run(cmd)
        if rc != 0:
            print(f"REGRESSION_FAILED rc={rc}: {' '.join(cmd)}", file=sys.stderr)
            return rc
    print("DEV_WORKFLOW_REGRESSIONS_PASS")
    return 0


def run_selftest() -> int:
    checks = 0
    failures = 0

    def check(cond: bool, msg: str) -> None:
        nonlocal checks, failures
        checks += 1
        if not cond:
            failures += 1
            print(f"FAIL: {msg}", file=sys.stderr)

    # 1. Read path boundaries
    check(assert_approved_read_path(REPO_ROOT / "AGENTS.md") == (REPO_ROOT / "AGENTS.md").resolve(), "repo read allowed")
    check(assert_approved_read_path(NATIVE_PROTO_ROOT / "x.nro") == (NATIVE_PROTO_ROOT / "x.nro").resolve(), "data read allowed")
    for bad in (pathlib.Path(r"C:\Windows\System32\cmd.exe"), pathlib.Path.home() / ".gemini" / "antigravity" / "settings.json"):
        try:
            assert_approved_read_path(bad)
            check(False, f"outside read should fail: {bad}")
        except ValueError:
            check(True, f"outside read blocked: {bad.name}")

    # 2. Write path boundaries & frozen candidate protection
    check(assert_approved_write_path(NATIVE_PROTO_ROOT / "hwtest_native_emu.apk") is not None, "native_proto write allowed")
    check(assert_approved_write_path(REPO_ROOT / "private" / "work" / "tmp_test") is not None, "private/work write allowed")
    for frozen in (
        APPROVED_DATA_ROOT / "hardware_test_9_switch" / "r3hd.nro",
        APPROVED_DATA_ROOT / "hardware_test_5_android" / "hwtest5-android.apk",
        APPROVED_DATA_ROOT / "native_test_1" / "android" / "r3hd-native-test1.apk",
        APPROVED_DATA_ROOT / "SD_CARD_HARDWARE_TEST_3" / "r3hd.nro",
        REPO_ROOT / "private" / "raw" / "game.bin",
        REPO_ROOT / "external" / "rexglue-sdk" / "README.md",
        REPO_ROOT / "release" / "v1.9.0-rc" / "out.zip",
    ):
        try:
            assert_approved_write_path(frozen)
            check(False, f"frozen write should fail: {frozen}")
        except ValueError:
            check(True, f"frozen write blocked: {frozen.name}")

    # 3. Android APK variant/name validation
    libs_d, out_d = resolve_apk_output("device", "r3hd-native-test3.apk")
    check(libs_d.name == "libs_android_device" and out_d.name == "r3hd-native-test3.apk", "device versioned APK allowed")
    for bad_apk in ("../escape.apk", "sub/a.apk", "bad.zip"):
        try:
            resolve_apk_output("emu", bad_apk)
            check(False, f"bad APK name should fail: {bad_apk}")
        except ValueError:
            check(True, f"bad APK name blocked: {bad_apk}")

    # 4. Docker image and script allowlists
    cmd = build_docker_cmd("r3hd-cross:24.04", "link_android_proto.sh")
    check("--cpus" in cmd and "4" in cmd and "--privileged" not in cmd, "docker command capped and unprivileged")
    check("/repo/tools/portability/native_proto/link_android_proto.sh" in cmd, "docker runs version-controlled repo script")
    sw_cmd = build_docker_cmd("r3hd-switch:study", "link_switch_proto.sh", mount_src_alias=True)
    check(any(a.endswith(":/sw:ro") for a in sw_cmd), "switch docker mounts /sw:ro for Mesa NVK")
    for bad_img in ("ubuntu:latest", "alpine", "r3hd-cross:24.04 --privileged"):
        try:
            build_docker_cmd(bad_img, "link_android_proto.sh")
            check(False, f"bad docker image should fail: {bad_img}")
        except ValueError:
            check(True, f"bad docker image blocked: {bad_img}")
    for bad_script in ("../evil.sh", "a.sh;rm -rf /", "sub/a.sh", "unlisted.sh"):
        try:
            build_docker_cmd("r3hd-cross:24.04", bad_script)
            check(False, f"bad script name should fail: {bad_script}")
        except ValueError:
            check(True, f"bad script name blocked: {bad_script}")

    # 5. Switch inspect hex validation & test-package guard
    check(validate_hex_addr("0x244811c") == "0x244811c", "valid hex addr allowed")
    for bad_addr in ("0x123;rm -rf /", "nothex", "0x"):
        try:
            validate_hex_addr(bad_addr)
            check(False, f"bad addr should fail: {bad_addr}")
        except ValueError:
            check(True, f"bad addr blocked: {bad_addr}")
    for bad_pkg in ("native_test_1", "native_test_2", "native_test_3", "native_test_4", "native_test_5", "../escape", "hardware_test_9"):
        try:
            resolve_test_package_dir(bad_pkg)
            check(False, f"frozen/bad pkg should fail: {bad_pkg}")
        except ValueError:
            check(True, f"frozen/bad pkg blocked: {bad_pkg}")

    print(f"DEV_WORKFLOW_SELFTEST {'PASS' if failures == 0 else 'FAIL'} {checks - failures}/{checks}")
    return 0 if failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditable project workflow runner (G6-P329).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run offline unit tests for path/Docker/frozen guards.")

    ab = sub.add_parser("native-android-build", help="Build and link Android native-renderer prototype in Docker.")
    ab.add_argument("--relink-only", action="store_true", help="Skip archive build and only run link_android_proto.sh.")

    ap = sub.add_parser("native-android-pack", help="Pack an emulator or device APK under native_proto/ (no silent overwrite).")
    ap.add_argument("--variant", choices=("emu", "device"), default="emu")
    ap.add_argument("--name", default=None, help="Versioned .apk filename under native_proto/ (e.g. r3hd-native-test3.apk).")
    ap.add_argument("--overwrite", action="store_true", help="Explicitly allow replacing an existing intermediate APK.")
    sub.add_parser("android-dxc-build", help="Build the pinned DXC as an Android ARM64 program (needs the network once).")
    sub.add_parser("native-switch-build", help="Build Switch native-renderer static archive in Docker.")
    sub.add_parser("native-switch-link", help="Link Switch r3hd_native_proto.nro in Docker and verify markers.")

    si = sub.add_parser("native-switch-inspect", help="Symbolize Switch ELF crash addrs and/or verify Mesa NVK linkage in Docker.")
    si.add_argument("--check-nvk", action="store_true", help="Verify Mesa NVK linkage, zero switch_no_vulkan, and zero detach refs.")
    si.add_argument("--addr", nargs="*", help="Hex addresses (0x...) to symbolize and disassemble against /port/switch/build/r3hd.")

    sub.add_parser("native-shader-pack", help="Make the shader pack from the local game with the pinned DXC (G6-P338).")
    pt = sub.add_parser("native-pack-test", help="Assemble a fresh native_test_N package with SHA256SUMS.txt (never overwrites).")
    pt.add_argument("--name", required=True, help="Fresh package name (e.g. native_test_5).")
    pt.add_argument("--apk", required=True, help="Versioned APK filename under native_proto/ (e.g. r3hd-native-test5.apk).")
    pt.add_argument("--rev", required=True, help="Build revision tag (e.g. g6p335-nt5).")

    vm = sub.add_parser("verify-manifests", help="Verify SHA256SUMS.txt for one or more packages under D:\\Projects\\rayman3hd-recomp-data.")
    vm.add_argument("--names", nargs="+", required=True, help="Package directory names (e.g. native_test_1 native_test_4).")

    ia = sub.add_parser("inspect-artifact", help="Hash and inspect an approved artifact (.nro/.so/.apk/.bin).")
    ia.add_argument("--path", required=True, help="Path inside repo or D:\\Projects\\rayman3hd-recomp-data.")

    il = sub.add_parser("inspect-log", help="Summarize an approved runtime log without inline scripts.")
    il.add_argument("--path", required=True, help="Path inside repo or D:\\Projects\\rayman3hd-recomp-data.")
    il.add_argument("--mode", choices=("general", "adreno", "plume"), default="general")
    il.add_argument("--limit", type=int, default=60)

    sub.add_parser("regressions", help="Run offline v2.0.0 regression & release-audit suite.")

    args = parser.parse_args()
    dispatch = {
        "selftest": lambda _a: run_selftest(),
        "native-android-build": cmd_native_android_build,
        "native-android-pack": cmd_native_android_pack,
        "android-dxc-build": cmd_android_dxc_build,
        "native-switch-build": cmd_native_switch_build,
        "native-switch-link": cmd_native_switch_link,
        "native-switch-inspect": cmd_native_switch_inspect,
        "native-shader-pack": cmd_native_shader_pack,
        "native-pack-test": cmd_native_pack_test,
        "verify-manifests": cmd_verify_manifests,
        "inspect-artifact": cmd_inspect_artifact,
        "inspect-log": cmd_inspect_log,
        "regressions": cmd_regressions,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
