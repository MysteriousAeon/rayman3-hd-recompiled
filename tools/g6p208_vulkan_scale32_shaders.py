#!/usr/bin/env python3
"""G6-P208 (D-435): Build the three 3:2 (1.5x) Vulkan SPIR-V shader variants from pinned public Xenia source.

Reuses the exact XESL source edits from tools/g6p89_shader_build.py on Xenia 0b2ffa314 (BSD 3-clause)
and compiles them with the SDK's pinned glslangValidator (`-V -S comp -DSHADING_LANGUAGE_GLSL_XE=1`)
into src/graphics/shaders/vulkan_spirv/{resolve_fast_32bpp_1x2xmsaa,texture_load_32bpb,texture_load_depth_unorm}_scaled32_cs.h.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import g6p89_shader_build as g89  # noqa: E402

DEFAULT_SRC = Path(g89.DEFAULT_SRC)
DEFAULT_SDK = Path(g89.DEFAULT_SDK)


def find_glslang() -> Path:
    candidates = [
        ROOT / "private" / "work" / "g6p208" / "glslang_win" / "StandAlone" / "glslangValidator.exe",
        ROOT / "private" / "work" / "g6p208" / "glslang_linux" / "StandAlone" / "glslangValidator",
        Path("/work/out/glslang/StandAlone/glslangValidator"),
        Path("/usr/local/bin/glslangValidator"),
        Path("/usr/bin/glslangValidator"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    found = shutil.which("glslangValidator")
    if found:
        return Path(found)
    return candidates[0]


DEFAULT_GLSLANG = find_glslang()
MANIFEST_PATH = ROOT / "tools" / "g6p208_vulkan_scale32_manifest.py"
SPIRV_DIR_REL = Path("src") / "graphics" / "shaders" / "vulkan_spirv"

TARGETS = [
    ("resolve_fast_32bpp_1x2xmsaa_scaled32_cs", "resolve_fast_32bpp_1x2xmsaa_scaled32.cs.xesl"),
    ("texture_load_32bpb_scaled32_cs", "texture_load_32bpb_scaled32.cs.xesl"),
    ("texture_load_depth_unorm_scaled32_cs", "texture_load_depth_unorm_scaled32.cs.xesl"),
]


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _prepare_xesl_tree(src_root: Path, work_dir: Path) -> Path:
    sh_src = src_root / "src" / "xenia" / "gpu" / "shaders"
    ui_src = src_root / "src" / "xenia" / "ui" / "shaders"
    if not sh_src.is_dir():
        raise RuntimeError(f"Missing pinned Xenia shader source: {sh_src}")
    dst_gpu = work_dir / "src" / "xenia" / "gpu" / "shaders"
    dst_ui = work_dir / "src" / "xenia" / "ui" / "shaders"
    shutil.copytree(sh_src, dst_gpu)
    if ui_src.is_dir():
        shutil.copytree(ui_src, dst_ui)

    # Verify pristine hashes before applying g6p89_shader_build.EDITS
    for rel, expected in g89.PRISTINE.items():
        p = dst_gpu / rel
        actual = _sha256_bytes(p.read_bytes())
        if actual != expected:
            raise RuntimeError(f"Pristine hash mismatch for {rel}: expected {expected}, got {actual}")

    for rel, old, new in g89.EDITS:
        p = dst_gpu / rel
        text = p.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise RuntimeError(f"Edit failed for {rel}: expected 1 match, got {text.count(old)}")
        p.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")

    for rel, body in g89.NEW_FILES.items():
        (dst_gpu / rel).write_text(body, encoding="utf-8", newline="\n")

    return dst_gpu


def compile_spirv_variants(src_root: Path, glslang: Path) -> dict:
    if not glslang.is_file():
        raise RuntimeError(f"Pinned glslangValidator not found: {glslang}")
    out: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        gpu_dir = _prepare_xesl_tree(src_root, tdp)
        for sym, xesl_name in TARGETS:
            # Xenia's xb buildshaders prepends GLSL 460 + GL_GOOGLE_include_directive for Vulkan SPIR-V.
            wrapper = gpu_dir / f"{sym}_vk_wrap.comp"
            wrapper.write_text(
                "#version 460\n"
                "#extension GL_GOOGLE_include_directive : require\n"
                "#extension GL_EXT_control_flow_attributes : require\n"
                "#extension GL_EXT_samplerless_texture_functions : require\n"
                "#define SHADING_LANGUAGE_GLSL_XE 1\n"
                f'#include "{xesl_name}"\n',
                encoding="utf-8",
                newline="\n",
            )
            spv_bin = tdp / f"{sym}.spv"
            cmd = [
                str(glslang),
                "-V",
                "--target-env",
                "vulkan1.0",
                "-S",
                "comp",
                f"-I{gpu_dir}",
                f"-I{tdp / 'src'}",
                "-o",
                str(spv_bin),
                str(wrapper),
            ]
            p = subprocess.run(cmd, capture_output=True, text=True)
            if p.returncode != 0 or not spv_bin.is_file():
                raise RuntimeError(f"glslangValidator failed for {sym}:\n{p.stdout}\n{p.stderr}")
            raw = spv_bin.read_bytes()
            if len(raw) % 4 != 0 or raw[:4] != b"\x03\x02\x23\x07":
                raise RuntimeError(f"Invalid SPIR-V magic/size for {sym}: len={len(raw)} magic={raw[:4]!r}")
            words = [int.from_bytes(raw[i : i + 4], "little") for i in range(0, len(raw), 4)]
            lines = [
                f"// G6-P208 (D-435): 3:2 (1.5x) Vulkan SPIR-V shader built from pinned Xenia 0b2ffa314.",
                f"// Symbol: {sym}  Words: {len(words)}  SHA-256: {_sha256_bytes(raw)}",
                f"const uint32_t {sym}[] = {{",
            ]
            for i in range(0, len(words), 8):
                chunk = ", ".join(f"0x{w:08X}" for w in words[i : i + 8])
                lines.append(f"    {chunk},")
            lines.append("};")
            lines.append("")
            header_text = "\n".join(lines)
            out[sym] = {
                "words": len(words),
                "bytes": len(raw),
                "spv_sha256": _sha256_bytes(raw),
                "header_sha256": _sha256_bytes(header_text.encode("utf-8")),
                "header_text": header_text,
            }
    return out


def ensure(src_root: Path = DEFAULT_SRC, sdk_root: Path = DEFAULT_SDK, glslang: Path = DEFAULT_GLSLANG) -> list[str]:
    dst_dir = sdk_root / SPIRV_DIR_REL
    dst_dir.mkdir(parents=True, exist_ok=True)
    # If manifest exists and headers are already installed with matching hashes, skip recompiling.
    manifest = None
    if MANIFEST_PATH.is_file():
        ns: dict = {}
        exec(MANIFEST_PATH.read_text(encoding="utf-8"), ns)
        manifest = ns.get("MANIFEST")
    if manifest:
        all_ok = True
        for sym, _ in TARGETS:
            hpath = dst_dir / f"{sym}.h"
            if not hpath.is_file() or _sha256_bytes(hpath.read_bytes()) != manifest["shaders"][sym]["header_sha256"]:
                all_ok = False
                break
        if all_ok:
            return []

    res = compile_spirv_variants(src_root, glslang)
    changed = []
    for sym, _ in TARGETS:
        info = res[sym]
        if manifest and info["header_sha256"] != manifest["shaders"][sym]["header_sha256"]:
            raise RuntimeError(f"SPIR-V header hash mismatch for {sym}")
        hpath = dst_dir / f"{sym}.h"
        hpath.write_text(info["header_text"], encoding="utf-8", newline="\n")
        changed.append(sym)
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description="Build 3:2 Vulkan SPIR-V shaders from pinned Xenia source")
    ap.add_argument("cmd", choices=["build", "ensure"])
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    ap.add_argument("--sdk", type=Path, default=DEFAULT_SDK)
    ap.add_argument("--glslang", type=Path, default=DEFAULT_GLSLANG)
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()

    if args.cmd == "build":
        res = compile_spirv_variants(args.src, args.glslang)
        meta = {
            "source_revision": g89.SOURCE_REVISION,
            "shaders": {
                k: {
                    "words": v["words"],
                    "bytes": v["bytes"],
                    "spv_sha256": v["spv_sha256"],
                    "header_sha256": v["header_sha256"],
                }
                for k, v in res.items()
            },
        }
        if args.write_manifest:
            MANIFEST_PATH.write_text(
                '"""G6-P208: metadata manifest for 3:2 Vulkan SPIR-V shader headers (zero shader bytes)."""\n\n'
                f"MANIFEST = {json.dumps(meta, indent=2)}\n",
                encoding="utf-8",
                newline="\n",
            )
        dst_dir = args.sdk / SPIRV_DIR_REL
        dst_dir.mkdir(parents=True, exist_ok=True)
        for sym, info in res.items():
            (dst_dir / f"{sym}.h").write_text(info["header_text"], encoding="utf-8", newline="\n")
        print("G6P208_VULKAN_SCALE32_SHADERS PASS", json.dumps(meta))
        return 0

    changed = ensure(args.src, args.sdk, args.glslang)
    print("G6P208_VULKAN_SCALE32_SHADERS ENSURE OK", changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
