# Rayman 3 HD Recompiled v1.6.0

This Windows update introduces **native high-FPS rendering** with an adjustable frame rate limit from 60 to 360 FPS or Unlimited, and extends the optional **Frame Generation** to higher output rates. The original 60 FPS remains the default, and existing Frame Generation preferences are preserved during updates.

## Native High-FPS Rendering

- **Frame Rate Limit:** Added a slider in Settings with 1 FPS increments from 60 to 360 FPS, plus Unlimited. You can also enter an exact value. The same option is available in the in-game PC Settings panel (F4).
- **Engine-level interpolation:** At frame rates above 60 FPS, the game renders each frame itself, interpolating camera movement, object transforms, and skeletal animation between the original gameplay updates. This does not rely on image-based frame generation.
- **Original gameplay preserved:** Game logic, physics, and input retain their original nominal 60 Hz cadence. Higher frame rates do not increase gameplay speed.
- **Unlimited FPS:** Removes the configured frame rate cap. CPU usage in this mode has also been reduced by eliminating unnecessary busy-waiting.

Native high-FPS rendering is experimental. The frame rate you can achieve depends on your hardware, rendering resolution, and the scene. Some visual effects, including certain animated sprites and scrolling textures, retain their original 60 Hz cadence.

Thanks to [Serfrost](https://github.com/Serfrost) for the technical suggestions that helped guide the native high-FPS research.

## Experimental Frame Generation

- **Adjustable output rate:** Frame Generation now supports any integer frame rate limit from **120 to 360 FPS**. The game renders at half the selected target and generates intermediate frames. For example, a 165 FPS limit uses an 82.5 FPS native rendering target.
- **Settings:** Enable **Frame Generation (Experimental)** directly below **Frame Rate Limit**. The option remains disabled by default. Both settings take effect the next time the game starts.
- **V-Sync:** The original 120 Hz mode retains its V-Sync support. At output limits above 120 FPS, V-Sync is automatically disabled. Your saved V-Sync preference is restored when returning to a compatible mode.
- **Frame pacing and scene changes:** Improved pacing and handling of camera cuts to avoid generating intermediate frames between unrelated views.
- **Cinematics and fallback:** Pre-rendered 30 FPS cinematics retain their original playback cadence. Frame Generation can temporarily fall back to native presentation when GPU performance is insufficient and recover automatically.

### Native Rendering or Frame Generation?

| | Native high-FPS rendering | Frame Generation |
|---|---|---|
| Frames | All frames rendered by the game | One generated frame between rendered frames |
| Image quality | No image-based generation artifacts | Possible artifacts during fast motion or around HUD elements |
| Latency | No additional frame-generation delay | Additional display latency |
| GPU load | Generally higher at the same output rate | Can reduce rendering workload |
| V-Sync | Available | Available at 120 FPS; off above 120 FPS |

If your GPU can comfortably reach the desired frame rate, native rendering is recommended. Frame Generation is an optional alternative for reaching higher output rates or reducing GPU load. It still requires sufficient performance to sustain the native source rate.

## Controls & Settings

- **HUD Toggle (F5):** The former Score HUD toggle now also hides or shows player and boss health bars, in addition to the score and Combo Meter. The option remains disabled by default.
- Added hover tooltips to Settings for options whose descriptions are not displayed inline.
- Updated the English and Turkish Settings interfaces and the in-game PC Settings panel for the new frame rate controls.

## Reliability & Diagnostics

- **GPU selection:** The game now prefers the high-performance GPU on Windows when no explicit GPU preference is set. Windows per-application graphics preferences and explicit adapter choices are respected.
- **Crash diagnostics:** Improved diagnostic coverage for unexpected exits and added GPU selection, driver information, and recent errors to local support reports. Diagnostic information stays on your PC and is not uploaded automatically.

## Updating from v1.5.0

Close the game and Settings before updating.

**Installer:** Run `Rayman3HDRecompiled-1.6.0-windows-x64-setup.exe` and select your existing installation folder. Existing saves, mods, settings, and preferences, including your game profile, are preserved.

**Portable ZIP:** Extract `Rayman3HDRecompiled-1.6.0-windows-x64-portable.zip` to a new writable folder. Follow the included `PORTABLE.txt` instructions to move your settings, saves, and mods from the previous portable copy.

If Frame Generation was disabled in v1.5.0, the game continues to use the original 60 FPS. If it was enabled, the original 120 Hz Frame Generation mode and your V-Sync preference are preserved.

Backing up your settings and profiles before updating is recommended.

The installer and portable edition require your own supported Xbox 360 Rayman 3 HD package (title ID `5841123F`, without a title update). **No game files are included.**

## Downloads

| File | Description |
|---|---|
| `Rayman3HDRecompiled-1.6.0-windows-x64-setup.exe` | Windows installer (English / Türkçe) |
| `Rayman3HDRecompiled-1.6.0-windows-x64-portable.zip` | Windows portable edition, including RecompLauncher support |
| `rayman3hd-turkish-1.0.1.zip` | Optional standalone Turkish translation |
| `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` | Experimental converter for original PC saves |
| `r3hd-lgpl-source-1.6.0.zip` | Corresponding LGPL library source code |
| `SHA256SUMS.txt` | SHA-256 checksums for the release files |

## Additional Notes

- Native high-FPS rendering and Frame Generation have been tested primarily on an NVIDIA GeForce RTX 4070 SUPER with a 240 Hz display. Performance and compatibility on other GPUs, drivers, and display configurations have not been comprehensively verified.
- Frame rate limits are maxima, not guaranteed results. Pacing at 360 FPS is less consistent than at lower tested rates, and brief pacing irregularities may occur. Below 60 rendered FPS, gameplay can slow down as in earlier versions.
- Frame Generation may introduce visual artifacts and additional latency. End-to-end input latency and physical display output have not been comprehensively measured.
- The new automatic GPU selection behavior has not been separately verified on a hybrid-graphics laptop.
- Representative gameplay, save/load, and frame rate configurations have been tested. A separate full-game playthrough has not been completed for this release. No new levels or gameplay mechanics are introduced.
- This is a Windows release. Native high-FPS rendering and Frame Generation require Direct3D 12. The experimental Linux pre-release remains at v1.1.0 and does not include these changes.
- The optional Turkish translation remains at v1.0.1, and the experimental PC save converter remains at v1.2.0; their contents are unchanged.
- Only one copy of the game can run at a time, including copies in different installation folders.
- RecompLauncher catalog installation and updates have not been separately verified with the v1.6.0 package. Local integration, setup, and upgrade checks passed.

For installation instructions, additional known limitations, and source build information, see the [project README](https://github.com/MysteriousAeon/rayman3-hd-recompiled#readme).
