#!/usr/bin/env bash
# The DirectX Shader Compiler as an Android ARM64 program (G6-P340), from the same source commit as the pinned desktop files of
# config/native_renderer/shader_pack.json. Runs in r3hd-cross:24.04; /dxc = a volume of its own, /port = the NDK (read only).
# Changes nothing of the renderer's build. Out: /proto/dxc_android/{libdxc.so,libdxcompiler.so} (names Android unpacks from an APK).
set -euo pipefail
ABI="${1:-arm64-v8a}"
COMMIT=416fab6b5c4ba956a320d9131102304da995edfc   # tag v1.8.2407; "dxc --version" of the pinned files names it
S=/dxc/src H=/dxc/host B=/dxc/$ABI NDK=/port/ndk J="${R3HD_JOBS:-4}"
if [ "$(git -C $S rev-parse HEAD 2>/dev/null)" != $COMMIT ]; then
  rm -rf $S
  git init -q $S
  git -C $S remote add origin https://github.com/microsoft/DirectXShaderCompiler
  git -C $S fetch -q --depth 1 origin $COMMIT
  git -C $S checkout -q FETCH_HEAD
fi
git -C $S submodule update -q --init --depth 1 external/SPIRV-Headers external/SPIRV-Tools external/DirectX-Headers
git -C $S submodule status external | cat
[ -z "${R3HD_FETCH_ONLY:-}" ] || exit 0
COMMON=(-G Ninja -C "$S/cmake/caches/PredefinedParams.cmake" -DCMAKE_BUILD_TYPE=Release -DHLSL_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_TESTS=OFF
        -DCLANG_INCLUDE_TESTS=OFF -DSPIRV_BUILD_TESTS=OFF -DLLVM_ENABLE_ASSERTIONS=OFF -DLLVM_ENABLE_ZLIB=OFF -DLLVM_ENABLE_TERMINFO=OFF -Wno-dev)
if [ ! -x $H/bin/clang-tblgen ]; then
  cmake -S $S -B $H "${COMMON[@]}" >/dev/null
  ninja -C $H -j "$J" llvm-tblgen clang-tblgen
fi
cmake -S $S -B $B "${COMMON[@]}" -DCMAKE_TOOLCHAIN_FILE=$NDK/build/cmake/android.toolchain.cmake -DANDROID_ABI=$ABI -DANDROID_PLATFORM=android-30 \
  -DANDROID_STL=c++_static -DCMAKE_CXX_FLAGS="-Wno-invalid-specialization" -DLLVM_TABLEGEN=$H/bin/llvm-tblgen -DCLANG_TABLEGEN=$H/bin/clang-tblgen \
  -DCMAKE_SHARED_LINKER_FLAGS="-Wl,-z,max-page-size=16384" -DCMAKE_EXE_LINKER_FLAGS="-Wl,-z,max-page-size=16384 -Wl,--enable-new-dtags,-rpath,'\$ORIGIN'" >/dev/null
ninja -C $B -j "$J" -k 40 dxc
OUT=/proto/dxc_android/$ABI
mkdir -p $OUT
STRIP=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip
$STRIP --strip-unneeded "$(readlink -f $B/bin/dxc)" -o $OUT/libdxc.so
$STRIP --strip-unneeded "$(readlink -f $B/lib/libdxcompiler.so)" -o $OUT/libdxcompiler.so
for f in $OUT/*.so; do readelf -d "$f" | grep -E 'NEEDED|RUNPATH'; sha256sum "$f"; stat -c %s "$f"; done
echo DXC_ANDROID_OK
