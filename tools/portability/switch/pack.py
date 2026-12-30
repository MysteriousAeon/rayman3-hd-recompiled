#!/usr/bin/env python3
"""The folder for a console's memory card (sdmc:/switch/r3hd): the program, settings.txt with the HD+ profile and
lighter texture filtering, the list the first check compares the game's files with (names and sizes only), and the instructions.

    pack.py PROGRAM.nro OUT        OUT must be new or empty. No game data goes in: the owner puts the game's own files into content/."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools/portability"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import button_pictures  # noqa: E402
import notices  # noqa: E402
from basic_graphics import basic  # noqa: E402
from r3hd_profile_env import profile_env  # noqa: E402

MANIFEST = ROOT / "reports/milestone1/data/content_manifest.tsv"
# The first model's graphics chip at its normal speed: less filtering, and down from 1280x720 to 640x360 when it cannot keep up (D-531);
# it starts at the low one, because lowering it stopped the logo for seven seconds (D-546).
# Basic graphics also take back what G6-P316 changed in the driver and the renderer, in case a console does not like it.
OLD_WAYS = {"R3HD_GPU_OLD_DESCRIPTOR": "1", "R3HD_EARLY_UPLOADS": "off", "R3HD_SKIP_CLEARED_COPY": "off"}
LIGHTER = {"R3HD_TEXTURE_FILTER": "aniso4", "R3HD_SCALE_WHEN_SLOW": "on", "R3HD_SCALE_LOWEST": "0.5", "R3HD_SCALE_START": "lowest",
           # G6-P325/G6-P326: steady 30 FPS profile (skips sleeps when GPU-bound, logs frame-interval p50/p95/p99), conservative dynamic-res
           # hysteresis (avoids disruptive mid-gameplay 1.2-1.8s stalls), and smooth hardware scaling (avoids FSR 1's 6-8 ms Tegra X1 overhead).
           "R3HD_SWITCH_FPS": "30", "R3HD_SCALE_TARGET_FPS": "30", "R3HD_SCALE_CONSERVATIVE": "on", "R3HD_UPSCALE": "smooth",
           # D-548: the title's own smoothing is three full-screen passes and three copies of the picture, the most expensive thing it draws here
           "R3HD_EDGE_SMOOTHING": "none"}
# Not speed: buttons by their place on the pad, gentle 10% vibration by default (0 disables), and subtitles for what is said during play, too (D-548).
# The title's own "Subtitles" option still decides whether there are any.
CONSOLE = {"R3HD_BUTTONS": "place", "R3HD_VIBRATION": "10"}
# G6-P338: the settings of the card when the setup could make the graphics file: those of the console test of 2026-12-28 (native_test_5), which
# has no line of LIGHTER for the emulated renderer. Without a usable graphics file the program takes the emulated renderer by itself.
NATIVE = {"R3HD_RENDERER": "plume", "R3HD_NATIVE_SHADERS": "sdmc:/switch/r3hd/cache/native_renderer_shaders.bin", "R3HD_NATIVE_SCALE": "1",
          "R3HD_TEXTURE_FILTER": "aniso4", "R3HD_EDGE_SMOOTHING": "none", **CONSOLE}
NATIVE_TEXT = """# Rayman 3 HD Recompiled, native renderer (HD+). One NAME=value or --option=value a line.
# Back to the compatible renderer: copy settings_xenos.txt over settings.txt. Saves stay as they are.
# It needs cache/native_renderer_shaders.bin, which the setup makes from your own game. Without it the compatible renderer is used.
#
# R3HD_PLUME_HANDHELD_RES  720p (default), 900p or 1080p in handheld mode: finer, but slower
# R3HD_PLUME_DOCKED_RES    720p (default), 900p or 1080p in docked mode
# R3HD_PLUME_OSD           off without this line; 1: frames per second and resolution on the screen
# R3HD_PLUME_RETRY         1: try the native renderer again after a start that failed; take the line out again afterwards
# R3HD_EDGE_SMOOTHING      none: fastest, coarser edges; corrected: smoother, slower
# R3HD_BUTTONS             place or letter
# R3HD_VIBRATION           0 none; 1 to 100 a weak one (default 10), experimental
{}
"""
GAME = ROOT / "private/extracted/5841123F"   # read for places and check numbers of button_pictures.bin; nothing of it goes in
README = """RAYMAN 3 HD RECOMPILED FOR NINTENDO SWITCH - EXPERIMENTAL PREVIEW

This folder belongs to switch/r3hd on the console's memory card. The setup on a computer or in the Android app prepares it completely;
the instructions are in README.txt of the archive you downloaded. It changes nothing outside its own folder and asks for no higher clock speed.

WITHOUT THE SETUP
1. Copy this folder "r3hd" into the folder "switch" of the memory card, so that there is switch/r3hd/r3hd.nro.
2. Copy your own extracted game files (Default.xex and everything beside it, about 2 GB) into switch/r3hd/content.
3. Leave about 1 GB free. The faster native renderer needs its graphics file, which only the setup makes; without it the compatible one is used.

START
Hold R while you start any installed game. The homebrew menu opens. Choose "Rayman 3 HD Recompiled".
Not from the album: there a program gets too little memory. The program says so itself if it happens.
The first start prepares shaders and can stand still for a while.

SETTINGS
They are lines in settings.txt; each file explains its own. settings_native.txt and settings_xenos.txt are the two renderers' originals:
copy one of them over settings.txt to go back to it.
Everything works without a change. For the native renderer you can add these lines; to go back, take them out again:
  R3HD_PLUME_HANDHELD_RES=900p   or 1080p: a finer picture in handheld mode, with fewer frames per second. Without the line: 720p.
  R3HD_PLUME_DOCKED_RES=900p     or 1080p: the same in the dock. Without the line: 720p.
  R3HD_PLUME_OSD=1               frames per second and resolution on the screen. Without the line: off.
An update never changes your settings.txt. If something from an earlier version is still on, such as the numbers on the screen, look for its
line there. settings_new.txt, when it is there, holds the present defaults.

SPEED
The normal clock speeds are enough to play. Scenes with many particles can drop far below 30 frames per second, for example to about 17 in
handheld mode with Globox at the start of Clearleaf Forest. Higher clocks help a lot, but they are never needed and are your own choice.

IF SOMETHING GOES WRONG
If the console stops answering for a minute, hold the power button for about fifteen seconds and start it again.
If the program cannot start, it shows a page with the reason. If the native renderer fails to start, the next start uses the compatible one.
After two failed starts in a row the next one uses basic graphics by itself (settings_basic.txt) and keeps them until settings.txt changes or
a day has passed.
For a report take switch/r3hd/R3HD_REPORT.txt, and R3HD_REPORT_previous.txt if the program was started again since. They have no serial number
and no account.

SAVES
They are in switch/r3hd/user. At each start they are copied to switch/r3hd/save_history when they changed; the ten newest copies stay.
To go back to one, copy its folder "user" over switch/r3hd/user.

To remove it: delete the folder switch/r3hd.
"""
TEXT = """# Rayman 3 HD Recompiled — Experimental Nintendo Switch Preview. One NAME=value or --option=value a line.
# The game's own files belong into the folder content next to the program (default.xex and the rest).
#
# R3HD_BUTTONS             place: the lower button (B) does what the Xbox pad's lower button does, and the pictures say so
#                          letter: A does what the Xbox pad's A does, and the pictures are the game's own
# R3HD_VIBRATION           0 none; 1 to 100 a weak one (default 10), experimental. It is never strong and stops by itself.
# R3HD_SWITCH_FPS          30 (default, GPU-aware 33.3 ms frame pacing) or 60 (uncapped 60 Hz).
# R3HD_SCALE_TARGET_FPS    30 (default) or 60.
# R3HD_SCALE_CONSERVATIVE  on (default, avoids disruptive mid-gameplay resizes) or off.
# Fixed resolution:        set R3HD_SCALE_WHEN_SLOW=off and R3HD_SCALE_START=native for fixed 720p (best docked),
#                          or R3HD_SCALE_WHEN_SLOW=off and R3HD_SCALE_START=lowest for fixed 360p (zero resize stalls).
# R3HD_UPSCALE             smooth (default, fastest hardware bilinear), sharp (FSR 1), or very_sharp (FSR 1 strong).
# R3HD_GAMEPLAY_SUBTITLES  all: subtitles for everything that is said; original: only for the few lines the Xbox 360 game shows.
#                          The option Subtitles in the game's menu has to be on for both.
# R3HD_EDGE_SMOOTHING      none: fastest, coarser edges; corrected: as in HD+ on a computer, slower
{}
"""


def native_settings() -> str:
    return NATIVE_TEXT.format("\n".join(f"{name}={value}" for name, value in sorted({**profile_env("hdplus"), **NATIVE}.items())))


def pack(program: Path, out: Path) -> list[str]:
    data = program.read_bytes()
    if data[0x10:0x14] != b"NRO0" or int.from_bytes(data[0x18:0x1C], "little") > len(data):
        sys.exit(f"{program} is no complete homebrew program")
    # D-530: firmware 21 writes into a part of the thread area that programs of libnx before 4.10.0 use. libnx marks newer programs.
    mark = data.find(b"LNY2", 0, 0x1000)
    if mark < 0 or int.from_bytes(data[mark + 4:mark + 8], "little") < 1:
        sys.exit(f"{program} was linked with a libnx older than 4.10.0")
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty")
    (out / "content").mkdir(parents=True)
    shutil.copyfile(program, out / "r3hd.nro")
    lines = "\n".join(f"{name}={value}" for name, value in sorted({**profile_env("hdplus"), **LIGHTER, **CONSOLE}.items()))
    rows = [line.split("\t") for line in MANIFEST.read_text(encoding="utf-8").splitlines() if line]
    (out / "files.txt").write_bytes("".join(f"{size} {name}\n" for name, size, _ in rows).encode())
    (out / "button_pictures.bin").write_bytes(button_pictures.make(GAME))
    (out / "READ ME FIRST.txt").write_bytes(README.replace("\n", "\r\n").encode())
    for name in ("settings.txt", "settings_xenos.txt"):
        (out / name).write_bytes(TEXT.format(lines).encode())
    if b"R3PLUME renderer=plume" in data:   # only a program that has the native renderer
        (out / "settings_native.txt").write_bytes(native_settings().encode())
    for name, text in notices.collect("switch").items():
        (out / "legal" / name).parent.mkdir(parents=True, exist_ok=True)
        (out / "legal" / name).write_bytes(text)
    low = basic()
    (out / "settings_basic.txt").write_bytes(("# Used after two failed starts in a row. settings.txt stays as it is.\n"
                                              + "".join(f"{n}={v}\n" for n, v in {**low["env"], **OLD_WAYS}.items()) + "".join(a + "\n" for a in low["args"])).encode())
    return sorted(p.name for p in out.iterdir())


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(*pack(Path(sys.argv[1]), Path(sys.argv[2])))
