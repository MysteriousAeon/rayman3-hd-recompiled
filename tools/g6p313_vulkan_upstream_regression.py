"""G6-P313 (D-544): the pipeline to the window is made once for a format, and a compute shader's writes are made visible."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = Path(os.environ.get("R3HD_TEST_SDK", ROOT / "external/rexglue-sdk"))
sys.path.insert(0, str(ROOT / "tools"))
import g6p313_vulkan_upstream_patch as P  # noqa: E402

fails: list[str] = []


def check(ok, name, detail=""):
    print("PASS" if ok else "FAIL", name, "" if ok else detail)
    if not ok:
        fails.append(name)


def remembers(source: str) -> bool:
    """Every pipeline made for the window writes down the format that the next picture compares."""
    made = [m.end() for m in re.finditer(r"swapchain_pipeline = CreateGuestOutputPaintPipeline\(", source)]
    compared = source.count("swapchain_effect_pipeline.swapchain_format !=")
    return bool(made) and compared > 0 and all(re.search(
        r"\.swapchain_format =\s*paint_context_\.swapchain_render_pass_format;", source[at:at + 500]) for at in made)


def access(source: str) -> str:
    return re.search(r"case Usage::kComputeWrite:\s*stage_mask = (\w+);\s*access_mask = ([^;]+);", source)[2]


def main() -> int:
    presenter, memory = list(P.EDITS)
    for rel in (presenter, memory):
        old, new = P.EDITS[rel][0]
        text = (SDK / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
        if new not in text:   # before a replay of the chain: the test looks at what the step makes of it
            check(text.count(old) == 1, f"the step finds its place once: {rel}", text.count(old))
            text = text.replace(old, new)
        test = remembers if rel == presenter else lambda s: access(s) == "VK_ACCESS_SHADER_WRITE_BIT"
        check(test(text), f"corrected: {rel}")
        check(not test(text.replace(new, old)), f"the test sees the fault without the step: {rel}")
    bat = (ROOT / "tools/build_milestone8.bat").read_text(encoding="utf-8").replace("\r\n", "\n")
    check(bat.index("g6p311_gpu_safety_patch.py") < bat.index("python tools\\g6p313_vulkan_upstream_patch.py || exit /b 1")
          < bat.index("r3hd_posix_wait_patch.py"), "the chain applies the step")
    print("G6P313_VULKAN_UPSTREAM_REGRESSION", "FAIL" if fails else "PASS", fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
