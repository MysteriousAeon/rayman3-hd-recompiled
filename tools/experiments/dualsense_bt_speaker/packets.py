#!/usr/bin/env python3
"""G6-P224 research: the Bluetooth reports that carry sound to a DualSense speaker, built and checked offline.

This file never lists, opens or writes to a controller and is not part of any package. It fixes the byte layout that an
attended test would send, so that such a test cannot fail over a wrong length, sequence or checksum.

The layout is described in public notes (github.com/Gcsman110/dualsense-bluetooth-audio and awalol/DS5Dongle, both MIT).
The code here is our own. Sony documents none of it: SUPPORTED by those notes, not verified by us on a controller.

  0x39, 547 bytes   sequence, control block, vibration block (silent), speaker block with two Opus frames, CRC-32
  0x31, 78 bytes    speaker volume and output path; without it the speaker may be off while every write succeeds

  packets.py selftest
"""
import struct
import sys
import zlib

AUDIO, AUDIO_BYTES = 0x39, 547
STATE, STATE_BYTES, STATE_BODY = 0x31, 78, 47
FRAME_BYTES, FRAMES, FRAME_MS = 200, 2, 10      # Opus, 48 kHz, stereo, 10 ms, constant 160 kbit/s
OPUS_TOC = 0xF4                                 # CELT, full band, 10 ms, stereo, one frame a packet
HAPTIC_BYTES = 128                              # two blocks of 64; zero is no vibration
CONTROL, HAPTIC, SPEAKER = 0x91, 0xD2, 0xD3     # block number with its flag bits


def checksum(report: bytes) -> bytes:
    """CRC-32 over the transaction byte of an output report (0xA2, not part of the buffer) and the report."""
    return struct.pack("<I", zlib.crc32(b"\xa2" + report))


def audio_report(sequence: int, first: bytes, second: bytes) -> bytes:
    """20 ms of sound. `sequence` counts reports from 0."""
    for frame in (first, second):
        if len(frame) != FRAME_BYTES or frame[0] != OPUS_TOC:
            raise ValueError("an Opus frame must be 200 bytes, 48 kHz stereo, 10 ms, constant bit rate")
    body = bytes([AUDIO, (sequence & 15) << 4,
                  CONTROL, 6, 0x7E, 0, 0, 0, 48, sequence * 2 & 0xFF,
                  HAPTIC, 64]) + bytes(HAPTIC_BYTES) + bytes([SPEAKER, FRAME_BYTES]) + first + second
    return (body + checksum(body)).ljust(AUDIO_BYTES, b"\0")


def volume_report(sequence: int, volume: int) -> bytes:
    """Speaker volume and path only. The flags name nothing else, so lights, triggers and rumble keep their owner."""
    if not 0 <= volume <= 0x64:
        raise ValueError("volume 0 to 100")
    state = bytearray(STATE_BODY)
    state[0] = 0x80 | 0x20                      # valid: output path, speaker volume. Not 0x01 / 0x02 (rumble), 0x10 (headphones)
    state[5] = volume
    state[7] = 3 << 4                           # path: speaker
    body = bytes([STATE, (sequence & 15) << 4 | 2]) + bytes(state)
    body = body.ljust(STATE_BYTES - 4, b"\0")
    return body + checksum(body)


def blocks(report: bytes) -> list[tuple[int, bytes]]:
    """The blocks of an audio report, walked the way the notes describe. ValueError for anything malformed."""
    if len(report) != AUDIO_BYTES or report[0] != AUDIO:
        raise ValueError("not an audio report")
    if report[542:546] != checksum(report[:542]):
        raise ValueError("checksum")
    found, at = [], 2
    while at < 542:
        kind, size = report[at], report[at + 1]
        size *= 2 if kind & 0x40 else 1         # two parts of `size` bytes each
        if at + 2 + size > 542:
            raise ValueError("block passes the end")
        found.append((kind & 0x3F, report[at + 2:at + 2 + size]))
        at += 2 + size
    return found


def ogg_packets(data: bytes) -> list[bytes]:
    """Opus packets of a single-stream Ogg file, without its two header packets."""
    out, part, at = [], b"", 0
    while at < len(data):
        if data[at:at + 4] != b"OggS" or at + 27 > len(data):
            raise ValueError("not an Ogg page")
        table = data[at + 27:at + 27 + data[at + 26]]
        at += 27 + len(table)
        for size in table:
            part += data[at:at + size]
            at += size
            if size < 255:
                out.append(part)
                part = b""
        if at > len(data):
            raise ValueError("Ogg page passes the end")
    if len(out) < 2 or not out[0].startswith(b"OpusHead"):
        raise ValueError("not Opus")
    return out[2:]


def selftest() -> int:
    failures = []

    def check(ok, name):
        if not ok:
            failures.append(name)
            print("FAIL", name)

    def refused(call, *args):
        try:
            call(*args)
        except ValueError:
            return True
        return False
    a, b = bytes([OPUS_TOC]) + b"\x11" * 199, bytes([OPUS_TOC]) + b"\x22" * 199
    reports = [audio_report(n, a, b) for n in range(300)]
    r = reports[1]
    check(len(r) == 547 and r[:2] == b"\x39\x10" and r[546] == 0, "length, number, sequence")
    check((r[2], r[3], r[10], r[11], r[140], r[141]) == (0x91, 6, 0xD2, 64, 0xD3, 200), "blocks at the described places")
    check(r[142:342] == a and r[342:542] == b and not any(r[12:140]), "both frames, silent vibration")
    check([k for k, _ in blocks(r)] == [0x11, 0x12, 0x13] and blocks(r)[2][1] == a + b, "a reader finds the same blocks")
    check([x[1] >> 4 for x in reports[:18]] == [n % 16 for n in range(18)], "sequence wraps at 16")
    check([x[9] for x in reports[126:130]] == [252, 254, 0, 2], "frame counter goes by two and wraps at 256")
    # The constant another project uses in place of the prefix byte must give the same checksum.
    crc = 0xEADA2D49 ^ 0xFFFFFFFF
    for byte in r[:542]:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0xEDB88320 if crc & 1 else 0)
    check(struct.pack("<I", crc ^ 0xFFFFFFFF) == r[542:546], "checksum agrees with the second description")
    for n in (1, 9, 141, 300, 543):
        check(refused(blocks, r[:n] + bytes([r[n] ^ 4]) + r[n + 1:]), f"one changed bit at {n} is seen")
    check(refused(audio_report, 0, a[:-1], b) and refused(audio_report, 0, b"\xfc" + a[1:], b), "wrong frames are refused")
    v = volume_report(3, 40)
    check(len(v) == 78 and v[:3] == b"\x31\x32\xa0" and v[74:] == checksum(v[:74]), "volume report framing")
    check({i: x for i, x in enumerate(v[2:74]) if x} == {0: 0xA0, 5: 40, 7: 0x30}, "volume report touches volume and path only")
    check(refused(volume_report, 0, 101) and refused(volume_report, 0, -1), "volume range")
    head, tags = b"OpusHead" + bytes(11), b"OpusTags" + bytes(8)

    def page(*packets):
        table = b"".join(b"\xff" * (len(p) // 255) + bytes([len(p) % 255]) for p in packets)
        return b"OggS" + bytes(22) + bytes([len(table)]) + table + b"".join(packets)
    ogg = page(head) + page(tags) + page(a, b, b"x" * 600)
    check(ogg_packets(ogg) == [a, b, b"x" * 600], "Ogg pages")
    check(refused(ogg_packets, ogg[:-1]) and refused(ogg_packets, b"RIFF" + ogg) and refused(ogg_packets, page(a, b)), "damaged Ogg")
    print(f"DUALSENSE_BT_PACKETS {'FAIL' if failures else 'PASS'} {len(failures)} failures; no device was opened")
    return 1 if failures else 0


if __name__ == "__main__":
    if sys.argv[1:] != ["selftest"]:
        sys.exit(__doc__)
    sys.exit(selftest())
