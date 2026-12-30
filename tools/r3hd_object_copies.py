#!/usr/bin/env python3
"""Copies of a level's own objects (G6-P301): one more lum, gem or plank, at another place in the same level.

Works on the bytes of the person's own level files (<level>.lvl, <level>.ptr, transit.lvl) and holds nothing of the game.
What belongs to one object is not taken from a table of fixed numbers. It is read from the file: an object's block reaches
from its SuperObject to the next one, and a twin (another object of the same model with the same block size and the same
pointer positions) shows for every pointer whether it leads into the block (the copy gets its own), to data of the model
(shared) or to a neighbour. An object without a twin, or named by anything this module does not know, is refused.

The lists an object must be entered in are those of G4b (E-471): the sibling chain, the personal object types, the object
records, the table of values restored at a restart, and the count of the level's dynamic world in transit.lvl.
simulate() reads the finished files again as the loader and the game's list walks would, and refuses any difference.
"""
import bisect
import math
import struct
from dataclasses import dataclass, field

PERSONAL, RECORDS_REF, BACKUPS, ALWAYS = 0x1C74, 0x1CFC, 0x1CEC, 0x1CA8     # the same place in every level file
EVENTS_REF, EVENT_COUNTS = 0x1CE8, (0x1CE4, 0x1CE0)
WORLD = 0x9B4                                                              # transit.lvl: the dynamic world
MATRIX, BUFFER = 0xC4, 0x14C
RECORD_SIZE, BACKUP_SIZE, BACKUP_DATA, PERSONAL_SIZE = 0x48, 0x18, 0x54, 0x14
MAX_COPIES = 32
MAX_BLOCK = 0x2000
MAX_GROW = {"lvl": 256 * 1024, "ptr": 64 * 1024}
# Engine memory for level data (RE_NOTES "Level-file loading"): what is free with no level loaded, and what stays free
LEVEL_MEMORY, MEMORY_MARGIN = 20795836, 1 << 20
LARGEST_READ = 8474200


class CopyError(Exception):
    """An object that cannot be copied, or a level file that is not understood. The text is for people."""


def u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


def put32(b, o, v):
    struct.pack_into(">I", b, o, v)


@dataclass
class Level:
    lvl: bytes
    ptr: bytes
    transit: bytes
    me: int = 1
    slots: dict = field(default_factory=dict)
    cross: list = field(default_factory=list)

    def __post_init__(self):
        lvl, ptr, tl = self.lvl, self.ptr, self.transit
        if len(lvl) < 0x2000 or len(lvl) % 4 or len(ptr) < 4 or len(tl) < WORLD + 0x14 or len(tl) % 4:
            raise CopyError("this level's files are not of the kind that can take copies")
        n, m = u32(ptr, 0), u32(lvl, 0)
        if 4 + 8 * n + 16 * m != len(ptr):
            raise CopyError("the level's pointer table has an unknown layout")
        for i in range(n):
            f, loc = struct.unpack_from(">iI", ptr, 4 + 8 * i)
            if loc + 4 in self.slots:
                raise CopyError("the level's pointer table names one place twice")
            self.slots[loc + 4] = f
        self.cross = [struct.unpack_from(">IiIi", ptr, 4 + 8 * n + 16 * j) for j in range(m)]
        self.order = sorted(self.slots)

    def target(self, o):
        """Where an own-file pointer at o leads, or None."""
        if o is None or self.slots.get(o) != self.me or o + 4 > len(self.lvl):
            return None
        t = u32(self.lvl, o) + 4
        return t if t < len(self.lvl) else None

    def end_of_list(self, o):
        return o is not None and o + 4 <= len(self.lvl) and o not in self.slots and u32(self.lvl, o) == 0

    def walk(self, start, step=None, limit=65536):
        out, seen, x = [], set(), start
        step = step or self.target
        while x is not None and x not in seen and len(out) < limit:
            out.append(x)
            seen.add(x)
            x = step(x)
        return out

    def slots_in(self, a, b):
        return self.order[bisect.bisect_left(self.order, a):bisect.bisect_left(self.order, b)]

    def incoming(self):
        """{target: [the places that point at it]}, own-file pointers only."""
        if not hasattr(self, "_incoming"):
            into = {}
            for o in self.order:
                t = self.target(o)
                if t is not None:
                    into.setdefault(t, []).append(o)
            self._incoming, self._targets = into, sorted(into)
        return self._incoming

    def into(self, a, b):
        """[(target, place)] of the pointers from outside [a, b) into it."""
        inc = self.incoming()
        ts = self._targets[bisect.bisect_left(self._targets, a):bisect.bisect_left(self._targets, b)]
        return [(t, o) for t in ts for o in inc[t] if not a <= o < b]


def lists(lv: Level) -> dict:
    """The five lists of a level, each walked and checked against its header."""
    t, lvl = lv.target, lv.lvl
    personal = lv.walk(t(PERSONAL))
    if PERSONAL + 8 in lv.slots or not personal or len(personal) != u32(lvl, PERSONAL + 8) or t(PERSONAL + 4) != personal[-1] \
            or not lv.end_of_list(personal[-1]) or any(t(b + 4) != a for a, b in zip(personal, personal[1:])):
        raise CopyError("the level's list of object names has an unknown layout")
    head = t(RECORDS_REF)
    records = lv.walk(t(head))
    if head is None or head + 8 in lv.slots or not records or len(records) != u32(lvl, head + 8) or t(head + 4) != records[-1] \
            or not lv.end_of_list(records[-1]):
        raise CopyError("the level's list of object records has an unknown layout")
    links = lv.walk(t(BACKUPS))
    if not links or t(BACKUPS + 4) != links[-1] or not lv.end_of_list(links[-1]):
        raise CopyError("the level's list of restored values has an unknown layout")
    ends = {}
    for oa, fa, ob, fb in lv.cross:
        if fa != lv.me and fb == lv.me and oa + 4 in (WORLD + 8, WORLD + 0xC):
            ends.setdefault(oa + 4 - WORLD, []).append(ob + 4)
    if sorted(ends) != [8, 0xC] or any(len(v) != 1 for v in ends.values()):
        raise CopyError("the level's list of objects has no single first and last member")
    world = lv.walk(ends[8][0], lambda x: t(x + 0x14))
    if len(world) != u32(lv.transit, WORLD + 0x10) or world[-1] != ends[0xC][0] \
            or any(t(b + 0x18) != a for a, b in zip(world, world[1:])):
        raise CopyError("the level's list of objects has an unknown layout")
    return {"personal": personal, "records_head": head, "records": records, "links": links, "world": world}


def _pattern(lv, so, end):
    return tuple(o - so for o in lv.slots_in(so, end))


def describe(lv: Level, sos: list, so: int, peers: list, known=None) -> dict:
    """Everything the copy of the object at `so` needs, or CopyError. sos: every object of the level in file order;
    peers: the other objects of the same model; known: lists(lv), when the caller has it."""
    known = known or lists(lv)
    t, lvl = lv.target, lv.lvl
    i = bisect.bisect_right(sos, so)
    if i >= len(sos):
        raise CopyError("the last object of the file cannot be copied")
    end = sos[i]
    size = end - so
    if size > MAX_BLOCK or size < 0x4A0 or u32(lvl, so) != 2:
        raise CopyError("this object's data is not in one piece")
    pattern, best = _pattern(lv, so, end), None
    for p in peers:
        j = bisect.bisect_right(sos, p)
        if p == so or j >= len(sos) or sos[j] - p != size or _pattern(lv, p, sos[j]) != pattern:
            continue
        kinds = {}
        for k in pattern:
            a, b = u32(lvl, so + k), u32(lvl, p + k)
            fa, fb = lv.slots[so + k], lv.slots[p + k]
            if fa != fb:
                break
            if k in (0x14, 0x18):
                kinds[k] = "link"
            elif fa != lv.me:
                if a != b:
                    break
                kinds[k] = "other"
            elif so <= a + 4 < end:
                if a - so != b - p:
                    break
                kinds[k] = "own"
            elif a == b:
                kinds[k] = "shared"
            else:
                break
        else:
            best = kinds
            break
    if best is None:
        raise CopyError("no second object of this kind shows which data is its own")
    if [k for k, v in best.items() if v == "other"] != [0x1C] or u32(lvl, so + 0x1C) + 4 != WORLD:
        raise CopyError("this object does not stand in the level by itself (another object carries it)")
    nxt, prv = t(so + 0x14), t(so + 0x18)
    if so not in known["world"] or nxt is None or prv is None or t(nxt + 0x18) != so or t(prv + 0x14) != so:
        raise CopyError("this object is the first or last of the level's list")
    std = t(t(so + 4) + 4) if t(so + 4) is not None else None
    if t(so + 0x20) != so + MATRIX or std is None or not so <= std < end - 12 or std + 8 in lv.slots:
        raise CopyError("this object's data has an unknown layout")
    if u32(lvl, so + BUFFER) or so + BUFFER in lv.slots:
        raise CopyError("this object brings its own drawing buffer in the file")
    place = lvl[so + MATRIX + 0x34:so + MATRIX + 0x40]
    if not all(math.isfinite(v) for v in struct.unpack(">3f", place)):
        raise CopyError("this object has no place in the level")
    places = [k for k in range(0, size - 8, 4) if lvl[so + k:so + k + 12] == place]
    if MATRIX + 0x34 not in places or any(b - a < 12 for a, b in zip(places, places[1:])):
        raise CopyError("this object's place is stored in an unknown way")
    index = u32(lvl, std + 8)
    if index >= len(known["personal"]):
        raise CopyError("this object has no name entry")
    # who names the object: neighbours, one record, the restored values; script variables of others keep naming the original
    records = set(known["records"])
    links = set(known["links"])
    record, backups = [], []
    for at, o in lv.into(so, end):
        if (at, o) in ((so, nxt + 0x18), (so, prv + 0x14)):
            continue
        if o - 4 in records and at == so:
            record.append(o - 4)
        elif o - 4 in links:
            backups.append((known["links"].index(o - 4), o - 8, at))
        elif at not in (so, so + 0x80):
            raise CopyError("other data of the level points into this object")
    if len(record) != 1 or any(record[0] + k in lv.slots for k in range(8, RECORD_SIZE, 4)):
        raise CopyError("this object has no single record")
    if any((fa == lv.me and so <= oa + 4 < end) or (fb == lv.me and so <= ob + 4 < end) for oa, fa, ob, fb in lv.cross):
        raise CopyError("another file of the level points into this object")
    backups = [(r, at) for _, r, at in sorted(backups)]
    if [at for _, at in backups].count(so + MATRIX) != 1:
        raise CopyError("this object's place is not restored at a restart")
    for r, at in backups:
        if any(r + k in lv.slots for k in (0, 0x10, 0x14)):
            raise CopyError("this object's restored values have an unknown layout")
        if at == so + MATRIX:
            c = t(r + 0xC)
            if u32(lvl, r + 0x10) != BACKUP_DATA or c is None or c + BACKUP_DATA > len(lvl) or lv.slots_in(c, c + BACKUP_DATA) \
                    or _swapped(lvl[c:c + BACKUP_DATA]) != lvl[at:at + BACKUP_DATA]:
                raise CopyError("this object's restored place has an unknown layout")
        elif r + 0xC in lv.slots or u32(lvl, r + 0x10):
            raise CopyError("this object's restored values have an unknown layout")
    table, count = t(EVENTS_REF), sum(u32(lvl, c) for c in EVENT_COUNTS)
    if count and (table is None or table + 4 * count > len(lvl)):
        raise CopyError("the level's sound table has an unknown layout")
    if any(so <= u32(lvl, table + 4 * n) + 4 < end for n in range(count)):
        raise CopyError("this object's scripts start sounds of their own, which a copy cannot have yet")
    always = lv.walk(t(ALWAYS))
    if any(t(e + 0xC) == so for e in always):
        raise CopyError("this object is always active, which a copy cannot be yet")
    return {"so": so, "end": end, "size": size, "kinds": best, "next": nxt, "prev": prv, "std": std - so, "index": index,
            "record": record[0], "backups": backups, "places": places, "position": struct.unpack(">3f", place)}


# G6-P302 (D-529): the types of a matrix. 2 holds only a place; with a rotation it becomes 5 (3 with a scale becomes 6), as the game's own
# turned objects have it.
TURNED_TYPES = {2: 5, 3: 6, 5: 5, 6: 6}


def turned_matrix(data, m: int, degrees: float) -> tuple:
    """(type, the nine numbers of the rotation in file order) of the matrix at m, turned about the vertical where it stands (seen from
    above against the clock), or None for a type that is not understood."""
    kind = TURNED_TYPES.get(u32(data, m))
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    out = []
    for k in (0, 16, 32):   # the three axes; the vertical is z
        x, y, z = struct.unpack_from(">3f", data, m + 4 + k)
        out += [c * x - s * y, s * x + c * y, z]
    return kind and (kind, out)


def put_turned(data: bytearray, m: int, turned: tuple):
    put32(data, m, turned[0])
    for k in range(3):
        struct.pack_into(">3f", data, m + 4 + 16 * k, *turned[1][3 * k:3 * k + 3])


def _directions(lvl, d) -> list:
    """Where in its data an object keeps its whole matrix: the first of them counts, the others are the same again."""
    same = lambda k: lvl[d["so"] + k:d["so"] + k + 0x40] == lvl[d["so"] + MATRIX:d["so"] + MATRIX + 0x40]   # noqa: E731
    return [k - 0x34 for k in d["places"] if k >= 0x34 and same(k - 0x34)]


def _swapped(b):
    return b"".join(b[k:k + 4][::-1] for k in range(0, len(b), 4))


def _name_of(lv, element):
    n = lv.target(element + 0xC)
    if n is None:
        raise CopyError("the level's list of object names has an unknown layout")
    return lv.lvl[n:n + 0x80].split(b"\0")[0]


def build(lv: Level, wanted: list) -> dict:
    """wanted: [(describe() of the original, (x, y, z))]. {"lvl", "ptr", "transit", "copies", "edits"}; simulated before it
    is returned."""
    if not 0 < len(wanted) <= MAX_COPIES:
        raise CopyError(f"a level can take 1 to {MAX_COPIES} copies")
    known = lists(lv)
    size = len(lv.lvl)
    new, slots, edits, copies = bytearray(lv.lvl), [], {}, []
    personal_last, record_last, link_last = known["personal"][-1], known["records"][-1], known["links"][-1]
    names = {_name_of(lv, e) for e in known["personal"]}
    following = {}     # original -> what stands after it now

    def edit(o, v):
        put32(new, o, v)
        if o < size:
            edits[o] = v

    def space(n, like=0):
        while len(new) % 16 != like % 16:
            new.extend(bytes(4))
        at = len(new)
        new.extend(bytes(n))
        return at
    for number, (d, position, *turn) in enumerate(wanted, 1):
        if len(position) != 3 or not all(isinstance(v, (int, float)) and math.isfinite(v) and abs(v) < 1e5 for v in position):
            raise CopyError("a copy needs a place of three numbers")
        so, n = d["so"], d["size"]
        c = space(n, so)
        new[c:c + n] = lv.lvl[so:so + n]
        for k, kind in d["kinds"].items():
            if kind == "own":
                put32(new, c + k, u32(lv.lvl, so + k) - so + c)
            slots.append((lv.slots[so + k], c + k))
        if any(turn):
            turned = turned_matrix(lv.lvl, so + MATRIX, turn[0])
            if not turned:
                raise CopyError("this object's direction cannot be changed")
            for k in _directions(lv.lvl, d):
                put_turned(new, c + k, turned)
        place = struct.pack(">3f", *position)
        for k in d["places"]:
            new[c + k:c + k + 12] = place
        # the chain: original, newest copy, older copies, the old neighbour
        after = following.get(so, d["next"])
        put32(new, c + 0x14, after - 4)
        put32(new, c + 0x18, so - 4)
        edit(so + 0x14, c - 4)
        edit(after + 0x18, c - 4)
        following[so] = c
        # its name and number
        base = _name_of(lv, known["personal"][d["index"]])
        k = number
        while (name := base[:48] + b"_COPY%02d" % k) in names:
            k += 1
        names.add(name)
        e = space(PERSONAL_SIZE + len(name) + 4 - len(name) % 4)
        source = known["personal"][d["index"]]
        new[e:e + PERSONAL_SIZE] = lv.lvl[source:source + PERSONAL_SIZE]
        new[e + PERSONAL_SIZE:e + PERSONAL_SIZE + len(name)] = name
        put32(new, e, 0)
        put32(new, e + 4, personal_last - 4)
        put32(new, e + 0xC, e + PERSONAL_SIZE - 4)
        edit(personal_last, e - 4)
        slots += [(lv.me, personal_last), (lv.me, e + 4), (lv.me, e + 8), (lv.me, e + 0xC)]
        personal_last = e
        put32(new, c + d["std"] + 8, len(known["personal"]) + number - 1)
        # its record
        r = space(RECORD_SIZE)
        new[r:r + RECORD_SIZE] = lv.lvl[d["record"]:d["record"] + RECORD_SIZE]
        put32(new, r, 0)
        put32(new, r + 4, c - 4)
        edit(record_last, r - 4)
        slots += [(lv.me, record_last), (lv.me, r + 4)]
        record_last = r
        # its restored values
        for b, at in d["backups"]:
            q = space(BACKUP_SIZE)
            new[q:q + BACKUP_SIZE] = lv.lvl[b:b + BACKUP_SIZE]
            put32(new, q + 4, 0)
            put32(new, q + 8, at - so + c - 4)
            edit(link_last, q)
            slots += [(lv.me, link_last), (lv.me, q + 8)]
            link_last = q + 4
            if at == so + MATRIX:
                m = space(BACKUP_DATA)
                new[m:m + BACKUP_DATA] = _swapped(new[c + MATRIX:c + MATRIX + BACKUP_DATA])
                put32(new, q + 0xC, m - 4)
                slots.append((lv.me, q + 0xC))
        copies.append({"at": c, "of": so, "name": name, "position": struct.unpack(">3f", place), "element": e, "record": r})
    while len(new) % 16:
        new.extend(bytes(4))
    count = len(wanted)
    edit(PERSONAL + 4, personal_last - 4)
    edit(PERSONAL + 8, len(known["personal"]) + count)
    edit(known["records_head"] + 4, record_last - 4)
    edit(known["records_head"] + 8, len(known["records"]) + count)
    edit(BACKUPS + 4, link_last - 4)
    n = u32(lv.ptr, 0)
    ptr = struct.pack(">I", n + len(slots)) + lv.ptr[4:4 + 8 * n] + b"".join(struct.pack(">iI", f, o - 4) for f, o in slots) \
        + lv.ptr[4 + 8 * n:]
    transit = bytearray(lv.transit)
    put32(transit, WORLD + 0x10, u32(transit, WORLD + 0x10) + count)
    grown = {"lvl": len(new) - size, "ptr": len(ptr) - len(lv.ptr)}
    if any(grown[k] > MAX_GROW[k] for k in grown):
        raise CopyError("these copies need more room than a level can take")
    if LEVEL_MEMORY - len(new) - 4 * (grown["lvl"] + len(ptr) + 8 * len(lv.cross)) < MEMORY_MARGIN or len(new) > LARGEST_READ:
        raise CopyError("this level leaves too little of the game's memory for copies")
    out = {"lvl": bytes(new), "ptr": ptr, "transit": bytes(transit), "copies": copies, "edits": sorted(edits), "grown": grown}
    simulate(lv, wanted, out, known)
    return out


def simulate(old: Level, wanted: list, out: dict, known: dict) -> None:
    """The finished files, read again: the loader's pointers and the game's lists. Any surprise is a CopyError."""
    def need(ok, what):
        if not ok:
            raise CopyError(f"the finished level did not pass its check: {what}")
    lv = Level(out["lvl"], out["ptr"], out["transit"], old.me)     # refuses a doubled pointer place
    size, copies = len(old.lvl), out["copies"]
    n0, n = u32(old.ptr, 0), u32(lv.ptr, 0)
    need(lv.ptr[4:4 + 8 * n0] == old.ptr[4:4 + 8 * n0] and lv.ptr[4 + 8 * n:] == old.ptr[4 + 8 * n0:], "pointer table")
    changed = [o for o in range(0, size, 4) if lv.lvl[o:o + 4] != old.lvl[o:o + 4]]
    need(set(changed) <= set(out["edits"]), "words outside the plan changed")
    need([o for o in range(0, len(old.transit), 4) if lv.transit[o:o + 4] != old.transit[o:o + 4]] == [WORLD + 0x10], "transit")
    ends = {known["personal"][-1], known["records"][-1], known["links"][-1]}
    need(all(o >= size or o in ends for o in lv.slots if o not in old.slots), "a new pointer place in old data")
    need(all(lv.target(o) is not None for o, f in lv.slots.items() if o not in old.slots and f == lv.me), "a pointer outside the level")
    now = lists(lv)
    new = [c["at"] for c in copies]
    need([x for x in now["world"] if x not in set(new)] == known["world"] and len(now["world"]) == len(known["world"]) + len(new),
         "the list of objects")
    need(now["personal"][:-len(new)] == known["personal"] and now["records"][:-len(new)] == known["records"]
         and now["links"][:len(known["links"])] == known["links"], "old list members")
    names = [_name_of(lv, e) for e in now["personal"]]
    need(len(set(names[-len(new):])) == len(new) and not set(names[-len(new):]) & set(names[:-len(new)]), "names")
    for i, (c, (d, position, *turn)) in enumerate(zip(copies, wanted)):
        a, so = c["at"], d["so"]
        for k in range(0, d["size"], 4):
            kind = d["kinds"].get(k)
            need((a + k in lv.slots) == (kind is not None), "a pointer place of a copy")
            if kind == "own":
                need(lv.target(a + k) - a == old.target(so + k) - so, "an own pointer of a copy")
            elif kind in ("shared", "other"):
                need(lv.lvl[a + k:a + k + 4] == old.lvl[so + k:so + k + 4], "a shared pointer of a copy")
        need(lv.target(a + 0x18) is not None and lv.target(lv.target(a + 0x18) + 0x14) == a, "neighbours of a copy")
        need(u32(lv.lvl, a + d["std"] + 8) == len(known["personal"]) + i, "the number of a copy")
        need(all(lv.lvl[a + k:a + k + 12] == struct.pack(">3f", *position) for k in d["places"]), "the place of a copy")
        t = turned_matrix(old.lvl, so + MATRIX, turn[0]) if any(turn) else None
        need(all(lv.lvl[a + k:a + k + 0x34] == (old.lvl[so + k:so + k + 0x34] if not t else struct.pack(">I", t[0]) + b"".join(
            struct.pack(">3f", *t[1][3 * n:3 * n + 3]) + old.lvl[so + k + 16 + 16 * n:so + k + 20 + 16 * n] for n in range(3)))
            for k in _directions(old.lvl, d)), "the direction of a copy")
        need([lv.target(r + 4) for r in now["records"]].count(a) == 1, "the record of a copy")
        mine = [x for x in now["links"] if a <= (lv.target(x + 4) or 0) < a + d["size"]]
        need([lv.target(x + 4) - a for x in mine] == [at - so for _, at in d["backups"]], "the restored values of a copy")
        for x in mine:
            if lv.target(x + 4) == a + MATRIX:
                m = lv.target(x + 8)
                need(_swapped(lv.lvl[m:m + BACKUP_DATA]) == lv.lvl[a + MATRIX:a + MATRIX + BACKUP_DATA], "the restored place of a copy")
