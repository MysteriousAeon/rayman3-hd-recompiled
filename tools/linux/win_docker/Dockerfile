# Pinned Ubuntu 24.04 (Noble) Linux build image for Rayman 3 HD Recompiled (G6-P207 / D-434).
# Preserves the exact Stage-2B ABI compatibility floor (GLIBC <= 2.39, GLIBCXX <= 3.4.33)
# using Clang 19 + GCC 13 libstdc++ (--gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/13).
FROM docker.io/library/ubuntu@sha256:78d4744ead1f5b19b04d0df558ab182a5300903900755e515b2ca4d10eb2044d

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TZ=UTC

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    clang-19 \
    lld-19 \
    llvm-19 \
    g++-13 \
    cmake \
    ninja-build \
    pkg-config \
    python3 \
    python3-tk \
    git \
    binutils \
    file \
    zip \
    unzip \
    tar \
    gzip \
    libx11-dev \
    libx11-xcb-dev \
    libxcb1-dev \
    libxext-dev \
    libxrandr-dev \
    libxcursor-dev \
    libxi-dev \
    libxfixes-dev \
    libxss-dev \
    libxtst-dev \
    libxkbcommon-dev \
    libwayland-dev \
    wayland-protocols \
    libegl-dev \
    libgl-dev \
    libdrm-dev \
    libgbm-dev \
    libasound2-dev \
    libpulse-dev \
    libpipewire-0.3-dev \
    libudev-dev \
    libdbus-1-dev \
    libusb-1.0-0-dev \
    && rm -rf /var/lib/apt/lists/*

# Pin Clang 19 to GCC 13 libstdc++ (matches tools/linux/baseline/stage2b/clang{,++})
RUN printf '#!/bin/sh\nexec /usr/bin/clang-19 --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/13 "$@"\n' > /usr/local/bin/clang \
    && printf '#!/bin/sh\nexec /usr/bin/clang++-19 --gcc-install-dir=/usr/lib/gcc/x86_64-linux-gnu/13 "$@"\n' > /usr/local/bin/clang++ \
    && ln -sf /usr/bin/lld-19 /usr/local/bin/lld \
    && ln -sf /usr/bin/ld.lld-19 /usr/local/bin/ld.lld \
    && chmod +x /usr/local/bin/clang /usr/local/bin/clang++

WORKDIR /work
