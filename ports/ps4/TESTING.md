# Test build for SoftwareRat

**This branch has not been linked or started for a PS4 by anybody.** All PS4 sources compile (syntax only), and what can be
tested without a console passes. Your own earlier builds ran; this version has changes in saves, menus, renderer and build.
It is for testing only: not a release, not merged, and no package of it is handed out.

## 1. What changed since your pull request

- Every console user has a folder and save data of their own. Loading takes everything or nothing.
- The last picture pass gets a new descriptor set each time. Before, a set was rewritten while the chip could still read it.
- HD+ and Vanilla use the same settings table as every other system.
- The changes to the translated code are made by `prepare_ps4_tree.py`, which stops when a place is not found.
- Two parts that the pull request needed are written new: `patches/plume-ps4.patch` and `tools/make_shaders.py`. **They are
  the first suspects if something does not build or no picture comes.** Yours may be better; please send them.
- Removed: the trophy pack tools (one held a key), debug pictures and pixel logs. The achievements have their own list.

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

## 3. Test on the console

Copy your saves first. The log says `ps4-test1` as the renderer's version.

- [ ] **Start:** HD+, first level, right colours and brightness, no flicker. Then `R3HD_PROFILE=vanilla`.
- [ ] **V-Sync** on and off, five minutes each.
- [ ] **Saves:** save, quit, start again. A second console user starts empty. The first user still has everything.
- [ ] **Earlier saves:** take them over as the README says.
- [ ] **Interrupted save:** close the game from the PS button right after a save. The last complete save is there.
- [ ] **Pad:** prompts, how-to-play page, light bar with each power, speaker on and off, vibration.
- [ ] **Achievement:** message, list with L3 + R3, closed with Circle.
- [ ] **Album:** a new photo is visible at once and after a new start.
- [ ] **Rest mode** and back; then 30 minutes of play.

Please send: console model and firmware, the step where something went wrong, and `/data/R3HD/logs`. Look through the log
before you post it; it can hold your user name. **Please post no package, game file, key or file of Sony.**

## 4. Questions

1. Does the program start without `libc.prx` and `libSceFios2.prx` (`pack --no-modules`)?
2. Your kit patch names `openorbis-ps4.cmake`, which is in neither repository. Which file is it, and is it needed?
3. How did you build `libz.a`?
4. How did your build make Plume's PS4 window and the shader headers? They were not in the pull request.
5. Square and L2 copy the screen for the album on every press. Do you see a stutter there?
