#!/usr/bin/env python3
"""play_arm64.py GAME_DIR GAMEDATA OUT STEPS [LEVEL] : the packaged ARM64 game under qemu-user in the cross image, driven by made-up input that exists
only inside this container. Hidden window, container-local Xvfb, software Vulkan, null sound device. Says nothing about speed or a real device.

STEPS, one a line ('#' comments). A second run with the same OUT continues with the same saves (OUT/home).
  log TEXT                   wait until the log holds TEXT (once more than when the step before ended)
  wait SECONDS   |   press CODE [SECONDS]   |   axis CODE VALUE     codes as in tools/m9_license_run.py: 40 Start, 44 A, 52 B; 300 to 303 sticks
  show                       the hidden window appears on the container's own screen (needed once before a picture)
  frame NAME                 one picture of that screen, OUT/STEPS-NAME.png
  saves NAME                 list of the save files with their hashes
  close | kill               end the game the normal way, or at once
"""
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
game_dir, data, out, steps = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
home, limit = out / "home", int(os.environ.get("LIMIT", "1500"))
for d in (home / "user", home / "cache"):
    d.mkdir(parents=True, exist_ok=True)
(home / ".asoundrc").write_text("pcm.!default { type null }\nctl.!default { type null }\n")
sched, log = out / "schedule.txt", out / f"{steps.stem}.log"
sched.write_text("# start\n")
log.unlink(missing_ok=True)
Path("/tmp/fb").mkdir(exist_ok=True)
env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"), DISPLAY=":99", SDL_VIDEODRIVER="x11",
           SDL_VIDEO_DRIVER="x11", SDL_AUDIO_DRIVER="alsa", VK_ICD_FILENAMES="/usr/share/vulkan/icd.d/lvp_icd.json", R3HD_NONINTRUSIVE="1",
           R3HD_M23_HAPTICS="suppressed", R3HD_INPUT_SCHEDULE=str(sched), LD_LIBRARY_PATH=str(game_dir))
screen = subprocess.Popen(["Xvfb", ":99", "-screen", "0", "640x360x24", "-nolisten", "tcp", "-fbdir", "/tmp/fb"], stderr=subprocess.DEVNULL)
time.sleep(1)
start, notes, seen, code = time.time(), [], 0, None
game = subprocess.Popen([os.environ.get("QEMU", "/opt/qemu/qemu-aarch64"), str(game_dir / "r3hd"), f"--game_data_root={data}", f"--user_data_root={home / 'user'}",
                         f"--cache_root={home / 'cache'}", "--gpu_plugin=xenos", "--license_mask=1", "--resolution_scale=1", "--window_width=640", "--window_height=360",
                         "--log_level=info", "--log_flush_interval=1", f"--log_file={log}", *([f"--cl=-level:{sys.argv[5]}"] if sys.argv[5:] else [])],
                        env=env, cwd=out, stdout=open(out / f"{steps.stem}.stdout", "w"), stderr=subprocess.STDOUT)


def note(what, **more):
    notes.append({"at": round(time.time() - start, 1), "step": what, **more})
    print(notes[-1], flush=True)


def text():
    return log.read_text(errors="replace") if log.is_file() else ""


def send(code_, value):
    with sched.open("a") as f:
        f.write(f"0 {code_} {value}\n")


def saves():
    return {str(p.relative_to(home / "user")): hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in sorted((home / "user").rglob("*")) if p.is_file()}


def show_window():
    """The game hides its window in test runs. Show it on this container's own screen, so that a picture can be taken."""
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    for f in (x.XDefaultRootWindow, x.XQueryTree, x.XMapWindow, x.XSync, x.XCloseDisplay, x.XGetGeometry):
        f.argtypes = None
    x.XDefaultRootWindow.restype = ctypes.c_ulong
    display = ctypes.c_void_p(x.XOpenDisplay(b":99"))
    root, a, b, many, n = ctypes.c_ulong(x.XDefaultRootWindow(display)), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
    x.XQueryTree(display, root, ctypes.byref(a), ctypes.byref(b), ctypes.byref(many), ctypes.byref(n))
    shown = 0
    for k in range(n.value):
        px, py, w, h, bw, d, r = ctypes.c_int(), ctypes.c_int(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_ulong()
        x.XGetGeometry(display, ctypes.c_ulong(many[k]), *map(ctypes.byref, (r, px, py, w, h, bw, d)))
        if w.value >= 320:
            x.XMapWindow(display, ctypes.c_ulong(many[k]))
            shown += 1
    x.XSync(display, 0)
    x.XCloseDisplay(display)
    return shown


failure = None
try:
    for raw in steps.read_text().splitlines():
        word, _, rest = raw.split("#")[0].strip().partition(" ")
        if not word:
            continue
        if game.poll() is not None:
            failure = f"the game ended before: {raw}"
            break
        if word == "log":
            while (at := text().find(rest, seen)) < 0 and game.poll() is None and time.time() - start < limit:
                time.sleep(1)
            if at < 0:
                failure = f"not in the log: {rest}"
                break
            seen = at + len(rest)
        elif word == "wait":
            time.sleep(float(rest))
        elif word == "press":
            c, _, hold = rest.partition(" ")
            send(c, 1)
            time.sleep(float(hold or 1.0))
            send(c, 0)
        elif word == "axis":
            send(*rest.split())
        elif word == "frame":
            shutil.copyfile("/tmp/fb/Xvfb_screen0", "/tmp/screen.xwd")
            line = subprocess.run([sys.executable, str(HERE / "xwd2png.py"), "/tmp/screen.xwd", str(out / f"{steps.stem}-{rest}.png")], capture_output=True, text=True).stdout
            note(raw, picture=line.strip().partition(": ")[2])
            continue
        elif word == "saves":
            note(raw, files=saves())
            continue
        elif word == "show":
            note(raw, windows=show_window())
            continue
        elif word == "close":
            game.terminate()
            code = game.wait(60)
        elif word == "kill":
            game.kill()
            code = game.wait(20)
        else:
            raise SystemExit(f"unknown step: {raw}")
        note(raw)
finally:
    if game.poll() is None:
        game.kill()
        game.wait(20)
    screen.terminate()
result = {"failure": failure, "exit": code, "seconds": round(time.time() - start), "saves": saves(), "steps": notes}
(out / f"{steps.stem}.json").write_text(json.dumps(result, indent=1))
print("PLAY_ARM64", "FAIL " + failure if failure else "OK", "exit", code)
sys.exit(1 if failure else 0)
