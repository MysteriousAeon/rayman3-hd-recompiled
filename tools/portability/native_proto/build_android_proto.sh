#!/usr/bin/env bash
set -euo pipefail

N=/port/ndk/toolchains/llvm/prebuilt/linux-x86_64/bin
CXX="$N/aarch64-linux-android30-clang++"
CC="$N/aarch64-linux-android30-clang"
AR="$N/llvm-ar"
SDK=/port/android/sdk
OUT=/proto/build_android_nr
mkdir -p "$OUT" /proto/libs_android_emu
ln -sfn /proto/shaders_spv /proto/shaders

# 0. Ensure Plume matches pinned upstream + version-controlled repo patch
bash /repo/tools/portability/native_proto/apply_plume_patch.sh

# 1. Apply Kerekkilb9's 4 inert SDK patches to /port/android/sdk
python3 - <<'PY'
import pathlib, sys
sys.path.insert(0, "/repo/tools/native_renderer")
import sdk_patch
sdk_patch.SDK = pathlib.Path("/port/android/sdk")
sdk_patch.HERE = pathlib.Path("/repo/tools/native_renderer")
rc = sdk_patch.main()
assert rc == 0, f"sdk_patch failed rc={rc}"
PY

# 2. Incrementally rebuild touched SDK targets (rexruntime + rexgpu-xenos) and install headers/libs
ninja -C /port/android/build -j 4 rexruntime rexgpu-xenos
cmake --install /port/android/build --prefix /port/android/install >/dev/null

# 3. Compile all 14 native renderer C++ files + 38 built-in SPIR-V shader blobs
FLAGS=(
  -std=c++23 -O2 -fPIC -Wno-error -Wno-unused-function
  -DR3HD_NATIVE_RENDERER=1 -DVK_NO_PROTOTYPES
  -I/repo/tools/native_renderer/src -I/proto/deps -I/proto/deps/plume
  -I/proto/deps/plume/contrib/Vulkan-Headers/include
  -I/proto/deps/plume/contrib/VulkanMemoryAllocator/include
  -I/proto/deps/plume/contrib/volk -I/proto
  -I/port/android/install/include -I"$SDK/include"
  -I"$SDK/thirdparty/xxHash" -I"$SDK/thirdparty/stb"
  -I"$SDK/thirdparty/fmt/include" -I"$SDK/thirdparty/spdlog/include"
  -I"$SDK/thirdparty/simde" -I"$SDK/thirdparty/SDL3/include"
)

SRCS=(guest_hooks renderer texture_decode app_bridge baked_occlusion block_compression
      level_geometry occlusion_bake occlusion_tracer scene_skip texture_replacement
      title_shaders gpu_vulkan platform_linux)

mkdir -p /proto/build_android_plume
if [ ! -f /proto/build_android_plume/plume_vulkan.o ] || [ /proto/deps/plume/plume_vulkan.cpp -nt /proto/build_android_plume/plume_vulkan.o ]; then
  echo "CXX plume_vulkan.cpp (Android, NDEBUG)"
  "$CXX" "${FLAGS[@]}" -DNDEBUG -c /proto/deps/plume/plume_vulkan.cpp -o /proto/build_android_plume/plume_vulkan.o
fi
OBJS=(/proto/build_android_plume/plume_vulkan.o)
for f in "${SRCS[@]}"; do
  obj="$OUT/$f.o"
  if [ ! -f "$obj" ] || [ -n "$(find /repo/tools/native_renderer/src \( -name "$f.cpp" -o -name '*.h' \) -newer "$obj")" ]; then
    echo "CXX $f.cpp"
    "$CXX" "${FLAGS[@]}" -c "/repo/tools/native_renderer/src/$f.cpp" -o "$obj"
  fi
  OBJS+=("$obj")
done

for c in /proto/shaders_spv/*.c; do
  base=$(basename "$c" .c)
  obj="$OUT/spv_$base.o"
  if [ ! -f "$obj" ]; then
    "$CC" -O2 -fPIC -I/proto/shaders_spv -c "$c" -o "$obj"
  fi
  OBJS+=("$obj")
done

"$AR" rcs "$OUT/libnative_renderer_android.a" "${OBJS[@]}"
echo "ARCHIVE_OK $(ls -lh "$OUT/libnative_renderer_android.a")"
