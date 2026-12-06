# Rayman 3 HD Recompiled v1.4.2

This Windows maintenance update makes **HD+ the default for new installations** and adds an option to open **Rayman Settings through RecompLauncher**. Existing game profiles are preserved during updates, and the standalone installer and portable ZIP remain available.

## HD+ by Default

- **New installations:** The Windows installer now preselects **HD+ (Recommended)**. New portable and RecompLauncher setups also start with HD+, including gameplay subtitles.
- **Vanilla and Custom:** Both profiles remain available in the installer and Settings. RecompLauncher Easy Setup offers an optional **Start with the Vanilla profile instead of HD+** choice for new installations.
- **Existing installations:** Updates, repairs, and repeated setup preserve your saved Vanilla, HD+, or Custom profile. Changing the default does not change your existing settings.

## RecompLauncher Improvements

- **Open Rayman Settings:** Under **When You Press Play**, select **Open Rayman Settings** to open the game's full Settings application instead of starting the game. You can save changes, close Settings without launching, or start the game from its Play button. **Start the game** remains the default choice.
- **Session tracking:** Improved supervision when launching the game from Settings, so RecompLauncher can follow the game session and receive its exit status without waiting for unrelated game processes.

## Updating from v1.4.1

Close the game and Settings before updating.

**Installer:** Run `Rayman3HDRecompiled-1.4.2-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences, including your game profile, are preserved.

**Portable ZIP:** Extract `Rayman3HDRecompiled-1.4.2-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

Backing up your settings and profiles before updating is recommended.

The installer and portable edition require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.4.2-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.4.2-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.4.2.zip` | Corresponding LGPL library source code |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

## Additional Notes

- The game and runtime binaries are unchanged from v1.4.1. The game continues to run at 60 FPS, with no new levels, gameplay mechanics, or game settings.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- Only one copy of the game can run at a time, including copies in different installation folders.
- RecompLauncher catalog installation and updates have not been separately verified with the v1.4.2 package. The new Settings option was tested in an isolated RecompLauncher installation.
- This is a Windows release. The experimental Linux pre-release remains at v1.1.0 and does not include these changes.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
