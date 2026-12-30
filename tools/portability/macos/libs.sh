#!/bin/bash
# The two libraries of the Mac build that only a Mac can compile, as their projects publish them: SDL (zlib licence) and MoltenVK (Apache 2.0).
#   libs.sh FOLDER       fetches, compares the SHA-256 that GitHub names for each file, unpacks into FOLDER/sdl and FOLDER/mvk. Needs 7-Zip.
set -euo pipefail
O=$1; mkdir -p "$O/dl"; cd "$O"
S7=$(command -v 7z || command -v 7zz || echo "/c/Program Files/7-Zip/7z.exe")
SDL=3.4.22 SDL_SUM=9f5e89a9280b25ed82fc74f647d56fc75e5aac10da3e79851db43c9725365231
MVK=1.4.2 MVK_SUM=f95765a6229cb7b915990a2890ce12ebe36a730b021545d3d52ae69ce4c4024e
[ -f "dl/SDL3-$SDL.dmg" ] || curl -sSfL --proto '=https' -o "dl/SDL3-$SDL.dmg" "https://github.com/libsdl-org/SDL/releases/download/release-$SDL/SDL3-$SDL.dmg"
[ -f dl/MoltenVK-macos.tar ] || curl -sSfL --proto '=https' -o dl/MoltenVK-macos.tar "https://github.com/KhronosGroup/MoltenVK/releases/download/v$MVK/MoltenVK-macos.tar"
printf '%s  %s\n' $SDL_SUM "dl/SDL3-$SDL.dmg" $MVK_SUM dl/MoltenVK-macos.tar | sha256sum -c
"$S7" x -y -osdl "dl/SDL3-$SDL.dmg" "SDL3/SDL3.xcframework/macos-arm64_x86_64/SDL3.framework" > /dev/null
mkdir -p mvk; tar --no-same-owner -xf dl/MoltenVK-macos.tar -C mvk MoltenVK/LICENSE MoltenVK/MoltenVK/dynamic/dylib/macOS
echo "LIBS OK"
