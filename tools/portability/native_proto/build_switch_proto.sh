#!/usr/bin/env bash
set -euo pipefail

export DEVKITPRO=/opt/devkitpro
export DEVKITARM=/opt/devkitpro/devkitARM
export DEVKITA64=/opt/devkitpro/devkitA64
export PATH="$DEVKITA64/bin:$DEVKITPRO/tools/bin:$PATH"

CXX=aarch64-none-elf-g++
CC=aarch64-none-elf-gcc
AR=aarch64-none-elf-ar
LD=aarch64-none-elf-ld
OBJCOPY=aarch64-none-elf-objcopy
NM=aarch64-none-elf-nm

SDK=/port/switch/sdk
OUT=/proto/build_switch_nr
mkdir -p "$OUT" /proto/switch_nro /proto/switch_shim
ln -sfn /proto/shaders_spv /proto/shaders

# 0. Ensure Plume matches pinned upstream + version-controlled repo patch
bash /repo/tools/portability/native_proto/apply_plume_patch.sh

# Minimal dlfcn.h shim for volk.c on Switch (unused because volkInitializeCustom is used)
cat > /proto/switch_shim/dlfcn.h <<'EOF'
#pragma once
#define RTLD_NOW 0
#define RTLD_LOCAL 0
static inline void* dlopen(const char*, int) { return 0; }
static inline void* dlsym(void*, const char*) { return 0; }
static inline int dlclose(void*) { return 0; }
EOF

# 4-line bridge to Mesa NVK's static vkGetInstanceProcAddr in libvulkan.a
cat > "$OUT/switch_vk_bridge.c" <<'EOF'
typedef void (*PFN_vkVoidFunction)(void);
typedef void* VkInstance;
extern PFN_vkVoidFunction vkGetInstanceProcAddr(VkInstance, const char*);
PFN_vkVoidFunction r3hd_switch_vk_get_instance_proc_addr(VkInstance inst, const char* name) {
  return vkGetInstanceProcAddr(inst, name);
}
EOF

# 1. Apply sdk_patch.py edits to /port/switch/sdk (skipping window_sdl.cpp if Switch doesn't use it)
python3 - <<'PY'
import pathlib, sys
sys.path.insert(0, "/repo/tools/native_renderer")
import sdk_patch
sdk_patch.SDK = pathlib.Path("/port/switch/sdk")
sdk_patch.HERE = pathlib.Path("/repo/tools/native_renderer")
# Switch doesn't necessarily compile window_sdl.cpp; filter only if missing
sdk_patch.EDITS = [e for e in sdk_patch.EDITS if (sdk_patch.SDK / e[0]).exists()]
rc = sdk_patch.main()
assert rc == 0, f"sdk_patch failed rc={rc}"
PY

# 2. Incrementally rebuild Switch SDK targets (rexruntime + rexgpu-xenos)
ninja -C /port/switch/build -j 4 rexruntime rexgpu-xenos

# 3. Compile Plume Vulkan + gpu_vulkan with -DNDEBUG and localize volk's vk* globals
SW_ARCH=(-march=armv8-a+crc+crypto -mtune=cortex-a57 -mtp=soft -fPIE -D__SWITCH__)
INC=(
  -I/proto/switch_shim
  -I/repo/tools/native_renderer/src -I/proto/deps -I/proto/deps/plume
  -I/proto/deps/plume/contrib/Vulkan-Headers/include
  -I/proto/deps/plume/contrib/VulkanMemoryAllocator/include
  -I/proto/deps/plume/contrib/volk -I/proto
  -I"$SDK/switch_compat"
  -I"$SDK/include" -I"$SDK/src"
  -I"$SDK/thirdparty/xxHash" -I"$SDK/thirdparty/stb"
  -I"$SDK/thirdparty/fmt/include" -I"$SDK/thirdparty/spdlog/include"
  -I"$SDK/thirdparty/simde" -I"$SDK/thirdparty/imgui"
  -I"$DEVKITPRO/libnx/include" -I"$DEVKITPRO/portlibs/switch/include"
)
FLAGS=(
  -std=gnu++23 -O2 -DNDEBUG -D_GNU_SOURCE -DSPDLOG_NO_TZ_OFFSET -DR3HD_NATIVE_RENDERER=1 -DVK_NO_PROTOTYPES
  -Wno-error -Wno-unused-function -Wno-deprecated-declarations
  "${SW_ARCH[@]}" "${INC[@]}"
)

if [ ! -f "$OUT/plume_vk_bundle_loc.o" ] || [ /repo/tools/native_renderer/src/gpu_vulkan.cpp -nt "$OUT/plume_vk_bundle_loc.o" ] || [ /proto/deps/plume/plume_vulkan.cpp -nt "$OUT/plume_vk_bundle_loc.o" ]; then
  if [ ! -f "$OUT/plume_vulkan.o" ] || [ /proto/deps/plume/plume_vulkan.cpp -nt "$OUT/plume_vulkan.o" ]; then
    echo "CXX plume_vulkan.cpp (Switch, NDEBUG)"
    "$CXX" "${FLAGS[@]}" -c /proto/deps/plume/plume_vulkan.cpp -o "$OUT/plume_vulkan.o"
  fi
  echo "CXX gpu_vulkan.cpp (Switch)"
  "$CXX" "${FLAGS[@]}" -c /repo/tools/native_renderer/src/gpu_vulkan.cpp -o "$OUT/gpu_vulkan.o"

  # Merge plume_vulkan.o + gpu_vulkan.o and localize volk's vk* symbols so they never collide with libvulkan.a
  "$LD" -r "$OUT/plume_vulkan.o" "$OUT/gpu_vulkan.o" -o "$OUT/plume_vk_bundle.o"
  "$NM" --defined-only --extern-only "$OUT/plume_vk_bundle.o" | awk '$3 ~ /^(vk[A-Z]|volk)/ {print $3}' > "$OUT/vk_localize.txt"
  echo "Localizing $(wc -l < "$OUT/vk_localize.txt") volk/vk symbols in plume_vk_bundle.o"
  "$OBJCOPY" --localize-symbols="$OUT/vk_localize.txt" "$OUT/plume_vk_bundle.o" "$OUT/plume_vk_bundle_loc.o"
fi

"$CC" -O2 -DNDEBUG "${SW_ARCH[@]}" -c "$OUT/switch_vk_bridge.c" -o "$OUT/switch_vk_bridge.o"

SRCS=(guest_hooks renderer texture_decode app_bridge baked_occlusion block_compression
      level_geometry occlusion_bake occlusion_tracer scene_skip texture_replacement
      title_shaders platform_linux)

OBJS=("$OUT/plume_vk_bundle_loc.o" "$OUT/switch_vk_bridge.o")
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
    "$CC" -O2 -DNDEBUG "${SW_ARCH[@]}" -I/proto/shaders_spv -c "$c" -o "$obj"
  fi
  OBJS+=("$obj")
done

"$AR" rcs "$OUT/libnative_renderer_switch.a" "${OBJS[@]}"
echo "SWITCH_ARCHIVE_OK $(ls -lh "$OUT/libnative_renderer_switch.a")"
