# The SDK's own unit tests as one static Android program: Android's C library, started by QEMU without a phone (r3hd-cross image).
#   unit_tests.sh NDK OUT [test names...]       after build_sdk.sh; OUT is the same folder
# Android's app functions (window, log, Java) do not exist in such a program; the tests must not call them.
set -e
N=$1 O=$2; shift 2
B=$O/build S=$O/sdk T=$O/unit; mkdir -p "$T"; cd "$B"
CXX=$N/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android30-clang++
# The compile line of one runtime source, without its file, gives the flags; the link line gives the objects and archives.
ninja -t commands rexruntime > "$T/commands"
FLAGS=$(grep "src/system/kernel_state.cpp" "$T/commands" | tail -1 | tr ' ' '\n' | grep -E '^-(D|I|isystem|std|f|m|W)' | grep -v "Winvalid-pch\|^-MF\|fpch" | sort -u | tr '\n' ' ')
ISYS=$(grep "src/system/kernel_state.cpp" "$T/commands" | tail -1 | grep -o -- '-isystem [^ ]*' | sort -u | tr '\n' ' ')
INC="-I$S/tests/unit -I$S/src -I$S/thirdparty/catch2/src -I$T/inc $(ls -d $S/thirdparty/*/include | sed 's/^/-I/' | tr '\n' ' ')"
[ -f "$T/libcatch.a" ] || { mkdir -p "$T/catch" "$T/inc"; cmake -G Ninja -S "$S/thirdparty/catch2" -B "$T/catch" -DCMAKE_TOOLCHAIN_FILE="$N/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-30 -DCMAKE_BUILD_TYPE=Release -DCATCH_INSTALL_DOCS=OFF > "$T/catch.log" 2>&1 && ninja -C "$T/catch" >> "$T/catch.log" 2>&1
  cp $(find "$T/catch" -name "libCatch2*.a") "$T/"; touch "$T/libcatch.a"; }
INC="$INC -I$T/catch/generated-includes"
[ $# -gt 0 ] || set -- test_memory memory/heap_allocation_test core/fiber_test core/chrono_test core/filesystem_test core/hash_test core/stream_test core/cvar_test \
  kernel/object_table_test system/guest_path_test system/achievement_manager_test system/function_dispatcher_test ppc/import_function_test ppc/stack_test \
  input/input_assignment_test
for t in "$@"; do
  o=$T/$(echo "$t" | tr / _).o; [ "$o" -nt "$S/tests/unit/$t.cpp" ] || echo "$CXX $FLAGS $ISYS $INC -std=c++23 -O2 -c $S/tests/unit/$t.cpp -o $o"
done | xargs -P 3 -I{} sh -c '{} || echo "does not compile"' 2>&1 | grep "error:\|does not" | head -20 || true
LINK=$(grep -- "-o [^ ]*librexruntime.so" "$T/commands" | tail -1 | tr ' ' '\n' | grep -E '\.(o|a)$' | tr '\n' ' ')
$CXX -static -O2 -Wl,--warn-unresolved-symbols -Wl,--allow-multiple-definition -o "$T/unit_tests" "$T"/test_memory.o "$T"/*_test.o $LINK "$T"/libCatch2Main.a \
  "$T"/libCatch2.a > "$T/link.log" 2>&1 || tail -20 "$T/link.log"
echo "missing functions that are not from Android, SDL's Java side or OpenSL:"
grep -o "undefined symbol: .*" "$T/link.log" | sort -u | grep -vE ": (__android|ANative|AAsset|ALooper|ASensor|AInput|AKey|AMotion|AConfiguration|AHardware|AChoreo|SL_IID|slCreate|android_)" || true
echo "linked: $(ls -la "$T/unit_tests" | awk '{print $5}') bytes"
