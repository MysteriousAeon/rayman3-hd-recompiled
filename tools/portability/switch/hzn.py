#!/usr/bin/env python3
"""Runs the Switch study program without a console: a small stand-in for the console's system, for private study (G6-P275, D-504).

    hzn.py PROGRAM.nro CARD [--content FOLDER] [--symbols FILE] [--seconds N] [--memory MB] [--trace svc,ipc] [--until TEXT]

It needs the open Unicorn CPU emulator (GPL-2, `pip install unicorn`; a tool of the study, in no package) and nothing of
Nintendo's: no firmware, no keys, no system files. The program is loaded as the homebrew loader does it (reference:
switchbrew/nx-hbloader), the system calls and service messages follow the open libnx (switchbrew/libnx). CARD is a folder
that stands for the memory card; --content shows the owner's game folder, read only, as /switch/r3hd/content.

What it shows: that the program is loaded, relocated and started, takes its memory, starts its threads, waits and wakes,
handles faults, finds and reads files. What it does not show: speed (one emulated core), the graphics chip, sound that is
heard, real firmware behaviour. An unknown request is answered with an error and written down, never guessed silently."""
import argparse
import bisect
import collections
import ctypes
import datetime
import heapq
import os
import struct
import sys
import threading
import time
from pathlib import Path

import unicorn
from unicorn import arm64_const as A

PAGE = 0x1000
X = [A.UC_ARM64_REG_X0 + i for i in range(29)] + [A.UC_ARM64_REG_X29, A.UC_ARM64_REG_X30]
SP, PC, NZCV, TPIDRRO = A.UC_ARM64_REG_SP, A.UC_ARM64_REG_PC, A.UC_ARM64_REG_NZCV, A.UC_ARM64_REG_TPIDRRO_EL0
R, W, E = 1, 2, 4                                   # the console's rights; Unicorn has 1, 2, 4 for read, write, run too
TICKS = 19_200_000
OK, TIMED_OUT, NOT_FOUND, BAD_ADDRESS, BAD_STATE, BAD_HANDLE = 0, 0xEA01, 0xF201, 0xCC01, 0xD401, 0xE401
FREE, HEAP, CODE, CODE_DATA, STACK, SHARED, TLS, ALIAS_CODE, ALIAS_CODE_DATA, TRANSFER, PROCESS = \
    0, 5, 3, 4, 0xB, 6, 0xC, 8, 9, 0xD, 0x11       # MemoryType of libnx

kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
if kernel32:
    kernel32.VirtualAlloc.restype = ctypes.c_void_p
    kernel32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32]


def host_memory(size: int) -> int:
    """Zeroed pages that cost nothing until they are touched."""
    if kernel32:
        at = kernel32.VirtualAlloc(None, size, 0x3000, 4)
        if not at:
            raise MemoryError(size)
        return at
    import mmap
    block = mmap.mmap(-1, size)
    host_memory.keep.append(block)
    return ctypes.addressof(ctypes.c_char.from_buffer(block))


host_memory.keep = []


class Turn(ctypes.Structure):
    _fields_ = [("over", ctypes.c_int32), ("pad", ctypes.c_int32), ("stop", ctypes.c_void_p)]


def access_of(w):
    """(kind, base register or None for the program counter, offset, index or None, bytes) of an ARM64 load or store; None for others.
    kind: "load", "store", "both" (atomics) or "zero" (dc zva). index: (register, option, shift)."""
    sx = lambda v, bits: (v ^ 1 << bits - 1) - (1 << bits - 1)  # noqa: E731
    n, vector = w >> 5 & 31, w >> 26 & 1
    if w & 0xFFFFFFE0 == 0xD50B7420:
        return "zero", w & 31, 0, None, 64
    if w >> 27 & 1 == 0 or w >> 25 & 1:
        return None
    top = w >> 24 & 0x3B
    if w >> 27 & 7 == 5 and not w >> 25 & 1:                        # a pair
        one = 4 << (w >> 30) if vector else 8 if w >> 31 else 4
        offset = 0 if w >> 23 & 3 == 1 else sx(w >> 15 & 0x7F, 7) * one
        return "load" if w >> 22 & 1 else "store", n, offset, None, 2 * one
    if top == 0x18:
        return "load", None, sx(w >> 5 & 0x7FFFF, 19) * 4, None, 16
    if top in (0x38, 0x39):
        size, opc = w >> 30, w >> 22 & 3
        if vector:
            size, load = (4 if opc & 2 else size), opc & 1
        else:
            load = opc != 0
        kind = "load" if load else "store"
        if top == 0x39:
            return kind, n, (w >> 10 & 0xFFF) << size, None, 1 << size
        if not w >> 21 & 1:
            return kind, n, 0 if w >> 10 & 3 == 1 else sx(w >> 12 & 0x1FF, 9), None, 1 << size
        if w >> 10 & 3 == 2:
            return kind, n, 0, (w >> 16 & 31, w >> 13 & 7, size if w >> 12 & 1 else 0), 1 << size
        return ("both", n, 0, None, 1 << size) if w >> 10 & 3 == 0 else None
    if w >> 24 & 0x3F == 0x08:                                      # exclusive, acquire and release, compare and swap
        return "load" if w >> 22 & 1 else "store", n, 0, None, 16
    if w >> 24 & 0xBF in (0x0C, 0x0D):                              # one to four vector registers
        return "load" if w >> 22 & 1 else "store", n, 0, None, 64
    return None


class Stop(Exception):
    pass


class Memory:
    """The address space: spans of pages, each on host memory. Two spans may show the same host memory."""

    def __init__(self, uc, end=1 << 39):
        self.uc, self.end = uc, end
        self.at, self.span = [], {}                 # sorted starts; start -> [end, host, type, rights, attribute, locked]

    def find(self, a):
        i = bisect.bisect_right(self.at, a) - 1
        if i >= 0 and self.span[self.at[i]][0] > a:
            return self.at[i]
        return None

    def cut(self, a):
        s = self.find(a)
        if s is not None and s != a:
            old = self.span[s]
            self.span[a] = [old[0], old[1] + (a - s) if old[1] else 0, *old[2:]]
            old[0] = a
            bisect.insort(self.at, a)

    def covered(self, a, n):
        """The spans that fill [a, a+n), cut to fit; None when a part of it is free."""
        self.cut(a)
        self.cut(a + n)
        out, p = [], a
        while p < a + n:
            if p not in self.span:
                return None
            out.append(p)
            p = self.span[p][0]
        return out

    def usable(self, a, n, right):
        """May a service read (1) or write (2) here? The kernel refuses a message with other memory in it."""
        while n > 0:
            s = self.find(a)
            if s is None or not self.span[s][3] & right:
                return False
            n, a = n - (self.span[s][0] - a), self.span[s][0]
        return True

    def free(self, a, n):
        i = bisect.bisect_right(self.at, a) - 1
        if i >= 0 and self.span[self.at[i]][0] > a:
            return False
        return i + 1 >= len(self.at) or self.at[i + 1] >= a + n

    def map(self, a, n, host, kind, rights):
        assert self.free(a, n) and not (a | n) % PAGE
        self.span[a] = [a + n, host, kind, rights, 0, False]
        bisect.insort(self.at, a)
        if rights:
            self.uc.mem_map_ptr(a, n, rights, ctypes.c_void_p(host))

    def unmap(self, a, n):
        for s in self.covered(a, n) or []:
            e, _, _, rights, _, locked = self.span.pop(s)
            self.at.remove(s)
            if rights and not locked:
                self.uc.mem_unmap(s, e - s)

    def protect(self, a, n, rights, kind=None, locked=None):
        for s in self.covered(a, n) or []:
            v = self.span[s]
            shown = v[3] and not v[5]
            if kind is not None:
                v[2] = kind
            if locked is not None:
                v[5] = locked
            if rights is not None:
                v[3] = rights
            show = v[3] and not v[5]
            if shown and show:
                self.uc.mem_protect(s, v[0] - s, v[3])
            elif shown:
                self.uc.mem_unmap(s, v[0] - s)
            elif show:
                self.uc.mem_map_ptr(s, v[0] - s, v[3], ctypes.c_void_p(v[1]))

    def parts(self, a, n):
        while n:
            s = self.find(a)
            if s is None:
                raise Stop(f"the stand-in read or wrote the free address {a:#x}")
            e, host, *_ = self.span[s]
            k = min(n, e - a)
            yield host + (a - s), k
            a, n = a + k, n - k

    def read(self, a, n):
        return b"".join(ctypes.string_at(h, k) for h, k in self.parts(a, n))

    def write(self, a, data):
        p = 0
        for h, k in self.parts(a, len(data)):
            ctypes.memmove(h, data[p:p + k], k)
            p += k

    def u32(self, a):
        return struct.unpack("<I", self.read(a, 4))[0]

    def put32(self, a, v):
        self.write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def text(self, a, limit=0x400):
        out = b""
        while len(out) < limit:
            k = min(64, PAGE - a % PAGE)
            piece = self.read(a, k)
            if b"\0" in piece:
                return (out + piece[:piece.index(b"\0")]).decode("utf-8", "replace")
            out, a = out + piece, a + k
        return out.decode("utf-8", "replace")


class Thread:
    count = 0

    def __init__(self, handle, tls, priority):
        Thread.count += 1
        self.id, self.handle, self.tls, self.priority = Thread.count, handle, tls, priority
        self.context = None                         # registers while it does not run
        self.state, self.wake, self.reason = "new", None, ""
        self.lock = self.key = self.address = None  # what it waits for
        self.tag, self.objects, self.result, self.signalled = 0, None, None, False
        self.paused, self.faults, self.ran = False, 0, 0.0


class Event:
    def __init__(self, name="", signalled=False, auto=False):
        self.name, self.signalled, self.auto = name, signalled, auto


class Request:
    """One message of a service call, taken apart (libnx: sf/hipc.h, sf/cmif.h)."""

    def __init__(self, mem, base):
        self.mem = mem
        w0, w1 = struct.unpack("<II", mem.read(base, 8))
        self.type = w0 & 0xFFFF
        n_static, n_send, n_recv, n_exch = (w0 >> 16) & 15, (w0 >> 20) & 15, (w0 >> 24) & 15, w0 >> 28
        words, list_mode, special = w1 & 0x3FF, (w1 >> 10) & 15, w1 >> 31
        p = base + 8
        self.copied, self.moved = [], []
        if special:
            h = mem.u32(p)
            p += 4 + (8 if h & 1 else 0)
            for k, into in (((h >> 1) & 15, self.copied), ((h >> 5) & 15, self.moved)):
                for _ in range(k):
                    into.append(mem.u32(p))
                    p += 4
        self.static, self.send, self.recv, self.out_static = [], [], [], []
        for _ in range(n_static):
            a, b = struct.unpack("<II", mem.read(p, 8))
            self.static.append((b | ((a >> 12) & 15) << 32 | ((a >> 6) & 63) << 36, a >> 16))
            p += 8
        for k, into in ((n_send, self.send), (n_recv, self.recv), (n_exch, self.recv)):
            for _ in range(k):
                s, a, m = struct.unpack("<III", mem.read(p, 12))
                into.append((a | ((m >> 28) & 15) << 32 | ((m >> 2) & 0x3FFFFF) << 36, s | ((m >> 24) & 15) << 32))
                p += 12
        self.data_at = (p + 15) & ~15
        self.raw = mem.read(p, words * 4)[self.data_at - p:]
        q = p + words * 4
        for _ in range(max(0, list_mode - 2)):
            a, b = struct.unpack("<II", mem.read(q, 8))
            self.out_static.append((a | (b & 0xFFFF) << 32, b >> 16))
            q += 8
        self.domain_object, self.close, self.objects = None, False, []

    def open(self, domain):
        raw = self.raw
        if domain and self.type in (4, 6):
            kind, n_in, size, obj = struct.unpack_from("<BBHI", raw)
            self.domain_object, self.close = obj, kind == 2
            self.objects = [struct.unpack_from("<I", raw, 16 + size + 4 * i)[0] for i in range(n_in)]
            raw = raw[16:16 + size] if kind == 1 else b""
        self.command = -1
        if len(raw) >= 16:
            magic, _, self.command, _ = struct.unpack_from("<4sIII", raw)
            assert magic == b"SFCI", raw[:32]
        self.data = raw[16:]

    def u32(self, at=0):
        return struct.unpack_from("<I", self.data, at)[0]

    def u64(self, at=0):
        return struct.unpack_from("<Q", self.data, at)[0]

    def path(self, i=0):
        a, n = self.static[i]
        return self.mem.read(a, n).split(b"\0")[0].decode("utf-8", "replace")

    def inputs(self):
        """What a caller hands over, by whichever way it chose."""
        return [x for x in self.send + self.static if x[1]]

    def outputs(self):
        return [x for x in self.recv + self.out_static if x[1]]

    def reply(self, data, i=0):
        a, n = self.outputs()[i]
        self.mem.write(a, data[:n])


class Answer:
    def __init__(self, data=b"", objects=(), copy=(), result=OK):
        self.data, self.objects, self.copy, self.result = data, list(objects), list(copy), result


def u32(v):
    return struct.pack("<I", v & 0xFFFFFFFF)


def u64(v):
    return struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF)


class Named:
    """A service or one of its parts whose answers are plain: command -> data, or a function."""

    def __init__(self, system, name):
        self.s, self.name = system, name

    def call(self, q):
        table = TABLES.get(self.name, {})
        if q.command not in table:
            return None
        v = table[q.command]
        if q.command in (100, 103) and self.name == "IApplicationDisplay":
            self.s.binder = self.s.binder or Binder(self.s)
            return Answer(objects=[self.s.binder])
        return v(self, q) if callable(v) else Answer(v if isinstance(v, bytes) else b"")


def part(name):
    return lambda self, q: Answer(objects=[Named(self.s, name)])


def event(name, signalled=False):
    def give(self, q):
        key = f"{self.name}.{name}"
        if key not in self.s.events:
            self.s.events[key] = Event(key, signalled)
        return Answer(copy=[self.s.events[key]])
    return give


def filled(data):
    def give(self, q):
        if q.outputs():
            q.reply(data(self) if callable(data) else data)
        return Answer()
    return give


def shared(name, size):
    return lambda self, q: Answer(copy=[self.s.shared(name, size)])


def calendar(seconds):
    t = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
    return Answer(struct.pack("<H6BII8sIi", t.year, t.month, t.day, t.hour, t.minute, t.second, 0, t.isoweekday() % 7, t.timetuple().tm_yday - 1, b"UTC", 0, 0))


def posix(self, q):
    year, month, day, hour, minute, second = struct.unpack_from("<H5B", q.data)
    try:
        q.reply(u64(int(datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.timezone.utc).timestamp())))
    except ValueError:
        return Answer(u32(0), result=0x8E74)
    return Answer(u32(1))


def message(self, q):
    if self.s.applet_messages:
        return Answer(u32(self.s.applet_messages.popleft()))
    return Answer(result=0x680)                     # none waiting: 2128-0003


PROXY = {0: part("ICommonStateGetter"), 1: part("ISelfController"), 2: part("IWindowController"), 3: part("IAudioController"),
         4: part("IDisplayController"), 10: part("IProcessWindingController"), 11: part("ILibraryAppletCreator"),
         20: part("IApplicationFunctions"), 21: part("IGlobalStateController"), 23: part("IAppletCommonFunctions"), 1000: part("IDebugFunctions")}
NOW = lambda self, q: Answer(u64(int(time.time())))
TABLES = {
    "set:sys": {3: filled(lambda n: n.s.firmware()), 4: filled(lambda n: n.s.firmware()), 23: u32(0)},
    "set": {0: u64(0x53552D6E65), 1: filled(u64(0x53552D6E65)), 2: u32(18), 3: u32(18), 4: u32(1), 5: filled(u64(0x53552D6E65)), 6: u32(18)},
    "appletOE": {0: part("IProxy")}, "appletAE": {100: part("IProxy"), 200: part("IProxy"), 201: part("IProxy"), 300: part("IProxy"), 350: part("IProxy")},
    "IProxy": PROXY,
    "ICommonStateGetter": {0: event("message", True), 1: message, 5: b"\0\0\0\0", 6: b"\1\0\0\0", 9: b"\1\0\0\0", 60: struct.pack("<II", 1280, 720),
                           61: event("resolution"), 66: b"", 91: event("performance"), 900: b""},
    "ISelfController": {k: b"" for k in (1, 2, 3, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 91, 50, 51, 60, 61, 62, 63, 64, 65, 66, 68, 70, 71, 72, 80)}
        | {0: lambda self, q: (_ for _ in ()).throw(Stop("the program asked the system to close it (ISelfController::Exit)")), 9: event("launchable", True), 40: u64(1)},
    "IWindowController": {1: u64(1), 10: b"", 11: b"", 12: b""}, "IAudioController": {0: b"", 1: struct.pack("<f", 1), 2: struct.pack("<f", 1), 4: b""},
    "IApplicationFunctions": {k: b"" for k in (22, 24, 26, 27, 30, 31, 32, 33, 40, 65, 66, 90, 120)} | {20: u64(0), 21: u64(0x53552D6E65), 25: u64(0) * 2, 50: bytes(16),
                              130: event("suspend"), 140: event("launch"), 150: event("recording")},
    "IDebugFunctions": {}, "IGlobalStateController": {}, "IAppletCommonFunctions": {}, "IDisplayController": {}, "IProcessWindingController": {}, "ILibraryAppletCreator": {},
    "time": {0: part("ISystemClock"), 1: part("ISystemClock"), 2: part("ISteadyClock"), 3: part("ITimeZoneService"), 4: part("ISystemClock"), 5: part("ISystemClock"),
             20: shared("time", 0x1000), 300: u64(0)},
    "ISystemClock": {0: NOW, 2: bytes(32)}, "ISteadyClock": {0: lambda self, q: Answer(u64(self.s.now() // 10**9) + bytes(16)), 2: u64(0)},
    "ITimeZoneService": {0: filled(b"UTC\0"), 2: u32(1), 101: lambda self, q: calendar(q.u64()), 202: posix},
    "hid": {0: lambda self, q: Answer(objects=[Named(self.s, "IAppletResource")])} | {k: b"" for k in (1, 11, 21, 31, 40, 66, 67, 79, 80, 81, 91, 100, 102, 103, 104, 109, 120, 122, 124, 126, 128, 200, 201, 202, 206)}
        | {101: u32(0), 106: event("style"), 108: u64(1), 121: u64(0), 123: u64(0)},
    "IAppletResource": {0: shared("hid", 0x40000)},
    "apm": {0: part("ISession"), 1: u32(0), 6: b"\0"}, "ISession": {0: b"", 1: u32(0x00010001)},
    "pl": {0: b"", 1: u32(1), 2: u32(0x100000), 3: u32(0), 4: shared("fonts", 0x1100000), 5: u32(0)},
    "audctl": {},
    "audout:u": {k: lambda self, q: Answer(struct.pack("<IIII", 48000, 2, 2, 1), objects=[Sound(self.s)]) for k in (1, 3)},
}
DISPLAY = {100: part("Binder"), 101: part("ISystemDisplay"), 102: part("IManagerDisplay"), 103: part("Binder"), 1010: u64(1), 1020: b"", 1102: struct.pack("<QQ", 1280, 720),
           2020: lambda self, q: open_layer(self, q), 2021: b"", 2030: lambda self, q: open_layer(self, q, u64(1)), 2031: b"", 2101: b"", 5202: event("refresh")}
TABLES |= {"vi:m": {2: part("IApplicationDisplay"), 1: part("IApplicationDisplay"), 0: part("IApplicationDisplay"), 100: b"", 101: b""}, "IApplicationDisplay": DISPLAY,
           "ISystemDisplay": {1200: u64(0), 1202: struct.pack("<f", 0), 1203: struct.pack("<ff", 1920, 1080), 1204: b"", 2201: b"", 2203: b"", 2205: b""},
           "IManagerDisplay": {2010: u64(1), 2011: b"", 2012: lambda self, q: open_layer(self, q, u64(1)), 4201: b"", 4205: b"", 6000: b"", 7000: b""}}


def open_layer(self, q, first=b""):
    body = struct.pack("<IIIIQ", 2, 0, 1, 0, 0) + b"dispdrv\0"
    data = struct.pack("<IIII", len(body), 16, 0, 16 + len(body)) + body
    q.reply(data)
    return Answer(first + u64(len(data)))


class Binder:
    """The window's queue of pictures. A picture handed over is counted and free again at the next refresh."""
    name = "IHOSBinderDriver"

    def __init__(self, system):
        self.s, self.slots, self.at = system, [], 0

    def call(self, q):
        if q.command == 1:
            return Answer()
        if q.command == 2:
            return Answer(copy=[self.s.events.setdefault("pictures", Event("pictures", True))])
        if q.command not in (0, 3):
            return None
        code = q.u32(4)
        a, n = q.inputs()[0]
        raw = self.s.mem.read(a, n)
        size, off = struct.unpack_from("<II", raw)
        body = raw[off:off + size]
        body = body[8 + ((struct.unpack_from("<I", body, 4)[0] + 1) * 2 + 3 & ~3):]     # behind the interface's name
        size_of_window = struct.pack("<IIII", 1280, 720, 0, 0)
        if code in (10, 7):
            if code == 7:
                self.s.presented += 1
                self.s.step("a picture is handed to the screen (with a chip that draws nothing)")
            out = size_of_window + u32(0)
        elif code == 14:
            slot, there = struct.unpack_from("<II", body)
            if there and slot not in self.slots:
                self.slots.append(slot)
            out = u32(0)
        elif code == 3:
            if not self.slots:
                out = u32(-1) + u32(0) + u32(-22)
            else:
                self.at = (self.at + 1) % len(self.slots)
                out = u32(self.slots[self.at]) + u32(1) + u32(36) + u32(0) + bytes(36) + u32(0)
        elif code == 9:
            what = struct.unpack_from("<I", body)[0]
            out = u32({0: 1280, 1: 720, 2: 1}.get(what, 0)) + u32(0)
        elif code in (4, 8, 11, 1):
            self.slots = [] if code == 11 else self.slots
            out = u32(0) * 2
        else:
            self.s.missing[f"window request {code}"] += 1
            out = u32(-38)
        q.reply(struct.pack("<IIII", len(out), 16, 0, 16 + len(out)) + out)
        return Answer()


class Sound:
    """audout: one stream of 48 kHz stereo pieces, each given back when its time has passed. Counts them and how many held any sound."""
    name = "IAudioOut"

    def __init__(self, system):
        self.s, self.queue, self.done, self.end = system, collections.deque(), collections.deque(), 0
        self.started, self.pieces, self.loud = False, 0, 0
        self.event = Event("a piece of sound was played")
        system.sounds.append(self)

    def beat(self, now):
        """Gives played pieces back; returns when the next one is due."""
        while self.started and self.queue and self.queue[0][0] <= now:
            self.done.append(self.queue.popleft()[1])
            self.s.signal(self.event)
        return self.queue[0][0] if self.started and self.queue else None

    def call(self, q):
        c, now = q.command, self.s.now()
        if c == 0:
            return Answer(u32(0 if self.started else 1))
        if c == 1:
            self.started, self.end = True, now
            self.queue = collections.deque((now + length, tag, length) for _, tag, length in self.queue)
            return Answer()
        if c == 2:
            self.started = False
            return Answer()
        if c in (3, 7):
            _, at, _, size, offset = struct.unpack("<5Q", self.s.mem.read(q.inputs()[0][0], 40))
            length = size * 10**9 // (48000 * 4)
            self.end = max(self.end, now) + length
            self.queue.append((self.end, q.u64(), length))
            self.pieces += 1
            if any(self.s.mem.read(at + offset, size)):
                self.loud += 1
                self.s.step("a piece of sound that is not silence is handed over")
            return Answer()
        if c == 4:
            return Answer(copy=[self.event])
        if c in (5, 8):
            tags = [self.done.popleft() for _ in range(min(len(self.done), q.outputs()[0][1] // 8))]
            q.reply(b"".join(map(u64, tags)))
            return Answer(u32(len(tags)))
        if c == 6:
            return Answer(u32(any(q.u64() == x[1] for x in self.queue)))
        if c == 9:
            return Answer(u32(len(self.queue)))
        return Answer({10: u64(0), 11: u32(0), 12: b"", 13: struct.pack("<f", 1)}[c]) if c in (10, 11, 12, 13) else None


class Chip:
    """nvdrv: the graphics driver's requests to the system, answered for a chip that takes every job, draws nothing and is done at once.
    It reads the lists of a job for what the processor waits for (numbers and times written to memory) and counts the draws."""
    name = "nvdrv"
    MACROS = {0: "", 2: "clear", 11: "draw", 12: "draw indexed", 13: "draw indirect", 14: "draw indexed indirect", 15: "draw indirect count", 16: "draw indexed indirect count"}

    def __init__(self, system):
        self.s = system
        self.files, self.maps, self.counters, self.next_point = {}, {}, collections.Counter(), 8
        self.points, self.places, self.waits, self.big = {}, {}, {}, {}
        self.space, self.shown, self.state, self.work = {}, {}, {}, collections.Counter()     # channel -> address space; space -> [starts, {start: (end, processor's address)}]

    def call(self, q):
        s, c = self.s, q.command
        if c in (3, 8, 9, 13):
            return Answer(u32(0))
        if c == 0:
            a, n = q.inputs()[0]
            name = s.mem.read(a, n).split(b"\0")[0].decode()
            self.files[len(self.files) + 1] = name
            if name == "/dev/nvhost-ctrl-gpu":
                s.step("the graphics driver opens the graphics chip (a stand-in)")
            return Answer(struct.pack("<II", len(self.files), 0))
        if c == 2:
            return Answer(u32(0))
        if c == 4:
            fd, number = q.u32(), q.u32(4)
            return Answer(u32(0), copy=[self.waits.setdefault((fd, number & 0xFFFF), Event(f"chip {number:#x}", True))])
        if c not in (1, 11, 12):
            return None
        fd, request = q.u32(), q.u32(4)
        size = request >> 16 & 0x3FFF
        ins, outs = q.inputs(), q.outputs()
        data = bytearray(s.mem.read(ins[0][0], min(ins[0][1], size)) if request >> 30 & 1 and ins else bytes(size))
        extra = s.mem.read(*ins[1]) if c == 11 and len(ins) > 1 else b""
        error = self.ioctl(fd, self.files.get(fd, "?"), request >> 8 & 0xFF, request & 0xFF, data, extra)
        if request >> 31 and outs:
            s.mem.write(outs[0][0], bytes(data[:outs[0][1]]))
        if c == 12 and len(outs) > 1:
            s.mem.write(outs[1][0], bytes(data[-min(len(data), outs[1][1]):]))
        return Answer(u32(error))

    def show(self, space, at, size, address):
        starts, spans = self.shown.setdefault(space, ([], {}))
        i = bisect.bisect_right(starts, at) - 1
        if i >= 0 and spans[starts[i]][0] > at and starts[i] != at:             # keep what lies before it
            spans[starts[i]] = (at, spans[starts[i]][1])
        if at not in spans:
            bisect.insort(starts, at)
        spans[at] = (at + size, address)

    def processor(self, channel, at):
        """The processor's address and the bytes left of a place in the chip's address space."""
        starts, spans = self.shown.get(self.space.get(channel), ([], {}))
        i = bisect.bisect_right(starts, at) - 1
        if i >= 0 and at < spans[starts[i]][0] and spans[starts[i]][1]:
            return spans[starts[i]][1] + at - starts[i], spans[starts[i]][0] - at
        return None, 0

    def put(self, channel, at, value, words):
        where, left = self.processor(channel, at)
        if where is None or left < words * 4:
            self.work["writes to unknown places"] += 1
            return
        self.s.mem.write(where, u32(value) if words == 1 else struct.pack("<IIQ", value, 0, self.s.now()))
        self.work["values written"] += 1

    def job(self, channel, entries):
        for e in entries:
            at, words = e & 0xFF_FFFF_FFFC, e >> 42 & 0x1FFFFF
            where, left = self.processor(channel, at)
            if where is None or left < words * 4:
                self.work["lists at unknown places"] += 1
                continue
            v = memoryview(self.s.mem.read(where, words * 4)).cast("I")
            i, regs = 0, self.state.setdefault(channel, {})
            while i < words:
                h = v[i]
                i += 1
                kind, n, sub, method = h >> 29, h >> 16 & 0x1FFF, h >> 13 & 7, (h & 0xFFF) << 2
                if kind == 4:
                    self.method(channel, regs, sub, method, n)
                elif kind in (1, 3, 5):
                    if method >= 0x3800:            # the start of one of the driver's macros
                        self.work[self.MACROS.get((method - 0x3800) // 8, "")] += 1
                    elif method < 0x20 or 0x240 <= method <= 0x300 or 0x1B00 <= method <= 0x1B0C or method + 4 * n > 0x1B00 > method:
                        for k in range(min(n, words - i)):
                            self.method(channel, regs, sub, method + 4 * (k if kind == 1 else min(k, 1) if kind == 5 else 0), v[i + k])
                    i += n
        self.work.pop("", None)

    def method(self, channel, regs, sub, method, value):
        regs[sub, method] = value
        if method == 0:
            regs[sub, "class"] = value & 0xFFFF
        elif method == 0x1C and value & 15 == 2:
            self.put(channel, (regs.get((sub, 0x10), 0) & 0xFF) << 32 | regs.get((sub, 0x14), 0) & ~3, regs.get((sub, 0x18), 0), 1 if value >> 24 & 1 else 4)
        elif method == 0x1B0C and value & 3 != 1:
            self.put(channel, (regs.get((sub, 0x1B00), 0) & 0xFF) << 32 | regs.get((sub, 0x1B04), 0), regs.get((sub, 0x1B08), 0), 1 if value >> 28 & 1 else 4)
        elif method == 0x300 and regs.get((sub, "class")) == 0xB0B5 and value >> 3 & 3:
            self.put(channel, (regs.get((sub, 0x240), 0) & 0xFF) << 32 | regs.get((sub, 0x244), 0), regs.get((sub, 0x248), 0), 1 if value >> 3 & 3 == 1 else 4)

    def ioctl(self, fd, name, group, number, d, extra):
        s = self.s
        get = lambda at, kind="I": struct.unpack_from("<" + kind, d, at)[0]
        put = lambda at, v, kind="I": struct.pack_into("<" + kind, d, at, v)
        key = (group, number)
        if "nv" in s.trace:
            s.say(f"nv {name} {group:#x}.{number:#x} {bytes(d[:48]).hex()}")
        if group == 1:                              # memory the chip may see
            if number == 1:
                h = len(self.maps) + 1
                self.maps[h] = [get(0), 0, 0]
                put(4, h)
            elif number == 3:
                put(4, get(0))
            elif number == 4:
                self.maps[get(0)][1:] = [get(24, "Q"), get(16) & 0xFF]
            elif number == 5:
                m = self.maps.pop(get(0), None) or [0, 0, 0]
                put(8, m[1], "Q"), put(16, m[0]), put(20, 0)
            elif number == 9:
                m, what = self.maps.get(get(0)), get(4)
                put(8, {1: m[0], 2: 0x1000, 3: 0, 4: 0x40000000, 5: m[2]}.get(what, 0))
            elif number == 0xE:
                put(0, get(4))
            else:
                return self.unknown(name, key)
            return 0
        if group == 0x41:                           # the chip's address space
            if number == 2:
                pages, page = get(0), get(4)
                at = get(16, "Q")
                if not get(8) & 1:
                    at = self.place(fd, pages * page, max(at, page))
                put(16, at, "Q")
            elif number == 6:
                size = get(24, "Q") or self.maps[get(8)][0]
                if not get(0) & 1:
                    put(32, self.place(fd, size, 0x20000), "Q")
                s.mapped_chip += size
                self.show(fd, get(32, "Q"), size, self.maps[get(8)][1] + get(16, "Q"))
            elif number == 8:
                struct.pack_into("<QIIQ", d, 16, 0x4000000, 0x1000, 0, 0x3FBFFF)
                big = self.big.get(fd, 0x20000)
                struct.pack_into("<QIIQ", d, 40, 0x400000000, big, 0, (0x3BFFFF << 16) // big)
            elif number == 9:
                self.big[fd] = get(8) or 0x20000
            elif number == 1:
                self.space[get(0)] = fd
            elif number == 0x14:
                for at in range(0, len(d) - 19, 20):
                    _, _, h, begin, to, pages = struct.unpack_from("<HHIIII", d, at)
                    self.show(fd, to << 16, pages << 16, self.maps[h][1] + (begin << 16) if h in self.maps else 0)
            elif number == 5:
                starts, spans = self.shown.get(fd, ([], {}))
                if get(0, "Q") in spans:
                    spans[get(0, "Q")] = (spans[get(0, "Q")][0], 0)
            elif number != 3:
                return self.unknown(name, key)
            return 0
        if name == "/dev/nvhost-ctrl-gpu":
            if number == 1:
                put(0, 0x1C00)
            elif number == 2:
                struct.pack_into("<10I", d, 0, 0x20, 0x20, 0x400, 0x800, 0x20, 0x20, 0xC0, 0x20, 0x40, 0x10)
            elif number == 5:                       # what libnx's header notes for the console's chip
                self.about(d)
            elif number == 6:
                put(16, 3)
            elif number == 0x14:
                struct.pack_into("<II", d, 0, 7, 1)
            elif number == 0x1C:
                put(0, s.now(), "Q")
            elif number != 3:
                return self.unknown(name, key)
            return 0
        if name == "/dev/nvhost-ctrl":
            if number == 0x14:
                put(4, self.counters[get(0)])
            elif number == 0x15:
                self.counters[get(0)] += 1
            elif number in (0x1D, 0x1E):            # every job is done already
                put(12, self.counters[get(0)] if number == 0x1D else get(12))
            elif number not in (0x16, 0x1C, 0x1F, 0x20):
                return self.unknown(name, key)
            return 0
        if group == 0x48 or key == (0x47, 0x14):
            if fd not in self.points:
                self.points[fd] = self.next_point
                self.next_point += 1
            point = self.points[fd]
            if number in (8, 0x1B):
                lists = extra if number == 0x1B else bytes(d[24:])
                self.job(fd, struct.unpack_from(f"<{min(get(8), len(lists) // 8)}Q", lists))
                self.counters[point] += max(1, get(20) if get(12) & 0x100 else 1)
                put(16, point), put(20, self.counters[point])
                s.jobs += 1
                s.step("the first job is handed to the graphics chip (a stand-in)")
            elif number == 9:
                put(8, 1, "Q")
            elif number == 0x1A:
                put(12, point), put(16, 0)
            elif number in (0x16, 0x17):
                pass
            elif number not in (1, 3, 0xB, 0xC, 0xD, 0x14):
                return self.unknown(name, key)
            return 0
        return self.unknown(name, key)

    def place(self, fd, size, align):
        at = (self.places.get(fd, 0x500000000) + align - 1) & -align
        self.places[fd] = (at + size + 0x1FFFF) & ~0x1FFFF
        return at

    def about(self, d):
        """The chip's description, field by field as libnx's header gives it for the console."""
        v = struct.pack("<4I2Q", 0x120, 0xB, 0xA1, 1, 0x40000, 0) + struct.pack("<12I", 2, 0x20, 0x20000, 0x20000, 0x1B, 0x30000, 1, 0x503, 0x503, 0x80, 0x28, 0)
        v += struct.pack("<Q", 0x55) + struct.pack("<14I", 0x902D, 0xB197, 0xB1C0, 0xB06F, 0xA140, 0xB0B5, 1, 0, 2, 1, 0, 1, 0x21D70, 0) + struct.pack("<2Q", 0x6230326D67, 0)
        d[16:16 + len(v)] = v
        struct.pack_into("<Q", d, 0, 0xA0)

    def unknown(self, name, key):
        text = f"{name} request {key[0]:#x}.{key[1]:#x}"
        self.s.missing[text] += 1
        if self.s.missing[text] == 1:
            self.s.say("UNKNOWN " + text)
        return 1


NAMES = {"apm:am": "apm", "time:u": "time", "time:a": "time", "time:s": "time", "pl:u": "pl", "pl:s": "pl", "apm:p": "apm"}


class Card:
    """fsp-srv with the memory card only."""
    name = "fsp-srv"

    def __init__(self, system):
        self.s = system

    def call(self, q):
        if q.command == 1:
            return Answer()
        if q.command == 18:
            return Answer(objects=[Folder(self.s)])
        if q.command == 1003:
            return Answer()
        return None


GONE, EXISTS = 0x202, 0x402                         # 2002-0001, 2002-0002


class Folder:
    name = "IFileSystem"

    def __init__(self, system):
        self.s = system

    def host(self, path):
        parts = [x for x in path.split("/") if x not in ("", ".")]
        if ".." in parts or any(c in path for c in ":*?\"<>|"):
            return None
        low = [x.lower() for x in parts]
        if self.s.content and low[:3] == ["switch", "r3hd", "content"]:
            return self.s.content.joinpath(*parts[3:])
        return self.s.card.joinpath(*parts)

    def call(self, q):
        c = q.command
        if c == 10:
            return Answer()
        if c in (11, 12):
            return Answer(u64(64 << 30))
        path = q.path()
        h = self.host(path)
        self.s.saw_file(c, path, h)
        if h is None:
            return Answer(result=GONE)
        inside = self.s.content and (h == self.s.content or self.s.content in h.parents)
        if c == 7:
            return Answer(u32(0 if h.is_dir() else 1)) if h.exists() else Answer(result=GONE)
        if c == 14:
            if not h.exists():
                return Answer(result=GONE)
            t = int(h.stat().st_mtime)
            return Answer(u64(t) * 3 + b"\1" + bytes(7))
        if c == 8:
            mode = q.u32()
            if not h.is_file():
                return Answer(result=GONE)
            if inside and mode & 6:
                return Answer(result=0x2EE202 & 0xFFFFFFFF)
            return Answer(objects=[File(self.s, h, mode)])
        if c == 9:
            return Answer(objects=[Listing(self.s, h, q.u32())]) if h.is_dir() else Answer(result=GONE)
        if inside:
            return Answer(result=0x2EE202)          # the owner's game is never changed
        if c == 0:
            if h.exists():
                return Answer(result=EXISTS)
            if not h.parent.is_dir():
                return Answer(result=GONE)
            with h.open("wb") as f:
                f.truncate(q.u64(8))
            return Answer()
        if c == 1:
            if not h.is_file():
                return Answer(result=GONE)
            h.unlink()
            return Answer()
        if c == 2:
            if h.exists():
                return Answer(result=EXISTS)
            if not h.parent.is_dir():
                return Answer(result=GONE)
            h.mkdir()
            return Answer()
        if c == 3:
            if not h.is_dir():
                return Answer(result=GONE)
            if any(h.iterdir()):
                return Answer(result=0x1002)
            h.rmdir()
            return Answer()
        if c in (5, 6):
            to = self.host(q.path(1))
            if to is None or not h.exists():
                return Answer(result=GONE)
            if to.exists():
                return Answer(result=EXISTS)
            h.rename(to)
            return Answer()
        return None


class File:
    name = "IFile"

    def __init__(self, system, path, mode):
        self.s, self.f = system, path.open("r+b" if mode & 6 else "rb", buffering=0)

    def call(self, q):
        c = q.command
        if c == 0:
            at, size = q.u64(8), q.u64(16)
            a, n = q.outputs()[0]
            self.f.seek(at)
            data = self.f.read(min(size, n))
            q.mem.write(a, data)
            self.s.bytes_read += len(data)
            return Answer(u64(len(data)))
        if c == 1:
            at, size = q.u64(8), q.u64(16)
            a, n = q.inputs()[0]
            self.f.seek(at)
            self.f.write(q.mem.read(a, min(size, n)))
            return Answer()
        if c == 3:
            self.f.truncate(q.u64())
            return Answer()
        if c == 4:
            return Answer(u64(os.fstat(self.f.fileno()).st_size))
        return Answer() if c == 2 else None

    def closed(self):
        self.f.close()


class Listing:
    name = "IDirectory"

    def __init__(self, system, path, mode):
        self.s = system
        self.all = [p for p in sorted(path.iterdir()) if mode & (1 if p.is_dir() else 2)]
        self.at = 0

    def call(self, q):
        if q.command == 1:
            return Answer(u64(len(self.all)))
        if q.command == 0:
            a, n = q.outputs()[0]
            some = self.all[self.at:self.at + n // 0x310]
            self.at += len(some)
            q.mem.write(a, b"".join(p.name.encode()[:0x300].ljust(0x304, b"\0") + struct.pack("<bxxxq", 0 if p.is_dir() else 1, 0 if p.is_dir() else p.stat().st_size) for p in some))
            return Answer(u64(len(some)))
        return None


class Manager:
    """sm: hands out the services."""
    name = "sm"

    def __init__(self, system):
        self.s = system

    def call(self, q):
        if q.command == 0:
            return Answer()
        if q.command == 1:
            name = q.data[:8].split(b"\0")[0].decode()
            self.s.say(f"service {name}")
            if name == "fsp-srv":
                return Answer(objects=[Card(self.s)])
            name = NAMES.get(name, name)
            if name in ("nvdrv", "nvdrv:a", "nvdrv:s"):
                self.s.chip = self.s.chip or Chip(self.s)
                return Answer(objects=[self.s.chip])
            if name not in TABLES:
                self.s.missing[f"service {name}"] += 1
                return Answer(result=0xE15)         # 2021-0007: not registered
            return Answer(objects=[Named(self.s, name)])
        return None


class Session:
    def __init__(self, target):
        self.target, self.domain, self.next = target, None, 1

    def add(self, obj):
        k = self.next
        self.next += 1
        self.domain[k] = obj
        return k


class System:
    def __init__(self, options):
        self.o = options
        self.uc = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
        self.uc.ctl_set_cpu_model(A.UC_CPU_ARM64_A57)
        self.mem = Memory(self.uc)
        self.card, self.content = Path(options.card).resolve(), options.content and Path(options.content).resolve()
        self.handles, self.next_handle, self.events, self.shares = {}, 0x1100, {}, {}
        self.threads, self.current, self.ready = [], None, collections.deque()
        self.missing, self.calls, self.seen = collections.Counter(), collections.Counter(), collections.Counter()
        self.applet_messages = collections.deque([15])     # focus state changed
        self.trace = set(filter(None, options.trace.split(",")))
        self.pending, self.bytes_read, self.milestones = None, 0, []
        self.t0 = time.monotonic()
        self.names, self.starts = [], []
        self.uc.hook_add(unicorn.UC_HOOK_INTR, self.on_interrupt)
        self.uc.hook_add(unicorn.UC_HOOK_MEM_INVALID, self.on_fault)
        self.fault = self.chip = self.binder = None
        self.sounds, self.refused = [], 0
        self.presented = self.jobs = self.mapped_chip = 0
        self.refresh = 0

    # --- small things ---
    def now(self):
        return int((time.monotonic() - self.t0) * 1e9)

    def say(self, text):
        print(f"[{self.now() / 1e9:8.3f}] {text}", flush=True)

    def step(self, name):
        if name not in self.milestones:
            self.milestones.append(name)
            self.say(f"MILESTONE {name}")

    def where(self, a):
        base = self.base
        if self.starts and base <= a < base + self.nro_size:
            i = bisect.bisect_right(self.starts, a - base) - 1
            if i >= 0:
                return f"{self.names[i]}+{a - base - self.starts[i]:#x}"
        return f"{a:#x}"

    def handle(self, obj):
        self.next_handle += 1
        self.handles[self.next_handle] = obj
        return self.next_handle

    def shared(self, name, size):
        if name not in self.shares:
            self.shares[name] = (host_memory(size), size)
            if name == "time":                      # both clocks: the time of day less the steady clock
                for at in (0x40, 0x88):
                    ctypes.memmove(self.shares[name][0] + at, struct.pack("<q", int(time.time()) - self.now() // 10**9), 8)
        return ("shared", *self.shares[name])

    def firmware(self):
        v = [18, 0, 0, 0, 0, 0, 0, 0]
        return bytes(v).ljust(8, b"\0") + b"NX".ljust(0x20, b"\0") + b"0".ljust(0x40, b"\0") + b"18.0.0".ljust(0x18, b"\0") + b"stand-in for 18.0.0".ljust(0x80, b"\0")

    def saw_file(self, command, path, host):
        if self.seen[(command, path)] == 0 and "file" in self.trace:
            self.say(f"file {command} {path} {'there' if host and host.exists() else 'not there'}")
        self.seen[(command, path)] += 1
        if command == 8 and path.lower().endswith("default.xex") and host and host.exists():
            self.step("the game's program file is found")

    # --- loading, as the homebrew loader does it ---
    def load(self, program, symbols):
        data = Path(program).read_bytes()
        size, = struct.unpack_from("<I", data, 0x18)
        if data[0x10:0x14] != b"NRO0" or size > len(data):
            sys.exit(f"{program} is no complete homebrew program")
        segments = [struct.unpack_from("<II", data, 0x20 + 8 * i) for i in range(3)]
        bss, = struct.unpack_from("<I", data, 0x38)
        total = (size + bss + PAGE - 1) & -PAGE
        self.base, self.nro_size = 0x7100000000 & (self.mem.end - 1), total
        self.base = 0x2100000000
        # the emulated chip's tick counter runs at another rate: each read of it (mrs Xn, cntpct_el0) becomes a call of ours
        code, reads = bytearray(data[:segments[0][1]]), 0
        for at in range(0x80, len(code) - 3, 4):
            if code[at + 1] in (0xE0, 0xE1, 0xE2, 0xE3) and code[at + 2:at + 4] == b"\x3b\xd5":
                word, = struct.unpack_from("<I", code, at)
                if word & 0xFFFFFFE0 in (0xD53BE020, 0xD53BE040):
                    struct.pack_into("<I", code, at, 0xD4000001 | (0x400 + (word & 31)) << 5)
                    reads += 1
        data = bytes(code) + data[len(code):]
        host = host_memory(total)
        ctypes.memmove(host, data[:size], size)
        for (off, n), kind, rights in zip(segments, (ALIAS_CODE, ALIAS_CODE, ALIAS_CODE_DATA), (R | E, R, R | W)):
            end = total if rights & W else off + n
            self.mem.map(self.base + off, end - off, host + off, kind, rights)
        if symbols:
            for line in open(symbols, encoding="utf-8", errors="replace"):
                f = line.split(None, 2)
                if len(f) == 3 and f[1] in "tTwW":
                    self.starts.append(int(f[0], 16))
                    self.names.append(f[2].strip())
        self.memory_size = self.o.memory << 20
        self.heap = 0x3000000000
        self.mem.map(self.heap, self.memory_size, host_memory(self.memory_size), HEAP, R | W)
        # the loader's own page: entries, arguments; and the first thread's stack, 1 MB
        env, stack = 0x2000000000, 0x4000000000
        self.mem.map(env, 0x10000, host_memory(0x10000), CODE_DATA, R | W)
        self.mem.map(stack, 0x100000, host_memory(0x100000), STACK, R | W)
        self.tls_free = [0x5000000000 + 0x200 * i for i in range(8 * 512)]
        self.mem.map(0x5000000000, 0x200000, host_memory(0x200000), TLS, R | W)
        main = self.new_thread(self.base, env, stack + 0x100000, 0x2C)
        self.process = self.handle("process")
        self.mem.write(env + 0x1000, b"sdmc:/switch/r3hd/r3hd.nro\0")
        entries = [(1, 0, main.handle, 0), (10, 0, self.process, 0), (7, 0, 4, 1), (3, 1, self.heap, self.memory_size), (5, 0, 0, env + 0x1000),
                   (2, 0, env + 0x2000, env + 0x3000), (11, 0, 0, 0), (6, 0, 2**64 - 1, 2**64 - 1), (17, 0, 2**64 - 1, 0), (14, 0, 0x1234567890ABCDEF, 0xFEDCBA0987654321),
                   (15, 0, env + 0x4000, 0), (16, 0, 18 << 16, 0), (0, 0, env + 0x5000, 0)]
        self.mem.write(env, b"".join(struct.pack("<IIQQ", *e) for e in entries))
        self.set_first(main, 1, 2**64 - 1)
        self.set_first(main, 30, 0x2000008000)      # a return to the loader ends the run
        self.mem.write(0x2000008000, struct.pack("<I", 0xD4000001 | 0x3F0 << 5))
        self.start(main)
        self.say(f"loaded {size >> 20} MB at {self.base:#x}, {self.memory_size >> 20} MB of memory, {reads} reads of the tick counter")

    # --- threads ---
    def new_thread(self, entry, argument, stack, priority):
        t = Thread(0, self.tls_free.pop(0), priority)
        t.handle = self.handle(t)
        self.mem.write(t.tls, bytes(0x200))
        t.first = {X[0]: argument, SP: stack, PC: entry}
        return t

    def set_first(self, t, register, value):
        t.first[X[register]] = value

    def start(self, t):
        self.threads.append(t)
        self.make_ready(t)

    def make_ready(self, t):
        t.state, t.wake, t.reason = "ready", None, ""
        t.lock = t.key = t.address = t.objects = None
        self.ready.append(t)

    def enter(self, t):
        uc = self.uc
        if t is not self.current:
            if self.current is not None and self.current.state != "gone":
                self.current.context = uc.context_save()
            if t.context is None:
                for r in X:
                    uc.reg_write(r, 0)
                uc.reg_write(NZCV, 0)
                for i in range(32):
                    uc.reg_write(A.UC_ARM64_REG_Q0 + i, 0)
                uc.reg_write(A.UC_ARM64_REG_FPCR, 0)
                for r, v in t.first.items():
                    uc.reg_write(r, v)
            else:
                uc.context_restore(t.context)
            uc.reg_write(TPIDRRO, t.tls)
            self.current = t

    def wait(self, reason, timeout):
        """The running thread sleeps; timeout in ns, negative: for ever."""
        t = self.current
        t.state, t.reason, t.result = "waiting", reason, None
        t.wake = None if timeout < 0 else self.now() + timeout

    def resume(self, t, result, index=None):
        """Ends a wait with a result, which goes into the thread's registers when it runs."""
        t.result = (result, index)
        self.make_ready(t)

    def timers(self):
        now, nearest = self.now(), None
        beat = self.events.get("IApplicationDisplay.refresh")
        if beat is not None:
            if now >= self.refresh:
                self.refresh = now + 16_666_667
                self.signal(beat)
            nearest = self.refresh
        for sound in self.sounds:
            due = sound.beat(now)
            if due is not None and (nearest is None or due < nearest):
                nearest = due
        for t in self.threads:
            if t.state == "waiting" and t.wake is not None:
                if t.wake <= now:
                    self.resume(t, OK if t.reason == "sleep" else TIMED_OUT)
                elif nearest is None or t.wake < nearest:
                    nearest = t.wake
        return nearest

    def signal(self, obj):
        obj.signalled = True
        for t in self.threads:
            if t.state == "waiting" and t.objects and obj in t.objects:
                self.resume(t, OK, t.objects.index(obj))

    # --- running ---
    def on_interrupt(self, uc, number, _):
        self.pending = number
        uc.emu_stop()

    def on_fault(self, uc, access, address, size, value, _):
        self.fault = (access, address)
        return False

    def ticker(self):
        """Ends a thread's turn, through hzn_turn.c: stopped from outside, the emulator loses the exact program counter."""
        while True:
            time.sleep(0.003)
            self.turn.over = 1

    def turns(self, helper):
        lib = getattr(unicorn.unicorn, "uclib", None)
        if lib is None:
            from unicorn.unicorn_py3.unicorn import uclib as lib
        self.turn = Turn(0, 0, ctypes.cast(lib.uc_emu_stop, ctypes.c_void_p).value)
        self.helper, hook = ctypes.CDLL(str(Path(helper).resolve())), ctypes.c_size_t()
        if lib.uc_hook_add(self.uc._uch, ctypes.byref(hook), unicorn.UC_HOOK_BLOCK, ctypes.cast(self.helper.hzn_turn, ctypes.c_void_p),
                           ctypes.byref(self.turn), ctypes.c_uint64(1), ctypes.c_uint64(0)):
            raise Stop("the turn helper could not be installed")

    def run(self):
        self.turns(self.o.helper)
        threading.Thread(target=self.ticker, daemon=True).start()
        end = time.monotonic() + self.o.seconds
        last = time.monotonic()
        while time.monotonic() < end:
            nearest = self.timers()
            if not self.ready:
                alive = [t for t in self.threads if t.state == "waiting"]
                if nearest is None:
                    self.report("every thread waits for ever" if alive else "every thread has ended")
                    return 3
                time.sleep(min(max(nearest - self.now(), 0) / 1e9, 0.05))
                continue
            t = self.ready.popleft()
            if t.paused:
                self.ready.append(t)
                time.sleep(0.0005)
                continue
            self.enter(t)
            if t.result:
                self.uc.reg_write(X[0], t.result[0])
                if t.result[1] is not None:
                    self.uc.reg_write(X[1], t.result[1])
                t.result = None
            t.state = "running"
            began = time.monotonic()
            while t.state == "running":
                self.pending = self.fault = None
                pc = self.uc.reg_read(PC)
                try:
                    self.uc.emu_start(pc, 0xFFFF_FFFF_FFFF_FFF0)
                except unicorn.UcError as e:
                    if self.fault is None:
                        raise Stop(f"the CPU emulator stopped: {e} at {self.where(self.uc.reg_read(PC))}")
                if self.fault is not None:
                    self.take_fault(t)
                elif self.pending is not None:
                    self.system_call(t)
                if time.monotonic() - began > 0.004:
                    break
            t.ran += time.monotonic() - began
            if t.state == "running":
                t.state = "ready"
                self.ready.append(t)
            if time.monotonic() - last > 15:
                last = time.monotonic()
                self.say(f"running: {len([t for t in self.threads if t.state != 'gone'])} threads, {self.bytes_read >> 20} MB read, {self.jobs} jobs, {self.presented} pictures, {sum(self.calls.values())} system calls")
        self.report("time is up")
        return 0

    def faulting(self, start, address, write):
        """The emulator names the start of the block a fault happened in, with the registers of the moment itself. The instruction is the
        first load or store from there whose address is the one that faulted; first of the right kind, then of either (exclusive stores)."""
        read = self.uc.reg_read
        other = None
        for pc in range(start, start + 4 * 512, 4):
            try:
                w = self.mem.u32(pc)
            except Exception:  # noqa: BLE001 - the end of the code
                break
            r = access_of(w)
            if r is None:
                if w >> 26 & 0x1F == 5 or w >> 24 & 0xFE == 0x54 or w >> 25 & 0x3F in (0x1A, 0x1B) or w >> 25 == 0x6B:
                    break   # a jump ends the block
                continue
            kind, base, offset, index, size = r
            at = pc + offset if base is None else read(SP if base == 31 and kind != "zero" else X[base]) + offset if base != 31 or kind != "zero" else 0
            if index is not None:
                m, option, shift = index
                v = 0 if m == 31 else read(X[m])
                if option == 2:
                    v &= 0xFFFFFFFF
                elif option == 6:
                    v = (v & 0xFFFFFFFF ^ 0x80000000) - 0x80000000
                at += v << shift
            if kind == "zero":
                at &= ~63
            if (address - at) % (1 << 64) < size:
                if kind == "both" or (kind in ("store", "zero")) == write:
                    return pc
                other = other or pc
        return other or start

    def take_fault(self, t):
        """As the console's kernel: the program's entry is called with the kind of fault and a frame in the thread's own page."""
        uc, (access, address) = self.uc, self.fault
        pc = uc.reg_read(PC)
        t.faults += 1
        write = access in (unicorn.UC_MEM_WRITE_UNMAPPED, unicorn.UC_MEM_WRITE_PROT)
        fetch = access in (unicorn.UC_MEM_FETCH_UNMAPPED, unicorn.UC_MEM_FETCH_PROT)
        if not fetch:
            pc = self.faulting(pc, address, write)
        if "fault" in self.trace:
            self.say(f"t{t.id} fault {'write' if write else 'fetch' if fetch else 'read'} {address:#x} at {self.where(pc)} ({pc:#x})")
        self.enter_exception(t, 0x101 if not fetch else 0x100, pc, (0x20 << 26 if fetch else 0x24 << 26) | (1 << 25) | (0x47 if write else 7), address)

    def enter_exception(self, t, kind, pc, esr, far):
        uc = self.uc
        if getattr(t, "in_exception", False):
            raise Stop(f"a fault inside the fault handler at {self.where(pc)}, address {far:#x}")
        t.in_exception = True
        frame = t.tls + 0x1A0 - 0x1A0 + 0x100 - 0x100
        regs = [uc.reg_read(X[i]) for i in range(9)] + [uc.reg_read(X[30]), uc.reg_read(SP), pc]
        t.saved = regs
        # the kernel keeps frame and a small stack in a page of its own beside the thread's
        if not hasattr(t, "page"):
            self.mem.map(0x6000000000 + 0x10000 * t.id, 0x2000, host_memory(0x2000), TLS, R | W)
            t.page = 0x6000000000 + 0x10000 * t.id
        frame = t.page + 0x1E00
        self.mem.write(frame, struct.pack("<12Q4IQ", *regs, uc.reg_read(NZCV) & 0xF0000000, 0, 0, esr, far))
        uc.reg_write(X[0], kind)
        uc.reg_write(X[1], frame)
        uc.reg_write(SP, t.page + 0x1C00)
        uc.reg_write(PC, self.base)

    def return_from_exception(self, t, result):
        uc = self.uc
        if result:
            raise Stop(f"the program gave a fault back to the system ({result:#x}) at {self.where(t.saved[11])}")
        v = struct.unpack("<12Q4IQ", self.mem.read(t.page + 0x1E00, 120))
        for i in range(9):
            uc.reg_write(X[i], v[i])
        uc.reg_write(X[30], v[9])
        uc.reg_write(SP, v[10])
        uc.reg_write(PC, v[11])
        uc.reg_write(NZCV, v[12] & 0xF0000000)
        t.in_exception = False

    # --- system calls ---
    def system_call(self, t):
        uc, mem = self.uc, self.mem
        pc = uc.reg_read(PC)
        word = mem.u32(pc - 4)
        if self.pending != 2 or word & 0xFFE0001F != 0xD4000001:
            here = pc if self.pending != 2 else pc - 4
            code = mem.u32(here)
            if code == 0xD5300241 or self.pending in (1, 3, 7) or True:
                kind = {1: 0x101}.get(self.pending, 0x103)
                self.missing[f"CPU exception {self.pending} (instruction {code:#010x}) at {self.where(here)}"] += 1
                self.enter_exception(t, 0x104 if code >> 21 == 0x6A1 else 0x100, here, (0x3C << 26 if code >> 21 == 0x6A1 else 0) | (1 << 25), here)
                return
        n = word >> 5 & 0xFFFF
        self.calls[n] += 1
        if 0x400 <= n < 0x41F:
            uc.reg_write(X[n - 0x400], self.now() * 12 // 625)
            return
        a = [uc.reg_read(r) for r in X[:8]]
        f = CALLS.get(n)
        if f is None:
            self.missing[f"system call {n:#x}"] += 1
            self.say(f"UNKNOWN system call {n:#x} at {self.where(pc)} {[hex(v) for v in a]}")
            uc.reg_write(X[0], 0xF001)
            return
        r = f(self, t, a)
        if "svc" in self.trace and n not in (0x1E,):
            self.say(f"t{t.id} svc {n:#x} {[hex(v) for v in a[:5]]} -> {r}")
        if r is None:
            return
        for register, v in zip(X, r if isinstance(r, tuple) else (r,)):
            uc.reg_write(register, v & 0xFFFFFFFFFFFFFFFF)

    def release_lock(self, address):
        waiting = [t for t in self.threads if t.state == "waiting" and t.lock == address]
        waiting.sort(key=lambda t: t.priority)
        if not waiting:
            self.mem.put32(address, 0)
            return
        self.mem.put32(address, waiting[0].tag | (0x40000000 if len(waiting) > 1 else 0))
        self.resume(waiting[0], OK)

    def info(self, kind, sub):
        size = self.memory_size
        table = {0: 7, 1: 0xFFFFFFFFFFFFFFFF, 2: 0x1000000000, 3: 0x1000000000, 4: self.heap, 5: 0x1000000000, 6: size + (200 << 20), 7: size + (150 << 20), 8: 0,
                 11: 0x9E3779B97F4A7C15 * (sub + 1) & 0xFFFFFFFFFFFFFFFF, 12: 0x8000000, 13: self.mem.end - 0x8000000, 14: 0x4000000000, 15: 0x80000000,
                 16: 0, 17: 0, 18: 0x0100000000001000, 20: 0, 21: size + (200 << 20), 22: size + (150 << 20), 23: 1, 28: 0}
        if kind == 9:                               # the process' limits, a handle
            return OK, self.handle("limits")
        if kind not in table:
            self.missing[f"GetInfo {kind}"] += 1
            return 0xF001, 0
        return OK, table[kind]

    def query(self, at, address):
        m = self.mem
        s = m.find(address)
        if s is not None:
            e, _, kind, rights, attribute, locked = m.span[s]
            v = (s, e - s, kind, attribute | locked, 0 if locked else rights, 0, 0, 0)
        else:
            i = bisect.bisect_right(m.at, address)
            low = m.span[m.at[i - 1]][0] if i else 0
            high = m.at[i] if i < len(m.at) else m.end
            v = (low, high - low, FREE, 0, 0, 0, 0, 0) if address < m.end else (m.end, 2**64 - m.end, 0x10, 0, 0, 0, 0, 0)
        m.write(at, struct.pack("<QQ6I", *v))
        return OK, 0

    def alias(self, to, source, size, kind, rights, lock):
        """Shows the memory at source a second time at to."""
        m = self.mem
        spans = m.covered(source, size)
        if (to | source | size) % PAGE or not size:
            return BAD_ADDRESS
        if spans is None or not m.free(to, size) or any(m.span[s][5] for s in spans if lock):
            return BAD_STATE
        for s in spans:
            e, host, *_ = m.span[s]
            m.map(to + (s - source), e - s, host, kind, rights)
        if lock:
            m.protect(source, size, None, locked=True)
        return OK

    def unalias(self, to, source, size, unlock):
        m = self.mem
        if m.covered(to, size) is None:
            return BAD_STATE
        m.unmap(to, size)
        if unlock:
            m.protect(source, size, None, locked=False)
        return OK

    def request(self, t, a, base=None):
        session = self.handles.get(a & 0xFFFFFFFF)
        if not isinstance(session, Session):
            return BAD_HANDLE
        q = Request(self.mem, t.tls)
        if q.type == 2:
            return OK
        if q.type in (5, 7):
            q.open(False)
            answer = None
            if q.command == 0:
                if session.domain is None:
                    session.domain = {}
                    answer = Answer(u32(session.add(session.target)))
            elif q.command in (2, 4):
                other = Session(session.target)
                other.domain, other.next = session.domain, session.next
                answer = Answer(objects=[other])
            elif q.command == 3:
                answer = Answer(struct.pack("<H", 0x8000))
            self.answer(t, session, answer or Answer(result=0x1C20A), plain=True)
            return OK
        if not all(self.mem.usable(*x, 1) for x in q.send) or not all(self.mem.usable(*x, 2) for x in q.recv):
            self.refused += 1
            return BAD_STATE                       # the console's library then copies through a buffer of its own
        q.open(session.domain is not None)
        target = session.target if session.domain is None else session.domain.get(q.domain_object)
        if q.close:
            session.domain.pop(q.domain_object, None)
            self.mem.write(t.tls, bytes(0x40))
            return OK
        answer = target.call(q)
        if answer is None:
            self.missing[f"{target.name} command {q.command}"] += 1
            if self.missing[f"{target.name} command {q.command}"] == 1:
                self.say(f"UNKNOWN {target.name} command {q.command}, data {q.data[:32].hex()}")
            answer = Answer(result=0x1C80A)         # 2010-0228 region: unknown command
        elif "ipc" in self.trace and target.name not in ("IFile",):
            self.say(f"t{t.id} {target.name}.{q.command} -> {answer.result:#x} {len(answer.data)} bytes, {len(answer.objects)} parts")
        self.answer(t, session, answer)
        return OK

    def answer(self, t, session, answer, plain=False):
        domain = session.domain is not None and not plain
        objects = answer.objects
        copied = [self.handle(o) for o in answer.copy]
        body = b"SFCO" + struct.pack("<III", 0, answer.result, 0) + answer.data
        moved = []
        if domain:
            body = struct.pack("<IIII", len(objects), 0, 0, 0) + body + b"".join(u32(session.add(o)) for o in objects)
        else:
            moved = [self.handle(o if isinstance(o, Session) else Session(o)) for o in objects]
        special = bool(copied or moved)
        head = b""
        if special:
            head = u32(len(copied) << 1 | len(moved) << 5) + b"".join(map(u32, copied + moved))
        words = (len(body) + 3) // 4 + 4            # the message's own padding to 16 counts as data
        out = struct.pack("<II", 0, words | special << 31) + head
        out = out.ljust((len(out) + 15) & ~15, b"\0") + body
        if len(out) > 0x100:
            raise Stop(f"an answer of {len(out)} bytes does not fit")
        self.mem.write(t.tls, out.ljust(0x100, b"\0"))

    def report(self, why):
        self.say(f"END {why}")
        for t in self.threads:
            if t.state == "gone":
                continue
            if t is self.current:
                pc, lr, fp = (self.uc.reg_read(r) for r in (PC, X[30], X[29]))
            elif t.context is not None:
                pc, lr, fp = (t.context.reg_read(r) for r in (PC, X[30], X[29]))
            else:
                pc, lr, fp = t.first[PC], 0, 0
            chain = [self.where(pc), self.where(lr)]
            for _ in range(self.o.depth):
                s = self.mem.find(fp)
                if s is None or fp % 8:
                    break
                fp, ret = struct.unpack("<QQ", self.mem.read(fp, 16))
                if not ret:
                    break
                chain.append(self.where(ret))
            print(f"  t{t.id} {t.state} {t.reason} ran {t.ran:.1f} s, {t.faults} faults: " + " < ".join(chain))
        print("  milestones:", ", ".join(self.milestones) or "none")
        print("  not answered:", dict(self.missing.most_common(40)) or "nothing")
        if self.chip:
            print("  chip:", dict(self.chip.work))
        if self.sounds or self.refused:
            print("  sound:", [f"{x.pieces} pieces, {x.loud} not silent" for x in self.sounds], "  messages refused for their memory:", self.refused)
        print("  system calls:", {hex(k): v for k, v in self.calls.most_common(12)})


# --- the calls: (system, thread, registers) -> result, or a tuple of results, or None when the thread waits or was moved ---
def call_heap(s, t, a):
    return OK, s.heap


def call_exit_thread(s, t, a):
    t.state = "gone"
    s.tls_free.append(t.tls)
    s.signal(t)
    s.threads.remove(t)


def call_sleep(s, t, a):
    ns = ctypes.c_int64(a[0]).value
    s.uc.reg_write(X[0], 0)
    if ns <= 0:
        t.state = "ready"
        s.ready.append(t)
    else:
        s.wait("sleep", ns)


def call_create_thread(s, t, a):
    new = s.new_thread(a[1], a[2], a[3], a[4] & 0xFFFFFFFF)
    if "thread" in s.trace:
        s.say(f"new thread t{new.id} {s.where(a[1])}")
    s.step("a second thread is made")
    return OK, new.handle


def call_start_thread(s, t, a):
    s.start(s.handles[a[0]])
    return OK


def call_wait(s, t, a):
    n, timeout = a[2] & 0xFFFFFFFF, ctypes.c_int64(a[3]).value
    objects = [s.handles.get(h) for h in struct.unpack(f"<{n}I", s.mem.read(a[1], 4 * n))]
    if None in objects:
        return BAD_HANDLE, 0
    for i, o in enumerate(objects):
        if getattr(o, "signalled", False):
            return OK, i
    if timeout == 0:
        return TIMED_OUT, 0
    s.wait("objects " + ", ".join(getattr(o, "name", "") or type(o).__name__ for o in objects), timeout)
    t.objects = objects


def call_lock(s, t, a):
    owner, address, tag = a[0] & 0xFFFFFFFF, a[1], a[2] & 0xFFFFFFFF
    if s.mem.u32(address) != owner | 0x40000000:
        return OK
    s.wait(f"lock {address:#x}", -1)
    t.lock, t.tag = address, tag


def call_unlock(s, t, a):
    s.release_lock(a[0])
    return OK


def call_wait_key(s, t, a):
    address, key, tag, timeout = a[0], a[1], a[2] & 0xFFFFFFFF, ctypes.c_int64(a[3]).value
    s.release_lock(address)
    if timeout == 0:
        return TIMED_OUT
    s.mem.put32(key, 1)
    s.wait(f"condition {key:#x}", timeout)
    t.key, t.tag, t.behind = key, tag, address


def call_signal_key(s, t, a):
    key, count = a[0], ctypes.c_int32(a[1] & 0xFFFFFFFF).value
    waiting = sorted((w for w in s.threads if w.state == "waiting" and w.key == key), key=lambda w: w.priority)
    some = waiting if count <= 0 else waiting[:count]
    for w in some:
        held = s.mem.u32(w.behind)
        if held == 0:
            s.mem.put32(w.behind, w.tag)
            s.resume(w, OK)
        else:
            s.mem.put32(w.behind, held | 0x40000000)
            w.key, w.lock, w.wake, w.reason = None, w.behind, None, f"lock {w.behind:#x}"
    if len(some) == len(waiting):
        s.mem.put32(key, 0)
    return OK


def call_wait_address(s, t, a):
    address, kind, value, timeout = a[0], a[1] & 3, ctypes.c_int32(a[2] & 0xFFFFFFFF).value, ctypes.c_int64(a[3]).value
    now = ctypes.c_int32(s.mem.u32(address)).value
    if not (now == value if kind == 2 else now < value):
        return 0xFA01                               # the value is another one
    if kind == 1:
        s.mem.put32(address, now - 1)
    if timeout == 0:
        return TIMED_OUT
    s.wait(f"address {address:#x}", timeout)
    t.address = address


def call_signal_address(s, t, a):
    address, kind, value, count = a[0], a[1] & 3, ctypes.c_int32(a[2] & 0xFFFFFFFF).value, ctypes.c_int32(a[3] & 0xFFFFFFFF).value
    waiting = [w for w in s.threads if w.state == "waiting" and w.address == address]
    if kind:
        now = ctypes.c_int32(s.mem.u32(address)).value
        if now != value:
            return 0xFA01
        s.mem.put32(address, now + 1 if kind == 1 or not waiting else now - 2 if count <= 0 else now - 1 if len(waiting) <= count else now)
    for w in waiting if count <= 0 else waiting[:count]:
        s.resume(w, OK)
    return OK


def call_map_shared(s, t, a):
    o = s.handles.get(a[0])
    if not isinstance(o, tuple):
        return BAD_HANDLE
    if not s.mem.free(a[1], a[2]):
        return BAD_STATE
    s.mem.map(a[1], a[2], o[1], SHARED, a[3] & 3)
    return OK


def call_unmap(s, t, a):
    s.mem.unmap(a[1], a[2])
    return OK


def call_event_pair(s, t, a):
    e = Event("own")
    return OK, s.handle(e), s.handle(e)


def call_signal_event(s, t, a):
    s.signal(s.handles[a[0]])
    return OK


def call_clear_event(s, t, a):
    o = s.handles.get(a[0])
    was = getattr(o, "signalled", False)
    if isinstance(o, Event):
        o.signalled = False
    return OK if was else 0xFA01


def call_close(s, t, a):
    o = s.handles.pop(a[0], None)
    if isinstance(o, Session) and hasattr(o.target, "closed") and o.domain is None:
        o.target.closed()
    return OK if o is not None else BAD_HANDLE


def call_port(s, t, a):
    name = s.mem.text(a[1], 12)
    s.step("the program is relocated and asks for the system's services")
    return (OK, s.handle(Session(Manager(s)))) if name == "sm:" else (NOT_FOUND, 0)


def call_break(s, t, a):
    if a[0] & 0x80000000:
        return OK
    chain = s.where(s.uc.reg_read(X[30]))
    raise Stop(f"the program stopped itself (svcBreak {a[0]:#x}, {a[1]:#x}, {a[2]:#x}) from {chain}")


def call_debug_text(s, t, a):
    s.say("PROGRAM " + s.mem.read(a[0], a[1]).decode("utf-8", "replace").rstrip())
    return OK


def call_attribute(s, t, a):
    for v in s.mem.covered(a[0], a[1]) or []:
        s.mem.span[v][4] = a[3] & 8
    return OK


def call_permission(s, t, a):
    if s.mem.covered(a[0], a[1]) is None:
        return BAD_STATE
    s.mem.protect(a[0], a[1], a[2] & 7)
    return OK


def call_process_permission(s, t, a):
    if s.mem.covered(a[1], a[2]) is None:
        return BAD_STATE
    # code memory becomes data for good once it is opened for writing
    s.mem.protect(a[1], a[2], a[3] & 7, kind=ALIAS_CODE_DATA if a[3] & 2 else None)
    return OK


def call_loader_return(s, t, a):
    raise Stop(f"the program returned to the loader with {a[0]:#x}")


def call_core_mask(s, t, a):
    return OK, 0, 7


def call_context(s, t, a):
    o = s.handles.get(a[1])
    if not isinstance(o, Thread) or o.context is None:
        return BAD_STATE
    c = o.context
    s.mem.write(a[0], struct.pack("<32Q", *(c.reg_read(r) for r in X), c.reg_read(SP)) + struct.pack("<QII", c.reg_read(PC), c.reg_read(NZCV), 0) + bytes(0x210))
    return OK


def call_activity(s, t, a):
    o = s.handles.get(a[0])
    if not isinstance(o, Thread):
        return BAD_HANDLE
    o.paused = bool(a[1] & 1)
    return OK


def limit(s, which, used):
    return {0: s.memory_size + ((150 if used else 200) << 20), 1: len(s.threads) if used else 800, 2: 40 if used else 700}.get(which & 0xFF, 10 if used else 500)


CALLS = {
    0x01: call_heap, 0x02: call_permission, 0x03: call_attribute,
    0x04: lambda s, t, a: s.alias(a[0], a[1], a[2], STACK, R | W, True), 0x05: lambda s, t, a: s.unalias(a[0], a[1], a[2], True),
    0x06: lambda s, t, a: s.query(a[0], a[2]), 0x07: lambda s, t, a: (_ for _ in ()).throw(Stop("the program ended itself (svcExitProcess)")),
    0x08: call_create_thread, 0x09: call_start_thread, 0x0A: call_exit_thread, 0x0B: call_sleep,
    0x0C: lambda s, t, a: (OK, s.handles[a[1]].priority if isinstance(s.handles.get(a[1]), Thread) else t.priority),
    0x0D: lambda s, t, a: OK, 0x0E: call_core_mask, 0x0F: lambda s, t, a: OK, 0x10: lambda s, t, a: t.id % 3,
    0x11: call_signal_event, 0x12: call_clear_event, 0x13: call_map_shared, 0x14: call_unmap,
    0x15: lambda s, t, a: (OK, s.handle(("transfer", a[1], a[2]))), 0x16: call_close, 0x17: call_clear_event, 0x18: call_wait,
    0x19: lambda s, t, a: OK, 0x1A: call_lock, 0x1B: call_unlock, 0x1C: call_wait_key, 0x1D: call_signal_key,
    0x1E: lambda s, t, a: s.now() * 12 // 625, 0x1F: call_port, 0x21: lambda s, t, a: s.request(t, a[0]),
    0x24: lambda s, t, a: (OK, 0x51), 0x25: lambda s, t, a: (OK, s.handles[a[1]].id if isinstance(s.handles.get(a[1]), Thread) else t.id),
    0x26: call_break, 0x27: call_debug_text, 0x28: lambda s, t, a: s.return_from_exception(t, a[0] & 0xFFFFFFFF), 0x29: lambda s, t, a: s.info(a[1] & 0xFFFFFFFF, a[3]),
    0x30: lambda s, t, a: (OK, limit(s, a[2], False)), 0x31: lambda s, t, a: (OK, limit(s, a[2], True)), 0x37: lambda s, t, a: (OK, limit(s, a[2], True)),
    0x2A: lambda s, t, a: OK, 0x2B: lambda s, t, a: OK, 0x2C: lambda s, t, a: 0xD001, 0x32: call_activity, 0x33: call_context,
    0x34: call_wait_address, 0x35: call_signal_address, 0x45: call_event_pair,
    0x73: call_process_permission, 0x74: lambda s, t, a: s.alias(a[0], a[2], a[3], PROCESS, R | W, False),
    0x75: lambda s, t, a: s.unalias(a[0], a[2], a[3], False), 0x76: lambda s, t, a: s.query(a[0], a[3]),
    0x77: lambda s, t, a: s.alias(a[1], a[2], a[3], ALIAS_CODE, R, True), 0x78: lambda s, t, a: s.unalias(a[1], a[2], a[3], True),
    0x3F0: call_loader_return,
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("program")
    p.add_argument("card")
    p.add_argument("--content")
    p.add_argument("--symbols", help="the output of nm -n on the program with its symbols, for readable places")
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--memory", type=int, default=3185, help="MB the program gets; the console's title takeover leaves about 3185")
    p.add_argument("--helper", default="hzn_turn.dll" if os.name == "nt" else "hzn_turn.so", help="hzn_turn.c as a library")
    p.add_argument("--trace", default="")
    p.add_argument("--depth", type=int, default=8)
    s = System(p.parse_args())
    s.load(s.o.program, s.o.symbols)
    try:
        return s.run()
    except Stop as e:
        s.report(str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
