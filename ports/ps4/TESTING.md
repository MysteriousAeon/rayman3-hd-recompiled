# Test build for SoftwareRat

It is for testing only: not a release, not merged, and no package of it is handed out.

**Reported by SoftwareRat for `74eb5e22`, 2026-12-31, their own PS4** (`-DPS4_KIT_NETFS=OFF`, `SFO_ATTRIBUTE=0`):

| | |
|---|---|
| Build | links; `check-oelf: segments OK`, after two corrections by hand |
| Native renderer | runs ("AMD Liverpool (PS4) (RADV BONAIRE)", Vulkan 1.3.335, 95 shaders) |
| Speed, 1080p | 59.7 to 59.9 FPS; middle 16.66 to 16.71 ms, slowest 5 % 17.32 to 18.41 ms; memory 432.3 MB graphics, 144.0 MB system |
| Compatible renderer | 59.8 to 60.0 in the game, 44 to 55 in heavy menus and changes of scene |
| Saves of the user, speaker | work |
| Album | black with the compatible renderer, white with the native one |

## 1. What changed since your pull request

- Every console user has a folder and save data of their own. Loading takes everything or nothing.
- The last picture pass gets a new descriptor set each time. Before, a set was rewritten while the chip could still read it.
- HD+ and Vanilla use the same settings table as every other system.
- The changes to the translated code are made by `prepare_ps4_tree.py`, which stops when a place is not found.
- Two parts that the pull request needed are written new: `patches/plume-ps4.patch` and `tools/make_shaders.py`.
- Removed: the trophy pack tools, debug pictures and pixel logs. The achievements have their own list.

### Since `74eb5e22` (the log says `ps4-test2`)

- **Headers:** CMake itself puts them into the engine folder, also when `ps4_build.py` is not used.
- **`_ZTH...`:** the two variables are declared `constinit`. The compiler then knows that they need no start-up function and does
  not ask for one. **Please remove your two empty functions.** They did no harm, but would hide a variable that really needs one.
- **Album, white picture:** the branch had your untiled, little-endian reading, but only for a photo that it recognized by its
  content. A photo without a picture is all zeros. It was not recognized, and a tiled picture is drawn white; this fits what you
  saw, but we cannot prove it from here. Every tiled 512 x 512 DXT1 picture of the menus is now read your way. Photos of your first
  run have no picture (compatible renderer), so they should be black now.
  **Only a new photo shows whether the picture is right.** The log has a line `album_capture` and a line `album_photo` for it.

Your shader pack of `74eb5e22` can stay.

## 2. Build

Everything else about the build is in [README.md](README.md). In short, on Linux, WSL 2 or macOS:

```bash
git clone --branch testing/ps4-integration https://github.com/MysteriousAeon/rayman3-hd-recompiled.git
cd rayman3-hd-recompiled
python3 ports/ps4/ps4_build.py check   --code CODE --game GAME --dxc DXC
python3 ports/ps4/ps4_build.py sources
python3 ports/ps4/ps4_build.py shaders --dxc DXC
python3 ports/ps4/ps4_build.py build   --code CODE
python3 ports/ps4/ps4_build.py data    --game GAME --dxc DXC
python3 ports/ps4/ps4_build.py pack    --modules MODULES
```

| | |
|---|---|
| `CODE` | translated code of a finished Windows build of v2.0.0 or this branch: `private/work/rex/generated/default`, with `sources.cmake` in it |
| `GAME` | your own extracted game folder, with `Default.xex` and `GAMEDATAbin`; it is only read |
| `DXC` | the file `dxc` of the DirectX Shader Compiler |
| `MODULES` | a folder with your own `libc.prx` and `libSceFios2.prx`; or `--no-modules` instead of the option |

Folders of tools in other places: `OPENORBIS`, `PSB`, `PS4_SYSROOT`, `PS4_MESA_BUILD`, `CLANG_VER`.

### Prerequisites

`check` tests each of these and names what is missing.

| Step | Needed |
|---|---|
| all | Python 3.10, git |
| `build` | LLVM 21 (`clang`, `clang++`, `ld.lld`, `llvm-ar`, `llvm-ranlib`, `llvm-strip`), CMake 3.25, Ninja, `glslangValidator` |
| `build` | OpenOrbis from PacBrew: `link.x`, `cmake/ps4.cmake`, `lib/libkernel_sys.so`, `create-fself` |
| `build` | made with ps4-kit `ac3a3b4b`: `libc++.a` (`prepare-sysroot.sh`, `build-libcxx.sh`), `libvulkan_radeon.a` (`gpu/build-mesa.sh`, Mesa 26.0.8) |
| `build` | `libz.a` for the PS4 in the same sysroot |
| `shaders`, `data` | DXC; Pillow 10.1 |
| `pack` | `create-gp4`, `PkgTool.Core` |

## 3. One session on the console

Everything that is still open, in one go. Copy your saves first. Nothing here is urgent.

**A. The normal package**

- [ ] **Clean build:** from a new clone, without your two corrections. Does it link and pass `create-fself`?
- [ ] **Album:** take a new photo with the native renderer. Is it right at once, and after a new start?
- [ ] **Picture:** HD+, first level: colours, brightness, no flicker. Then `R3HD_PROFILE=vanilla`.
- [ ] **V-Sync** on and off, five minutes each.
- [ ] **Saves:** a second console user starts empty; the first user still has everything.
- [ ] **Earlier saves:** take them over as the README says.
- [ ] **Interrupted save:** close the game from the PS button right after a save. The last complete save is there.
- [ ] **Pad:** prompts, how-to-play page, light bar with each power, speaker off, vibration.
- [ ] **Achievement:** message, list with L3 + R3, closed with Circle.
- [ ] **Square and L2** copy the screen for the album on every press. Do you see a stutter?
- [ ] **Rest mode** and back; then 30 minutes of play.

**B. The package without modules**, last: `pack --no-modules`. Does it start? If not, the first lines of the log are enough.

Please send: console model and firmware, the step where something went wrong, and `/data/R3HD/logs`. Look through the log
before you post it; it can hold your user name. **Please post no package, game file, key or file of Sony.**

## 4. Question

Did this build use `patches/plume-ps4.patch` and `tools/make_shaders.py` of the branch, or your own Plume and shader headers? If
yours differ, they are welcome in the pull request.
