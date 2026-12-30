# Collects the app's native libraries without their symbols (r3hd-cross image), after build_sdk.sh and build_game.sh.
#   libs.sh NDK OUT FOLDER
set -e
N=$1/toolchains/llvm/prebuilt/linux-x86_64; O=$2 F=$3; mkdir -p "$F"
for f in "$O/game/libr3hd.so" "$O/game/librexgpu-xenos.so" "$O"/sdk/out/android-arm64/{librexruntime,libffmpeg,libmspack}.so "$N/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so"; do
  "$N/bin/llvm-strip" --strip-unneeded "$f" -o "$F/$(basename "$f")"
done
