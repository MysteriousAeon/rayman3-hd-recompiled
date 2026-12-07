# Rayman 3 HD Recompiled v1.5.0

This Windows update introduces **Experimental 120 Hz Frame Generation**, allowing smoother motion on high-refresh-rate displays while preserving the game's original 60 FPS simulation. The feature is **disabled by default** and can be enabled through Settings.

## Experimental 120 Hz Frame Generation

- **Smoother presentation:** Added optional frame generation using motion-aware interpolation to create intermediate frames between the game's original 60 FPS frames, allowing presentation at 120 Hz.
- **Original gameplay preserved:** Game logic, physics, and input timing continue to run at their original cadence. This is not native 120 FPS gameplay.
- **Settings:** Enable **120 Hz Frame Generation (Experimental)** under **Settings → Display**. Changes take effect the next time the game starts. The option is disabled by default on new installations and upgrades, independently of the Vanilla, HD+, or Custom profile.
- **Cinematics:** Pre-rendered 30 FPS cinematics retain their original playback cadence instead of receiving additional interpolated frames.
- **Automatic fallback:** Frame generation can temporarily return to standard 60 FPS presentation when GPU performance is insufficient. V-Sync on a 60 Hz display also triggers fallback.

Frame generation is intended for displays running at 120 Hz or higher. It adds approximately 8.5 ms of display latency and may produce visual artifacts during fast motion or around moving HUD elements.

The feature has been tested primarily on an NVIDIA GeForce RTX 4070 SUPER with a 240 Hz display. Performance and compatibility on other GPUs, drivers, and display configurations have not been fully verified.

## Frame Pacing & Stability

- Improved 120 Hz frame pacing to reduce uneven intervals between original and generated frames.
- Fixed an issue where a temporary GPU performance spike could leave frame generation disabled for the rest of the game session.
- Improved frame-generation performance at higher rendering resolutions.
- Precompiled frame-generation shaders to avoid a noticeable compilation delay when starting the game.
- Improved handling of window resizing, minimizing, restoring, and returning to the game after switching applications.

These changes apply to the optional frame-generation mode. Standard 60 FPS presentation remains the default.

## Updating from v1.4.2

Close the game and Settings before updating.

**Installer:** Run `Rayman3HDRecompiled-1.5.0-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences, including your game profile, are preserved.

**Portable ZIP:** Extract `Rayman3HDRecompiled-1.5.0-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

Backing up your settings and profiles before updating is recommended.

The installer and portable edition require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.5.0-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.5.0-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.5.0.zip` | Corresponding LGPL library source code |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

## Additional Notes

- The game's original 60 FPS simulation remains unchanged. No new levels or gameplay mechanics are introduced.
- Experimental 120 Hz Frame Generation is available only on Windows with Direct3D 12. The experimental Linux pre-release remains at v1.1.0 and does not include this feature.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- Only one copy of the game can run at a time, including copies in different installation folders.
- RecompLauncher catalog installation and updates have not been separately verified with the v1.5.0 package. Local integration, setup, and upgrade checks passed.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
