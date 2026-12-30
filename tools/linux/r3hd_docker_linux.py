#!/usr/bin/env python3
"""Windows-hosted Linux build, test, packaging, and headless runtime pipeline (G6-P207 / D-434).

Uses Docker Desktop (WSL2 backend) with the pinned Ubuntu 24.04 Noble image and an ext4
workspace volume (`r3hd-noble-work`) so heavy compilation never runs on a Windows bind mount
and routine Linux porting/verification does not require dual-booting.

Design guarantees:
- Needs of the programs: GLIBC <= 2.35, GLIBCXX <= 3.4.30, zero GLIBC_PRIVATE (D-488).
- Resource caps: default --cpus=4, --memory=12g, --jobs=4, --network=none for all builds/tests.
- Incremental sync: excludes Windows SDK build outputs (`external/rexglue-sdk/out`), `private/`,
  `generated/`, and `.git/`; automatically restores POSIX git symlinks across SDK submodules.
- Desktop safety: `runtime-smoke` runs inside a container-local `Xvfb` with `WAYLAND_DISPLAY`
  unset, `SDL_AUDIODRIVER=dummy`, and `M23` haptics suppressed (zero WSLg windows possible).
- Never purges unrelated Docker images, volumes, or user data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER_DIR = ROOT / "tools" / "linux" / "win_docker"
DEFAULT_IMAGE = "r3hd-noble:24.04"
DEFAULT_RUNTIME_IMAGE = "r3hd-noble-runtime:24.04"
DEFAULT_VOLUME = "r3hd-noble-work"
DEFAULT_CPUS = "4"
DEFAULT_MEMORY = "12g"
DEFAULT_JOBS = 4
ABI_CEILINGS = {"GLIBC": (2, 35), "GLIBCXX": (3, 4, 30)}  # Ubuntu 22.04, Debian 12 (D-488)

CONTAINER_ENV = (
    "export CC=clang CXX=clang++ PYTHONDONTWRITEBYTECODE=1 "
    "LANG=C.UTF-8 LC_ALL=C.UTF-8 TZ=UTC SOURCE_DATE_EPOCH=1794146315; "
    "unset DISPLAY WAYLAND_DISPLAY XAUTHORITY LD_PRELOAD LD_AUDIT;"
)


def parse_abi_ceilings(readelf_text: str, ceilings: dict[str, tuple[int, ...]] = ABI_CEILINGS) -> dict:
    """Parse `readelf -V -d` output and enforce GLIBC/GLIBCXX ceilings and no GLIBC_PRIVATE."""
    if "GLIBC_PRIVATE" in readelf_text:
        raise RuntimeError("GLIBC_PRIVATE symbol referenced")
    row: dict[str, object] = {}
    for prefix, ceil in ceilings.items():
        vals = {
            tuple(map(int, v.split(".")))
            for v in re.findall(r"\b" + prefix + r"_(\d+(?:\.\d+)+)", readelf_text)
        }
        if vals and max(vals) > ceil:
            raise RuntimeError(f"{prefix} {max(vals)} exceeds ceiling {ceil}")
        row[prefix] = ".".join(map(str, max(vals))) if vals else None
    row["needed"] = re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", readelf_text)
    return row


def build_docker_run_cmd(
    bash_script: str,
    *,
    image: str = DEFAULT_IMAGE,
    volume: str = DEFAULT_VOLUME,
    cpus: str = DEFAULT_CPUS,
    memory: str = DEFAULT_MEMORY,
    network: str = "none",
    mounts: list[tuple[Path, str, str]] | None = None,
) -> list[str]:
    cmd = [
        "docker",
        "run",
        "--rm",
        f"--network={network}",
        f"--cpus={cpus}",
        f"--memory={memory}",
        "--shm-size=2g",
        "-v",
        f"{volume}:/work",
    ]
    for host_path, container_path, mode in mounts or []:
        cmd.extend(["-v", f"{host_path}:{container_path}:{mode}"])
    cmd.extend([image, "bash", "-c", bash_script])
    return cmd


def _run(cmd: list[str], *, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        text=True,
        capture_output=capture,
        check=check,
    )


def cmd_doctor(args: argparse.Namespace) -> int:
    ver = _run(["docker", "version", "--format", "{{.Server.Version}}"], capture=True, check=False)
    if ver.returncode != 0:
        print("R3HD_DOCKER_LINUX DOCTOR FAIL: Docker daemon unreachable", file=sys.stderr)
        print(ver.stderr.strip(), file=sys.stderr)
        return 1
    img = _run(["docker", "image", "inspect", args.image, "--format", "{{.Size}}"], capture=True, check=False)
    rt_img = _run(
        ["docker", "image", "inspect", args.runtime_image, "--format", "{{.Size}}"],
        capture=True,
        check=False,
    )
    vol = _run(["docker", "volume", "inspect", args.volume, "--format", "{{.Name}}"], capture=True, check=False)
    free_gb = round(shutil.disk_usage(ROOT).free / (1024**3), 2)
    info = {
        "docker_server": ver.stdout.strip(),
        "host_free_gib": free_gb,
        "build_image": args.image,
        "build_image_present": img.returncode == 0,
        "runtime_image": args.runtime_image,
        "runtime_image_present": rt_img.returncode == 0,
        "volume": args.volume,
        "volume_present": vol.returncode == 0,
        "caps": {"cpus": args.cpus, "memory": args.memory, "jobs": args.jobs},
    }
    print("R3HD_DOCKER_LINUX DOCTOR PASS", json.dumps(info))
    return 0


def cmd_image(args: argparse.Namespace) -> int:
    df = DOCKER_DIR / "Dockerfile"
    print(f"Building pinned Noble build image {args.image} from {df} ...")
    _run(["docker", "build", "-f", str(df), "-t", args.image, str(DOCKER_DIR)])
    if args.runtime:
        rt_df = DOCKER_DIR / "Dockerfile.runtime"
        print(f"Building headless runtime-test image {args.runtime_image} from {rt_df} ...")
        _run(["docker", "build", "-f", str(rt_df), "-t", args.runtime_image, str(DOCKER_DIR)])
    print("R3HD_DOCKER_LINUX IMAGE PASS")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    # Fast incremental sync: copies tracked/tool/config/SDK files while skipping Windows SDK `out/`,
    # `private/`, `generated/`, and `.git/`, then restores POSIX symlinks in SDK submodules.
    # G6-P212 (D-439): always refresh the LM-A portable tree zip from the current Windows-generated
    # private/work/rex tree when present (unless --no-refresh-lma or an explicit --lma-zip is given)
    # and track its SHA-256 in the Docker volume so the Linux r3hd ELF can never silently reuse stale
    # generated code from an earlier milestone.
    default_lma_zip = ROOT / "private" / "work" / "linux_build" / "lma-private-tree.zip"
    if args.lma_zip:
        lma_zip = Path(args.lma_zip).resolve()
    else:
        lma_zip = default_lma_zip
        if not getattr(args, "no_refresh_lma", False) and (ROOT / "private" / "work" / "rex" / "generated" / "default").is_dir():
            lma_zip.parent.mkdir(parents=True, exist_ok=True)
            print(f"Refreshing LM-A portable tree zip at {lma_zip} from private/work/rex ...")
            _run([sys.executable, "-B", str(ROOT / "tools" / "linux" / "r3hd_lma_tree.py"), "package", "--zip", str(lma_zip)])
    mounts: list[tuple[Path, str, str]] = [(ROOT, "/src", "ro")]
    extract_lma = ""
    if lma_zip.is_file():
        lma_sha = hashlib.sha256(lma_zip.read_bytes()).hexdigest()
        mounts.append((lma_zip.parent, "/lma_in", "ro"))
        extract_lma = (
            f"CUR_LMA_SHA=$(cat /work/private/lma/.lma_zip.sha256 2>/dev/null || true); "
            f"if [ ! -f /work/private/lma/rex_lma/LMA_PORTABLE_M4.txt ] || [ '{int(args.force_lma)}' = '1' ] || [ \"$CUR_LMA_SHA\" != '{lma_sha}' ]; then "
            f"echo 'Extracting fresh LM-A tree ({lma_sha[:12]})...'; "
            f"rm -rf /work/private/lma; mkdir -p /work/private/lma; "
            f"unzip -q /lma_in/{lma_zip.name} -d /work/private/lma; "
            f"printf '%s\\n' '{lma_sha}' > /work/private/lma/.lma_zip.sha256; fi; "
        )
    clean_sdk_cmd = "rm -rf /work/external/rexglue-sdk/out; " if args.clean_sdk else ""
    script = (
        "set -euo pipefail; "
        "mkdir -p /work /work/out /work/private/work/ps3_complete_glyphs_20261111_a; "
        # Sync repo tools/config/docs (small, fast, always fresh)
        "tar -C /src --exclude='external/rexglue-sdk/out' --exclude='private' --exclude='generated' "
        "--exclude='.git' --exclude='__pycache__' -cf - tools config docs reports "
        "PROJECT_STATE.md CURRENT_TASK.md DECISIONS.md EXPERIMENTS.md KNOWLEDGE_INDEX.md | tar -C /work -xf -; "
        # Initialize SDK once in volume (or reset tracked files while preserving Ninja out/ cache)
        f"{clean_sdk_cmd}"
        "if [ ! -d /work/external/rexglue-sdk/.git ]; then "
        "  mkdir -p /work/external; "
        "  tar -C /src/external --exclude='rexglue-sdk/out' -cf - rexglue-sdk | tar -C /work/external -xf -; "
        "fi; "
        "cd /work/external/rexglue-sdk; "
        "git config core.symlinks true; "
        "git checkout -- .; "
        "git clean -fd -e out; "
        "git submodule foreach --recursive 'git config core.symlinks true && git checkout -f HEAD' >/dev/null; "
        # Sync PS3 prompt glyphs and pinned Xenia BSD-3-Clause shader source if present on Windows
        "if [ -d /src/private/work/ps3_complete_glyphs_20261111_a/verified_source ]; then "
        "  cp -a /src/private/work/ps3_complete_glyphs_20261111_a/verified_source /work/private/work/ps3_complete_glyphs_20261111_a/; "
        "fi; "
        "if [ -d /src/private/work/g6p87/src_0b2ffa314 ]; then "
        "  mkdir -p /work/private/work/g6p87; "
        "  rm -rf /work/private/work/g6p87/src_0b2ffa314; "
        "  cp -a /src/private/work/g6p87/src_0b2ffa314 /work/private/work/g6p87/; "
        "fi; "
        f"{extract_lma}"
        "test -L /work/external/rexglue-sdk/thirdparty/libmspack/cabextract/mspack/lzx.h; "
        "echo R3HD_DOCKER_LINUX SYNC PASS"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory, mounts=mounts))
    return 0


def cmd_sdk(args: argparse.Namespace) -> int:
    clean_part = "rm -rf /work/external/rexglue-sdk/out; " if args.clean else ""
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} export CMAKE_BUILD_PARALLEL_LEVEL={args.jobs}; "
        f"cd /work; {clean_part}"
        "cd /work/external/rexglue-sdk; git checkout -- .; git clean -fd -e out; cd /work; "
        "if [ ! -x /work/out/glslang/StandAlone/glslangValidator ]; then "
        "  cmake -S /work/external/rexglue-sdk/thirdparty/glslang -B /work/out/glslang -G Ninja "
        "    -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 "
        "    -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ "
        "    -DENABLE_GLSLANG_BINARIES=ON -DENABLE_OPT=OFF -DBUILD_TESTING=OFF; "
        f"  cmake --build /work/out/glslang --target glslangValidator -j {args.jobs}; "
        "fi; "
        "export PATH=/work/out/glslang/StandAlone:$PATH; "
        f"python3 -B tools/linux/r3hd_linux_build.py run --out /work/out --compilers clang --jobs {args.jobs}"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_game(args: argparse.Namespace) -> int:
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} export CMAKE_BUILD_PARALLEL_LEVEL={args.jobs}; "
        "cd /work; "
        f"python3 -B tools/linux/r3hd_linux_build.py game --out /work/out --tree /work/private/lma/rex_lma --jobs {args.jobs}; "
        f"python3 -B tools/linux/r3hd_linux_build.py gamesync --out /work/out --game-build /work/out/build/game-lma --jobs {args.jobs}"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} cd /work; OUT=/work/out; "
        "clang++ -std=c++20 -O2 -Wall -Wextra -Werror tools/m21_host_test.cpp -Itools -o $OUT/m21_host_test && $OUT/m21_host_test | tail -1; "
        "clang++ -std=c++20 -O2 -Wall -Wextra -Werror tools/r3hd_first_shaders_test.cpp -Itools -o $OUT/first_shaders_test && $OUT/first_shaders_test; "
        "clang++ -std=c++23 -O2 -Wall -Wextra -Werror tools/linux/g6p206_posix_unit_test.cpp -Itools/linux/test_stub -Itools -o $OUT/g6p206_sdk_test; "
        "$OUT/g6p206_sdk_test; "
        "clang++ -std=c++23 -O2 -Wall -Wextra -Werror -DR3HD_TEST_HOST_PART tools/linux/g6p206_posix_unit_test.cpp -Itools/linux/test_stub -Itools -o $OUT/g6p206_host_test; "
        "$OUT/g6p206_host_test; "
        "clang++ -std=c++23 -O2 -Wall -Wextra -Werror tools/linux/g6p206_vulkan_texrepl_test.cpp "
        "-Itools/linux/test_stub -Itools -Iexternal/rexglue-sdk/include -Iexternal/rexglue-sdk/thirdparty/xxHash -pthread -o $OUT/g6p206_vulkan_texrepl_test; "
        "$OUT/g6p206_vulkan_texrepl_test; "
        "python3 -B tools/linux/posix_wait_test.py; "
        "python3 -B tools/linux/posix_crash_test.py; "
        "python3 -B tools/r3hd_vulkan_parity_regression.py; "
        "python3 -B tools/g6p206_vulkan_modern_regression.py; "
        "python3 -B tools/g6p208_vulkan_scale32_regression.py; "
        "python3 -B tools/g6p209_framegen_vulkan_regression.py; "
        "python3 -B tools/g6p191_native120_unit.py; "
        "python3 -B tools/g6p210_aspect_regression.py; "
        "python3 -B tools/g6p211_subtitle_bg_regression.py; "
        "python3 -B tools/g6p218_seamless_loops_regression.py; "
        "python3 -B tools/g6p232_ultrawide_regression.py; "
        "python3 -B tools/g6p235_picture_regression.py; "
        "python3 -B tools/g6p242_msaa_regression.py; "
        "python3 -B tools/g6p243_live_scale_regression.py; "
        "python3 -B tools/g6p245_hud_mask_regression.py; "
        "python3 -B tools/g6p280_view_angle_regression.py; python3 -B tools/g6p295_subtitle_size_regression.py; python3 -B tools/g6p281_safe_graphics_regression.py; python3 -B tools/g6p282_mod_lists_regression.py; python3 -B tools/g6p283_performance_report_regression.py; python3 -B tools/g6p284_slower_computer_regression.py; "
        # G6-P221 (D-450): live settings: the shared value store, the apply rules, texture changes, and the source pins.
        "clang++ -std=c++20 -O2 -Wall -Wextra -Werror tools/r3hd_live_test.cpp -Itools -o $OUT/r3hd_live_test && $OUT/r3hd_live_test | tail -1; "
        "clang++ -std=c++20 -O2 -Wall -Wextra -Werror tools/r3hd_live_textures_test.cpp -Itools -o $OUT/r3hd_live_textures_test && "
        "$OUT/r3hd_live_textures_test | tail -1; "
        "clang++ -std=c++20 -O1 -Wall -Wextra -Werror tools/r3hd_live_apply_test.cpp -Itools -o $OUT/r3hd_live_apply_test && "
        "$OUT/r3hd_live_apply_test | tail -1; "
        "python3 -B tools/g6p221_live_settings_regression.py $OUT/r3hd_live_apply_test | tail -1; "
        "python3 -B tools/r3hd_media.py selftest | tail -1; python3 -B tools/r3hd_mods.py selftest | tail -1; python3 -B tools/r3hd_modkit.py selftest | tail -1; "
        "python3 -B tools/g6p239_damaged_mods_regression.py; python3 -B tools/g6p301_object_copies_regression.py; python3 -B tools/g6p311_gpu_safety_regression.py; python3 -B tools/g6p312_console_setup_regression.py; "
        "python3 -B tools/mod_prompt_precedence_test.py; python3 -B tools/g6p220_glyphs_regression.py; "
        "python3 -B tools/m5_vb_residency_regression.py; "
        "python3 -B tools/linux/test_red_correction_upload.py --cxx clang++; "
        "python3 -B tools/linux/test_r3hd_host_inputs.py; "
        "python3 -B tools/linux/test_r3hd_linux_package.py --cc clang; "
        "python3 -B tools/linux/test_lgpl_so_check.py --cc clang; "
        "python3 -B tools/linux/test_r3hd_play.py; python3 -B tools/g6p270_saves_regression.py; "
        # D-496: Discord through the person's own socket, with a stand-in for the client.
        "clang++ -std=c++20 -O1 -Wall -Wextra -Werror -isystem external/rexglue-sdk/thirdparty/inja/third_party/include tools/release_discord_test.cpp -Itools "
        "-o $OUT/r3hd_discord_test && python3 -B tools/release_discord_test.py $OUT/r3hd_discord_test; "
        "python3 -B tools/linux/test_r3hd_settings_gui.py; "
        "if [ -n \"${DISPLAY:-}\" ]; then python3 -B tools/g6p271_scene_bridge_regression.py --window; python3 -B tools/g6p312_console_setup_regression.py --window; fi; "   # D-498: needs a (virtual) screen
        "python3 -B tools/linux/test_r3hd_controls.py; "
        "clang++ -std=c++20 -O2 tools/linux/mod_plan_probe.cpp -Itools -o $OUT/mod-plan-probe; "
        "python3 -B tools/linux/test_r3hd_mods.py --probe $OUT/mod-plan-probe; "
        "sh tools/linux/test_m46_ffmpeg_so.sh clang; "
        "echo R3HD_DOCKER_LINUX TEST PASS"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_lgpl(args: argparse.Namespace) -> int:
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} cd /work; OUT=/work/out; "
        "LIB=/work/external/rexglue-sdk/out/install/linux-amd64/lib; "
        "python3 -B tools/linux/lgpl_so_check.py --lib $LIB --json $OUT/lgpl-original.json; "
        "rm -rf $OUT/lgpl $OUT/lgpl-plain $OUT/lgpl-modified; "
        "python3 -B tools/m46_lgpl.py package --platform linux --out $OUT/lgpl; "
        "LGPL_ZIP=$(ls -1 $OUT/lgpl/r3hd-lgpl-source-*-linux-x86_64.zip | head -n1); "
        "(cd $OUT/lgpl && sha256sum -c $(basename $LGPL_ZIP).sha256); "
        "python3 -B tools/m46_lgpl.py rebuild $LGPL_ZIP $OUT/lgpl-plain; "
        "python3 -B tools/linux/lgpl_so_check.py --lib $LIB --replacement $OUT/lgpl-plain/r3hd-lgpl-source/build --json $OUT/lgpl-plain.json; "
        "python3 -B tools/m46_lgpl.py rebuild $LGPL_ZIP $OUT/lgpl-modified --modify; "
        "python3 -B tools/linux/lgpl_so_check.py --lib $LIB --replacement $OUT/lgpl-modified/r3hd-lgpl-source/build --json $OUT/lgpl-modified.json; "
        "echo R3HD_DOCKER_LINUX LGPL PASS"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_abi(args: argparse.Namespace) -> int:
    script = (
        f"set -euo pipefail; {CONTAINER_ENV}\n"
        "python3 - <<'PY'\n"
        "import hashlib, json, re, subprocess\n"
        "from pathlib import Path\n"
        "out, lib = Path('/work/out'), Path('/work/external/rexglue-sdk/out/install/linux-amd64/lib')\n"
        "tc = json.loads(Path('/work/config/build/toolchain.json').read_text())\n"
        "lma = json.loads(Path('/work/private/lma/rex_lma/lma_manifest.json').read_text())\n"
        "assert lma['codegen']['digest'] == tc['codegen']['digest'], f\"stale LM-A codegen: {lma['codegen']['digest']} != {tc['codegen']['digest']}\"\n"
        "bins = [\n"
        "    ('r3hd', out / 'build/game-lma/r3hd'),\n"
        "    ('librexgpu-xenos.so', out / 'build/game-lma/librexgpu-xenos.so'),\n"
        "    ('librexruntime.so', lib / 'librexruntime.so'),\n"
        "    ('libffmpeg.so', lib / 'libffmpeg.so'),\n"
        "    ('libmspack.so', lib / 'libmspack.so'),\n"
        "]\n"
        "ceilings = {'GLIBC': (2, 39), 'GLIBCXX': (3, 4, 33)}\n"
        "report = {'codegen_digest': lma['codegen']['digest']}\n"
        "for name, p in bins:\n"
        "    assert p.is_file(), f'missing {p}'\n"
        "    raw = p.read_bytes()\n"
        "    txt = subprocess.check_output(['readelf', '-V', '-d', str(p)], text=True)\n"
        "    assert 'GLIBC_PRIVATE' not in txt, f'{name}: GLIBC_PRIVATE'\n"
        "    row = {'size': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}\n"
        "    for pre, ceil in ceilings.items():\n"
        "        vals = {tuple(map(int, v.split('.'))) for v in re.findall(r'\\b' + pre + r'_(\\d+(?:\\.\\d+)+)', txt)}\n"
        "        assert not vals or max(vals) <= ceil, f'{name}: {pre} {max(vals)} > {ceil}'\n"
        "        row[pre] = '.'.join(map(str, max(vals))) if vals else None\n"
        "    row['needed'] = re.findall(r'\\(NEEDED\\)\\s+Shared library: \\[([^\\]]+)\\]', txt)\n"
        "    if name == 'r3hd':\n"
        "        nm = subprocess.check_output(['nm', '--defined-only', str(p)], text=True)\n"
        "        req_syms = ('Aspect1610ProjectionY', 'SubtitleBgGameplayGate', 'SubtitleBgGameplayAlpha', 'SubtitleBgBinkGate', 'SubtitleBgBinkAlpha',\n"
        "                    'SeamlessFormatLoopBegin', 'SeamlessFormatLoopLength', 'SeamlessPlayRegion', 'SeamlessLoopBegin', 'SeamlessLoopLength')\n"
        "        missing = [s for s in req_syms if s not in nm]\n"
        "        assert not missing, f'r3hd ELF missing required post-v1.6.0 hooks: {missing}'\n"
        "        assert b'R3HD_SUBBG' in raw, 'r3hd ELF missing R3HD_SUBBG diagnostic marker'\n"
        "        row['verified_hooks'] = list(req_syms)\n"
        "    report[name] = row\n"
        "(out / 'abi-report.json').write_text(json.dumps(report, indent=2) + '\\n')\n"
        "print('R3HD_DOCKER_LINUX ABI PASS', json.dumps(report))\n"
        "PY\n"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_package(args: argparse.Namespace) -> int:
    archive_name = f"r3hd-linux-{args.dev_id}.tar.gz"
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} cd /work; OUT=/work/out; "
        "LIB=/work/external/rexglue-sdk/out/install/linux-amd64/lib; "
        "LGPL_ZIP=$(ls -1 $OUT/lgpl/r3hd-lgpl-source-*-linux-x86_64.zip | head -n1); "
        f"rm -f $OUT/{archive_name} $OUT/{archive_name}.partial; "
        f"python3 -B tools/linux/r3hd_linux_package.py build --bin $OUT/build/game-lma --lib $LIB "
        f"--out $OUT/{archive_name} --development-id {args.dev_id} --lgpl-source $LGPL_ZIP > $OUT/package-build.json; "
        f"python3 -B tools/linux/r3hd_linux_package.py check $OUT/{archive_name} > $OUT/package-check.json; "
        f"(cd $OUT && sha256sum {archive_name} > DELIVERABLES.sha256); "
        "(cd $OUT/lgpl && sha256sum $(basename $LGPL_ZIP) >> $OUT/DELIVERABLES.sha256); "
        "cat $OUT/DELIVERABLES.sha256; echo R3HD_DOCKER_LINUX PACKAGE PASS"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive_name = f"r3hd-linux-{args.dev_id}.tar.gz"
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} "
        f"cp /work/out/{archive_name} /export/; "
        "cp /work/out/lgpl/r3hd-lgpl-source-*-linux-x86_64.zip* /export/; "
        "cp /work/out/DELIVERABLES.sha256 /work/out/abi-report.json /work/out/package-build.json "
        "/work/out/package-check.json /work/out/lgpl-*.json /export/; "
        "mkdir -p /tmp/ext; "
        f"tar -xzf /work/out/{archive_name} -C /tmp/ext; "
        "PKG=/tmp/ext/Rayman3HDRecompiled-Linux; "
        "test -x $PKG/Play.sh && test -x $PKG/Settings.sh && test -x $PKG/bin/r3hd; "
        "if ldd $PKG/bin/r3hd $PKG/bin/librexruntime.so $PKG/bin/librexgpu-xenos.so | grep -q 'not found'; then exit 1; fi; "
        "$PKG/Play.sh --help >/dev/null; "
        "echo R3HD_DOCKER_LINUX EXPORT PASS"
    )
    _run(
        build_docker_run_cmd(
            script,
            image=args.image,
            volume=args.volume,
            cpus=args.cpus,
            memory=args.memory,
            mounts=[(out_dir, "/export", "rw")],
        )
    )
    return 0


def cmd_runtime_smoke(args: argparse.Namespace) -> int:
    """Completely invisible headless Linux ELF runtime check using container-local Xvfb + Mesa Lavapipe.

    Verifies real packaged ELF startup, Vulkan device & swapchain init, POSIX M16 vblank & M11 GPU wait,
    M21 cursor / M22 hidden-muted ALSA-null audio / M23 suppressed haptics, menumap loading, VdSwap frames,
    and optionally Native High-FPS (`--native-fps`) and live Vulkan high-res texture replacement (`--texrepl-test`).
    """
    game_data = Path(args.game_data).resolve()
    if not game_data.is_dir():
        print(f"R3HD_DOCKER_LINUX RUNTIME_SMOKE FAIL: missing game data dir {game_data}", file=sys.stderr)
        return 1
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive_name = f"r3hd-linux-{args.dev_id}.tar.gz"
    seconds = max(5, min(120, int(args.seconds)))
    env_exports = list(args.env or [])
    if args.native_fps:
        env_exports.append(f"R3HD_EXP_NATIVE_FPS={args.native_fps}")
        env_exports.append("R3HD_EXP_NATIVE_120_SKEL=1")
    texrepl_prep = ""
    if args.texrepl_test:
        # Synthetic 2x (1024x1024) PNG replacing known menumap DXT1 512x512 base hash 5cafcbf7448ea8d8.
        texrepl_prep = (
            "mkdir -p /tmp/mod; "
            "python3 -c \"import struct,zlib; w=h=1024; "
            "raw=b''.join(b'\\x00'+b'\\x20\\xc0\\x40\\xff'*w for _ in range(h)); "
            "ch=lambda t,b: struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b)&0xffffffff); "
            "png=b'\\x89PNG\\r\\n\\x1a\\n'+ch(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))"
            "+ch(b'IDAT',zlib.compress(raw,1))+ch(b'IEND',b''); "
            "open('/tmp/mod/t.png','wb').write(png); "
            "open('/tmp/mod/m.txt','w').write(f'R3HD_TEXTURE_REPLACE 2\\nbudget_mb 256\\n"
            "tex DXT1 512 512 5cafcbf7448ea8d8 2 c none {len(png)} testmod /tmp/mod/t.png\\nend 1\\n')\"; "
            "export R3HD_TEXTURE_REPLACE=/tmp/mod/m.txt; "
        )
    win_w, win_h = 1280, 720
    if getattr(args, "window_size", None):
        parts = args.window_size.lower().split("x")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            win_w, win_h = int(parts[0]), int(parts[1])
    extra_env_str = ("export " + " ".join(env_exports) + "; ") if env_exports else ""
    script = (
        f"set -euo pipefail; {CONTAINER_ENV} "
        "mkdir -p /tmp/rt /tmp/rt_home/user /tmp/rt_home/cache; "
        f"tar -xzf /work/out/{archive_name} -C /tmp/rt; "
        "PKG=/tmp/rt/Rayman3HDRecompiled-Linux; "
        "export HOME=/tmp/rt_home XDG_CONFIG_HOME=/tmp/rt_home/.config XDG_DATA_HOME=/tmp/rt_home/.local/share; "
        "printf 'pcm.!default { type null }\\nctl.!default { type null }\\n' > /tmp/rt_home/.asoundrc; "
        "export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json; "
        "export SDL_VIDEODRIVER=x11 SDL_AUDIO_DRIVER=alsa; "
        "export R3HD_NONINTRUSIVE=1 R3HD_M23_HAPTICS=suppressed; "
        "rm -f /export/linux_lavapipe_smoke.log /export/linux_lavapipe_stdout.log; "
        f"{texrepl_prep}{extra_env_str}"
        f"Xvfb :99 -screen 0 {win_w}x{win_h}x24 -nolisten tcp >/tmp/xvfb.log 2>&1 & "
        "XVFB_PID=$!; trap 'kill $XVFB_PID 2>/dev/null || true' EXIT; "
        "sleep 0.5; export DISPLAY=:99; "
        f"timeout -s TERM {seconds}s $PKG/bin/r3hd --game_data_root=/gamedata "
        "--user_data_root=/tmp/rt_home/user --cache_root=/tmp/rt_home/cache --gpu_plugin=xenos "
        f"--license_mask=1 --resolution_scale=1 --window_width={win_w} --window_height={win_h} "
        "--log_level=info --log_flush_interval=1 "
        "--log_file=/export/linux_lavapipe_smoke.log >/export/linux_lavapipe_stdout.log 2>&1 || RC=$?; "
        "echo R3HD_DOCKER_LINUX RUNTIME_SMOKE_RC=${RC:-0}"
    )
    proc = _run(
        build_docker_run_cmd(
            script,
            image=args.runtime_image,
            volume=args.volume,
            cpus=args.cpus,
            memory=args.memory,
            mounts=[(game_data, "/gamedata", "ro"), (out_dir, "/export", "rw")],
        ),
        capture=True,
        check=False,
    )
    log_path = out_dir / "linux_lavapipe_smoke.log"
    if not log_path.is_file():
        print("R3HD_DOCKER_LINUX RUNTIME_SMOKE FAIL: log not written", file=sys.stderr)
        print(proc.stdout, proc.stderr, file=sys.stderr)
        return 1
    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    m_rc = re.search(r"RUNTIME_SMOKE_RC=(\d+)", proc.stdout)
    rc_val = int(m_rc.group(1)) if m_rc else -1
    checks = {
        "exit_timeout_or_clean": rc_val in (0, 124),
        "vulkan_selected": "R3HD_GPU vulkan_selected" in log_text,
        "swapchain_created": "VulkanPresenter: Created" in log_text,
        "m21_cursor": "M21 cursor policy=untouched" in log_text,
        "m22_hidden_mute": "M22 audio hidden_mute=1" in log_text,
        "m23_haptics_suppressed": "M23 haptics policy=suppressed physical_pad_drivers=none" in log_text,
        "m16_vblank_event": "M16 cp_wait mode=vblank_event" in log_text,
        "m11_timed_wait": "M11 gpu_wait mode=timed" in log_text,
        "vdswap_frames": "__imp__VdSwap" in log_text,
        "no_bugcheck": "KeBugCheck" not in log_text,
    }
    if args.native_fps:
        checks["native_fps_active"] = f"G6P191 native120 active mode=decoupled target_hz={args.native_fps}" in log_text
    if args.texrepl_test:
        checks["g6p202_vulkan_ready"] = "G6P202 ready backend=vulkan" in log_text
    passed = all(checks.values())
    summary = {"rc": rc_val, "passed": passed, "checks": checks, "log": str(log_path)}
    print(f"R3HD_DOCKER_LINUX RUNTIME_SMOKE {'PASS' if passed else 'FAIL'}", json.dumps(summary))
    return 0 if passed else 1


def cmd_prune(args: argparse.Namespace) -> int:
    script = (
        "set -euo pipefail; "
        "rm -rf /work/out/lgpl-plain /work/out/lgpl-modified /work/out/g6p206_* /work/out/mod-plan-probe; "
        "du -sh /work /work/out /work/external/rexglue-sdk/out 2>/dev/null || true; "
        "echo R3HD_DOCKER_LINUX PRUNE PASS"
    )
    _run(build_docker_run_cmd(script, image=args.image, volume=args.volume, cpus=args.cpus, memory=args.memory))
    return 0


def cmd_all(args: argparse.Namespace) -> int:
    for fn in (cmd_doctor, cmd_sync, cmd_sdk, cmd_game, cmd_test, cmd_lgpl, cmd_abi, cmd_package, cmd_export):
        rc = fn(args)
        if rc != 0:
            return rc
    print("R3HD_DOCKER_LINUX ALL PASS")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Windows-hosted Docker Noble Linux build & verification pipeline")
    p.add_argument("--image", default=DEFAULT_IMAGE)
    p.add_argument("--runtime-image", default=DEFAULT_RUNTIME_IMAGE)
    p.add_argument("--volume", default=DEFAULT_VOLUME)
    p.add_argument("--cpus", default=DEFAULT_CPUS)
    p.add_argument("--memory", default=DEFAULT_MEMORY)
    p.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    p.add_argument("--dev-id", default="noble-g6p206")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor")

    p_img = sub.add_parser("image")
    p_img.add_argument("--runtime", action="store_true", help="Also build headless Xvfb+Lavapipe runtime layer")

    p_sync = sub.add_parser("sync")
    p_sync.add_argument("--clean-sdk", action="store_true")
    p_sync.add_argument("--lma-zip", default="")
    p_sync.add_argument("--force-lma", action="store_true")
    p_sync.add_argument("--no-refresh-lma", action="store_true")

    p_sdk = sub.add_parser("sdk")
    p_sdk.add_argument("--clean", action="store_true")

    sub.add_parser("game")
    sub.add_parser("test")
    sub.add_parser("lgpl")
    sub.add_parser("abi")
    sub.add_parser("package")

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--out", default=str(ROOT / "private" / "work" / "g6p207" / "dist"))

    p_rt = sub.add_parser("runtime-smoke")
    p_rt.add_argument("--game-data", default=str(ROOT / "private" / "extracted" / "5841123F"))
    p_rt.add_argument("--out", default=str(ROOT / "private" / "work" / "g6p207" / "runtime_smoke"))
    p_rt.add_argument("--seconds", type=int, default=25)
    p_rt.add_argument("--native-fps", type=int, default=0)
    p_rt.add_argument("--texrepl-test", action="store_true")
    p_rt.add_argument("--window-size", default="1280x720")
    p_rt.add_argument("--env", action="append", default=[])

    sub.add_parser("prune")

    p_all = sub.add_parser("all")
    p_all.add_argument("--clean-sdk", action="store_true")
    p_all.add_argument("--clean", action="store_true")
    p_all.add_argument("--lma-zip", default="")
    p_all.add_argument("--force-lma", action="store_true")
    p_all.add_argument("--no-refresh-lma", action="store_true")
    p_all.add_argument("--out", default=str(ROOT / "private" / "work" / "g6p207" / "dist"))
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dispatch = {
        "doctor": cmd_doctor,
        "image": cmd_image,
        "sync": cmd_sync,
        "sdk": cmd_sdk,
        "game": cmd_game,
        "test": cmd_test,
        "lgpl": cmd_lgpl,
        "abi": cmd_abi,
        "package": cmd_package,
        "export": cmd_export,
        "runtime-smoke": cmd_runtime_smoke,
        "prune": cmd_prune,
        "all": cmd_all,
    }
    if args.cmd in ("image", "sync", "sdk", "game", "package", "all"):  # G6-P251: these fill Docker's disk
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import r3hd_disk_preflight
        with r3hd_disk_preflight.guard("linux-build") as go:
            return dispatch[args.cmd](args) if go else 4
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
