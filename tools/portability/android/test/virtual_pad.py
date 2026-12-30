#!/usr/bin/env python3
"""A virtual Xbox 360 controller inside the emulator, by Android's own `uinput` tool; no controller of this computer is read or moved.

  virtual_pad.py STEPS | adb shell uinput -
      STEPS  words in order:  A B X Y LB RB BACK START L3 R3   press for 0.12 s
             lx=-1 ly=0.5 rx ry (right and down are positive)  lt=1 rt=0   an axis stays until it is changed
             up down left right   the cross, pressed for 0.12 s        w2.5   wait seconds
The controller exists from the first step to the last."""
import json
import sys

KEYS = {"A": 304, "B": 305, "X": 307, "Y": 308, "LB": 310, "RB": 311, "BACK": 314, "START": 315, "GUIDE": 316, "L3": 317, "R3": 318}
AXES = {"lx": 0, "ly": 1, "lt": 2, "rx": 3, "ry": 4, "rt": 5}
CROSS = {"left": (16, -1), "right": (16, 1), "up": (17, -1), "down": (17, 1)}


def steps(words):
    info = lambda low, high: {"value": 0, "minimum": low, "maximum": high, "fuzz": 0, "flat": 0, "resolution": 0}  # noqa: E731
    yield {"command": "register", "name": "Virtual test pad", "vid": 0x045E, "pid": 0x028E, "bus": "usb", "ff_effects_max": 4,
           "configuration": [{"type": 100, "data": [1, 3, 21]}, {"type": 101, "data": list(KEYS.values())}, {"type": 103, "data": [*AXES.values(), 16, 17]},
                             {"type": 107, "data": [80]}],
           "abs_info": [{"code": c, "info": info(0, 255) if n in ("lt", "rt") else info(-32768, 32767)} for n, c in AXES.items()]
           + [{"code": c, "info": info(-1, 1)} for c in (16, 17)]}
    wait = lambda s: {"command": "delay", "duration": int(s * 1000)}  # noqa: E731
    event = lambda kind, code, value: {"command": "inject", "events": [kind, code, value, 0, 0, 0]}  # noqa: E731
    yield wait(1)
    for w in words:
        if w in KEYS or w in CROSS:
            kind, code, on = (1, KEYS[w], 1) if w in KEYS else (3, *CROSS[w])
            yield from (event(kind, code, on), wait(.12), event(kind, code, 0), wait(.12))
        elif w[0] == "w":
            yield wait(float(w[1:]))
        else:
            name, value = w.split("=")
            yield event(3, AXES[name], round(float(value) * (255 if name in ("lt", "rt") else 32767)))


if __name__ == "__main__":
    for row in steps(sys.argv[1:]):
        print(json.dumps({"id": 1, **row}))
