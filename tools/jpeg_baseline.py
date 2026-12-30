#!/usr/bin/env python3
"""A square RGB picture as a baseline JPEG, and the game's own small PNG, with Python alone (G6-P342).

The setups run with a private Python that has no picture library. title_jpeg() makes the picture that the console's homebrew menu shows, on the
owner's computer from the owner's game; it is never a part of a package. make_r3hd_icon.py uses the same encoder for the project's own symbol.
with_picture() puts it into the owner's copy of the program (G6-P344): the homebrew menu shows only the picture inside a program, and has not
looked for one beside it since version 3.0 (the lines for it in nx-hbmenu, common/menu-entry.c, are a comment)."""
import math
import struct
import zlib


def rgb_of_png(data: bytes) -> tuple:
    """(size, RGB bytes) of a square PNG with 8 bits a channel, no palette and no interlacing; ValueError for anything else."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG")
    w, h, depth, kind, _, _, lace = struct.unpack_from(">IIBBBBB", data, 16)
    if w != h or not 0 < w <= 256 or depth != 8 or kind not in (2, 6) or lace:
        raise ValueError("another kind of PNG")
    at, packed = 8, b""
    while at + 8 <= len(data):
        n, name = struct.unpack_from(">I4s", data, at)
        if name == b"IDAT":
            packed += data[at + 8:at + 8 + n]
        at += 12 + n
    try:
        raw = zlib.decompress(packed)
    except zlib.error as e:
        raise ValueError(str(e))
    k = 3 if kind == 2 else 4
    row = w * k
    if len(raw) != h * (row + 1):
        raise ValueError("a PNG of another length")
    before, out = bytearray(row), bytearray()
    for y in range(h):
        how, line = raw[y * (row + 1)], bytearray(raw[y * (row + 1) + 1:(y + 1) * (row + 1)])
        for x in range(row):
            a, b, c = line[x - k] if x >= k else 0, before[x], before[x - k] if x >= k else 0
            if how == 1:
                add = a
            elif how == 2:
                add = b
            elif how == 3:
                add = (a + b) // 2
            elif how == 4:
                p = a + b - c
                add = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            else:
                add = 0
            line[x] = (line[x] + add) & 255
        out += line if k == 3 else bytes(v for i, v in enumerate(line) if i % 4 != 3)
        before = line
    return w, bytes(out)


def larger(size: int, rgb: bytes, to: int) -> bytes:
    """Bilinear, with the middle of the picture in the middle."""
    place = []
    for i in range(to):
        v = min(size - 1, max(0, (i + .5) * size / to - .5))
        place.append((int(v) * 3, min(size - 1, int(v) + 1) * 3, v - int(v)))
    wide = []
    for y in range(size):
        r = rgb[y * size * 3:(y + 1) * size * 3]
        wide.append([r[a + c] * (1 - t) + r[b + c] * t for a, b, t in place for c in range(3)])
    return bytes(round(p * (1 - t) + q * t) for a, b, t in place for p, q in zip(wide[a // 3], wide[b // 3]))


def title_jpeg(png: bytes, size: int = 256) -> bytes:
    n, rgb = rgb_of_png(png)
    return jpeg_baseline_rgb(size, larger(n, rgb, size))


def assets(program: bytes):
    """(where the menu's part of an NRO begins, [picture, name and version, files]); None when it has none. The part lies behind the code, which does not change."""
    if program[0x10:0x14] != b"NRO0" or len(program) < 0x80:
        return None
    at = struct.unpack_from("<I", program, 0x18)[0]
    if at + 56 > len(program) or program[at:at + 4] != b"ASET":
        return None
    rows = struct.unpack_from("<6Q", program, at + 8)
    if any(at + a + n > len(program) for a, n in zip(rows[::2], rows[1::2])):
        return None
    return at, [program[at + a:at + a + n] for a, n in zip(rows[::2], rows[1::2])]


def with_picture(program: bytes, jpeg: bytes) -> bytes:
    """The same program with another picture for the menu; unchanged when it has no place for one."""
    found = assets(program)
    if found is None:
        return program
    at, parts = found
    parts, rows, to = [jpeg, *parts[1:]], [], 56
    for p in parts:
        rows += [to if p else 0, len(p)]
        to += len(p)
    return program[:at + 8] + struct.pack("<6Q", *rows) + b"".join(parts)


def jpeg_baseline_rgb(size: int, rgb: bytes) -> bytes:
    """Minimal stdlib-only baseline YCbCr 4:4:4 JPEG encoder for 256x256 Switch NRO icons (no external deps)."""
    if size % 8 != 0:
        raise ValueError("JPEG size must be a multiple of 8")
    # Standard Annex K luminance/chrominance quantization tables (quality ~92)
    q_y = [
        4, 3, 3, 4, 6, 10, 13, 15, 3, 3, 4, 5, 7, 15, 15, 14,
        4, 3, 4, 6, 10, 14, 17, 14, 4, 4, 6, 7, 13, 22, 20, 16,
        5, 6, 9, 14, 17, 27, 26, 19, 6, 9, 14, 16, 20, 26, 28, 23,
        12, 16, 20, 22, 26, 30, 30, 25, 18, 23, 24, 25, 28, 25, 26, 25,
    ]
    q_c = [
        4, 5, 6, 12, 25, 25, 25, 25, 5, 5, 7, 17, 25, 25, 25, 25,
        6, 7, 14, 25, 25, 25, 25, 25, 12, 17, 25, 25, 25, 25, 25, 25,
        25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25,
        25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 25,
    ]
    zz = [
        0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
        12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
        35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
        58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
    ]
    cos_t = [[math.cos((2 * x + 1) * u * math.pi / 16.0) for x in range(8)] for u in range(8)]
    alpha_t = [1.0 / math.sqrt(2.0) if u == 0 else 1.0 for u in range(8)]

    def build_huff(bits, vals):
        tbl, code, idx = {}, 0, 0
        for length in range(1, 17):
            for _ in range(bits[length - 1]):
                tbl[vals[idx]] = (code, length)
                code += 1
                idx += 1
            code <<= 1
        return tbl

    dc_y_bits = [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
    dc_y_vals = list(range(12))
    dc_c_bits = [0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0]
    dc_c_vals = list(range(12))
    ac_y_bits = [0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125]
    ac_y_vals = [
        0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07,
        0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xA1, 0x08, 0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52, 0xD1, 0xF0,
        0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0A, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x25, 0x26, 0x27, 0x28,
        0x29, 0x2A, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49,
        0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69,
        0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89,
        0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7,
        0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5,
        0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE1, 0xE2,
        0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8,
        0xF9, 0xFA,
    ]
    ac_c_bits = [0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 119]
    ac_c_vals = [
        0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71,
        0x13, 0x22, 0x32, 0x81, 0x08, 0x14, 0x42, 0x91, 0xA1, 0xB1, 0xC1, 0x09, 0x23, 0x33, 0x52, 0xF0,
        0x15, 0x62, 0x72, 0xD1, 0x0A, 0x16, 0x24, 0x34, 0xE1, 0x25, 0xF1, 0x17, 0x18, 0x19, 0x1A, 0x26,
        0x27, 0x28, 0x29, 0x2A, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48,
        0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68,
        0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
        0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5,
        0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3,
        0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA,
        0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8,
        0xF9, 0xFA,
    ]
    h_dc_y, h_dc_c = build_huff(dc_y_bits, dc_y_vals), build_huff(dc_c_bits, dc_c_vals)
    h_ac_y, h_ac_c = build_huff(ac_y_bits, ac_y_vals), build_huff(ac_c_bits, ac_c_vals)

    scan = bytearray()
    bit_buf, bit_len = 0, 0

    def put_bits(val, n):
        nonlocal bit_buf, bit_len
        bit_buf = (bit_buf << n) | (val & ((1 << n) - 1))
        bit_len += n
        while bit_len >= 8:
            bit_len -= 8
            b = (bit_buf >> bit_len) & 0xFF
            scan.append(b)
            if b == 0xFF:
                scan.append(0x00)
        bit_buf &= (1 << bit_len) - 1

    def encode_val(v):
        if v == 0:
            return 0, 0
        av = abs(v)
        nb = av.bit_length()
        return nb, v if v > 0 else (v + (1 << nb) - 1)

    def encode_block(block, qtab, h_dc, h_ac, prev_dc):
        # Separable 2D DCT (8x8)
        tmp = [[0.0] * 8 for _ in range(8)]
        for r in range(8):
            row = block[r]
            for u in range(8):
                cu = cos_t[u]
                tmp[r][u] = 0.5 * alpha_t[u] * sum(row[x] * cu[x] for x in range(8))
        dct = [0] * 64
        for v in range(8):
            cv = cos_t[v]
            av = 0.5 * alpha_t[v]
            for u in range(8):
                val = av * sum(tmp[y][u] * cv[y] for y in range(8))
                dct[v * 8 + u] = int(round(val / qtab[v * 8 + u]))
        z = [dct[i] for i in zz]
        diff = z[0] - prev_dc
        nb, bits = encode_val(diff)
        c, cl = h_dc[nb]
        put_bits(c, cl)
        if nb:
            put_bits(bits, nb)
        last_nz = 63
        while last_nz > 0 and z[last_nz] == 0:
            last_nz -= 1
        zeros = 0
        for i in range(1, last_nz + 1):
            if z[i] == 0:
                zeros += 1
                if zeros == 16:
                    c, cl = h_ac[0xF0]
                    put_bits(c, cl)
                    zeros = 0
            else:
                nb, bits = encode_val(z[i])
                c, cl = h_ac[(zeros << 4) | nb]
                put_bits(c, cl)
                put_bits(bits, nb)
                zeros = 0
        if last_nz < 63:
            c, cl = h_ac[0x00]
            put_bits(c, cl)
        return z[0]

    prev_y = prev_cb = prev_cr = 0
    for by in range(0, size, 8):
        for bx in range(0, size, 8):
            yb = [[0.0] * 8 for _ in range(8)]
            cbb = [[0.0] * 8 for _ in range(8)]
            crb = [[0.0] * 8 for _ in range(8)]
            for dy in range(8):
                base = ((by + dy) * size + bx) * 3
                for dx in range(8):
                    r, g, b = rgb[base + dx * 3], rgb[base + dx * 3 + 1], rgb[base + dx * 3 + 2]
                    yb[dy][dx] = 0.299 * r + 0.587 * g + 0.114 * b - 128.0
                    cbb[dy][dx] = -0.168736 * r - 0.331264 * g + 0.5 * b
                    crb[dy][dx] = 0.5 * r - 0.418688 * g - 0.081312 * b
            prev_y = encode_block(yb, q_y, h_dc_y, h_ac_y, prev_y)
            prev_cb = encode_block(cbb, q_c, h_dc_c, h_ac_c, prev_cb)
            prev_cr = encode_block(crb, q_c, h_dc_c, h_ac_c, prev_cr)
    if bit_len:
        put_bits((1 << (8 - bit_len)) - 1, 8 - bit_len)

    def seg(marker, payload):
        return marker + struct.pack(">H", len(payload) + 2) + payload

    out = bytearray(b"\xFF\xD8")
    out += seg(b"\xFF\xE0", b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    out += seg(b"\xFF\xDB", bytes([0]) + bytes(q_y[i] for i in zz))
    out += seg(b"\xFF\xDB", bytes([1]) + bytes(q_c[i] for i in zz))
    out += seg(b"\xFF\xC0", struct.pack(">BHHB", 8, size, size, 3) + bytes([1, 0x11, 0, 2, 0x11, 1, 3, 0x11, 1]))
    out += seg(b"\xFF\xC4", bytes([0x00]) + bytes(dc_y_bits) + bytes(dc_y_vals))
    out += seg(b"\xFF\xC4", bytes([0x10]) + bytes(ac_y_bits) + bytes(ac_y_vals))
    out += seg(b"\xFF\xC4", bytes([0x01]) + bytes(dc_c_bits) + bytes(dc_c_vals))
    out += seg(b"\xFF\xC4", bytes([0x11]) + bytes(ac_c_bits) + bytes(ac_c_vals))
    out += seg(b"\xFF\xDA", bytes([3, 1, 0x00, 2, 0x11, 3, 0x11, 0, 63, 0]))
    out += scan + b"\xFF\xD9"
    return bytes(out)
