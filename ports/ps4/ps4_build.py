#!/usr/bin/env python3
"""Builds the PS4 port on Linux, WSL 2 or macOS. See README.md for what has to be there first.

    ps4_build.py check            every prerequisite, and exactly what is missing; changes nothing
    ps4_build.py sources          fetch the open sources at the commits of pins.json and patch them
    ps4_build.py shaders          the renderer's own shaders (needs DXC)
    ps4_build.py build            eboot.bin
    ps4_build.py data             the user's own files for the console: game folder with PlayStation prompts, the shader pack, icons
    ps4_build.py pack             a package for the user's own console, from the results of build and data
    ps4_build.py headers --sdk D  only puts this repository's headers into the engine folder D (CMakeLists.txt calls it)

Everything is made below private/work/ps4 (--work). It contains the user's own game data and code made from it, so it is never
committed or passed on. The script fetches no tool, no file of Sony and no key.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PINS = json.loads((HERE / "pins.json").read_text(encoding="utf-8"))
RENDERER = ROOT / "tools/native_renderer"
# The ID and the label of the contributor's packages: the console finds the player's saves by them, so they stay.
TITLE_ID, TITLE, LABEL = "RAYM00003", "Rayman 3 HD Recompiled", "RAYMAN3HD0000000"
MODULES = ("libc.prx", "libSceFios2.prx")
# The Xbox files that the port reads; the rest of the folder is copied as it is.
GAME = ("Default.xex", "GAMEDATAbin/fix.lvl", "GAMEDATAbin/fix.btf")


def fail(text):
    raise SystemExit(f"PS4_BUILD FAIL {text}")


def run(*command, cwd=None, env=None):
    print(">", *command, flush=True)
    if subprocess.run([str(c) for c in command], cwd=cwd, env=env).returncode:
        fail(" ".join(map(str, command)))


def git(folder, *args, data=None):
    r = subprocess.run(["git", "-C", str(folder), *map(str, args)], capture_output=True, input=data)
    if r.returncode:
        fail(f"git {' '.join(map(str, args))}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode(errors="replace").strip()


class Setup:
    def __init__(self, a):
        self.work = a.work.resolve()
        self.sdk, self.kit, self.external = self.work / "rexglue-sdk", self.work / "ps4-kit", self.work / "external"
        if a.sdk:
            self.sdk = a.sdk.resolve()
        self.shaders, self.build, self.data, self.out = (self.work / n for n in ("shaders", "build", "data", "out"))
        self.code, self.game = a.code.resolve(), a.game.resolve()
        self.dxc = a.dxc or shutil.which("dxc")
        self.modules, self.icon, self.version = a.modules, a.icon, a.version
        self.jobs = a.jobs
        home = Path.home()
        self.oo = Path(os.environ.get("OPENORBIS", "/opt/OpenOrbis-PS4-Toolchain" if sys.platform == "darwin" else "/opt/pacbrew/ps4/openorbis"))
        self.psb = Path(os.environ.get("PSB", home / "ps4kit-build"))
        self.sysroot = Path(os.environ.get("PS4_SYSROOT", self.psb / "sysroot"))
        self.mesa = Path(os.environ.get("PS4_MESA_BUILD", self.psb / "build/mesa"))
        self.clang = os.environ.get("CLANG_VER", "21")
        self.tools = self.oo / "bin" / ("macos" if sys.platform == "darwin" else "linux")


def prerequisites(s):
    """[(step, what, present, where it comes from)]"""
    rows = []

    def add(step, what, present, source):
        rows.append((step, what, bool(present), source))

    def tool(step, *names, source):
        add(step, names[0], any(shutil.which(n) for n in names), source)
    add("build", "Linux, WSL 2 or macOS", os.name == "posix", "ps4-kit has no Windows build")
    tool("sources", "git", source="your system")
    v = s.clang
    for name in ("clang", "clang++", "ld.lld", "llvm-ar", "llvm-ranlib", "llvm-strip"):
        tool("build", f"{name}-{v}", *([name] if sys.platform == "darwin" else []), source=f"LLVM {v} (apt.llvm.org); CLANG_VER names another version")
    for name in ("cmake", "ninja", "glslangValidator"):
        tool("build", name, source="your system")
    add("build", f"{s.oo}/link.x", (s.oo / "link.x").is_file(), "OpenOrbis PS4 Toolchain (GPL-3.0) from PacBrew; OPENORBIS names another folder")
    add("build", f"{s.oo}/cmake/ps4.cmake", (s.oo / "cmake/ps4.cmake").is_file() or (s.kit / "toolchain/openorbis-ps4.cmake").is_file(),
        "PacBrew's OpenOrbis package; the plain OpenOrbis release does not have it (or a toolchain/openorbis-ps4.cmake of your own in ps4-kit, which its public repository lacks)")
    add("build", f"{s.oo}/lib/libkernel_sys.so", (s.oo / "lib/libkernel_sys.so").is_file(), "OpenOrbis PS4 Toolchain")
    add("build", f"{s.sysroot}/lib/libc++.a", (s.sysroot / "lib/libc++.a").is_file(), "ps4-kit: toolchain/prepare-sysroot.sh, then toolchain/build-libcxx.sh")
    add("build", f"{s.sysroot}/lib/libz.a", (s.sysroot / "lib/libz.a").is_file(), "zlib built with ps4-kit's toolchain file into $PSB/sysroot/lib; the public ps4-kit has no script for it")
    add("build", f"{s.mesa}/src/amd/vulkan/libvulkan_radeon.a", (s.mesa / "src/amd/vulkan/libvulkan_radeon.a").is_file(), "ps4-kit: gpu/build-mesa.sh (Mesa 26.0.8, RADV)")
    add("build", f"{s.code}/sources.cmake", (s.code / "sources.cmake").is_file(), "a finished Windows build of this repository from your own copy of the game (BUILDING.md)")
    for name in GAME:
        add("data", f"{s.game}/{name}", (s.game / name).is_file(), "your own copy of the game")
    add("shaders", "DXC (DirectX Shader Compiler)", s.dxc and Path(s.dxc).is_file(), "github.com/microsoft/DirectXShaderCompiler; --dxc")
    try:
        import PIL
        pillow = tuple(int(x) for x in PIL.__version__.split(".")[:2]) >= (10, 1)
    except ImportError:
        pillow = False
    add("data", "Pillow 10.1 or newer", pillow, "pip install pillow")
    for name in ("create-fself", "create-gp4"):
        add("build" if name == "create-fself" else "pack", f"{s.tools}/{name}", (s.tools / name).is_file() or (s.oo / "bin" / name).is_file(), "OpenOrbis PS4 Toolchain")
    kit_tool = s.psb / "tools/pkgtool-fixed/PkgTool.Core"
    add("pack", "PkgTool.Core", kit_tool.is_file() or (s.tools / "PkgTool.Core").is_file(), "OpenOrbis, or ps4-kit: scripts/build-pkgtool.sh (LibOrbisPkg, needs .NET)")
    for name in MODULES:
        add("pack", f"sce_module/{name}", s.modules and (s.modules / name).is_file(), "this project does not supply or fetch it. --modules FOLDER: a real console needs it "
            "(ports/ps4/README.md). --no-modules makes the package without")
    return rows


def need(s, *steps, but=()):
    missing = [r for r in prerequisites(s) if r[0] in steps and not r[2] and not any(b in r[1] for b in but)]
    if missing:
        fail("missing:\n" + "\n".join(f"  {what}\n      from: {source}" for _, what, _, source in missing))


def check(s):
    rows = prerequisites(s)
    for step in ("sources", "build", "shaders", "data", "pack"):
        print(f"{step}:")
        for _, what, present, source in (r for r in rows if r[0] == step):
            print(f"  {'ok     ' if present else 'MISSING'} {what}" + ("" if present else f"\n            from: {source}"))
    missing = sum(not r[2] for r in rows)
    print(f"PS4_BUILD CHECK {'PASS' if not missing else f'{missing} missing'}")
    return 1 if missing else 0


def checkout(pin, folder):
    """A clean checkout at its pin with LF line ends: the patches are LF. An existing one is accepted only at its pin."""
    if not (folder / ".git").exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        run("git", "-c", "core.autocrlf=false", "clone", "--no-checkout", pin["repository"], folder)
        git(folder, "config", "core.autocrlf", "false")
        git(folder, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", pin["commit"])
    if git(folder, "rev-parse", "HEAD") != pin["commit"]:
        fail(f"{folder} is not at {pin['commit']}; move it away and run this again")


def patched(folder, patches):
    """Applies the patches to a clean tree and notes their hashes. A tree with other changes is refused, never reset."""
    note = folder / ".git/r3hd-ps4-patches"
    patches = [p.read_bytes().replace(b"\r\n", b"\n") for p in patches]  # a checkout on Windows can have changed them
    want = "".join(hashlib.sha256(p).hexdigest() + "\n" for p in patches)
    if note.is_file():
        if note.read_text() == want:
            return
        fail(f"{folder} has older patches; move it away and run this again")
    if git(folder, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all"):
        fail(f"{folder} has been changed; move it away and run this again")
    for p in patches:
        git(folder, "apply", "-", data=p)  # all of it or nothing
    note.write_text(want)


def sources(s):
    need(s, "sources")
    checkout(PINS["sdk_ps4"], s.work / "mp3-ps4")
    ps4 = s.work / "mp3-ps4" / PINS["sdk_ps4"]["patch"]
    if hashlib.sha256(ps4.read_bytes()).hexdigest() != PINS["sdk_ps4"]["sha256"]:
        fail(f"{ps4}: other content than pinned")
    checkout(PINS["sdk"], s.sdk)
    patched(s.sdk, [ps4, HERE / "patches/sdk-r3hd-ps4.patch"])
    git(s.sdk, "submodule", "update", "--init", "--depth", "1", "--recursive")
    install_headers(s.sdk)
    checkout(PINS["kit"], s.kit)
    patched(s.kit, [HERE / "patches/ps4-kit.patch"])
    pins = json.loads((ROOT / "config/build/toolchain.json").read_text(encoding="utf-8"))["native_renderer"]
    plume = s.external / "plume"
    checkout(pins["plume"], plume)
    patched(plume, [ROOT / "tools/portability/native_proto/plume_ports.patch", HERE / "patches/plume-ps4.patch"])
    git(plume, "submodule", "update", "--init", "--depth", "1", *pins["plume"]["submodules"])
    checkout(pins["smaa"], s.external / "smaa")
    print("PS4_BUILD SOURCES OK")


def install_headers(sdk):
    """Headers of this repository that the engine and the translated code include as <rex/...>."""
    copies = [(ROOT / "tools" / n, sdk / "include/rex" / n) for n in PINS["headers"]["tools"]]
    copies += [(p, sdk / "include/rex/input/ps4" / p.name) for p in sorted((HERE / "patches/ps4_headers").glob("*.h"))]
    copies += [(RENDERER / "sdk/r3_null_graphics.h", sdk / "include/rex/graphics/r3_null_graphics.h"),
               (RENDERER / "sdk/r3_vblank.h", sdk / "include/rex/r3_vblank.h")]
    for source, target in copies:
        data = source.read_bytes().replace(b"\r\n", b"\n")
        if not target.is_file() or target.read_bytes() != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return [source for source, _ in copies]


def headers(s):
    """For a build that calls CMake itself: the engine folder may be anywhere, and its headers may be missing or old."""
    if not (s.sdk / "include/rex").is_dir():
        fail(f"{s.sdk} is no engine folder (no include/rex)")
    for source in install_headers(s.sdk):
        print(source.as_posix())  # CMake configures again when one of them changes


def shaders(s):
    need(s, "shaders")
    run(sys.executable, "-B", HERE / "tools/make_shaders.py", "--dxc", s.dxc, "--external", s.external, "--out", s.shaders)


def environment(s):
    return os.environ | {"PS4_KIT": str(s.kit), "PSB": str(s.psb), "OPENORBIS": str(s.oo), "PS4_SYSROOT": str(s.sysroot), "PS4_MESA_BUILD": str(s.mesa)}


def build(s):
    need(s, "build")
    if not (s.shaders / "shaders.cmake").is_file():
        fail("run the step shaders first")
    install_headers(s.sdk)
    env = environment(s)
    run("cmake", "-S", HERE, "-B", s.build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        f"-DCMAKE_TOOLCHAIN_FILE={s.kit / 'toolchain/ps4-kit-toolchain.cmake'}", f"-DCMAKE_PROJECT_r3hd_INCLUDE={s.kit / 'ps4-kit.cmake'}",
        "-DPS4_KIT_NETFS=OFF", "-DREXGLUE_PLATFORM_PS4=ON", "-DREXGLUE_USE_VULKAN=ON", f"-DREXSDK_DIR={s.sdk}",
        f"-DR3HD_CODEGEN_DIR={s.code}", f"-DR3NR_EXT={s.external}", f"-DR3NR_SHADER_DIR={s.shaders}", env=env)
    run("cmake", "--build", s.build, "--target", "r3hd", "-j", s.jobs, env=env)
    eboot = s.build / "r3hd_eboot/eboot.bin"
    if not eboot.is_file():
        fail(f"no {eboot}")
    print(f"PS4_BUILD EBOOT {hashlib.sha256(eboot.read_bytes()).hexdigest()} {eboot}")


def icons(s, folder):
    """The project's neutral application symbol, or the user's own picture. No artwork of the game or of Sony is included."""
    sys.path.insert(0, str(ROOT / "tools"))
    import make_r3hd_icon as symbol
    from io import BytesIO
    from PIL import Image
    picture = Image.open(s.icon).convert("RGBA") if s.icon else Image.open(BytesIO(symbol.png(512, symbol.render(512))))
    for name, size in (("icon0.png", (512, 512)), ("save_data.png", (228, 128))):
        small = picture.copy()
        small.thumbnail(size, Image.Resampling.LANCZOS)
        out = Image.new("RGB", size, (24, 26, 30))
        out.paste(small, ((size[0] - small.width) // 2, (size[1] - small.height) // 2), small)
        folder.mkdir(parents=True, exist_ok=True)
        out.save(folder / name)


def data(s):
    need(s, "data", "shaders")
    stage = s.data
    game = stage / "game"
    if s.game == game or game in s.game.parents:
        fail("--game must be the user's own folder, not the result")
    for source in sorted(p for p in s.game.rglob("*") if p.is_file()):  # the user's folder is only read
        target = game / source.relative_to(s.game)
        stat = source.stat()
        if not target.is_file() or target.stat().st_size != stat.st_size or target.stat().st_mtime_ns < stat.st_mtime_ns:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    run(sys.executable, "-B", HERE / "tools/patch_ps4_prompts.py", "--game-dir", s.game, "--out-dir", game)
    pack = stage / "cache/native_renderer_shaders.bin"
    pack.parent.mkdir(parents=True, exist_ok=True)
    run(sys.executable, "-B", RENDERER / "make_shader_pack.py", "--target", "ps4", "--dxc", s.dxc, s.game, pack)
    wanted = json.loads((ROOT / "config/native_renderer/shader_pack.json").read_text(encoding="utf-8"))["ps4"]["packs"].values()
    have = {"size": pack.stat().st_size, "sha256": hashlib.sha256(pack.read_bytes()).hexdigest()}
    if have not in list(wanted):
        print("note: the shader pack differs from the known one (another DXC?); the program checks its recipe itself")
    icons(s, stage / "sce_sys")
    print(f"PS4_BUILD DATA OK {stage}")


def pack(s, no_modules):
    need(s, "pack", but=MODULES if no_modules else ())
    eboot = s.build / "r3hd_eboot/eboot.bin"
    for path in (eboot, s.data / "sce_sys/icon0.png", s.data / "cache/native_renderer_shaders.bin", s.data / "game/Default.xex"):
        if not path.is_file():
            fail(f"{path} is missing; run the steps build and data first")
    shutil.copyfile(eboot, s.data / "eboot.bin")
    if not no_modules:
        (s.data / "sce_module").mkdir(exist_ok=True)
        for name in MODULES:
            shutil.copyfile(s.modules / name, s.data / "sce_module" / name)
    s.out.mkdir(parents=True, exist_ok=True)
    run("bash", s.kit / "scripts/make-pkg.sh", s.data, TITLE_ID, TITLE, s.version, LABEL, s.out,
        env=environment(s) | {"NO_RIGHT_SPRX": "1", "NO_SAMPLE_MODULES": "1"})
    print("The package holds your own game data: it is for your own console and must not be passed on.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("check", "sources", "shaders", "build", "data", "pack", "headers"))
    ap.add_argument("--work", type=Path, default=ROOT / "private/work/ps4")
    ap.add_argument("--sdk", type=Path, help="only for the step headers: an engine folder of your own")
    ap.add_argument("--code", type=Path, default=ROOT / "private/work/rex/generated/default", help="translated code of a finished Windows build")
    ap.add_argument("--game", type=Path, default=ROOT / "private/extracted/5841123F", help="your own extracted game folder; only read")
    ap.add_argument("--dxc", type=Path)
    ap.add_argument("--icon", type=Path, help="a picture of your own for the home screen instead of the neutral symbol")
    ap.add_argument("--modules", type=Path, help="folder with " + " and ".join(MODULES) + " of your own")
    ap.add_argument("--no-modules", action="store_true", help="make the package without them")
    ap.add_argument("--version", default="02.00", help="XX.YY")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    a = ap.parse_args()
    s = Setup(a)
    if a.step == "check":
        return check(s)
    if a.step == "pack":
        return pack(s, a.no_modules)
    return globals()[a.step](s)


if __name__ == "__main__":
    sys.exit(main())
