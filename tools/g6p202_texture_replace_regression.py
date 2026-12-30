"""G6-P202 (D-428): permanent regression of the high-resolution texture replacement.

Runs without game data, a GPU or a game process:
  1. builds and runs tools/g6p202_texture_replace_test.cpp (manifest parser, DDS / PNG preparation, block flips,
     BC1 / BC3 encoders, sampler window, XXH64) against the pinned SDK's vendored xxHash and stb_image;
  2. checks the mod compiler side (tools/r3hd_mods.py): the pure-Python XXH64 equals the runtime's, `hires`
     header checks and scales, per-entry winner / shadowing / composed-byte identity, and that the manifest it
     writes is accepted by the runtime's parser;
  3. checks the launcher handoff (tools/play.ps1) and, when the chain has been replayed into this tree, that the
     SDK carries the patch (installed headers identical to tools/, every hook present once).
G6-P203 (D-429) adds: manifest version 2 (xform), HD+ correction identities (fixture; and, when the private game data
is present, all of the runtime tables' corrected pages reproduced byte-exactly), shared-pixel and skipped-bundle notes.
Prints G6P202_TEXTURE_REPLACE_REGRESSION PASS|FAIL. Synthetic data only; temporary files under private/work.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
SDK = ROOT / "external" / "rexglue-sdk"
WORK = ROOT / "private" / "work" / "g6p202"
sys.path.insert(0, str(TOOLS))
import r3hd_mods as M  # noqa: E402

fails = []


def check(name, cond, detail=""):
    if not cond:
        fails.append(f"{name} {detail}".strip())
    print(f"  {'ok  ' if cond else 'FAIL'} {name}{(' ' + detail) if detail and not cond else ''}")


def png_bytes(w, h, rgba=None):
    rgba = rgba or bytes([200, 100, 50, 255]) * (w * h)
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def dds_bytes(w, h, fourcc=b"DXT5", dx10=None, caps2=0):
    hdr = bytearray(128)
    hdr[0:4] = b"DDS "
    struct.pack_into("<IIII", hdr, 4, 124, 0x1007, h, w)
    struct.pack_into("<I", hdr, 76, 32)
    struct.pack_into("<I4s", hdr, 80, 0x4, b"DX10" if dx10 is not None else fourcc)
    struct.pack_into("<II", hdr, 108, 0x1000, caps2)
    if dx10 is not None:
        hdr += struct.pack("<IIIII", dx10, 3, 0, 1, 0)
    return bytes(hdr) + bytes(max(8, (w // 4) * (h // 4) * 16))


def find_clang():
    c = shutil.which("clang++")
    if c:
        return c
    for p in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LLVM" / "bin" / "clang++.exe",):
        if p.exists():
            return str(p)
    return None


def build_unit_test():
    print("unit test (C++):")
    clang = find_clang()
    check("clang++ available", clang is not None)
    if not clang:
        return None
    WORK.mkdir(parents=True, exist_ok=True)
    exe = WORK / "g6p202_texture_replace_test.exe"
    # The SDK builds as C++17; the core must compile there and as C++20.
    for std in ("c++17", "c++20"):
        r = subprocess.run([clang, f"-std={std}", "-O1", "-Wall", "-Werror", "-Wno-unused-function",
                            "-D_CRT_SECURE_NO_WARNINGS", f"-I{TOOLS}", f"-I{SDK / 'thirdparty' / 'xxHash'}",
                            f"-I{SDK / 'thirdparty' / 'stb'}", str(TOOLS / "g6p202_texture_replace_test.cpp"),
                            "-o", str(exe)], capture_output=True, text=True)
        check(f"compiles ({std}, -Werror)", r.returncode == 0, (r.stdout + r.stderr)[-1500:])
        if r.returncode:
            return None
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print("    " + r.stdout.strip().replace("\n", "\n    "))
        check(f"unit test passes ({std})", r.returncode == 0 and "G6P202_TEXTURE_REPLACE_TEST PASS" in r.stdout)
    # The D3D12 manager compiles on its own (as the SDK includes it: rex/ prefix, NOMINMAX), warnings as errors.
    syn = WORK / "syn"
    (syn / "rex").mkdir(parents=True, exist_ok=True)
    for name in ("g6p202_texture_replace.h", "g6p202_texture_replace_d3d12.h"):
        shutil.copyfile(TOOLS / name, syn / "rex" / name)
    (syn / "t.cpp").write_text("#define XXH_INLINE_ALL\n#define STB_IMAGE_STATIC\n#define STB_IMAGE_IMPLEMENTATION\n"
                               "#include <rex/g6p202_texture_replace_d3d12.h>\n"
                               "int main() { r3hd_texrepl::Manager m; return m.enabled() ? 1 : 0; }\n")
    r = subprocess.run([clang, "-std=c++17", "-fsyntax-only", "-Wall", "-Werror", "-Wno-unused-function",
                        "-Wno-missing-field-initializers", "-DNOMINMAX", "-DWIN32_LEAN_AND_MEAN",
                        "-D_CRT_SECURE_NO_WARNINGS", f"-I{syn}", f"-I{SDK / 'thirdparty' / 'xxHash'}",
                        f"-I{SDK / 'thirdparty' / 'stb'}", str(syn / "t.cpp")], capture_output=True, text=True)
    check("D3D12 manager header compiles (c++17, -Werror)", r.returncode == 0, (r.stdout + r.stderr)[-1500:])
    return exe


def python_side(exe):
    print("mod compiler (tools/r3hd_mods.py):")
    check("xxh64 empty", M.xxh64(b"") == 0xEF46DB3751D8E999)
    check("xxh64 abc", M.xxh64(b"abc") == 0x44BC2CF5AD770999)
    check("xxh64 1280 bytes (same vector as the C++ test)", M.xxh64(bytes(range(256)) * 5) == 0xAFC184AD7938A354)
    check("xxh64 tails (1..40 bytes) are deterministic and distinct",
          len({M.xxh64(bytes(range(n))) for n in range(41)}) == 41)
    check(".dds allowed", ".dds" in M.ALLOWED_EXT)
    check("texture keys", {"hires", "hires_compress"} <= M.TEXTURE_KEYS)

    def refused(fn, code=None):
        try:
            fn()
        except M.Refusal as e:
            return code is None or e.code == code
        return False
    check("png header", M.hires_header(png_bytes(64, 32), "t") == (64, 32, "png"))
    check("dds BC3 header", M.hires_header(dds_bytes(64, 32), "t") == (64, 32, "dds-bc"))
    check("dds DX10 BC1 header", M.hires_header(dds_bytes(64, 32, dx10=71), "t") == (64, 32, "dds-bc"))
    check("dds sRGB refused", refused(lambda: M.hires_header(dds_bytes(64, 32, dx10=78), "t"), "BAD_IMAGE"))
    check("dds BC7 refused", refused(lambda: M.hires_header(dds_bytes(64, 32, dx10=98), "t"), "UNSUPPORTED"))
    check("dds cube refused", refused(lambda: M.hires_header(dds_bytes(64, 32, caps2=0xFE00), "t")))
    check("dds BC side not multiple of 4 refused", refused(lambda: M.hires_header(dds_bytes(66, 32), "t")))
    check("not a picture refused", refused(lambda: M.hires_header(b"GIF89a" + bytes(40), "t"), "BAD_IMAGE"))
    check("too large refused", refused(lambda: M.hires_header(png_bytes(1, 1)[:16] + struct.pack(">II", 9000, 8)
                                                              + png_bytes(1, 1)[24:], "t")))
    check("scale 4", M.hires_scale(1024, 512, 256, 128, "t") == 2)
    check("scale 3 refused", refused(lambda: M.hires_scale(768, 384, 256, 128, "t")))
    check("uneven scale refused", refused(lambda: M.hires_scale(1024, 256, 256, 128, "t")))

    # manifest parsing of a package
    def manifest(overrides, extra=None):
        import json
        files = {"mod.json": json.dumps({"format": 1, "id": "test.hires", "name": "t", "version": "1.0.0",
                                         "target": {"title_id": M.TITLE_ID, "releases": ["x360-xbla-5841123F-v1"],
                                                    "min_port_version": "0.0.1"},
                                         "overrides": overrides}).encode()}
        files.update(extra or {})
        return M.parse_manifest(files)
    hi = {"pics/hi.png": png_bytes(8, 8)}
    ok = True
    try:
        manifest([{"type": "texture", "entry": "menu\\x.dds", "hires": "pics/hi.png"}], hi)
    except M.Refusal as e:
        ok = False
        print("    ", e.code, e.detail)
    check("hires-only texture override accepted", ok)
    check("texture without image or hires refused",
          refused(lambda: manifest([{"type": "texture", "entry": "menu\\x.dds"}], hi), "BAD_MANIFEST"))
    check("hires_compress without hires refused",
          refused(lambda: manifest([{"type": "texture", "entry": "menu\\x.dds", "image": "pics/hi.png",
                                     "hires_compress": True}], hi), "BAD_MANIFEST"))
    check("hires_compress must be boolean",
          refused(lambda: manifest([{"type": "texture", "entry": "menu\\x.dds", "hires": "pics/hi.png",
                                     "hires_compress": "yes"}], hi), "BAD_MANIFEST"))
    check("image must stay .png",
          refused(lambda: manifest([{"type": "texture", "entry": "menu\\x.dds", "image": "pics/hi.dds"}],
                                   {"pics/hi.dds": dds_bytes(8, 8)}), "BAD_MANIFEST"))
    check("hires missing from package refused",
          refused(lambda: manifest([{"type": "texture", "entry": "menu\\x.dds", "hires": "pics/nope.png"}], hi),
                  "BAD_MANIFEST"))

    # winner, shadowing, composed identity and the manifest the runtime reads
    WORK.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="g6p202_reg_", dir=WORK))
    try:
        btf = tmp / "game" / "fix.btf"
        btf.parent.mkdir(parents=True)
        game_bytes = bytes((i * 7) & 0xFF for i in range(4096))
        btf.write_bytes(game_bytes)
        paths = {"mods": tmp / "mods çğ", "cache": tmp / "cache", "game": tmp / "game"}
        for mid in ("hi.top", "hi.low", "img.only"):
            d = M.installed_dir(paths, mid) / "pics"
            d.mkdir(parents=True)
            (d / "a.png").write_bytes(png_bytes(64, 64))
        o1, s1 = 1024, 512

        def hires(entry, scale_log2=2, compress=True, fmt="DXT5", kind="png", w=16, h=16):
            return {"btf": btf, "entry": entry, "o1": o1, "s1": s1, "o2": 3072, "s2": 256, "w": w, "h": h,
                    "fmt": fmt, "kind": kind, "rel": "pics/a.png", "compress": compress, "scale_log2": scale_log2}
        tgt = (os.path.abspath(btf), "menu\\a.dds")
        applied = {"hi.top": ({"_tex_targets": {tgt}, "_hires": [hires("menu\\a.dds")]}, []),
                   "hi.low": ({"_tex_targets": {tgt}, "_hires": [hires("menu\\a.dds", 1, False)]}, []),
                   "img.only": ({"_tex_targets": set(), "_hires": []}, [])}
        patch = bytes(range(64))
        ranges = [(str(btf), o1 + 100, patch, "img.only")]
        rows, per = M.compile_hires(paths, ["hi.top", "hi.low", "img.only"], applied, ranges)
        composed = bytearray(game_bytes[o1:o1 + s1])
        composed[100:164] = patch
        check("one row for the entry", len(rows) == 1, str(rows))
        check("identity = XXH64 of the composed guest bytes",
              rows and rows[0][3] == f"{M.xxh64(bytes(composed)):016x}")
        check("identity differs from the untouched bytes",
              rows and rows[0][3] != f"{M.xxh64(game_bytes[o1:o1 + s1]):016x}")
        check("highest priority wins", rows and rows[0][8] == "hi.top" and rows[0][4] == 4 and rows[0][5] == "c"
              and rows[0][6] == "none")
        check("lower hires reported as shadowed", per["hi.low"][0] == 0 and per["hi.low"][1]
              and "by hi.top" in per["hi.low"][1][0])
        # a higher mod with an exact-size image only (no hires) shadows a lower hires of the same entry
        applied2 = {"img.top": ({"_tex_targets": {tgt}, "_hires": []}, []),
                    "hi.low": ({"_tex_targets": {tgt}, "_hires": [hires("menu\\a.dds")]}, [])}
        rows2, per2 = M.compile_hires(paths, ["img.top", "hi.low"], applied2, [])
        check("a higher image-only override shadows a lower hires", not rows2 and per2["hi.low"][1])

        # G6-P203 (D-429): HD+ correction identities, shared pixels, skipped bundles
        saved = M._CORRECTIONS
        try:
            import r3hd_beam_color as beam_ref
            M._CORRECTIONS = {("fix.btf", o1): ("beam", (o1, s1, 3072, 256))}
            one = {"hi.top": ({"_tex_targets": {tgt}, "_hires": [hires("menu\\a.dds", fmt="DXT1", w=32, h=32)]}, [])}
            r3, p3 = M.compile_hires(paths, ["hi.top"], one, [])
            base = game_bytes[o1:o1 + s1]
            check("a corrected page gets a second row: the corrected bytes' identity with the xform",
                  len(r3) == 2 and r3[0][6] == "none" and r3[1][6] == "beam"
                  and r3[1][3] == f"{M.xxh64(beam_ref.blob(base)):016x}" and p3["hi.top"][0] == 1, str(r3))
            r4, _ = M.compile_hires(paths, ["hi.top"], one, [(str(btf), 3072 + 8, b"\0" * 8, "x")])
            check("a mod range on the page (base or mips) leaves only the composed identity (the runtime then refuses "
                  "the correction)", len(r4) == 1 and r4[0][6] == "none", str(r4))
            dds = {"hi.top": ({"_tex_targets": {tgt}, "_hires": [hires("menu\\a.dds", fmt="DXT1", w=32, h=32,
                                                                         kind="dds-bc")]}, [])}
            r5, p5 = M.compile_hires(paths, ["hi.top"], dds, [])
            check("a block-compressed DDS cannot take a colour correction: one row and a note",
                  len(r5) == 1 and any("colour restoration" in n for n in p5["hi.top"][2]), str(p5))
            M._CORRECTIONS = {("fix.btf", o1): ("flipv", (o1, s1, 3072, 256))}
            r6, _ = M.compile_hires(paths, ["hi.top"], one, [])
            flipped = M.corrected_base("flipv", base, 32, 32, "DXT1")
            page = bytes((i * 13 + (i >> 8)) & 0xFF for i in range(M.layout(32, 32, "DXT1")[0]))
            check("an orientation-corrected page gets a flipv row; the mirror is its own inverse",
                  len(r6) == 2 and r6[1][6] == "flipv" and r6[1][3] == f"{M.xxh64(flipped):016x}"
                  and M.corrected_base("flipv", M.corrected_base("flipv", page, 32, 32, "DXT1"), 32, 32, "DXT1")
                  == page != M.corrected_base("flipv", page, 32, 32, "DXT1"), str(r6))
        finally:
            M._CORRECTIONS = saved
        two = {"hi.top": ({"_tex_targets": {tgt, (tgt[0], "menu\\b.dds")},
                           "_hires": [hires("menu\\a.dds"), hires("menu\\b.dds")]}, [])}
        r7, p7 = M.compile_hires(paths, ["hi.top"], two, [])
        check("two entries with the same pixels: one row, the first picture serves both, reported",
              len(r7) == 1 and p7["hi.top"][0] == 1
              and any("menu\\a.dds has the same pixels" in n for n in p7["hi.top"][2]), str(p7))
        # small textures: the padding behind the last block is not part of the identity (the runtime never hashes it)
        size = M.layout(64, 64, "DXT1")[0]
        small = bytes((i * 11 + (i >> 8)) & 0xFF for i in range(size))
        (tmp / "game" / "small.btf").write_bytes(small)
        st = (os.path.abspath(tmp / "game" / "small.btf"), "menu\\s.dds")
        entry = {**hires("menu\\s.dds", fmt="DXT1", w=64, h=64), "btf": tmp / "game" / "small.btf", "o1": 0, "s1": size,
                 "o2": 0, "s2": 0}
        rs, _ = M.compile_hires(paths, ["hi.top"], {"hi.top": ({"_tex_targets": {st}, "_hires": [entry]}, [])}, [])
        check("a 64x64 texture is identified by the bytes the GPU reads (3968 of 8192)",
              size == 8192 and len(rs) == 1 and rs[0][3] == f"{M.xxh64(small[:3968]):016x}", str(rs))
        check("with sides of 128 and its multiples that is the whole blob",
              all(len(M.read_part(bytes(M.layout(w, h, f)[0]), w, h, f)) == M.layout(w, h, f)[0]
                  for f in ("DXT1", "DXT5") for w, h in ((128, 128), (256, 512), (1024, 128))))
        # the kept hashes (PR 27): a damaged file is made anew, a kept hash is used, nothing else stays behind
        kept = Path(paths["cache"]) / "xxh64_cache.json"
        one_small = {"hi.top": ({"_tex_targets": {st}, "_hires": [entry]}, [])}
        good = kept.read_bytes()
        for bad in (good[:-9], b"[1]", b'{"x": "y"}', b"\xff\xfe"):
            kept.write_bytes(bad)
            again, _ = M.compile_hires(paths, ["hi.top"], one_small, [])
            check(f"a damaged list of kept hashes ({bad[:12]!r}) is made anew",
                  again == rs and rs[0][3] in kept.read_text(encoding="utf-8"), str(again))
        real_hash = M.xxh64
        M.xxh64 = lambda *_: (_ for _ in ()).throw(AssertionError("hashed again"))
        try:
            check("a kept hash is not computed again", M.compile_hires(paths, ["hi.top"], one_small, [])[0] == rs)
        finally:
            M.xxh64 = real_hash
        check("no temporary file stays", not list(kept.parent.glob("*.tmp*")))
        held = tmp / "held.txt"
        held.write_text("old")
        (tmp / "held.tmp").write_text("new")
        reader = open(held)  # Windows refuses to replace a file that is open; the tool waits for it
        timer = threading.Timer(0.3, reader.close)
        timer.start()
        M.replace_file(tmp / "held.tmp", held)
        timer.join()
        check("a plan that is being read is replaced once it is free", held.read_text() == "new")
        sk = hires("menu\\a.dds")
        sk["skipped"] = ["transit_6"]
        r8, p8 = M.compile_hires(paths, ["hi.top"], {"hi.top": ({"_tex_targets": {tgt}, "_hires": [sk]}, [])}, [])
        check("a bundle skipped for a missing texture record is reported",
              any("not in transit_6" in n for n in p8["hi.top"][2]), str(p8))
        M.write_texture_manifest(tmp / "v2", r3)
        check("version 2 manifest", (tmp / "v2" / M.TEXREPL_NAME).read_text(encoding="utf-8")
              .startswith("R3HD_TEXTURE_REPLACE 2"))
        out = tmp / "plan çğ"
        mf = M.write_texture_manifest(out, rows + [("DXT1", 32, 16, "00000000000000ff", 2, "u", "lockon", 10, "hi.top",
                                                    str((M.installed_dir(paths, "hi.top") / "pics" / "a.png")
                                                        .resolve()))])
        check("manifest written", bool(mf) and Path(mf).is_file())
        if exe and mf:
            r = subprocess.run([str(exe), "parse", mf], capture_output=True, text=True)
            check("runtime parser accepts the compiler's manifest (non-ASCII paths)",
                  r.returncode == 0 and "G6P202_PARSE ok entries=2 budget_mb=1024" in r.stdout, r.stdout + r.stderr)
            check("runtime reads the same identity",
                  rows and f"16 16 {rows[0][3]} 4 c x0" in r.stdout, r.stdout)
            check("runtime reads the xform", "32 16 00000000000000ff 2 u x3 10 hi.top" in r.stdout, r.stdout)
        check("no rows -> manifest removed", M.write_texture_manifest(out, []) == "" and not Path(mf).exists())
        check("path with a line break refused",
              refused(lambda: M.write_texture_manifest(out, [("DXT5", 16, 16, "0" * 16, 2, "c", "none", 1, "m",
                                                               "C:\\a\nb")]),
                      "UNSAFE_PACKAGE"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def texpack_build():
    """G6-P203 (D-429): tools/r3hd_texpack.py build on synthetic pictures: scales from the index, every unusable picture
    reported (not a multiple, unchanged, unknown, unreadable), versions keep their bundles, packages split by size."""
    print("pack tool (tools/r3hd_texpack.py build):")
    import json
    import os as _os
    import r3hd_texpack as TP
    WORK.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="g6p203_pack_", dir=WORK))
    try:
        src = tmp / "src çğ"
        (src / "wood").mkdir(parents=True)
        index = {"wood/a.png": {"entry": "wood\\a.dds", "width": 128, "height": 128, "format": "DXT1", "bundles": "all"},
                 "wood/b.png": {"entry": "wood\\b.dds", "width": 64, "height": 32, "format": "DXT5", "bundles": "all"},
                 "wood/c.png": {"entry": "wood\\c.dds", "width": 64, "height": 64, "format": "DXT1", "bundles": "all"},
                 "l5__x_2.png": {"entry": "l5.dds", "width": 32, "height": 32, "format": "DXT1",
                                "bundles": ["GAMEDATAbin/x/x_2"], "versions": 2},
                 "wood/d.png": {"entry": "wood\\d.dds", "width": 64, "height": 64, "format": "DXT1", "bundles": "all"}}
        (src / "textures.json").write_text(json.dumps({"format": 1, "textures": index}), encoding="utf-8")
        noise = lambda n: bytes(_os.urandom(n))  # noqa: E731 (incompressible: forces the split)
        (src / "wood" / "a.png").write_bytes(png_bytes(1024, 1024, noise(1024 * 1024 * 4)))   # 8x, > 1 MB
        (src / "wood" / "b.png").write_bytes(png_bytes(96, 48))                             # 1.5x: refused
        (src / "wood" / "c.png").write_bytes(png_bytes(64, 64))                             # unchanged: skipped
        (src / "l5__x_2.png").write_bytes(png_bytes(512, 512, noise(512 * 512 * 4)))        # 16x: refused
        (src / "wood" / "d.dds").write_bytes(dds_bytes(128, 128, b"DXT1") + bytes(128 * 128 // 2))  # 2x DDS
        (src / "wood" / "e.png").write_bytes(png_bytes(64, 64))                             # unknown name
        (src / "wood" / "f.png").write_bytes(b"not a picture")
        (src / "wood" / "g@h.png").write_bytes(png_bytes(128, 128))                       # a path no mod may hold
        index["wood/g@h.png"] = dict(index["wood/c.png"], entry="wood\\g@h.dds")
        index["wood/f.png"] = dict(index["wood/a.png"], entry="wood\\f.dds")
        (src / "textures.json").write_text(json.dumps({"format": 1, "textures": index}), encoding="utf-8")
        paths = {"game": tmp / "game", "mods": tmp / "mods", "cache": tmp / "cache"}
        res = TP.cmd_build(src, tmp / "out", "t.pack", "T", "1.0.0", None, True, 1, paths)
        rep = json.loads((tmp / "out" / "report.json").read_text(encoding="utf-8"))
        probs = {p["file"]: p["problem"] for p in rep["problems"]}
        check("pack: usable pictures become hires overrides (8x PNG, 2x DDS)", res["textures"] == 2, str(res))
        check("pack: a 1.5x picture, a 16x picture, an unknown name, an unreadable file and a path no mod may "
              "hold are reported",
              set(probs) == {"wood/b.png", "l5__x_2.png", "wood/e.png", "wood/f.png", "wood/g@h.png"}, str(probs))
        check("pack: an unchanged export is left out silently", "wood/c.png" not in probs)
        check("pack: split at the package size", len(res["packages"]) == 2 and
              [p["id"] for p in res["packages"]] == ["t.pack.part1", "t.pack.part2"], str(res["packages"]))
        mans = [json.loads((Path(p["package"]) / "mod.json").read_text(encoding="utf-8")) for p in res["packages"]]
        ov = [o for m in mans for o in m["overrides"]]
        check("pack: overrides name the entry and the copied picture", {o["entry"] for o in ov} ==
              {"wood\\a.dds", "wood\\d.dds"} and all((Path(p["package"]) / o["hires"]).is_file()
                                                     for p, m in zip(res["packages"], mans) for o in m["overrides"]))
        files = {"mod.json": (Path(res["packages"][0]["package"]) / "mod.json").read_bytes()}
        for o in mans[0]["overrides"]:
            files[o["hires"]] = (Path(res["packages"][0]["package"]) / o["hires"]).read_bytes()
        try:
            M.parse_manifest(files)
            ok = True
        except M.Refusal as x:
            ok = x.code == "BAD_MANIFEST" and "release" in x.detail
        check("pack: the package's mod.json is valid for the mod tool", ok)
        bad_paths = []
        for p_ in res["packages"]:
            for f_ in Path(p_["package"]).rglob("*"):
                try:
                    M.check_member_name(f_.relative_to(p_["package"]).as_posix())
                except M.Refusal:
                    bad_paths.append(str(f_))
        check("pack: every file of every package has a path the mod tool accepts", not bad_paths, str(bad_paths))
        check("pack: export names a version `<name>__<bundle>.png` (a path a mod may hold)",
              TP.safe_rel("l5.dds", "x_2") == "l5__x_2.png")
        index2 = {"l5__x_2.png": index["l5__x_2.png"]}
        (src / "textures.json").write_text(json.dumps({"format": 1, "textures": index2}), encoding="utf-8")
        (src / "l5__x_2.png").write_bytes(png_bytes(64, 64))
        r2 = TP.cmd_build(src, tmp / "out2", "t.pack", "T", "1.0.0", None, False, 240, paths)
        m2 = json.loads((Path(r2["packages"][0]["package"]) / "mod.json").read_text(encoding="utf-8"))
        check("pack: a version keeps its bundles; --compress no sets hires_compress false",
              m2["overrides"][0].get("bundles") == ["GAMEDATAbin/x/x_2"]
              and m2["overrides"][0].get("hires_compress") is False and r2["packages"][0]["id"] == "t.pack", str(m2))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def corrections_on_game_data():
    """When the private game data is present: every page of the runtime's correction tables is reproduced by the
    compiler's transforms, byte-exactly (the FNV-1a hashes the runtime checks, before and after)."""
    game = ROOT / "private" / "extracted" / "5841123F"
    if not game.is_dir():
        print("  (no private game data: correction pages not checked against the game)")
        return
    import re

    def fnv(d):
        h = 0xCBF29CE484222325
        for x in d:
            h = ((h ^ x) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
        return h
    want, arrays = {}, {}
    for _, name in M.CORRECTION_HEADERS:
        text = (TOOLS / name).read_text(encoding="utf-8")
        for am in re.finditer(r"constexpr Page (k\w+)\[\] = \{(.*?)\n\};", text, re.S):
            for pm in re.finditer(r'\{"[^"]+", \{(0x[0-9A-Fa-f]+), 0x[0-9A-Fa-f]+\}, \{0x[0-9A-Fa-f]+, 0x[0-9A-Fa-f]+\},'
                                  r'\s*\{(0x[0-9A-Fa-f]+)ull, 0x[0-9A-Fa-f]+ull\}, \{(0x[0-9A-Fa-f]+)ull', am.group(2)):
                want[(am.group(1), int(pm.group(1), 16))] = (int(pm.group(2), 16), int(pm.group(3), 16))
        for bm in re.finditer(r'\{"([^"]+\.btf)", \d+, (k\w+), ', text):
            arrays.setdefault(bm.group(1).lower(), []).append(bm.group(2))
    ok, kinds = 0, {}
    pages = M.correction_pages()
    for (btf, o1), (xform, (_, s1, _, _)) in pages.items():
        bhf = next(game.rglob(btf[:-4] + ".bhf"))
        e = next(x for x in M.bhf_entries(bhf) if x[2] == o1)
        w, h, fl = M.texture_record(M.bundle_level_file(bhf), e[0])
        fmt = "DXT5" if fl & 8 else "DXT1"
        with open(bhf.with_suffix(".btf"), "rb") as f:
            f.seek(o1)
            base = f.read(s1)
        exp = next(want[(a, o1)] for a in arrays[btf] if (a, o1) in want)
        out = M.corrected_base(xform, base, w, h, fmt)
        good = fnv(base) == exp[0] and out is not None and fnv(out) == exp[1]
        ok += good
        kinds[xform] = kinds.get(xform, 0) + 1
    check(f"target: all {len(pages)} corrected pages of the runtime tables reproduced byte-exactly ({kinds})",
          ok == len(pages) and kinds.get("flipv") and kinds.get("beam") and kinds.get("lockon"), f"{ok}/{len(pages)}")


def launcher_and_sdk():
    print("launcher and SDK:")
    ps = (TOOLS / "play.ps1").read_text(encoding="utf-8")
    check("play.ps1 hands the manifest over", "$env:R3HD_TEXTURE_REPLACE = $(if ($texReplace)" in ps)
    check("play.ps1 restores the caller's values", "$env:R3HD_TEXTURE_REPLACE = $savedTexReplace" in ps
          and "$env:R3HD_TEXTURE_REPLACE_LOG = $savedTexReplaceLog" in ps)
    check("play.ps1: identification log only with -Diagnostics detailed",
          "$env:R3HD_TEXTURE_REPLACE_LOG = $(if ($Diagnostics -eq 'detailed') { '1' } else { $null })" in ps)
    bat = (TOOLS / "build_milestone8.bat").read_text(encoding="utf-8").replace("\r\n", "\n")
    check("build chain replays the patch", "python tools\\g6p202_texture_replace_patch.py || exit /b 1\n" in bat)
    check("build chain runs this regression", "python tools\\g6p202_texture_replace_regression.py || exit /b 1\n" in bat)
    # G6-P204 (D-431): the shipped mod tool reads the HD+ correction tables beside itself (app/tools); a payload
    # without them refused every launch plan of an installed or portable copy that had a larger-texture mod enabled.
    pl = json.loads((ROOT / "config" / "release" / "payload.json").read_text(encoding="utf-8"))["app_files"]
    allow = (ROOT / "config" / "release" / "payload_allowlist.json").read_text(encoding="utf-8")
    check("payload ships the HD+ correction tables the mod tool reads (app/tools, allow-listed)",
          all(pl.get(f"app/tools/{n}") == f"tools/{n}" and f'"app/tools/{n}"' in allow for _, n in M.CORRECTION_HEADERS)
          and all(pl.get(f"app/tools/{n}") for n in ("r3hd_mods.py", "r3hd_texpack.py", "r3hd_pcmod.py")))
    src = (TOOLS / "r3hd_mods.py").read_text(encoding="utf-8")
    check("the mod tool reads the HD+ tables only for a mod with a larger picture (lazy)",
          src.count("correction_pages()") == 2 and "corrections = None" in src)
    cpp = SDK / "src" / "graphics" / "d3d12" / "texture_cache.cpp"
    if not (cpp.exists() and "G6P202OnBaseLoaded" in cpp.read_text(encoding="utf-8")):
        print("  skip SDK checks: the chain has not been replayed into this tree")
        return
    for name in ("g6p202_texture_replace.h", "g6p202_texture_replace_d3d12.h"):
        check(f"installed {name} identical", (SDK / "include" / "rex" / name).read_bytes()
              == (TOOLS / name).read_bytes())
    text = cpp.read_text(encoding="utf-8")
    for needle in ("void D3D12TextureCache::G6P202OnBaseLoaded(Texture& texture)",
                   "void D3D12TextureCache::G6P202Pump()", "g6p202_->Collect(", "G6P202Pump();",
                   "#include <rex/g6p202_texture_replace_d3d12.h>"):
        check(f"texture_cache.cpp has {needle.split('(')[0][:60]} once", text.count(needle) == 1,
              f"count={text.count(needle)}")
    base = (SDK / "src" / "graphics" / "pipeline" / "texture" / "cache.cpp").read_text(encoding="utf-8")
    check("base cache calls the hook after a base load once",
          base.count("if (pending_load.load_base) {\n    G6P202OnBaseLoaded(texture);  // G6-P202 (D-428)") == 1)
    shm = (SDK / "include" / "rex" / "graphics" / "shared_memory.h").read_text(encoding="utf-8")
    check("shared_memory.h accessor once", shm.count("g6p202_memory()") == 1)
    vk = SDK / "src" / "graphics" / "vulkan" / "texture_cache.cpp"
    # G6-P206 (D-433): Vulkan texture cache now implements host-side texture replacement via g6p206_vulkan_modern_patch.py.
    if vk.exists():
        vk_text = vk.read_text(encoding="utf-8")
        check("Vulkan texture cache wires G6P202 via g6p202_texture_replace_vulkan.h (G6-P206)",
              "g6p202_texture_replace_vulkan.h" in vk_text and "VulkanTextureCache::G6P202OnBaseLoaded" in vk_text)


def main():
    print("G6-P202 texture replacement regression")
    exe = build_unit_test()
    python_side(exe)
    texpack_build()
    corrections_on_game_data()
    launcher_and_sdk()
    print(f"G6P202_TEXTURE_REPLACE_REGRESSION {'PASS' if not fails else 'FAIL'} failures={len(fails)}")
    for f in fails:
        print("  -", f)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
