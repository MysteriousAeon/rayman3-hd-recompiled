# Rayman 3 HD Recompiled, PS4 port (ps4-kit: Clang 21, libc++ 21, OpenOrbis, Mesa 26.0.8 RADV, x86-64 Jaguar).
# ps4_build.py configures it; ps4-kit.cmake comes in through CMAKE_PROJECT_r3hd_INCLUDE.
cmake_minimum_required(VERSION 3.25)
project(r3hd LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT REXGLUE_PLATFORM_PS4)
    message(FATAL_ERROR "r3hd-ps4 requires -DREXGLUE_PLATFORM_PS4=ON with ps4-kit toolchain")
endif()

set(REXSDK_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../external/rexglue-sdk" CACHE PATH "Path to PS4-patched rexglue-sdk")
set(R3HD_CODEGEN_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../private/work/rex/generated/default"
    CACHE PATH "Path to generated/default directory from rexglue codegen")

if(NOT EXISTS "${R3HD_CODEGEN_DIR}/sources.cmake")
    message(FATAL_ERROR "R3HD_CODEGEN_DIR must contain sources.cmake (got '${R3HD_CODEGEN_DIR}')")
endif()

# Headers of this repository that the engine and the hooks include as <rex/...>, into whichever engine folder is used.
find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter)
execute_process(
    COMMAND "${Python3_EXECUTABLE}" -I -B "${CMAKE_CURRENT_SOURCE_DIR}/ps4_build.py" headers --sdk "${REXSDK_DIR}"
    OUTPUT_VARIABLE _r3hd_headers OUTPUT_STRIP_TRAILING_WHITESPACE RESULT_VARIABLE _r3hd_headers_rc)
if(NOT _r3hd_headers_rc EQUAL 0)
    message(FATAL_ERROR "r3hd-ps4: ps4_build.py headers failed (${_r3hd_headers_rc})")
endif()
string(REPLACE "\n" ";" _r3hd_headers "${_r3hd_headers}")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${_r3hd_headers})

add_subdirectory("${REXSDK_DIR}" rexglue-sdk)
message(STATUS "r3hd-ps4: ReXGlue SDK from ${REXSDK_DIR}")

# Prepare PS4-adapted generated tree (REX_PHYS_HOST_OFFSET for PS4 + unfused REX_FMA for Jaguar)
set(R3HD_TREE "${CMAKE_BINARY_DIR}/generated_ps4")
execute_process(
    COMMAND "${Python3_EXECUTABLE}" -I "${CMAKE_CURRENT_SOURCE_DIR}/prepare_ps4_tree.py"
            "${R3HD_CODEGEN_DIR}" "${R3HD_TREE}"
    RESULT_VARIABLE _r3hd_tree_rc)
if(NOT _r3hd_tree_rc EQUAL 0)
    message(FATAL_ERROR "r3hd-ps4: prepare_ps4_tree.py failed (${_r3hd_tree_rc})")
endif()

include("${R3HD_TREE}/sources.cmake")
set(R3HD_GUEST_SOURCES ${GENERATED_SOURCES})
set(R3HD_RECOMP_OPTIONS -g0 -ffp-contract=off -fno-strict-aliasing -ffunction-sections)

if(EXISTS "${R3HD_TREE}/r3hd_register.cpp")
    set_source_files_properties("${R3HD_TREE}/r3hd_register.cpp" PROPERTIES
        COMPILE_OPTIONS "-O1"
        SKIP_PRECOMPILE_HEADERS ON)
endif()
list(LENGTH R3HD_GUEST_SOURCES _r3hd_n)
message(STATUS "r3hd-ps4: ${_r3hd_n} recompiled sources from ${R3HD_TREE}")

add_library(r3hd_recomp OBJECT ${R3HD_GUEST_SOURCES})
target_include_directories(r3hd_recomp PRIVATE "${R3HD_TREE}" "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(r3hd_recomp PRIVATE rex::runtime)
rexglue_apply_target_settings(r3hd_recomp)
target_precompile_headers(r3hd_recomp PRIVATE "${R3HD_TREE}/r3hd_pch.h")
target_compile_options(r3hd_recomp PRIVATE ${R3HD_RECOMP_OPTIONS})

set(R3NR_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../.." CACHE PATH "Root of this repository")
add_executable(r3hd
    src/main_ps4.cpp
    src/r3hd_ps4.cpp
    src/r3hd_ps4_hooks.cpp      # includes tools/m2_host/m2_trace.cpp
    "${R3NR_ROOT}/tools/m2_host/r3hd_swirl.cpp"
    "${R3NR_ROOT}/tools/m2_host/r3hd_music_splice.cpp"
)
target_include_directories(r3hd PRIVATE "${R3HD_TREE}" "${CMAKE_CURRENT_SOURCE_DIR}/src" "${R3NR_ROOT}/tools/m2_host"
    "${R3NR_ROOT}/tools/linux/compat" "${R3NR_ROOT}/tools")
target_link_libraries(r3hd PRIVATE r3hd_recomp rex::runtime)
target_compile_options(r3hd PRIVATE -ffp-contract=off -fno-strict-aliasing)

# The native renderer, as on the other systems; its shared hooks need it.
set(R3NR "${R3NR_ROOT}/tools/native_renderer")
set(R3NR_EXT "${R3NR_ROOT}/external" CACHE PATH "Folder with plume (with patches/plume-ps4.patch) and smaa")
set(R3NR_SHADER_DIR "${CMAKE_BINARY_DIR}/native_shaders" CACHE PATH "Path to generated native_shaders directory")
if(NOT EXISTS "${R3NR_SHADER_DIR}/shaders.cmake")
    message(FATAL_ERROR "No renderer shaders in ${R3NR_SHADER_DIR}: run ports/ps4/ps4_build.py shaders")
endif()
include("${R3NR_SHADER_DIR}/shaders.cmake")

add_library(r3_plume STATIC
    "${R3NR_EXT}/plume/plume_vulkan.cpp"
)
target_include_directories(r3_plume PUBLIC
    "${R3NR_EXT}/plume"
    "${R3NR_EXT}/plume/contrib/volk"
    "${R3NR_EXT}/plume/contrib/Vulkan-Headers/include"
    "${R3NR_EXT}/plume/contrib/VulkanMemoryAllocator/include"
)
target_include_directories(r3_plume PRIVATE
    "${PS4_KIT_DIR}/gpu"
    "${PS4_MESA_SRC}/include"
)
target_compile_options(r3_plume PRIVATE -Wno-error -Wno-unused-function -ffp-contract=off -fno-strict-aliasing)

set(R3NR_SOURCES
    guest_hooks renderer texture_decode app_bridge baked_occlusion block_compression
    level_geometry occlusion_bake occlusion_tracer scene_skip texture_replacement
    title_shaders gpu_vulkan platform_linux
)
list(TRANSFORM R3NR_SOURCES PREPEND "${R3NR}/src/")
list(TRANSFORM R3NR_SOURCES APPEND ".cpp")
list(APPEND R3NR_SOURCES "${R3NR}/sdk/r3_null_graphics.cpp")

target_sources(r3hd PRIVATE ${R3NR_SOURCES} ${R3NR_SHADER_SOURCES})
target_include_directories(r3hd PRIVATE
    "${R3NR}/src"
    "${R3NR_EXT}"
    "${R3NR_SHADER_DIR}"
    "${REXSDK_DIR}/thirdparty/stb"
    "${REXSDK_DIR}/thirdparty/xxHash"
)
target_compile_definitions(r3hd PRIVATE R3HD_NATIVE_RENDERER=1 NOMINMAX WIN32_LEAN_AND_MEAN)
set_source_files_properties(${R3NR_SOURCES} PROPERTIES
    COMPILE_OPTIONS "-Wno-error;-Wno-unused-function;-ffp-contract=off;-fno-strict-aliasing"
)
target_link_libraries(r3hd PRIVATE r3_plume)

rexglue_configure_target(r3hd GPU_PLUGINS xenos)
ps4_kit_link_mesa(r3hd)
ps4_kit_app(r3hd)
# Pull in libc getaddrinfo when PS4_KIT_NETFS is OFF so __real_getaddrinfo is never left as an import.
target_link_options(r3hd PRIVATE --undefined=getaddrinfo)
target_link_libraries(r3hd PRIVATE -lkernel_sys -lSceNpTrophy -lSceSaveData)
