# CMake toolchain: Windows on ARM64, built on an x64 PC (build_arm64.py). Clang comes from LLVM, libraries and headers from
# Visual Studio and the Windows SDK, whose folders are in the environment (vcvarsamd64_arm64.bat).
set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR ARM64)
set(CMAKE_C_COMPILER clang)
set(CMAKE_CXX_COMPILER clang++)
set(CMAKE_ASM_COMPILER clang)
foreach (LANGUAGE C CXX ASM)
  set(CMAKE_${LANGUAGE}_COMPILER_TARGET aarch64-pc-windows-msvc)
endforeach ()
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
# Small programs that are built and run during the build (plume_file_to_c) are for ARM64 as well and cannot run here:
# host_tool.py starts the ones of the x64 build.
find_program(R3NR_PYTHON python REQUIRED)
set(CMAKE_CROSSCOMPILING_EMULATOR "${R3NR_PYTHON};-B;${CMAKE_CURRENT_LIST_DIR}/host_tool.py")
