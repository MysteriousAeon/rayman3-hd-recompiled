#!/usr/bin/env python3
"""G6-P242: compiles tools/g6p242_msaa.hlsl with the Windows SDK's FXC and g6p242_msaa_vk.glsl with the pinned glslang, and writes r3hd_msaa_shaders.h.
Run by hand after a change of the source; the regression refuses a stale file. --check compiles again and compares."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from g6p209_framegen_vulkan_shader_build import find_glslang  # noqa: E402

FXC = Path(r"C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64\fxc.exe")
PROGRAMS = {"kFullScreenVs": ("vs_5_0", "vs_main", None), "kLoadPs": ("ps_5_0", "ps_main", "LOAD"), "kStorePs": ("ps_5_0", "ps_main", "STORE"),
            "kMarkPs": ("ps_5_0", "mark_main", "MARK"),
            "kBlendPs": ("ps_5_0", "blend_main", "BLEND")}


SPIRV = {"kVkVertex": ("vert", "VERTEX"), "kVkLoad": ("frag", "LOAD"), "kVkStore": ("frag", "STORE"), "kVkMark": ("frag", "MARK"),
         "kVkBlend": ("frag", "BLEND")}


TARGET = TOOLS / "r3hd_msaa_shaders.h"


def source_lines() -> list[str]:
    """Which sources the header was made from; the regression compares these without a compiler."""
    return [f"// {name} sha256 {hashlib.sha256((TOOLS / name).read_bytes().replace(bytes((13, 10)), bytes((10,)))).hexdigest()}"
            for name in ("g6p242_msaa.hlsl", "g6p242_msaa_vk.glsl")]


def array(kind: str, name: str, items: list[str], per_line: int) -> str:
    rows = [", ".join(items[i:i + per_line]) for i in range(0, len(items), per_line)]
    return f"inline constexpr {kind} {name}[] = {{\n    " + ",\n    ".join(rows) + "};"


def build() -> str:
    out = ["// G6-P242: compiled shaders of rex/r3hd_msaa.h. Made by tools/g6p242_msaa_shader_build.py; do not edit.", *source_lines(),
           "#pragma once", "#include <cstdint>", "", "namespace r3hd_msaa {"]
    with tempfile.TemporaryDirectory(prefix="g6p242_") as folder:
        source = {}
        for name in ("g6p242_msaa.hlsl", "g6p242_msaa_vk.glsl"):
            source[name] = Path(folder) / name
            source[name].write_bytes((TOOLS / name).read_bytes().replace(b"\r\n", b"\n"))
        obj = Path(folder) / "code"
        for name, (profile, entry, define) in PROGRAMS.items():
            command = [str(FXC), "/nologo", "/O3", "/Qstrip_debug", "/Qstrip_reflect", "/T", profile, "/E", entry, "/Fo", str(obj)]
            subprocess.run(command + (["/D", f"{define}=1"] if define else []) + [str(source["g6p242_msaa.hlsl"])], check=True, capture_output=True)
            out.append(array("uint8_t", name, [f"0x{b:02X}" for b in obj.read_bytes()], 20))
        for name, (stage, define) in SPIRV.items():
            subprocess.run([str(find_glslang()), "-V", "--target-env", "vulkan1.0", "-S", stage, f"-D{define}=1",
                            str(source["g6p242_msaa_vk.glsl"]), "-o", str(obj)], check=True, capture_output=True)
            code = obj.read_bytes()
            out.append(array("uint32_t", name, [f"0x{int.from_bytes(code[i:i + 4], 'little'):08X}" for i in range(0, len(code), 4)], 10))
    return "\n".join([*out, "}  // namespace r3hd_msaa", ""])


def main() -> int:
    data = build()
    if "--check" in sys.argv:
        same = TARGET.read_text(encoding="utf-8").replace("\r\n", "\n") == data
        print("G6-P242 shaders", "unchanged" if same else "DIFFERENT")
        return 0 if same else 1
    TARGET.write_bytes(data.encode())
    print("written", TARGET)
    return 0


if __name__ == "__main__":
    sys.exit(main())
