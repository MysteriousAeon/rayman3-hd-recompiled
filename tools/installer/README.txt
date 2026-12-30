Rayman 3 HD Recompiled 2.0.0
============================

Portable edition: use the top-level Play.cmd and Settings.cmd, and follow PORTABLE.txt
for first launch, requirements, updates, backups and removal. The Start menu, app\play.cmd,
app\settings.cmd, extras and Windows setup/uninstaller instructions below apply to the
installer edition only. Portable files and saves stay in the extracted folder.

Play:              Start menu "Rayman 3 HD Recompiled" (or app\r3hd_launcher.exe --play). Starts the game with your
                   saved settings.
Settings:          Start menu "Rayman 3 HD Recompiled - Settings" (or app\r3hd_launcher.exe).
                     Game profile   Vanilla = the Xbox 360 release with the fixes it needs on PC;
                                    HD+     = Vanilla plus fixes for visual mistakes of the Xbox 360 release;
                                    Custom  = pick each correction yourself.
                     Corrections    Combo Meter Animation: Vanilla Off, HD+ On, Custom On or Off.
                                    Texture Filtering (up to 16x), Edge Smoothing and the lighter "Saving..." box:
                                    original in Vanilla, corrected in HD+, your choice in Custom.
                     Display        window or fullscreen; rendering resolution (Auto, 720p, 1080p, 1440p, 2160p);
                                    Multisampling (4x MSAA) and Ultrawide View (Experimental, 21:9 to 32:9), both off by
                                    default.
                     Controls       keyboard keys (Modern or Original PC keys; any key can be changed). Hold Walk
                                    (Ctrl in Modern, Shift in Original PC) while moving to walk slowly.
                     Mods           turn installed mods on or off, change their order, install a mod .zip,
                                    open the Experimental 3D Level Viewer or the Classic / Advanced Editor.
                                    A texture mod may carry larger, sharper pictures (default D3D12
                                    renderer); it works like any other mod. Mods can also replace voices and movies.
                                    See MODDING.md.
Earlier saves:     Settings > Advanced > Earlier saves. The game keeps one save per player name and writes over it
                   at every level. Each one is also copied to save_history; this window brings one back. Today's
                   save is copied first, so you can go back to it. "PC save..." there takes in a save of the PC game of
                   2003, in the place of a player name's save the game has already.
Mod Workshop:      Start menu "Rayman 3 HD Recompiled - Mod Workshop", or Settings > Mods > Mod Workshop
                   (portable: Mod Workshop.cmd). Makes a mod with your own voices, sounds, music, films,
                   film subtitles, pictures and texts, checks it and puts it into the game. See MODDING.md.
Level editor:      Start menu "Rayman 3 HD Recompiled - Level Editor" (or app\r3hd_launcher.exe --level-editor;
                   portable: Level Editor.cmd) opens the Level Remix Editor. It changes existing levels. In the
                   intros (intro_10, intro_15, intro_20): move existing actors and route waypoints, reshape the
                   intro_20 start floor and add a FairyLight there. In 54 other levels: move the actors, and some
                   routes, that were seen to work. The result is exported as a mod. It does not create new
                   levels or maps; some actors are EXPERIMENTAL or LOCKED. No new achievements while such a mod is
                   on. See MODDING.md and Help in the editor.
                   Settings > Mods > Experimental 3D Level Viewer shows the same levels with their original
                   geometry and textures, with limited editing of supported objects, paths and terrain.
                     Advanced       Game Language (English, French, Spanish, Italian, German), Lower
                                    Resolution When Slow, Picture Scaling, Brightness,
                                    Mono Sound, Sound in the Background,
                                    Settings language, mouse cursor, save times, Discord Rich Presence,
                                    DualSense light bar and R2 resistance (Adaptive Trigger Strength 0-100 %,
                                    0 % = off), diagnostics.
                   Display, controls and advanced settings stay the same when you change the profile. Changes saved
                   here apply the next time the game starts. In a running game, PC Settings (Help & Options,
                   or F4) applies most changes at once. Nothing here changes your game files or saves.
Button icons:      under Game profile, choose Auto (default), Xbox or PlayStation. Auto identifies the primary
                   or sole controller at launch and when one is connected; unknown or ambiguous devices use Xbox.
                   This choice does not change controls, profiles, interface language or mods.
Turkish:           the Turkish translation is a mod. A Turkish setup installs and turns it on; to add it later, use
                   Settings > Mods > Install .zip and choose the file in the installation's extras\ folder. Turn it
                   off there to use a built-in game language. Turkish and current PT-BR translation mods
                   require Game Language = English. The portable ZIP has no bundled translation; install
                   the separate optional Turkish v1.0.1 ZIP through Settings > Mods if desired.
Subtitles:         a new game profile starts with the game's own Subtitles option off: switch it on once in the
                   game's Options (Audio). Subtitles for voiced lines during gameplay: Settings > Display >
                   Gameplay subtitles (on with HD+, off with Vanilla). Turned off under HD+, they stay off.
Command line:      app\play.cmd [options], e.g. app\play.cmd -Fullscreen -RenderScale 2. An option named here wins over
                   the saved settings for that launch. app\settings.cmd is a text-mode alternative to Settings.
Repair or update:  run the installer again and choose this folder. Your saves, settings and mods are kept.
Uninstall:         Windows Settings > Apps, or the uninstaller in this folder. Saves (profiles\), settings and mods
                   are kept unless you choose to delete them.
Problems:          the Settings window says what is missing and how to fix it. Each game session writes its
                   diagnostics to sessions\<date-time>\.
Making mods:       MODDING.md in this folder.

Folder layout
  app\        Settings, installer engine, configuration, Python runtime                    (installer-owned)
  bin\        r3hd.exe and its runtime libraries                                           (installer-owned)
  data\       the game files extracted from your package, verified file by file           (installer-owned)
  cache\      shader cache                                                                 (installer-owned)
  extras\     the Turkish translation (.zip), to add it later through Settings > Mods      (installer-owned)
  settings.json, profiles\ (saves), mods\, save_history\, sessions\ (diagnostics)         (yours: kept on uninstall)

Requirements: Windows 10 or 11 x64, the Microsoft Visual C++ Redistributable 2015-2022 (x64), a Direct3D 12 GPU,
about 2.3 GB of free space, and your own copy of Rayman 3 HD for Xbox 360 (Xbox Live Arcade release 0.0.0.1, no
title update), copied from your console's storage.

Third-party components and licences: THIRD_PARTY_NOTICES.txt and licenses\.
