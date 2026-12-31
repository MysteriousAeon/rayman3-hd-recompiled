#!/usr/bin/env python3
"""Build a PS4/PS3-compatible unencrypted trophy00.trp for Rayman 3 HD (12 trophies).

Uses your legally obtained ACH_01.png..ACH_12.png icons from the game directory
and sce_sys/icon0.png to produce a valid TRP v3 container (magic 0xDCA24D00)
containing TROPCONF.SFM, TROP.SFM, ICON0.PNG, and TROP000.PNG..TROP011.PNG.

Usage:
  python3 tools/build_trophy_trp.py <game_dir> <icon0_png> <output_trp> [np_comm_id]
"""
from __future__ import annotations

import hashlib
import io
import struct
import sys
from pathlib import Path
from PIL import Image

TROPHIES = [
    (0, "B", "Where is my Andy?", "Complete all the chapters.", "ACH_01.png"),
    (1, "G", "Perfection needs no arms", "Complete every chapter with a perfect score.", "ACH_02.png"),
    (2, "B", "Hero of the Teensies", "Save every Teensie in the game.", "ACH_03.png"),
    (3, "S", "Pest control", "Find and get the bonus score of every Matuvu.", "ACH_04.png"),
    (4, "S", "Flower power", "Find and get the bonus score of every Tribelle.", "ACH_05.png"),
    (5, "S", "Green's so in", "Get all the Green Jewels.", "ACH_06.png"),
    (6, "B", "Coin-op gamer", "Unlock and play all the arcade games.", "ACH_07.png"),
    (7, "B", "Hands on the prize", "Retrieve Rayman's hands from Globox.", "ACH_08.png"),
    (8, "B", "Taste All the Superpowers", "Collect every superpower.", "ACH_09.png"),
    (9, "B", "Patience pays off", "Watch the real ending.", "ACH_10.png"),
    (10, "B", "Junior Journalist", "Take your first picture in the game.", "ACH_11.png"),
    (11, "S", "Disco Trip Master", "Complete any disco trip without retrying.", "ACH_12.png"),
]


def xml_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def make_tropconf_sfm(np_comm_id: str) -> bytes:
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<trophyconf version="1.1" platform="ps4" policy="small">',
        f"  <npcommid>{xml_escape(np_comm_id)}</npcommid>",
        "  <trophyset-version>01.00</trophyset-version>",
        "  <parental-level>3</parental-level>",
        "  <title-name>Rayman 3 HD</title-name>",
        "  <title-detail>Rayman 3 HD</title-detail>",
    ]
    for tid, grade, name, detail, _ in TROPHIES:
        lines.append(
            f'  <trophy id="{tid:03d}" hidden="no" ttype="{grade}" pid="0">'
            f"<name>{xml_escape(name)}</name>"
            f"<detail>{xml_escape(detail)}</detail>"
            f"</trophy>"
        )
    lines.append("</trophyconf>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def make_trop_sfm(np_comm_id: str) -> bytes:
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<trophyconf version="1.1" platform="ps4" policy="small">',
        f"  <npcommid>{xml_escape(np_comm_id)}</npcommid>",
        "  <trophyset-version>01.00</trophyset-version>",
        "  <parental-level>3</parental-level>",
        "  <title-name>Rayman 3 HD</title-name>",
        "  <title-detail>Rayman 3 HD</title-detail>",
    ]
    for tid, grade, name, detail, _ in TROPHIES:
        lines.append(
            f'  <trophy id="{tid:03d}" hidden="no" ttype="{grade}" pid="0">'
            f"<name>{xml_escape(name)}</name>"
            f"<detail>{xml_escape(detail)}</detail>"
            f"</trophy>"
        )
    lines.append("</trophyconf>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def png_resized(path: Path, size: tuple[int, int]) -> bytes:
    im = Image.open(path).convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def align16(n: int) -> int:
    return (n + 15) & ~15


def build_trp(files: list[tuple[str, bytes]]) -> bytes:
    header_size = 0x40
    entry_size = 0x40
    table_size = len(files) * entry_size
    offset = align16(header_size + table_size)

    entries = bytearray()
    payload = bytearray()
    payload.extend(b"\x00" * (offset - (header_size + table_size)))

    for name, data in files:
        name_bytes = name.encode("ascii")[:31].ljust(32, b"\x00")
        entries.extend(name_bytes)
        entries.extend(struct.pack(">QQI12x", offset, len(data), 0))
        payload.extend(data)
        pad = align16(len(data)) - len(data)
        if pad:
            payload.extend(b"\x00" * pad)
        offset += len(data) + pad

    total_size = header_size + len(entries) + len(payload)
    # Build header with zeroed SHA-1 first, then hash the whole TRP.
    header_zero = struct.pack(
        ">IIQIII20s16x",
        0xDCA24D00,  # TRP magic
        3,           # version 3 (PS4)
        total_size,
        len(files),
        entry_size,
        0,           # dev_flag (0 = unencrypted)
        b"\x00" * 20,
    )
    sha1 = hashlib.sha1(header_zero + entries + payload).digest()
    header = struct.pack(
        ">IIQIII20s16x",
        0xDCA24D00,
        3,
        total_size,
        len(files),
        entry_size,
        0,
        sha1,
    )
    return header + bytes(entries) + bytes(payload)


def main() -> None:
    if len(sys.argv) < 4:
        print(__doc__, file=sys.stderr)
        sys.exit(1)

    game_dir = Path(sys.argv[1])
    icon0_path = Path(sys.argv[2])
    out_path = Path(sys.argv[3])
    np_comm_id = sys.argv[4] if len(sys.argv) >= 5 else "NPWR00003_00"

    files: list[tuple[str, bytes]] = [
        ("TROPCONF.SFM", make_tropconf_sfm(np_comm_id)),
        ("TROP.SFM", make_trop_sfm(np_comm_id)),
        ("ICON0.PNG", png_resized(icon0_path, (320, 176))),
    ]
    for tid, _, _, _, icon_name in TROPHIES:
        icon_file = game_dir / icon_name
        if not icon_file.is_file():
            raise FileNotFoundError(f"Missing achievement icon: {icon_file}")
        files.append((f"TROP{tid:03d}.PNG", png_resized(icon_file, (240, 240))))

    trp = build_trp(files)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(trp)
    print(f"Wrote {out_path} ({len(trp)} bytes, {len(files)} entries, npcommid={np_comm_id})")


if __name__ == "__main__":
    main()
