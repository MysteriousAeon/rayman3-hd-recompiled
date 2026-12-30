#!/usr/bin/env python3
"""xwd2png.py IN.xwd OUT.png : a 24-bit Xvfb screen as a PNG; prints its size, the number of colours and the mean brightness."""
import struct
import sys
import zlib

data = open(sys.argv[1], "rb").read()
head = struct.unpack(">25I", data[:100])
size, width, height, line, colours = head[0], head[4], head[5], head[12], head[19]
start = size + colours * 12
rows, seen, total = [], set(), 0
for y in range(height):
    row = data[start + y * line:start + y * line + width * 4]
    rgb = bytearray(width * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
    seen.update(rgb[i:i + 3].hex() for i in range(0, len(rgb), 21))
    total += sum(rgb)
    rows.append(b"\0" + bytes(rgb))


def chunk(name, body):
    return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))


open(sys.argv[2], "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                              + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))
print(f"{sys.argv[2]}: {width}x{height}, {len(seen)} colours in a sample, mean {total / (width * height * 3):.1f}")
