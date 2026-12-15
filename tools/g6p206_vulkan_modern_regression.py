"""G6-P206 (D-433): Regression checks for native Linux / Vulkan backend modernization."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / 'external' / 'rexglue-sdk'


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main() -> int:
    # 1. FXC shader build guards for non-Windows patch replay.
    g89 = (ROOT / 'tools' / 'g6p89_scale32_patch.py').read_text(encoding='utf-8')
    g182 = (ROOT / 'tools' / 'g6p182_framegen_patch.py').read_text(encoding='utf-8')
    check("sys.platform == 'win32'" in g89, 'g6p89_scale32_patch.py missing win32 FXC guard')
    check("sys.platform == 'win32'" in g182, 'g6p182_framegen_patch.py missing win32 FXC guard')

    # 2. POSIX vblank, pull-in, Present pacer, and host native120 support.
    m16 = (ROOT / 'tools' / 'm16_vblank.h').read_text(encoding='utf-8')
    vbl = (ROOT / 'tools' / 'g6p191_native120_vblank.h').read_text(encoding='utf-8')
    pacer = (ROOT / 'tools' / 'g6p191_native120_pacer.h').read_text(encoding='utf-8')
    n120 = (ROOT / 'tools' / 'm2_host' / 'r3hd_native120.h').read_text(encoding='utf-8')
    check('PosixVblankEvent' in m16, 'm16_vblank.h missing PosixVblankEvent')
    check('PosixPullInEvent' in vbl and 'POSIX counterpart of RunCappedVblankLoop' in vbl,
          'g6p191_native120_vblank.h missing POSIX capped vblank loop')
    check('WaitUntilMonotonicNs' in pacer, 'g6p191_native120_pacer.h missing POSIX WaitUntilMonotonicNs')
    check('/proc/self/maps' in n120 and 'CurrentThreadIdHost' in n120,
          'r3hd_native120.h missing POSIX PageCache / thread id')

    # 3. Patched SDK Vulkan files.
    pres = (SDK / 'src/ui/vulkan/vulkan_presenter.cpp').read_text(encoding='utf-8')
    prov = (SDK / 'src/ui/vulkan/vulkan_provider.cpp').read_text(encoding='utf-8')
    tex_h = (SDK / 'include/rex/graphics/vulkan/texture_cache.h').read_text(encoding='utf-8')
    tex_c = (SDK / 'src/graphics/vulkan/texture_cache.cpp').read_text(encoding='utf-8')
    vk_hdr = SDK / 'include/rex/g6p202_texture_replace_vulkan.h'
    check(vk_hdr.is_file(), 'g6p202_texture_replace_vulkan.h not installed in SDK')
    check('r3hd_native120::PaceBeforePresent(paint_context_.swapchain_is_fifo ? 1 : 0);' in pres,
          'VulkanPresenter missing PaceBeforePresent hook')
    check('R3HD_GPU vulkan_selected' in prov and 'VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU' in prov,
          'VulkanProvider missing GPU diagnostics / discrete preference')
    check('g6p202_lod_shift' in tex_h and 'G6P202OnBaseLoaded' in tex_h,
          'VulkanTextureCache header missing G6P202 hooks')
    check('g6p202_texture_replace_vulkan.h' in tex_c and 'G6P202Pump()' in tex_c,
          'VulkanTextureCache source missing G6P202 implementation')

    print('G6P206_VULKAN_MODERN_REGRESSION PASS checks=10')
    return 0


if __name__ == '__main__':
    sys.exit(main())
