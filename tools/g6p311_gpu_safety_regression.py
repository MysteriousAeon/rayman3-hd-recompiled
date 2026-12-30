#!/usr/bin/env python3
"""G6-P311 (D-540, issue 26): the renderer never reads a shader constant outside c0..c255, and a start after one that
lost the graphics card turns on Windows' own records of what the card was doing.

1. The renderer's own translator (its built objects) translates a small shader made here, with c[10 + a0], and the
   result must compare the index with 256, use 0 for the read and 0 for the value otherwise. Red: the same objects built
   without the patch read CB[a0 + 10] directly.
2. The same rule stands in the Vulkan translator's source; both patches are in the chain.
3. A session that lost the card gives gpu_records for a week; other endings do not; play.ps1 hands it over and restores.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
SDK = Path(os.environ.get("R3HD_TEST_SDK", ROOT / "external" / "rexglue-sdk"))
sys.path.insert(0, str(TOOLS))
import r3hd_settings as rs  # noqa: E402

LIBS = ("fmt", "spdlog", "xxhash", "rexruntime", "disasm")
fails = []


def check(ok, what, detail=""):
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f": {str(detail)[-600:]}"))
    if not ok:
        fails.append(what)


def guarded(asm: str) -> bool:
    """Whether every constant read by a changing index is chosen by a comparison of that index with 256."""
    lines = asm.splitlines()
    reads = [(n, line) for n, line in enumerate(lines) if re.search(r"CB\d+\[\d+\]\[r\d+\.", line)]
    for n, line in reads:
        m = re.search(r"movc r(\d+)\.xyzw, r\1\.yyyy, CB\d+\[\d+\]\[r\1\.x( \+ 0)?\]\.xyzw, l\(0,\s*0,\s*0,\s*0\)", line)
        if not m or not re.search(rf"ult r{m[1]}\.y, r{m[1]}\.x, l\(256\)\s+and r{m[1]}\.x, r{m[1]}\.x, r{m[1]}\.y$", "\n".join(lines[n - 2:n])):
            return False
    return bool(reads)


def read(asm: str, a0: int):
    """What the first guarded read of the disassembly gives for this a0: the number of the constant, or None for zero. The four
    instructions are carried out as Direct3D defines them, with 32-bit numbers."""
    m = re.search(r"iadd r(\d+)\.x, \S+, l\((-?\d+)\)\s+ult r\1\.y, r\1\.x, l\((\d+)\)\s+and r\1\.x, r\1\.x, r\1\.y\s+movc r\1\.xyzw, r\1\.yyyy, CB", asm)
    if not m:
        raise ValueError("no guarded read found")
    x = (a0 + int(m[2])) & 0xFFFFFFFF
    y = 0xFFFFFFFF if x < int(m[3]) else 0
    return (x & y) if y else None


def translator():
    build = SDK / "out/build/win-amd64"
    objects = build / "src/graphics/CMakeFiles/rexgpu-xenos.dir/Release"
    clang = next((p for p in (Path(r"C:\Program Files\LLVM\bin\clang++.exe"),) if p.is_file()), None)
    if os.name != "nt" or clang is None or not (objects / "pipeline/shader/dxbc_translator.cpp.obj").is_file():
        print("skip the translator itself: no built Windows renderer here")
        return
    third = SDK / "thirdparty"
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "t.exe"
        libs = build.parents[1] / "win-amd64/Release"
        r = subprocess.run([str(clang), "-std=c++23", "-O1", "-march=x86-64-v2", "-fno-char8_t", "-w", "-DNOMINMAX", "-DWIN32_LEAN_AND_MEAN",
                            "-DREX_PLATFORM_WINDOWS=1", "-DREX_HAS_D3D12=1", "-DSPDLOG_COMPILED_LIB", "-DSPDLOG_FMT_EXTERNAL", "-D_DLL", "-D_MT",
                            "-Xclang", "--dependent-lib=msvcrt", *(f"-I{p}" for p in (SDK / "include", build / "include", third / "fmt/include",
                            third / "spdlog/include", third / "simde", third / "xxHash", third / "tomlplusplus/include")),
                            str(TOOLS / "g6p311_constant_range_test.cpp"), *map(str, sorted((objects / "pipeline/shader").glob("*.obj"))),
                            *(str(objects / f"{n}.cpp.obj") for n in ("format/ucode", "registers", "register_file", "flags", "util/draw")),
                            *(str(p) for p in [*libs.glob("*.lib"), *(SDK / "out/install/win-amd64/lib").glob("*.lib"), *(build / "lib").glob("*.lib"),
                              *build.glob("thirdparty/*/Release/*.lib")] if p.stem in LIBS),
                            "-ld3dcompiler", "-o", str(exe)], capture_output=True, text=True)
        check(r.returncode == 0, "the test builds against the renderer's objects", "\n".join(x for x in r.stderr.splitlines() if "error" in x))
        if r.returncode:
            return
        path = os.pathsep.join([str(libs), str(SDK / "out/install/win-amd64/bin"), os.environ["PATH"]])
        r = subprocess.run([str(exe)], capture_output=True, text=True, env=dict(os.environ, PATH=path))
        if "--show" in sys.argv:
            print(r.stdout)
        check(r.returncode == 0 and "DYNAMIC 1" in r.stdout, "the shader picks a constant by a changing index", (r.returncode, r.stderr))
        check(guarded(r.stdout), "an index outside c0..c255 never reaches the buffer and reads as zero", r.stdout)
        # Issue 26: the effect of the Vortex power asks for c[-250] to c[325]; and the ends of what a0 can hold.
        wrong = [i for i in [*range(-300, 600), -2**31, 2**31 - 11] if read(r.stdout, i) != (i + 10 if 0 <= i + 10 < 256 else None)]
        check(not wrong, "each index the title asks for in issue 26, and the extremes: its own constant or zero", wrong[:5])
        other = os.environ.get("R3HD_TEST_VERTEX_SHADER")   # private: the title's own shader, never in the repository
        if other:
            r = subprocess.run([str(exe), other], capture_output=True, text=True, env=dict(os.environ, PATH=path))
            many = len(re.findall(r"CB\d+\[\d+\]\[r\d+\.", r.stdout))
            check(r.returncode == 0 and "DYNAMIC 1" in r.stdout and guarded(r.stdout), f"the given shader: all {many} reads by a changing index are guarded",
                  (r.returncode, r.stdout[-300:], r.stderr))


def main() -> int:
    check(not guarded("max o0.xyzw, CB1[1][r2.w + 10].xyzw, CB1[1][r2.w + 10].xyzw"), "a direct read is recognised as unguarded")
    translator()
    source = SDK / "src/graphics/pipeline/shader/spirv_translator.cpp"
    if source.is_file():
        s = source.read_text(encoding="utf-8")
        body = s[s.index("spv::Id SpirvShaderTranslator::LoadOperandStorage("):][:3000]
        check(body.index("spv::OpULessThan") < body.index("createAccessChain(spv::StorageClassUniform") < body.index("const_float4_0_"),
              "the Vulkan translator has the same rule")
        p = (SDK / "src/ui/d3d12/d3d12_provider.cpp").read_text(encoding="utf-8")
        check("if (debug || (r3hd_gpu_records" in p, "the records do not need the debug layer")
        c = (SDK / "src/graphics/d3d12/command_processor.cpp").read_text(encoding="utf-8")
        check(re.search(r"Signal\(queue_operations_since_submission_fence_, fence_value\)\) &&\s+SUCCEEDED\(queue_operations_since", c),
              "the wait outside a submission asks for its event")
    chain = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8")
    check("python tools\\g6p311_gpu_safety_patch.py || exit /b 1" in chain, "the chain applies the patch")

    lost = {"exit_code": 1073741845, "clean_exit": False, "crash_report": True, "log": {"last_stage": "presenting", "error_lines": [
        "[error] [gpu] D3D12 device removed: HRESULT 0x887A0006 - DEVICE_HUNG (TDR - GPU command took too long)"]}}
    good = {"exit_code": 0, "clean_exit": True, "log": {"last_stage": "orderly_exit"}}
    crash = {"exit_code": -1073741819, "clean_exit": False, "crash_report": True, "log": {"error_lines": ["[error] sound"]}}

    def wanted(records, age=0.0):
        with tempfile.TemporaryDirectory() as td:
            for i, s in enumerate(records):
                f = Path(td) / f"20261226-0000{i:02d}" / "session.json"
                f.parent.mkdir()
                f.write_text(json.dumps(s), "utf-8")
                os.utime(f, (time.time() - age,) * 2)
            return rs.gpu_records(Path(td))

    check(not rs.gpu_records(Path("nowhere")) and not wanted([]) and not wanted([good, crash]), "ordinary sessions change nothing")
    check(wanted([lost]) and wanted([lost, good, good]), "after a lost graphics card, also when good starts follow")
    check(not wanted([lost], age=8 * 24 * 3600), "after a week the records are off again")
    check(rs.graphics_failed(lost), "the reported failure counts as one of the graphics")
    play = (TOOLS / "play.ps1").read_text(encoding="utf-8-sig")
    check("$env:R3HD_GPU_RECORDS = $(if ($resolved -and $resolved.gpu_records) { '1' } else { $savedGpuRecords })" in play
          and "$env:R3HD_GPU_RECORDS = $savedGpuRecords" in play, "play.ps1 hands it over and restores the caller's value")
    print(f"G6P311_GPU_SAFETY_REGRESSION {'PASS' if not fails else 'FAIL'} {fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
