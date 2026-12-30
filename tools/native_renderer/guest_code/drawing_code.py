#!/usr/bin/env python3
"""Second version of the title's drawing functions, with the guest registers as local variables.

In the translated code every register of the console is a field of PPCContext. A called function may read or change any of
them, so the compiler has to write them to memory before each call and read them again after it. The calling convention of
the console (ABI) says more: only r3-r10, f1-f13 and v1-v13 are arguments, r14-r31, f14-f31, v14-v31 and v64-v127 come back
unchanged, and the others have no meaning after a call. rexglue can use that (non_volatile_as_local and similar options),
but only for the whole title, and this title breaks the convention in some places: it was compiled with whole-program
optimization, so some functions return a result in r11 or f0, or expect a register to survive a call.

So this script lets rexglue write the code a second time with those options (private/work/rex_abi) and takes a function from
there only when
  * its address is in drawing_functions.txt: only drawing. Physics, collisions and all other logic of the title stay as
    they are.
  * it follows the convention. A function keeps its old form when it
      - reads a register at its start that is no argument, or calls such a function,
      - leaves a result in a scratch register, or reads such a result after a call,
      - changes a register that has to come back unchanged, or calls a function that does,
      - has exception handling, setjmp or a hook inside, or differs from plain generator output in any other way.
Where the old form saves registers on the stack, the new one writes zeros (see empty_save_area).

Both forms can call each other: the new one does not touch the preserved registers in the context, the old one saves and
restores them. The registers r1 and lr stay in the context, because hooks read them.

The result is private/work/rex/generated/drawing: copies of the affected files, and drawing_code.cmake with their names for
native_renderer.cmake. generated/default is not changed, so its pinned digest stays the same. All of it is translated game
code and must not be shared.

    python tools/native_renderer/guest_code/drawing_code.py [--project private/work/rex] [--rexglue PROGRAM]

R3HD_DRAWING_CODE=0 in the environment: use the original functions everywhere (to compare, or to look for an error).
"""
from pathlib import Path
import argparse
import bisect
import collections
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OPTIONS = {"skip_lr": "false",  # hooks recognize a caller by ctx.lr
           "skip_msr": "false",  # would remove the title's global lock, which works here
           "ctr_as_local": "true", "xer_as_local": "true", "reserved_as_local": "true", "cr_as_local": "true",
           "non_argument_as_local": "true", "non_volatile_as_local": "true"}

# --- registers as bits of an integer ----------------------------------------------------------------------------------
INDEX = {**{f"r{i}": i for i in range(32)}, **{f"f{i}": 32 + i for i in range(32)}, **{f"v{i}": 64 + i for i in range(128)},
         **{f"cr{i}": 192 + i for i in range(8)}, "ctr": 200, "xer": 201, "reserved": 202}


def mask(names) -> int:
    m = 0
    for n in names:
        m |= 1 << INDEX[n]
    return m


PRESERVED = mask([f"r{i}" for i in range(14, 32)] + [f"f{i}" for i in range(14, 32)] +
                 [f"v{i}" for i in [*range(14, 32), *range(64, 128)]])
CR_PRESERVED = mask(["cr2", "cr3", "cr4"])
SCRATCH = mask(["r0", "r2", "r11", "r12", "f0", "cr0", "cr1", "cr5", "cr6", "cr7", "ctr", "xer"] +
               [f"v{i}" for i in range(32, 64)])

# --- the lines that rexglue writes ------------------------------------------------------------------------------------
FUNC = re.compile(r"^DEFINE_REX_FUNC\((\w+)\) \{\n.*?^\}\n", re.M | re.S)
_R = r"(?:r\d+|f\d+|v\d+|cr[0-7]|ctr|xer|reserved)"
REG = re.compile(r"(?<![\w.])(" + _R + r")\b")
WRITE = re.compile(r"^(" + _R + r")(\.\w+)?(\[[^\]]*\])? (=|\|=|&=|\^=|\+=|-=|<<=|>>=) ")
INC = re.compile(r"^(?:--|\+\+)(" + _R + r")\b")
CMP = re.compile(r"^(cr[0-7])\.(?:compare|setFromMask)\w*(?:<[^>]*>)?\((.*)\);")
VSTORE = re.compile(r"^simde_mm_store\w*\((?:\([^()]*\))?(v\d+)\.\w+, (.*)\);")
CALL = re.compile(r"\b(\w+)\(ctx, base\);")
GOTO = re.compile(r"goto (loc_[0-9A-F]+);")
SAVE = re.compile(r"^REX_STORE_U64\((?:ctx\.r1|r12)\.u32 \+ -?\d+, ([rf]\d+)\.u64\);")
VSAVE = re.compile(r"^simde_mm_store\w*\(.*(?:base|REX_RAW_ADDR).*\b(v\d+)\.")
REST = re.compile(r"^([rf]\d+)\.u64 = REX_LOAD_U64\((?:ctx\.r1|r1[12])\.u32 \+ -?\d+\);")
ON_STACK = re.compile(r"^// (?:stv|lv)\w+ v\d+,(?:r1,r\d+|r\d+,r1)$")  # a vector register saved to or read from the stack
VREST = re.compile(r"^simde_mm_store\w*\(.*?\b(v\d+)\.\w+, .*(?:base|REX_RAW_ADDR)")
HELPER = re.compile(r"\b__(?:imp__)?(save|rest)(gprlr|fpr|vmx)_(\d+)\(ctx, base\);")
BLOCK = re.compile(r"^\s+(?!switch \().*\{$", re.M)
LOCAL = re.compile(r"^\t(?:PPC\w+|uint32_t) \w+\{\};$")
PRESERVED_IN_CTX = re.compile(r"\bctx\.(?:r(?:1[4-9]|2\d|3[01])|f(?:1[4-9]|2\d|3[01])|"
                              r"v(?:1[4-9]|2\d|3[01]|6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\b")
FULL = (".u64", ".s64", ".f64", None)

Instruction = collections.namedtuple("Instruction", "reads writes call gotos falls returns")


def fail(text: str):
    raise SystemExit(f"DRAWING_CODE FAIL {text}")


def bits(text: str) -> int:
    m = 0
    for x in REG.findall(text):
        m |= 1 << INDEX[x]
    return m


def parse(text: str):
    """(instructions, labels, registers saved on the stack, registers restored from it) of a function in the new form."""
    ins, labels, saved, restored, asm = [], {}, 0, 0, ""
    for line in text.split("\n")[1:]:
        s = line.strip()
        if s.startswith("//"):
            asm = s
        if not s or s.startswith(("//", "PPC", "#")):
            continue
        if s.startswith("loc_") and s.endswith(":"):
            labels[s[:-1]] = len(ins)
            continue
        if s.startswith("case ") and s.endswith(":") or s in ("default:", "}", "{"):
            continue
        rd = wr = 0
        call = None
        if c := CALL.search(s):
            call = c[1].replace("__imp__", "", 1)
        elif "REX_CALL_INDIRECT_FUNC" in s:
            call, rd = "*", bits(s)
        elif m := CMP.match(s):
            wr, rd = 1 << INDEX[m[1]], bits(m[2].removesuffix(", xer"))  # xer.so: see below
        elif m := VSTORE.match(s):
            wr, rd = 1 << INDEX[m[1]], bits(m[2])
            if VREST.match(s) and ON_STACK.match(asm):
                restored |= wr
        elif m := WRITE.match(s):
            b, rest = 1 << INDEX[m[1]], s[m.end():]
            rd = bits(rest) if rest != "xer.so;" else 0  # the title never sets xer.so
            reg = m[1]
            if reg == "xer":
                if m[2] == ".ca" and m[4] == "=":
                    wr = b
            elif reg.startswith("cr"):
                if m[2] == ".lt" and m[4] == "=":  # lt, gt, eq and so are always written together
                    wr = b
            elif m[3] is None and m[4] == "=" and (m[2] in FULL or rest == "ea;" or reg == "reserved"):
                wr = b
            else:
                rd |= b
            if REST.match(s):
                restored |= b
        elif m := INC.match(s):
            rd = wr = 1 << INDEX[m[1]]
        elif (m := SAVE.match(s)) or ON_STACK.match(asm) and (m := VSAVE.match(s)):
            sv = 1 << INDEX[m[1]]
            saved |= sv & PRESERVED
            rd = bits(s) & ~(sv & PRESERVED)
        else:
            rd = bits(s)
        ends = s in ("return;", "M4_RETURN")
        ins.append(Instruction(rd, wr, call, GOTO.findall(s), not (s.startswith("goto ") or ends or "__builtin_trap" in s),
                               ends or s.endswith(" return;")))
    return ins, labels, saved, restored


def liveness(ins, labels, entry, ret):
    """For each instruction the registers whose value is still read later. entry: what the called functions read."""
    n = len(ins)
    live = [0] * (n + 1)
    loops = any(labels.get(g, 0) <= i for i, x in enumerate(ins) for g in x.gotos)
    while True:
        changed = False
        for i in range(n - 1, -1, -1):
            x = ins[i]
            o = live[i + 1] if x.falls else 0
            if x.returns:
                o |= ret
            for g in x.gotos:
                o |= live[labels[g]] if g in labels else 0
            v = (o & ~x.writes) | x.reads | entry.get(x.call, 0)
            if v != live[i]:
                live[i], changed = v, True
        if not changed or not loops:
            return live


def plain(text: str) -> list:
    """The function without the differences that come from the options alone."""
    out = []
    for l in text.split("\n"):
        if LOCAL.match(l) or HELPER.search(l) or "msr" in l.lower() or not l.strip():
            continue
        out.append(l.replace("ctx.", ""))
    # rexglue takes the labels of a switch from a set, so their order differs from run to run
    cases = sorted(l for l in out if l.startswith("\tcase 0x"))
    return [l for l in out if not l.startswith("\tcase 0x")] + cases


def exception_functions(root: Path) -> set:
    """Functions with exception handling and all their parts (filters, finally, unwind actions, catch)."""
    data = json.loads((root / "reports/milestone3/data/eh_map.json").read_text(encoding="utf-8"))
    skip = ("handler", "pdata", "data", "magic", "unwind_map", "try_map", "ip_map", "begin", "end")
    found = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k not in skip:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and re.fullmatch(r"0x8[0-9A-Fa-f]{7}", o):
            found.add("sub_" + o[2:].upper())

    for k in ("seh", "cxx", "other_records"):
        walk(data[k])
    return found


def hooked_functions(root: Path, functions) -> set:
    """Functions with a hook inside. These hooks read and change registers in the context."""
    starts = sorted(int(n[4:], 16) for n in functions if n.startswith("sub_"))
    owner = lambda a: "sub_%08X" % starts[bisect.bisect_right(starts, a) - 1]  # noqa: E731
    out = {"sub_82102CA8"}  # M18RevisitRedirect
    for f in ("r3hd_compat", "r3hd_observe", "r3hd_wait"):
        text = (root / f"config/rexglue/{f}.toml").read_text(encoding="utf-8")
        out |= {owner(int(a, 16)) for a in re.findall(r"^address = 0x([0-9A-Fa-f]{8})", text, re.M)}
    # r3hd_swirl.cpp recognizes its caller by the return address and reads the caller's preserved registers
    out.add(owner(0x821E8688))
    return out


def choose(root: Path, old: dict, new: dict) -> dict:
    """{function: why it keeps its old form}. All others follow the convention."""
    why = {}

    def keep(n, reason):
        if n in old:
            why.setdefault(n, reason)

    for n in exception_functions(root):
        keep(n, "exceptions")
    for n in hooked_functions(root, old):
        keep(n, "hook inside")
    dirty, kept, parsed, callers = {}, {}, {}, collections.defaultdict(set)
    for n, t in old.items():
        if n.startswith("__"):
            keep(n, "helper")
            continue
        a = new[n]
        if plain(a) != plain(t):
            keep(n, "different content")
        elif "setjmp" in t or "longjmp" in t or "M4" in t:
            keep(n, "exceptions")
        elif BLOCK.search(a):  # parse() does not follow blocks in braces
            keep(n, "different structure")
        elif PRESERVED_IN_CTX.search(a):
            keep(n, "part of a function")
        parsed[n] = p = parse(a)
        for x in p[0]:
            if x.call and x.call != "*":
                callers[x.call].add(n)
        # preserved registers: what the function changes it has to save and restore
        saved, restored = p[2], p[3]
        for kind, what, num in HELPER.findall(t):
            num = int(num)
            m = mask([f"v{i}" for i in (range(num, 32) if num < 32 else range(num, 128))] if what == "vmx" else
                     [f"{'r' if what == 'gprlr' else 'f'}{i}" for i in range(num, 32)])
            if kind == "save":
                saved |= m
            else:
                restored |= m
        written = 0
        for x in p[0]:
            written |= x.writes
        kept[n] = saved & restored
        if written & PRESERVED & ~kept[n]:
            dirty[n] = written & PRESERVED & ~kept[n]
        if (written & PRESERVED & ~saved or saved & ~restored & written & PRESERVED or restored & PRESERVED & ~saved
                or written & CR_PRESERVED and "// mfcr" not in t):
            keep(n, "changes preserved registers")
    # A changed preserved register is visible through the whole chain of callers up to the function that saves and restores
    # it. That one has to keep its old form too, because the new form does not restore the context. Functions in between
    # only pass the change on, so they can be new.
    leaks, todo, stops = dict(dirty), set(dirty), set()
    while todo:
        n = todo.pop()
        for c in callers[n]:
            if leaks[n] & kept[c]:
                stops.add(c)
            m = leaks[n] & ~kept[c] & ~leaks.get(c, 0)
            if m:
                leaks[c] = leaks.get(c, 0) | m
                todo.add(c)
    bad = set(dirty) | {n for n, r in why.items() if r == "changes preserved registers"}
    for n in dirty:
        keep(n, "changes preserved registers")
    for n in stops.union(*(callers[n] for n in bad)):
        keep(n, "calls: changes preserved registers")
    # Registers other than arguments that a function reads at its start, and the functions that pass them on. In functions
    # with M4_FRAME they only seem to be read, because of the jumps that resume after an exception.
    entry, todo = {}, {n for n in parsed if "M4_FRAME" not in old[n]}
    while todo:
        n = todo.pop()
        m = liveness(*parsed[n][:2], entry, 0)[0] & ~entry.get(n, 0)
        if m:
            entry[n] = entry.get(n, 0) | m
            todo |= {c for c in callers[n] if c in parsed and "M4_FRAME" not in old[c]}
    # Results in scratch registers (whole-program optimization, for example r11 or f0). A register that the called function
    # never changes is no problem: the new form does not change it either.
    changes, todo = collections.defaultdict(int), set(parsed)
    for n, p in parsed.items():
        for x in p[0]:
            changes[n] |= x.writes & SCRATCH
    while todo:
        n = todo.pop()
        for c in callers[n]:
            if changes[n] & ~changes[c]:
                changes[c] |= changes[n]
                todo.add(c)
    ret, readers, todo = collections.defaultdict(int), set(), set(parsed)
    while todo:
        n = todo.pop()
        ins, labels = parsed[n][:2]
        if not any(x.call for x in ins):
            continue
        live = liveness(ins, labels, entry, ret[n])
        for i, x in enumerate(ins):
            if not x.call:
                continue
            after = (live[i + 1] if x.falls else ret[n] if x.returns else 0) & SCRATCH
            m = after if x.call == "*" else after & changes.get(x.call, 0)
            if m:
                readers.add(n)
                if m & ~ret[x.call] and x.call != "*":
                    ret[x.call] |= m
                    if x.call in parsed:
                        todo.add(x.call)
    for n in entry:
        keep(n, "reads registers of its caller")
    for n in entry:
        for c in callers[n]:
            keep(c, "calls: reads registers of its caller")
    for n, m in ret.items():
        if m:
            keep(n, "result in a scratch register")
    for n in readers:
        keep(n, "reads a result from a scratch register")
    return why


def read_files(folder: Path) -> dict:
    return {p.name: p.read_bytes().decode("utf-8").replace("\r\n", "\n") for p in sorted(folder.glob("r3hd_recomp.*.cpp"))}


def functions(files: dict) -> dict:
    return {m[1]: m[0] for t in files.values() for m in FUNC.finditer(t)}


def update(path: Path, text: str) -> bool:
    data = text.encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return False
    path.write_bytes(data)
    return True


def generate(root: Path, project: Path, tool: Path) -> Path:
    """Lets rexglue write the code with OPTIONS. In a project folder of its own, because rexglue also writes
    generated/rexglue.cmake, and that of the real project has to stay."""
    out = project.parent / "rex_abi"
    text = (project / "r3hd_manifest.toml").read_text(encoding="utf-8")
    new = text.replace('"generated/default"', '"generated/abi"')
    if new == text or any(f"\n{k} " in text for k in OPTIONS):
        fail("r3hd_manifest.toml has changed")
    new = new.rstrip("\n") + "\n" + "".join(f"{k} = {v}\n" for k, v in OPTIONS.items())
    h = hashlib.sha256(new.encode("utf-8") + tool.read_bytes())
    for p in sorted((root / "config/rexglue").glob("*.toml")):
        h.update(p.read_bytes())
    mark, generated = out / "done.txt", out / "generated/abi"
    if mark.is_file() and mark.read_text() == h.hexdigest():
        return generated
    print("drawing code: writing the title's code a second time (1-3 minutes, only after a change)", flush=True)
    generated.mkdir(parents=True, exist_ok=True)
    mark.write_text("")
    manifest = out / "r3hd_abi.toml"
    manifest.write_text(new, encoding="utf-8", newline="\n")
    with open(out / "codegen.log", "wb") as log:
        code = subprocess.run([str(tool), "codegen", "--ignore-stamp", str(manifest)], cwd=root, stdout=log,
                              stderr=subprocess.STDOUT).returncode
    if code or not (generated / "sources.cmake").is_file():
        fail(f"rexglue ended with code {code}, see {out / 'codegen.log'}")
    mark.write_text(h.hexdigest())
    return generated


SAVE_CALL = re.compile(r"^\tctx\.lr = (0x[0-9A-F]+);\n\t__save(gprlr|fpr)_(\d+)\(ctx, base\);\n", re.M)


def empty_save_area(name: str, old: str, new: str) -> str:
    """The new form has no reason to save registers on the stack, so rexglue leaves the calls that do it out. Without them
    the stack keeps older values at these places, and the title reads some of its stack without having written it: the page
    for the name then typed a letter in every frame. Zeros take the place of the registers (see the frame of the helpers:
    r14-r31 end at r1 - 8, where lr is; f14-f31 end at r12)."""
    for m in SAVE_CALL.finditer(old):
        line, first = f"\tctx.lr = {m[1]};\n", int(m[3])
        if new.count(line) != 1:
            fail(f"{name}: the place where it saves its registers is missing")
        size = 8 * (32 - first)
        if m[2] == "gprlr":
            zeros = f"\tstd::memset(base + ctx.r1.u32 - {size + 8}, 0, {size});\n\tREX_STORE_U32(ctx.r1.u32 + -8, r12.u32);\n"
        else:
            zeros = f"\tstd::memset(base + r12.u32 - {size}, 0, {size});\n"
        new = new.replace(line, line + zeros)
    return new


def write_cmake(out: Path, names):
    update(out / "drawing_code.cmake", "# Written by tools/native_renderer/guest_code/drawing_code.py\n"
           "set(R3HD_DRAWING_FILES" + "".join(f"\n  {n}" for n in sorted(names)) + ")\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", type=Path, default=ROOT / "private/work/rex")
    ap.add_argument("--rexglue", type=Path, default=ROOT / "external/rexglue-sdk/out/win-amd64/Release/rexglue.exe")
    a = ap.parse_args()
    project = a.project.resolve()
    out = project / "generated/drawing"
    out.mkdir(exist_ok=True)
    mark = out / "done.txt"
    if os.environ.get("R3HD_DRAWING_CODE") == "0":
        mark.unlink(missing_ok=True)
        write_cmake(out, [])
        print("DRAWING_CODE OK off")
        return 0
    if not a.rexglue.is_file():
        fail(f"{a.rexglue} is missing (build the SDK first)")
    generated = generate(ROOT, project, a.rexglue.resolve())
    allowed = HERE / "drawing_functions.txt"
    h = hashlib.sha256()
    for p in (Path(__file__), allowed, ROOT / "reports/milestone3/data/eh_map.json", generated.parents[1] / "done.txt",
              *sorted((project / "generated/default").glob("r3hd_recomp.*.cpp"))):
        h.update(p.read_bytes())
    if mark.is_file() and mark.read_text() == h.hexdigest():
        print("DRAWING_CODE OK unchanged")
        return 0
    files = read_files(project / "generated/default")
    old, new = functions(files), functions(read_files(generated))
    if not old or old.keys() != new.keys():
        fail("the two versions of the code have different functions; build again from the start")
    why = choose(ROOT, old, new)
    if len(why) > len(old) * 0.1:
        fail(f"{len(why)} of {len(old)} functions do not follow the calling convention, expected less than 10%")
    drawing = {l for l in allowed.read_text(encoding="utf-8").splitlines() if l.startswith("sub_")}
    if drawing - old.keys():
        fail(f"drawing_functions.txt: {len(drawing - old.keys())} functions do not exist")
    chosen = drawing - why.keys()
    changed, names = 0, []
    for name, text in files.items():
        fast = FUNC.sub(lambda m: empty_save_area(m[1], m[0], new[m[1]]) if m[1] in chosen else m[0], text)
        if fast != text:
            names.append(name)
            changed += update(out / name, fast)
    for p in out.glob("r3hd_recomp.*.cpp"):
        if p.name not in names:
            p.unlink()
    write_cmake(out, names)
    update(out / "functions.txt", "".join(f"{n}\t{why.get(n, 'registers as local variables')}\n" for n in sorted(drawing)))
    mark.write_text(h.hexdigest())
    print(f"DRAWING_CODE OK {len(chosen)} of {len(old)} functions, {len(names)} files, {changed} changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
