#!/usr/bin/env python3
"""G6-P216: Compile and run headless Vulkan GPU numerical verification for all 3
G6-P215 3:2 host_depth_store compute shaders (1x, native 2x, 2x-as-4x, 4x, and R3HD 640x360).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import g6p208_vulkan_scale32_shaders as vk_shaders  # noqa: E402

FILL_VS = """\
#version 450
void main() {
  vec2 p = vec2((gl_VertexIndex == 1) ? 3.0 : -1.0, (gl_VertexIndex == 2) ? 3.0 : -1.0);
  gl_Position = vec4(p, 0.5, 1.0);
}
"""

FILL_FS = """\
#version 450
void main() {
  uint x = uint(gl_FragCoord.x);
  uint y = uint(gl_FragCoord.y);
  uint s = uint(gl_SampleID);
  float d;
  if (x == 0u && y == 0u && s == 0u) {
    d = 0.0;
  } else if (x == 1u && y == 0u && s == 0u) {
    d = 1.0;
  } else if (x == 2u && y == 0u && s == 0u) {
    d = 0.5;
  } else if (x == 3u && y == 0u && s == 0u) {
    d = 1.0 / 16777216.0;
  } else {
    uint code = ((x * 73u + y * 151u + s * 19u) & 0xFFFEu) + 1u;
    d = float(code) / 65536.0;
  }
  gl_FragDepth = d;
}
"""


def _compile_spv_header(glslang: Path, src_text: str, stage: str, sym: str, out_dir: Path) -> Path:
    src = out_dir / f"{sym}.{stage}"
    spv = out_dir / f"{sym}.spv"
    hdr = out_dir / f"{sym}.h"
    src.write_text(src_text, encoding="utf-8", newline="\n")
    r = subprocess.run([str(glslang), "-V", "--target-env", "vulkan1.0", "-S", stage, "-o", str(spv), str(src)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"glslangValidator failed for {sym}:\n{r.stdout}\n{r.stderr}")
    raw = spv.read_bytes()
    words = [int.from_bytes(raw[i:i + 4], "little") for i in range(0, len(raw), 4)]
    lines = [f"static const uint32_t {sym}[] = {{"]
    for i in range(0, len(words), 8):
        lines.append("    " + ", ".join(f"0x{w:08X}" for w in words[i:i + 8]) + ",")
    lines.append("};")
    hdr.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return hdr


def main() -> int:
    work = ROOT / "private" / "work" / "g6p216" / "hds_test"
    work.mkdir(parents=True, exist_ok=True)
    glslang = vk_shaders.DEFAULT_GLSLANG
    if not glslang.is_file():
        print(f"FAIL: glslangValidator not found at {glslang}", file=sys.stderr)
        return 1
    _compile_spv_header(glslang, FILL_VS, "vert", "g6p215_test_fill_vs", work)
    _compile_spv_header(glslang, FILL_FS, "frag", "g6p215_test_fill_fs", work)

    spirv_dir = ROOT / "external" / "rexglue-sdk" / "src" / "graphics" / "shaders" / "vulkan_spirv"
    cpp = ROOT / "tools" / "g6p215_host_depth_store_vk_test.cpp"

    vk_inc = ROOT / "external" / "rexglue-sdk" / "thirdparty" / "vulkan-headers" / "include"

    if sys.platform == "win32":
        exe = work / "g6p215_host_depth_store_vk_test.exe"
        cmd = (
            f'call "{ROOT / "tools" / "devenv.bat"}" >nul 2>&1 && '
            f'clang++ -std=c++20 -O2 "{cpp}" '
            f'-I"{vk_inc}" -I"{spirv_dir}" -I"{work}" '
            f'-o "{exe}"'
        )
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout, r.stderr, file=sys.stderr)
            return 1
        run_r = subprocess.run([str(exe)], capture_output=True, text=True)
    else:
        exe = work / "g6p215_host_depth_store_vk_test"
        cc = shutil.which("clang++") or shutil.which("g++")
        r = subprocess.run([cc, "-std=c++20", "-O2", str(cpp), f"-I{vk_inc}", f"-I{spirv_dir}", f"-I{work}", "-ldl", "-o", str(exe)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout, r.stderr, file=sys.stderr)
            return 1
        run_r = subprocess.run([str(exe)], capture_output=True, text=True)

    print(run_r.stdout, end="")
    if run_r.stderr:
        print(run_r.stderr, file=sys.stderr, end="")
    return run_r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
