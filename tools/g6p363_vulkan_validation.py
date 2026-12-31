#!/usr/bin/env python3
"""G6-P363: the last pass of the native renderer and the engine's compute barrier under the Vulkan validation layer (with
synchronization validation), on Mesa's software driver. No window, no game, no GPU of this computer.

    g6p363_vulkan_validation.py [--work FOLDER]

g6p363_vulkan_test.cpp runs with the descriptor layout and the shaders cut from renderer.cpp and r3_present.hlsl as they are
now, with several frames in flight. Two of its runs are wrong on purpose and must be found: one descriptor set for all
frames, and a barrier without VK_ACCESS_SHADER_WRITE_BIT. Needs Docker with two local images: R3HD_VVL_BUILD (clang, Plume's
headers of the dependency folder) and R3HD_VVL_RUN (validation layer 1.4.309, lavapipe).
"""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DEPS = Path(os.environ.get("R3HD_NATIVE_DEPS") or ROOT / "private/work/ps4/external")  # Plume, and DXC in dxc-bin
BUILD, RUN = os.environ.get("R3HD_VVL_BUILD") or "r3hd-vvl:24.04", os.environ.get("R3HD_VVL_RUN") or "r3hd-vvl:trixie"
LAYER = """khronos_validation.validate_sync = true
khronos_validation.syncval_shader_accesses_heuristic = true
khronos_validation.debug_action = VK_DBG_LAYER_ACTION_LOG_MSG
khronos_validation.report_flags = error,warn
khronos_validation.log_filename = stdout
"""
COMPUTE = """RWByteAddressBuffer a : register(u0); RWByteAddressBuffer b : register(u1);
[numthreads(64,1,1)] void WriteCS(uint3 i : SV_DispatchThreadID) { a.Store(i.x*4, i.x*3+1); }
[numthreads(64,1,1)] void ReadCS(uint3 i : SV_DispatchThreadID) { b.Store(i.x*4, a.Load(i.x*4)); }
"""
COMPILE = r"""set -e; P=/deps/plume; cd /vk
F="-std=c++20 -O1 -g0 -w -DVK_NO_PROTOTYPES -DPLUME_NATIVE_SURFACE_ENABLED -I$P -I$P/contrib/Vulkan-Headers/include -I$P/contrib/VulkanMemoryAllocator/include -I$P/contrib/volk -I/vk"
if ! [ plume.o -nt $P/plume_vulkan.cpp ]; then clang++ $F -c $P/plume_vulkan.cpp -o plume.o & fi
for t in 0 1; do clang++ $F -DR3_PRESENT_TABLE_IN_SET=$t -c /repo/tools/g6p363_vulkan_test.cpp -o t$t.o & done
wait; for t in 0 1; do clang++ t$t.o plume.o -ldl -lpthread -lxcb -o t$t; done"""
# (table in its own set, arguments): the messages that must come; () = none, and every picture right
RUNS = {("1", "present frame"): (), ("0", "present frame"): (), ("1", "present shared"): ("VUID-vkUpdateDescriptorSets-None-03047",),
        ("0", "barrier 0x40"): (), ("0", "barrier 0x20"): ("SYNC-HAZARD-READ-AFTER-WRITE",), ("0", "barrier 0xFFFFFFFF"): ("SYNC-HAZARD-READ-AFTER-WRITE",)}


def available(work):
    if not (DEPS / "plume/plume_vulkan.cpp").is_file():
        return "no Plume in the dependency folder"
    try:
        r = subprocess.run(["docker", "image", "inspect", BUILD, RUN], capture_output=True)
    except OSError:
        return "no Docker"
    return "" if r.returncode == 0 else f"no Docker images {BUILD} and {RUN}"


def docker(image, work, script, *more):
    return subprocess.run(["docker", "run", "--rm", *more, "-v", f"{work}:/vk", image, "bash", "-c", script], capture_output=True, text=True, timeout=240)


def prepare(work):
    source = (ROOT / "tools/native_renderer/src/renderer.cpp").read_text(encoding="utf-8")
    (work / "present_ranges.inc").write_text(re.search(r"#if R3_PRESENT_TABLE_IN_SET\n  static constexpr uint32_t kSceneRanges.*?#endif\n", source, re.S).group(0))
    (work / "present_set.inc").write_text(re.search(r"RenderDescriptorSet\* set\) \{\n(#if R3_PRESENT_TABLE_IN_SET\n.*?#endif\n)", source, re.S).group(1))
    (work / "b.hlsl").write_text(COMPUTE)
    (work / "layer.txt").write_bytes(LAYER.encode())
    dxc = DEPS / ("dxc-bin/bin/x64/dxc.exe" if os.name == "nt" else "dxc-bin/bin/x64/dxc-linux")
    base = [str(dxc), "-spirv", "-fspv-target-env=vulkan1.0", "-fvk-use-dx-layout", f"-I{ROOT / 'tools/native_renderer'}"]
    present, jobs = str(ROOT / "tools/native_renderer/shaders/r3_present.hlsl"), []
    for t, define in (("1", ["-D", "R3_PRESENT_TABLE_IN_SET"]), ("0", [])):
        (work / t).mkdir(exist_ok=True)
        for entry, profile, name, file, more in (("VSMain", "vs_6_0", "present_vs", present, [*define, "-fvk-invert-y"]), ("PSMain", "ps_6_0", "present_ps", present, define),
                                                 ("WriteCS", "cs_6_0", "write_cs", str(work / "b.hlsl"), []), ("ReadCS", "cs_6_0", "read_cs", str(work / "b.hlsl"), [])):
            jobs.append(subprocess.Popen([*base, *more, "-T", profile, "-E", entry, "-Fo", str(work / t / f"{name}.spv"), file]))
    if any([j.wait() for j in jobs]):
        raise SystemExit("G6P363_VULKAN FAIL shaders")


def validate(work):
    """[(name, passed, what came)]"""
    work.mkdir(parents=True, exist_ok=True)
    prepare(work)
    r = docker(BUILD, work, COMPILE, "-v", f"{DEPS}:/deps:ro", "-v", f"{ROOT}:/repo:ro")
    if r.returncode:
        return [("built", False, r.stdout[-800:] + r.stderr[-800:])]
    script = ("cd /vk; export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation VK_LAYER_SETTINGS_PATH=/vk/layer.txt\n"
              + "\n".join(f"echo '=== {t} {a}'; timeout 60 ./t{t} /vk/{t} {a} 2>&1" for t, a in RUNS))
    parts = docker(RUN, work, script).stdout.split("=== ")[1:]
    out = [] if len(parts) == len(RUNS) else [("all runs came back", False, len(parts))]
    for part, ((t, args), wanted) in zip(parts, RUNS.items()):
        found = sorted(set(re.findall(r"VUID-[\w-]+|SYNC-HAZARD-[A-Z-]+", part)))
        wrong = re.search(r"PRESENT pictures=(\d+) wrong=(\d+)", part)
        ok = "DONE" in part and set(found) == set(wanted) and (not args.startswith("present") or wrong and int(wrong.group(1)) > 0 and (wrong.group(2) == "0") == (not wanted))
        out.append((f"{args}, table {'in the set' if t == '1' else 'as root constant'}" if args.startswith("present") else args, bool(ok), f"{found or 'no message'}{' ' + wrong.group(0) if wrong else ''}"))
    return out


def main():
    work = Path(sys.argv[sys.argv.index("--work") + 1]) if "--work" in sys.argv else ROOT / "private/work/g6p363_vk"
    missing = available(work)
    if missing:
        print("G6P363_VULKAN SKIPPED", missing)
        return 0
    rows = validate(work.resolve())
    for name, ok, what in rows:
        print("PASS" if ok else "FAIL", name, "-", what)
    print("G6P363_VULKAN", "PASS" if all(r[1] for r in rows) else "FAIL")
    return not all(r[1] for r in rows)


if __name__ == "__main__":
    sys.exit(main())
