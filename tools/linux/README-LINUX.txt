Rayman 3 HD Recompiled 1.8.0 - Linux portable edition (Experimental)
====================================================================

This is the native Linux port of Rayman 3 HD Recompiled 1.8.0 (Experimental).
No game files are included. Use your own legally obtained Xbox 360
Rayman 3 HD package (title ID 5841123F), without a title update.

Requirements
------------
- An x86-64-v2 capable CPU and a 64-bit Linux desktop, Wayland or X11.
- glibc 2.39 or newer; libstdc++ providing GLIBCXX_3.4.33 or newer (Ubuntu 24.04+,
  CachyOS, Arch, Fedora 40+, Debian 13+, SteamOS 3.6+).
- Vulkan 1.2+ drivers with the required device features, and desktop client
  libraries libX11.so.6, libX11-xcb.so.1, libxcb.so.1, libwayland-client.so.0.
  Use your distribution's graphics driver and Vulkan loader.
- Python 3.10 or newer. Tkinter is needed for graphical setup and Settings;
  --console uses the same setup/settings engine in a terminal.
- A working desktop audio service (PulseAudio or PipeWire's PulseAudio service).
- Approximately 2.3 GB for installation, plus space for caches and your mods.

Built against Ubuntu 24.04 (Noble); previous Linux RC1 was tested on CachyOS,
KDE Wayland and NVIDIA graphics.

First launch
------------
Extract the whole archive into a new writable folder. Open a terminal there:

  ./Settings.sh

Choose your supported Xbox 360 package (or verified extracted game-data folder),
then Vanilla, HD+ (Recommended) or Custom. The original package is only read.
Setup checks/extracts the data and offers application-menu entries. It finishes
without launching anything automatically. Choose Play or Open Settings yourself.
Starting with ./Play.sh performs the same first-run setup if needed.

Later starts:

  ./Play.sh       Start with saved settings and enabled mods.
  ./Settings.sh   Configure the game and manage mods.

No administrator access or development toolchain is needed. These commands use
system Python and desktop libraries; the package downloads nothing. In a file
manager, choose to execute the shell script rather than edit it.

Features and platform parity
----------------------------
- Native High-FPS rendering (60-360 FPS or Unlimited) with 60 Hz gameplay
  simulation, skeletal interpolation, and Vulkan Present-boundary pacing.
- Vulkan V-Sync (FIFO presentation) and discrete GPU auto-preference.
- Native internal resolution scaling: 720p (1x), 1080p (1.5x), 1440p (2x),
  2160p (3x), and Auto on Vulkan, plus automatic 16:10 display presentation.
- Optional image-based Frame Generation on Vulkan (60 -> 120 FPS and hybrid 2x
  up to 360 FPS, disabled by default; preserves original 30 FPS Bink movies and
  60 Hz simulation, with the same latency and motion-artifact trade-offs as Windows).
- High-resolution texture replacement mods (2x/4x/8x PNG/DDS) on Vulkan, using
  the same mod workflow, manifest format, and memory budget as Windows.
- Controller stick deadzones (left/right) and camera sensitivity, button prompts
  (Auto/Xbox/PlayStation), DualSense light bar and triggers (USB for speaker),
  subtitle background toggle, and F5 HUD toggle (scoreboard, Combo Meter, player
  and boss health bars).
- HD+ corrections (water layers, lit UV scroll, HD lighting, sky colors, texture
  orientation, power swirl, canister beam, lock-on color, Grand Minimus crown,
  and Combo Meter exit animation).
- Seamless music and sound loops (on in Vanilla and HD+; Custom can turn them off).
- PC Settings in Help & Options, or F4, changes most settings while the
  game runs. Normal Play suppresses SDK development overlays.

Known Windows-only features (not silently faked on Linux):
- Discord presence, the Windows save-history keeper, the 3D Level Viewer, and
  the PC Save Converter are Windows-only.
- Stored keyboard/controller mappings are preserved; the Linux Settings window
  does not yet include the Windows binding editor.

SteamOS and Steam Deck
----------------------
Because the Linux edition is fully portable and requires no root access or system
packages, it fits SteamOS's immutable filesystem:
1. Switch to Desktop Mode and extract the archive under a writable folder in
   your home directory (for example, ~/Games/Rayman3HDRecompiled-Linux).
2. Run ./Settings.sh once in Desktop Mode to verify/extract your Xbox 360 package
   and choose your preset (1x scale is native to the Steam Deck 1280x800 display).
3. In Steam, choose Games -> Add a Non-Steam Game to My Library and select
   Play.sh (or add it from Desktop Mode). No Proton compatibility layer is needed
   or recommended: this is a native Linux Vulkan executable.
4. In Gaming Mode, Steam Input and SDL3 controller mappings work directly, and
   Gamescope manages fullscreen presentation.
Note: SteamOS / Steam Deck runtime behavior has not yet been validated on
physical Steam Deck hardware.

Your files
----------
Everything portable stays beside Play.sh:
  settings.json             Preferences, presets and stored mappings
  profiles/<name>/user/     Saves and achievements
  mods/                    Installed data mods (including high-res texture packs)
  data/content/            Verified game data
  cache/, sessions/        Runtime caches, logs, and redacted support_report.txt
  installer.json, r3hd_home.json   Local setup state
  app/, bin/               Program files

Back up user files before updating. Extract a new release into a fresh folder
and complete setup; keep the previous copy until you have moved your chosen
profile/settings/mods deliberately. Do not merge old app/ or bin/ files into it.
There is no system installer/uninstaller. Application-menu entries can be added
or removed in Settings. Keep backups before removing an old portable folder.

Troubleshooting
---------------
- Animations may slow down while navigating the in-game pause menu (known issue).
- If setup rejects the package, check the original Xbox Live Arcade release/title
  ID and absence of a title update. Do not bypass the integrity check.
- If the GUI is unavailable, check Python/Tkinter or use ./Settings.sh --console.
- If desktop audio fails to initialize, the tested PulseAudio-compatible route is:

  SDL_AUDIO_DRIVER=pulseaudio ./Play.sh

- Logs and redacted support_report.txt are written under sessions/; review them
  for private information before sharing.

LGPL libraries and notices
-------------------------
bin/libffmpeg.so and bin/libmspack.so are replaceable LGPL libraries. The matching
source download is r3hd-lgpl-source-<version>-linux-x86_64.zip, distributed beside
this package. Build/replacement instructions are in app/licenses/LGPL-SOURCE.txt.
Keep that notice and the license texts. Other program files are integrity checked;
do not edit manifests to bypass verification.
See app/THIRD_PARTY_NOTICES.txt and the accompanying BUILDINFO.json for dependency
notices and exact binary/source/toolchain provenance.
