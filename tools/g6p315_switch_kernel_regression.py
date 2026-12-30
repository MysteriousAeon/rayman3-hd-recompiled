#!/usr/bin/env python3
"""G6-P315: the Switch port and the console's page tables (E-841, D-545). Linux with clang++; no console, no game files.

    g6p315_switch_kernel_regression.py [MERGED]     MERGED: the merged runtime (tools/portability/switch/merge.py, private); without it only the start guard

The memory layer is compiled as the program has it and as the first console test had it (OLD_FIXES names that switch_fixes.py), over a model of the kernel."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent / "portability/switch"
LAYER = "src/core/guest_memory_switch.cpp"
bad = 0


def build(out: Path, *args) -> str:
    subprocess.run(["clang++", "-std=gnu++20", "-O1", "-w", *map(str, args), "-o", str(out)], check=True)
    return str(out)


def run(*args) -> str:
    global bad
    r = subprocess.run(args, capture_output=True, text=True)
    print(r.stdout + r.stderr, end="", flush=True)
    bad += r.returncode != 0
    return r.stdout


def layer(merged: Path, fixes: Path, to: Path) -> Path:
    spec = importlib.util.spec_from_file_location("fixes_" + to.name, fixes)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text = (merged / LAYER).read_bytes().decode().replace("\r\n", "\n")
    for name, old, new in module.EDITS:
        if name == LAYER:
            assert text.count(old) == 1, (fixes, old[:60])
            text = text.replace(old, new)
    to.mkdir()
    shutil.copy(merged / "src/core/guest_memory_switch.h", to)
    text = re.sub(r"#include <(malloc|switch)\.h>\n", "", text)
    (to / "layer.cpp").write_text(text, encoding="utf-8")
    return to / "layer.cpp"


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    run(build(t / "guard", HERE / "test/guard_test.cpp"))
    (t / "stub/rex").mkdir(parents=True)
    (t / "stub/rex/logging.h").write_text("#define REXLOG_WARN(...) ((void)0)\n")
    (t / "card").mkdir()
    run(build(t / "card_test", f"-I{t / 'stub'}", HERE / "test/card_test.cpp"), str(t / "card"))
    if len(sys.argv) > 1:
        # every correction finds its place, and in the parts that guest threads call no question about a file can throw
        whole = t / "whole"
        for part in ("src", "include", "cmake", "switch_compat", "thirdparty"):
            shutil.copytree(Path(sys.argv[1]) / part, whole / part)
        shutil.copy(Path(sys.argv[1]) / "CMakeLists.txt", whole)
        spec = importlib.util.spec_from_file_location("fixes", HERE / "switch_fixes.py")
        fixes = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixes)
        fixes.apply(whole)
        left = []
        for name in sorted({s[0] for s in fixes.SWEEPS}):
            for line in (whole / name).read_text(encoding="utf-8").splitlines():
                if re.search(r"std::filesystem::(exists|is_directory|is_regular_file|file_size|create_director\w+|remove\w*|rename|last_write_time|directory_iterator)\(", line) \
                        and not re.search(r"\b(ec2?|error)\b", line):
                    left.append(f"{name}: {line.strip()}")
        print("ok  " if not left else "FAIL", "no question about a file can throw", *left, sep="\n     " if left else " ")
        bad += bool(left)
        model = HERE / "test/kernel_model.cpp"
        new = layer(Path(sys.argv[1]), HERE / "switch_fixes.py", t / "new")
        fixed = build(t / "fixed", "-DFIXED", f'-DLAYER="{new}"', model)
        tables = lambda text: [int(n) for n in re.search(r"LAYOUT (\d+) of (\d+).*page tables (\d+)", text).groups()]
        done, wanted, used = tables(run(fixed))
        ok = done == wanted and used < 500
        print("ok  " if ok else "FAIL", f"all of the title's pieces with {used} page tables")
        bad += not ok
        done, wanted, _ = tables(run(fixed, "120"))
        ok = done < wanted
        print("ok  " if ok else "FAIL", "with too few tables a commit fails and says why")
        bad += not ok
        if os.environ.get("OLD_FIXES"):
            old = layer(Path(sys.argv[1]), Path(os.environ["OLD_FIXES"]), t / "old")
            text = run(build(t / "before", f'-DLAYER="{old}"', model), "2300")
            ok = "0xCE01" in text and tables(text)[0] < wanted
            print("ok  " if ok else "FAIL", "the program of the first console test fails in the model as it did on the console")
            bad += not ok
print("G6P315", "FAIL" if bad else "PASS")
sys.exit(bad != 0)
