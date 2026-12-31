#!/usr/bin/env python3
"""The renderer's own shaders for the PS4, as C files. The game's shaders are not among them; those come from the pack that
tools/native_renderer/make_shader_pack.py --target ps4 makes from the user's own copy.

usage: make_shaders.py --dxc DXC --external FOLDER --out FOLDER [--common]

--external is the folder with smaa/ (tools/native_renderer/fetch.py). The list and the options are those of
tools/native_renderer/native_renderer.cmake, which builds the same shaders for Windows and Linux. Two things differ on the
PS4: tools/native_renderer/ps4 goes before the common headers, and R3_PRESENT_TABLE_IN_SET is defined. --common leaves both
out; the result is then the same as that of CMake (a test uses it).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
RENDERER = ROOT / "tools/native_renderer"
OPTIONS = ["-spirv", "-fspv-target-env=vulkan1.0", "-fvk-use-dx-layout"]  # PLUME_DXC_SPV_OPTS
PROFILE = {"vertex": ["-fvk-invert-y", "-T", "vs_6_0"], "pixel": ["-T", "ps_6_0"], "compute": ["-T", "cs_6_0"]}


def shaders(text):
    """[(kind, file, name, entry)] from native_renderer.cmake, without the parts for Windows."""
    text = re.sub(r"^\s*#.*$", "", text, flags=re.M)
    text = re.sub(r"^if \(WIN32\)\n(.*?)^(?:else \(\)\n(.*?)^)?endif \(\)\n", lambda m: m.group(2) or "", text, flags=re.M | re.S)
    call = re.compile(r'plume_compile_(vertex|pixel|compute)_shader\(r3hd "\$\{R3NR_HLSL\}/(\S+)" (\S+) (\S+)\)')
    out = []

    def take(part, name=None):
        for kind, file, target, entry in call.findall(part):
            if name:
                target, entry = target.replace("${NAME}", name), entry.replace("${NAME}", name)
            if "${" in target + entry:
                raise SystemExit(f"make_shaders: cannot read {target} in native_renderer.cmake")
            out.append((kind, file, target, entry))
    at = 0
    for m in re.finditer(r"^foreach \(NAME ([^)]*)\)\n(.*?)^endforeach \(\)\n", text, re.M | re.S):
        take(text[at:m.start()])
        for name in m.group(1).split():
            take(m.group(2), name)
        at = m.end()
    take(text[at:])
    if text.count("plume_compile_") - text.count("function (plume_compile_") - text.count("_plume_compile_shader(") != \
            len(call.findall(text)):
        raise SystemExit("make_shaders: native_renderer.cmake has a shader that this script does not understand")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dxc", type=Path, required=True)
    ap.add_argument("--external", type=Path, default=ROOT / "external")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--common", action="store_true")
    a = ap.parse_args()
    if not (a.external / "smaa/SMAA.hlsl").is_file():
        raise SystemExit(f"make_shaders: no smaa/SMAA.hlsl in {a.external}; run tools/native_renderer/fetch.py")
    todo = shaders((RENDERER / "native_renderer.cmake").read_text(encoding="utf-8"))
    names = [t[2] for t in todo]
    wanted = set(re.findall(r'"shaders/(\w+)\.hlsl\.spirv\.h"', (RENDERER / "src/own_shaders.h").read_text(encoding="utf-8")))
    if len(set(names)) != len(names) or set(names) != wanted:
        raise SystemExit(f"make_shaders: native_renderer.cmake and own_shaders.h differ: {sorted(set(names) ^ wanted)}")
    port = [] if a.common else [f"-I{RENDERER / 'ps4'}", "-DR3_PRESENT_TABLE_IN_SET"]
    folder = a.out / "shaders"
    folder.mkdir(parents=True, exist_ok=True)

    def one(item):
        kind, file, name, entry = item
        with tempfile.TemporaryDirectory() as t:
            spirv = Path(t) / "s"
            r = subprocess.run([str(a.dxc), *port, f"-I{RENDERER}", f"-I{a.external}", "-E", entry, *PROFILE[kind], *OPTIONS,
                                "-Fo", str(spirv), str(RENDERER / "shaders" / file)], capture_output=True, text=True)
            if r.returncode or not spirv.is_file():
                raise SystemExit(f"make_shaders: {name}\n{r.stdout}{r.stderr}")
            data = spirv.read_bytes()
        symbol = f"extern const unsigned char {name}BlobSPIRV[{len(data)}];"
        header = f'#pragma once\n#include <stddef.h>\n#ifdef __cplusplus\nextern "C" {{\n#endif\n{symbol}\n#ifdef __cplusplus\n}}\n#endif\n'
        code = f'#include "{name}.hlsl.spirv.h"\n{symbol[7:-1]} = {{{",".join(map(str, data))}}};\n'
        for suffix, text in ((".h", header), (".c", code)):
            path = folder / f"{name}.hlsl.spirv{suffix}"
            if not path.is_file() or path.read_bytes() != text.encode():
                path.write_bytes(text.encode())
        return data
    with ThreadPoolExecutor(4) as pool:
        data = list(pool.map(one, todo))
    lines = "".join(f'    "${{CMAKE_CURRENT_LIST_DIR}}/shaders/{n}.hlsl.spirv.c"\n' for n in names)
    (a.out / "shaders.cmake").write_bytes(f"# Made by ports/ps4/tools/make_shaders.py\nset(R3NR_SHADER_SOURCES\n{lines})\n".encode())
    print(f"make_shaders: {len(names)} shaders, {sum(map(len, data))} bytes, {'common' if a.common else 'PS4'}")


if __name__ == "__main__":
    main()
