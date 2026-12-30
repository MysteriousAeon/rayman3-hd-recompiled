# Rayman 3 HD Recompiled — v2.0.0

This is the biggest update so far. Alongside a wide range of rendering, display, accessibility and modding improvements for Windows and Linux, v2.0.0 introduces experimental Android and Nintendo Switch editions. Thanks to the native renderer originally written by [Kerekkilb9](https://github.com/Kerekkilb9), both new ports run substantially better than they did with the earlier compatible renderer.

**No game files or converted game shaders are included.** Every platform requires your own legally obtained Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update).

## Platforms

- **Windows x64** — Installer (`setup.exe`) and Portable ZIP (Direct3D 12 emulated Xenos renderer).
- **Linux x64 (Experimental)** — Portable archive (`tar.gz`), now compatible with glibc 2.35+ (Ubuntu 22.04, Linux Mint 21, Debian 12) and [RecompLauncher](https://recomplauncher.com/game/rayman3-hd-recompiled) (Vulkan emulated Xenos renderer).
- **Android ARM64 (Experimental)** — Standalone APK (`Rayman 3 HD Recompiled`) that prepares everything on the device: it checks your game, makes the graphics file of the native Vulkan renderer and can prepare all files for a Nintendo Switch in an ordinary folder of the phone. **No computer or card reader is needed.** An archive for making the graphics file on a PC remains available as an alternative. Gameplay verified on a physical Samsung Galaxy S23 (Adreno 740).
- **Nintendo Switch (Experimental Preview)** — Homebrew package (`Rayman 3 HD Recompiled`) with a setup for **Windows x64, Linux x86-64 or an Android device**. It prepares all files in a folder that you copy to the console in the way you prefer, supporting both the native Vulkan renderer and Xenos fallback. Verified on physical Erista hardware (Horizon OS, Mesa NVK).

> **Not included in v2.0.0:** macOS and Linux ARM64 remain excluded from public release assets until physically verified on real hardware. Native Vulkan rendering on Linux x64 is deferred to a post-v2.0.0 release; Linux x64 continues to use the validated Vulkan Xenos renderer.

## Native Vulkan Renderer (Experimental Android & Nintendo Switch)

The Plume-based native Vulkan renderer — **originally designed and authored by [Kerekkilb9](https://github.com/Kerekkilb9)**, and integrated and extended for Android and Nintendo Switch in this repository — replaces GPU command emulation with direct Vulkan rendering, resolving the severe menu slowdown observed on the emulated Xenos renderer and substantially improving gameplay performance on both platforms.

- **User-owned shader pack (no proprietary shaders distributed):** The native renderer requires a local graphics file (`native_renderer_shaders.bin`, format 2) generated locally from your own Xbox 360 Rayman 3 HD game data. It is never downloaded, uploaded or included in a release file.
  - **Android:** The app makes the file right after it has checked your game, or later with **Make the graphics file**. If that fails, the game stays playable with the compatible renderer. On **Windows x64** or **Linux x86-64** you can make the same file with the graphics-setup archive and choose **Bring in a graphics file made on a computer**.
  - **Switch:** The setup makes `cache/native_renderer_shaders.bin`, on a **Windows x64** or **Linux x86-64** computer or in the Android app (**Prepare the files for a Nintendo Switch**; it uses the same `switch-setup.zip`), automatically enabling the native renderer when `settings.txt` has not been customized.
- **Safe Xenos fallback & recovery:** The native renderer is selected by default on Android and Switch when setup succeeds; the emulated Xenos renderer remains built in as a fallback. Windows and Linux retain their existing Xenos renderers. If the graphics file is missing, damaged, or from an incompatible version, the game selects Xenos at startup. If native initialization fails or the game crashes during startup, a failure marker allows the next launch to use Xenos. The game reports the fallback reason. You can explicitly switch back at any time via Android Settings (**Renderer → Compatible**) or Switch `settings.txt` (`R3HD_RENDERER=xenos` or copying `settings_xenos.txt` over `settings.txt`). After repairing a graphics file or updating the app, native rendering is automatically retried once (or force a retry with `R3HD_PLUME_RETRY=1`).

## Rendering & Display (Windows & Linux)

- **Texture Filtering (up to 16x AF):** Restores anisotropic texture filtering lost shortly after startup in the Xbox 360 title. HD+ uses 16x; Vanilla preserves original behavior.
- **Corrected Edge Smoothing & Optional 4x MSAA:** Fixes the game's edge-smoothing weights above 720p (enabled in HD+; optional off/none) and adds optional 4x MSAA (off by default).
- **Live Rendering Resolution & Dynamic Scaling:** Resolution changes apply during play without restarting. Optional **Lower Resolution When Slow** scales down temporarily when the GPU cannot keep up (off by default on PC).
- **Picture Scaling & Ultrawide View (Experimental):** Three upscaling modes, optional 21:9–32:9 ultrawide gameplay with preserved 16:9 HUD/menus/movies, **Field of View** (+10/20/30%), **Brightness**, **Subtitle Size**, and lighter **Saving...** indicator (HD+).
- **Gameplay Subtitles in HD+:** Gameplay subtitles are enabled by default in HD+ across all supported platforms.
- **Shader Pre-warming & High-FPS / Frame Generation Fixes:** Shaders prepare before first play for fewer stutters; HUD elements no longer tear on generated frames, spinning objects are cleaner, animations that re-parent actor bones (such as Rayman's idle animations) no longer blend incompatible skeleton hierarchies ([#29](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/29)), and lock-on rings / enemy signs no longer flicker above 60 FPS including over reflective floors ([#30](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/30)), contributed by [Kerekkilb9](https://github.com/Kerekkilb9).
- **GPU Hang Fix (`mount_50`, [#26](https://github.com/MysteriousAeon/rayman3-hd-recompiled/issues/26)):** Fixes a device-hung crash in `mount_50` on affected graphics cards.
- **Qualcomm Adreno D3D12 Black-Screen Fix ([#32](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/32), Issue #25):** Fixes the black picture on Qualcomm Adreno GPUs (such as Adreno X1-45) in the emulated Direct3D 12 renderer by reading shared-memory vertices through a typed `R32_UINT` (`Buffer<uint>`) view on Qualcomm adapters (leaving non-Qualcomm GPUs on the existing raw view unchanged; `--d3d12_typed_vertex_fetch=true` available for testing), contributed and physically validated on Adreno X1-45 by [Kerekkilb9](https://github.com/Kerekkilb9).

## Sound, Controls & Settings

- **Seamless Music and Sound Loops:** The correction introduced in v1.8.0 is retained on desktop and carried over to the new ports, including Vanilla.
- **Mono Sound, Background Behavior, Vibration Strength & Invert Camera:** Full audio/rumble/camera comfort options, preserving DualSense adaptive triggers.
- **Settings:** Live rendering-resolution changes now join the other in-game PC Settings options. Compatible settings saved in the separate Settings app can also be applied during play.
- **Earlier Saves & Safe Recovery:** Restore earlier save snapshots, with the current save kept for recovery. The experimental original PC save converter remains available separately. After two failed graphics starts, basic graphics can be used without discarding your saved preferences.
- **Portable Settings File:** Export and reuse settings across systems.

## Modding & Level Tools

- **Larger textures in mods:** Higher-resolution replacements now also work for the game's small textures (about 100 were silently skipped before), and mods with many textures are listed and prepared much faster ([#27](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/27)), contributed by [Kerekkilb9](https://github.com/Kerekkilb9).
- **Mod Workshop:** Graphical tool (English & Turkish) to build, validate, install, and ZIP mods for voices, sound effects, music, Bink 1 movies, SRT movie subtitles, textures, and text tables. It replaces existing content; models, animations, levels and scripts are outside its scope. The README has a short guide.
- **Experimental 3D Level Viewer:** Shows the levels with their original geometry and textures. It is mainly for looking around; the picture is approximate, and entries marked `VIEW ONLY` cannot be edited.
- **Level Remix Editor (Experimental):** Limited changes to existing levels, not a general-purpose level editor: no new levels, geometry or behaviour, and most changes are small moves of objects that a test showed to accept them. It opens 58 levels (3,569 movable objects) with multi-select, move, rotate, spread, level, undo/redo, and experimental object copies. Level exits remain locked.

## Linux x64 (Experimental)

- Requires **glibc 2.35+** (Ubuntu 22.04, Linux Mint 21, Debian 12).
- **RecompLauncher** integration file included in the portable package.
- Key/button remapping, Mod Workshop, Level Editor, and Earlier Saves available in Settings; local timestamps in save lists; crash handler exits cleanly and names the faulting library.
- Community fixes: lower idle CPU usage ([#23](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/23)) and Python 3.15 compatibility ([#24](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/24)) by [Kerekkilb9](https://github.com/Kerekkilb9), plus complete Linux third-party licence notices.
- *Unverified hardware note:* Automated container checks pass; native Steam Deck / SteamOS hardware validation has not been performed for this release.

## Experimental Android (ARM64)

- **Android app and touch controls:** `Rayman 3 HD Recompiled` (`2.0.0`) with an adaptive blue launcher icon, preserving package ID `r3hd.port` so existing saves, imported game data, and settings upgrade cleanly. The app can add a home-screen shortcut using the picture from your own game. Android may display a small app badge on this shortcut. Touch controls can be repositioned and resized. Save export/import and support reports are available in the app. The game always runs in landscape, and the picture comes back after the home screen, a locked screen or a turn of the device.
- **Switch files without a card reader:** The app makes the complete `switch` folder in a folder of your choice on the phone. You copy it to the console in the way you prefer. **Update** makes a small update folder containing the new program and graphics file, leaving existing settings and saves in place.
- **Tested on Samsung Galaxy S23 (Adreno 740):** Smooth gameplay at 1280×720 internal resolution in the tested scenes, menu slowdown resolved, unstretched fullscreen ultrawide (`2340x1080`) with preserved 16:9 menus/FMVs, corrected HP bar, 2-channel stereo downmix, AAudio disconnect retry with OpenSL ES fallback, seamless music loops, gameplay subtitles, and save/reload.
- **Particle rendering note:** The Adreno soft-particle depth-copy fix (`R32_FLOAT` forced depth copy) is enabled by default on Android and fixes the black dashes previously visible on dust, gem and other particle effects. The default BC texture mode was accepted in physical testing.
- **Rendering resolution:** Changing **Rendering resolution** (`720p` / `1440p` / `2160p`) in Android Settings now applies to both the native renderer (`R3HD_NATIVE_SCALE`) and Xenos. Multisampling, Picture Scaling, Lower Resolution When Slow and Brightness act only with the compatible renderer.

## Experimental Nintendo Switch Preview

- **Homebrew application:** `Rayman 3 HD Recompiled` (`2.0.0`) with NACP metadata and a homebrew menu picture that the setup takes from your own game and puts into your copy of the program, preserving the `sdmc:/switch/r3hd/` folder layout and existing saves in `user/`.
- **HD+ defaults:** Switch native settings are generated from the canonical HD+ profile (including the charged-fist power swirl, Combo Meter closing animation, Clearleaf sky correction, gameplay subtitles and seamless music loops) with Switch button placement and 10% default vibration; edge smoothing and ambient occlusion are off, with 4x anisotropic filtering by default. The settings file can be edited.
- **Independent handheld and docked resolution settings:**
  - `R3HD_PLUME_HANDHELD_RES=720p|900p|1080p` (default `720p`; `900p`/`1080p` supersample cleanly to the `1280x720` handheld screen).
  - `R3HD_PLUME_DOCKED_RES=720p|900p|1080p` (default `720p`).
  - Resolution changes apply at startup and on dock/undock transitions (no mid-gameplay render-target rebuilds, no automatic clock changes).
- **Optional built-in FPS/resolution OSD:** Set `R3HD_PLUME_OSD=1` in `settings.txt` (disabled by default) to display live presented FPS and internal rendering resolution directly from the active renderer.
- **Performance expectations & limitations:**
  - Tested on physical Erista hardware (Mariko/OLED hardware has not been physically tested).
  - At stock clocks, 720p native rendering is substantially faster than Xenos. Docked gameplay reached 60 FPS in tested scenes, but the frame rate varies considerably with scene complexity. Higher internal resolutions (`900p`/`1080p`) are optional and are **not** expected to maintain locked 60 FPS across all scenes or hardware revisions at stock clocks. Overclocking is neither performed nor required.
  - **Demanding scenes can drop much further at stock clocks:** about 17 FPS was observed in handheld mode in the particle-heavy Globox scene at the beginning of Clearleaf Forest. Higher clocks can improve performance substantially; they are optional and your own decision.
  - Status Monitor Overlay / SaltyNX integration remains optional and non-blocking; when SaltySD sessions are unavailable, use the built-in `R3HD_PLUME_OSD=1` option instead.

## Updating

Close the game and Settings before updating. Installer updates preserve existing profiles, saves, mods and preferences; follow the included migration instructions for portable editions.

- **Windows installer:** Run `Rayman3HDRecompiled-2.0.0-windows-x64-setup.exe` and select your existing installation folder.
- **Windows portable ZIP:** Extract `Rayman3HDRecompiled-2.0.0-windows-x64-portable.zip` to a new writable folder and follow `PORTABLE.txt`.
- **Linux portable archive:** Extract `Rayman3HDRecompiled-2.0.0-linux-x86_64.tar.gz` to a new writable folder and follow `app/README-LINUX.txt`.
- **Android:** This is the first public Android version. Later versions install over it and keep your saves and game files.
- **Nintendo Switch:** Choose **Update** in the setup of the new archive, on a computer or in the Android app, and copy the small folder over the one on the console. Your `settings.txt` and the saves in `sdmc:/switch/r3hd/user/` stay.

Backing up your settings and profiles before updating is recommended.

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-2.0.0-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-2.0.0-windows-x64-portable.zip` | Windows portable edition |
| `Rayman3HDRecompiled-2.0.0-linux-x86_64.tar.gz` | Linux portable edition (experimental) |
| `Rayman3HDRecompiled-2.0.0-android-arm64.apk` | Android app (experimental) |
| `Rayman3HDRecompiled-2.0.0-android-graphics-setup.zip` | Optional computer-based graphics-file preparation for Android |
| `Rayman3HDRecompiled-2.0.0-switch-setup.zip` | Nintendo Switch setup (experimental preview; Windows, Linux or Android) |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Original PC save converter (experimental, unchanged) |
| `rayman3hd-turkish-1.0.1.zip` | Turkish translation mod (unchanged) |
| Corresponding LGPL source archives and Switch relink kit | Source and relinking materials for third-party libraries |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

The Android app and Switch setup generate the graphics file from your own game. Do not share this file, prepared game data or the personalized Switch program containing the game icon.

## Known Limitations

- **Menu slowdown (Linux x64 / Xenos fallback):** Pause and main menus can run slower than gameplay on the emulated Xenos renderer.
- **Preparing Switch files on macOS or Linux ARM64:** Not supported. Use Windows x64, Linux x86-64 or the Android app instead.
- **Achievements (Nintendo Switch):** Opening Achievements from the main menu can freeze the game. Avoid this menu for now; if it happens, close the game from the HOME Menu and restart it. Android has not been tested for the same issue.
- **Android and memory cards:** A memory card or reader is not necessary to prepare Switch files. If you choose to write directly to a card connected to Android, select its `switch` folder. Devices whose file chooser changes file names are not supported for direct export.
- **Untested hardware:** Nintendo Switch Mariko/OLED, Steam Deck / SteamOS, macOS, Linux ARM64, and Windows ARM64 have not been physically verified for this release.
- **Frame Generation (Experimental):** Fast spinning objects can still show minor unevenness on generated frames.
- **Testing:** The Windows installer, Settings and a short gameplay session were checked by the maintainer. Linux was tested in an automated environment; Android and Switch received representative physical gameplay tests. Full-game playthroughs on all four platforms have not been completed for this release. HD+ sky and selected effects were checked on the new ports; not every correction was individually reviewed on screen.

## Acknowledgments

- **[Kerekkilb9](https://github.com/Kerekkilb9)** — **Original author of the Plume-based native renderer** that made the major Android and Nintendo Switch performance improvements possible; also contributed Linux wait-loop CPU reduction ([#23](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/23)), Python 3.15 compatibility ([#24](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/24)), texture-mod fixes ([#27](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/27)), Frame Generation skeleton-reparenting pose fix ([#29](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/29)), high-FPS lock-on ring and enemy sign anti-flicker fix ([#30](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/30)), and the Qualcomm Adreno D3D12 typed `R32_UINT` vertex-fetch fix ([#32](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/32)). Android/Switch platform integration, local user-owned shader-pack onboarding, branding, and device-specific fixes were implemented in this repository on top of Kerekkilb9's renderer.
- Third-party licences (including ReXGlue, Plume, SMAA, volk, XeGTAO, DXC/NCSA, SPIRV-Tools/Apache-2.0, SDL3, FFmpeg/LGPL, libmspack/LGPL, and Fluent System Icons/MIT) are shipped inside each platform's `licenses/` or `legal/` folder. The LGPL source archives and the Switch relink kit are offered beside the downloads.

For installation instructions, configuration options and the full list of known limitations, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).

---

What started as a personal project has grown into something much bigger than I originally imagined. Seeing people contribute fixes, report issues, create mods, and even work on their own ports has been one of the most rewarding parts of this journey.

Thank you to everyone who has supported the project throughout 2026, and a special thanks to Kerekkilb9 for his incredible contributions.

**Happy New Year, and see you in 2027!**
