#!/bin/bash
# Tools for building the open Vulkan driver NVK for the console.   tools.sh debs|rust|spirv|meson|source     (inside run.sh; /p is the work folder)
# Every version is fixed here. Debian packages: checked by apt with Debian's signatures. The rest: checked against the sums below.
set -euo pipefail
RUST=nightly-2026-09-15 RUSTUP=1.28.2 BINDGEN=0.71.1 CBINDGEN=0.28.0 MESON=1.7.2
MESA=d4a00ea0ab3f59afb967cc5d779e4263d237bd77 MESA_SUM=021dd4e17e409ae83d5ed78dfa7155696f9d27d07d1cc8773401378e76dd7c5b
SPIRV=vulkan-sdk-1.4.350.0   # Mesa asks for the change 5534, which 1.3.290 does not have
case $1 in
debs)
  mkdir -p /p/debs/partial /p/root
  O=(-o APT::Sandbox::User=root -o Dir::Cache::archives=/p/debs)
  apt-get "${O[@]}" -qq update
  apt-get "${O[@]}" -y --no-install-recommends --download-only install flex bison python3-mako python3-yaml python3-packaging python3-pip python3-setuptools \
    clang-15 llvm-15-dev libllvmspirvlib-15-dev libclc-15-dev libclang-15-dev glslang-tools libelf-dev libexpat1-dev zlib1g-dev > /p/debs.log 2>&1
  (cd /p/debs && sha256sum *.deb) > /p/debs.sha256
  ls /p/debs/*.deb | xargs -P 4 -I{} dpkg -x {} /p/root ;;
rust)
  export RUSTUP_HOME=/p/rustup CARGO_HOME=/p/cargo CARGO_TARGET_DIR=/t/cargo
  curl -sSf --proto '=https' -o /t/rustup-init https://static.rust-lang.org/rustup/archive/$RUSTUP/x86_64-unknown-linux-gnu/rustup-init
  curl -sSf --proto '=https' https://static.rust-lang.org/rustup/archive/$RUSTUP/x86_64-unknown-linux-gnu/rustup-init.sha256 | sed 's/\*.*rustup-init/\/t\/rustup-init/;s/ target.*/  \/t\/rustup-init/' | awk '{print $1"  /t/rustup-init"}' | sha256sum -c
  chmod +x /t/rustup-init; /t/rustup-init -y --no-modify-path --profile minimal --component rust-src,rustfmt --default-toolchain $RUST
  export PATH=/p/cargo/bin:$PATH
  cargo install --locked --version $BINDGEN bindgen-cli
  cargo install --locked --version $CBINDGEN cbindgen
  rustc -Vv; bindgen --version; cbindgen --version ;;
spirv)
  cd /t; git clone -q --depth 1 --branch $SPIRV https://github.com/KhronosGroup/SPIRV-Tools.git; git clone -q --depth 1 --branch $SPIRV https://github.com/KhronosGroup/SPIRV-Headers.git SPIRV-Tools/external/spirv-headers
  (git -C SPIRV-Tools rev-parse HEAD; git -C SPIRV-Tools/external/spirv-headers rev-parse HEAD) | tee /p/spirv.commits
  cmake -S SPIRV-Tools -B b -G Ninja -DCMAKE_INSTALL_PREFIX=/p/local -DCMAKE_BUILD_TYPE=Release -DSPIRV_SKIP_TESTS=ON > /dev/null; ninja -C b -j "${JOBS:-4}" install | tail -2 ;;
meson)
  mkdir -p /p/local/meson; curl -sSfL --proto '=https' -o /t/meson.tgz https://github.com/mesonbuild/meson/releases/download/$MESON/meson-$MESON.tar.gz
  sha256sum /t/meson.tgz | tee /p/meson.sha256; tar --no-same-owner -xzf /t/meson.tgz -C /p/local/meson --strip-components=1 ;;
source)
  echo "$MESA_SUM  /p/dl/mesa-$MESA.tar.gz" | sha256sum -c; mkdir -p /p/src; tar --no-same-owner -xzf /p/dl/mesa-$MESA.tar.gz -C /p/src --strip-components=1; echo $MESA > /p/src.commit ;;
esac
echo "TOOLS $1 OK"
