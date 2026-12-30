#!/usr/bin/env python3
"""The graphics file of the native renderer (its shader pack), made on the player's computer from the player's own game (G6-P338).

    make(content, release, target)         from the extracted game of a release that is known; content/psm is compared first
    make_from(source, target)              from a package file, an extracted folder, or a folder to search
    state(target)                          "" (usable), missing, damaged, version or recipe

config/native_renderer/shader_pack.json pins the compiler's files and the SHA-256 of the result, so what a player gets is the file that was
tested, or an explanation. The file holds converted shaders of the game: it stays with its owner, like the game. Nothing is fetched."""
import hashlib
import json
import os
import platform
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [p for p in (str(ROOT / "tools"), str(ROOT / "tools/native_renderer")) if p not in sys.path]
import make_shader_pack as maker  # noqa: E402
import r3hd_intake as intake  # noqa: E402

CONFIG = ROOT / "config/native_renderer/shader_pack.json"
NAME = "native_renderer_shaders.bin"
MARK = "plume_failed.flag"   # beside it on a console: a start of the native renderer that failed (src/shader_pack.h)
Refused = intake.Refused
state = maker.state


def config() -> dict:
    d = json.loads(CONFIG.read_text(encoding="utf-8"))
    if d["schema"] != 1 or d["recipe"] != maker.recipe().hex():
        raise Refused("PROGRAM_DAMAGED", "the conversion is not the one of shader_pack.json")
    return d


def system() -> str:
    if os.name == "nt":
        return "windows-x86_64"   # also on ARM64, which runs such programs
    return f"{platform.system().lower()}-{platform.machine().lower().replace('amd64', 'x86_64')}"


def compiler(folder: Path = None) -> Path:
    """The pinned DXC for this computer: in the setup's own folder, or a checkout of the pinned repository (R3HD_DXC_FOLDER)."""
    rows = config()["dxc"]["systems"].get(system())
    if not rows:
        raise Refused("NO_SHADER_TOOLS", system())
    folder = Path(folder or os.environ.get("R3HD_DXC_FOLDER") or ROOT / "tools/native_renderer/dxc" / system())
    found = []
    for row in rows:
        p = next((p for p in (folder / row["name"], folder / row["from"]) if p.is_file()), None)
        if p is None or p.stat().st_size != row["size"] or intake.sha256_file(p) != row["sha256"]:
            raise Refused("PROGRAM_DAMAGED", f"{row['name']} is missing or changed in {folder}")
        found.append(p)
    if os.name != "nt" and not os.access(found[0], os.X_OK):   # some programs unpack without this right
        try:
            found[0].chmod(0o755)
        except OSError as e:
            raise Refused("NO_SHADER_TOOLS", str(e))
    return found[0]


def shader_rows(release: dict) -> dict:
    return {n: v for n, v in intake.load_manifest(release).items() if n.lower().startswith("psm/")}


def make(content: Path, release: dict, target: Path, *, dxc: Path = None, progress=None) -> bool:
    """True: written. False: the right one was there. What was there before stays until the new one is complete."""
    want = config()["packs"].get(release["id"])
    if want is None:
        raise Refused("UNSUPPORTED_VERSION", release["id"])
    if progress is not None:
        progress.begin("shaders")
    if target.is_file() and target.stat().st_size == want["size"] and intake.sha256_file(target) == want["sha256"]:
        return False
    rows = shader_rows(release)
    for name, (size, sha) in rows.items():
        p = content / name
        if not p.is_file() or p.stat().st_size != size or intake.sha256_file(p) != sha:
            raise Refused("TREE_MISMATCH", name)
    extra = {p.name for p in (content / "psm").iterdir()} - {n.split("/", 1)[1] for n in rows}
    if extra:
        raise Refused("TREE_MISMATCH", "not of the game: " + ", ".join(sorted(extra)[:5]))
    try:
        maker.make(content, target, compiler(dxc), force=True, expect=want["sha256"], step=(lambda: progress.add(1)) if progress is not None else None)
    except maker.PackError as e:
        raise Refused("SHADERS_FAILED", str(e))
    return True


def make_from(source: Path, target: Path, *, releases=None, dxc: Path = None, progress=None) -> bool:
    """From the player's game wherever it is. Only its shaders are read out of a package, into a folder that is removed again."""
    releases = releases or intake.load_releases()
    if source.name.lower() == "default.xex" and source.is_file():
        source = source.parent
    if (source / "Default.xex").is_file():
        sha = intake.sha256_file(source / "Default.xex")
        release = next((r for r in releases if r["executable"]["sha256"] == sha), None)
        if release is None:
            raise Refused("UNSUPPORTED_VERSION", str(source / "Default.xex"))
        if intake.is_within(target.parent.resolve(), source.resolve()):
            raise Refused("OUTPUT_IN_SOURCE", str(target.parent))
        return make(source, release, target, dxc=dxc, progress=progress)
    found = intake.identify(source, releases)
    release = next(r for r in releases if r["id"] == found["release"])
    package = Path(found.get("path", source))
    rows = shader_rows(release)
    with tempfile.TemporaryDirectory(prefix="r3hd_psm_") as t:
        from stfs_extract import Stfs   # the project's reviewed reader (per-block SHA-1 checks)
        if progress is not None:
            progress.begin("check")
        try:
            s = Stfs(str(package))
            try:
                for e in s.entries():
                    if e["dir"] or e["path"] not in rows:
                        continue
                    at = Path(t).joinpath(*intake.safe_parts(e["path"]))
                    at.parent.mkdir(parents=True, exist_ok=True)
                    with open(at, "wb") as f:
                        for block in s.file_blocks(e):
                            f.write(block)
                            if progress is not None:
                                progress.add(len(block))
            finally:
                s.f.close()
        except SystemExit as e:
            raise Refused("CORRUPT_PACKAGE", str(e))
        if not (Path(t) / "psm").is_dir():
            raise Refused("CORRUPT_PACKAGE", "no shaders in the package")
        return make(Path(t), release, target, dxc=dxc, progress=progress)


def package_files(checkout: Path) -> dict:
    """{path below app/: bytes} for a setup archive (pack_setup.py): the maker, the pinned compiler from CHECKOUT and the licences."""
    d = config()
    text = lambda p: p.read_bytes().replace(b"\r\n", b"\n")  # noqa: E731
    here = ROOT / "tools/native_renderer"
    files = {"tools/portability/graphics_file.py": text(Path(__file__)), "config/native_renderer/shader_pack.json": text(CONFIG)}
    for p in [here / "make_shader_pack.py", here / "port_game_shaders.py", *sorted((here / "shaders").glob("*.hlsli"))]:
        files["tools/native_renderer/" + p.relative_to(here).as_posix()] = text(p)
    for name, rows in d["dxc"]["systems"].items():
        for row in rows:
            data = (checkout / row["from"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ValueError(f"{row['from']} is not the pinned file")
            files[f"tools/native_renderer/dxc/{name}/{row['name']}"] = data
    files["licenses/DirectXShaderCompiler-LICENSE.txt"] = text(here / "third_party/dxc/LICENSE.TXT")
    files["licenses/SPIRV-Tools-LICENSE.txt"] = text(ROOT / "external/rexglue-sdk/thirdparty/spirv-tools/LICENSE")
    return files
