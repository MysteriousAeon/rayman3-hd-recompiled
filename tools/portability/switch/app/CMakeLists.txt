cmake_minimum_required(VERSION 3.25)
# The Switch study executable: the runtime and the translated game in one file (a homebrew program loads no libraries).
#   SDK     the merged runtime of merge.sh, with switch_fixes.py applied
#   TREE    the private translated game (the Linux tree);  HOST_SRC  its own start files with switch_fixes.py applied
#   REPO    this repository, for its Linux build's headers
project(r3hd LANGUAGES C CXX ASM VERSION 0.0.1)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_subdirectory("${SDK}" sdk EXCLUDE_FROM_ALL)

set(GEN "${TREE}/generated/default")
include("${GEN}/sources.cmake")
set(INCLUDES "${TREE}" "${TREE}/src" "${GEN}" "${REPO}/tools/linux/compat" "${SDK}/thirdparty/inja/third_party/include")
add_library(r3hd_recomp OBJECT ${GENERATED_SOURCES})
target_include_directories(r3hd_recomp PRIVATE ${INCLUDES})
target_link_libraries(r3hd_recomp PRIVATE rex::runtime)
target_compile_options(r3hd_recomp PRIVATE -w -include "${CMAKE_CURRENT_SOURCE_DIR}/../shims/gcc_names.h")
rexglue_apply_target_settings(r3hd_recomp)

set(HOST "${HOST_SRC}/main.cpp" "${HOST_SRC}/m2_trace.cpp" "${REPO}/tools/linux/game/lma_banner.cpp"
    "${CMAKE_CURRENT_SOURCE_DIR}/first_check.c" "${CMAKE_CURRENT_SOURCE_DIR}/report_file.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/thread_pointer.c")
foreach(f r3hd_swirl r3hd_music_splice r3hd_enemy_outfits)
  if(EXISTS "${HOST_SRC}/${f}.cpp")
    list(APPEND HOST "${HOST_SRC}/${f}.cpp")
  endif()
endforeach()
add_executable(r3hd ${HOST})
target_include_directories(r3hd SYSTEM BEFORE PRIVATE "${SDK}/switch_compat")
target_include_directories(r3hd PRIVATE "${HOST_SRC}" ${INCLUDES})
target_compile_options(r3hd PRIVATE -w $<$<COMPILE_LANGUAGE:CXX>:-include$<SEMICOLON>${CMAKE_CURRENT_SOURCE_DIR}/../shims/gcc_names.h>)
target_link_libraries(r3hd PRIVATE r3hd_recomp rex::runtime)
if(R3HD_NATIVE_RENDERER_LIB)
  target_compile_definitions(r3hd PRIVATE R3HD_NATIVE_RENDERER=1)
  target_include_directories(r3hd PRIVATE "${REPO}/tools/native_renderer/src")
  target_sources(r3hd PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/native_check.cpp")
  target_link_libraries(r3hd PRIVATE "-Wl,--whole-archive" "${R3HD_NATIVE_RENDERER_LIB}" "-Wl,--no-whole-archive")
endif()
rexglue_configure_target(r3hd GPU_PLUGINS xenos)
target_link_options(r3hd PRIVATE "LINKER:-Map=${CMAKE_BINARY_DIR}/r3hd.map" "LINKER:--wrap=threadCreate")   # thread_pointer.c
if(R3HD_SWITCH_ICON AND EXISTS "${R3HD_SWITCH_ICON}")
  rexglue_switch_add_nro(r3hd NAME "Rayman 3 HD Recompiled" AUTHOR "Rayman 3 HD Recompiled" VERSION "2.0.0" ICON "${R3HD_SWITCH_ICON}")
else()
  rexglue_switch_add_nro(r3hd NAME "Rayman 3 HD Recompiled" AUTHOR "Rayman 3 HD Recompiled" VERSION "2.0.0")
endif()
