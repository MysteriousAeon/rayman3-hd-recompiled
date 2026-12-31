#!/usr/bin/env python3
"""The translated game code for the PS4: a copy of the common one with a few changes. Both folders stay local.

usage: prepare_ps4_tree.py GENERATED_DEFAULT_FOLDER NEW_FOLDER

  1. REX_PHYS_HOST_OFFSET is on: the memory pages of the guest and of the console do not fit at 0xE0000000.
  2. std::fma becomes a * b + c. The PS4's processor has no instruction for it, and the library's function is slow. The
     result is rounded twice and can differ in the last bit from the other systems.
  3. Calls of the hooks for the two menus without leaderboards (src/r3hd_ps4_hooks.cpp).
  4. r3hd_ps4_profile.h: the HD+ and the Vanilla profile, from tools/r3hd_profile_env.py like on the other systems.

Each place must be there exactly once; otherwise nothing is built from the folder.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

OFFSET = ("#if REX_PLATFORM_WIN32 || (REX_PLATFORM_MAC && REX_ARCH_ARM64)\n#define REX_PHYS_HOST_OFFSET",
          "#if REX_PLATFORM_WIN32 || REX_PLATFORM_PS4 || (REX_PLATFORM_MAC && REX_ARCH_ARM64)\n#define REX_PHYS_HOST_OFFSET")
PCH = """
// PS4 (ports/ps4/prepare_ps4_tree.py)
#define REX_FMA(a, b, c) ((a) * (b) + (c))
extern "C" uint32_t R3hdPs4PauseItem(uint32_t shown);
extern "C" void R3hdPs4TitleItem(uint32_t shown);
"""
# Function, label, register of the address, and what follows the load of the cursor (0x82876100) into r11.
HOOKS = (
    ("sub_82108A68", "loc_82108E28", "r11", "ctx.r11.u64 = R3hdPs4PauseItem(ctx.r11.u32);"),
    ("sub_82108A68", "loc_82109614", "r11", "R3hdPs4TitleItem(ctx.r11.u32);"),
    ("sub_821082E8", "loc_821086BC", "r31", "ctx.r11.u64 = R3hdPs4PauseItem(ctx.r11.u32);"),
)


def fail(text):
    raise SystemExit("prepare_ps4_tree: " + text)


def add_hook(files, function, label, address, call):
    """The files are {name: text}. The label with its load, inside the function."""
    load = f"ctx.r11.u64 = REX_LOAD_U32(ctx.{address}.u32 + 24832);"
    at = re.compile(rf"^{label}:\n(?:\t//[^\n]*\n\tctx\.{address}\.s64 = -2105081856;\n)\t//[^\n]*\n\t{re.escape(load)}\n", re.M)
    found = [(name, m) for name, text in files.items() for m in at.finditer(text)]
    if len(found) != 1:
        fail(f"{label}: {len(found)} places instead of 1")
    name, m = found[0]
    inside = re.findall(r"^(?:REX_FUNC|DEFINE_REX_FUNC|REX_HOOK)[^\n(]*\((\w+)\)", files[name][:m.start()], re.M)
    if not inside or not inside[-1].endswith(function):
        fail(f"{label} is in {inside[-1:] or 'no function'}, not in {function}")
    files[name] = files[name][:m.end()] + "\t" + call + "\n" + files[name][m.end():]


def profile_header():
    sys.path.insert(0, str(ROOT / "tools"))
    from r3hd_profile_env import profile_env
    out = ["#pragma once", "// Made by ports/ps4/prepare_ps4_tree.py from tools/r3hd_profile_env.py.", ""]
    for name in ("hdplus", "vanilla"):
        out.append(f"inline constexpr const char* k_{name}_profile[][2] = {{")
        out += [f'    {{"{k}", "{v}"}},' for k, v in profile_env(name).items()]
        out.append("};")
    return "\n".join(out) + "\n"


def prepare(texts):
    """{name: text} of the common folder -> the same for the PS4."""
    out = dict(texts)
    pch = out.get("r3hd_pch.h", "")
    if pch.count(OFFSET[0]) != 1:
        fail("REX_PHYS_HOST_OFFSET is not where it was in r3hd_pch.h")
    if "REX_FMA" in pch:
        fail("r3hd_pch.h has a REX_FMA already")
    out["r3hd_pch.h"] = pch.replace(*OFFSET) + PCH
    fma = 0
    for name in [n for n in out if n.endswith(".cpp")]:
        fma += out[name].count("std::fma(")
        out[name] = out[name].replace("std::fma(", "REX_FMA(")
    for hook in HOOKS:
        add_hook(out, *hook)
    out["r3hd_ps4_profile.h"] = profile_header()
    return out, fma


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    source, target = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if not (source / "sources.cmake").is_file():
        fail(f"no translated game code in {source}")
    if target == source or source in target.parents:
        fail("the new folder must be outside the common one")
    texts = {p.name: p.read_bytes().decode("utf-8").replace("\r\n", "\n")
             for p in sorted(source.iterdir()) if p.suffix in (".cpp", ".h", ".cmake")}
    out, fma = prepare(texts)
    target.mkdir(parents=True, exist_ok=True)
    for old in target.glob("r3hd_*"):  # from an earlier run
        if old.is_file() and old.name not in out:
            old.unlink()
    changed = 0
    for name, text in out.items():
        data, path = text.encode("utf-8"), target / name
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
            changed += 1
    print(f"prepare_ps4_tree: {len(out)} files, {changed} written, {fma} std::fma replaced, {len(HOOKS)} menu hooks")


if __name__ == "__main__":
    main()
