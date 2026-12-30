#!/usr/bin/env bash
set -euo pipefail

export DEVKITPRO=/opt/devkitpro
export DEVKITARM=/opt/devkitpro/devkitARM
export DEVKITA64=/opt/devkitpro/devkitA64
export PATH="$DEVKITA64/bin:$DEVKITPRO/tools/bin:$PATH"

NVK_SDK=/sw/nvk2/out3
if [ ! -f "$NVK_SDK/lib/libvulkan.a" ]; then
  echo "FATAL: Mesa NVK SDK not mounted at $NVK_SDK/lib/libvulkan.a" >&2
  exit 2
fi

for f in r3hd_app.h r3hd_picture.h m2_trace.cpp; do
  tr -d '\r' < "/repo/tools/m2_host/$f" > "/port/switch/src/$f"
done
sed -i 's|"../native_renderer/src/app_bridge.h"|"app_bridge.h"|' /port/switch/src/r3hd_app.h
sed -i 's|if (!std::filesystem::exists(path)) continue;|if (std::error_code none; !std::filesystem::exists(path, none)) continue;|' /port/switch/src/r3hd_app.h

# G6-P342: the kept runtime tree gets the start check of the native renderer once (the same change as in switch_fixes.py)
python3 - <<'PY'
import pathlib, sys
sys.path.insert(0, "/repo/tools/portability/switch")
import switch_fixes
if "R3hdSwitchNativeCheck" not in pathlib.Path("/port/switch/sdk/src/ui/windowed_app_main_switch.cpp").read_text(encoding="utf-8"):
    switch_fixes.apply(pathlib.Path("/port/switch/sdk"), switch_fixes.NATIVE_CHECK, [], {}, [])
PY

mkdir -p /port/switch/build
python3 /repo/tools/make_r3hd_icon.py --switch-jpeg-out /port/switch/build/r3hd_icon.jpg
cmake -S /src/tools/portability/switch/app -B /port/switch/build \
  -DREXGLUE_SWITCH_NVK_SDK="$NVK_SDK" \
  -DR3HD_SWITCH_ICON=/port/switch/build/r3hd_icon.jpg \
  -DR3HD_NATIVE_RENDERER_LIB=/proto/build_switch_nr/libnative_renderer_switch.a >/dev/null
ninja -C /port/switch/build -j 4 r3hd

if grep -q 'switch_no_vulkan.c.obj' /port/switch/build/r3hd.map; then
  echo 'FATAL: switch_no_vulkan.c.obj stub was linked instead of Mesa NVK!' >&2
  exit 3
fi
if ! grep -q 'libvulkan.a' /port/switch/build/r3hd.map; then
  echo 'FATAL: libvulkan.a was not linked into r3hd!' >&2
  exit 4
fi

mkdir -p /proto/switch_nro
cp /port/switch/build/r3hd.nro /proto/switch_nro/r3hd_native_proto.nro
ls -lh /proto/switch_nro/r3hd_native_proto.nro
sha256sum /proto/switch_nro/r3hd_native_proto.nro
echo SWITCH_NATIVE_LINK_OK
