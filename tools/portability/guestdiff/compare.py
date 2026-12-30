"""compare.py TABLE_CPP A.bin B.bin SEEDS [FIRST] : same = equal bits; nan = only the bits of a NaN differ; nan-diff = other bits
differ, but the run met a NaN; diff = anything else."""
import re
import struct
import sys
from collections import Counter
from pathlib import Path

table = re.findall(r"\{0x([0-9A-F]+)u,", Path(sys.argv[1]).read_text())
a, b, seeds = Path(sys.argv[2]).read_bytes(), Path(sys.argv[3]).read_bytes(), int(sys.argv[4])
first = int(sys.argv[5]) if len(sys.argv) > 5 else 0
count, functions, ends, shown = Counter(), {}, Counter(), 0
if len(a) != len(b):
    print(f"WARNING different lengths {len(a)} {len(b)}; one run stopped early")
for i in range(min(len(a), len(b)) // 24):
    ra, rb = struct.unpack_from("<QQII", a, i * 24), struct.unpack_from("<QQII", b, i * 24)
    kind = "same" if ra[:2] == rb[:2] else "nan" if ra[1] == rb[1] else "nan-diff" if (ra[3] | rb[3]) >> 31 else "diff"
    count[kind] += 1
    ends[ra[2]] += 1
    f = first + i // seeds
    if kind != "same":
        functions.setdefault(kind, {}).setdefault(f, []).append(i % seeds)
print("RUNS", dict(count), "ends", {{0: "returned", 1: "out of fuel", 4: "setjmp", 5: "unimplemented", 6: "scope", 7: "guest trap"}.get(k, k): v for k, v in ends.items()})
for kind, found in functions.items():
    print(f"FUNCTIONS {kind} {len(found)}:", " ".join(f"{f}:{table[f]}/{s[0]}" for f, s in list(found.items())[:40]))
sys.exit(0 if not count["diff"] and len(a) == len(b) else 1)
