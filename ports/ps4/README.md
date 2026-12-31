# Rayman 3 HD — PlayStation 4 Port

A native **PlayStation 4 (Orbis OS / GoldHEN)** static recompilation port of **Rayman 3 HD** (Xbox 360 XBLA), built on [MysteriousAeon/rayman3-hd-recompiled](https://github.com/MysteriousAeon/rayman3-hd-recompiled), [ReXGlue](https://github.com/rexglue/rexglue-sdk), [ps4-kit](https://github.com/iHaiDeeZ/ps4-kit), and Mesa RADV (GCN GFX7 / Liverpool).

> **Legal Notice:** This repository contains **only** the PS4 host wrapper, build scripts, SDK/toolchain patches, and asset-patching tools. **No copyrighted game files, XEX binaries, assets, recompiled game C++, or `.pkg` files are included.** You must supply your own legally obtained copy of *Rayman 3 HD* (Xbox 360 XBLA, Title ID `5841123F`).

---

## Features & Current Status

Verified on **real PlayStation 4 hardware (GoldHEN)**:

- **60 FPS Gameplay & Crisp 3D Graphics:** Full-speed 1080p/720p Vulkan rendering via Mesa RADV with accurate Xenos EDRAM color/depth/shadow resolves.
- **Full Audio:** XMA2 hardware-emulated music, dialogue, and sound effects.
- **Native PlayStation 4 Controls & Prompts:**
  - Full DualShock 4 input and rumble vibration (`scePadSetVibration`).
  - **Laser-Detergent Can DualShock 4 Lightbar LED:** Automatically matches Rayman's active power-up and resets to the default PS4 player LED when inactive:
    - **Vortex (Green Can):** Emerald-Lime `(0, 215, 75)`
    - **Heavy Metal Fist (Red Can):** Metallic Ruby Red `(235, 25, 25)`
    - **LockJaw (Blue Can):** Electric Blue `(20, 95, 255)`
    - **Shock Rocket (Orange Can):** Fiery Orange-Red `(255, 95, 0)`
    - **Throttle Copter (Yellow Can):** Bright Sun Yellow `(255, 235, 15)`
  - Native PS4 button prompts (`×`, `○`, `□`, `△`, `L1`, `R1`, `L2`, `R2`, `OPT`) and PlayStation controller diagram via [`tools/patch_ps4_prompts.py`](tools/patch_ps4_prompts.py).
- **Automatic PS4 System Language:** Queries `sceSystemServiceParamGetInt(ORBIS_SYSTEM_SERVICE_PARAM_ID_LANG)` and maps directly to Rayman 3 HD's language setting (English fallback).
- **Native PlayStation 4 Trophies:** Replaces Xbox 360 achievement calls (`XGIUserWriteAchievements`, `XamShowAchievementsUI`, `XamShowAchievementsUIEx`, `XamShowAchievementDetailsUI`) with a full PlayStation Trophy system covering all 12 Rayman 3 HD trophies (1 Gold, 4 Silver, 7 Bronze) mapped 1-to-1 from the title's IDs (`1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 15`), complete with a PS4-style top-left slide-in notification banner, procedural metallic Trophy cup icons, persistent progress under `/data/R3HD/profiles/achievements/5841123F.toml`, and a Trophy Collection overlay toggled with **`L3 + R3`**.
- **Working Save / Load System:** Profiles and saves persist cleanly under `/data/R3HD/profiles/`.
- **Clean Exit to PS4 Home Menu:** Selecting Exit returns cleanly to the PS4 OS via `sceSystemServiceLoadExec("exit")` without crashing.

---

## Key Technical Fixes Included

All SDK fixes are consolidated in [`patches/sdk-r3hd-ps4.patch`](patches/sdk-r3hd-ps4.patch):

1. **Mesa 26.0.8 / ACO GFX7 `OpSwitch` Miscompilation Fix (`resolve_fast_32bpp_*_cs.h`):**
   - On GCN GFX7 (Liverpool), ACO miscompiled the `OpSwitch` in Xenia's 4 `resolve_fast_32bpp_*` compute shaders (`case 0/1` `k_8_8_8_8` red/blue swap collapsed into `v_mov_b32 v4..v11, s0`, overwriting every pixel with the descriptor VA32 `0xFFCF8500`).
   - Replaced `OpSwitch` with structured `OpBranchConditional` (`spirv-as` + `spirv-val` verified), completely eliminating orange/purple screen corruption.
2. **Compute-Write Memory Barrier Fix (`src/graphics/vulkan/shared_memory.cpp`):**
   - Added `VK_ACCESS_SHADER_WRITE_BIT` to `VulkanSharedMemory::GetUsageMasks(Usage::kComputeWrite)` so subsequent reads properly synchronize after compute resolves.
3. **20,480-Frame Pipeline Leak & Freeze Fix (`src/ui/vulkan/vulkan_presenter.cpp`):**
   - Fixed missing assignment of `swapchain_effect_pipeline.swapchain_format = paint_context_.swapchain_render_pass_format` after `CreateGuestOutputPaintPipeline()`, which previously destroyed and recreated the Vulkan swapchain graphics pipeline on *every single frame* until Mesa's shader cache / memory stalled at ~20,480 frames (~6 minutes).
4. **Direct-Memory-First Heap (`src/r3hd_ps4.cpp`):**
   - Configured `PS4_KIT_HEAP_DIRECT_FIRST` so the 81 MB recompiled eboot + main heap use the 3.4 GiB Direct Memory pool, leaving the entire System Flexible Memory pool free for PS4 kernel mutexes and threads.
5. **OpenOrbis `struct stat` Save-Data Fix (`src/system/xam/content_manager.cpp`, `src/core/filesystem_posix.cpp`):**
   - Replaced `std::filesystem::file_size()` (broken on OpenOrbis `libc++` due to `st_size` struct offset 80 vs PS4 kernel offset 72) with `fseek`/`ftell` and zero-initialized `XCONTENT_AGGREGATE_DATA`.
6. **PS4 Orbis Compatibility (`xam_info.cpp`, `xam_ui.cpp`, `r3hd_ps4_hooks.cpp`):**
   - Clean exit to PS4 Home Menu (`XamLoaderTerminateTitle` / `XamLoaderLaunchTitle`).
   - Headless PS4 auto-confirm for Xbox Live `XamShowMessageBoxUI` dialogs.
   - Jaguar-friendly `sched_yield()` in `M11GpuWaitStep` (avoiding Orbis's ~1.04 ms `usleep` tick quantization).
   - Dynamic vertex buffer residency fix (`D-020`) in `VulkanCommandProcessor::IssueDraw`.

---

## Repository Layout

```text
├── CMakeLists.txt               # PS4 cross-compile build (OpenOrbis + Clang + ps4-kit)
├── prepare_ps4_tree.py          # Stages recompiled C++ sources from rayman3-hd-recompiled
├── src/
│   ├── main_ps4.cpp             # PS4 entry point
│   ├── r3hd_ps4.cpp             # Early PS4 runtime, shader cache dir, Direct-First heap, vsync
│   ├── r3hd_ps4_app.h           # ReXApp host: paths, license mask, PS4 language, vibration
│   └── r3hd_ps4_hooks.cpp       # Mid-ASM hooks & Jaguar M11 GPU-wait yield
├── sce_sys/
│   └── icon0.png                # 512x512 PS4 Home Menu icon
├── tools/
│   └── patch_ps4_prompts.py     # Generates native PS4 button glyphs & controller diagram in fix.btf
└── patches/
    ├── sdk-r3hd-ps4.patch       # Complete ReXGlue SDK patch for Rayman 3 HD on PS4
    └── ps4-kit-macos.patch      # macOS host build compatibility patch for ps4-kit
```

---

## Building from Source

### Prerequisites
- A legally obtained Xbox 360 XBLA dump of **Rayman 3 HD** (`5841123F`, containing `Default.xex` and `GAMEDATAbin/`).
- [MysteriousAeon/rayman3-hd-recompiled](https://github.com/MysteriousAeon/rayman3-hd-recompiled) (used to generate the recompiled PowerPC C++ files from your `Default.xex`).
- OpenOrbis PS4 Toolchain + `ps4-kit` (with Mesa 26.0.8 RADV built for `btver2`).
- `rexglue-sdk` with [`patches/sdk-r3hd-ps4.patch`](patches/sdk-r3hd-ps4.patch) applied.
- Python 3 + Pillow (`pip install pillow`) if you want to patch `fix.btf` with native PS4 button prompts.

### Steps

1. **Apply the SDK patch:**
   ```bash
   git -C /path/to/rexglue-sdk apply /path/to/rayman3-hd-ps4/patches/sdk-r3hd-ps4.patch
   ```
2. **Stage the recompiled game sources:**
   ```bash
   python3 prepare_ps4_tree.py
   ```
3. **Configure & build `eboot.bin`:**
   ```bash
   cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
     -DREXGLUE_SDK_DIR=/path/to/rexglue-sdk \
     -DPS4_KIT_DIR=/path/to/ps4-kit
   ninja -C build
   ```
4. **(Optional) Patch native PS4 button prompts into your `fix.btf`:**
   ```bash
   python3 tools/patch_ps4_prompts.py \
     /path/to/extracted_game/5841123F/GAMEDATAbin/fix.btf \
     /path/to/output/fix.btf
   ```
5. **Package as PS4 `.pkg`:**
   - Place `eboot.bin` and `sce_sys/icon0.png` in your staging directory.
   - Either include your extracted `5841123F/` assets in `stage/game/` for a self-contained PKG, or copy them once to `/data/R3HD/game/` on your PS4 via FTP (the app automatically checks `/app0/game/` first and falls back to `/data/R3HD/game/`).
   - Build the `.pkg` using `ps4-kit/scripts/make-pkg.sh`:
     ```bash
     /path/to/ps4-kit/scripts/make-pkg.sh /path/to/stage RAYM00003 "Rayman 3 HD" 01.30 RAYMAN3HD0000000 /path/to/out
     ```

---

## Credits

- [MysteriousAeon/rayman3-hd-recompiled](https://github.com/MysteriousAeon/rayman3-hd-recompiled) — Xbox 360 static recompilation analysis, hooks, and Rayman 3 HD engine research
- [ReXGlue](https://github.com/rexglue/rexglue-sdk) & [Xenia](https://github.com/xenia-canary/xenia-canary) — Xbox 360 kernel, XMA2 audio, and Xenos Vulkan GPU runtime
- [ps4-kit](https://github.com/iHaiDeeZ/ps4-kit) & Mesa RADV — PlayStation 4 Orbis runtime, WSI, and GCN GFX7 Vulkan driver
- **Ubisoft Montpellier** — Original *Rayman 3: Hoodlum Havoc* / *Rayman 3 HD*
