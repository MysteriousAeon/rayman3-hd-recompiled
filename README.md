# Rayman 3 HD Recompiled

<a href="https://recomplauncher.com/game/rayman3-hd-recompiled"><img alt="Get it on RecompLauncher" src="https://recomplauncher.com/assets/press/launcher/badge-dark.svg" height="28"></a> <a href="https://decompbuddy.com/games/rayman-3-hd-rayman-3-hd-recompiled-xbox-360"><img alt="Listed on Decomp Buddy" src="https://decompbuddy.com/badge.svg" height="28"></a>

A native port of **Rayman 3 HD** for Xbox 360 to Windows and Linux, with experimental editions for Android and Nintendo Switch. The game's code has been statically recompiled to run directly on the device, without a console emulator.

Setup uses your own Xbox 360 game package. Windows offers an installer and a portable ZIP; Linux uses a portable archive. Android and Nintendo Switch are described in [their own section](#android-and-nintendo-switch-experimental). Linux, Android and Nintendo Switch support is experimental. Downloads are on the project's [Releases page](https://github.com/MysteriousAeon/rayman3-hd-recompiled/releases).

**No game files or converted game shaders are included.** You need your own, legally obtained copy of Rayman 3 HD for Xbox 360.

This is an independent fan project and is not affiliated with or endorsed by Ubisoft or Microsoft. Rayman 3 HD and related trademarks belong to their respective owners.

## Official Trailer

[Rayman 3 HD Recompiled - Official Trailer](https://youtu.be/OxQLvGyhB7s)

## Why this project exists

Rayman 3 was one of my favorite games growing up, and I wanted my wife to experience it too. I wanted her to be able to play it in Turkish, so I started working on a way to make that possible. What began as a personal project eventually grew into a native PC port of the Xbox 360 HD version.

## Features

- **Native Windows and Linux support:** Play the Xbox 360 HD version without running an emulator. Windows uses Direct3D 12; Linux uses Vulkan and remains experimental.
- **HD+ enhancements:** Optional fixes for lighting, sky colors, charge effects, power-up effects, lock-on colors, texture rendering, Grand Minimus’s crown, and Combo Meter animation, alongside Vanilla and, on Windows and Linux, Custom profiles.
- **Mouse and keyboard support:** Optional mouse camera and button controls, mouse-controlled Look Mode, two keyboard layouts, and customizable bindings.
- **Rendering resolution (Windows and Linux):** Choose 720p, native 1080p (1.5x), 1440p, or 2160p rendering, or leave resolution selection on Auto. The change applies while you play.
- **Texture filtering and anti-aliasing:** Anisotropic texture filtering up to 16x, corrected edge smoothing, and optional 4x MSAA.
- **Native high-FPS rendering (experimental):** Adjustable frame rate limit from 60 to 360 FPS in 1 FPS steps, or Unlimited, with engine-level interpolation of the camera, objects, and skeletal animation.
- **Frame Generation (experimental):** Optional motion-aware frame generation for output rates from 120 to 360 FPS, reducing the native rendering workload at a given output rate. Disabled by default.
- **16:10 aspect ratio support:** Automatically fills 16:10 displays and windows with an expanded vertical view of the game world, without stretching the HUD or pre-rendered movies.
- **Ultrawide view (experimental):** Shows more of the game world at the sides on screens from 21:9 to 32:9, without stretching the HUD, menus, or movies. Disabled by default.
- **In-game PC Settings:** Open PC Settings from Help & Options or press F4 to configure most settings without restarting the game.
- **Seamless music and sound loops:** Corrected audio decoding and loop timing, with seamless loops enabled by default in both Vanilla and HD+.
- **HUD Toggle:** Press F5 to hide or show supported HUD elements when the option is enabled.
- **Controller support:** Customizable controller button mapping, independent stick deadzones, camera sensitivity, and Xbox or PlayStation button prompts.
- **DualSense enhancements:** Dynamic lightbar colors, adjustable adaptive trigger resistance, and optional controller-speaker effects.
- **Built-in game languages:** English, French, Spanish, Italian, and German, using the original Xbox 360 HD game data.
- **Subtitle background customization:** Keep the original background, reduce its opacity, or remove it.
- **Turkish translation:** An optional localization covering game text, menus, subtitles, and achievement descriptions.
- **Achievements:** In-game achievement tracking and notifications, with Turkish text when the translation mod is enabled.
- **Discord Rich Presence:** Optional Discord activity integration.
- **Mod support:** Install and manage compatible texture, text, font, and subtitle mods through Settings, including higher-resolution texture replacements.
- **Mod Workshop (Windows and Linux):** Create, check, install and export mods for textures, texts, voices, sounds, music, movies and movie subtitles.
- **Level remix tools (experimental):** Explore existing levels in the Experimental 3D Level Viewer and make limited changes to supported objects, routes, and a small area of terrain, or use the Classic 2D editor.
- **Portable editions and Windows installer:** Set up the game using your own Xbox 360 package, with persistent settings and saves.

## Requirements

| Requirement | Windows | Linux (experimental) |
|---|---|---|
| System | Windows 10 or 11, 64-bit | 64-bit Linux, x86-64-v2 CPU; glibc 2.35+ (Ubuntu 22.04, Linux Mint 21, Debian 12, or newer) |
| Graphics | Direct3D 12 | Vulkan 1.2+ driver with the required device features; Wayland or X11 desktop |
| Dependencies | [Visual C++ Redistributable 2015–2022 (x64)](https://aka.ms/vs/17/release/vc_redist.x64.exe) for the installer; included in the portable ZIP | Python 3.10+ (including 3.15), Tkinter for the GUI, desktop X11/XCB and Wayland client libraries, and PulseAudio-compatible desktop audio |

Python/Tkinter and graphics/audio libraries come from your distribution; compiler tools are not needed to play. Earlier Linux builds were tested on CachyOS with KDE Wayland and NVIDIA graphics. The v2.0.0 Linux build has passed automated testing, but has not yet been separately tested on a native Linux desktop or Steam Deck.

Both platforms need (Android and Nintendo Switch: see [below](#android-and-nintendo-switch-experimental)):

- Approximately 2.3 GB of free disk space
- Your own Xbox 360 Rayman 3 HD package: the original Xbox Live Arcade release (title ID `5841123F`), **without a title update**, copied from your console's storage

## Android and Nintendo Switch (experimental)

These two editions are new in v2.0.0. A computer is not required for either of them. Both need the same Xbox 360 package as above. By default, a successful fresh setup selects the faster native Vulkan renderer, originally written by [Kerekkilb9](https://github.com/Kerekkilb9). The compatible (Xenos) renderer remains available as a fallback. Windows and Linux continue to use their existing renderers.

| | Android | Nintendo Switch |
|---|---|---|
| Download | `Rayman3HDRecompiled-<version>-android-arm64.apk` | `Rayman3HDRecompiled-<version>-switch-setup.zip` |
| System | ARM64, Android 11 or newer, Vulkan | A console that can start homebrew (Atmosphere 1.10 or newer) |
| Free space | About 2.5 GB | 4 GB on the console's memory card |
| Tested on | Samsung Galaxy S23 | First model (Erista); newer models are untested |

**Android:** Install the APK, open the app, and choose your game package or extracted folder. The app checks the game and then makes the graphics file of the native renderer from it, on the device. If that does not work, the game is still playable with the compatible renderer. You can also make the file on a supported Windows x64 or Linux x86-64 computer with `Rayman3HDRecompiled-<version>-android-graphics-setup.zip` and bring it in. The app's first page reports which renderer was used at the last start and why it fell back, if applicable. The game runs in landscape; setup follows the device orientation. The app can add a home-screen shortcut using the picture from your own game; the app-list icon remains the project's blue icon. Android offers Vanilla and HD+ profiles, adjustable touch controls and 720p, 1440p or 2160p internal rendering. Multisampling, Picture Scaling, Lower Resolution When Slow and Brightness currently affect only the compatible renderer.

**Nintendo Switch:** The setup always works in two steps. It prepares all files in a folder that you choose, and you copy that folder to the console in the way you prefer. The console's memory card can stay in the console.

1. Prepare the files, on **one** of these devices:
   - **Android:** Set up the Android app with your game first. Copy the `switch-setup.zip` to the device without unpacking it. In the app choose **Prepare the files for a Nintendo Switch**, then **First setup**, the archive, and a folder on the device, for example Documents (about 3 GB of free space).
   - **Windows:** Unpack the `switch-setup.zip`, start `Prepare Switch files.cmd`, choose your game and a folder, and press **First setup**.
   - **Linux x86-64:** The same with `sh prepare_switch_files.sh`. It needs Python 3.9 or newer with Tk (package `python3-tk`).
2. Copy the folder `switch` to the top of the console's memory card, for example over USB with Hekate (**Tools → USB Tools → SD Card**). If a folder `switch` is there already, let the two merge.

Preparing Switch files on macOS or Linux ARM64 is not supported. Use Windows x64, Linux x86-64 or the Android app instead.

Then start **Rayman 3 HD Recompiled** from the homebrew menu, opened by holding R while starting an installed game; the album does not give it enough memory. `README.txt` in the archive has the complete instructions in English and Turkish.

**Updating the Switch version:** Choose **Update** instead of **First setup**. It makes a small update folder without the game, `settings.txt` or saves, so yours stay when you copy it over.

**Switch settings:** The defaults use HD+ with 4x anisotropic filtering, edge smoothing disabled and ambient occlusion off. Internal resolution defaults to 720p in both handheld and docked modes. You do not need to change any settings to start playing. Optional settings are lines in `switch/r3hd/settings.txt`:

| Line | Effect | Without it |
|---|---|---|
| `R3HD_PLUME_HANDHELD_RES=900p` or `1080p` | Finer picture in handheld mode, fewer frames per second | 720p |
| `R3HD_PLUME_DOCKED_RES=900p` or `1080p` | The same when docked | 720p |
| `R3HD_PLUME_OSD=1` | Frames per second and resolution on the screen | Off |

An update never changes your `settings.txt`. If the numbers are on the screen after an update, your earlier file still has the last line; remove it.

**Switch performance:** The native renderer substantially improves performance compared with Xenos, including the menu slowdown seen during development. The console's stock clock speeds are supported, but demanding scenes can drop far below 30 FPS. In the particle-heavy Globox scene at the beginning of Clearleaf Forest, about 17 FPS was observed on a first-model console in handheld mode at stock clocks. Higher clock speeds can improve performance substantially, but overclocking is optional, is done outside this program, and is your own decision.

The graphics file contains parts of your game. It is for your own use only: do not share it. The same goes for the prepared `r3hd.nro`, because the setup puts the game's own picture into it for the homebrew menu. No download of this project contains game files or converted game shaders. Performance depends on the device and the scene; 60 FPS is not guaranteed.

**Known Switch issue:** Opening Achievements from the main menu can make the game stop responding. Avoid this menu for now; if it happens, close the game from the HOME Menu and restart it. Whether Android is affected has not been verified.

## Installation

Copy the game package from your Xbox 360 to your PC. It is the file located under `Content\0000000000000000\5841123F\000D0000\` on your console's storage.

### Windows installer

1. Download `Rayman3HDRecompiled-<version>-windows-x64-setup.exe` from the project's Releases page and run it. Administrator privileges are not required.
2. Select English or Türkçe, choose an installation folder, and provide your Xbox 360 game package. The installer validates the package against the supported release. Your original package is only read, never modified.
3. On the final page, select **Launch Rayman 3 HD Recompiled** to start the game, or **Open Settings** to configure it.

The game and Settings can also be launched from the Start menu or optional desktop shortcuts.

### Portable editions

A portable edition is available for both platforms. Extract the complete archive into a new writable folder:

| Platform | Download | Play | Settings |
|---|---|---|---|
| Windows | `Rayman3HDRecompiled-<version>-windows-x64-portable.zip` | `Play.cmd` | `Settings.cmd` |
| Linux (experimental) | `Rayman3HDRecompiled-<version>-linux-x86_64.tar.gz` | `./Play.sh` | `./Settings.sh` |

On Linux, run these commands in a terminal inside the extracted folder. On first launch, provide your supported Xbox 360 game package or verified extracted data and choose Vanilla, HD+ or Custom. Setup ends without starting the game automatically. Settings also provides optional Linux application-menu entries.

The portable edition keeps settings, profiles, saves, and mods inside its own folder. It does not automatically use another installation's profile.

Alternatively, the Windows portable edition can be set up and played through [RecompLauncher](https://recomplauncher.com/game/rayman3-hd-recompiled), a third-party launcher. Under **When You Press Play**, select **Open Rayman Settings** to open the full Settings application instead of starting the game. Select **Start the game** to return to direct launching.

The complete folder can be moved to another writable location. Back up your user data before updating; follow the included Windows `PORTABLE.txt` or Linux `app/README-LINUX.txt`. Keep an old copy until you have deliberately moved your chosen settings, saves and mods.

The Windows portable ZIP includes its required Visual C++ runtime libraries. A clean non-admin Windows installation has not yet been tested. On Linux, graphical setup and Settings need Tkinter; `./Settings.sh --console` offers terminal configuration if the GUI is unavailable.

### SteamOS and Steam Deck (experimental)

To try the native Linux edition on Steam Deck, extract the archive to a writable folder in Desktop Mode and run `./Settings.sh` to prepare the game data. Add `Play.sh` to Steam as a Non-Steam Game. The Linux edition does not require Proton; leave forced compatibility tools disabled for this entry.

These instructions are provided for users who wish to try the Linux build. v1.7.1 introduced fixes for a startup issue reported on Steam Deck when using native 1080p rendering, as well as an unintended RenderDoc overlay. The fixes have passed controlled testing, but Steam Deck hardware and Gaming Mode compatibility have not yet been verified for this release.

### Windows installer updates, repairs, and uninstalling

**Update or repair:** Run the setup again and select the same installation folder. Your saves, settings, and mods are preserved. If the installed game files are intact, you do not need to select the original package again.

**Uninstall:** Use Windows Settings → Apps or the uninstaller in the installation folder. Saves, settings, and mods are kept unless you explicitly choose to delete them.

### Settings language

Settings is available in English and Turkish. Use **Interface language / Arayüz dili** in the upper-right corner to change it.

A fresh installation follows the language selected during setup. Updates preserve your existing preference.

This setting changes only the Settings interface. The game's language is controlled separately through Game Language and any enabled translation mod.

**Türkçe kurulum rehberi:** [docs/KURULUM.md](docs/KURULUM.md)

### Game language

Under **Settings → Advanced → Game Language**, choose from the five languages included in the original Xbox 360 HD release:

- English
- French
- Spanish
- Italian
- German

The selected language applies to the game's text, subtitles, and available voice audio. It is saved independently of the Settings interface language and game profile, and takes effect the next time the game starts.

The Turkish, Brazilian Portuguese, and Polish translation mods currently replace English-language content. Select **English** as the game language when using any of these mods, and avoid enabling multiple language mods simultaneously.

French text, subtitles, and representative cinematic audio have been verified. Voice coverage throughout the full campaign has not yet been checked.

## Controls

Xbox-compatible controllers use the Xbox 360 button layout. The two keyboard layouts are listed below. Choose a layout and customize bindings under Settings → Controls; controller mappings are on the Controller tab. On Linux, controller buttons are chosen from lists instead of being pressed. The in-game PC Settings includes binding pages; their use on a native Linux desktop has not yet been verified.

| Action | Modern (default) | Original PC (2003) |
|---|---|---|
| Move | W A S D | Arrow keys |
| Walk (hold while moving) | Ctrl | Shift |
| Camera | Arrow keys | Numeric keypad; A / S / D also turn or lower the camera |
| Jump / helicopter | Space | C |
| Attack (hold to charge) | E | Space |
| Lock on / strafe | Shift | Ctrl |
| Pause | Enter or P | Esc |
| Roll / Back | Esc or Backspace | W or Backspace |
| Look Mode (hold) | R | X |
| Show Health Bar | 1 | V |
| Grimace | 3 | V |

**Walk** is an additional keyboard action in this port. The Xbox 360 version allows slower movement by gently tilting the analog stick. Holding Walk provides a similar option on the keyboard.

You can rebind Walk or leave it unassigned.

In Settings → Controls → Controller, capture a button (Windows) or choose it from a list (Linux) to reassign it. Digital buttons swap with digital buttons, triggers with triggers, and sticks with sticks. One map applies to physical controllers; keyboard bindings remain independent. Xbox-compatible controllers and native DualSense are supported, with physical DualSense Bluetooth acceptance recorded; other device configurations have limited testing. Guide / PS and the touchpad cannot be assigned. Existing saved keyboard choices take precedence over updated defaults.

### Stick deadzones and camera sensitivity

Under **Settings → Controls → Controller**, adjust the following options:

- **Left Stick Deadzone** and **Right Stick Deadzone:** Choose a value from 5% to 60% for each stick. The original game uses 30%. Increase the deadzone to help reduce stick drift, or lower it for an earlier response.
- **Camera Sensitivity:** Choose a value from 20% to 100% to slow down horizontal camera rotation during gameplay. At 100%, the camera retains its original speed. Menus and Look Mode are unchanged.

The default values preserve the original controller behavior. **Restore controller defaults** restores both deadzones to 30% and camera sensitivity to 100%, along with the default button mapping where available. Changes made in PC Settings apply immediately.

The original camera turns at a fixed speed once the stick passes its internal threshold. Lower sensitivity values reduce the effective turning rate rather than changing that speed directly, so slight stepping may be noticeable at lower settings. Physical-controller feel at reduced sensitivity has not yet been separately verified.

### Button prompts

**Controller button prompts**, below **Game profile** in Settings, chooses the button icons shown in the game:

- **Auto** (default): Identifies the primary or only controller when the game starts, and again when a controller is connected. Unknown or ambiguous controllers use Xbox icons.
- **Xbox** or **PlayStation:** Selects the corresponding set of button prompts.

Button prompts can also be switched while the game runs.

PlayStation prompts also work with compatible translation mods that change the game's font. If they cannot be prepared for the current mods, the game and PC Settings both show Xbox prompts.

### Mouse controls

Mouse controls are optional and disabled by default.

Under **Settings → Mouse**, you can configure:

- **Mouse Camera:** Move the camera with the mouse and adjust its sensitivity.
- **Mouse Buttons:** Use mouse buttons for supported gameplay actions, including attacking.

When Mouse Camera is enabled, the mouse also controls the camera in Look Mode.

Mouse input is limited to gameplay and does not interfere with menus, cinematics, or pause screens. Keyboard and controller controls remain available.

## In-game PC Settings

Open **PC Settings** from **Help & Options** in the main menu or pause menu, or press **F4**. The same interface supports keyboard, mouse, and controller navigation. Opening PC Settings with F4 during gameplay does not pause the game.

| When a change applies | Settings |
|---|---|
| Immediately | Display mode, window size, ultrawide view, rendering resolution, multisampling, V-Sync, frame rate limit, Frame Generation, most HD+ corrections, subtitles, HUD Toggle, compatible button-prompt changes, keyboard and controller bindings, mouse and DualSense options, Discord Rich Presence |
| At the next level load | Correct Grand Minimus's Crown, Seamless Music and Sound Loops |
| The next time the game starts | Game language, Settings interface language, diagnostics, and mods |

PC Settings indicates whether a change has been applied, is pending, requires a restart, or could not be applied. Changes to the rendering resolution, V-Sync, the frame rate limit, or Frame Generation may briefly interrupt presentation.

If you save changes in the separate Settings application while the game runs, **Apply Changes from Launcher** appears in PC Settings when supported changes are available. This applies compatible changes to the current session without restarting. Mod changes still require a restart.

### HUD Toggle (F5)

For cleaner screenshots and recordings, enable **Settings → Corrections → HUD Toggle (F5)**. Press **F5** during gameplay to hide or show the score, Combo Meter, and player and boss health bars. Gameplay and health values are unaffected. This option is disabled by default.

## Game profiles: Vanilla, HD+, and Custom (Windows and Linux)

Choose a profile under Settings → Game profile:

- **Vanilla:** Preserves the Xbox 360 release's original visual presentation, with compatibility fixes necessary for native PC execution and seamless music and sound loops.
- **HD+:** Enables additional visual corrections for issues inherited from the Xbox 360 HD release.
- **Custom:** Allows individual corrections to be enabled or disabled.

On Windows, fresh installations start with **HD+**. Vanilla and Custom remain available in the installer and Settings. RecompLauncher Easy Setup also offers an optional Vanilla selection. Updates, repairs, and repeated setup preserve an existing profile.

HD+ includes the following corrections:

| Correction | What it does |
|---|---|
| Combo Meter Animation | Adds a smooth closing animation instead of the original abrupt disappearance. |
| Separate texture coordinates for two-layer effects | Corrects texture coordinate handling for supported layered effects. |
| Correct HD Lighting Colors | Removes the unnatural pink tint in Hoodlum Headquarters and the Tower of the Leptys. |
| Correct Texture Orientation | Fixes upside-down textures on four Robo-Pirate statues in Hoodlum Headquarters and the incorrectly oriented body texture of the Ugly creatures in the Bog of Murk. |
| Correct Sky Colors | Restores the intended sky colors in Clearleaf Forest and the Bog of Murk. |
| Correct Charge Trail Colors | Restores the changing colors of Rayman's fist charge trail. |
| Restore Power-Up Spiral | Restores the original PC swirl around Rayman when a power-up starts. |
| Restore Power-Up Canister Colors | Restores the purple beam and the colored rings of power-up canisters. |
| Restore Out-of-Range Lock-On Color | Restores the blue color of the lock-on indicator for distant targets. |
| Correct Grand Minimus’s Crown | Prevents the back of Grand Minimus’s crown from showing through the front. |
| Correct Hoodlum Outfits | Lets each Hoodlum rifleman keep his own outfit instead of the one of the last rifleman drawn. |
| Texture Filtering (Anisotropic 16x) | Restores the smooth textures that the Xbox 360 release loses right after it starts. Floors and walls seen at an angle stay sharp. |
| Edge Smoothing (Corrected) | Corrects wrong values in the game's own edge smoothing, which did almost nothing above 720p. |
| Lighter Saving Box | Makes the black box behind the "Saving..." message more transparent. |

Individual corrections can be configured under **Settings → Corrections** when using Custom.

Existing Custom choices are preserved during updates. New corrections without a saved preference follow the base profile selected for Custom.

Changing the game profile does not reset display, control, or advanced settings.

### Music and sound loops

Audio decoding has been corrected to preserve the end of music segments and sound effects. **Seamless Music and Sound Loops** removes the short gaps introduced by the original loop timing and is enabled by default in both Vanilla and HD+.

To retain the original Xbox 360 loop timing, select Custom and set **Seamless Music and Sound Loops** to **Off (as on Xbox 360)** under Settings → Corrections. The audio decoding fix remains active in every profile. Changes to the loop setting take effect at the next level load.

### Rendering resolution

Under **Settings → Display → Rendering resolution**, choose **Auto** (default), **720p (1x, original)**, **1080p (1.5x)**, **1440p (2x)**, or **2160p (3x)**.

**1080p (1.5x)** renders the game natively at 1920x1080 on Windows with Direct3D 12 and on Linux with Vulkan. It is a manual option, available independently of the Vanilla, HD+, and Custom profiles.

Auto selects from the supported integer rendering scales using the same policy on Windows and Linux. For example, in fullscreen on a 1280x800 display, Auto selects 720p; on a 1920x1080 display, it selects 1440p. You can manually select 1080p for native 1080p rendering, or 720p if performance is poor.

A new resolution applies at once; the picture stops for a moment. If the graphics card has no room for it, the game keeps the previous resolution and PC Settings says so.

### Texture filtering and anti-aliasing

| Option | Where | What it changes |
|---|---|---|
| Texture Filtering | Corrections | How sharp ground and wall textures look at an angle: Off (as on Xbox 360), Trilinear, or Anisotropic 4x, 8x, 16x. No measurable performance cost on the test computer. It does not smooth outlines. |
| Edge Smoothing | Corrections | The game's own filter over the finished picture: Original, Corrected, or Off. Off is sharpest. |
| Multisampling (4x MSAA) | Display | Smooths the outlines of characters, scenery, leaves, and grass, and leaves textures and text sharp. It needs about 9 to 12 % more graphics time at 1440p and is disabled by default in every profile. |

### Aspect ratio

On 16:10 displays and windows, the game automatically expands the vertical field of view to fill the screen without geometrically stretching the game world. HUD elements, menus, and subtitles retain their proportions. Pre-rendered movies keep their original 16:9 aspect ratio with black bars above and below the picture.

Under **Settings → Display → Window size**, the windowed presets include 1280x800, 1920x1200, and 2560x1600. The rendering resolution setting remains independent of the window size; the internal rendering scales retain their original 16:9 base dimensions.

### Ultrawide view (experimental)

Enable **Settings → Display → Ultrawide View (Experimental)** to see more of the game world at the sides on screens from 21:9 to 32:9. The score, health bars, subtitles, and menus keep their shape and their usual places in the middle of the picture. Movies, painted menu pages, and loading screens stay at 16:9 with bars. The option is disabled by default and can be changed while you play. Without it, an ultrawide screen shows the 16:9 picture with bars.

The original camera work never showed the sides of the picture. A cutscene may show a character waiting, and in a few places the scenery ends there. Commando and 2D Madness stay at 16:9, and Racket Jump at 21:9, because their stages end there. The wider picture has more pixels and needs more graphics time; a lower rendering resolution compensates for that.

### Native High-FPS Rendering (Experimental)

In **Settings**, use **Frame Rate Limit** to choose any integer value from **60 FPS (Original)** to **360 FPS**, or **Unlimited**. Use the slider, arrow keys, or the numeric entry box to select an exact value. The same setting is available in PC Settings in the game.

With Frame Generation disabled, every frame is rendered by the game. At frame rates above 60 FPS, engine-level interpolation smooths camera movement, object transforms, and skeletal animation between the original gameplay updates. This does not use image-based frame generation.

- Game logic, physics, and input retain their original nominal 60 Hz cadence. Higher frame rates do not increase gameplay speed.
- Some visual effects, including certain animated sprites and scrolling textures, still update at the original cadence.
- The selected limit is a maximum, not a guaranteed frame rate. Higher limits increase rendering workload; Unlimited removes the configured frame rate cap. If the game cannot render at 60 FPS, gameplay may slow down as in earlier versions.

Native high-FPS rendering is experimental and available on Windows with Direct3D 12 and Linux with Vulkan. The original 60 FPS remains the default. The setting is independent of the selected game profile, and changes in PC Settings apply immediately.

### Frame Generation (Experimental)

Enable **Frame Generation (Experimental)** directly below **Frame Rate Limit** in Settings. The feature is available on Windows with Direct3D 12 and Linux with Vulkan.

With Frame Generation enabled, the limit offers any integer output rate from **120 to 360 FPS**. The game renders at half the selected target and generates an intermediate frame between consecutive rendered frames. For example:

| Frame Rate Limit | Native rendering target | Output target |
|---|---|---|
| 120 FPS | 60 FPS | 120 FPS |
| 144 FPS | 72 FPS | 144 FPS |
| 165 FPS | 82.5 FPS | 165 FPS |
| 240 FPS | 120 FPS | 240 FPS |

- At 120 FPS, the feature uses the Frame Generation mode introduced on Windows in v1.5.0.
- Game logic, physics, and input timing retain their original cadence. Frame Generation does not increase the simulation rate.
- Pre-rendered 30 FPS cinematics retain their original playback cadence.
- Frame Generation adds display latency and may produce visual artifacts during fast motion or around moving HUD elements. Native rendering avoids image-based generation artifacts and does not incur the extra generation delay.
- A high-refresh-rate display is recommended. The GPU must sustain the native source rate; Frame Generation can temporarily fall back to native rendering when GPU performance is insufficient and recover automatically.
- V-Sync is automatically disabled when Frame Generation is enabled above 120 FPS. Your previous V-Sync preference is restored when returning to a compatible mode.

If your GPU can comfortably reach the desired frame rate without Frame Generation, native rendering is recommended for image quality and latency. Frame Generation is an optional alternative that can reduce GPU load and help reach higher output rates.

Frame Generation is disabled by default on new installations. Users updating from v1.5.0 with Frame Generation already enabled retain their previous 120 Hz mode. The setting is independent of the selected game profile, and changes in PC Settings apply immediately. PC Settings shows whether Frame Generation is running, paused, or stopped. Disable Frame Generation and select 60 FPS to return to original presentation.

### V-Sync

**Settings → Display → V-Sync** synchronizes frame presentation with your display. It is off by default. Results depend on your graphics driver, display, and selected frame rate.

V-Sync is available with native rendering and the 120 FPS Frame Generation mode. At Frame Generation output limits above 120 FPS, V-Sync is automatically turned off and its control is disabled. Returning to 120 FPS or disabling Frame Generation restores your saved V-Sync preference. On Windows, as in v1.5.0, V-Sync on a 60 Hz display can cause the 120 FPS mode to fall back to standard presentation. Frame Generation can temporarily pause and retry following V-Sync-related delays. After three consecutive pauses, it stops until a display setting is changed or the game is restarted. PC Settings displays its current status.

### Subtitles

For cinematic subtitles, enable the original game's **Subtitles** setting under Options → Audio. This option starts disabled on a new game profile.

The separate **Gameplay subtitles** option under Settings → Display enables subtitles for voiced dialogue during gameplay.

Gameplay subtitles are on with HD+ on every platform and off with Vanilla. They change with the profile; if you turn them off under HD+, they stay off.

Under **Settings → Display → Subtitle background**, choose how the dark background behind gameplay, cutscene, and movie subtitles is displayed:

- **On (Original)** (default): Retains the original background.
- **Subtle (50%):** Reduces its opacity to 50%.
- **Off:** Removes the background while retaining the original subtitle lettering.

This option does not enable or disable subtitles themselves. It is independent of the selected game profile.

## Turkish translation / Türkçe yama

The game can be played in Turkish using the optional translation mod.

The Windows installer includes the translation:

- **Turkish setup:** Installs and enables the translation.
- **English setup:** Does not install the translation automatically, but includes its ZIP in the installation's `extras\` folder.
- **Adding the translation later:** Open Settings → Mods → Install .zip and choose `extras\rayman3hd-turkish-1.0.1.zip`.
- **Switching back to English:** Disable the translation under Settings → Mods.
- **Updating:** Your existing translation preference is preserved. A mod you disabled remains disabled, and one you removed is not automatically reinstalled.

On Linux, download `rayman3hd-turkish-1.0.1.zip` from the project's Releases page, install it through **Settings → Mods → Install .zip**, and enable it before starting the game.

The translation covers the game's menus, dialogue, subtitles, and achievement text. It has received additional human localization review and corrections.

For complete Turkish instructions, see the [Türkçe Yama guide](docs/turkce-yama.md).

## Community Translations

- **Brazilian Portuguese — [PINHATT](https://github.com/crispinhatt/Rayman3HD-Traducao-PTBR):** An independently maintained community translation for Rayman 3 HD Recompiled. Follow the author's installation instructions.
- **Polish — [Kerekkilb9](https://github.com/Kerekkilb9/Rayman3HD-pl):** An independently maintained community translation based on the original Polish PC localization, with additional translations for HD-exclusive content. Follow the author's installation instructions.

Since v2.0.0, mods can also replace voice lines and movies with your own recordings. See `MODDING.md` in the program folder. Such mods need v2.0.0 or newer.

The Brazilian Portuguese mod has passed target-data validation and limited runtime compatibility testing. The released Polish mod has also been tested with PlayStation prompts, but a full playthrough with the mod has not been completed.

Both translations require English as the game language. Only one language translation mod should be enabled at a time. Restart the game after changing language mods.

## DualSense enhancements

Native DualSense controllers can use additional features when supported by the connection and controller configuration:

- **Dynamic lightbar colors:** The lightbar changes according to the current game world and active power-up.
- **Adaptive R2 trigger:** Adds resistance to the R2 trigger during eligible gameplay.
- **Adjustable trigger strength:** Use Settings → Advanced → Adaptive Trigger Strength to choose a value from 0% to 100%.
- **Controller-speaker effects:** Plays selected power-up sounds through the DualSense's built-in speaker, with a separate volume control under Settings → Advanced.

The default adaptive trigger strength is 30%. Selecting 0% disables trigger resistance.

Controller-speaker effects require a USB connection and are disabled by default. Lightbar and adaptive trigger effects can be disabled independently.

These features require access to a supported physical DualSense. Steam Input or virtual controller configurations may prevent them from being available. Physical DualSense effects on the current Linux build have not yet been verified.

## Achievements and Discord

The port includes an in-game achievement interface. Achievement titles and descriptions can appear in Turkish when the translation mod is enabled.

**Discord Rich Presence** can display your game activity in Discord. It is enabled by default for new installations and can be disabled in Settings.

Neither feature requires Xbox Live connectivity. On Nintendo Switch, opening the Achievements menu can freeze the game (see the known issue above). Discord Rich Presence is a desktop feature.

## Mods

Settings → Mods lets you install compatible mods, enable or disable them, and change their priority.

Supported data modifications include:

- Textures, including compatible higher-resolution replacements
- Text and font glyphs, including letters that the original font lacks (left-to-right scripts without joining letters)
- Subtitles
- Voices, sound effects, music, and cinematics
- Level remixes made with the included level tools (Windows and Linux), which make limited changes to selected levels

Mods cannot currently replace game models, add new levels, or replace scripts or executable code.

Mods are checked against the supported game files to reduce the risk of applying incompatible data.

Mods that change gameplay, such as level remixes, are marked and explained in Settings → Mods. While one is enabled, **new achievements are not earned**. Enabling gameplay-changing mods does not automatically convert or delete your saves. As with other experimental mods, backing up important saves before use is recommended. Disable the mod to earn achievements again.

### High-resolution texture replacement

Compatible texture mods can replace supported original textures with larger PNG or DDS images on both Windows and Linux, without modifying the original game files. They use the existing installation and priority controls in Settings → Mods. The mod list shows the number of larger textures included in a mod.

The PC texture conversion tools can also retain higher-resolution images when converting compatible texture packs, with an original-size fallback. Existing texture mods remain supported. PC texture packs are not directly interchangeable with the Xbox 360 HD data; conversion and compatibility checks are still required.

Higher-resolution textures require additional graphics memory. Unsupported replacements or replacements that cannot be loaded within the available texture budget fall back to the original-size texture. Compatibility with every texture or existing PC texture pack has not been established.

### Translation and font mods

Translation mods can add supported characters missing from the original font, including characters used in Polish, Czech, Slovak, Hungarian, Romanian, Croatian, Baltic, and Nordic languages. PlayStation prompts now work with compatible modified font pages without requiring a translation-specific exception.

The available space in the original font atlas remains limited. Right-to-left and joining scripts are not supported. Mods using the expanded glyph support require `min_port_version` 1.8.0; existing compatible mods remain supported.

To create a compatible mod, use the Mod Workshop below or see [MODDING.md](tools/installer/MODDING.md), also included in the installed application's `app\` folder.

## Mod Workshop

The Mod Workshop is a window for making mods without a command line and without editing `mod.json`. It is included in the Windows and Linux releases, in English and Turkish. Open it with **Settings → Mods → Mod Workshop...**, from the Start menu, or with `Mod Workshop.cmd` in the portable folder.

| You can add | What you bring |
|---|---|
| Voices, sounds | WAV recordings, uncompressed 16-bit (voices mono), one at a time or a whole folder |
| A song | One recording; the Workshop cuts it into the pieces that the game's music uses |
| Pictures | PNG, in the original size or 2, 4 or 8 times as large |
| Texts | Single texts, or all texts of the game as one CSV table for a translation |
| Film subtitles | Edited in the window or as an `.srt` file |
| Films | Bink 1 files (`.bik`) only; MP4 and Bink 2 do not work |

**Your first mod:**

1. Press **New mod...** and enter a name. **Start with** can prepare a translation, voices, sounds or pictures.
2. Under **Add**, choose something of the game from the searchable list, then your own file for it. For a picture, save the game's own first, paint over it, and bring it back.
3. Press **Check**. It says whether the mod fits your game and marks the entries that need attention.
4. Press **Use in the game**. The mod is installed and enabled, and takes effect the next time the game starts. Press it again after every change.
5. Press **Save as .zip...** for a file that you can share. It holds only your own files.

For larger work, **Working folder...** makes a folder with tables, subtitle files and places for your recordings and pictures; **Bring in my files** then takes over everything that changed. **Undo** and **Redo** also work after the window was closed, and nothing of yours is deleted. Pictures, texts and subtitles that you save out of the game are for your own work: do not publish them.

**Limits:** The Workshop replaces existing content of these kinds. It cannot add or change models, animations, levels, scripts or program code, and it does not create the audio, pictures or films themselves. Changes are not visible in a running game. The space for sounds in each level is limited; **Check** says when it is exceeded.

## Experimental 3D Level Viewer and Level Remix Editor

The Windows and Linux releases include experimental tools for exploring and remixing the existing levels. Open them from **Settings → Mods**:

- **Experimental 3D Level Viewer:** Shows levels with their original geometry and textures, and you can fly through them. It is mainly for looking. The picture is approximate: sky, water, animation, lighting and the game's shaders are not reproduced, and objects that the game places while it runs may be missing or elsewhere.
- **Classic / Advanced Editor:** The top-down 2D Level Remix Editor. The Start menu's **Level Editor** shortcut and the portable edition's `Level Editor.cmd` open this editor.

What you can do depends on the entry that you choose under **Level**:

| Entry | What it offers |
|---|---|
| `VIEW ONLY` | Looking around, nothing else: such an entry cannot be edited, saved or exported |
| `actor remix` | Moving existing objects of that level by a few units, where a test showed that the game accepts it; some can also be turned or copied |
| `intro_10`, `intro_15`, `intro_20` | The most: existing objects, some routes, and in `intro_20` a small area of terrain |

To make a remix, choose a level, move something that is not locked, press **Validate**, then **Use in the game**, and start the game. **File → Export mod folder** makes a mod that you can share.

Please keep in mind:

- This is **not** a general-purpose level editor or map creator. You cannot build new levels, add new geometry, place objects freely, or change what objects do.
- The three intro segments (`intro_10`, `intro_15`, and `intro_20`) can be edited most. In 55 other level segments, only objects and routes that were seen to work in automated runs can be moved.
- Many objects cannot be moved, for example those positioned by the game's scripts. The editor marks them as locked.
- Edits labeled **experimental** have not been tested in the game. Their in-game behavior, including some route (waypoint) changes, may differ from what you expect.
- Terrain editing is limited to a small area of one level.
- The 3D viewer's editing interface is still rough. The Classic editor remains available for the same levels.
- Gameplay-changing mods prevent new achievements while enabled.

## Original PC saves (experimental converter)

Save files from the original Rayman 3: Hoodlum Havoc PC release (2003) cannot be copied into Rayman 3 HD Recompiled directly; the two games store their saves differently. The optional `Rayman3HDRecompiled-1.2.0-pc-save-converter.zip` on the release page converts a PC save (`.sav`) into an existing save slot of this port on Windows.

The same converter is part of the **Earlier Saves** window (Windows: **Settings → Advanced → Earlier saves**; Linux: **Settings → Earlier Saves**). Start a new game first and leave it, choose the player name there, then press **PC save...**. Today's save is copied into the list before it is replaced, so it can be brought back. The steps below are for the separate program.

The converter is experimental and has only been validated with a limited number of PC saves.

1. Back up your `profiles` folder (installed edition: `%LOCALAPPDATA%\Rayman3HDRecomp\profiles`; portable edition: `profiles` in the extracted folder).
2. Start the game, choose **New Game**, confirm a player name, then quit. The converter requires an existing save slot created by the game.
3. Extract the converter ZIP. If using the portable edition, place `R3SaveConverter.exe` in the extracted portable folder (the one containing `profiles`).
4. With the game closed, launch `R3SaveConverter.exe`, select your original PC `.sav` file, review the detected progress, and confirm the destination slot. The selected HD save slot will be replaced, but the converter creates a backup in `save_converter_backups` first. The original PC save is not modified.
5. Start the game, choose **Load**, and select the converted slot.

PC key bindings and option settings are not transferred, and progress towards some achievements starts again.

See the `README.md` included in the converter ZIP for command-line usage (Python 3.8 or newer), additional details, and known limitations.

## Troubleshooting

**The game package is rejected.** Only the supported original Xbox Live Arcade release, without a title update, is accepted. Other versions cannot be used interchangeably.

**Settings reports missing components.** Follow the message shown in Settings. On Windows, check the Visual C++ Redistributable or repair installation. On Linux, check Python/Tkinter and the desktop libraries listed above.

**Cutscene subtitles are missing.** Enable Subtitles in the original game's Options → Audio menu.

**Keyboard controls are different from expected.** Check Settings → Controls. Existing key bindings are preserved during upgrades.

**Performance is poor on a laptop with more than one GPU.** On Windows, the game prefers the high-performance GPU by default. To select a GPU manually, open Windows Settings → System → Display → Graphics, find or add `r3hd.exe`, click Options, and select the high-performance GPU. You can check the selected GPU in Task Manager or in the game's local support report.

**The game does not reach the selected frame rate.** The Frame Rate Limit is a maximum, not a guaranteed result. Try lowering the rendering resolution or selecting a sustainable frame rate. With Frame Generation enabled, the GPU must be able to sustain half the selected output rate. Frame Generation may temporarily fall back to native presentation.

**The Linux game closes unexpectedly when using 1080p.** Update to v1.7.1 or later, which addresses a startup failure reported on Steam Deck. If the problem persists, try **720p (1x, original)** under Settings → Display and include a support report when reporting the issue.

**The game closes unexpectedly.** Diagnostic files are stored under `sessions/<date-time>/` in the installation folder. Local `support_report.txt` files include information about the selected GPU, driver, rendering scale, and recent errors where available. Attach the report to your bug report if needed. Diagnostics remain local and are not uploaded automatically. Check the report before sharing: automatic redaction may not remove all personal information.

**Achievements are not unlocking.** A mod that changes gameplay, such as a level remix, is enabled. Disable it in Settings → Mods.

**The 3D Level Viewer does not open.** Check the message shown in Settings. The viewer uses OpenGL through your graphics driver. The Classic / Advanced Editor remains available.

**Reporting bugs:** Open an issue on the project's [Issues page](https://github.com/MysteriousAeon/rayman3-hd-recompiled/issues). Include the release version, Windows or Linux, installer or portable edition, graphics card, controller, and the steps that lead to the problem.

## Known limitations

- The game was completed from beginning to end during Windows human playtesting of v1.0.1. Automated regression and installation testing is also performed for subsequent releases, but a separate full playthrough of every release has not been completed.
- Hardware compatibility testing is limited. The port has been exercised on the developer's Windows 11 and CachyOS systems and in limited external testing; this does not establish compatibility with every GPU, driver, controller, or display configuration.
- **Linux support remains experimental.** The v2.0.0 Linux build has passed automated compilation, packaging, and software Vulkan runtime tests. Shared Vulkan rendering features have also been tested on an NVIDIA GeForce RTX 4070 SUPER under Windows. This does not verify native Linux graphics drivers, Wayland/X11 presentation, desktop audio, physical controllers, or Steam Deck Gaming Mode. Feedback from Linux users is welcome.
- **Android and Nintendo Switch remain experimental.** Representative gameplay on a Galaxy S23 and Erista Switch was tested, including Clearleaf Forest's sky, particles and lifecycle transitions. This does not establish full-game or all-device compatibility. Avoid the Achievements menu on Switch; Android has not been checked for this issue.
- The in-game binding pages have not yet been verified in a native Linux desktop session.
- Some visual differences and issues inherited from the Xbox 360 HD release remain. HD+ addresses several of these, including the Clearleaf sky, Bog of Murk clouds, and lighting colors in Hoodlum Headquarters and the Tower of the Leptys.
- A rare audio-initialization crash has been observed during testing. Its cause has not been established.
- Holding Walk while swimming may prevent forward movement. Release Walk to continue swimming.
- On earlier Linux builds, animations were observed to slow down while navigating the in-game pause menu. v2.0.0 reduces the processor use of the audio thread on Linux, but the slowdown itself has not been reproduced or retested on a native Linux desktop, so it may still occur.
- Changing Windows display scaling while Settings is open can leave a minor visual artifact. Reopening Settings resolves it.
- Pausing or unpausing at a music segment boundary may still produce a brief gap.
- Reduced controller camera sensitivity may introduce slight stepping, particularly at lower values. Subjective feel on a physical controller has not yet been separately verified.
- Ultrawide view, texture filtering, edge smoothing, MSAA, and the latest Frame Generation changes have been checked with automated image comparisons and measurements, not by eye. The ultrawide view has not been tested on a physical ultrawide screen.
- 16:10 support has passed representative menu, cinematic, and gameplay tests, but framing throughout the full campaign has not been reviewed.
- The level remix tools are experimental and change existing levels only; see the section above.
- The PC save converter is experimental and optional. It has been tested with a small number of PC saves; compatibility with every PC save is not established.
- Native 1080p (1.5x) rendering is available on Windows Direct3D 12 and Linux Vulkan. Some uncommon rendering operations are not yet supported at 1.5x; if encountered, the game stops rather than rendering them incorrectly. This mode has passed representative tests but has not been verified through a separate complete playthrough on either backend.
- Native high-FPS rendering and Frame Generation are experimental. They have been tested primarily on an NVIDIA GeForce RTX 4070 SUPER with a 240 Hz display on Windows, with additional automated Vulkan tests. Performance and behavior on lower-end or integrated GPUs, other graphics vendors, and other display configurations have not been comprehensively verified.
- High frame rate limits do not guarantee the selected frame rate. Pacing at 360 FPS is less consistent than at lower tested rates, and brief pacing irregularities may occur. Gameplay can slow down below 60 rendered FPS.
- Frame Generation is disabled by default and may introduce visual artifacts and additional latency. Above 120 FPS it requires V-Sync off. End-to-end input latency has not been comprehensively measured.
- The high-performance GPU preference has been verified on a single-GPU desktop; automatic selection behavior has not been separately verified on a hybrid-graphics laptop.

The HD+ Robo-Pirate statue texture correction has been checked in gameplay.

## Building from source

The repository contains the port's source code, tools, and configuration. Building locally requires your own supported Xbox 360 game package and the project's pinned toolchain.

The game-derived machine code is generated locally. Generated game translations and proprietary game assets are not included in the source repository.

See [docs/BUILDING.md](docs/BUILDING.md) and `tools/build_milestone8.bat` for the Windows build procedure. The Windows and Linux corresponding LGPL source archives include platform-specific library rebuild instructions.

External technical references used during development are described in [docs/PROVENANCE.md](docs/PROVENANCE.md).

## Acknowledgments and licences

Rayman 3 HD Recompiled builds upon the work of several open-source projects:

- [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk) (BSD-3-Clause), including code derived from [Xenia](https://xenia.jp).
- [XenonRecomp](https://github.com/hedge-dev/XenonRecomp) and [Unleashed Recompiled](https://github.com/hedge-dev/UnleashedRecomp), which served as references during development.
- FFmpeg (LGPL-2.1-or-later) and libmspack (LGPL-2.1), distributed as replaceable libraries with separate corresponding source archives for Windows and Linux.
- SDL 3, Dear ImGui, {fmt}, spdlog, xxHash, toml++, disruptorplus, DirectXShaderCompiler, CPython, and other dependencies.

Special thanks to the developers and contributors of these projects for making their work available to the community.

Thanks to [Serfrost](https://github.com/Serfrost) for the technical suggestions that helped guide the native high-FPS research.

Thanks to [Kerekkilb9](https://github.com/Kerekkilb9) for the native Vulkan renderer of the Android and Nintendo Switch editions; for the fixes to interpolated character animation, 16:10 object visibility, Linux processor use ([#23](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/23)), Python 3.15 compatibility ([#24](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/24)), larger textures in mods ([#27](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/27)), animation blending ([#29](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/29)), flicker above 60 FPS ([#30](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/30)), and Qualcomm Adreno graphics on Windows ([#32](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/32)), and for the Polish community translation.

For complete third-party acknowledgments and licensing information, see the [Windows notices](tools/installer/THIRD_PARTY_NOTICES.txt) or [Linux notices](tools/linux/THIRD_PARTY_NOTICES.txt) and the licence files included with the application.

The project's original source code is licensed under the [MIT licence](LICENSE). Third-party components retain their respective licences. The MIT licence does not cover the game, code translated from it or translations of its text; the Scope section of [LICENSE](LICENSE) lists these exclusions.

Rayman 3 HD and its associated intellectual property belong to their respective rights holders.

## Star History

<a href="https://www.star-history.com/?repos=mysteriousaeon%2Frayman3-hd-recompiled&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=mysteriousaeon/rayman3-hd-recompiled&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=mysteriousaeon/rayman3-hd-recompiled&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=mysteriousaeon/rayman3-hd-recompiled&type=date&legend=top-left" />
 </picture>
</a>
