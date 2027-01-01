#!/bin/bash
# Joins everything that check.sh compiled into one program for Apple processors, without a Mac and without Apple's SDK (r3hd-cross image).
#   link.sh SDK_SOURCES ZIG OUT GENERATED [LIBS]   after check.sh with the same folders; LIBS is the folder of libs.sh
# With LIBS the program is complete: SDL and MoltenVK as their projects publish them, CoreFoundation.tbd for the five names of Apple. MoltenVK is
# looked up when the program starts. Without LIBS those names stay open and are listed. The program cannot be started here.
set -e
S=$1 Z=$2 O=$3 G=$4 LIBS=${5:-} H=$(cd "$(dirname "$0")" && pwd); export ZIG_GLOBAL_CACHE_DIR="$O/cache" ZIG_LOCAL_CACHE_DIR="$O/cache"
cd "$O/build"
# Zig knows -march=armv8-a under another name; it is what the target has anyway
for t in cc c++; do printf '#!/bin/bash\na=(); for x in "$@"; do [[ $x == -march=armv8-a* ]] || a+=("$x"); done\nexec "%s" %s -target aarch64-macos.13.0 "${a[@]}"\n' "$Z/zig" $t > "$O/bin/$t"; done
# the third-party libraries that need nothing of Apple
libs=$(ninja -t targets all | grep -oE "^[^:]*\.a: CXX_STATIC|^[^:]*\.a: C_STATIC" | cut -d: -f1 | grep -v "librex" | sort -u)
objs=$(ninja -t targets all | grep -oE "^thirdparty/CMakeFiles/(mspack|ffmpeg|libav[a-z]*|imgui)\.dir/[^:]*\.o:" | tr -d :)
lgpl=$(printf '%s\n' $objs | grep -v "/imgui\.dir/")   # FFmpeg and libmspack: libraries of their own, which the owner can exchange (LGPL)
libs=$(printf '%s\n' $libs | grep -v "libav[a-z]*\.a\|libmspack\|libffmpeg" || true)
ninja -j "${JOBS:-3}" -k 0 $libs $objs > "$O/libs.log" 2>&1 || grep -E "error:|FAILED" "$O/libs.log" | sort | uniq -c | sort -rn | head -20
rm -rf "$O/src"; mkdir -p "$O/host"; cp -r "$G/../../src" "$O/src"
# the game's start files: macOS has no clock_nanosleep, and its thread name is a pointer
sed -i 's/static_cast<uint64_t>(pthread_self())/(uint64_t)pthread_self()/' "$O/src/r3hd_native120.h"
sed -i 's/clock_nanosleep(CLOCK_MONOTONIC, 0, &req, nullptr)/nanosleep(\&req, nullptr)/' "$O/src/m2_trace.cpp"
for f in "$O/src/main.cpp" "$O/src/m2_trace.cpp" "$O/src/r3hd_swirl.cpp" "$O/src/r3hd_music_splice.cpp" "$O/src/r3hd_enemy_outfits.cpp" "$H/../../linux/game/lma_banner.cpp" "$O/sdk/src/ui/rex_app.cpp" "$O"/sdk/src/ui/windowed_app_main_sdl.cpp "$O"/sdk/src/ui/windowed_app_main_posix.cpp; do
  [ -f "$f" ] || continue
  o="$O/host/$(basename "$f").o"; [ -s "$o" ] || "$O/bin/c++" -std=c++23 -O2 -w -DREX_PLATFORM_MAC=1 '-DREXGLUE_BUILD_CONFIG="Release"' -U__STRICT_ANSI__ -include float.h -isystem "$H/shims" -I"$O/src" -I"$G" -I"$G/../.." -I"$H/../../linux/compat" -I"$O/sdk/include" -I"$O/sdk/src" \
    -I"$S/thirdparty/simde" -I"$S/thirdparty/fmt/include" -I"$S/thirdparty/spdlog/include" -I"$S/thirdparty/imgui" -I"$S/thirdparty/sdl3/include" -I"$S/thirdparty/tomlplusplus/include" -I"$O/build/include" -c "$f" -o "$o" || { rm -f "$o"; echo "host: $f does not compile"; }
done
{ grep -v "/rexglue\.dir/\|/rexcodegen\.dir/\|codegen/" "$O/objects.txt"; printf '%s\n' $objs | grep "/imgui\.dir/"; ls "$O"/game/*.o "$O"/host/*.o; } | sort -u > "$O/link.txt"
how=(-Wl,-undefined,dynamic_lookup)
if [ -n "$LIBS" ]; then
  rm -rf "$O/frameworks"; mkdir -p "$O/frameworks/CoreFoundation.framework"; cp "$H/CoreFoundation.tbd" "$O/frameworks/CoreFoundation.framework/"
  cp -r "$LIBS/sdl/SDL3/SDL3.xcframework/macos-arm64_x86_64/SDL3.framework" "$O/frameworks/"
  how=(-F"$O/frameworks" -framework SDL3 -framework CoreFoundation -Wl,-rpath,@executable_path/../Frameworks)   # a name nobody has stops the link
fi
rm -rf "$O/dylibs"; mkdir -p "$O/dylibs"
"$O/bin/cc" -dynamiclib -install_name @rpath/libmspack.dylib -o "$O/dylibs/libmspack.dylib" $(printf '%s\n' $lgpl | grep "/mspack\.dir/") || exit 1
"$O/bin/cc" -dynamiclib -install_name @rpath/libffmpeg.dylib -o "$O/dylibs/libffmpeg.dylib" $(printf '%s\n' $lgpl | grep -v "/mspack\.dir/") || exit 1
how+=("$O/dylibs/libmspack.dylib" "$O/dylibs/libffmpeg.dylib" -Wl,-rpath,@executable_path/../lib)
"$O/bin/c++" -o "$O/r3hd-macos" @"$O/link.txt" $libs "${how[@]}" > "$O/link.log" 2>&1 || { tail -40 "$O/link.log" | cut -c1-300; exit 1; }
ls -la "$O/r3hd-macos"; file "$O/r3hd-macos"
llvm-nm-19 -u "$O/r3hd-macos" | awk '{print $NF}' | sort -u > "$O/open.txt"
tr -d "', " < "$Z/lib/libc/darwin/libSystem.tbd" | tr '[]' '\n\n' | grep -oE "_[A-Za-z0-9_$.]+" | sort -u > "$O/system.txt"
tr ',' '\n' < "$Z/lib/libc/darwin/libSystem.tbd" | grep -oE "_[A-Za-z0-9_\$.]+" | sort -u >> "$O/system.txt"; sort -u -o "$O/system.txt" "$O/system.txt"
[ -z "$LIBS" ] || { echo "MACOS_LINK COMPLETE"; llvm-otool-19 -L "$O/r3hd-macos"; exit 0; }
comm -23 "$O/open.txt" "$O/system.txt" > "$O/gaps.txt"
echo "left open: SDL $(grep -c '^_SDL_' "$O/gaps.txt"), Vulkan $(grep -c '^_vk' "$O/gaps.txt"), other:"; grep -v '^_SDL_\|^_vk' "$O/gaps.txt" | llvm-cxxfilt-19 | head -60
