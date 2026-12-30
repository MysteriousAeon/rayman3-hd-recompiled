#!/usr/bin/env python3
"""G6-P245: compiles tools/g6p245_hud_mask.hlsl (FXC) into r3hd_hud_mask_shaders.h. The Vulkan renderer compiles its text in
r3hd_hud_mask.h itself, as it does its other small shaders. Run by hand after a change of the source; the regression refuses a stale file. --check compiles again and compares."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from g6p242_msaa_shader_build import FXC, array  # noqa: E402

SOURCES = ("g6p245_hud_mask.hlsl",)
TARGET = TOOLS / "r3hd_hud_mask_shaders.h"


def source_lines() -> list[str]:
    """Which sources the header was made from; the regression compares these without a compiler."""
    return [f"// {name} sha256 {hashlib.sha256((TOOLS / name).read_bytes().replace(bytes((13, 10)), bytes((10,)))).hexdigest()}"
            for name in SOURCES]


def build() -> str:
    out = ["// G6-P245: compiled shaders of rex/r3hd_hud_mask.h. Made by tools/g6p245_hud_mask_shader_build.py; do not edit.", *source_lines(),
           "#pragma once", "#include <cstdint>", "", "namespace r3hd_hud_mask {"]
    with tempfile.TemporaryDirectory(prefix="g6p245_") as folder:
        for name in SOURCES:
            (Path(folder) / name).write_bytes((TOOLS / name).read_bytes().replace(b"\r\n", b"\n"))
        code = Path(folder) / "code"
        subprocess.run([str(FXC), "/nologo", "/O3", "/Qstrip_debug", "/Qstrip_reflect", "/T", "cs_5_1", "/E", "main", "/Fo", str(code),
                        str(Path(folder) / SOURCES[0])], check=True, capture_output=True)
        out.append(array("uint8_t", "kGammaTableCs", [f"0x{b:02X}" for b in code.read_bytes()], 20))
    return "\n".join([*out, "}  // namespace r3hd_hud_mask", ""])


def main() -> int:
    data = build()
    if "--check" in sys.argv:
        same = TARGET.read_text(encoding="utf-8").replace("\r\n", "\n") == data
        print("G6-P245 shaders", "unchanged" if same else "DIFFERENT")
        return 0 if same else 1
    TARGET.write_bytes(data.encode())
    print("written", TARGET)
    return 0


if __name__ == "__main__":
    sys.exit(main())
