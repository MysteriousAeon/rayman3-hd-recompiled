# Test build for SoftwareRat

It is for testing only: not a release, not merged, and no package of it is handed out.

**Reported by SoftwareRat, their own PS4** (`-DPS4_KIT_NETFS=OFF`, `SFO_ATTRIBUTE=0`). Everything here is their result; we have no PS4.

| | `0df65b54` (`ps4-test2`), 2027-01-01 | `74eb5e22`, 2026-12-31 |
|---|---|---|
| Build | clean, without any correction by hand; `check-oelf: segments OK` | links after two corrections by hand |
| Native renderer, 1080p | picture normal; 59.5 to 59.8 FPS, middle 16.68 to 16.69 ms, slowest 5 % 17.14 to 17.46 ms | 59.7 to 59.9 FPS; 432.3 MB graphics, 144.0 MB system memory |
| Saves | separate for each console user; one user gets "not stored completely" again and again | work |
| Pad, light bar, speaker, vibration | work | speaker works |
| Prompts | right, but Back shows Cross on *Default Options* and *How to Play* | |
| Album | a new photo is black | white |
| Square and L2 | no stutter | |
| Rest mode | works, 59.8 FPS afterwards | |
| Package without `sce_module` | does not start on a real console (`CE-34878-0`) | |

The shader headers of both builds were SoftwareRat's own; `tools/make_shaders.py` of this branch has not been used on a console yet.

## 1. What changed since `0df65b54` (the log says `ps4-test3`)

- **Saves, "not stored completely":** the message now names the step, the file and the error number. The save data of this user still
  had the layout of your first builds. We kept that one and wrote the new one beside it, so for a moment everything was there
  twice, and save data cannot grow. That is our best explanation, not a proven one. The old layout is now moved, which needs no space.
- **Back prompt:** *How to Play* was already right in this branch, *Default Options* was not changed by it. Both now show Circle. It is
  drawn into the game folder by `ps4_build.py data`, so **run `data` again and copy its `game/GAMEDATAbin/fix.btf` to the
  console**. A file that was changed by other means before is not recognized: `data` needs the original game folder.
- **Album, black photos:** found. Your log showed a good picture (`mean_green=60`), but it was never written into the photo: the
  game puts a space in front of the name (` P_RAY150`) and our code looked for `P_` at the very beginning. The name is now
  recognized. The picture is also taken at the game's own photo moment (Cross, then "Yes") instead of at Square or L2, so it shows
  what you chose. Photos made by older builds stay black; please take a new one.
- V-Sync is always on, as you found. It is off the list.

Your shader pack can stay.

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
| `MODULES` | a folder with `libc.prx` and `libSceFios2.prx`; a real console needs both (README) |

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

Only what is still open. Copy your saves first. Nothing here is urgent.

- [ ] **Saves:** start with the user that had the message, save once. Is it gone? If not, please send the whole line.
- [ ] **Back prompt:** *Default Options* and both pages of *How to Play*.
- [ ] **Album:** take a new photo with the native renderer. Is it right at once, and after a new start?
- [ ] **Shaders:** once with the headers of `ps4_build.py shaders` instead of your own. Same picture?
- [ ] **Vanilla:** `R3HD_PROFILE=vanilla`, first level.
- [ ] **Interrupted save:** close the game from the PS button right after a save. The last complete save is there.
- [ ] **30 minutes** of play.

Please send: the step where something went wrong, and `/data/R3HD/logs`. Look through the log before you post it; it can hold your
user name. **Please post no package, game file, key or file of Sony.**
