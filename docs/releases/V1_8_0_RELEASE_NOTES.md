# Rayman 3 HD Recompiled — v1.8.0

This update adds **in-game PC Settings**, live settings changes, seamless music and sound loops, and expanded font support for translation mods. It also includes improvements to native high-FPS rendering, 16:10 presentation, and Frame Generation.

Windows and Linux remain available under the same release. Linux support remains experimental.

## Music & Audio

- **Audio decoding:** Fixed an issue that could cut off the end of decoded music segments and sound effects.
- **Seamless Music and Sound Loops:** Added an option to correct the gaps between consecutive music segments and at loop boundaries, without crossfading or adding delay. Enabled by default in both Vanilla and HD+.
- To retain the original Xbox 360 loop timing, select Custom and set **Seamless Music and Sound Loops** to **Off (as on Xbox 360)**. The audio decoding fix remains active in all profiles, and changes to the loop option take effect at the next level load.

## In-game PC Settings

- **PC Settings in Help & Options:** A new interface accessible from the main menu and pause menu, with keyboard, mouse, and controller navigation. Pressing **F4** opens the same interface.
- **Live settings:** Display mode, window size, V-Sync, frame rate limit, Frame Generation, most HD+ corrections, subtitles, HUD Toggle, keyboard and controller bindings, mouse options, supported button-prompt changes, DualSense effects, and Discord Rich Presence (Windows) can now be applied without restarting the game.
- **Application status:** PC Settings indicates whether a change has been applied, is pending, requires a restart, or could not be applied.
- **Settings synchronization:** When compatible changes are saved in the separate Settings application while the game runs, **Apply Changes from Launcher** lets you apply them to the current session.
- **Changes requiring a level load or restart:** Correct Grand Minimus's Crown and Seamless Music and Sound Loops take effect at the next level load. Rendering resolution, game language, Settings interface language, diagnostics, and mods require a restart.

The separate Settings application remains available for configuring the game before launch.

## Rendering & Display

- **Native high-FPS rendering:** Fixed a skeletal interpolation issue that could cause parts of some characters to stretch on intermediate frames above 60 FPS. Contributed by [Kerekkilb9](https://github.com/Kerekkilb9) ([#21](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/21)).
- **16:10 aspect ratio:** Corrected premature object culling near the upper and lower edges of the expanded vertical view. Contributed by [Kerekkilb9](https://github.com/Kerekkilb9) ([#22](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/22)), with additional integration fixes.
- Improved projection updates when switching between 16:9 and 16:10 during play.

## Frame Generation (Experimental)

- Improved recovery from V-Sync-related presentation delays that could previously leave Frame Generation disabled for the rest of the session.
- Frame Generation can now pause and retry after such delays. After three consecutive pauses, it stops until a display setting is changed or the game is restarted.
- PC Settings now displays whether Frame Generation is running, paused, or stopped.

## Translations & Modding

- **Expanded glyph support:** Translation mods can add characters missing from the original font, including characters used in Polish, Czech, Slovak, Hungarian, Romanian, Croatian, Baltic, and Nordic languages.
- **PlayStation prompt compatibility:** Compatible translation mods that modify the game's font can now be used with PlayStation button prompts without translation-specific exceptions. This has been tested with the released Turkish and Polish mods.
- **Live button prompts:** Auto detection also updates when controllers are connected. Button-prompt styles can be switched during play when the game was started with Auto or PlayStation prompts. Switching from an Xbox launch to PlayStation prompts requires a restart.
- If PlayStation prompts cannot be prepared for the current configuration, the game and PC Settings now consistently display Xbox prompts.

Existing compatible mods remain supported. Mods using expanded glyph support require `min_port_version` 1.8.0. Font atlas capacity remains limited, and right-to-left and joining scripts are not supported. See the [Modding Guide](https://github.com/MysteriousAeon/rayman3-hd-recompiled/blob/main/tools/installer/MODDING.md) for details.

## Updating

Close the game and Settings before updating.

**Windows installer:** Run `Rayman3HDRecompiled-1.8.0-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences are preserved.

**Windows portable ZIP:** Extract `Rayman3HDRecompiled-1.8.0-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

**Linux portable archive:** Extract `Rayman3HDRecompiled-1.8.0-linux-x86_64.tar.gz` to a new writable folder. Run `./Settings.sh` to configure the game, or `./Play.sh` to start it. See the included `app/README-LINUX.txt` for setup and migration instructions.

Backing up your settings and profiles before updating is recommended.

The installer and portable editions require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.8.0-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.8.0-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `Rayman3HDRecompiled-1.8.0-linux-x86_64.tar.gz` | Native Linux portable edition (experimental) |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.8.0.zip` | Corresponding LGPL library source code for Windows |
| `r3hd-lgpl-source-1.8.0-linux-x86_64.zip` | Corresponding LGPL library source code for Linux |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

## Additional Notes

- The music-loop improvements and 120 FPS Frame Generation with V-Sync have passed focused human testing during development. A brief gap may still occur when pausing or unpausing exactly at a music segment boundary.
- Native high-FPS rendering and Frame Generation remain experimental. Frame rate limits are maxima, not guaranteed results. Frame Generation can reduce GPU load at a given output rate, but adds latency and may introduce visual artifacts. Native rendering is recommended if your GPU can comfortably reach the desired frame rate.
- Opening PC Settings with F4 during gameplay does not pause the game. Changes to V-Sync, the frame rate limit, or Frame Generation may briefly interrupt presentation.
- The Linux build has passed automated build, packaging, and software Vulkan runtime tests. Native Linux desktop compatibility, physical Steam Deck hardware, and AMD RADV have not been separately verified for this release. Feedback from Linux users is welcome.
- Representative gameplay, rendering, audio, and installation scenarios have been tested. A separate full-game playthrough has not been completed for this release.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- Windows and Linux have separate corresponding-source archives with platform-specific library rebuild instructions.
- Only one copy of the game can run at a time on Windows, including copies in different installation folders.
- Local RecompLauncher compatibility checks passed. Installation and updates through the actual RecompLauncher application and compatibility with other third-party launchers have not been separately verified with this release.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
