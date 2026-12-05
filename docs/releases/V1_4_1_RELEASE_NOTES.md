# Rayman 3 HD Recompiled v1.4.1

This Windows maintenance update fixes two controller-input issues and adds **RecompLauncher support** for the portable edition. The standalone installer and portable ZIP remain available.

## Controller Input Fixes

- **Controller event ordering:** Fixed an issue where controller events could be processed out of order, sometimes leaving buttons or sticks held after release, missing the first input after connecting, or briefly retaining a disconnected controller.
- **Controller shutdown:** Fixed a race condition where a late controller event could reach an input listener while it was shutting down.

Controller settings, button layouts, and vibration behavior are unchanged.

## RecompLauncher Support

The Windows portable ZIP now includes a `recomplauncher.json` manifest for [RecompLauncher](https://recomplauncher.com/game/rayman3-hd-recompiled), a third-party launcher.

- **Game setup:** Prepare the portable edition using your own supported Xbox 360 package or its verified extracted folder, with progress reporting.
- **Launching:** Start the game without an additional console window, with clearer messages when setup or startup fails.
- **Updates:** RecompLauncher-managed setup can verify a newer portable release in place while preserving settings, saves, profiles, and mods. Downgrades are refused.

Direct installation and updates through RecompLauncher's game catalog have **not yet been verified** for this release. You can continue to use the standalone installer or portable ZIP without RecompLauncher.

Thanks to **Xarishark** for the improvements proposed in [PR #12](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/12), including progress reporting, console-free launching, extracted-folder setup, and clearer error messages. These ideas were adapted into the project's existing integration.

## Updating from v1.4.0

Close the game and Settings before updating.

**Installer:** Run `Rayman3HDRecompiled-1.4.1-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences are preserved.

**Portable ZIP:** Extract `Rayman3HDRecompiled-1.4.1-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

Backing up your settings and profiles before updating is recommended.

The installer and portable edition require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.4.1-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.4.1-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.4.1.zip` | Corresponding LGPL library source code |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

Windows download names now specify the platform and architecture (`windows-x64`).

## Additional Notes

- The game continues to run at 60 FPS. No new levels, gameplay mechanics, or game settings are introduced.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- The controller fixes passed automated tests, but physical-controller reconnection has not been separately retested for this release.
- RecompLauncher catalog installation, updates, and loading a save through RecompLauncher with the exact v1.4.1 package have not been separately verified.
- This is a Windows release. The experimental Linux pre-release remains at v1.1.0 and does not include these changes.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
