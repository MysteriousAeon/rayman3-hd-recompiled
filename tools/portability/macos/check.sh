# Which parts of the runtime and of the translated game compile for Apple processors, without a Mac and without Apple's SDK (r3hd-cross image)?
#   check.sh SDK_SOURCES ZIG OUT [GENERATED]     SDK_SOURCES (with tools/portability/arm64_fixes.py applied) is only read
# SDL and MoltenVK are left out: they need Apple's frameworks. shims/ stands in for three headers of Apple. Zig's headers lose
# FLT_MAX and INFINITY when Apple's math.h comes before float.h, so float.h is read first. A part that compiles is no proof that it works; nothing is linked or started.
set -e
S=$1 Z=$2 O=$3 G=$4 H=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$O/bin"; export ZIG_GLOBAL_CACHE_DIR="$O/cache" ZIG_LOCAL_CACHE_DIR="$O/cache"
if [ ! -f "$O/sdk/.ready" ]; then
  rm -rf "$O/sdk"; mkdir -p "$O/sdk/thirdparty"
  for d in CMakeLists.txt cmake include src LICENSE resources tests; do [ -e "$S/$d" ] && cp -r "$S/$d" "$O/sdk/"; done
  for d in "$S"/thirdparty/*; do [ "$(basename "$d")" = CMakeLists.txt ] && cp "$d" "$O/sdk/thirdparty/" || ln -s "$d" "$O/sdk/thirdparty/"; done
  python3 - "$O/sdk/thirdparty/CMakeLists.txt" "$O/sdk/CMakeLists.txt" <<'P'
import sys
p = sys.argv[1]
s = open(p, "rb").read().decode()
for old, new in (("        add_subdirectory(moltenvk)\n", "        add_library(MoltenVK INTERFACE)\n        add_library(MoltenVK::MoltenVK ALIAS MoltenVK)\n"),
                 ("add_subdirectory(sdl3)\n", "add_library(SDL3-static INTERFACE)\nadd_library(SDL3::SDL3-static ALIAS SDL3-static)\nadd_library(SDL3::SDL3 ALIAS SDL3-static)\n"
                  "target_include_directories(SDL3-static INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/sdl3/include)\n")):
    assert s.count(old) == 1, old
    s = s.replace(old, new)
s += "\nset_target_properties(libavutil libavcodec PROPERTIES C_VISIBILITY_PRESET default)   # link.sh makes a library of its own of them\n"
open(p, "wb").write(s.encode())
p = sys.argv[2]     # nothing is installed, and the install rules ask for the libraries left out
s = open(p, "rb").read().decode()
old = "include(cmake/rexglue_install.cmake)"
assert s.count(old) == 1, old
open(p, "wb").write(s.replace(old, "").encode())
P
  python3 "$H/macos_fixes.py" apply "$O/sdk"
  touch "$O/sdk/.ready"
fi
[ -f "$O/build/build.ninja" ] || cmake -G Ninja -S "$O/sdk" -B "$O/build" -DCMAKE_TOOLCHAIN_FILE="$H/zig-macos.cmake" -DZIG="$Z" -DZIG_WRAPPERS="$O/bin" -DCMAKE_BUILD_TYPE=Release \
  -DREXGLUE_ENABLE_TRACY=OFF -DCMAKE_DISABLE_PRECOMPILE_HEADERS=ON -DCMAKE_C_FLAGS="-isystem $H/shims" -DCMAKE_CXX_FLAGS="-U__STRICT_ANSI__ -include float.h -isystem $H/shims" > "$O/configure.log" 2>&1 || { grep -A12 "CMake Error" "$O/configure.log" | head -40; exit 1; }
cd "$O/build"; ninja -t targets all | grep -oE "^(src|CMakeFiles)[^:]*\.o" | sort > "$O/objects.txt"
xargs -a "$O/objects.txt" ninja -j "${JOBS:-3}" -k 0 > "$O/build.log" 2>&1 || true
all=$(wc -l < "$O/objects.txt"); good=0; while read -r o; do [ -s "$o" ] && good=$((good + 1)) || echo "$o"; done < "$O/objects.txt" > "$O/missing.txt"
echo "runtime: $(( all - $(wc -l < "$O/missing.txt") )) of $all files compile"; sed 's#.*\.dir/##; s#\.o$##' "$O/missing.txt" | head -40
grep -hoE "(fatal error|error): .*" "$O/build.log" | sort | uniq -c | sort -rn | head -25
[ -z "$G" ] && exit 0
# the translated game: the same check, and the size of its code
mkdir -p "$O/game"; export O G S Z H
ls "$G"/*.cpp | xargs -P "${JOBS:-3}" -I{} sh -c '"$O/bin/c++" -std=c++23 -O2 -ffp-model=strict -fno-strict-aliasing -w -DREX_PLATFORM_MAC=1 -U__STRICT_ANSI__ -include float.h \
  -I"$G" -I"$G/../.." -I"$G/../../src" -I"$H/../../linux/compat" -I"$O/sdk/include" -I"$S/thirdparty/simde" -I"$S/thirdparty/fmt/include" -I"$S/thirdparty/spdlog/include" -I"$O/build/include" -c {} -o "$O/game/$(basename {}).o" 2> "$O/game/$(basename {}).txt"' || true
echo "game: $(find "$O/game" -name "*.o" -size +0 | wc -l) of $(ls "$G"/*.cpp | wc -l) files compile"
grep -hoE "error: .*" "$O"/game/*.txt | sort | uniq -c | sort -rn | head
