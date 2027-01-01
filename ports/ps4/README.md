# PlayStation 4 port

Rayman 3 HD Recompiled for a PS4 that runs homebrew. Written and tested on their own console by
[SoftwareRat](https://github.com/SoftwareRat) ([pull request 34](https://github.com/MysteriousAeon/rayman3-hd-recompiled/pull/34)),
then integrated here with changes. What to build and to test on the console, and the open questions: [TESTING.md](TESTING.md).

**State: experimental.** SoftwareRat has run three builds of this branch on their PS4, the last one on 2027-01-01 (`a6f860e7`): native
renderer at 1080p with about 60 FPS, separate saves, pad, speaker, prompts and rest mode work. The Album and the saves of one user did
not. Both are corrected, and not seen on a console yet: [TESTING.md](TESTING.md). This folder is source code only.
There is no package to download, and the project publishes none: a package holds code and data made from the game.
It contains no game file, no file of Sony, no key and no converted game shader.

## What it does

| | |
|---|---|
| Picture | The native renderer (Vulkan, Mesa RADV). HD+ and Vanilla use the same settings as every other system. |
| Controller | DualShock 4 with vibration, light bar and speaker. L3 + R3 opens and closes the achievement list; Circle closes it too. |
| Light bar | Follows the active power (green, red, blue, orange, yellow), otherwise the console's player colour. |
| Speaker | Some of the game's sounds, taken from the user's own files at run time. Off or on in the pause menu. |
| Prompts | PlayStation buttons, made on the user's computer from the user's own files by the step `data`. |
| V-Sync | Always on. |
| Language | The one of the console, if the game has it; otherwise English. |
| Achievements | The game's own twelve, with a message and a list of our own. They are not console trophies, and the project makes no trophy pack. |
| Album | Photos taken with the native renderer get their picture. Photos of earlier builds, or taken while the compatible renderer (Xenos) was active, have none and stay black. Corrected after the console test, not seen on a console yet. |

Leaderboards are left out of the two menus, because there is no server for them.

## Files on the console

| Path | |
|---|---|
| `/app0/game` or `/data/R3HD/game` | the user's own game folder |
| `/data/R3HD/users/<user>/profiles` | saves and settings of one console user while the game runs |
| `/data/R3HD/users/<user>/set_aside` | an earlier state that was replaced by a newer one; safe to delete by hand |
| `/data/R3HD/users/<user>/container_copy` | the save data as it was before it had to be made new; safe to delete by hand once the saves are right |
| `/data/R3HD/settings.txt` | optional lines `R3HD_NAME=value`; `R3HD_PROFILE=vanilla` for the original picture |
| `/data/R3HD/logs` | logs |

The saves are stored in the console's own save data of each user, so its backup functions work. Every console user has separate
saves. If the save data cannot be read, the game leaves it untouched, and nothing is stored until it can be read again. If it is
full, it is made new and larger from the complete saves in `/data`, after a copy of it.

Saves of the first builds in the shared folder `/data/R3HD/profiles` are not taken over automatically, since they could
belong to anybody. To keep them, copy the **content** of that folder to `/data/R3HD/users/<user>/profiles` and create an
empty file `/data/R3HD/users/<user>/pending_sync` before the first start.

## Build

You need your own copy of the game, a finished Windows build of this repository ([docs/BUILDING.md](../../docs/BUILDING.md)) for the
translated code, and a computer with Linux, WSL 2 or macOS. This command changes nothing and names everything that is missing:

```bash
python3 ports/ps4/ps4_build.py check
```

What it asks for:

1. **Tools of your system:** git, CMake, Ninja, glslangValidator, Python 3.10 with Pillow 10.1, clang/lld/llvm 21, and
   [DXC](https://github.com/microsoft/DirectXShaderCompiler).
2. **[OpenOrbis PS4 Toolchain](https://github.com/OpenOrbis/OpenOrbis-PS4-Toolchain)** as packaged by PacBrew, in
   `/opt/pacbrew/ps4/openorbis`. The plain OpenOrbis release lacks `cmake/ps4.cmake`. Without that file, the kit looks for
   `ps4-kit/toolchain/openorbis-ps4.cmake`. SoftwareRat's kit has one; the public ps4-kit does not, and neither does this
   repository. With PacBrew's package it is not needed.
3. **What [ps4-kit](https://github.com/iHaiDeeZ/ps4-kit) builds from source:** `toolchain/prepare-sysroot.sh`,
   `toolchain/build-libcxx.sh` and `gpu/build-mesa.sh` (Mesa 26.0.8 with RADV). zlib (`libz.a`) has to be in the same
   sysroot: `$PSB/sysroot/lib/libz.a` (`$PSB` is `~/ps4kit-build` if it is not set). In SoftwareRat's setup the sysroot build made
   it. The public kit has no step for it: there, build zlib yourself with `toolchain/ps4-kit-toolchain.cmake`. The step `sources` below puts the kit at its fixed commit into
   `private/work/ps4/ps4-kit`; run the three scripts from there.
4. **For the package:** `PkgTool.Core` and `create-gp4`. Many homebrew packages also carry `libc.prx` and `libSceFios2.prx`.
   The project does not supply, fetch or check them. SoftwareRat reports that a real console refuses to start a package
   without both (`CE-34878-0`), and that the OpenOrbis toolchain brings stand-ins with these names in `bin/data/modules`.
   Give the folder with `--modules`. `--no-modules` makes a package without them; it is only of use where nothing asks for them.

Then, in this order:

```bash
python3 ports/ps4/ps4_build.py sources    # open sources at the commits of pins.json, with our patches
python3 ports/ps4/ps4_build.py shaders --dxc /path/to/dxc
python3 ports/ps4/ps4_build.py build      # eboot.bin
python3 ports/ps4/ps4_build.py data --dxc /path/to/dxc
python3 ports/ps4/ps4_build.py pack --modules /path/to/modules
```

After an update of this repository run `data` again. An older shader pack is refused: the game then runs with the slower
compatible renderer, and the log says `fallback=xenos reason="shader_pack_recipe"`.

**With CMake directly:** configure `ports/ps4` with the options that `ps4_build.py build` prints. CMake then puts this
repository's headers (`rex/m24_event_trace.h`, `rex/g6p195_scene_history.h` and the others) into the engine folder `REXSDK_DIR` by
itself. Nothing has to be copied by hand, and no `_ZTH...` functions have to be added for `create-fself`.

Everything is made in `private/work/ps4`, which git ignores. The user's game folder is only read. The package is for the
user's own console and must not be passed on. The icon is the project's neutral symbol; `--icon` takes a picture of your own.

## Known limits

- The processor has no FMA instruction. Products and sums are rounded twice there and can differ in the last bit from the
  other systems.
- Message boxes of the Xbox are confirmed by themselves with their default button.
- Taking a photo copies the screen for the album, which costs time in that frame.

## Contents

| | |
|---|---|
| `src/` | program start, paths, settings, menu hooks. The other hooks are the common ones in `tools/m2_host/m2_trace.cpp`. |
| `patches/ps4_headers/` | saves, photos, light bar, speaker, achievements |
| `patches/sdk-r3hd-ps4.patch` | the engine, on top of the PS4 patch of MP3-PS4; with the staged saves of the other systems (`tools/m20_save_commit.h`) |
| `patches/ps4-kit.patch` | ps4-kit on macOS, and packaging without the sample's console files |
| `patches/plume-ps4.patch` | the PS4's screen in Plume, on top of `tools/portability/native_proto/plume_ports.patch` |
| `prepare_ps4_tree.py` | copies the translated code and changes it for the PS4 |
| `ps4_build.py`, `pins.json`, `tools/` | the build |

Test without a console: `python tools/g6p363_ps4_integration_regression.py` (the staged saves only on Linux).

## Credits and licences

- **SoftwareRat**: the port, all tests on a console, and the cause of the damaged album photos.
- **iHaiDeeZ / ShiroKlein**: [ps4-kit](https://github.com/iHaiDeeZ/ps4-kit) (MIT) and the PS4 support of the engine from
  [MP3-PS4](https://github.com/iHaiDeeZ/MP3-PS4), based on mp3-nx by VasilkovND. That repository is GPL-3.0; the engine
  patch that is fetched from it is BSD-3-Clause according to its `CREDITS.md` ("BSD-3-Clause in `sdk/`"). It is not copied
  into this repository, and nothing of the GPL-3.0 part is used.
- **nx-mod**: [rexglue-sdk-nx](https://github.com/nx-mod/rexglue-sdk-nx), the engine tree that both build on
  (BSD-3-Clause), itself from [ReXGlue](https://github.com/rexglue/rexglue-sdk) and Xenia (BSD-3-Clause).
- **Kerekkilb9**: the native renderer. **renderbag**: [Plume](https://github.com/renderbag/plume) (MIT).
- **Mesa** (MIT) and **OpenOrbis** (GPL-3.0 tools), which every user gets from their own sources.
