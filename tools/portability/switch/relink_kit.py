#!/usr/bin/env python3
"""The Switch program without FFmpeg and libmspack, as object files, so that its owner can join it with changed versions of the two
(LGPL-2.1, section 6a; the console loads no libraries).      relink_kit.py BUILD OUT.zip      (in the toolchain image, after build.sh)  (D-541)

It holds nothing that the program does not hold already: the same compiled code, private as the program itself."""
import re
import shlex
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

BIN = "/opt/devkitpro/devkitA64/bin/aarch64-none-elf-"
LGPL = re.compile(r"lib(avutil|avcodec|mspack|libavutil|libavcodec)\.a$")
README = """How to put a changed FFmpeg or libmspack into the Switch program

Needs devkitPro with devkitA64, libnx, switch-zlib, switch-libzstd and switch-libexpat (https://devkitpro.org), in Linux, WSL or MSYS2.

1. Get the sources, or take them from the source archive that is offered beside the program:
     FFmpeg     https://github.com/wmarti/FFmpeg     commit 0604b464c7cb4ebc94940cf1f324a3b26b87717c
     libmspack  https://github.com/kyz/libmspack     commit 305907723a4e7ab2018e58040059ffb5e77db837
2. Copy the files of settings/FFmpeg over the FFmpeg folder (its settings for this console) and change what you like.
3. FFMPEG=/path/FFmpeg MSPACK=/path/libmspack/libmspack/mspack sh compile.sh      makes lgpl/*.a from your sources
   (without this step the libraries that the program has are used)
4. sh relink.sh      makes r3hd.nro
"""


def commands(build: Path, target: str) -> list:
    return subprocess.run(["ninja", "-C", str(build), "-t", "commands", target], capture_output=True, text=True, check=True).stdout.splitlines()


def main(build: Path, out: Path) -> None:
    lines = commands(build, "r3hd")
    link = next(x for x in reversed(lines) if re.search(r" -o r3hd(\s|$)", x))
    words = shlex.split(link.split(" && ")[1] if link.startswith(":") else link.split(" && ")[0])
    copies, new = {}, []

    def take(path: str) -> str:
        p = (build / path).resolve()
        if str(p).startswith("/opt/devkitpro/"):
            return "$DEVKITPRO" + str(p)[len("/opt/devkitpro"):]
        if p not in copies:
            copies[p] = f"lgpl/{p.name}" if LGPL.search(p.name) else f"parts/{len(copies):04d}_{p.name}"
        return copies[p]

    for w in words[1:]:
        parts = [take(x) if x.endswith((".o", ".obj", ".a")) and (build / x).exists() else x for x in w.split(",")]
        new.append(",".join(parts))
    new = [("-Wl,-Map=r3hd.map" if "-Map=" in w else w).replace("/opt/devkitpro", "$DEVKITPRO") for w in new]
    text = " \\\n ".join('"' + w.replace('"', '\\"') + '"' for w in new)
    head = "#!/bin/sh\nset -e\n: ${DEVKITPRO:=/opt/devkitpro}\ncd \"$(dirname \"$0\")\"\n"
    nacp = [x for x in lines if "nacptool" in x]
    pack = re.search(r"nacptool\S*\s+--create\s+(.*?)\s+\S+\.nacp", nacp[-1]) if nacp else None
    relink = head + f'"$DEVKITPRO/devkitA64/bin/aarch64-none-elf-g++" \\\n {text}\n"$DEVKITPRO/devkitA64/bin/aarch64-none-elf-strip" --strip-all r3hd\n' \
        f'"$DEVKITPRO/tools/bin/nacptool" --create {pack[1]} r3hd.nacp\n"$DEVKITPRO/tools/bin/elf2nro" r3hd r3hd.nro --nacp=r3hd.nacp --icon=icon.jpg\n'
    # the compile commands of the two libraries, with their folders as variables
    made, ar = [], {}
    for x in lines:
        m = re.search(r" -o (\S+/(\w+)\.dir/\S+\.o(?:bj)?) -c (\S+)$", x)
        if not m or m[2] not in ("libavutil", "libavcodec", "mspack"):
            continue
        x = x.split(" && ")[-1]
        x = re.sub(r"-MD -MT \S+ -MF \S+ |-isystem \S+/switch_compat ", "", x).replace(m[1], f"objects/{len(made)}.o").replace("/opt/devkitpro", "$DEVKITPRO")
        for folder, to in ((r"/thirdparty/FFmpeg", "$FFMPEG"), (r"/thirdparty/libmspack/cabextract/mspack", "$MSPACK"), (r"/ffmpeg-overlay", "settings/ffmpeg-overlay")):
            x = re.sub(r"(-I|(?<= ))/\S*?" + folder, lambda k: k[1] + to, x)
        ar.setdefault(m[2], []).append(f"objects/{len(made)}.o")
        made.append(x)
    if len(made) < 150 or set(ar) != {"libavutil", "libavcodec", "mspack"} or any(str(build.parent) in x for x in made + [relink]):
        raise SystemExit(f"the build's commands look different: {len(made)} files, {sorted(ar)}")
    icon = build / "r3hd_icon.jpg"
    names = {re.sub(r"^(lib)+", "", p.name[:-2]): t for p, t in copies.items() if t.startswith("lgpl/")}
    compile_ = head + "mkdir -p objects\n: ${FFMPEG:?folder of FFmpeg} ${MSPACK:?folder of libmspack/libmspack/mspack}\n" + "\n".join(made) + "\n"
    for lib, objects in ar.items():
        to = names[re.sub(r"^(lib)+", "", lib)]
        compile_ += f'rm -f {to}\n"$DEVKITPRO/devkitA64/bin/aarch64-none-elf-ar" rcs {to} ' + " ".join(objects) + "\n"
    with tempfile.TemporaryDirectory() as t, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p, name in copies.items():
            q = Path(t) / "x"
            # archives of Meson have folders in their members' names, which strip cannot write; they go in as they are
            ok = subprocess.run([BIN + "strip", "-g", "-o", str(q), str(p)], capture_output=True).returncode == 0
            z.write(q if ok else p, name)
        root = next(p for p in (build / "../sdk/thirdparty/FFmpeg", build / "../../sdk/thirdparty/FFmpeg") if p.is_dir())
        for n in ("config.h", "config_switch_aarch64.h"):
            z.write(root / n, "settings/FFmpeg/" + n)
        for p in (build).rglob("ffmpeg-overlay/**/*.c"):
            z.write(p, "settings/ffmpeg-overlay/" + str(p).split("/ffmpeg-overlay/", 1)[1])
        for n, s in (("icon.jpg", icon.read_bytes()), ("relink.sh", relink), ("compile.sh", compile_), ("README.txt", README)):
            z.writestr(n, s)
    print(len(copies), "parts,", len(made), "source files of the two libraries,", out.stat().st_size >> 20, "MB")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
