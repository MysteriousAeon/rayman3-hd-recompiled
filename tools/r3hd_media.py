#!/usr/bin/env python3
"""G6-P239 (D-465): movies and voice lines of data-only mods; the checks behind the override types `movie` and `voice` of
tools/r3hd_mods.py. Nothing here is executed from a mod, nothing decodes picture or sound, and no game file is written.

  movie   one of the game's twelve movies (Videos/NAME.bik) as a whole, from a Bink 1 file (BIKf .. BIKi) the author may
          distribute. The whole container is checked: size, frame index, sound packets, tracks, picture shape, rate. The
          runtime streams the installed file from disk (plan record `movie`).
  voice   one voice line in one language, from a WAV (PCM, 16-bit, mono, 8 to 48 kHz, 0.05 to 60 s). Every bank record of
          the line becomes a PCM record of the same length that points behind the original end of its sound container,
          where the plan places the new sound (plan record `grow`). The game's own sound bytes are never changed or read.

  sound   (G6-P259) the same for an effect or a piece of music, which has no language: mono or stereo, up to 300 s. The game
          builds its music from short pieces that it plays one after the other; each piece has its own name.

A record with a wrong size would crash the title while a level loads (E-736), so every record written is read back and its
range is compared with the grown container. Facts: RE_NOTES "Voice lines" and "Movies"; reports G6P223 and G6P230.

  r3hd_media.py voices GAME_DIR [TEXT]        authoring: voice lines by name: languages, length, levels
  r3hd_media.py sounds GAME_DIR [TEXT]        authoring: effects and music by name: length, channels, levels
  r3hd_media.py movies GAME_DIR               authoring: the movies: length, picture, sound tracks
  r3hd_media.py check-movie FILE GAME_DIR NAME     may FILE stand in for the movie NAME?
  r3hd_media.py selftest                      synthetic files only
"""
import array
import contextlib
import difflib
import hashlib
import re
import struct
import sys
import zipfile
import zlib
from pathlib import Path

sys.dont_write_bytecode = True

LANGUAGES = {"en": b"en  ", "fr": b"fr  ", "es": b"es  ", "it": b"it  ", "de": b"de  "}
MOVIES = ("ubi", "Logo_ESRB", "trailer", "intro", "mount4x", "fact22", "kna60", "menu10", "menu20", "menu30", "outro",
          "swamp51")                       # = kMovieNames of tools/m33_mod_overlay.h
SOUND_DIR = "GAMEDATAbin/WORLD/SOUND"
CONTAINERS = ("Stream.h00", "Stream.h01", "Static.hsx")   # = kSoundNames of tools/m33_mod_overlay.h
MAX_MOVIE = 256 << 20                      # bytes of one movie of a package (the largest original has 107,509,500)
MAX_MOVIES_TOTAL = 1 << 30                 # bytes of all movies of one package
MAX_SOUND_GROW = 256 << 20                 # = kMaxSoundGrowBytes: bytes one sound container may grow by
LEVEL_BUDGET = 64 << 20                    # bytes of replaced sound one level may load in one language
MIN_SECONDS, MAX_SECONDS = 0.05, 60.0
MAX_SOUND_SECONDS = 300.0                  # an effect or a piece of music; the level's budget is usually the tighter limit
ALIGN = 2048
LINE_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
SOUND_RE = re.compile(r"^[A-Za-z0-9_'.\-]{1,64}$")   # fourteen effects and pieces of music have such names
BINK = struct.Struct("<4s10I")             # signature, size - 8, frames, largest, frames, width, height, rate, base, flags, tracks
XMA, PCM = 5, 1


class MediaError(Exception):
    """(code, text): r3hd_mods.py turns it into its own refusal."""

    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


# --- movies --------------------------------------------------------------------------------------------------------

def bink_header(f, size: int) -> dict:
    """The header and tables of a Bink 1 file; `f` is left at the first frame."""
    def bad(why):
        return MediaError("BAD_MOVIE", why)
    raw = f.read(BINK.size)
    if len(raw) < BINK.size:
        raise bad("the file is too short for a Bink movie")
    sig, rest, frames, largest, frames2, w, h, num, den, _, ntr = BINK.unpack(raw)
    if sig not in (b"BIKf", b"BIKg", b"BIKh", b"BIKi"):
        raise bad("only Bink 1 movies work (a file that starts BIKf, BIKg, BIKh or BIKi); MP4 and Bink 2 cannot")
    if rest + 8 != size:
        raise bad(f"the header says {rest + 8} bytes, the file has {size}")
    if not 0 < frames <= 1_000_000 or frames2 != frames or not 0 < largest <= size:
        raise bad("frame count")
    if not num or not den or not 0 < w <= 32767 or not 0 < h <= 32767 or ntr > 16:
        raise bad("picture size, rate or number of sound tracks")
    tables = f.read(12 * ntr + 4 * (frames + 1))
    if len(tables) != 12 * ntr + 4 * (frames + 1):
        raise bad("the file ends inside its tables")
    most = struct.unpack_from(f"<{ntr}I", tables)
    fmt = [struct.unpack_from("<HH", tables, 4 * ntr + 4 * i) for i in range(ntr)]
    ids = struct.unpack_from(f"<{ntr}I", tables, 8 * ntr)
    index = struct.unpack_from(f"<{frames + 1}I", tables, 12 * ntr)
    at = [x & ~1 for x in index]
    if at[0] != BINK.size + len(tables) or at[-1] != size or any(b - a < 1 + 4 * ntr or b - a > largest
                                                                for a, b in zip(at, at[1:])):
        raise bad("the frame index does not cover the file")
    if not index[0] & 1:
        raise bad("the first frame is not a key frame")
    if len(set(ids)) != ntr or any(not 8000 <= r <= 48000 for r, _ in fmt):
        raise bad("sound tracks")
    return {"frames": frames, "width": w, "height": h, "num": num, "den": den, "seconds": frames * den / num,
            "ids": ids, "rates": [r for r, _ in fmt], "most": most, "at": at}


def scan_movie(f, size: int) -> dict:
    """Reads a movie once from its start to its end: every table and sound packet checked, and the file's SHA-256."""
    sha = hashlib.sha256()

    class Tee:
        def read(self, n):
            b = f.read(n)
            sha.update(b)
            return b
    t = Tee()
    try:
        m = bink_header(t, size)
        for a, b in zip(m["at"], m["at"][1:]):
            frame = t.read(b - a)
            if len(frame) != b - a:
                raise MediaError("BAD_MOVIE", "the file ends inside a frame")
            q = 0
            for most in m["most"]:
                n = struct.unpack_from("<I", frame, q)[0] if q + 4 <= len(frame) else len(frame)
                if q + 4 + n > len(frame) or n and (n < 4 or n % 4 or struct.unpack_from("<I", frame, q + 4)[0] > most):
                    raise MediaError("BAD_MOVIE", "a sound packet does not fit its frame")
                q += 4 + n
            if q >= len(frame):
                raise MediaError("BAD_MOVIE", "a frame without a picture")
        if f.read(1):
            raise MediaError("BAD_MOVIE", "data after the last frame")
        m["problem"] = None
    except MediaError as e:
        m = {"problem": e}
    while True:   # the hash covers the whole file, whatever its content (a damaged installed file is told by its hash)
        b = f.read(1 << 20)
        if not b:
            break
        sha.update(b)
    m["sha256"] = sha.hexdigest()
    return m


class MovieFile:
    """A movie of a package, never held in memory: a plain file or a member of a zip."""

    def __init__(self, path: Path, size: int, member=None):
        self.path, self.size, self.member, self._scan = Path(path), size, member, None

    def __len__(self):
        return self.size

    @contextlib.contextmanager
    def _open(self):
        if self.member:
            with zipfile.ZipFile(self.path) as z, z.open(self.member) as f:
                yield f
        else:
            with open(self.path, "rb") as f:
                yield f

    def copy(self, out):
        """Streams the bytes to `out`; a zip member that is longer or shorter than its header says is refused."""
        left = self.size
        with self._open() as f:
            while True:
                b = f.read(1 << 20)
                if not b:
                    break
                left -= len(b)
                if left < 0:
                    break
                out.write(b)
        if left:
            raise MediaError("BAD_MOVIE", "the file's size does not match")

    def scan(self) -> dict:
        if self._scan is None:
            try:
                with self._open() as f:
                    self._scan = scan_movie(f, self.size)
            except (OSError, zipfile.BadZipFile, zlib.error) as e:
                raise MediaError("BAD_MOVIE", f"cannot be read: {e}")
        return self._scan


def movie_fits(new: dict, old: dict, own_times=False) -> list:
    """Notes for the author (own_times: the mod sets subtitle times for this movie); raises when the title could not play `new` in place of `old` (its header)."""
    def bad(why):
        return MediaError("BAD_MOVIE", why)
    if new["problem"]:
        raise new["problem"]
    if new["width"] * old["height"] != old["width"] * new["height"]:
        raise bad(f"the picture is {new['width']}x{new['height']}; it must have the shape of {old['width']}x{old['height']}")
    if not 320 <= new["width"] <= 1920:
        raise bad(f"the picture is {new['width']} wide; 320 to 1920 is supported")
    if not 10 * new["den"] <= new["num"] <= 60 * new["den"]:
        raise bad("the frame rate must be 10 to 60 frames per second")
    ids = tuple(new["ids"])
    if old["ids"] and not ids:
        raise bad("the movie has no sound track")
    if ids and ids != (1,) and not {1, 2, 3, 4, 5} <= set(ids):
        # sub_8222D178 asks for track 1 and, when there is more than one track, for the console language's 1 .. 5
        raise bad(f"sound track IDs {list(ids)}: one track with ID 1, or the five IDs 1 to 5 (en, fr, es, it, de), are "
                  "needed; otherwise the movie would be silent")
    notes = []
    if abs(new["seconds"] - old["seconds"]) > 0.5 and not own_times:
        notes.append(f"{new['seconds']:.1f} s long instead of {old['seconds']:.1f} s: the subtitles keep the original's times unless the mod sets them")
    return notes


def original_movie(game: Path, name: str) -> tuple:
    p = game / "Videos" / f"{name}.bik"
    if not p.is_file():
        raise MediaError("NO_GAME_DATA", f"Videos/{name}.bik is missing")
    with open(p, "rb") as f:
        return p, bink_header(f, p.stat().st_size)


# --- sound files ---------------------------------------------------------------------------------------------------

def read_wav(data: bytes, channels_allowed=(1,), longest=MAX_SECONDS) -> dict:
    """{"rate", "frames", "channels", "pcm"} of a 16-bit PCM WAV; pcm is big-endian, as the title's banks hold sound."""
    def bad(why):
        return MediaError("BAD_SOUND", why)
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise bad("not a WAV file")
    p, fmt, pcm = 12, None, None
    while p + 8 <= len(data):
        tag, n = data[p:p + 4], struct.unpack_from("<I", data, p + 4)[0]
        if p + 8 + n > len(data):
            raise bad("a part of the file is longer than the file")
        if tag == b"fmt " and fmt is None:
            if n < 16:
                raise bad("format")
            fmt = struct.unpack_from("<HHIIHH", data, p + 8)
            if fmt[0] == 0xFFFE and n >= 40:   # WAVE_FORMAT_EXTENSIBLE holding plain PCM
                sub = data[p + 32:p + 48]
                if sub == bytes.fromhex("0100000000001000800000aa00389b71"):
                    fmt = (1,) + fmt[1:]
        elif tag == b"data" and pcm is None:
            pcm = data[p + 8:p + 8 + n]
        p += 8 + n + (n & 1)
    if fmt is None or pcm is None:
        raise bad("no format or no sound in the file")
    tag, channels, rate, average, block, bits = fmt
    if tag != 1 or bits != 16 or channels not in channels_allowed or block != 2 * channels or average != rate * block:
        raise bad(f"the sound must be uncompressed 16-bit {'mono' if channels_allowed == (1,) else 'mono or stereo'} (WAV, PCM)")
    if not 8000 <= rate <= 48000:
        raise bad(f"{rate} Hz; 8000 to 48000 is supported")
    frames = len(pcm) // block
    if len(pcm) % block or not MIN_SECONDS * rate - 1 < frames <= longest * rate:  # a rounded length is fine
        raise bad(f"{frames / rate:.2f} s; {MIN_SECONDS} to {longest:.0f} s is supported")
    big = bytearray(len(pcm))
    big[0::2], big[1::2] = pcm[1::2], pcm[0::2]
    return {"rate": rate, "frames": frames, "channels": channels, "pcm": bytes(big)}


def as_channels(wav: dict, channels: int) -> dict:
    """The recording with the original's channels: one becomes two equal ones, two become their mean."""
    if wav["channels"] == channels:
        return wav
    s = array.array("h")
    s.frombytes(wav["pcm"])
    if sys.byteorder == "little":
        s.byteswap()
    if channels == 2:
        out = array.array("h", bytes(4 * len(s)))
        out[0::2] = out[1::2] = s
    else:
        out = array.array("h", [(a + b) // 2 for a, b in zip(s[0::2], s[1::2])])
    if sys.byteorder == "little":
        out.byteswap()
    return dict(wav, channels=channels, pcm=out.tobytes())


# --- sound banks ---------------------------------------------------------------------------------------------------

def parse_bank(d: bytes) -> list:
    """The objects of one .hxx bank."""
    at = struct.unpack_from(">I", d)[0]
    if d[at:at + 4] != b"XDNI":
        raise ValueError("no index")
    count = struct.unpack_from(">I", d, at + 8)[0]
    o, out = at + 12, []
    for _ in range(count):
        n = struct.unpack_from(">I", d, o)[0]
        cls = d[o + 4:o + 4 + n].decode("ascii")
        o += 4 + n
        a, b, off, size, _, links = struct.unpack_from(">6I", d, o)
        o += 24 + 8 * links
        k = struct.unpack_from(">I", d, o)[0]
        langs = [struct.unpack_from(">4sIII", d, o + 4 + 16 * i) for i in range(k)]
        o += 4 + 16 * k
        if off + size > at:
            raise ValueError("an object outside the bank")
        out.append((cls, (a, b), off, size, langs))
    return out


def wave_record(b: bytes) -> dict:
    """A wave-file record (RE_NOTES "Voice lines"); `at` = offset of its sound position."""
    at = 4 + struct.unpack_from(">I", b)[0] + 8
    offset, size = struct.unpack_from(">II", b, at)
    f = at + 17
    tag, channels, rate, _, _, bits = struct.unpack_from(">HHIIHH", b, f)
    _, _, length = struct.unpack_from(">I12xII", b, f + 24)
    p, marks = f + 52, []
    has = struct.unpack_from(">I", b, p)[0]
    p += 4
    if has == 1:
        n = struct.unpack_from(">I", b, p)[0]
        p += 4
        for _ in range(n):
            pos, k = struct.unpack_from(">II", b, p)
            marks.append((p, pos, b[p + 8:p + 8 + k].decode("latin-1")))
            p += 8 + k
    k = struct.unpack_from(">I", b, p)[0]
    if p + 4 + k != len(b):
        raise ValueError("unexpected length")
    return {"at": at, "offset": offset, "size": size, "tag": tag, "channels": channels, "rate": rate, "bits": bits,
            "length": length, "marks": marks, "container": b[p + 4:].decode("latin-1")}


def pcm_record(b: bytes, offset: int, frames: int, rate: int, channels=1) -> bytes:
    """The same record for `frames` of 16-bit big-endian PCM at `offset`; its markers stay inside the sound."""
    w = wave_record(b)
    out, f = bytearray(b), w["at"] + 17
    struct.pack_into(">II", out, w["at"], offset, frames * 2 * channels)
    struct.pack_into(">HHIIHH", out, f, PCM, channels, rate, rate * 2 * channels, 2 * channels, 4)   # bits as a power of two
    for p, pos, _ in w["marks"]:
        scaled = pos * rate // max(w["rate"], 1)          # a marker keeps its time, not its sample number
        struct.pack_into(">I", out, p, min(scaled, frames - 1))
    return bytes(out)


ANY = ""   # the "language" of a sound that has none: an effect, a piece of music


def voice_index(game: Path) -> dict:
    """{(name, language): [(bank path, offset in the bank, record)]} of every wave: the voice lines with a language, and
    effects and music (G6-P259) with ANY."""
    root = game / SOUND_DIR
    banks = sorted(root.glob("*.hxx"))
    if not banks:
        raise MediaError("NO_GAME_DATA", f"{SOUND_DIR} holds no sound banks")
    codes = {v: k for k, v in LANGUAGES.items()}
    out = {}
    for p in banks:
        d = p.read_bytes()
        try:
            objects = parse_bank(d)
            waves = {c: (off, size) for cls, c, off, size, _ in objects if "WaveFile" in cls}
            for cls, _, off, size, langs in objects:
                if not cls.endswith("WavResData"):
                    continue
                o = off + 4 + struct.unpack_from(">I", d, off)[0] + 12
                n = struct.unpack_from(">I", d, o)[0]
                name = d[o + 4:o + 4 + n].decode("latin-1")
                if not langs:   # 13 bytes of volume, speed and marks, then the wave
                    w = waves[struct.unpack_from(">II", d, o + 4 + n + 13)] if o + 4 + n + 21 == off + size else None
                    if w is None:
                        raise ValueError(f"{name}: an unexpected sound")
                    out.setdefault((name, ANY), []).append((p, w[0], d[w[0]:w[0] + w[1]]))
                for code, _, a, b in langs:
                    if code in codes and (a, b) in waves:
                        w = waves[(a, b)]
                        out.setdefault((name, codes[code]), []).append((p, w[0], d[w[0]:w[0] + w[1]]))
        except (ValueError, KeyError, struct.error, UnicodeDecodeError) as e:
            raise MediaError("TARGET_CHANGED", f"{p.name} is not a supported sound bank: {e}")
    return out


def container_path(game: Path, name: str) -> Path:
    for c in CONTAINERS:
        if c.lower() == name.lower():
            return game / SOUND_DIR / c
    raise MediaError("TARGET_CHANGED", f"unknown sound container {name!r}")


def find_line(index: dict, line: str, language: str) -> list:
    got = index.get((line, language))
    if got is None:
        names = {n.lower(): n for n, lang in index if (lang == ANY) == (language == ANY)}
        near = difflib.get_close_matches(line.lower(), names, 1, 0.75)
        what = "sound" if language == ANY else "voice line"
        raise MediaError("TARGET_CHANGED", f"{line}: no such {what} in this game" + (f" (did you mean {names[near[0]]}?)" if near else "")
                         + (f"; it is a voice line, use the type 'voice'" if language == ANY and any(n == line for n, _ in index) else ""))
    for p, _, rec in got:
        try:
            w = wave_record(rec)
            ok = w["tag"] == XMA and (w["container"] == wave_record(got[0][2])["container"] or language == ANY)
        except (ValueError, struct.error):
            ok = False
        if not ok:
            raise MediaError("TARGET_CHANGED", f"{line}: an unexpected record in {p.name}")
    return got


class VoicePlacer:
    """Places the sounds of all applied mods behind the ends of the game's sound containers."""

    def __init__(self, game: Path):
        self.game, self.index, self.ends, self.sizes, self.load, self.taken = game, None, {}, {}, {}, {}

    def line(self, line: str, language: str) -> list:
        if self.index is None:
            self.index = voice_index(self.game)
        return find_line(self.index, line, language)

    def add(self, line: str, language: str, wav: dict) -> list:
        """[(file, offset, new bytes, description)]: the sound and every record of the line."""
        records = self.line(line, language)
        if language == ANY:
            wav = as_channels(wav, wave_record(records[0][2])["channels"])
        label = f"{line}.{language}" if language else line
        data = wav["pcm"] + bytes(-len(wav["pcm"]) % ALIGN)
        for bank, _, _ in records:
            others = [self.load.get((bank, k), 0) for k in LANGUAGES] if language == ANY else [self.load.get((bank, ANY), 0)]
            if self.load.get((bank, language), 0) + max(others) + len(data) > LEVEL_BUDGET:   # a level loads one language
                raise MediaError("TOO_LARGE", f"{line}: more than {LEVEL_BUDGET >> 20} MiB of replaced {'voices' if language else 'sounds'} in {bank.stem}")
        first = {}   # a few pieces of music lie in another container for some levels: the new sound goes into each
        for r in records:
            first.setdefault(wave_record(r[2])["container"].upper(), []).append(r)
        out = []
        for part in first.values():
            out += self.place(line, label, wav, data, part)
        for bank in {r[0] for r in records}:
            self.load[(bank, language)] = self.load.get((bank, language), 0) + len(data)
        return out

    def place(self, line: str, label: str, wav: dict, data: bytes, records: list) -> list:
        target = container_path(self.game, wave_record(records[0][2])["container"])
        if target not in self.ends:
            if not target.is_file():
                raise MediaError("NO_GAME_DATA", f"{target.name} is missing")
            self.sizes[target] = self.ends[target] = target.stat().st_size
        out, at = [], self.ends[target]
        if at % ALIGN:   # the shipped containers end on a boundary; the plan must cover every added byte
            pad = -at % ALIGN
            out.append((target, at, bytes(pad), "voice padding"))
            at += pad
        if at + len(data) - self.sizes[target] > MAX_SOUND_GROW or at + len(data) > 0x7FFFFFFF:
            raise MediaError("TOO_LARGE", f"{line}: more than {MAX_SOUND_GROW >> 20} MiB of replaced sounds")
        out.append((target, at, data, f"voice {label}"))
        end = at + len(data)
        for bank, off, rec in records:
            new = pcm_record(rec, at, wav["frames"], wav["rate"], wav["channels"])
            back = wave_record(new)
            if len(new) != len(rec) or back["tag"] != PCM or back["size"] != len(wav["pcm"]) or back["channels"] != wav["channels"] \
                    or not self.sizes[target] <= back["offset"] <= back["offset"] + back["size"] <= end:
                raise MediaError("STRUCTURE_CHECK", f"{line}: the new record of {bank.name} is wrong")
            out.append((bank, off, new, f"voice record {label}"))
        self.ends[target] = end
        return out


# --- commands ------------------------------------------------------------------------------------------------------

def list_voices(game: Path, text: str) -> list:
    rows = {}
    for (name, lang), recs in voice_index(game).items():
        if lang != ANY and text.lower() in name.lower():
            w = wave_record(recs[0][2])
            r = rows.setdefault(name, {"line": name, "seconds": {}, "levels": sorted({p.stem for p, _, _ in recs}),
                                       "mouth_markers": len(w["marks"])})
            r["seconds"][lang] = round(w["length"] / w["rate"], 2)
    return [rows[k] for k in sorted(rows)]


def list_sounds(game: Path, text: str) -> list:
    rows = []
    for (name, lang), recs in sorted(voice_index(game).items()):
        if lang == ANY and text.lower() in name.lower():
            w = wave_record(recs[0][2])
            rows.append({"name": name, "seconds": round(w["length"] / w["rate"], 2), "channels": w["channels"], "rate": w["rate"],
                         "levels": sorted({p.stem for p, _, _ in recs})})
    return rows


def main() -> int:
    a = sys.argv[1:]
    try:
        if a == ["selftest"]:
            return selftest()
        if len(a) in (2, 3) and a[0] == "voices":
            rows = list_voices(Path(a[1]), a[2] if len(a) == 3 else "")
            for r in rows:
                print(f"{r['line']}: " + " ".join(f"{k} {v:.2f} s" for k, v in sorted(r["seconds"].items()))
                      + f"; levels {', '.join(r['levels'])}")
            print(f"{len(rows)} lines")
            return 0
        if len(a) in (2, 3) and a[0] == "sounds":
            rows = list_sounds(Path(a[1]), a[2] if len(a) == 3 else "")
            for r in rows:
                many = len(r["levels"]) > 8
                print(f"{r['name']}: {r['seconds']:.2f} s, {'stereo' if r['channels'] == 2 else 'mono'}; levels "
                      f"{', '.join(r['levels'][:8])}" + (f" and {len(r['levels']) - 8} more" if many else ""))
            print(f"{len(rows)} sounds")
            return 0
        if len(a) == 2 and a[0] == "movies":
            for name in MOVIES:
                p, m = original_movie(Path(a[1]), name)
                print(f"{name}: {m['seconds']:.2f} s, {m['width']}x{m['height']}, {m['num'] / m['den']:.2f} frames per second, "
                      f"sound track IDs {list(m['ids'])}")
            return 0
        if len(a) == 4 and a[0] == "check-movie" and a[3] in MOVIES:
            p = Path(a[1])
            for n in movie_fits(MovieFile(p, p.stat().st_size).scan(), original_movie(Path(a[2]), a[3])[1]):
                print(f"note: {n}")
            print("accepted")
            return 0
    except (MediaError, OSError) as e:
        print(f"refused: {e}")
        return 2
    print(__doc__)
    return 2


# --- synthetic files (also used by the tests of r3hd_mods.py) ------------------------------------------------------

def make_movie(frames=4, width=1280, height=720, ids=(1,), sig=b"BIKi", rate=30, body=40) -> bytes:
    ntr = len(ids)
    start = BINK.size + 12 * ntr + 4 * (frames + 1)
    frame = struct.pack("<II", 4, 64) * ntr + bytes((i * 7) & 255 for i in range(body))
    at = [start + i * len(frame) for i in range(frames + 1)]
    out = BINK.pack(sig, at[-1] - 8, frames, len(frame), frames, width, height, rate, 1, 0, ntr)
    out += struct.pack(f"<{ntr}I", *[64] * ntr) + struct.pack("<HH", 44100, 0x7000) * ntr + struct.pack(f"<{ntr}I", *ids)
    return out + struct.pack(f"<{frames + 1}I", *[at[0] | 1] + at[1:]) + frame * frames


def make_wav(frames=2000, rate=22050, channels=1, bits=16, tag=1, value=0x0102) -> bytes:
    data = struct.pack("<H", value) * (frames * channels)
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * channels * bits // 8, channels * bits // 8, bits)
    body = b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def make_wave_record(offset, size, length, rate, marks, container, channels=1) -> bytes:
    cls = b"CXBoxWaveFileIdObj"
    b = struct.pack(">I", len(cls)) + cls + struct.pack(">II", 1, 2) + struct.pack(">IIIf", offset, size, 0, 1.0) + b"\3"
    b += struct.pack(">HHIIHHH", XMA, channels, rate, 9000, 2, 16, 34) + bytes(6) + struct.pack(">I12xII", length, 384, length) + bytes(4)
    b += struct.pack(">I", 1 if marks else 0)
    if marks:
        b += struct.pack(">I", len(marks)) + b"".join(struct.pack(">II", p, len(n)) + n for p, n in marks)
    return b + struct.pack(">I", len(container)) + container


def make_bank(lines) -> bytes:
    """lines: [(name, {language code: record})]; ANY for an effect or music."""
    body, index, count, uid = bytearray(4), b"", 0, 100
    for name, recs in lines:
        langs = b""
        for code, rec in recs.items():
            uid += 1
            index += struct.pack(">I", 18) + b"CXBoxWaveFileIdObj" + struct.pack(">6I", uid, 7, len(body), len(rec), 1, 0) + bytes(4)
            langs += struct.pack(">4sIII", LANGUAGES[code], 0, uid, 7) if code else b""
            body += rec
            count += 1
        cls = b"CXBoxWavResData"
        res = struct.pack(">I", len(cls)) + cls + bytes(12) + struct.pack(">I", len(name)) + name
        if ANY in recs:
            res += bytes(13) + struct.pack(">II", uid, 7)
        uid += 1
        index += struct.pack(">I", len(cls)) + cls + struct.pack(">6I", uid, 7, len(body), len(res), 1, 0)
        index += struct.pack(">I", len(langs) // 16) + langs
        body += res
        count += 1
    struct.pack_into(">I", body, 0, len(body))
    return bytes(body) + b"XDNI" + struct.pack(">II", 1, count) + index


def selftest() -> int:
    import io
    import tempfile
    done = []

    def check(what, ok):
        done.append(bool(ok))
        if not ok:
            print("FAIL", what)

    def refused(fn, code):
        try:
            fn()
        except MediaError as e:
            return e.code == code
        return False
    good = make_movie()
    scan = lambda b: scan_movie(io.BytesIO(b), len(b))
    old = bink_header(io.BytesIO(good), len(good))
    m = scan(good)
    check("a good movie is accepted and hashed", m["problem"] is None and m["sha256"] == hashlib.sha256(good).hexdigest()
          and movie_fits(m, old) == [])
    check("five tracks are accepted", movie_fits(scan(make_movie(ids=(1, 2, 3, 4, 5))), old) == [])
    check("another length gives a note", len(movie_fits(scan(make_movie(frames=40)), old)) == 1)
    for what, b in (("shape", make_movie(width=320, height=400)), ("too large", make_movie(width=2560, height=1440)),
                    ("track ID", make_movie(ids=(2,))), ("three tracks", make_movie(ids=(1, 2, 3))),
                    ("silent", make_movie(ids=())), ("rate", make_movie(rate=5)), ("Bink 2", make_movie(sig=b"KB2j")),
                    ("too narrow", make_movie(width=160, height=90))):
        check(f"refused: {what}", refused(lambda: movie_fits(scan(b), old), "BAD_MOVIE"))
    check("every shortened movie is refused", all(scan(good[:n])["problem"] for n in range(len(good))))
    head = len(good) - 4 * 48
    changed = 0
    for i in range(head):
        b = bytearray(good)
        b[i] ^= 0x40
        r = scan(bytes(b))
        check("a changed movie never raises anything else", r["problem"] is None or r["problem"].code == "BAD_MOVIE")
        changed += r["problem"] is not None
    check("most changes of the tables are noticed", changed > head // 2)
    w = read_wav(make_wav())
    check("a WAV becomes big-endian", w["frames"] == 2000 and w["rate"] == 22050 and w["pcm"][:4] == b"\1\2\1\2")
    ext = make_wav()
    ext = ext[:16] + struct.pack("<I", 40) + struct.pack("<H", 0xFFFE) + ext[22:36] + struct.pack("<HHI", 22, 16, 4) \
        + bytes.fromhex("0100000000001000800000aa00389b71") + ext[36:]
    check("an extensible PCM WAV is accepted", read_wav(ext)["frames"] == 2000)
    for what, b in (("stereo", make_wav(channels=2)), ("8 bits", make_wav(bits=8)), ("float", make_wav(tag=3)),
                    ("rate", make_wav(rate=4000)), ("too short", make_wav(frames=100)), ("too long", make_wav(frames=8000 * 61, rate=8000)),
                    ("not a WAV", b"ID3" + bytes(100)), ("cut", make_wav()[:-10]), ("empty", b"")):
        check(f"refused sound: {what}", refused(lambda: read_wav(b), "BAD_SOUND"))
    with tempfile.TemporaryDirectory() as d:
        game = Path(d)
        root = game / SOUND_DIR
        root.mkdir(parents=True)
        two = read_wav(make_wav(channels=2, value=0x0304), (1, 2), MAX_SOUND_SECONDS)
        check("a stereo sound is read whole, and mono and stereo become each other", two["channels"] == 2 and len(two["pcm"]) == 8000
              and as_channels(w, 2)["pcm"][:8] == b"\1\2" * 4 and as_channels(two, 1)["pcm"] == b"\3\4" * 2000 and as_channels(w, 1) is w)
        (root / "Stream.h00").write_bytes(bytes(4096))
        (root / "Stream.h01").write_bytes(bytes(2000))
        rec = lambda off, c=b"STREAM.H00", marks=((100, b"A"), (9000, b"B")): make_wave_record(off, 1024, 9984, 22041, marks, c)
        (root / "one.hxx").write_bytes(make_bank([(b"VD_A", {"en": rec(0), "fr": rec(1024)}), (b"VD_B", {"en": rec(0, b"STREAM.H01")})]))
        (root / "two.hxx").write_bytes(make_bank([(b"VD_A", {"en": rec(0), "fr": rec(1024)})]))
        pl = VoicePlacer(game)
        out = pl.add("VD_A", "en", w)
        check("one sound and two records", [(p.name, len(b)) for p, _, b, _ in out][0] == ("Stream.h00", 4096)
              and sorted(p.name for p, _, _, _ in out[1:]) == ["one.hxx", "two.hxx"] and out[0][1] == 4096)
        r = wave_record(out[1][2])
        check("the record describes the sound", (r["offset"], r["size"], r["tag"], r["rate"], r["bits"]) == (4096, 4000, 1, 22050, 4))
        check("markers keep their time and stay inside", [x[1] for x in r["marks"]] == [100, 1999])
        check("only the record's own bytes change", len(out[1][2]) == len(rec(0)) and r["container"] == "STREAM.H00")
        second = pl.add("VD_A", "fr", w)
        check("the next sound follows", second[0][1] == 8192)
        third = pl.add("VD_B", "en", w)
        check("an odd end is padded first", [(x[1], len(x[2])) for x in third[:2]] == [(2000, 48), (2048, 4096)])
        check("unknown line", refused(lambda: pl.add("VD_C", "en", w), "TARGET_CHANGED"))
        check("another case is explained", refused(lambda: pl.add("vd_a", "en", w), "TARGET_CHANGED"))
        snd = lambda off, c=b"STREAM.H00", ch=1: make_wave_record(off, 512, 4992, 22041, (), c, ch)
        (root / "one.hxx").write_bytes(make_bank([(b"VD_A", {"en": rec(0), "fr": rec(1024)}), (b"VD_B", {"en": rec(0, b"STREAM.H01")}),
                                                  (b"MU_X", {ANY: snd(0, ch=2)}), (b"FX_Y", {ANY: snd(0)})]))
        (root / "two.hxx").write_bytes(make_bank([(b"VD_A", {"en": rec(0), "fr": rec(1024)}), (b"MU_X", {ANY: snd(0, b"STREAM.H01", 2)})]))
        ps = VoicePlacer(game)
        a, b = ps.add("MU_X", ANY, w), ps.add("FX_Y", ANY, two)
        r = [wave_record(x[2]) for x in a if x[0].suffix == ".hxx"]
        check("music in two containers: the sound goes into both, a mono recording becomes stereo",
              sorted(x[0].name for x in a) == ["Stream.h00", "Stream.h01", "Stream.h01", "one.hxx", "two.hxx"]
              and [(x["channels"], x["size"], x["tag"], x["container"]) for x in r] == [(2, 8000, 1, "STREAM.H00"), (2, 8000, 1, "STREAM.H01")])
        check("an effect keeps its one channel", [wave_record(x[2])["channels"] for x in b if x[0].suffix == ".hxx"] == [1])
        check("a voice line is no sound and says so; a sound is no voice line", refused(lambda: ps.add("VD_A", ANY, w), "TARGET_CHANGED")
              and refused(lambda: ps.add("MU_X", "en", w), "TARGET_CHANGED"))
        check("the lists keep them apart", [r["name"] for r in list_sounds(game, "")] == ["FX_Y", "MU_X"] and len(list_voices(game, "")) == 2)
        big = read_wav(make_wav(frames=48000 * 60, rate=48000))
        n = 0
        try:
            while n < 20:
                pl.add("VD_A", "en", big)
                n += 1
        except MediaError as e:
            check("the level's budget holds", e.code == "TOO_LARGE" and n == LEVEL_BUDGET // len(big["pcm"]))
        (root / "two.hxx").write_bytes(b"\0\0\0\4XDNJ")
        check("a damaged bank is refused", refused(lambda: voice_index(game), "TARGET_CHANGED"))
        (root / "two.hxx").unlink()
        rows = list_voices(game, "vd_a")
        check("the list names the line", len(rows) == 1 and rows[0]["levels"] == ["one"] and set(rows[0]["seconds"]) == {"en", "fr"})
        z = game / "m.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
            f.writestr("a.bik", good)
        mf, buf = MovieFile(z, len(good), "a.bik"), io.BytesIO()
        mf.copy(buf)
        check("a movie in a zip is streamed", buf.getvalue() == good and mf.scan()["problem"] is None)
        check("a zip member of another size is refused", refused(lambda: MovieFile(z, len(good) - 1, "a.bik").copy(io.BytesIO()), "BAD_MOVIE"))
    n = done.count(False)
    print(f"R3HD_MEDIA_SELFTEST {'PASS' if not n else 'FAIL'} {len(done) - n}/{len(done)}")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
