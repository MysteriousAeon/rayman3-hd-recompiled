#!/usr/bin/env python3
"""G6-P301 (D-528): copies of a level's own objects (r3hd_object_copies.py), on a small made-up level. No game data, no window.

    python tools/g6p301_object_copies_regression.py            G6P301_OBJECT_COPIES PASS n/n
    python tools/g6p301_object_copies_regression.py --game DIR also every level of the person's own files, which are only read

The made-up level has five objects: two of one kind (twins) in the middle, one of another kind with nothing to compare it with, and
one at each end. Every damaged level must be refused, and every damaged result must fail the check of the finished files.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_object_copies as oc  # noqa: E402

R, BLOCK, WORLD = [], 0x4C0, oc.WORLD
SO = [0x2000 + BLOCK * i for i in range(5)]
PLACES = ((-1.0, -2.0, -3.0), (1.0, 2.0, 3.0), (4.0, 5.0, 6.0), (7.0, 8.0, 9.0), (10.0, 11.0, 12.0))


def check(what, ok):
    R.append(bool(ok))
    if not ok:
        print("FAIL", what)


def level(change=None):
    """The made-up level; change(words, slots, cross, transit) may damage it before it is put together."""
    size = 0x5000
    b, slots, cross, tl = bytearray(size), {}, [], bytearray(WORLD + 0x40)

    def point(o, t, f=1):
        oc.put32(b, o, t - 4)
        slots[o] = f
    names, records, links, copies = 0x4000, 0x4200, 0x4400, 0x4600
    model = 0x4800
    for i, so in enumerate(SO):
        oc.put32(b, so, 2)
        point(so + 4, so + 0x30)
        if i < 4:
            point(so + 0x14, SO[i + 1])
        if i:
            point(so + 0x18, SO[i - 1])
        point(so + 0x1C, WORLD, 2)
        point(so + 0x20, so + oc.MATRIX)
        point(so + 0x34, so + 0x60)                                   # the standard record of the object
        point(so + 0x40, model + (0 if i in (1, 2) else 0x40 * (i + 1)))          # data of its kind
        if i == 3:
            point(so + 0x44, model)                                   # another kind: other pointers
        oc.put32(b, so + 0x68, i)
        for k in (0xF8, 0x294, 0x498):
            b[so + k:so + k + 12] = struct.pack(">3f", *PLACES[i])
        for k in (oc.MATRIX, 0x260):                                  # the matrix, twice: a place without a direction
            b[so + k:so + k + 0x34] = struct.pack(">I", 2) + struct.pack(">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        e, r, q = names + 0x20 * i, records + 0x48 * i, links + 0x40 * i
        point(e + 0xC, 0x4A00 + 0x20 * i)
        point(e + 8, model)
        b[0x4A00 + 0x20 * i:0x4A08 + 0x20 * i] = b"object%d\0" % i
        point(r + 4, so)
        point(q + 8, so + oc.MATRIX)
        point(q + 0xC, copies + 0x60 * i)
        oc.put32(b, q + 0x10, oc.BACKUP_DATA)
        b[copies + 0x60 * i:copies + 0x60 * i + oc.BACKUP_DATA] = oc._swapped(b[so + oc.MATRIX:so + oc.MATRIX + oc.BACKUP_DATA])
        for at, step in ((e, 0x20), (r, 0x48)):
            if i < 4:
                point(at, at + step)
        if i < 4:
            point(q + 4, q + 0x44)
        if i:
            point(e + 4, e - 0x20)
    point(oc.PERSONAL, names)
    point(oc.PERSONAL + 4, names + 0x80)
    oc.put32(b, oc.PERSONAL + 8, 5)
    point(oc.RECORDS_REF, 0x4180)
    point(0x4180, records)
    point(0x4184, records + 4 * 0x48)
    oc.put32(b, 0x4188, 5)
    point(oc.BACKUPS, links + 4)
    point(oc.BACKUPS + 4, links + 0x104)
    cross += [(WORLD + 4, 2, SO[0] - 4, 1), (WORLD + 8, 2, SO[4] - 4, 1)]
    oc.put32(tl, WORLD + 0x10, 5)
    if change:
        change(b, slots, cross, tl, point)
    oc.put32(b, 0, len(cross))
    ptr = struct.pack(">I", len(slots)) + b"".join(struct.pack(">iI", f, o - 4) for o, f in slots.items()) \
        + b"".join(struct.pack(">IiIi", *c) for c in cross)
    return oc.Level(bytes(b), ptr, bytes(tl))


def described(lv, i):
    return oc.describe(lv, SO, SO[i], [SO[1], SO[2]] if i in (1, 2) else [SO[i]])


def refused(fn, text=""):
    try:
        fn()
    except oc.CopyError as x:
        return text in str(x)
    return False


def good():
    lv = level()
    d = described(lv, 2)
    check("the block, its pointers and its places are read", d["size"] == BLOCK and d["places"] == [0xF8, 0x294, 0x498]
          and d["position"] == PLACES[2] and [k for k, v in d["kinds"].items() if v == "own"] == [4, 0x20, 0x34]
          and [k for k, v in d["kinds"].items() if v == "shared"] == [0x40] and len(d["backups"]) == 1)
    out = oc.build(lv, [(d, (20.0, 21.0, 22.0)), (d, (30.0, 31.0, 32.0))])
    new = oc.Level(out["lvl"], out["ptr"], out["transit"])
    a, b = (c["at"] for c in out["copies"])
    know = oc.lists(new)
    check("both copies stand in the list of objects beside their original", know["world"] == [SO[0], SO[1], SO[2], b, a, SO[3], SO[4]])
    check("each has its own data and shares that of its kind", all(new.target(c + 4) == c + 0x30 and new.target(c + 0x20) == c + oc.MATRIX
          and new.target(c + 0x40) == 0x4800 for c in (a, b)))
    check("each has its own number, name, record and restored place", [oc.u32(new.lvl, c + 0x68) for c in (a, b)] == [5, 6]
          and len({oc._name_of(new, e) for e in know["personal"]}) == 7 and [new.target(r + 4) for r in know["records"]][-2:] == [a, b]
          and [new.target(x + 4) for x in know["links"]][-2:] == [a + oc.MATRIX, b + oc.MATRIX])
    check("each stands at its own place, three times and in the restored values", all(
          struct.unpack_from(">3f", new.lvl, c + k) == p for c, p in ((a, (20.0, 21.0, 22.0)), (b, (30.0, 31.0, 32.0))) for k in (0xF8, 0x294, 0x498)))
    check("the count of objects goes up by two and nothing else in that file", oc.u32(new.transit, WORLD + 0x10) == 7
          and sum(x != y for x, y in zip(new.transit, lv.transit)) == 1)
    again = oc.build(lv, [(d, (20.0, 21.0, 22.0)), (d, (30.0, 31.0, 32.0))])
    check("the same wish gives the same bytes", all(out[k] == again[k] for k in ("lvl", "ptr", "transit")))
    check("the original in the finished level is as before, with the copy as its new neighbour",
          {k: v for k, v in described(new, 2).items() if k != "next"} == {k: v for k, v in d.items() if k != "next"} and described(new, 2)["next"] == b)
    check("nothing asked for or too much is refused", refused(lambda: oc.build(lv, [])) and refused(lambda: oc.build(lv, [(d, (0, 0, 0))] * 33)))
    check("a place that is no number is refused", refused(lambda: oc.build(lv, [(d, (float("nan"), 0.0, 0.0))]), "three numbers"))
    # G6-P302: a copy with a direction of its own
    t = oc.build(lv, [(d, (20.0, 21.0, 22.0), 90), (d, (30.0, 31.0, 32.0), 0)])
    made, (a, b) = oc.Level(t["lvl"], t["ptr"], t["transit"]), (c["at"] for c in t["copies"])
    m = struct.unpack_from(">I16f", made.lvl, a + oc.MATRIX)
    check("a quarter turn: x becomes y, y becomes -x; type 5, the place as asked", m[0] == 5
          and all(abs(x - y) < 1e-6 for x, y in zip(m[1:12], (0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1))) and m[13:16] == (20.0, 21.0, 22.0))
    check("the second matrix and the restored values have the same turn", made.lvl[a + 0x260:a + 0x2A0] == made.lvl[a + oc.MATRIX:a + oc.MATRIX + 0x40]
          and [oc._swapped(made.lvl[made.target(x + 8):made.target(x + 8) + 0x40]) for x in oc.lists(made)["links"] if made.target(x + 4) == a + oc.MATRIX]
          == [made.lvl[a + oc.MATRIX:a + oc.MATRIX + 0x40]])
    check("the other copy and the original look the old way", made.lvl[b + oc.MATRIX:b + oc.MATRIX + 0x34] == lv.lvl[SO[2] + oc.MATRIX:SO[2] + oc.MATRIX + 0x34]
          == made.lvl[SO[2] + oc.MATRIX:SO[2] + oc.MATRIX + 0x34])
    check("found: a copy that looks another way than asked", refused(lambda: oc.simulate(lv, [(d, (20.0, 21.0, 22.0)), (d, (30.0, 31.0, 32.0))], t, oc.lists(lv)), "direction"))
    odd = level(lambda b, s, c, tl, p: oc.put32(b, SO[2] + oc.MATRIX, 1))
    check("refused: a direction for a matrix of an unknown type", refused(lambda: oc.build(odd, [(described(odd, 2), (1.0, 2.0, 3.0), 90)])))
    return lv, d, out


def damaged_levels():
    def case(what, i, change, text=""):
        check(f"refused: {what}", refused(lambda: described(level(change), i), text))
    case("the first of the list", 0, None, "no second object")
    case("an object without a twin", 3, None, "no second object")
    case("the last of the file", 4, None, "last object")
    case("a twin with another pointer", 2, lambda b, s, c, t, p: p(SO[1] + 0x48, 0x4800), "no second object")
    case("a pointer into the twin", 2, lambda b, s, c, t, p: p(SO[2] + 0x40, SO[1] + 0x40), "no second object")
    case("carried by another object", 2, lambda b, s, c, t, p: (p(SO[2] + 0x1C, SO[1]), p(SO[1] + 0x1C, SO[1])), "by itself")
    case("two records", 2, lambda b, s, c, t, p: p(0x4200 + 4, SO[2]), "single record")
    case("an unknown list names it", 2, lambda b, s, c, t, p: p(0x4C00, SO[2] + 0x100), "points into")
    case("another file points into it", 2, lambda b, s, c, t, p: c.append((0x100, 2, SO[2] + 0x20, 1)), "another file")
    case("its place is not restored", 2, lambda b, s, c, t, p: p(0x4480 + 8, SO[2]), "not restored")
    case("another restored place", 2, lambda b, s, c, t, p: b.__setitem__(0x46C3, 9), "restored place")
    case("a drawing buffer in the file", 2, lambda b, s, c, t, p: oc.put32(b, SO[2] + oc.BUFFER, 1), "drawing buffer")
    case("sounds of its own", 2, lambda b, s, c, t, p: (p(oc.EVENTS_REF, 0x4C00), oc.put32(b, oc.EVENT_COUNTS[1], 1),
                                                       oc.put32(b, 0x4C00, SO[2] + 0x100)), "sounds")
    case("always active", 2, lambda b, s, c, t, p: (p(oc.ALWAYS, 0x4C00), p(0x4C0C, SO[2])), "always active")
    case("a wrong number of names", 2, lambda b, s, c, t, p: oc.put32(b, oc.PERSONAL + 8, 6), "names")
    case("a wrong number of objects", 2, lambda b, s, c, t, p: oc.put32(t, WORLD + 0x10, 6), "list of objects")
    case("a broken chain", 2, lambda b, s, c, t, p: p(SO[3] + 0x18, SO[1]), "list of objects")
    check("refused: a pointer table of another layout", refused(lambda: oc.Level(level().lvl, level().ptr + b"\0" * 8, level().transit), "layout"))
    check("a script variable of another object may name it", described(level(lambda b, s, c, t, p: p(SO[4] + 0x100, SO[2])), 2)["size"] == BLOCK)


def damaged_results(lv, d, out):
    known = oc.lists(lv)
    wanted = [(d, (20.0, 21.0, 22.0)), (d, (30.0, 31.0, 32.0))]
    a = out["copies"][0]["at"]
    check("the finished files pass their check", oc.simulate(lv, wanted, out, known) is None)
    n0 = oc.u32(lv.ptr, 0)

    def bad(what, part, o, v):
        b = bytearray(out[part])
        oc.put32(b, o, v)
        try:
            oc.simulate(lv, wanted, {**out, part: bytes(b)}, known)
        except (oc.CopyError, struct.error, IndexError):
            return check("found: " + what, True)
        check("found: " + what, False)
    bad("a word of an old object", "lvl", SO[3] + 0x200, 1)
    bad("an own pointer that leads to the original", "lvl", a + 0x20, SO[2] + oc.MATRIX - 4)
    bad("a shared pointer elsewhere", "lvl", a + 0x40, 0x4840 - 4)
    bad("a wrong number", "lvl", a + 0x68, 1)
    bad("a wrong place", "lvl", a + 0x294, 0)
    bad("a wrong neighbour", "lvl", a + 0x18, SO[1] - 4)
    bad("a wrong record", "lvl", out["copies"][0]["record"] + 4, SO[2] - 4)
    bad("an old pointer entry", "ptr", 8, 0x100)
    bad("a new pointer entry in old data", "ptr", 4 + 8 * n0 + 4, 0x300)
    bad("a missing pointer entry", "ptr", 0, n0)
    bad("a wrong count of objects", "transit", WORLD + 0x10, 6)
    bad("another word of transit.lvl", "transit", 0x20, 5)


def person_files(game):
    """Every level of the person's own files: what can be copied is built once, two of each kind at most, and passes its check."""
    import r3hd_mods as rm
    kinds = copies = levels = 0
    for folder in sorted((game / "GAMEDATAbin").iterdir()):
        if not (folder / f"{folder.name}.lvl").is_file() or not (folder / "transit.lvl").is_file():
            continue
        ix = rm.read_script_index(game, folder.name)
        try:
            lv, known, sos = rm.read_copy_level(ix["lvl"], ix)
        except oc.CopyError:
            continue
        wanted = []
        for insts in ix["placements"].values():
            n = 0
            for i in insts or ():
                try:
                    d = oc.describe(lv, sos, i["so"], [q["so"] for q in insts], known)
                except oc.CopyError:
                    continue
                wanted.append((d, [v + 1.5 for v in d["position"]], 60 * n))
                n += 1
                if n == 2:
                    break
            kinds += n > 0
        if wanted:
            levels += 1
            copies += len(wanted[:16])
            try:
                oc.build(lv, wanted[:16])
            except oc.CopyError as x:
                check(f"{folder.name}: {x}", "memory" in str(x))
    check(f"levels {levels}, kinds {kinds}, copies {copies}", levels > 40)
    print(f"the person's own files: {copies} copies built in {levels} levels")


def main():
    lv, d, out = good()
    damaged_levels()
    damaged_results(lv, d, out)
    if sys.argv[1:2] == ["--game"]:
        person_files(Path(sys.argv[2]))
    print(f"G6P301_OBJECT_COPIES {'PASS' if all(R) else 'FAIL'} {sum(R)}/{len(R)}")
    return 0 if all(R) else 1


if __name__ == "__main__":
    sys.exit(main())
