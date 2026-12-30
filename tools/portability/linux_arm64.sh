# One command from prepared Linux sources to a private ARM64 study package (r3hd-cross image, no network).
#   linux_arm64.sh WORK REPO OUT NAME [all|sdk|game|package]
#   WORK  the work folder of a normal Linux build (tools/linux/r3hd_docker_linux.py): patched SDK, private translated sources; only read
#   REPO  this repository, for the files of the package; only read
#   OUT   receives a copy of the sources with arm64_fixes.py applied, the builds and r3hd-linux-arm64-NAME.tar.gz
# The package holds translated game code: private, never published. It contains no game data. It was never run on a real ARM64 computer.
set -e
W=$1 R=$2 O=$3 NAME=$4 PART=${5:-all} J=${JOBS:-3}; H=$(cd "$(dirname "$0")" && pwd)
git config --global --add safe.directory '*'; mkdir -p "$O/sdk/include/rex/ppc" "$O/sdk/thirdparty" "$O/game-src"
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(stat -c %Y "$W/external/rexglue-sdk/CMakeLists.txt")}  # the runtime names the time of its sources, not of the build
FLAGS="-march=armv8-a -ffile-prefix-map=$W=. -ffile-prefix-map=$O=. -ffile-prefix-map=$H=."
# Runs from glibc 2.35 and GCC 12's C++ library on (Ubuntu 22.04, Debian 12, Raspberry Pi OS 12), though built on Ubuntu 24.04: older_linux/
KEY=$(cat "$H"/older_linux/older_* "$H/aarch64-linux-gnu.cmake" <(echo "$FLAGS") | sha256sum | cut -c1-16)
if [ "$(cat "$O/.key" 2>/dev/null)" != "$KEY" ]; then
  rm -rf "$O/sdk-build" "$O/game" "$O/install"; mkdir -p "$O/older"
  arm=(--target=aarch64-linux-gnu --gcc-install-dir=/usr/lib/gcc-cross/aarch64-linux-gnu/13 -O2 -fPIC -march=armv8-a)
  clang++-19 "${arm[@]}" -std=c++23 -c "$H/older_linux/older_stdcxx.cpp" -o "$O/older/older_stdcxx.o"
  clang-19 "${arm[@]}" -fno-builtin -D_GNU_SOURCE -c "$H/older_linux/older_libc.c" -o "$O/older/older_libc.o"
  rm -f "$O/older/libr3hd_older.a"; llvm-ar-19 rcs "$O/older/libr3hd_older.a" "$O"/older/*.o; echo "$KEY" > "$O/.key"
fi
OLDER="$O/older/libr3hd_older.a -Wl,--exclude-libs,libr3hd_older.a"
common=(-G Ninja -DCMAKE_TOOLCHAIN_FILE="$H/aarch64-linux-gnu.cmake" "-DR3HD_LINK=$OLDER" -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON)  # the last: no trace of the build folder in the libraries
if [ "$PART" = all ] || [ "$PART" = sdk ]; then
  # tar keeps the times of the sources: an unchanged file is not compiled again
  tar -C "$W/external/rexglue-sdk" --exclude=./out --exclude=./include/rex/ppc/context.h --exclude=./thirdparty/CMakeLists.txt \
    --exclude=./src/core/filesystem_posix.cpp --exclude=./src/graphics/vulkan/pipeline_cache.cpp -cf - . | tar -C "$O/sdk" -xf -
  python3 "$H/arm64_fixes.py" sdk "$O/sdk" "$W/external/rexglue-sdk"
  [ -f "$O/sdk-build/build.ninja" ] || cmake -S "$O/sdk" -B "$O/sdk-build" -G "Ninja Multi-Config" "${common[@]:2}" -DCMAKE_CONFIGURATION_TYPES="Debug;Release;RelWithDebInfo" \
    -DCMAKE_INSTALL_PREFIX="$O/install" -DR3HD_FLAGS="$FLAGS" > "$O/sdk_configure.log" 2>&1 || { tail -30 "$O/sdk_configure.log"; exit 1; }
  cmake --build "$O/sdk-build" --config Release -j "$J" -- -k 0 > "$O/sdk.log" 2>&1 || { grep "error:\|FAILED:" "$O/sdk.log" | sort | uniq -c | head -30; exit 2; }
  cmake --install "$O/sdk-build" --config Release > "$O/install.log" 2>&1 || { tail -5 "$O/install.log"; exit 2; }
  echo "ARM64 runtime built"
fi
if [ "$PART" = all ] || [ "$PART" = game ]; then
  T=$W/private/lma/rex_lma; V=$(cat "$T/lma_manifest.json" "$H/arm64_fixes.py" | sha256sum | cut -c1-64)
  if [ "$(cat "$O/game-src/.version" 2>/dev/null)" != "$V" ]; then
    rm -rf "$O/game-src"; cp -a "$T" "$O/game-src"; python3 "$H/arm64_fixes.py" game "$O/game-src/generated/default"; echo "$V" > "$O/game-src/.version"
  fi
  [ -f "$O/game/build.ninja" ] || cmake -S "$W/tools/linux/game" -B "$O/game" "${common[@]}" -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$O/install" -DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=BOTH \
    -DR3HD_TREE="$O/game-src" -DR3HD_FLAGS="$FLAGS" > "$O/game_configure.log" 2>&1 || { tail -30 "$O/game_configure.log"; exit 1; }
  cmake --build "$O/game" --target r3hd -j "$J" -- -k 0 > "$O/game.log" 2>&1 || { grep "error:\|FAILED:\|undefined" "$O/game.log" | sort | uniq -c | head -30; exit 2; }
  echo "ARM64 game built"
fi
if [ "$PART" = all ] || [ "$PART" = package ]; then
  A=$O/r3hd-linux-arm64-$NAME.tar.gz; rm -f "$A" "$A".sha256 "$A".manifest.json
  python3 -B "$R/tools/linux/r3hd_linux_package.py" build --arch aarch64 --bin "$O/game" --lib "$O/install/lib" --out "$A" --development-id "$NAME" > "$O/package.json"
  python3 -B "$R/tools/linux/r3hd_linux_package.py" check "$A" > "$O/check.json"; cat "$A.sha256"
  python3 - "$A" <<'P'
import re, sys, tarfile
newest = {}
for m in (t := tarfile.open(sys.argv[1])):
    data = t.extractfile(m).read() if m.isfile() else b""
    if data[:4] == b"\x7fELF":
        for kind, v in re.findall(rb"(GLIBC|GLIBCXX)_([\d.]+)", data):
            v = tuple(map(int, v.decode().strip(".").split(".")))
            newest[kind.decode()] = max(newest.get(kind.decode(), (0,)), v)
print("needs", *(k + " " + ".".join(map(str, v)) for k, v in sorted(newest.items())))
sys.exit("newer than the systems this package is meant for" if newest["GLIBC"] > (2, 35) or newest["GLIBCXX"] > (3, 4, 30) else 0)
P
fi
