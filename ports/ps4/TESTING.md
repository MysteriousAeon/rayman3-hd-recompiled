# Test build for SoftwareRat

It is for testing only: not a release, not merged, and no package of it is handed out.

**Reported by SoftwareRat, their own PS4** (`-DPS4_KIT_NETFS=OFF`, `SFO_ATTRIBUTE=0`). Everything here is their result; we have no PS4.

| | `a6f860e7` (`ps4-test3`), 2027-01-01 | `0df65b54` (`ps4-test2`), 2027-01-01 | `74eb5e22`, 2026-12-31 |
|---|---|---|---|
| Build | | clean, without any correction by hand | links after two corrections by hand |
| Native renderer, 1080p | | picture normal; 59.5 to 59.8 FPS, middle 16.68 to 16.69 ms, slowest 5 % 17.14 to 17.46 ms | 59.7 to 59.9 FPS; 432.3 MB graphics, 144.0 MB system memory |
| Saves | one of two users: "not stored completely", now with the place: `open .../RAY/RAY, error 2` | separate for each console user; the same message for one user | work |
| Pad, light bar, speaker, vibration | | work | speaker works |
| Prompts | **right on all pages: Back shows Circle** | Back shows Cross on two pages | |
| Album | photos count as damaged | a new photo is black | white |
| Square and L2 | | no stutter | |
| Rest mode | | works, 59.8 FPS afterwards | |
| Package without `sce_module` | | does not start on a real console (`CE-34878-0`) | |

The shader headers of these builds were SoftwareRat's own; `tools/make_shaders.py` of this branch has not been used on a console yet.

## 1. What changed since `a6f860e7` (the log says `ps4-test4`)

- **Album:** SoftwareRat found the cause. Their engine folder writes a save into a staging folder first and exchanges it when the
  game closes it (`tools/m20_save_commit.h`, as on our other systems). Our PS4 code only knew the direct way, so a photo never
  got its picture. It now gets it in the staging folder, **before** the exchange: if that fails, the former photo stays.
  The header is put into any engine folder by CMake, so **an engine folder of your own needs no change by hand**. The engine
  made by `ps4_build.py sources` has the staged way now, too; before, it deleted the old save first.
- **"Not stored completely":** error 2 was only the consequence. The folder for the save could not be made, and our code did not
  look at that error. Most likely the save data of this user is full: it has a fixed size, and it holds the photos of the first
  builds. The message now names the real error. When the save data cannot take a folder or file, it is made new and larger from the complete
  saves in `/data`. Before that, its content is copied to `/data/R3HD/users/<user>/container_copy`.
- Photos made by older builds have no picture in them and cannot be repaired. Please take a new one.

Your shader pack and your `fix.btf` can stay.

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

- [ ] **Album:** take a new photo. Is it right at once, and after a new start? The log says `[PS4-Photo] new photo: picture stored`.
- [ ] **Saves:** start with user `0x177B5155`, save once, start again. Is the save there? Please send all lines with `[PS4-SaveData]`.
- [ ] **The other user:** their saves are unchanged.
- [ ] **Interrupted save:** close the game from the PS button right after a save. The last complete save is there.

If there is time: the headers of `ps4_build.py shaders` instead of your own, `R3HD_PROFILE=vanilla`, and 30 minutes of play.

Please send: the step where something went wrong, and `/data/R3HD/logs`. Look through the log before you post it; it can hold your
user name. **Please post no package, game file, key or file of Sony.**
