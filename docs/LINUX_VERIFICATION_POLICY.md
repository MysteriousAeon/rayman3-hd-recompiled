# Windows-Hosted Linux Verification & Release Policy (G6-P207 / D-434)

This policy defines how Rayman 3 HD Recompiled develops, verifies, and packages its native Linux port directly from Windows without routine dual-booting, while keeping evidence boundaries strictly honest.

## 1. Verification Tiers & Honest Evidence Boundaries

| Tier | Command / Tool | What It Proves (VERIFIED) | What It Does **NOT** Prove |
|---|---|---|---|
| **Tier 1 — Noble Docker Build, Unit, ABI, LGPL & Package** | `python tools/linux/r3hd_docker_linux.py all` (or targeted `sync`, `sdk`, `game`, `test`, `lgpl`, `abi`, `package`, `export`) | Pinned Ubuntu 24.04 Noble (`Clang 19` + `GCC 13`) 56-step patch replay, SDK + `r3hd` ELF link, POSIX unit tests, mock-Vulkan `VulkanManager` unit tests (41/41), Linux launcher/Settings/package/mods/FFmpeg regressions, LGPL `.so` plain & modified rebuilds, exact `GLIBC <= 2.39` / `GLIBCXX <= 3.4.33` / zero `GLIBC_PRIVATE` ABI floor, clean archive extraction & `$ORIGIN` `ldd` discovery. | Runtime execution, GPU rendering, desktop compositors, real audio, physical controllers. |
| **Tier 2 — Invisible Headless Linux ELF Runtime (`Xvfb` + Mesa Lavapipe)** | `python tools/linux/r3hd_docker_linux.py runtime-smoke --native-fps 120 --texrepl-test` | Real packaged Linux `r3hd` ELF startup, Vulkan device & swapchain init, POSIX M16 `vblank_event` + M11 timed GPU wait, SDL3 ALSA-null audio (`M22 audio hidden_mute=1`), `M23 haptics policy=suppressed`, guest `menumap` loading & `VdSwap` frames, live Native High-FPS activation (`G6P191`), and live Vulkan high-res texture replacement (`G6P202 ready backend=vulkan`), completely invisibly (zero WSLg desktop visibility). | Native Linux GPU drivers (RADV/NVK/NVIDIA Linux/Intel ANV), real-time frame pacing, Wayland/X11 compositor behavior, PipeWire/Pulse audio, physical Linux controllers. |
| **Tier 3 — Developer-Only Native Windows Vulkan (Host GPU, Hidden)** | `python tools/linux/r3hd_win_vulkan_dev.py build` + hidden `run_milestone6.ps1` against `private/work/g6p207/win_vk_bin/r3hd.exe` | Shared Vulkan backend behavior on real discrete GPU hardware (shader compilation, rendering correctness, high-res texture replacement VRAM upload/eviction/lifetime, Native High-FPS presentation, GPU memory usage, M21/M22/M23 judges). Windows production remains D3D12-only. | Linux kernel/POSIX runtime, Linux GPU drivers, Wayland/X11 compositors, SteamOS / Steam Deck. |
| **Tier 4 — Native Linux Hardware / Community Acceptance** | `bash cachyos_accept.sh` on CachyOS KDE Plasma (or physical Steam Deck / SteamOS) | Real Linux desktop & compositor presentation (Wayland/X11), PipeWire/Pulse audible playback, physical Linux controller / DualSense / udev behavior, native Linux GPU driver stability, and (on physical hardware only) SteamOS / Steam Deck Gaming Mode. | Not required for routine patches already covered by Tiers 1–3. |

> **Strict labeling rule:** Never label Tier 1, Tier 2 (WSL2 / Docker Lavapipe), or Tier 3 (Windows Vulkan) evidence as native Linux hardware validation, and never claim SteamOS or Steam Deck compatibility without physical Steam Deck evidence.

## 2. Change-Based Linux Verification Matrix

| Change Class | Tier 1 (Noble Docker) | Tier 2 (Headless ELF) | Tier 3 (Win Vulkan GPU) | Tier 4 (Native Linux Hardware) |
|---|---|---|---|---|
| **1. Platform-independent** (docs, Windows-only tools, translations, metadata) | Not required (run `docs_check.py` + `r3hd_release_audit.py`) | Not required | Not required | **Not required** |
| **2. Launcher & Settings** (`r3hd_play.py`, `r3hd_settings_gui.py`, `r3hd_portable.py`) | `sync` + `test` (+ `package`/`export` if releasing) | Optional (`runtime-smoke` if launch env/args changed) | Not required | **Not required** (unless Tk/Wayland GUI layout changed) |
| **3. Guest runtime / recompiler** (generated code, guest hooks, kernel imports) | `sync` + `game` + `test` + `abi` | **Required** (`runtime-smoke`) | Recommended if draw/GPU path affected | **Not required** for routine patches; required only for major release candidates |
| **4. Linux-specific runtime** (POSIX vblank, pacer, `PageCache`, threading, SDL3/ALSA) | `sync` + `sdk` + `game` + `test` + `abi` | **Required** (`runtime-smoke --native-fps 120`) | Not applicable | **Required before public Linux release** (not per intermediate commit) |
| **5. Vulkan renderer** (`vulkan_provider`, `vulkan_presenter`, `vulkan/texture_cache`, `g6p202_texture_replace_vulkan.h`) | `sync` + `sdk` + `game` + `test` (incl. `g6p206_vulkan_texrepl_test`) | **Required** (`runtime-smoke --texrepl-test`) | **Required** (hidden GPU validation on host RTX) | **Required before public Linux release** (or community test on RADV/NVK) |
| **6. Dependency or ABI** (SDK pin, Clang/GCC/Noble image, FFmpeg/libmspack/LGPL) | **Full `all`** (`image`, `sync --clean-sdk`, `sdk --clean`, `game`, `test`, `lgpl`, `abi`, `package`, `export`) | **Required** (`runtime-smoke`) | Recommended if GPU/VMA/Vulkan headers changed | **Required before public Linux release** |
| **7. Packaging-only** (`r3hd_linux_package.py`, `Play.sh`, `Settings.sh`, `README-LINUX.txt`, prompt bundle) | `sync` + `test` + `package` + `export` (includes clean extraction + `ldd`) | Optional | Not required | **Not required** |

## 3. Desktop Safety & Resource Rules

- All Docker builds and headless runtime runs use `--cpus=4 --memory=12g --network=none --shm-size=2g` by default (D-372).
- `runtime-smoke` runs strictly inside a container-local `Xvfb :99 -nolisten tcp` with `WAYLAND_DISPLAY` unset, ALSA null PCM (`~/.asoundrc`), `R3HD_NONINTRUSIVE=1`, and `R3HD_M23_HAPTICS=suppressed` — zero WSLg windows, zero sound, zero focus/cursor interference.
- All native Windows Vulkan builds run under `BELOW_NORMAL_PRIORITY_CLASS` (`0x4000`, `-j 4`) into `private/work/g6p207/` without touching Windows D3D12 production outputs, and all hidden Windows Vulkan runs use `run_milestone6.ps1` after checking GPU utilization.
- Use `python tools/linux/r3hd_docker_linux.py prune` to reclaim disposable `/work/out` temporaries without purging incremental Ninja caches or unrelated Docker data.
