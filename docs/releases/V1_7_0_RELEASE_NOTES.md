# Rayman 3 HD Recompiled v1.7.0

This update brings the native Linux edition up to date with the Windows release, adds **high-resolution texture replacement**, **16:10 aspect ratio support**, and new options for controller camera sensitivity, stick deadzones, and subtitle backgrounds.

Windows and Linux are now available under the same release. Linux support remains experimental.

## Linux Support (Experimental)

The native Linux edition has been updated from the v1.1.0 pre-release to v1.7.0. It now supports the major rendering features previously available only on Windows:

- **Native high-FPS rendering:** Adjustable frame rate limit from 60 to 360 FPS, or Unlimited, with engine-level interpolation while retaining the original nominal 60 Hz gameplay simulation.
- **Frame Generation (Experimental):** Optional image-based frame generation for output rates from 120 to 360 FPS. Disabled by default.
- **Native 1080p rendering:** The 1.5x rendering resolution is now available with Vulkan, alongside 720p, 1440p, and 2160p. Auto continues to select an integer rendering scale.
- **Other improvements:** Includes the HD+ corrections, expanded HUD Toggle (F5), controller options, high-resolution texture replacement, 16:10 support, and subtitle background options. Vulkan V-Sync and high-performance GPU selection are also supported.

The Linux edition runs natively without Proton and includes `Play.sh` and `Settings.sh`. It is built against Ubuntu 24.04; see the project README for system requirements and installation instructions.

Discord Rich Presence, save history, the level remix tools, the PC save converter, and the graphical keyboard/controller binding editor remain Windows-only. Linux preserves existing stored bindings.

The Linux build has passed automated build, packaging, and software Vulkan runtime tests. Shared Vulkan rendering features have also been tested on an NVIDIA GeForce RTX 4070 SUPER under Windows. Native Linux desktop compatibility and Steam Deck support have not yet been verified for this release. Feedback from Linux users is welcome.

## Modding

- **High-resolution texture replacement:** Compatible texture mods can now use larger PNG or DDS images instead of being limited to the original texture dimensions. Supported on both Direct3D 12 and Vulkan.
- **Mod management:** Install, enable, disable, and prioritize higher-resolution texture mods through **Settings → Mods**, just like existing mods. The mod list now shows the number of larger textures included in a mod.
- **PC texture conversion:** Expanded the texture conversion tools to retain higher-resolution images when converting compatible PC texture packs, with original-size fallbacks.
- **Texture memory:** Added memory budget management and fallback behavior for larger replacements. The original game files are not modified.

Existing mods remain supported. Higher-resolution textures may require more graphics memory, and compatibility with every existing PC texture pack has not been verified.

## Display

- **16:10 aspect ratio support:** The game now automatically expands its vertical field of view on 16:10 displays and windows, without stretching the game world. HUD elements, menus, and subtitles retain their proportions.
- **Pre-rendered cinematics:** Movies retain their original 16:9 aspect ratio with black bars above and below the picture on 16:10 displays.
- Added 1280x800, 1920x1200, and 2560x1600 window sizes under **Settings → Display**. Standard 16:9 presentation remains unchanged.
- **Subtitle background:** Added an option under **Settings → Display** to customize the dark background behind gameplay, cutscene, and movie subtitles:
  - **On (Original):** Retains the original appearance and remains the default.
  - **Subtle (50%):** Reduces the background opacity to 50%.
  - **Off:** Removes the background while retaining the original subtitle text and lettering.

## Controls & Settings

- **Independent stick deadzones:** Added **Left Stick Deadzone** and **Right Stick Deadzone** under **Settings → Controls → Controller**. Each can be adjusted from 5% to 60%, with the original 30% value as the default. Lower values allow earlier input response; higher values can help reduce stick drift.
- **Camera Sensitivity:** Added a setting from 20% to 100% to slow down horizontal right-stick camera rotation during gameplay. The original camera speed remains the default at 100%. Menus and Look Mode are unchanged.
- **Restore controller defaults:** Also restores the original camera sensitivity and stick deadzones. Changes take effect the next time the game starts.
- Updated the English and Turkish Settings interfaces for the new options and adjusted the layout to accommodate them at different display scaling levels.

## Updating

Close the game and Settings before updating.

**Windows installer:** Run `Rayman3HDRecompiled-1.7.0-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences are preserved.

**Windows portable ZIP:** Extract `Rayman3HDRecompiled-1.7.0-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

**Linux portable archive:** Extract `Rayman3HDRecompiled-1.7.0-linux-x86_64.tar.gz` to a new writable folder. Run `./Settings.sh` to configure the game, or `./Play.sh` to start it. See the included `app/README-LINUX.txt` for setup and migration instructions.

Backing up your settings and profiles before updating is recommended.

The installer and portable editions require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.7.0-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.7.0-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `Rayman3HDRecompiled-1.7.0-linux-x86_64.tar.gz` | Native Linux portable edition (experimental) |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.7.0.zip` | Corresponding LGPL library source code for Windows |
| `r3hd-lgpl-source-1.7.0-linux-x86_64.zip` | Corresponding LGPL library source code for Linux |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

## Additional Notes

- Native high-FPS rendering and Frame Generation remain experimental. Frame rate limits are maxima, not guaranteed results. Frame Generation may introduce visual artifacts and additional latency; native rendering is recommended if your GPU can comfortably reach the desired frame rate.
- The original camera rotates at a fixed speed past its internal stick threshold. Reduced camera sensitivity adjusts the effective turning rate, so slight stepping may be noticeable at lower values. Physical-controller feel at reduced sensitivity has not yet been separately verified.
- The new 16:10 presentation retains the original internal rendering scale options. Ultrawide support is not included.
- Representative gameplay, save/load, rendering configurations, and Windows upgrade scenarios have been tested. A separate full-game playthrough has not been completed for this release. No new levels or gameplay mechanics are introduced.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- Windows and Linux have separate corresponding-source archives with platform-specific library rebuild instructions.
- Only one copy of the game can run at a time on Windows, including copies in different installation folders.
- Local Windows RecompLauncher integration, setup, and upgrade checks passed. RecompLauncher catalog installation and updates, and compatibility with other third-party launchers such as Quiver, have not been separately verified with the unified v1.7.0 release.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
