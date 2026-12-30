"""G6-P221 (D-450): a setting means the same in the running game as at the launch.

usage: python tools/g6p221_live_settings_regression.py [PATH_OF_r3hd_live_apply_test]

1. Every registry setting has one row in tools/m2_host/r3hd_live_apply.h, and its variable is the one play.ps1 and
   r3hd_play.py start the game with.
2. With the test program: the header's frame rate plan, forced V-Sync, mouse scale and window sizes equal
   r3hd_settings.py and play.ps1 for every value.
3. The variables of live settings are read through r3hd_live.h only; a consumer that asks getenv() once would keep the
   launch value and the panel would say "Applied." wrongly.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import r3hd_settings as rs  # noqa: E402
sys.path.insert(0, str(TOOLS / "linux"))
import r3hd_play as launcher  # noqa: E402

fails, checks = [], 0


def check(ok, text):
    global checks
    checks += 1
    if not ok:
        fails.append(text)


header = (TOOLS / "m2_host/r3hd_live_apply.h").read_text(encoding="utf-8")
ROWS = {k: (env, when) for k, env, when in re.findall(r'\{"(\w+)", "(\w*)", When::(\w+)\}', header)}
registry = rs.load_registry()
keys = set(registry["settings"])
check(set(ROWS) == keys, f"rows and registry differ: {sorted(set(ROWS) ^ keys)}")

play = (TOOLS / "play.ps1").read_text(encoding="utf-8-sig")
linux = (TOOLS / "linux/r3hd_play.py").read_text(encoding="utf-8") + (TOOLS / "r3hd_settings.py").read_text(encoding="utf-8")
for key, (env, when) in ROWS.items():
    if not env:
        continue
    check(re.search(rf"\$env:{env}\b", play), f"play.ps1 never sets {env}")
    if env != "R3HD_DISPLAY_VSYNC":  # Linux chooses V-Sync by the Vulkan present modes
        check(env in linux, f"r3hd_play.py never sets {env}")

# 3. no second reader
LIVE = {env for env, when in ROWS.values() if env and when != "kRestart"} | set(rs.RATE_ENV) | {"R3HD_PAD_MAP"}
ALLOWED = {"r3hd_live.h", "r3hd_live_test.cpp", "r3hd_live_apply_test.cpp"}
reader = re.compile(r'(?:std::)?getenv\(\s*"(R3HD_\w+)"')
for path in [*TOOLS.glob("*.h"), *(TOOLS / "m2_host").glob("*.h"), *(TOOLS / "m2_host").glob("*.cpp")]:
    if path.name in ALLOWED:
        continue
    for name in reader.findall(path.read_text(encoding="utf-8", errors="replace")):
        check(name not in LIVE, f"{path.name} reads {name} with getenv: a live change never reaches it")

# 2. the rules
if len(sys.argv) > 1:
    out = subprocess.run([str(Path(sys.argv[1]).resolve()), "dump"], capture_output=True, text=True, check=True).stdout
    seen = {"RATE": 0, "MOUSE": 0, "WINDOW": 0, "ROW": 0, "SCALE": 0}
    for line in out.splitlines():
        kind, *f = line.split("\t")
        seen[kind] += 1
        if kind == "RATE":
            limit, fg, *rest = f
            want = {n: "" for n in rs.RATE_ENV} | rs.frame_rate_plan(limit, fg)["env"]
            check(rest[:5] == [str(want[n]) for n in rs.RATE_ENV], f"rate {limit} {fg}: {rest[:5]} != {want}")
            for vsync, got in zip(("off", "on"), rest[5:]):
                above = fg == "on" and limit != "unlimited" and int(limit) > 120
                check(got == ("off" if above else vsync), f"vsync {limit} {fg} {vsync}: {got}")
        elif kind == "MOUSE":
            check(abs(float(f[1]) - round(2 ** ((int(f[0]) - 50) / 25), 4)) < 1e-9, f"mouse {f}")
        elif kind == "SCALE":  # G6-P243: the resolution while the game runs is the one a start would choose
            size, setting, wide = (int(f[0]), int(f[1])), f[2], f[3] == "1"
            rows = launcher.render_scale(setting, size)
            columns = launcher.wide_columns(rows, size, setting == "auto") if wide else rows
            check(f[4] == ("1.5" if setting == "1.5" else f"{columns}x{rows}"), f"scale {f}: {columns}x{rows}")
        elif kind == "ROW":
            check(f[0] in ROWS and ROWS[f[0]][0] == f[1], f"row {f}")
        elif kind == "WINDOW":
            aw, ah, fw, fh, dpi, wanted, w, h = int(f[0]), int(f[1]), int(f[2]), int(f[3]), int(f[4]), f[5], int(f[6]), int(f[7])
            if wanted == "auto":
                check((w, h) == (1280 * dpi // 96, 720 * dpi // 96), f"window {f}")
                continue
            ask = tuple(map(int, wanted.split("x")))
            check(w <= ask[0] and h <= ask[1], f"window larger than asked: {f}")
            check(not aw or (w + fw <= aw and h + fh <= ah) or h == 360, f"window does not fit: {f}")
            if not aw or (ask[0] + fw <= aw and ask[1] + fh <= ah):
                check((w, h) == ask, f"window reduced without need: {f}")
            elif ask[0] / ask[1] > 1.8:  # G6-P232: a wide window that must shrink keeps its shape (m31 has play.ps1's numbers)
                check(abs(w * ask[1] - h * ask[0]) <= 4 * ask[0], f"wide window changed shape: {f}")
    check(seen["RATE"] == 604 and seen["MOUSE"] == 100 and seen["WINDOW"] == 72 and seen["ROW"] == len(ROWS) and seen["SCALE"] == 160, f"dump {seen}")

# G6-P228 (D-457): what the generator reports has a text in both languages for every state a person can see.
strings = json.loads((TOOLS.parent / "config/settings/ui_strings.json").read_text(encoding="utf-8"))["strings"]
states = re.findall(r'\{"(\w+)", "([^"]+)"\}', header[header.index("FrameGenText("):])
check(len(states) == 6, f"frame generation states {states}")
for state, text in states:
    check(strings.get(text, {}).get("en") == text and strings.get(text, {}).get("tr"), f"frame generation text {state}")

for f in fails:
    print("FAIL", f)
print(f"G6P221_LIVE_SETTINGS_REGRESSION {'FAIL' if fails else 'PASS'} checks={checks} fails={len(fails)}")
sys.exit(1 if fails else 0)
