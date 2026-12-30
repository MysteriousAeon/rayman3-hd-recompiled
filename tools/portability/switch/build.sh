#!/bin/bash
# The Switch study program, in the toolchain image, no network.   build.sh MERGED THIRDPARTY TREE REPO OUT [sdk|all]
#   MERGED      the merged runtime (merge.sh); only read          THIRDPARTY  the runtime's third-party sources (the ARM64 Linux copy); only read
#   TREE        the private translated game with the ARM64 corrections       OUT  copies and builds;  NVK=folder with lib/libvulkan.a (optional)
set -e
M=$1 T=$2 G=$3 R=$4 O=$5 PART=${6:-all} J=${JOBS:-3} H=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$O/new" "$O/sdk"
rm -rf "$O/new"; mkdir -p "$O/new/sdk"
tar -C "$M" --exclude=./.git -cf - . | tar -C "$O/new/sdk" -xf -
if [ ! -f "$O/sdk/thirdparty/.copied" ]; then mkdir -p "$O/sdk/thirdparty"; tar -C "$T" --exclude=./sdl3 --exclude=./CMakeLists.txt -cf - . | tar -C "$O/sdk/thirdparty" -xf -; touch "$O/sdk/thirdparty/.copied"; fi
python3 -B "$H/switch_fixes.py" "$O/new/sdk"
cp -r "$G/src" "$O/new/src"
for f in m2_trace.cpp r3hd_picture.h; do tr -d '\r' < "$R/tools/m2_host/$f" > "$O/new/src/$f"; done   # the private tree may be older than this repository
python3 -B "$H/switch_fixes.py" game "$O/new/src"
# a header that is new here can stand in front of one a precompiled header already holds
(cd "$O/new/sdk/switch_compat"; find . -type f) | while read -r f; do [ -f "$O/sdk/switch_compat/$f" ] || find "$O/build" -name "*.gch" -delete 2>/dev/null; done
# only files that differ are copied, so an unchanged file is not compiled again
(cd "$O/new"; find sdk src -type f) | while read -r f; do cmp -s "$O/new/$f" "$O/$f" || { mkdir -p "$O/$(dirname "$f")"; cp "$O/new/$f" "$O/$f"; }; done
grep -qx "REXGLUE_SWITCH_NVK_SDK:PATH=${NVK:-}" "$O/build/CMakeCache.txt" 2>/dev/null || rm -f "$O/build/build.ninja"   # with and without the driver
[ -f "$O/build/build.ninja" ] || cmake -S "$H/app" -B "$O/build" -G Ninja -DCMAKE_TOOLCHAIN_FILE="$H/switch-devkitA64.cmake" -DCMAKE_BUILD_TYPE=Release -DSDK="$O/sdk" -DTREE="$G" -DHOST_SRC="$O/src" -DREPO="$R" \
  -DREXGLUE_SWITCH_NVK_SDK="${NVK:-}" -DREXGLUE_BUILD_TESTS=OFF > "$O/configure.log" 2>&1 || { tail -25 "$O/configure.log"; rm -f "$O/build/build.ninja"; exit 1; }
[ "$PART" = sdk ] && TARGET="rexruntime rexgpu-xenos" || TARGET=r3hd
ninja -C "$O/build" -j "$J" -k 0 $TARGET > "$O/build.log" 2>&1 || { grep -E "error:|undefined reference|FAILED:" "$O/build.log" | sed 's/^.*sdk\/src/src/' | sort | uniq -c | sort -rn | head -${LINES_MAX:-60}; tail -1 "$O/build.log"; exit 2; }
ls -la "$O/build/" | grep r3hd
