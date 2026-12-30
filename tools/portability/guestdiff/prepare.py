"""Copy the generated game sources into a private build folder for the processor comparison (never tracked).

    python3 prepare.py GENERATED_DIR OUT_DIR [EVERY]

Three changes, none in what a function computes: a fuel check behind every label, so that made-up input cannot loop for
ever; aligned addresses for locked operations, because the console and ARM refuse unaligned ones; a table of all functions. EVERY=n takes each n-th source file (quick runs)."""
import re
import sys
from pathlib import Path

source, out = Path(sys.argv[1]), Path(sys.argv[2])
every = int(sys.argv[3]) if len(sys.argv) > 3 else 1
out.mkdir(parents=True, exist_ok=True)
files = sorted(source.glob("r3hd_recomp.*.cpp"), key=lambda p: int(p.name.split(".")[1]))[::every]
label, define = re.compile(rb"^(loc_[0-9A-F]+:)", re.M), re.compile(rb"^DEFINE_REX_FUNC\((sub_([0-9A-F]{8}))\)", re.M)
atomic = re.compile(rb"reinterpret_cast<uint(32|64)_t\*>\(REX_RAW_ADDR\(")
functions, hooks = [], set()
hook = re.compile(rb"^extern (void|bool) (\w+\([^;]*\));", re.M)
for path in files:
    data = path.read_bytes()
    functions += [(m[2].decode(), m[1].decode()) for m in define.finditer(data)]
    hooks |= {(m[1].decode(), m[2].decode()) for m in hook.finditer(data)}
    (out / path.name).write_bytes(atomic.sub(rb"reinterpret_cast<uint\1_t*>(::gd::Aligned<\1>(", label.sub(rb"\1 ::gd::Fuel();", data)))
    header = source / f"r3hd_funcs.{path.name.split('.')[1]}.h"
    (out / header.name).write_bytes(header.read_bytes())
functions.sort()
table = ['#include "r3hd_pch.h"', "struct Entry { uint32_t address; PPCFunc* function; };"]
table += [f"REX_EXTERN({name});" for _, name in functions]
table += ["extern const Entry kFunctions[]; extern const size_t kFunctionCount;", "const Entry kFunctions[] = {"]
table += [f"  {{0x{address}u, {name}}}," for address, name in functions]
table += ["};", "const size_t kFunctionCount = sizeof kFunctions / sizeof *kFunctions;"]
# The project's own hooks do nothing here, as in the unmodified game.
table += [f"{kind} {rest} {{ {'return false;' if kind == 'bool' else ''} }}" for kind, rest in sorted(hooks)]
(out / "table.cpp").write_text("\n".join(table) + "\n")
print(f"files={len(files)} functions={len(functions)} hooks={len(hooks)}")
