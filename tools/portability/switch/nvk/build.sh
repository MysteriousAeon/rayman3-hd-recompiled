#!/bin/bash
# NVK for the console: libvulkan.a and the libraries it needs, in /p/${OUT:-out}.     run.sh WORK_FOLDER /h/build.sh [native|cross|all]
# Follows build-switch.sh of danfromtico/mesa-switch, with three differences: nothing is installed into the image (the tools of tools.sh are
# used from /p); the Rust target is named, because the recipe expects an ARM64 build computer and would make PC code on others; the
# recipe's additions to the console's library folder are in /p/extra. Objects are kept in memory (/t). The Rust packages
# that Mesa names with their sums are fetched the first time with NET=bridge and kept in /p/packages; later runs need no network.
set -euo pipefail
R=/p/root L=$R/usr/lib/llvm-15 D=/opt/devkitpro X=/p/extra PART=${1:-all} J=${JOBS:-6}
export RUSTUP_HOME=/p/rustup CARGO_HOME=/p/cargo RUST_TARGET=aarch64-unknown-linux-gnu DEVKITPRO=$D PYTHONDONTWRITEBYTECODE=1 HOME=/root
export LD_LIBRARY_PATH=$R/usr/lib/x86_64-linux-gnu:$L/lib:/p/local/lib PYTHONPATH=$R/usr/lib/python3/dist-packages LIBCLANG_PATH=$L/lib
export BISON_PKGDATADIR=$R/usr/share/bison M4=$R/usr/bin/m4 MESA_SWITCH_BINDGEN=/p/cargo/bin/bindgen MESA_SWITCH_RUSTC=/p/cargo/bin/rustc MESA_SWITCH_RUST_TARGET=$RUST_TARGET
# reading thousands of small files from a Windows folder is slow: the source is unpacked into memory, the packages Meson fetches stay in /p
S=/t/src; mkdir -p $S /p/packages; [ -f $S/meson.build ] || tar --no-same-owner -xzf /p/dl/mesa-$(cat /p/src.commit).tar.gz -C $S --strip-components=1; export MESON_PACKAGE_CACHE_DIR=/p/packages
[ -f $S/.r3hd ] || { python3 -B /h/nvk_fixes.py $S && touch $S/.r3hd; }   # the port's own changes: the unit of time stamps, two switches that print
mkdir -p /t/bin /t/libexec /t/pc $X/include $X/lib /p/${OUT:-out}/lib
printf '#!/bin/sh\nexec python3 /p/local/meson/meson.py "$@"\n' > /t/bin/meson; chmod +x /t/bin/meson
for f in bindgen rustc; do tr -d '\r' < $S/$f-switch-wrapper.sh > /t/libexec/$f; chmod +x /t/libexec/$f; done; cp $S/bindgen-atomic-shim.h /t/libexec/
sed -i 's/\*sanity_check_for_rust.rs\*/*sanity.rs*|&/' /t/libexec/rustc   # the name of the compiler probe in this Meson version
grep -q '\*sanity.rs\*|' /t/libexec/rustc
sed -i 's/^    arg="$1"$/    arg="${1%-nightly}"/' /t/libexec/bindgen; grep -q '%-nightly' /t/libexec/bindgen   # this bindgen takes 1.100.0, not 1.100.0-nightly
export PATH=/t/bin:/p/cargo/bin:$L/bin:$R/usr/bin:/p/local/bin:$PATH
# Debian's SPIRV-Tools comes along with its LLVM packages, but is too old for this Mesa; only the one in /p/local may be found
rm -rf $R/usr/include/spirv-tools $R/usr/lib/x86_64-linux-gnu/libSPIRV-Tools*.a $R/usr/lib/x86_64-linux-gnu/pkgconfig/SPIRV-Tools*.pc
# the packages were not installed, so their descriptions must name the place they lie in
for f in $R/usr/lib/x86_64-linux-gnu/pkgconfig/*.pc $R/usr/share/pkgconfig/*.pc $R/usr/lib/pkgconfig/*.pc; do [ -f "$f" ] && sed "s#\(=\|-I\|-L\| \)/usr\b#\1$R/usr#g" "$f" > /t/pc/$(basename "$f"); done
cp /p/local/lib/pkgconfig/*.pc /t/pc/ 2>/dev/null || true
cp $S/src/gallium/winsys/nouveau/drm/nouveau.h $S/src/nouveau/headers/nv_device_info.h $X/include/
echo "void __mesa_switch_stub_lib(void) {}" > /t/stub.c; $D/devkitA64/bin/aarch64-none-elf-gcc -c /t/stub.c -o /t/stub.o
for l in dl rt util; do $D/devkitA64/bin/aarch64-none-elf-ar rcs $X/lib/lib$l.a /t/stub.o; done
[ -e $L/lib/clang/15/include ] || ln -s ../15.0.6/include $L/lib/clang/15/include   # Debian keeps the headers under the full version
rustup target list --installed | grep -q $RUST_TARGET || rustup target add $RUST_TARGET

if [ "$PART" != cross ]; then
  printf "[binaries]\nllvm-config = '$L/bin/llvm-config'\npkg-config = '/usr/bin/pkg-config'\n[built-in options]\nc_args = ['-I$R/usr/include', '-I$R/usr/include/x86_64-linux-gnu']\ncpp_args = ['-I$R/usr/include', '-I$R/usr/include/x86_64-linux-gnu']\nc_link_args = ['-L$R/usr/lib/x86_64-linux-gnu']\ncpp_link_args = ['-L$R/usr/lib/x86_64-linux-gnu']\n" > /t/native.txt
  PKG_CONFIG_PATH=/t/pc meson setup /t/native $S --native-file /t/native.txt -Dvulkan-drivers= -Dgallium-drivers= -Dshader-cache=true -Dplatforms= -Dglx=disabled -Degl=disabled \
    -Dopengl=false -Dgles1=disabled -Dgles2=disabled '-Dtools=[]' -Dllvm=enabled -Dmesa-clc=enabled -Dprecomp-compiler=enabled -Dinstall-mesa-clc=true > /p/${OUT:-out}/native-setup.log 2>&1 || { tail -30 /p/${OUT:-out}/native-setup.log; exit 1; }
  ninja -C /t/native -j $J src/compiler/clc/mesa_clc src/compiler/spirv/vtn_bindgen2 > /p/${OUT:-out}/native.log 2>&1 || { grep -E "error|FAILED" -A6 /p/${OUT:-out}/native.log | head -40; exit 2; }
  mkdir -p /p/hosttools; cp /t/native/src/compiler/clc/mesa_clc /t/native/src/compiler/spirv/vtn_bindgen2 /p/hosttools/
  echo "NATIVE OK"
fi
[ "$PART" = native ] && exit 0
export PATH=/t/libexec:/p/hosttools:$PATH
sed "s#/usr/local/libexec#/t/libexec#; s#'-I$D/portlibs/switch/include'#'-I$X/include','&#; s#'-I/p/extra/include',''-I#'-I/p/extra/include','-I#g; s#'-L$D/portlibs/switch/lib'#'-L$X/lib','-L$D/portlibs/switch/lib'#" $S/switch_cross_file.txt > /t/cross.txt
sed -i "s#''-I#'-I#g; s#include''#include'#g" /t/cross.txt
printf "[binaries]\nrust = '/p/cargo/bin/rustc'\n" > /t/hostrust.txt
meson setup /t/switch $S --cross-file /t/cross.txt --native-file /t/hostrust.txt --buildtype=release -Doptimization=${OPT:-1} -Db_lto=false -Db_ndebug=true -Dvulkan-drivers=nouveau -Dgallium-drivers=nouveau -Dshader-cache=true \
  -Dgallium-rusticl=false -Dplatforms=switch -Dglx=disabled -Degl=disabled -Dopengl=false -Dgles1=disabled -Dgles2=disabled -Dllvm=disabled -Dshared-glapi=disabled \
  -Dshared-llvm=disabled -Dmesa-clc=system -Dprecomp-compiler=system -Dcpp_rtti=false > /p/${OUT:-out}/cross-setup.log 2>&1 || { tail -30 /p/${OUT:-out}/cross-setup.log; tail -40 /t/switch/meson-logs/meson-log.txt; exit 3; }
A="src/nouveau/vulkan/libnvk.a src/nouveau/vulkan/libvulkan.a src/vulkan/util/libvulkan_util.a src/compiler/nir/libnir.a src/compiler/libcompiler.a src/compiler/spirv/libvtn.a src/util/libxmlconfig.a
 src/nouveau/compiler/libnak.a src/nouveau/compiler/libnak_rs.a src/nouveau/nil/libnil.a src/nouveau/nil/liblibnil_format_table.a src/nouveau/mme/libnouveau_mme.a src/nouveau/winsys/libnouveau_ws.a
 src/nouveau/headers/libnvidia_headers_c.a src/compiler/rust/libcompiler_c_helpers.a src/util/libmesa_util.a src/util/libmesa_util_simd.a src/util/blake3/libblake3.a src/c11/impl/libmesa_util_c11.a"
ninja -C /t/switch -j $J -k 0 $A > /p/${OUT:-out}/cross.log 2>&1 || { grep -E "error|FAILED" -A4 /p/${OUT:-out}/cross.log | head -60; tail -1 /p/${OUT:-out}/cross.log; exit 4; }
cd /t/switch; for a in $A; do cp $a /p/${OUT:-out}/lib/; done
cd /p/${OUT:-out}/lib; for a in *.a; do o=$($D/devkitA64/bin/aarch64-none-elf-objdump -f $a 2>/dev/null | grep "file format" | sort | uniq -c | awk '{print $NF"("$1")"}' | tr '\n' ' '); echo "$a $(stat -c %s $a) $o"; done | tee /p/${OUT:-out}/libs.txt
sha256sum *.a > /p/${OUT:-out}/SHA256SUMS; echo "NVK OK"
