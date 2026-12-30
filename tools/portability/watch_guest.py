#!/usr/bin/env python3
"""watch_guest.py OUT ADDRESS... : inside the container (needs CAP_SYS_PTRACE), prints every change of guest words of the running game.
Reads /proc/PID/mem only, from the moment the game's memory exists. An address "A>100" follows a list: the word at A, then the word 100 bytes into that object, and so on.
"A+BYTES" watches a whole area and prints each word that changed as address:old>new."""
import os
import re
import struct
import subprocess
import sys
import time

BASE, out = 0x100000000, open(sys.argv[1], "w", buffering=1)
areas = [(int(a.split("+")[0], 16), int(a.split("+")[1], 16)) for a in sys.argv[2:] if "+" in a]
wants = [(int(a.split(">")[0], 16), int(a.split(">")[1]) if ">" in a else None) for a in sys.argv[2:] if "+" not in a]
mem = None
for _ in range(600):
    for pid in subprocess.run(["pgrep", "-f", "game_data_root"], capture_output=True, text=True).stdout.split():
        try:
            if re.search(r"game-[a-z0-9]+/r3hd", open(f"/proc/{pid}/maps").read()):
                mem = open(f"/proc/{pid}/mem", "rb", 0)
                break
        except OSError:
            pass
    if mem:
        break
    time.sleep(0.1)


def word(address):
    try:
        mem.seek(BASE + address)
        return struct.unpack(">I", mem.read(4))[0]
    except (OSError, struct.error, ValueError):
        return None


def area(address, size):
    try:
        mem.seek(BASE + address)
        return struct.unpack(f">{size // 4}I", mem.read(size))
    except (OSError, struct.error, ValueError):
        return None


start, last, count, held, changes = time.monotonic(), None, 0, {}, {}
while mem and time.monotonic() - start < 900:
    for address, size in areas:
        new, old = area(address, size), held.get(address)
        if new and old and new != old:
            diff = [(address + 4 * i, a, b) for i, (a, b) in enumerate(zip(old, new)) if a != b]
            for where, _, _ in diff:
                changes[where] = changes.get(where, 0) + 1
            text = " ".join(f"{w:x}:{a:x}>{b:x}" for w, a, b in diff if changes[w] <= 6)  # a counter would fill the file
            if text:
                out.write(f"{time.monotonic() - start:.3f} {text}\n")
        held[address] = new or old
    if not wants:
        if not held or all(v is None for v in held.values()):
            time.sleep(0.05)
        elif not os.path.exists(f"/proc/{pid}/maps") or area(*areas[0]) is None:
            break
        count += 1
        time.sleep(0.0005)
        continue
    now = []
    for address, link in wants:
        chain = [word(address)]
        while link is not None and chain[-1] and len(chain) < 12:
            chain.append(word(chain[-1] + link))
        now.append(chain)
    if all(c[0] is None for c in now):
        if last or not os.path.exists(f"/proc/{pid}/maps"):
            break
        time.sleep(0.05)
        continue
    count += 1
    if now != last:
        out.write(f"{time.monotonic() - start:.3f} " + " | ".join(",".join("-" if v is None else f"{v:x}" for v in c) for c in now) + "\n")
        last = now
    time.sleep(0.0005)
out.write(f"END samples={count}\n")
