#!/usr/bin/env python3
"""The licence texts that go into the packages of the ports (Android, macOS, Switch).      notices.py PORT [OUT]    list or write them (D-541)

    collect("android" | "macos" | "switch") -> {"THIRD_PARTY_NOTICES.txt": bytes, "licenses/NAME": bytes}

The shared part is the Linux package's own reviewed notice (tools/linux/THIRD_PARTY_NOTICES.txt) and its licence texts; what a port has more, and
how its two LGPL libraries can be exchanged, is written here. The texts in tools/portability/licenses are unchanged copies of the projects' own."""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/linux")]
SDK = ROOT / "external/rexglue-sdk"
NAMES = {"android": "Android", "macos": "macOS", "switch": "Nintendo Switch homebrew"}
DROP = {"android": {"PlayStation button pictures", "Application icons", "Host dependencies"}, "macos": {"PlayStation button pictures", "Application icons", "Host dependencies"},
        "switch": {"PlayStation button pictures", "Application icons", "Host dependencies"}}
LGPL = """FFmpeg libavcodec/libavutil, github.com/wmarti/FFmpeg commit 0604b464c7cb4ebc94940cf1f324a3b26b87717c, LGPL-2.1-or-later.
  licenses/FFmpeg-COPYING.LGPLv2.1.txt and licenses/FFmpeg-LICENSE.md
  CONFIG_GPL=0, CONFIG_NONFREE=0, CONFIG_VERSION3=0; the Xenia project's XMA decoder.
libmspack lzxd.c, github.com/kyz/libmspack commit 305907723a4e7ab2018e58040059ffb5e77db837, LGPL-2.1.
  licenses/libmspack-COPYING.LIB.txt
Both are used without changes to their code. The complete source is offered at the same place as this program.
"""
OWN_LIBRARY = """Each of the two is a library file of its own; no other file of the program contains its code. You may exchange it for a compatible
build of a changed source: """
# G6-P338: compiled into the programs for Android and the Switch. The game's own shaders are in none of them.
NATIVE = """
Native renderer
---------------
By Kerekkilb9, github.com/Kerekkilb9/rayman3-hd-recompiled, as a part of this project: MIT.   licenses/Rayman3HDRecompiled-LICENSE.txt
Plume, github.com/renderbag/plume commit 7b112a685a30fab8534a4d249995514cd9143dab, with changes of this project: MIT.   licenses/Plume-LICENSE.txt
volk, by Arseny Kapoulkine: MIT.                                               licenses/volk-LICENSE.txt
SMAA, by Jorge Jimenez and others: MIT.                                        licenses/SMAA-LICENSE.txt
XeGTAO, by Intel Corporation: MIT.                                             licenses/XeGTAO-LICENSE.txt
"""
NATIVE_TEXTS = ["Plume-LICENSE.txt", "volk-LICENSE.txt", "SMAA-LICENSE.txt", "XeGTAO-LICENSE.txt"]
MORE = {
    "android": ("Replaceable LGPL libraries", LGPL + OWN_LIBRARY + """put your lib/arm64-v8a/libffmpeg.so or libmspack.so into the package, align it (zipalign
-P 16 4) and sign it with a key of your own (apksigner). The app checks no signature of its own.

Parts of this Android package only
----------------------------------
libc++_shared.so of Google's NDK (LLVM): Apache-2.0 with the LLVM exception.   licenses/LLVM-libcxx-LICENSE.txt
Graphics driver, sound and system libraries are those of the device.
DirectX Shader Compiler (libdxc.so, libdxcompiler.so), github.com/microsoft/DirectXShaderCompiler tag v1.8.2407, commit
416fab6b5c4ba956a320d9131102304da995edfc, unchanged: University of Illinois/NCSA. The app uses it to make the graphics file from your own game.
                                                                               licenses/DirectXShaderCompiler-LICENSE.txt
  LLVM and Clang 3.7 with their parts by others in it                          licenses/DXC-ThirdPartyNotices.txt
  SPIRV-Tools with its optimizer, for this compiler only: Apache-2.0           licenses/SPIRV-Tools-LICENSE.txt
  SPIRV-Headers                                                                licenses/SPIRV-Headers-LICENSE.txt
""" + NATIVE),
    "macos": ("Replaceable LGPL libraries", LGPL + OWN_LIBRARY + """Contents/lib/libffmpeg.dylib and libmspack.dylib. Sign the changed app for yourself afterwards
(codesign --force --deep --sign - Rayman3HD-test.app).

Parts of this macOS package only
--------------------------------
MoltenVK (Khronos, The Brenwill Workshop): Apache-2.0.                         licenses/MoltenVK-LICENSE.txt
SDL 3 as its project publishes it: zlib.                                       licenses/SDL3-LICENSE.txt
libc++ and compiler support (LLVM): Apache-2.0 with the LLVM exception.        licenses/LLVM-libcxx-LICENSE.txt
No file of Apple's SDK is included.
"""),
    "switch": ("LGPL libraries and how to exchange them", LGPL + """The console loads no libraries, so both are joined into r3hd.nro. The relink kit that is offered with this program holds everything else
of the program as object files, the settings of FFmpeg for this console and one script: it joins them with your changed FFmpeg or
libmspack into a new r3hd.nro (LGPL-2.1, section 6a).

Parts of this Switch package only
---------------------------------
The console layer of the runtime (start, memory, threads, window, controllers, sound) by StevensND, from github.com/StevensND/nfsmw-nx,
folder sdk, commit 66611e3dc6e53f40807561f1e855f1eda241ef4a: BSD-3-Clause, the licence of the ReXGlue SDK. No other part of that
repository (GPL-3.0) is used.                                                  licenses/rexglue-LICENSE.txt
NVK, Mesa's Vulkan driver, with the console's parts by danfromtico and contributors, github.com/danfromtico/mesa-switch commit
d4a00ea0ab3f59afb967cc5d779e4263d237bd77, with small changes of this project (tools/portability/switch/nvk):
MIT, copyright of the authors named in its files.                              licenses/Mesa-MIT.txt
  in it: BLAKE3 (CC0-1.0)                                                      licenses/BLAKE3-CC0.txt
         C11 threads, by Yonggang Luo (BSL-1.0)                                licenses/Boost-BSL-1.0.txt
         SoftFloat by John R. Hauser (BSD-3-Clause)                            licenses/SoftFloat-LICENSE.txt
         the Rust standard library (MIT OR Apache-2.0)                         licenses/Rust-LICENSE-MIT.txt
libnx: ISC.                                                                    licenses/libnx-LICENSE.txt
newlib: BSD-style, several authors.                                            licenses/newlib-COPYING.txt
libgcc and libstdc++ (GCC 15.2): GPL-3.0 with the GCC Runtime Library Exception, which permits this program under its own terms.
                                                                               licenses/GCC-RUNTIME-EXCEPTION.txt, licenses/GPL-3.0.txt
expat: MIT.                                                                    licenses/expat-COPYING.txt
zlib: zlib.                                                                    licenses/zlib-LICENSE.txt
Zstandard: BSD-3-Clause.                                                       licenses/zstd-LICENSE.txt
Made with the free tools of devkitPro. Nothing of Nintendo is included: no SDK, no firmware, no keys.
""" + NATIVE),
}
OWN_TEXTS = {"android": ["LLVM-libcxx-LICENSE.txt", "DXC-ThirdPartyNotices.txt", *NATIVE_TEXTS], "macos": ["LLVM-libcxx-LICENSE.txt"],
             "switch": ["Mesa-MIT.txt", "BLAKE3-CC0.txt", "Boost-BSL-1.0.txt", "Rust-LICENSE-MIT.txt", "libnx-LICENSE.txt", "newlib-COPYING.txt",
                        "GCC-RUNTIME-EXCEPTION.txt", "GPL-3.0.txt", "expat-COPYING.txt", "zlib-LICENSE.txt", "zstd-LICENSE.txt", "SoftFloat-LICENSE.txt", *NATIVE_TEXTS]}


def text(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def sections(s: str) -> list:
    """[(title, body)] of a notice whose titles are underlined"""
    marks = [m for m in re.finditer(r"(?m)^(\S.*)\n(?:-{8,}|={8,})\n", s)]
    return [(m[1], s[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(s))]) for i, m in enumerate(marks)]


def notice(port: str) -> str:
    linux = sections(text(ROOT / "tools/linux/THIRD_PARTY_NOTICES.txt").decode())
    out = []
    for i, (title, body) in enumerate(linux):
        if i == 0:
            title = f"Rayman 3 HD Recompiled - third-party notices of the {NAMES[port]} package"
            body = re.sub(r"; librexruntime\.so contains", "; its runtime contains", body)
            body = re.sub(r"compiled into bin/librexruntime\.so, bin/librexgpu-xenos\.so and the\napplication interface in bin/r3hd", "compiled into the program", body)
            if port == "switch":
                body = re.sub(r"(?m)^  SDL 3 .*\n", "", body)
        if title == "Replaceable LGPL libraries":
            rest = body[body.index("Other source-header terms"):]
            title, own = MORE[port]
            body = own + "\n" + rest
        if title in DROP[port]:
            continue
        out.append(f"{title}\n{('=' if i == 0 else '-') * len(title)}\n{body.strip()}\n")
    return "\n".join(out)


def collect(port: str, extra: dict = None) -> dict:
    import r3hd_linux_package as L
    rows = json.loads((ROOT / "config/release/payload.json").read_bytes())
    files = {d.split("/", 1)[1]: text(SDK / s) for d, s in rows["licenses"]["files"].items()}
    files.update({d.split("/", 1)[1]: text(ROOT / s) for d, s in rows["app_files"].items() if d.startswith("app/licenses/") and d not in L.WINDOWS_ONLY})
    files.update({d.split("/", 1)[1]: b for d, b in L.vulkan_licenses().items()})
    files["licenses/Rayman3HDRecompiled-LICENSE.txt"] = text(ROOT / "LICENSE")
    files.update({f"licenses/{n}": text(HERE / "licenses" / n) for n in OWN_TEXTS[port]})
    files.update(extra or {})
    s = notice(port)
    named = set(re.findall(r"licenses/[\w.+-]+\w", s))
    files = {n: b for n, b in files.items() if n in named}   # a text for a part that this port does not have stays away
    if named - set(files):
        raise ValueError("no text for " + ", ".join(sorted(named - set(files))))
    files["THIRD_PARTY_NOTICES.txt"] = s.encode()
    return dict(sorted(files.items()))


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or sys.argv[1] not in NAMES:
        sys.exit(__doc__)
    result = collect(sys.argv[1], {"licenses/MoltenVK-LICENSE.txt": b"-"} if sys.argv[1] == "macos" else None)
    for name, data in result.items():
        if len(sys.argv) == 3:
            p = Path(sys.argv[2]) / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        print(len(data), name)
