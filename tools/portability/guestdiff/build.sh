#!/bin/bash
# build.sh ARCH SRC OUT : ARCH = x86_64 | aarch64 | armhf. Runs inside r3hd-cross:24.04. Missing callees (kernel
# imports, functions of files left out) become stubs that count as "returned a made-up value".
set -euo pipefail
arch=$1 src=$2 out=$3 here=$(cd "$(dirname "$0")" && pwd) sdk=${SDK:-/work/external/rexglue-sdk}
mkdir -p "$out"
case $arch in
  x86_64)  target="--target=x86_64-linux-gnu --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/13 -march=x86-64-v2" nm=nm ;;
  aarch64) target="--target=aarch64-linux-gnu --gcc-install-dir=/usr/lib/gcc-cross/aarch64-linux-gnu/13 -march=armv8-a" nm=llvm-nm-19 ;;
  armhf)   target="--target=arm-linux-gnueabihf --gcc-install-dir=/usr/lib/gcc-cross/arm-linux-gnueabihf/13 -march=armv7-a -mfpu=neon -mfloat-abi=hard -mthumb" nm=llvm-nm-19 ;;
esac
flags="$target -std=c++23 -O2 -ffp-model=strict -fno-strict-aliasing -w ${EXTRA:-} -I$here/shim -I$src -I$sdk/include -I$sdk/thirdparty/simde"
export flags src out
ls "$src"/r3hd_recomp.*.cpp "$src/table.cpp" "$here/driver.cpp" | xargs -P "${JOBS:-4}" -I{} sh -c \
  'o=$out/$(basename {} .cpp).o; [ "$o" -nt {} ] || clang++-19 $flags -c {} -o $o || { echo "FAIL {}"; exit 1; }'
$nm -u "$out"/r3hd_recomp.*.o | awk '/ U /{print $2}' | sort -u > "$out/undefined.txt"
$nm --defined-only "$out"/r3hd_recomp.*.o | awk 'NF==3{print $3}' | sort -u > "$out/defined.txt"
comm -23 "$out/undefined.txt" "$out/defined.txt" | grep -E '^(__imp__|sub_|__save|__rest)' > "$out/missing.txt" || true
{ echo '#include "r3hd_pch.h"'; echo 'extern "C" void GdImport(PPCContext& ctx, uint32_t id);'; n=0
  while read -r name; do n=$((n+1)); echo "extern \"C\" void $name(PPCContext& __restrict ctx, uint8_t*) { GdImport(ctx, $n); }"; done < "$out/missing.txt"; } > "$out/stubs.cpp"
clang++-19 $flags -c "$out/stubs.cpp" -o "$out/stubs.o"
clang++-19 $target -fuse-ld=lld -static "$out"/*.o -o "$out/guestdiff"
echo "BUILT $arch stubs=$(wc -l < "$out/missing.txt") bytes=$(stat -c %s "$out/guestdiff")"
