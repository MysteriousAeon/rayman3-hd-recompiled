# The runtime for Android ARM64 with Google's NDK, from a private copy of the prepared SDK sources (r3hd-cross image).
#   build_sdk.sh SDK_SOURCES NDK OUT [TARGET...]      SDK_SOURCES is only read; the copy, the build and the log go to OUT
set -e
S=$1 N=$2 O=$3; shift 3
H=$(cd "$(dirname "$0")" && pwd)
if [ ! -f "$O/sdk/.ready" ]; then
  rm -rf "$O/sdk"; mkdir -p "$O/sdk/thirdparty"
  for d in CMakeLists.txt cmake include src LICENSE resources tests; do [ -e "$S/$d" ] && cp -r "$S/$d" "$O/sdk/"; done
  for d in "$S"/thirdparty/*; do [ "$(basename "$d")" = CMakeLists.txt ] && cp "$d" "$O/sdk/thirdparty/" || ln -s "$d" "$O/sdk/thirdparty/"; done
  touch "$O/sdk/.ready"
fi
python3 "$H/android_fixes.py" apply "$O/sdk" "$S"
[ -f "$O/build/build.ninja" ] || cmake -G Ninja -S "$O/sdk" -B "$O/build" -DCMAKE_TOOLCHAIN_FILE="$N/build/cmake/android.toolchain.cmake" -DANDROID_ABI=arm64-v8a \
  -DANDROID_PLATFORM=android-30 -DANDROID_STL=c++_shared -DCMAKE_BUILD_TYPE=Release -DREXGLUE_ENABLE_TRACY=OFF > "$O/configure.log" 2>&1 \
  || { tail -30 "$O/configure.log"; exit 1; }
cmake --build "$O/build" -j "${JOBS:-3}" ${1:+--target "$@"} -- -k 0 > "$O/build.log" 2>&1 && echo "built" || { echo "build failed"; exit 2; }
