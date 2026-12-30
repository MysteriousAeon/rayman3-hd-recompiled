#!/bin/bash
# Which files of the runtime and of the translated game does the open-source homebrew toolchain for the Switch compile unchanged?
# Image: devkitpro/devkita64 (GCC, newlib, libnx; no material of Nintendo). Nothing is linked, packed or started.
#   check.sh SDK_SOURCES GENERATED OUT       BUILD=the ARM64 Linux build of the SDK (tools/portability/linux_arm64.sh); all only read
# shims/ holds declarations for the few headers that stop nearly every file; each names what a port must write instead.
# The runtime is compiled as if the Switch were Linux, so what fails is the list of what a Switch port has to write.
set -u
S=$1 G=$2 O=$3 H=$(cd "$(dirname "$0")" && pwd); export PATH=$PATH:/opt/devkitpro/devkitA64/bin
mkdir -p "$O/rt" "$O/game"
T="$S/thirdparty"
export FLAGS="-march=armv8-a+crc+crypto -mtune=cortex-a57 -mtp=soft -fPIE -ffunction-sections -fdata-sections -D__SWITCH__ -D_GNU_SOURCE -std=gnu++23 -O2 -frounding-math -fno-strict-aliasing -w \
 -DVULKAN_HPP_ENABLE_DYNAMIC_LOADER_TOOL=0 -D__TM_GMTOFF=tm_gmtoff -D__TM_ZONE=tm_zone -DREXGLUE_BUILD_CONFIG=__FILE__ \
 -I$H/shims -I/opt/devkitpro/libnx/include -I$S/include -I$S/src -I$T/fmt/include -I$T/simde -I$T/simde/simde -I$T/spdlog/include -I$T/utfcpp/source -I$T/tomlplusplus/include -I$T/imgui -I$T/stb \
 -I$T/sdl3/include -I$T/xxHash -I$T/vulkan-headers/include -I$T/vulkan-memory-allocator/include -I$T/renderdoc -I$T/spirv-headers/include -I$T/glslang -I$T/spirv-tools/include -I$T/FFmpeg -I$T/libmspack/libmspack/mspack \
 -I$T -I$T/cli11/include -I$T/inja/third_party/include -I$T/inja/include -I$T/o1heap/o1heap -I$T/disruptorplus/include -I$T/tiny-aes-c -I${BUILD:-$S/build}/include"
one() { o=$2/$(echo "$1" | tr '/' '_').o; timeout 300 aarch64-none-elf-g++ $FLAGS $3 -c "$1" -o "$o" 2> "$o.txt" && rm -f "$o.txt"; }
export -f one
# exactly the runtime's own files that the ARM64 Linux build compiles
grep -ohE "$S/src/[^ ]*\.cpp" "${BUILD:-$S/build}"/CMakeFiles/impl-Release.ninja | grep -v /codegen/ | sort -u > "$O/rt.txt"
[ -s "$O/rt.txt" ] || { echo "no list of files: set BUILD to the ARM64 build folder"; exit 1; }
ls "$G"/*.cpp | sort > "$O/game.txt"
[ "${ONLY:-}" = game ] || xargs -a "$O/rt.txt" -P "${JOBS:-3}" -I{} bash -c "one {} $O/rt '-D__gnu_linux__ -DREX_HAS_VULKAN=1 -DSPDLOG_FMT_EXTERNAL'"
[ "${ONLY:-}" = rt ] || xargs -a "$O/game.txt" -P "${JOBS:-3}" -I{} bash -c "one {} $O/game '-include $H/shims/gcc_names.h -D__gnu_linux__ -I$G -I$G/../.. -I$G/../../src -I$H/../../linux/compat'"
for p in rt game; do
  echo "$p: $(find "$O/$p" -name '*.o' | wc -l) of $(wc -l < "$O/$p.txt") files compile"
  grep -hE "error:" "$O/$p"/*.txt 2>/dev/null | sed 's/.*error: //' | cut -c1-110 | sort | uniq -c | sort -rn | head -25
done
[ -n "$(ls "$O/game"/*.o 2>/dev/null)" ] && aarch64-none-elf-size -t "$O"/game/*.o | tail -1
