#!/bin/bash
# older_start.sh PACKAGE.tar.gz ROOT GAMEDATA OUT STEPS : starts the packaged ARM64 game with the libraries of another, older system.
# ROOT holds that system's own packages (dpkg-deb -x), such as Debian 12's libc6, libstdc++6, libgcc-s1, libx11-6, libx11-xcb1, libxcb1,
# libxtst6, libwayland-client0 and mesa-vulkan-drivers for arm64 (from Debian's backports: the software driver of Mesa 22.3 crashes by itself, E-782).
# Needs 4 GB of /dev/shm (docker run --shm-size=4g). Ends with an error when any library of the build system is used instead.
set -e
H=$(cd "$(dirname "$0")" && pwd); G=$(mktemp -d); tar xzf "$1" -C "$G"; G=$(dirname "$(find "$G" -name r3hd -type f)"); R=$2
L=$R/lib/aarch64-linux-gnu:$R/usr/lib/aarch64-linux-gnu
cat > /tmp/older-qemu <<X
#!/bin/bash
exec env -u LD_LIBRARY_PATH QEMU_LD_PREFIX=$R QEMU_SET_ENV="LD_LIBRARY_PATH=$G:$L" /opt/qemu/qemu-aarch64 "\$@"
X
chmod +x /tmp/older-qemu; mkdir -p "$4"
sed 's|/usr/lib|'"$R"'/usr/lib|; s|"library_path": "libvulkan|"library_path": "'"$R"'/usr/lib/aarch64-linux-gnu/libvulkan|' "$R"/usr/share/vulkan/icd.d/lvp_icd*.json > /tmp/lvp.json
cp "$H"/*.py /tmp/ && sed -i 's|/usr/share/vulkan/icd.d/lvp_icd.json|/tmp/lvp.json|' /tmp/play_arm64.py
( for _ in $(seq 600); do sleep 1; P=$(pgrep -f "/r3hd --game_data_root" | head -1); [ -n "$P" ] && grep -q "libvulkan_lvp\|librexgpu" "/proc/$P/maps" && sleep 20 && { grep -o "/[^ ]*\.so[^ ]*" "/proc/$P/maps" | sort -u > "$4/libraries.txt"; break; }; done ) &
QEMU=/tmp/older-qemu python3 /tmp/play_arm64.py "$G" "$3" "$4" "$5" || code=$?
echo "libraries of $R: $(grep -c "^$R" "$4/libraries.txt"); of the package: $(grep -c "^$G" "$4/libraries.txt")"
grep "aarch64" "$4/libraries.txt" | grep -v "^$R" | grep -v "^/opt/qemu\|x86_64" && { echo "a library of the build system was used"; exit 1; }
exit ${code:-0}
