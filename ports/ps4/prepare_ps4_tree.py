#!/usr/bin/env python3
"""Prepare the PS4-adapted generated C++ tree for Rayman 3 HD (x86-64 Jaguar, OpenOrbis).

Applies the two critical PS4 Jaguar fixes proven by MGR-PS4 / MP3-PS4:
  1. REX_PHYS_HOST_OFFSET enabled for REX_PLATFORM_PS4 (0xE0000000 heap 4 KiB offset on 64 KiB granularity).
  2. Unfused REX_FMA(a, b, c) replacing std::fma( (Jaguar has no hardware FMA instruction).
"""
import shutil
import sys
from pathlib import Path

SRC = Path(sys.argv[1]).resolve()
DST = Path(sys.argv[2]).resolve()
DST.mkdir(parents=True, exist_ok=True)

fma_files = 0
fma_sites = 0

for p in sorted(SRC.iterdir()):
    if not p.is_file():
        continue
    out = DST / p.name
    if p.name == "r3hd_pch.h":
        text = p.read_text(encoding="utf-8")
        # 1. Enable REX_PHYS_HOST_OFFSET on PS4
        old_off = "#if REX_PLATFORM_WIN32 || (REX_PLATFORM_MAC && REX_ARCH_ARM64)\n#define REX_PHYS_HOST_OFFSET"
        new_off = "#if REX_PLATFORM_WIN32 || REX_PLATFORM_PS4 || (REX_PLATFORM_MAC && REX_ARCH_ARM64)\n#define REX_PHYS_HOST_OFFSET"
        if old_off in text:
            text = text.replace(old_off, new_off, 1)
        elif "REX_PLATFORM_PS4" not in text:
            # Fallback if layout differs slightly
            text = text.replace("REX_PLATFORM_WIN32 || (REX_PLATFORM_MAC", "REX_PLATFORM_WIN32 || REX_PLATFORM_PS4 || (REX_PLATFORM_MAC", 1)
        # 2. Define REX_FMA for Jaguar (no hardware FMA)
        if "#define REX_FMA(" not in text:
            text += "\n// PS4 Jaguar has no hardware FMA instruction; avoid slow libm std::fma.\n#define REX_FMA(a, b, c) ((a) * (b) + (c))\n"
        if not out.exists() or out.read_text(encoding="utf-8") != text:
            out.write_text(text, encoding="utf-8")
    elif p.suffix == ".cpp":
        text = p.read_text(encoding="utf-8")
        n = text.count("std::fma(")
        if n:
            text = text.replace("std::fma(", "REX_FMA(")
            fma_files += 1
            fma_sites += n
        if not out.exists() or out.read_text(encoding="utf-8") != text:
            out.write_text(text, encoding="utf-8")
    else:
        if not out.exists() or out.read_bytes() != p.read_bytes():
            shutil.copyfile(p, out)

print(f"prepare_ps4_tree: synced {SRC} -> {DST} ({fma_sites} std::fma -> REX_FMA in {fma_files} files)")
