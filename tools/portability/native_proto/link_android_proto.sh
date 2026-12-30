#!/usr/bin/env bash
set -euo pipefail

cp /repo/tools/m2_host/r3hd_app.h /port/android/tree-emulator/src/r3hd_app.h
cp /repo/tools/m2_host/r3hd_picture.h /port/android/tree-emulator/src/r3hd_picture.h
cp /repo/tools/m2_host/m2_trace.cpp /port/android/tree-emulator/src/m2_trace.cpp
if [ -f /port/android/install/include/rex/r3hd_picture.h ]; then
  cp /repo/tools/m2_host/r3hd_picture.h /port/android/install/include/rex/r3hd_picture.h
fi
sed -i 's|"../native_renderer/src/app_bridge.h"|"app_bridge.h"|' /port/android/tree-emulator/src/r3hd_app.h

CM=/port/android/repo/tools/linux/game/CMakeLists.txt
if ! grep -q libnative_renderer_android "$CM"; then
  cat >> "$CM" <<'EOF'

# G6-P328 isolated Android native-renderer prototype
target_compile_definitions(r3hd PRIVATE R3HD_NATIVE_RENDERER=1)
target_include_directories(r3hd PRIVATE /repo/tools/native_renderer/src)
target_link_libraries(r3hd PRIVATE -Wl,--whole-archive /proto/build_android_nr/libnative_renderer_android.a -Wl,--no-whole-archive android)
EOF
fi

ninja -C /port/android/game-emulator -j 4 r3hd

N=/port/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin
mkdir -p /proto/libs_android_emu
for f in \
  /port/android/game-emulator/libr3hd.so \
  /port/android/game-emulator/librexgpu-xenos.so \
  /port/android/sdk/out/android-arm64/librexruntime.so \
  /port/android/sdk/out/android-arm64/libffmpeg.so \
  /port/android/sdk/out/android-arm64/libmspack.so \
  /port/ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so; do
  "$N/llvm-strip" --strip-unneeded "$f" -o "/proto/libs_android_emu/$(basename "$f")"
done
ls -lh /proto/libs_android_emu
echo ANDROID_NATIVE_EMU_LINK_OK

# Also link real-device Galaxy S23 binary (/port/android/game -> /proto/libs_android_device)
cp /repo/tools/m2_host/r3hd_app.h /port/arm64/game-src/src/r3hd_app.h
cp /repo/tools/m2_host/r3hd_picture.h /port/arm64/game-src/src/r3hd_picture.h
cp /repo/tools/m2_host/m2_trace.cpp /port/arm64/game-src/src/m2_trace.cpp
sed -i 's|"../native_renderer/src/app_bridge.h"|"app_bridge.h"|' /port/arm64/game-src/src/r3hd_app.h
ninja -C /port/android/game -j 4 r3hd

mkdir -p /proto/libs_android_device
for f in \
  /port/android/game/libr3hd.so \
  /port/android/game/librexgpu-xenos.so \
  /port/android/sdk/out/android-arm64/librexruntime.so \
  /port/android/sdk/out/android-arm64/libffmpeg.so \
  /port/android/sdk/out/android-arm64/libmspack.so \
  /port/ndk/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so; do
  "$N/llvm-strip" --strip-unneeded "$f" -o "/proto/libs_android_device/$(basename "$f")"
done
ls -lh /proto/libs_android_device
echo ANDROID_NATIVE_LINK_OK
