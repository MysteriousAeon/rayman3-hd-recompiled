#!/usr/bin/env python3
"""G6-P363: the PS4 port (ports/ps4, by SoftwareRat) and its changes to the common renderer.

    g6p363_ps4_integration_regression.py [--no-validation]

  recipes     the same shader recipe in C++, Java, Python and JSON, for the common pack and for the PS4's
  isolation   what is meant for the PS4 only does not reach another system
  fetch       the PS4's vertex reader gives the same values as the common one, for every format
  host test   saves, album photos, settings file (g6p363_ps4_host_test.cpp)
  tree        the changes to the translated code, with their refusals
  packaging   no key, no file of Sony or of the game, patches with LF line ends, the build script
  validation  the descriptor sets of the last pass under the Vulkan validation layer (Docker images r3hd-vvl; skipped by name without them)

No window, no game start, no console. What needs local data is named as skipped without it."""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT, NATIVE = ROOT / "ports/ps4", ROOT / "tools/native_renderer"
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "tools"), str(NATIVE)]
import make_shader_pack as maker  # noqa: E402
from r3hd_profile_env import profile_env  # noqa: E402

count, failed, skipped = 0, [], []


def check(ok, name, detail=""):
    global count
    count += 1
    if not ok:
        failed.append(name)
        print("FAIL", name, str(detail)[:900])


def text(p):
    return (ROOT / p).read_text(encoding="utf-8")


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def refuses(call, *args):
    try:
        call(*args)
    except SystemExit as e:
        return bool(e.code)
    return False


# --------------------------------------------------------------------------------------------------------------- recipes
conf = json.loads(text("config/native_renderer/shader_pack.json"))
common, ps4 = maker.recipe().hex(), maker.recipe("ps4").hex()
header = text("tools/native_renderer/src/shader_pack.h")
guarded = re.search(r'#if !defined\(__PS4__\)\nconstexpr char kPackRecipe\[\] = "(\w+)";.*?\n#else.*?\nconstexpr char kPackRecipe\[\] = "(\w+)";', header, re.S)
check(guarded and guarded.groups() == (common, ps4), "recipes: C++", guarded and guarded.groups())
check(conf["recipe"] == common and conf["ps4"]["recipe"] == ps4 and common != ps4, "recipes: JSON")
java = re.search(r'RECIPE = "(\w+)"', text("tools/portability/android/app/java/r3hd/port/ShaderPack.java")).group(1)
check(java == common, "recipes: Android Java", java)
check(re.search(r"kVersion = (\d+)", header).group(1) == str(maker.VERSION), "recipes: version")

# ------------------------------------------------------------------------------------------------------------- isolation
hooks, renderer = text("tools/native_renderer/src/guest_hooks.cpp"), text("tools/native_renderer/src/renderer.cpp")


def outside_ps4(code):
    """The code that a system other than the PS4 compiles; only conditions that name __PS4__ are decided."""
    out, stack = [], []
    for line in code.split("\n"):
        s = line.strip()
        if re.match(r"#\s*if", s):
            known = {"#if defined(__PS4__)": False, "#ifdef __PS4__": False, "#if !defined(__PS4__)": True}.get(s.split("//")[0].strip())
            stack.append([known, known is not False])
        elif s.startswith("#elif") and stack:
            known = {"#elif defined(__PS4__)": False}.get(s.split("//")[0].strip())
            stack[-1][1] = known is not False if stack[-1][0] is not True else False
        elif s.startswith("#else") and stack:
            stack[-1][1] = stack[-1][0] is not True
        elif s.startswith("#endif") and stack:
            stack.pop()
        elif all(live for _, live in stack):
            out.append(line)
    return "\n".join(out)


for name, code in (("guest_hooks.cpp", hooks), ("renderer.cpp", renderer), ("app_bridge.cpp", text("tools/native_renderer/src/app_bridge.cpp")),
                   ("platform_linux.cpp", text("tools/native_renderer/src/platform_linux.cpp")), ("guest_access.h", text("tools/native_renderer/src/guest_access.h"))):
    seen = re.sub(r"//.*", "", outside_ps4(code))
    check(not re.search(r"ps4|album|/app0|/data/R3HD", seen, re.I), f"isolation: {name}", re.findall(r".*(?:ps4|[Aa]lbum|/app0).*", seen)[:3])
check("R3_PRESENT_TABLE_IN_SET" in renderer and "R3_PRESENT_TABLE_IN_SET" in text("tools/native_renderer/shaders/r3_present.hlsl"), "isolation: the gamma table's own set")
check("/ps4" not in text("tools/native_renderer/native_renderer.cmake") and "TABLE_IN_SET" not in text("tools/native_renderer/native_renderer.cmake"), "isolation: Windows and Linux shaders")
check("switch (fmt)" in text("tools/native_renderer/shaders/r3_fetch.hlsli"), "isolation: the common vertex reader is the former one")
check("switch" not in re.sub(r"//.*", "", text("tools/native_renderer/ps4/shaders/r3_fetch.hlsli")), "isolation: the PS4's has no switch")

commit = text("tools/m20_save_commit.h").split("#else  // POSIX")
check(len(commit) == 2 and "(*before_commit)" not in commit[0] and "state().before_commit" not in commit[0], "isolation: the staged commit of Windows is the former one")
check("bool (*before_commit)(const Stage&) = nullptr;" in commit[1] and commit[1].count("state().before_commit") == 1, "isolation: no step before the commit unless a port sets one")
named = subprocess.run(["git", "grep", "-l", "-E", "state[(][)][.]before_commit = ", "--", "*.h", "*.cpp", "*.py", "*.patch", "*.cmake"], cwd=ROOT, capture_output=True, text=True).stdout.split()
check(set(named) <= {"ports/ps4/patches/ps4_headers/r3hd_ps4_savedata.h", "tools/g6p363_ps4_host_test.cpp"}
      and "ports/ps4/patches/ps4_headers/r3hd_ps4_savedata.h" in named, "isolation: only the PS4 sets it", named)

# --------------------------------------------------------------------------------------------------------------- saves
engine, saves = text("ports/ps4/patches/sdk-r3hd-ps4.patch"), text("ports/ps4/patches/ps4_headers/r3hd_ps4_savedata.h")
check("m20_save_commit.h" in json.loads(text("ports/ps4/pins.json"))["headers"]["tools"], "saves: the header of the staged commit is installed in every engine folder")
check(all(s in engine for s in ("+          result = content_manager->CreateContentStaged(root_name, xuid, content_data);", "+    if (m20save::Commit(stage) != m20save::Result::kOk) {", "+    m20save::NoteWriteFailure(m20_path);")),
      "saves: the recipe's engine stages a save, too")
prepare, step = saves[saves.index("Prepare() {"):saves.index("LogPrepared")], saves[saves.index("inline bool BeforeCommit"):saves.index("// Before the runtime starts.")]
check(0 < prepare.find("before_commit = &BeforeCommit") < prepare.find("s.store.Load"), "saves: the step is set before the engine starts")
check(0 < step.find("MarkDirty") < step.find("FillStaged"), "saves: noted before the files change")

# ----------------------------------------------------------------------------------------------------- fetch and host test
SHIM = r"""
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
using uint = uint32_t;
struct uint2 { uint x, y; }; struct uint3 { uint x, y, z; }; struct uint4_ { uint x, y, z, w; };
struct float2 { float x, y; float2(float a, float b) : x(a), y(b) {} };
struct float3 { float x, y, z; };
struct float4 { float x = 0, y = 0, z = 0, w = 0; float4() {} float4(float a, float b, float c, float d) : x(a), y(b), z(c), w(d) {}
  float4(float2 a, float c, float d) : x(a.x), y(a.y), z(c), w(d) {} };
static float2 operator/(float2 a, double b) { return {a.x / float(b), a.y / float(b)}; }
static float4 operator/(float4 a, double b) { float f = float(b); return {a.x / f, a.y / f, a.z / f, a.w / f}; }
static float2 max(float2 a, double b) { float f = float(b); return {std::fmax(a.x, f), std::fmax(a.y, f)}; }
static float4 max(float4 a, double b) { float f = float(b); return {std::fmax(a.x, f), std::fmax(a.y, f), std::fmax(a.z, f), std::fmax(a.w, f)}; }
static float asfloat(uint v) { float f; std::memcpy(&f, &v, 4); return f; }
static float2 asfloat(uint2 v) { return {asfloat(v.x), asfloat(v.y)}; }
static float3 asfloat(uint3 v) { return {asfloat(v.x), asfloat(v.y), asfloat(v.z)}; }
static float4 asfloat(uint4_ v) { return {asfloat(v.x), asfloat(v.y), asfloat(v.z), asfloat(v.w)}; }
static float f16tof32(uint v) { v &= 0xFFFF; float s = v & 0x8000 ? -1.f : 1.f; int e = v >> 10 & 31, m = v & 1023;
  return e == 31 ? (m ? NAN : s * INFINITY) : e ? s * std::ldexp(float(1024 + m), e - 25) : s * std::ldexp(float(m), -24); }
static std::vector<uint> memory;
static struct { uint Load(uint a) const { return memory[a / 4]; } uint2 Load2(uint a) const { return {Load(a), Load(a + 4)}; }
  uint3 Load3(uint a) const { return {Load(a), Load(a + 4), Load(a + 8)}; }
  uint4_ Load4(uint a) const { return {Load(a), Load(a + 4), Load(a + 8), Load(a + 12)}; } } r3Verts;
static uint r3Slots[4][4], r3Base[4][4], r3Stride[4][4];
namespace common { %s }
namespace ps4 { %s }
int main() {
  std::mt19937 random(363);
  memory.resize(4096);
  long wrong = 0, n = 0;
  for (int round = 0; round < 400; ++round) {
    for (uint& v : memory) v = random();
    if (round %% 4 == 1) for (uint& v : memory) v = (v & 1 ? 0x80008000u : 0x7FFF8001u) ^ (v >> 31);   // the ends of the 16-bit range
    for (uint format = 0; format < 256; format += format < 20 ? 1 : 59)
      for (uint i = 0; i < 16; ++i) {
        const uint stream = random() & 15, vertex = random() & 63;
        r3Slots[i >> 2][i & 3] = format || (i & 1) ? format << 20 | stream << 16 | (random() & 15) * 4 : 0;
        r3Base[stream >> 2][stream & 3] = (random() & 255) * 4;
        r3Stride[stream >> 2][stream & 3] = (random() & 31) * 4;
        const float4 other(1.5f, -2.f, 3.f, 0.25f), a = common::R3Fetch(vertex, i, other), b = ps4::R3Fetch(vertex, i, other);
        ++n;
        for (auto p : {&float4::x, &float4::y, &float4::z, &float4::w}) {
          const float x = a.*p, y = b.*p;
          wrong += std::memcmp(&x, &y, 4) != 0 && !(std::isnan(x) && std::isnan(y));
        }
      }
  }
  std::printf("%%ld values compared, %%ld different\n", n * 4, wrong);
  return wrong || n < 100000;
}
"""


def as_cpp(path):
    code = "\n".join(line for line in text(path).split("\n") if not line.startswith(("#pragma", "ByteAddressBuffer")))
    code = re.sub(r"\br\.xy = (.*?);", r"{ const float2 t = \1; r.x = t.x; r.y = t.y; }", code)
    return re.sub(r"\br\.xyz = (.*?);", r"{ const float3 t = \1; r.x = t.x; r.y = t.y; r.z = t.z; }", code)


cxx = os.environ.get("CXX") or shutil.which("clang++") or shutil.which("clang++", path=r"C:\Program Files\LLVM\bin")
if cxx:
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        fetch = t / "fetch.cpp"
        fetch.write_text(SHIM % (as_cpp("tools/native_renderer/shaders/r3_fetch.hlsli"), as_cpp("tools/native_renderer/ps4/shaders/r3_fetch.hlsli")), encoding="utf-8")
        jobs = []
        for name, source, args in (("fetch", fetch, []), ("host test", ROOT / "tools/g6p363_ps4_host_test.cpp", [str(t / "folder")])):
            exe = t / (source.stem + ".exe")
            jobs.append((name, exe, args, subprocess.Popen([cxx, "-std=c++20", "-O1", "-w", "-ffp-contract=off", "-D_CRT_SECURE_NO_WARNINGS", str(source), "-o", str(exe)],
                                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)))
        (t / "folder").mkdir()
        for name, exe, args, job in jobs:
            log = job.communicate()[0]
            check(job.returncode == 0, f"{name}: built", log)
            if job.returncode == 0:
                r = subprocess.run([str(exe), *args], capture_output=True, text=True)
                check(r.returncode == 0, f"{name}: passes", r.stdout + r.stderr)
                print(" ", name + ":", r.stdout.strip().split("\n")[-1])
    if os.name == "nt":
        skipped.append("host test: staged saves (they need Linux; run this script there)")
else:
    skipped.append("fetch and host test: no clang++")

# ----------------------------------------------------------------------------------------------------------------- tree
tree = module(PORT / "prepare_ps4_tree.py")


def place(function, label, register, prefix="\t"):
    load = f"ctx.r11.u64 = REX_LOAD_U32(ctx.{register}.u32 + 24832);"
    return f"DEFINE_REX_FUNC({function}) {{\n{label}:\n\t// lis\n\tctx.{register}.s64 = -2105081856;\n{prefix}// lwz\n\t{load}\n}}\n"


good = {"r3hd_pch.h": tree.OFFSET[0] + "\n", "a.cpp": "x = std::fma(a, b, c);\n" + "".join(place(f, label, reg) for f, label, reg, _ in tree.HOOKS)}
made, fma = tree.prepare(good)
check(fma == 1 and "std::fma" not in made["a.cpp"] and "#define REX_FMA(a, b, c) ((a) * (b) + (c))" in made["r3hd_pch.h"], "tree: products")
check(tree.OFFSET[1] in made["r3hd_pch.h"], "tree: address offset")
check(all(made["a.cpp"].count(call) == n for call, n in {"R3hdPs4TitleItem(ctx.r11.u32);": 1, "ctx.r11.u64 = R3hdPs4PauseItem(ctx.r11.u32);": 2}.items()), "tree: menu hooks")
check(good["a.cpp"].count("std::fma") == 1, "tree: the common code is not changed")
check(refuses(tree.prepare, good | {"r3hd_pch.h": "other"}) and refuses(tree.prepare, good | {"r3hd_pch.h": made["r3hd_pch.h"]}), "tree: refuses another header, and a second run")
check(refuses(tree.prepare, good | {"a.cpp": good["a.cpp"].replace("loc_82109614", "loc_82109618")}), "tree: refuses a missing place")
check(refuses(tree.prepare, good | {"b.cpp": place("sub_82108A68", "loc_82109614", "r11")}), "tree: refuses a second place")
check(refuses(tree.prepare, good | {"a.cpp": good["a.cpp"].replace("sub_821082E8", "sub_821082EC")}), "tree: refuses another function")
for profile in ("hdplus", "vanilla"):
    block = made["r3hd_ps4_profile.h"].split(f"k_{profile}_profile[][2] = {{")[1].split("};")[0]
    check(dict(re.findall(r'\{"(\w+)", "([^"]*)"\}', block)) == {k: str(v) for k, v in profile_env(profile).items()}, f"tree: {profile} as on the other systems")
generated = ROOT / "private/work/rex/generated/default"
if (generated / "sources.cmake").is_file():
    files = {p.name: p.read_text(encoding="utf-8") for p in generated.iterdir() if p.suffix in (".cpp", ".h", ".cmake")}
    _, fma = tree.prepare(files)
    check(fma > 5000, "tree: the real translated code", fma)
else:
    skipped.append("tree: no translated code on this computer")

# ------------------------------------------------------------------------------------------------------------- packaging
listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "--", "ports/ps4", "tools/native_renderer/ps4"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
files = [ROOT / f for f in listed if f and (ROOT / f).is_file()]
check(len(files) > 20, "packaging: files found")
for p in files:
    data = p.read_bytes()
    name = p.relative_to(ROOT).as_posix()
    check(b"\r" not in data and p.suffix in (".py", ".h", ".cpp", ".txt", ".md", ".json", ".patch", ".hlsli", "") and b"\0" not in data, f"packaging: {name} is text with LF")
    check(not re.search(rb"/Users/\w|/home/\w+/|[A-Z]:\\\\?Users", data), f"packaging: no private path in {name}")
    if p.suffix != ".patch":  # (the engine patch has compiled shaders, which are hexadecimal too)
        check(not re.search(rb"(?i)(?<![0-9a-f])(?:[0-9a-f]{32}|[0-9a-f]{48})(?![0-9a-f])|(?:0x[0-9a-f]{2},\s*){16}|BEGIN [A-Z ]*PRIVATE KEY", data), f"packaging: no key in {name}")
check(not [p for p in files if p.suffix in (".prx", ".sprx", ".trp", ".png", ".pkg", ".bin", ".xex")] and not (PORT / "tools/validate_trp.py").exists()
      and not (PORT / "tools/build_trophy_trp.py").exists(), "packaging: no console file, picture or trophy tool")
# A build that calls CMake itself: the headers come along, and thread_local needs no start-up function (create-fself refuses one)
hooks = [text(p) for p in ("tools/m2_host/m2_trace.cpp", "tools/m2_host/r3hd_swirl.cpp")] + [p.read_text(encoding="utf-8") for p in (PORT / "src").iterdir()]
with tempfile.TemporaryDirectory() as t:
    sdk = Path(t) / "sdk"
    step = [sys.executable, "-I", "-B", str(PORT / "ps4_build.py"), "headers", "--sdk", str(sdk)]
    check(subprocess.run(step, capture_output=True).returncode != 0 and not sdk.exists(), "headers: a folder that is no engine is refused")
    (sdk / "include/rex").mkdir(parents=True)
    (sdk / "include/rex/m24_event_trace.h").write_text("old")
    r = subprocess.run(step, capture_output=True, text=True)
    listed_headers = r.stdout.split()
    check(r.returncode == 0 and listed_headers and all(Path(p).is_file() for p in listed_headers), "headers: installed, and named for CMake", r.stderr)
    ours = {p.name for p in (ROOT / "tools").glob("*.h")} | {p.name for p in (PORT / "patches/ps4_headers").iterdir()}
    used = {h for code in hooks for h in re.findall(r"#include <(rex/[\w/]+\.h)>", code) if Path(h).name in ours}
    check({"rex/m24_event_trace.h", "rex/g6p195_scene_history.h"} <= used and not [h for h in used if not (sdk / "include" / h).is_file()], "headers: all that the hooks include", used)
    check("FirstPress" in (sdk / "include/rex/m24_event_trace.h").read_text(encoding="utf-8"), "headers: an old one is replaced")
    lists = text("ports/ps4/CMakeLists.txt")
    check(0 < lists.find("ps4_build.py\" headers --sdk") < lists.find("add_subdirectory(\"${REXSDK_DIR}\""), "headers: CMake installs them before the engine")
    declared = re.findall(r"^extern .*thread_local.*$", text("tools/m2_host/m2_trace.h"), re.M)
    check(len(declared) == 2 and all("constinit" in d for d in declared), "thread_local: declared constinit", declared)
    if cxx:
        user = Path(t) / "user.cpp"
        user.write_text("struct PPCContext;\n" + "\n".join(declared) + "\nvoid g();\nvoid h() { auto* a = m2_current_function; auto* b = m2_current_context; g(); m2_current_function = a; m2_current_context = b; }\n")
        for target in ("x86_64-pc-freebsd12-elf", "x86_64-scei-ps4"):
            r = subprocess.run([cxx, f"--target={target}", "-std=c++23", "-O2", "-fPIC", "-c", str(user), "-o", str(user.with_suffix(".o"))], capture_output=True, text=True)
            check(r.returncode == 0 and b"_ZTH" not in user.with_suffix(".o").read_bytes(), f"thread_local: no start-up function for {target}", r.stderr)
kit = text("ports/ps4/patches/ps4-kit.patch")
check("ps4_vk_wsi.cpp" not in kit and ".ppm" not in kit and "NO_SAMPLE_MODULES" in kit, "packaging: the kit patch has no debug output")
build = module(PORT / "ps4_build.py")
check(all(re.fullmatch(r"[0-9a-f]{40}", build.PINS[k]["commit"]) for k in ("sdk", "sdk_ps4", "kit")), "packaging: full commits")
check(all((ROOT / "tools" / n).is_file() for n in build.PINS["headers"]["tools"]), "packaging: every header is there")
r = subprocess.run([sys.executable, "-B", str(PORT / "ps4_build.py"), "check", "--work", str(ROOT / "private/work/ps4"), "--game", "nowhere", "--code", "nowhere"],
                   cwd=ROOT, capture_output=True, text=True, env=os.environ | {"OPENORBIS": "/nowhere", "PSB": "/nowhere"})
check(r.returncode == 1 and r.stdout.count("MISSING") >= 10 and "sce_module/libc.prx" in r.stdout, "packaging: the check names what is missing", r.stdout + r.stderr)
r = subprocess.run([sys.executable, "-B", str(PORT / "ps4_build.py"), "pack", "--game", "nowhere"], cwd=ROOT, capture_output=True, text=True, env=os.environ | {"OPENORBIS": "/nowhere", "PSB": "/nowhere"})
check(r.returncode != 0 and "missing" in r.stderr, "packaging: nothing is packed without its parts", r.stderr)
shaders = module(PORT / "tools/make_shaders.py").shaders(text("tools/native_renderer/native_renderer.cmake"))
wanted = set(re.findall(r'"shaders/(\w+)\.hlsl\.spirv\.h"', text("tools/native_renderer/src/own_shaders.h")))
check({s[2] for s in shaders} == wanted and len(shaders) == len(wanted), "packaging: the renderer's own shaders")


def switches(spirv):
    words = struct.unpack(f"<{len(spirv) // 4}I", spirv)
    i, found = 5, 0
    while i < len(words):
        found += words[i] & 0xFFFF == 251 and words[i] >> 16 > 5  # OpSwitch with more than one target
        i += words[i] >> 16
    return found


pack = Path(os.environ.get("R3HD_PS4_PACK") or ROOT / "private/work/ps4/data/cache/native_renderer_shaders.bin")
if pack.is_file():
    data = pack.read_bytes()
    pinned = next(iter(conf["ps4"]["packs"].values()))
    check((len(data), hashlib.sha256(data).hexdigest()) == (pinned["size"], pinned["sha256"]) and not maker.problem(data, maker.recipe("ps4")), "pack: the pinned one")
    check(maker.problem(data) == "recipe", "pack: refused on every other system")
    total = n = at = 0
    while (at := data.find(b"\x03\x02\x23\x07", at)) >= 0:
        i = at + 20
        while i + 4 <= len(data) and (word := struct.unpack_from("<I", data, i)[0]) >> 16 and i + 4 * (word >> 16) <= len(data) and (word & 0xFFFF) < 6000:
            i += 4 * (word >> 16)
            if word & 0xFFFF == 56:  # OpFunctionEnd: another function follows, or the module is over
                if i + 4 > len(data) or struct.unpack_from("<I", data, i)[0] & 0xFFFF != 54:
                    break
        total += switches(data[at:i])
        n += 1
        at = i
    check(n > 60 and total == 0, "pack: no shader with a switch of several targets", (n, total))
else:
    skipped.append("pack: no PS4 shader pack (ps4_build.py data)")

# ------------------------------------------------------------------------------------------------------------ validation
import g6p363_vulkan_validation as vulkan  # noqa: E402
missing = "left out" if "--no-validation" in sys.argv else vulkan.available(None)
if missing:
    skipped.append(f"validation: {missing}")
else:
    work = ROOT / "private/work/g6p363_vk"
    for name, ok, what in vulkan.validate(work):
        print(f"  validation: {name}: {what}")
        check(ok, f"validation: {name}", what)

for s in skipped:
    print("SKIPPED", s)
print(f"G6P363_PS4_INTEGRATION {'FAIL' if failed else 'PASS'} checks={count} failed={len(failed)} skipped={len(skipped)}")
sys.exit(bool(failed))
