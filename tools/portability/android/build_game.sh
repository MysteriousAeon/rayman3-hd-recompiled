# The translated game for Android ARM64 as the library an app loads (r3hd-cross image). Never contains the game's data.
#   build_game.sh SDK_SOURCES NDK OUT GAME_CMAKE_FOLDER TREE     after build_sdk.sh with the same OUT
#   GAME_CMAKE_FOLDER is tools/linux/game; TREE the prepared private sources with tools/portability/arm64_fixes.py applied
set -e
S=$1 N=$2 O=$3 G=$4 TREE=$5
#   EMULATOR=1   a second build (OUT/game-emulator) for Google's emulator on a PC only: its ARM64 translator stops the program when a
#                store from a vector register meets a protected page, which a real processor reports. The game's 16-byte stores
#                become two from ordinary registers.
GAME=game
if [ -n "$EMULATOR" ]; then
  GAME=game-emulator
  [ -d "$O/tree-emulator" ] || cp -rl "$TREE" "$O/tree-emulator"
  P="$O/tree-emulator/generated/default/r3hd_pch.h"; cp "$TREE/generated/default/r3hd_pch.h" "$P.new"
  cat >> "$P.new" <<'H'
#include <simde/x86/sse4.1.h>
static inline void r3hd_store_halves(void* p, simde__m128i v) {
  uint64_t h[2];
  __builtin_memcpy(h, &v, 16);
  __asm__ volatile("str %0, [%2]\n str %1, [%2, #8]" : : "r"(h[0]), "r"(h[1]), "r"(p) : "memory");
}
#define simde_mm_store_si128(p, v) r3hd_store_halves((p), (v))
#define simde_mm_storeu_si128(p, v) r3hd_store_halves((p), (v))
#define simde_mm_store_ps(p, v) r3hd_store_halves((p), simde_mm_castps_si128(v))
#define simde_mm_storeu_ps(p, v) r3hd_store_halves((p), simde_mm_castps_si128(v))
H
  if cmp -s "$P.new" "$P"; then rm "$P.new"; else mv -f "$P.new" "$P"; fi
  TREE="$O/tree-emulator"
fi
cmake --install "$O/build" --prefix "$O/install" > "$O/install.log" 2>&1 || { tail -5 "$O/install.log"; exit 1; }
mkdir -p "$O/repo/tools/linux"; cp -r "$G" "$O/repo/tools/linux/"; cp -r "$(dirname "$G")/compat" "$O/repo/tools/linux/"
sed -i 's/^add_executable(r3hd /add_library(r3hd SHARED /' "$O/repo/tools/linux/game/CMakeLists.txt"
grep -q "add_library(r3hd SHARED" "$O/repo/tools/linux/game/CMakeLists.txt"
[ -f "$O/$GAME/build.ninja" ] || cmake -G Ninja -S "$O/repo/tools/linux/game" -B "$O/$GAME" -DCMAKE_TOOLCHAIN_FILE="$N/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-30 -DANDROID_STL=c++_shared -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$O/install" \
  -DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=BOTH -DR3HD_TREE="$TREE" -DR3HD_SDK_SOURCE="$S" > "$O/${GAME}_configure.log" 2>&1 || { tail -30 "$O/${GAME}_configure.log"; exit 1; }
cmake --build "$O/$GAME" --target r3hd -j "${JOBS:-3}" -- -k 0 > "$O/$GAME.log" 2>&1 && echo built || { grep "error:\|FAILED:" "$O/$GAME.log" | sort | uniq -c | sort -rn | head -40; exit 2; }
