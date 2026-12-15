# Rayman 3 HD Recompiled v1.7.1

This maintenance update addresses a Linux startup issue reported on Steam Deck, prevents unintended RenderDoc loading, and improves Settings consistency across Windows and Linux.

Windows and Linux remain available under the same release. Linux support remains experimental.

## Linux & Vulkan Compatibility

- **Native 1080p rendering:** Fixed a missing depth-handling operation in the Vulkan 1.5x rendering mode that caused the game to close during startup on the reported Steam Deck configuration. The fix supports the depth-format compatibility path used by drivers such as AMD RADV.
- **Auto rendering resolution:** Linux now uses the same selection policy as Windows. On a 1280x800 display, Auto selects 720p (1x) rather than 1440p (2x).
- **Rendering scale diagnostics:** Corrected Linux support reports that incorrectly listed the 1.5x rendering scale as 1x. Reports now identify the requested and effective rendering scales more accurately.
- Normal launches now clear inherited developer and rendering-scale overrides that could interfere with the selected settings.

## Reliability & Diagnostics

- **RenderDoc overlay:** Prevented the runtime from automatically loading RenderDoc merely because it is installed on the system. This addresses the unintended capture overlay reported on Linux and applies to both Windows and Linux. Intentional developer capture workflows remain available.

## Settings

- Renamed the 1.5x rendering resolution option to **1080p (1.5x)** to match the other resolution options. Existing preferences are preserved.
- Updated the English and Turkish descriptions for **Rendering resolution**, **V-Sync**, and **Frame Generation** to reflect their availability on both platforms.
- Made minor text consistency improvements and updated the included Linux documentation.

## Updating

Close the game and Settings before updating.

**Windows installer:** Run `Rayman3HDRecompiled-1.7.1-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences are preserved.

**Windows portable ZIP:** Extract `Rayman3HDRecompiled-1.7.1-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

**Linux portable archive:** Extract `Rayman3HDRecompiled-1.7.1-linux-x86_64.tar.gz` to a new writable folder. Run `./Settings.sh` to configure the game, or `./Play.sh` to start it. See the included `app/README-LINUX.txt` for setup and migration instructions.

Backing up your settings and profiles before updating is recommended.

The installer and portable editions require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.7.1-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.7.1-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `Rayman3HDRecompiled-1.7.1-linux-x86_64.tar.gz` | Native Linux portable edition (experimental) |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.7.1.zip` | Corresponding LGPL library source code for Windows |
| `r3hd-lgpl-source-1.7.1-linux-x86_64.zip` | Corresponding LGPL library source code for Linux |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

## Additional Notes

- The Vulkan depth-handling fix has passed numerical GPU tests and automated startup tests using the relevant depth-format compatibility path on NVIDIA Vulkan and Mesa Lavapipe. The fix has not yet been verified on physical AMD RADV or Steam Deck hardware. Feedback from Linux users is welcome.
- Linux support, native high-FPS rendering, and Frame Generation remain experimental. A separate full-game playthrough has not been completed for this release.
- The RenderDoc change does not modify system-wide Vulkan layers or prevent capture tools explicitly enabled outside the application.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- Windows and Linux have separate corresponding-source archives with platform-specific library rebuild instructions.
- Only one copy of the game can run at a time on Windows, including copies in different installation folders.
- Local Windows RecompLauncher integration, setup, and upgrade checks passed. RecompLauncher catalog installation and updates, and compatibility with other third-party launchers such as Quiver, have not been separately verified with this release.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
