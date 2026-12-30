"""G6-P272 (D-501): Picture Scaling. The patched presenter, the setting on its way to the game, the licence. Checks text, starts nothing."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import r3hd_upscale_patch as P  # noqa: E402

SDK = ROOT / "external/rexglue-sdk"
fails, count = [], 0


def check(ok, what):
    global count
    count += 1
    if not ok:
        fails.append(what)


def text(rel, root=ROOT):
    return (root / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


for rel, edits in P.EDITS.items():
    cpp = text(rel, SDK)
    for _, after in edits:
        check(cpp.count(after) == 1, f"{rel}: edit present once: {after.strip().splitlines()[-1][:60]}")
check(text("include/rex/r3hd_upscale.h", SDK) == text("tools/r3hd_upscale.h"), "installed header is ours")
flow = text("src/ui/presenter.cpp", SDK)
gate = flow.index("const bool r3hd_enlarged")
check(flow.index("uint32_t output_width_clamped") < gate < flow.index("GuestOutputPaintEffect::kFsrEasu", gate), "the gate stands before the effects")
for folder in ("bytecode/d3d12_5_1", "vulkan_spirv"):   # both renderers have the passes the choice needs
    for name in ("easu_ps", "rcas_ps", "rcas_dither_ps"):
        check((SDK / f"src/ui/shaders/{folder}/guest_output_ffx_fsr_{name}.h").is_file(), f"{folder}: {name}")

setting = json.loads(text("config/settings/registry.json"))["settings"]["picture_scaling"]
check((setting["values"], setting["vanilla"], setting["hdplus"], setting["scope"]) == (["smooth", "sharp", "very_sharp"], "smooth", "smooth", "preference"), "off by default everywhere")
play, linux = text("tools/play.ps1"), text("tools/linux/r3hd_play.py")
check("[ValidateSet('smooth', 'sharp', 'very_sharp')][string]$PictureScaling = 'smooth'" in play and "$env:R3HD_UPSCALE = $PictureScaling" in play, "play.ps1 passes it on")
check('"R3HD_UPSCALE": "PictureScaling"' in linux and '"PictureScaling": "picture_scaling"' in linux, "the Linux start passes it on")
check('{"picture_scaling", "R3HD_UPSCALE", When::kNow}' in text("tools/m2_host/r3hd_live_apply.h"), "it changes while the game runs")
check('wanted == "sharp" ? 1.0f : wanted == "very_sharp" ? 0.2f : -1.0f' in text("tools/r3hd_upscale.h"), "two strengths; anything else is smooth")

payload = json.loads(text("config/release/payload.json"))
check("tools/installer/FidelityFX-LICENSE.txt" in json.dumps(payload), "the licence is in the package")
check("Advanced Micro Devices" in text("tools/installer/FidelityFX-LICENSE.txt"), "it names its owner")
for notices in ("tools/installer/THIRD_PARTY_NOTICES.txt", "tools/linux/THIRD_PARTY_NOTICES.txt"):
    check("FidelityFX-LICENSE.txt" in text(notices), notices)

print(f"G6P272_UPSCALE_REGRESSION {'PASS' if not fails else 'FAIL'} {count - len(fails)}/{count}", *fails, sep="\n  ")
sys.exit(bool(fails))
