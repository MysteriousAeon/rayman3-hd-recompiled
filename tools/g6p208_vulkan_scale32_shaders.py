#!/usr/bin/env python3
"""G6-P208 (D-435): Build the 3:2 (1.5x) Vulkan SPIR-V shader variants from pinned public Xenia source; G6-P304: also the 1:2 (0.5x) ones.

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
    ("host_depth_store_1xmsaa_scaled32_cs", "host_depth_store_1xmsaa_scaled32.cs.xesl"),
    ("host_depth_store_2xmsaa_scaled32_cs", "host_depth_store_2xmsaa_scaled32.cs.xesl"),
    ("host_depth_store_4xmsaa_scaled32_cs", "host_depth_store_4xmsaa_scaled32.cs.xesl"),
]

# G6-P304 (D-531): the same six at 1:2 (640x360). Two by two guest units become one host unit instead of three by three; every extent the
# 3:2 path admits (even edges, resolves of 16 x 8 guest pixels) is whole here too. (file, what 3:2 says, what 1:2 says, how often).
HALF_TARGETS = [(sym.replace("_scaled32", "_scaled12"), xesl) for sym, xesl in TARGETS]
HALF_EDITS = [
    ("texture_address.xesli", "uint2_xe group = uint2_xe(x_subunits, p.y) / 3u;", "uint2_xe group = uint2_xe(x_subunits, p.y);", 1),
    ("texture_address.xesli", "uint2_xe group_subunit = uint2_xe(x_subunits, p.y) - group * 3u;", "uint2_xe group_subunit = uint2_xe(0u, 0u);", 1),
    ("texture_address.xesli", "return (group_guest_address >> 2u) * 9u +", "return (group_guest_address >> 2u) +", 1),
    ("edram.xesli", "uint2_xe tile_size_at_32bpp = uint2_xe(120u, 24u);", "uint2_xe tile_size_at_32bpp = uint2_xe(40u, 8u);", 1),
    # the half-pixel offset is a quarter of a host pixel: every column and row stays covered
    ("resolve.xesli", "uint_x2_xe((edram_info & (1u << 29u)) != 0u ? 1u : 0u);", "uint_x2_xe(0u);", 1),
    ("resolve.xesli", "         3u) >> 1u;", "         1u) >> 1u;", 1),
    ("resolve.xesli", "((1u << 11u) - 1u)) * 3u) >> 1u;", "((1u << 11u) - 1u)) * 1u) >> 1u;", 1),
    ("resolve.xesli", "           3u) >> 1u;", "           1u) >> 1u;", 1),
    ("host_depth_store_scaled32.xesli", "& 0x3FFu) * 12u;", "& 0x3FFu) * 4u;", 1),
    ("host_depth_store_scaled32.xesli", "XeHostDepthStoreRectUnscaledWidthDiv8(rect_constant) * 12u;",
     "XeHostDepthStoreRectUnscaledWidthDiv8(rect_constant) * 4u;", 1),
    ("host_depth_store_scaled32.xesli", "uint2_xe tile_size_at_32bpp = uint2_xe(120u, 24u);", "uint2_xe tile_size_at_32bpp = uint2_xe(40u, 8u);", 1),
    ("host_depth_store_scaled32.xesli", "return tile_index * (120u * 24u) +", "return tile_index * (40u * 8u) +", 1),
    ("host_depth_store_scaled32.xesli", "(rt_sample_index.y * 120u + rt_sample_index.x);", "(rt_sample_index.y * 40u + rt_sample_index.x);", 1),
]

# G6-P215: Exact 3:2 (1.5x) Vulkan host_depth_store compute shaders (1x/2x/4x MSAA).
# Needed on GPUs where VK_FORMAT_D24_UNORM_S8_UINT is unsupported (e.g. AMD RADV / Steam Deck),
# which makes IsHostDepthEncodingDifferent(kD24S8) == true and invokes host_depth_store during
# EDRAM ownership transfers. At 3:2, a 32bpp EDRAM tile is 120x24 host samples and every 8-pixel
# guest transfer rectangle maps to 12 host pixels (exact multiple of 4 samples = 1 uint4 per thread;
# 16x4 workgroup = 64x4 host samples).
G6P215_EXTRA_XESL = {
    "host_depth_store_scaled32.xesli": """\
#ifndef R3HD_G6P215_HOST_DEPTH_STORE_SCALED32_XESLI_
#define R3HD_G6P215_HOST_DEPTH_STORE_SCALED32_XESLI_

#include "edram.xesli"
#include "host_depth_store.xesli"

uint2_xe XeHostDepthStoreRectOriginHost32(uint rect_constant) {
  return ((uint_x2_xe(rect_constant) >> uint2_xe(0u, 10u)) & 0x3FFu) * 12u;
}

uint XeHostDepthStoreRectWidthHost32(uint rect_constant) {
  return XeHostDepthStoreRectUnscaledWidthDiv8(rect_constant) * 12u;
}

uint XeEdramOffsetInts32(uint2_xe pixel_index, uint pitch_tiles,
                         uint msaa_samples, uint pixel_sample_index) {
  uint2_xe rt_sample_index =
      pixel_index <<
      uint2_xe(greater_than_equal_xe(
          uint_x2_xe(msaa_samples),
          uint2_xe(kXenosMsaaSamples_4X, kXenosMsaaSamples_2X)));
  rt_sample_index += (uint_x2_xe(pixel_sample_index) >> uint2_xe(1u, 0u)) & 1u;
  uint2_xe tile_size_at_32bpp = uint2_xe(120u, 24u);
  uint2_xe tile_offset_xy = rt_sample_index / tile_size_at_32bpp;
  uint tile_index = tile_offset_xy.y * pitch_tiles + tile_offset_xy.x;
  rt_sample_index -= tile_offset_xy * tile_size_at_32bpp;
  return tile_index * (120u * 24u) +
         (rt_sample_index.y * 120u + rt_sample_index.x);
}

#endif  // R3HD_G6P215_HOST_DEPTH_STORE_SCALED32_XESLI_
""",
    "host_depth_store_1xmsaa_scaled32.cs.xesl": """\
#include "host_depth_store_scaled32.xesli"

array_buffer_wo_declare_xe(uint4_xe, xe_host_depth_store_dest, set=0, binding=0,
                           u0, space0)
#define LOCAL_SIZE_X_XE 16
#define LOCAL_SIZE_Y_XE 4
#define LOCAL_SIZE_Z_XE 1
entry_bindings_begin_compute_xe
  XE_HOST_DEPTH_STORE_PUSH_CONSTANTS_BINDING
  entry_binding_next_xe
  array_buffer_wo_binding_xe(uint4_xe, xe_host_depth_store_dest, buffer(1))
  entry_binding_next_xe
  texture_xe(texture_2d_xe, xe_host_depth_store_source, set=1, binding=0, t0,
             space0, texture(0))
entry_bindings_end_inputs_begin_compute_xe
  entry_in_global_thread_id_xe
entry_inputs_end_code_begin_compute_xe
{
  uint rect_constant = push_const_xe(xe_host_depth_store_rectangle);
  uint rt_constant = push_const_xe(xe_host_depth_store_render_target);
  dont_flatten_xe
  if ((in_global_thread_id_xe.x << 2u) >=
      XeHostDepthStoreRectWidthHost32(rect_constant)) {
    return;
  }
  int2_xe pixel_index = int2_xe(
      XeHostDepthStoreRectOriginHost32(rect_constant) +
      uint2_xe(in_global_thread_id_xe.x << 2u, in_global_thread_id_xe.y));
  uint edram_address_int4s =
      XeEdramOffsetInts32(uint2_xe(pixel_index),
                          XeHostDepthStoreRTPitchTiles(rt_constant),
                          kXenosMsaaSamples_1X, 0u) >> 2u;
  array_buffer_store_xe(
      xe_host_depth_store_dest, edram_address_int4s,
      float_bits_to_uint_xe(float4_xe(
          texel_fetch_2d_xe(xe_host_depth_store_source, pixel_index, 0).r,
          texel_fetch_2d_xe(xe_host_depth_store_source,
                            pixel_index + int2_xe(1, 0), 0).r,
          texel_fetch_2d_xe(xe_host_depth_store_source,
                            pixel_index + int2_xe(2, 0), 0).r,
          texel_fetch_2d_xe(xe_host_depth_store_source,
                            pixel_index + int2_xe(3, 0), 0).r)));
}
entry_code_end_compute_xe
""",
    "host_depth_store_2xmsaa_scaled32.cs.xesl": """\
#include "host_depth_store_scaled32.xesli"

array_buffer_wo_declare_xe(uint4_xe, xe_host_depth_store_dest, set=0, binding=0,
                           u0, space0)
#define LOCAL_SIZE_X_XE 16
#define LOCAL_SIZE_Y_XE 4
#define LOCAL_SIZE_Z_XE 1
entry_bindings_begin_compute_xe
  XE_HOST_DEPTH_STORE_PUSH_CONSTANTS_BINDING
  entry_binding_next_xe
  array_buffer_wo_binding_xe(uint4_xe, xe_host_depth_store_dest, buffer(1))
  entry_binding_next_xe
  texture_xe(texture_2d_ms_xe, xe_host_depth_store_source, set=1, binding=0,
             t0, space0, texture(0))
entry_bindings_end_inputs_begin_compute_xe
  entry_in_global_thread_id_xe
entry_inputs_end_code_begin_compute_xe
{
  uint rect_constant = push_const_xe(xe_host_depth_store_rectangle);
  uint rt_constant = push_const_xe(xe_host_depth_store_render_target);
  dont_flatten_xe
  if ((in_global_thread_id_xe.x << 2u) >=
      XeHostDepthStoreRectWidthHost32(rect_constant)) {
    return;
  }
  int2_xe pixel_index = int2_xe(
      XeHostDepthStoreRectOriginHost32(rect_constant) +
      uint2_xe(in_global_thread_id_xe.x << 2u, in_global_thread_id_xe.y >> 1u));
  uint dest_sample_index = in_global_thread_id_xe.y & 1u;
  uint edram_address_int4s =
      XeEdramOffsetInts32(uint2_xe(pixel_index),
                          XeHostDepthStoreRTPitchTiles(rt_constant),
                          kXenosMsaaSamples_2X, dest_sample_index) >> 2u;
  int source_sample_index =
      XeHostDepthStoreRTMsaa2xSupported(rt_constant)
          ? (bool(dest_sample_index) ? 0 : 1)
          : (bool(dest_sample_index) ? 3 : 0);
  array_buffer_store_xe(
      xe_host_depth_store_dest, edram_address_int4s,
      float_bits_to_uint_xe(float4_xe(
          texel_fetch_2d_ms_xe(xe_host_depth_store_source, pixel_index,
                               source_sample_index).r,
          texel_fetch_2d_ms_xe(xe_host_depth_store_source,
                               pixel_index + int2_xe(1, 0),
                               source_sample_index).r,
          texel_fetch_2d_ms_xe(xe_host_depth_store_source,
                               pixel_index + int2_xe(2, 0),
                               source_sample_index).r,
          texel_fetch_2d_ms_xe(xe_host_depth_store_source,
                               pixel_index + int2_xe(3, 0),
                               source_sample_index).r)));
}
entry_code_end_compute_xe
""",
    "host_depth_store_4xmsaa_scaled32.cs.xesl": """\
#include "host_depth_store_scaled32.xesli"

array_buffer_wo_declare_xe(uint4_xe, xe_host_depth_store_dest, set=0, binding=0,
                           u0, space0)
#define LOCAL_SIZE_X_XE 16
#define LOCAL_SIZE_Y_XE 4
#define LOCAL_SIZE_Z_XE 1
entry_bindings_begin_compute_xe
  XE_HOST_DEPTH_STORE_PUSH_CONSTANTS_BINDING
  entry_binding_next_xe
  array_buffer_wo_binding_xe(uint4_xe, xe_host_depth_store_dest, buffer(1))
  entry_binding_next_xe
  texture_xe(texture_2d_ms_xe, xe_host_depth_store_source, set=1, binding=0,
             t0, space0, texture(0))
entry_bindings_end_inputs_begin_compute_xe
  entry_in_global_thread_id_xe
entry_inputs_end_code_begin_compute_xe
{
  uint rect_constant = push_const_xe(xe_host_depth_store_rectangle);
  uint rt_constant = push_const_xe(xe_host_depth_store_render_target);
  dont_flatten_xe
  if ((in_global_thread_id_xe.x << 1u) >=
      XeHostDepthStoreRectWidthHost32(rect_constant)) {
    return;
  }
  int2_xe pixel_index = int2_xe(
      XeHostDepthStoreRectOriginHost32(rect_constant) +
      uint2_xe(in_global_thread_id_xe.x << 1u, in_global_thread_id_xe.y >> 1u));
  uint edram_address_int4s =
      XeEdramOffsetInts32(
          uint2_xe(uint(pixel_index.x) << 1u,
                   (uint(pixel_index.y) << 1u) | (in_global_thread_id_xe.y & 1u)),
          XeHostDepthStoreRTPitchTiles(rt_constant),
          kXenosMsaaSamples_1X, 0u) >> 2u;
  int source_sample_left = int((in_global_thread_id_xe.y & 1u) << 1u);
  int source_sample_right = source_sample_left + 1;
  array_buffer_store_xe(
      xe_host_depth_store_dest, edram_address_int4s,
      float_bits_to_uint_xe(float4_xe(
          texel_fetch_2d_ms_xe(xe_host_depth_store_source, pixel_index,
                               source_sample_left).r,
          texel_fetch_2d_ms_xe(xe_host_depth_store_source, pixel_index,
                               source_sample_right).r,
          texel_fetch_2d_ms_xe(xe_host_depth_store_source,
                               pixel_index + int2_xe(1, 0),
                               source_sample_left).r,
          texel_fetch_2d_ms_xe(xe_host_depth_store_source,
                               pixel_index + int2_xe(1, 0),
                               source_sample_right).r)));
}
entry_code_end_compute_xe
""",
}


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

    for rel, body in G6P215_EXTRA_XESL.items():
        (dst_gpu / rel).write_text(body, encoding="utf-8", newline="\n")

    return dst_gpu


def _halve(gpu_dir: Path) -> None:
    for rel, old, new, count in HALF_EDITS:
        p = gpu_dir / rel
        text = p.read_text(encoding="utf-8")
        found = sum(line == old for line in text.split("\n")) if old.startswith("     ") else text.count(old)
        if found != count:
            raise RuntimeError(f"1:2 edit failed for {rel}: {old!r} found {found} times")
        if old.startswith("     "):   # a whole line: the shorter one is also the end of the longer one
            text = "\n".join(new if line == old else line for line in text.split("\n"))
        else:
            text = text.replace(old, new)
        p.write_text(text, encoding="utf-8", newline="\n")


def compile_spirv_variants(src_root: Path, glslang: Path) -> dict:
    if not glslang.is_file():
        raise RuntimeError(f"Pinned glslangValidator not found: {glslang}")
    out: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        gpu_dir = _prepare_xesl_tree(src_root, tdp)
        for sym, xesl_name in TARGETS + HALF_TARGETS:
            if sym == HALF_TARGETS[0][0]:
                _halve(gpu_dir)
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
                f"// G6-P208 (D-435): {'3:2 (1.5x)' if 'scaled32' in sym else '1:2 (0.5x, G6-P304)'} Vulkan SPIR-V shader built from pinned Xenia 0b2ffa314.",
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
        for sym, _ in TARGETS + HALF_TARGETS:
            hpath = dst_dir / f"{sym}.h"
            if not hpath.is_file() or _sha256_bytes(hpath.read_bytes()) != manifest["shaders"][sym]["header_sha256"]:
                all_ok = False
                break
        if all_ok:
            return []

    res = compile_spirv_variants(src_root, glslang)
    changed = []
    for sym, _ in TARGETS + HALF_TARGETS:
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
