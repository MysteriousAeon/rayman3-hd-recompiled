#!/usr/bin/env python3
"""G6-P291 (D-521): the table behind tools/m2_host/r3hd_first_shaders.h, made from storages that the game wrote.

    python tools/r3hd_first_shaders.py make --storage DIR [--storage DIR ...] --game FOLDER --image FILE [--out HEADER]
    python tools/r3hd_first_shaders.py compare --storage DIR ...   recorded Vulkan pipelines against the converted ones
    python tools/r3hd_first_shaders.py check                       the tracked table alone: shape, order, no shader code in it

make looks for every shader of the storages in the person's own game files. A pixel shader lies there as it is. In a vertex shader
the title's graphics library fills in the vertex format when it binds one, so some words differ: those words are in the table, the
rest is not. A shader for which more than half of the words would be needed is left out, with every pipeline that uses it.

Vulkan: a pipeline is the same render state in another record, so the list for Vulkan is the recorded one plus every Direct3D 12
pipeline converted (vulkan()). Compilers pack the record differently: 68 bytes in the Windows program, 66 in every other one.
Storages of both kinds can be given; compare prints how many recorded Vulkan pipelines the conversion says exactly.
"""
import argparse
import re
import struct
import sys
from pathlib import Path

HEADER = Path(__file__).resolve().parent / "m2_host/r3hd_first_shaders_table.h"
FILES = ("psm/pixelShaderCache_xenon.bin", "psm/vertexShaderCache_xenon.bin")
IMAGE_BASE = 0x82000000
D3D12, VULKAN = "rtv.d3d12.xpso", "fbo.vk.xpso"
HEADS = {}
TITLE = "5841123F"


def fnv(b):
    h = 0xCBF29CE484222325
    for x in b:
        h = (h ^ x) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
    return h


def shaders(b):
    out, o = {}, 8
    while o + 12 <= len(b):
        h, n = struct.unpack_from("<QI", b, o)
        size = (n & 0x7FFFFFFF) * 4
        if o + 12 + size > len(b):
            break
        out[h] = (n >> 31, b[o + 12:o + 12 + size])
        o += 12 + size
    return out


def xxh3(b):
    """XXH3_64bits for 33 to 64 bytes, the renderer's hash of a pipeline."""
    secret = bytes.fromhex("b8fe6c3923a44bbe7c01812cf721ad1cded46de9839097db7240a4a4b7b3671fcb79e64eccc0e578825ad07dccff7221b8084674f743248ee03590e6813a264c")
    q, m = lambda x, o: struct.unpack_from("<Q", x, o)[0], (1 << 64) - 1
    def mix(o, s):
        v = (q(b, o) ^ q(secret, s)) * (q(b, o + 8) ^ q(secret, s + 8))
        return (v & m) ^ (v >> 64)
    n = len(b)
    assert 32 < n <= 64
    h = (n * 0x9E3779B185EBCA87 + mix(0, 0) + mix(n - 16, 16) + mix(16, 32) + mix(n - 32, 48)) & m
    h = (h ^ h >> 37) * 0x165667919E3779F9 & m
    return h ^ h >> 32


def fields(v, *bits):
    out = []
    for n in bits:
        out.append(v & ((1 << n) - 1))
        v >>= n
    return out


def pack(*pairs):
    v = at = 0
    for x, n in pairs:
        assert not x >> n, (x, n)
        v, at = v | x << at, at + n
    return v


# the Vulkan record's bit fields after the render pass key (vulkan/pipeline_cache.h, PipelineDescription)
STATE = (("gs", 2), ("topology", 3), ("restart", 1), ("tessellation", 2), ("clamp", 1), ("polygon", 2), ("cull_front", 1), ("cull_back", 1),
         ("clockwise", 1), ("discard", 1), ("depth_write", 1), ("depth_func", 3), ("stencil", 1), ("f_fail", 3), ("f_pass", 3), ("f_depth", 3),
         ("f_func", 3), ("b_fail", 3), ("b_pass", 3), ("b_depth", 3), ("b_func", 3), ("sample_rate", 1))
BLEND = {0: 0, 1: 1, 2: 2, 3: 3, 4: 6, 5: 7, 6: 4, 7: 5, 8: 8, 9: 9, 10: 10, 11: 11, 12: 14}   # D3D12's order -> Vulkan's


def vulkan_read(r):
    """A record of either size as a tuple: vertex shader, variant, pixel shader, variant, render pass, state, targets."""
    head = struct.unpack_from("<QQQQI", r, 8)
    if len(r) == 68:
        a, b = struct.unpack_from("<II", r, 44)
        return head + (a | b << 32, struct.unpack_from("<4I", r, 52))
    return head + (int.from_bytes(r[44:50], "little"), struct.unpack_from("<4I", r, 50))


def vulkan_write(v, size):
    state = struct.pack("<II", v[5] & 0xFFFFFFFF, v[5] >> 32) if size == 68 else v[5].to_bytes(6, "little")
    b = struct.pack("<QQQQI", *v[:5]) + state + struct.pack("<4I", *v[6])
    return struct.pack("<Q", xxh3(b)) + b


def vulkan(r):
    """The Vulkan pipelines of one D3D12 record. A draw that does not use depth comes with and without a depth buffer behind it."""
    vs, vm, ps, pm, _, _, a, b, *targets = struct.unpack_from("<QQQQifII4I", r, 8)
    used_out, clip_n, clip_cull, kill, point, dynamic, ucp = fields(vm, 16, 3, 1, 1, 1, 8, 2)
    v_mod = pack((used_out, 16), (point, 1), (dynamic, 8), (clip_n, 3), (clip_cull, 1), (kill, 1), (ucp, 2)) | vm >> 32 << 32
    p_mod = 0
    if ps:
        used_in, centroid, gen, gen_at, gen_point, dynamic, depth_mode = fields(pm, 16, 16, 1, 4, 1, 8, 2)
        p_mod = pack((used_in, 16), (centroid, 16), (dynamic, 8), (gen, 1), (gen_at, 4), (gen_point, 1), (depth_mode, 3))
    cut, kind, gs, wire, cull, ccw, clip, msaa, depth_format, func, write, stencil = fields(a, 2, 2, 2, 1, 2, 1, 1, 2, 1, 3, 1, 1)
    f_fail, f_depth, f_pass, f_func, b_fail, b_depth, b_pass, b_func = fields(b >> 8, *[3] * 8)
    if vm >> 32 or kind != 2 or cut or cull == 3 or gs not in (0, 2):   # not met in this title: nothing is guessed
        return []
    used, key, out = 0, 0, []
    for i, t in enumerate(targets):
        on, fmt, s, d, op, sa, da, opa, mask = fields(t, 1, 4, 4, 4, 3, 4, 4, 3, 4)
        out.append(pack((BLEND[s], 4), (BLEND[d], 4), (op, 3), (BLEND[sa], 4), (BLEND[da], 4), (opa, 3), (mask, 4)) if on else 0)
        used |= on << i + 1
        key |= fmt << 8 + 4 * i if on else 0
    depth = func != 7 or write or stencil
    rows = []
    for bound in ((1,) if depth else (1, 0) if used else ()):
        state = dict(gs=gs, topology=3, restart=0, tessellation=0, clamp=1 - clip, polygon=wire, cull_front=int(cull == 1), cull_back=int(cull == 2),
                     clockwise=0 if gs == 2 else 1 - ccw, discard=0, depth_write=write, depth_func=func if bound else 0, stencil=stencil, f_fail=f_fail,
                     f_pass=f_pass, f_depth=f_depth, f_func=f_func, b_fail=b_fail, b_pass=b_pass, b_depth=b_depth, b_func=b_func, sample_rate=0)
        rows.append((vs, v_mod, ps, p_mod, msaa | (used | bound) << 2 | depth_format << 7 | key, pack(*((state[n], w) for n, w in STATE)), tuple(out)))
    return rows


def read_all(storages):
    """(shaders, D3D12 records, Vulkan records as vulkan_read gives them), only records whose own hash is right."""
    known, d3d12, vk = {}, set(), set()
    for d in map(Path, storages):
        if (d / f"{TITLE}.xsh").is_file():
            known.update(shaders((d / f"{TITLE}.xsh").read_bytes()))
        for kind, sizes in ((D3D12, (72,)), (VULKAN, (68, 66))):
            p = d / f"{TITLE}.{kind}"
            if not p.is_file():
                continue
            b = p.read_bytes()
            if HEADS.setdefault(kind, b[:12]) != b[:12]:
                sys.exit(f"{p}: another version than the first storage")
            right = lambda o, n: o + n <= len(b) and xxh3(b[o + 8:o + n]) == struct.unpack_from("<Q", b, o)[0]   # noqa: B023,E731
            size = next((n for n in sizes if right(12, n)), None)
            for o in range(12, len(b), size) if size else ():
                if not right(o, size):
                    break
                (d3d12 if kind == D3D12 else vk).add(b[o:o + size] if kind == D3D12 else vulkan_read(b[o:o + size]))
    return known, d3d12, vk


def place(code, blobs):
    """(words that differ, blob, offset, their indices): the place with the fewest."""
    for i, b in enumerate(blobs):
        o = b.find(code)
        if o >= 0:
            return 0, i, o, []
    n, seen = len(code) // 4, set()
    for i, b in enumerate(blobs):
        for w in range(n - 2):
            piece = code[4 * w:4 * w + 12]
            if piece.count(0) > 8:
                continue
            o, k = b.find(piece), 0
            while o >= 0 and k < 50:
                if o >= 4 * w and o - 4 * w + len(code) <= len(b):
                    seen.add((i, o - 4 * w))
                o, k = b.find(piece, o + 1), k + 1
    best = None
    for i, o in sorted(seen):
        diff = [w for w in range(n) if blobs[i][o + 4 * w:o + 4 * w + 4] != code[4 * w:4 * w + 4]]
        if best is None or len(diff) < best[0]:
            best = (len(diff), i, o, diff)
    return best


def make(a):
    known, d3d12, vk = read_all(a.storage)
    image = Path(a.image).read_bytes()
    blobs = [(Path(a.game) / f).read_bytes() for f in FILES] + [image]
    rows, patches, left_out = [], [], []
    for h, (pixel, code) in sorted(known.items()):
        r = place(code, blobs)
        if r is None or r[0] * 2 > len(code) // 4:
            left_out.append(h)
            continue
        rows.append([h, pixel, r[1], r[2], len(code) // 4, len(patches), r[0]])
        patches += [(w, struct.unpack_from("<I", code, 4 * w)[0]) for w in r[3]]
    img = [(r[3], r[3] + r[4] * 4) for r in rows if r[2] == 2]
    lo, hi = (min(x for x, _ in img), max(y for _, y in img)) if img else (0, 0)
    for r in rows:
        if r[2] == 2:
            r[3] -= lo
    good = {r[0] for r in rows}
    t = ["#pragma once", "// Made by tools/r3hd_first_shaders.py make; see r3hd_first_shaders.h. Places, changed words and render states: no shader code.",
         '#include "r3hd_first_shaders.h"', "namespace r3hd_first {", "inline constexpr Source kSources[] = {"]
    t += [f'  {{"{f}", 0, {len(b)}, 0x{fnv(b):016X}ull}},' for f, b in zip(FILES, blobs)]
    if img:
        t.append(f"  {{nullptr, 0x{IMAGE_BASE + lo:08X}, {hi - lo}, 0x{fnv(image[lo:hi]):016X}ull}},")
    t += ["};", "inline constexpr Shader kShaders[] = {"]
    t += [f"  {{0x{h:016X}ull, {p}, {s}, {o}, {w}, {pf}, {pn}}}," for h, p, s, o, w, pf, pn in rows]
    t += ["};", "inline constexpr Patch kPatches[] = {"]
    t += ["  " + " ".join(f"{{{w}, 0x{v:08X}}}," for w, v in patches[i:i + 8]) for i in range(0, len(patches), 8)]
    t.append("};")
    ok = lambda vs, ps: vs in good and (not ps or ps in good)   # noqa: E731
    d3d12 = sorted(r for r in d3d12 if ok(*struct.unpack_from("<Q8xQ", r, 8)))
    vk = sorted({v for v in vk if ok(v[0], v[2])} | {v for r in d3d12 for v in vulkan(r)})
    head = lambda k: ", ".join(f"0x{x:08X}" for x in struct.unpack("<3I", HEADS[k]))   # noqa: E731

    def array(name, recs):
        return [f"inline constexpr uint8_t {name}[] = {{"] + ["  " + ",".join(map(str, r)) + "," for r in recs] + ["};"]
    t += ["#ifdef _WIN32", *array("kPipelinesD3D12", d3d12), *array("kPipelinesVulkan", [vulkan_write(v, 68) for v in vk]),
          "inline constexpr Pipelines kPipelines[] = {", f'  {{"{D3D12}", {{{head(D3D12)}}}, 72, kPipelinesD3D12, {len(d3d12)}}},',
          f'  {{"{VULKAN}", {{{head(VULKAN)}}}, 68, kPipelinesVulkan, {len(vk)}}},', "};",
          "#else  // the same pipelines, packed as the other compilers do it", *array("kPipelinesPacked", [vulkan_write(v, 66) for v in vk]),
          "inline constexpr Pipelines kPipelines[] = {", f'  {{"{VULKAN}", {{{head(VULKAN)}}}, 66, kPipelinesPacked, {len(vk)}}},', "};", "#endif"]
    print("pipelines: Direct3D 12", len(d3d12), "Vulkan", len(vk))
    t += [f"inline constexpr Table kTable{{kSources, {2 + bool(img)}, kShaders, {len(rows)}, kPatches, kPipelines, "
          "uint32_t(sizeof(kPipelines) / sizeof(kPipelines[0]))};", "}  // namespace r3hd_first"]
    Path(a.out).write_bytes(("\n".join(t) + "\n").encode())
    print("shaders", len(rows), "of", len(known), "patched words", len(patches), "left out", [hex(x) for x in left_out], "->", a.out)
    return 0


def compare(a):
    _, d3d12, vk = read_all(a.storage)
    made = {v for r in d3d12 for v in vulkan(r)}
    print(f"R3HD_FIRST_SHADERS recorded Vulkan pipelines {len(vk)}, said exactly by the conversion {len(vk & made)}, converted {len(made)} from {len(d3d12)}")
    for v in sorted(vk - made):
        near = max(made, key=lambda m: (m[0] == v[0], m[2] == v[2], sum(x == y for x, y in zip(m, v))))
        print("  not said:", " ".join(f"{x:x}" for x in v[:6]), "| nearest:", " ".join(f"{x:x}" for x in near[:6]), "| targets equal:", near[6] == v[6])
    return 0


def check(path=HEADER):
    s = path.read_text(encoding="utf-8")
    rows = [tuple(int(x, 0) for x in m.groups()) for m in
            re.finditer(r"^  \{(0x[0-9A-F]{16})ull, (\d), (\d), (\d+), (\d+), (\d+), (\d+)\},$", s, re.M)]
    patches = re.findall(r"\{(\d+), 0x[0-9A-F]{8}\},", s)
    sources = re.findall(r'^  \{(?:"([^"]+)"|nullptr), (?:0|0x[0-9A-F]{8}), (\d+), 0x[0-9A-F]{16}ull\},$', s, re.M)
    good, at = {r[0] for r in rows}, 0
    bad, lists = [], {}
    for r in rows:
        if r[5] != at or r[6] * 2 > r[4] or r[3] + r[4] * 4 > int(sources[r[2]][1]):
            bad.append(hex(r[0]))
        at += r[6]
    if at != len(patches) or len(good) != len(rows):
        bad.append("patches")
    for m in re.finditer(r'\{"([\w.]+)", \{[^}]+\}, (\d+), (\w+), (\d+)\},', s):
        body = s.split(f"uint8_t {m[3]}[] = {{\n")[1].split("};")[0].strip().splitlines()
        for line in body:
            b = bytes(int(x) for x in line.strip(" ,").split(","))
            if len(b) != int(m[2]) or xxh3(b[8:]) != struct.unpack_from("<Q", b, 0)[0] or struct.unpack_from("<Q", b, 8)[0] not in good or struct.unpack_from("<Q", b, 24)[0] not in good | {0}:
                bad.append(m[1])
                break
        if len(body) != int(m[4]):
            bad.append(m[1] + " count")
        lists[m[2]] = [b"" if m[2] == "72" else repr(vulkan_read(bytes(int(x) for x in line.strip(" ,").split(",")))) for line in body]
    if set(lists) != {"72", "68", "66"} or lists["68"] != lists["66"]:
        bad.append("the Vulkan lists differ")
    print(f"R3HD_FIRST_SHADERS {'PASS' if rows and not bad else 'FAIL'} shaders={len(rows)} patched_words={len(patches)} pipelines={[(k, len(v)) for k, v in lists.items()]} {bad or ''}")
    return 0 if rows and not bad else 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["make", "check", "compare"])
    p.add_argument("--storage", action="append", default=[])
    p.add_argument("--game")
    p.add_argument("--image")
    p.add_argument("--out", default=str(HEADER))
    a = p.parse_args()
    return check() if a.cmd == "check" else make(a) if a.cmd == "make" else compare(a)


if __name__ == "__main__":
    sys.exit(main())
