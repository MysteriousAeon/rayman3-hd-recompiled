@echo off
rem Milestone 8 build: replay M2 through M8 at the pinned SDK revision.
rem Retains exception, callback, nonlocal-flow, input and capture regressions; adds the crash-report regression
rem and the M10 keyboard confirm / cancel regression (Escape = pad B); M11 adds the shutdown-order patch and
rem its regression (D-034); M12 adds the host memory patch and its regression (D-038);
rem M13 adds the test-level gate regression (D-040); M15 adds the resolution-chain instrumentation patch and
rem the rendering-resolution regression (D-042); M16 adds the vblank-delivery / achievements-entry patch, the
rem input-gate test and the M16 regression (D-043, D-044, D-045).
rem M17 adds the read-only frame-trace patch and the M17 regression (D-046).
rem M20 adds the staged save-replacement patch, its fault-injection test and the M20 regression (D-049).
rem M21 adds the cursor-rule / time-zone patch, its host test and the M21 regression (D-050).
rem M32 adds the keyboard-map patch (modifier keys, hidden key source), its driver test and the M32 regression (D-069).
rem M31 adds the window-size / video-mode and bounded-diagnostics patch, the r3hd.exe icon and the M31 regression (D-068).
rem M44 adds the optional gameplay voice-subtitle patch (experimental, off by default) and the M44 regression (D-081).
rem M49 adds the keyboard Walk key (m49_runtime_patch.py) and its regression m49_regression.py (D-088).
rem M50 removes the kernel key 0x19 this title cannot use (m50_runtime_patch.py, last in the chain, D-089).
rem M46 builds FFmpeg and libmspack as their own DLLs (m46_runtime_patch.py) and checks them (m46_lgpl.py, D-084).
rem M45 replaces AMD's DXBC checksum by the DXC-derived container hash (m45_runtime_patch.py) and its regression (D-083).
rem M36 adds the grown-VS.sub patch (m36_runtime_patch.py; tests in m33_mod_overlay_test) and the M36 regression (D-073).
rem D-101 / D-102 add r3hd_dualsense_patch.py (last: DualSense light bar / R2, achievement display text and glyphs)
rem and build_r3hd_release_tests.bat (mock-pad policy and display-text tests).
rem D-139 adds r3hd_pcset_patch.py (the in-game PC Settings input gate and pointer hook) and r3hd_pcset_regression.py.
rem LX-1 (E-374) adds r3hd_thread_teardown_patch.py (POSIX-only threading_posix.cpp; a never-resumed suspended thread no
rem longer blocks its destruction at Exit Game) and its WSL/Linux test tools\linux\thread_teardown_test.py (skips without WSL).
rem LX-3 (E-374) adds r3hd_vulkan_parity_patch.py (last: the D3D12 UVS / M23 IssueDraw block copied into the Vulkan backend,
rem which Windows does not compile) and r3hd_vulkan_parity_regression.py; LX-2 adds the Linux launcher test test_r3hd_play.py.
rem LX-6 (E-377) adds r3hd_xex_case_patch.py (last: the entrypoint pre-check accepts Default.xex on POSIX like the guest
rem VFS; Windows tokens and lines unchanged) and r3hd_xex_case_regression.py.
rem D-115 adds r3hd_padmap_patch.py (after it: the controller button map), its host test and r3hd_padmap_regression.py.
rem D-150 adds hdl_runtime_patch.py (after M23: the optional HD+ red-correction bypass, off by default) and hdl_regression.py.
rem D-158 adds uvs_runtime_patch.py (after hdl: the optional lit UV scroll, off by default) and uvs_regression.py.
rem M23 adds the optional two-layer surface correction patch (off by default), its test and regression (D-052),
rem and the hidden-run haptics safeguard with its test and regression (D-053).
setlocal
cd /d "%~dp0.."
rem Set the toolchain environment once. Calling tools\devenv.bat per step re-runs vcvars,
rem grows PATH each time and makes the fifth call abort silently (E-22).
rem M27: R3HD_VCVARS / R3HD_LLVM_BIN override the pinned install paths (config\build\toolchain.json); a missing
rem toolchain stops the build here instead of failing later without a message.
if not defined R3HD_VCVARS set "R3HD_VCVARS=C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not defined R3HD_LLVM_BIN set "R3HD_LLVM_BIN=C:\Program Files\LLVM\bin"
if not exist "%R3HD_VCVARS%" echo M8_BUILD_FAIL vcvars64.bat not found; set R3HD_VCVARS or see tools\r3hd_build_doctor.py & exit /b 1
if not exist "%R3HD_LLVM_BIN%\clang++.exe" echo M8_BUILD_FAIL clang++.exe not found; set R3HD_LLVM_BIN or see tools\r3hd_build_doctor.py & exit /b 1
call "%R3HD_VCVARS%" >nul 2>&1
rem M28 (D-062): R3HD_GAME_DIR = the extracted game data root (default: the developer layout); R3HD_JOBS = parallel
rem compile jobs for every step (default 4 for the SDK and tests, 6 for the game); R3HD_BUILD_MODE=user skips the
rem developer target audit (decrypted-image input) and requires the pinned generated-code digest instead.
if not defined R3HD_GAME_DIR set "R3HD_GAME_DIR=%CD%\private\extracted\5841123F"
set "R3HD_J4=4"
set "R3HD_J6=6"
if defined R3HD_JOBS set "R3HD_J4=%R3HD_JOBS%"
if defined R3HD_JOBS set "R3HD_J6=%R3HD_JOBS%"
set "PATH=%R3HD_LLVM_BIN%;%PATH%"
rem G6-P251 (D-473): enough free disk space for the whole build, or no build at all.
python tools\r3hd_disk_preflight.py selftest || exit /b 1
python tools\r3hd_disk_preflight.py windows-build || exit /b 4
python tools\m2_runtime_patch.py || exit /b 1
python tools\m3_runtime_patch.py || exit /b 1
python tools\m4_runtime_patch.py || exit /b 1
python tools\m5_runtime_patch.py || exit /b 1
python tools\m6_runtime_patch.py || exit /b 1
python tools\m8_runtime_patch.py || exit /b 1
python tools\m10_runtime_patch.py || exit /b 1
python tools\m11_runtime_patch.py || exit /b 1
python tools\m11_repaint_patch.py || exit /b 1
python tools\m12_runtime_patch.py || exit /b 1
python tools\m15_runtime_patch.py || exit /b 1
python tools\m16_runtime_patch.py || exit /b 1
python tools\m17_runtime_patch.py || exit /b 1
python tools\m20_runtime_patch.py || exit /b 1
python tools\m21_runtime_patch.py || exit /b 1
python tools\m22_runtime_patch.py || exit /b 1
python tools\m23_runtime_patch.py || exit /b 1
python tools\hdl_runtime_patch.py || exit /b 1
python tools\uvs_runtime_patch.py || exit /b 1
python tools\m23_haptics_patch.py || exit /b 1
python tools\m24_runtime_patch.py || exit /b 1
python tools\m26_runtime_patch.py || exit /b 1
python tools\m31_runtime_patch.py || exit /b 1
python tools\m32_runtime_patch.py || exit /b 1
python tools\m33_runtime_patch.py || exit /b 1
python tools\m36_runtime_patch.py || exit /b 1
python tools\m44_runtime_patch.py || exit /b 1
python tools\m45_runtime_patch.py || exit /b 1
python tools\m46_runtime_patch.py || exit /b 1
python tools\m49_runtime_patch.py || exit /b 1
python tools\m50_runtime_patch.py || exit /b 1
rem G6-P75 (D-324): take back a superseded insert of the first G6-P75 build before the D-102 patch reads its block.
python tools\r3hd_pad_motors_patch.py migrate || exit /b 1
python tools\r3hd_dualsense_patch.py || exit /b 1
python tools\r3hd_padmap_patch.py || exit /b 1
python tools\r3hd_mouse_patch.py || exit /b 1
rem G6-P205 (D-432): controller stick deadzones and camera sensitivity (after the mouse: it reads its gameplay facts).
python tools\r3hd_padtune_patch.py || exit /b 1
python tools\r3hd_pcset_patch.py || exit /b 1
rem Linux only (exception_handler_posix.cpp): a crash that nobody answers for ends the program instead of freezing it (E-781).
python tools\r3hd_posix_crash_patch.py || exit /b 1
python tools\r3hd_thread_teardown_patch.py || exit /b 1
python tools\r3hd_vulkan_parity_patch.py || exit /b 1
python tools\r3hd_xex_case_patch.py || exit /b 1
python tools\r3hd_button_prompts_patch.py || exit /b 1
python tools\r3hd_beam_runtime_patch.py || exit /b 1
rem D-220: host display V-Sync for the D3D12 presenter (last; launch-time preference, off by default).
python tools\r3hd_display_vsync_patch.py || exit /b 1
rem D-221: HD+ out-of-range lock-on colour (last; read overlay before M33, off by default).
python tools\r3hd_lockon_runtime_patch.py || exit /b 1
rem G6-P75 (D-324): controller motors stopped when the game closes (last; window close and title exit).
python tools\r3hd_pad_motors_patch.py || exit /b 1
python tools\g6p152_sdl_order_runtime_patch.py || exit /b 1
python tools\g6p154_sdl_watch_runtime_patch.py || exit /b 1
rem G6-P79 (D-328): TEST-ONLY profile handoff prototype (last; inert without the hidden-test gate and its exact flag).
python tools\g6p79_profile_handoff_patch.py || exit /b 1
rem G6-P106 (D-345): fix SDL_DefaultAudioDeviceChanged logical_devices->prev corruption in pinned SDL-3.5.0-8bf3b72.
python tools\g6p106_sdl_audio_migration_patch.py || exit /b 1
rem G6-P109 (D-346): fix AudioSystem client lifetime (in-flight callback pinning, deferred teardown, slot reservation, bounds/null guards).
python tools\g6p109_audio_client_lifetime_patch.py || exit /b 1
rem G6-P127 / G6-P128 (D-362, D-363): HD+ Grand Minimus crown cutout (off unless R3HD_CROWN_CUTOUT=cutout, or diagnostic fallback R3HD_TEST_CROWN_BLEND=cutout when unset; 10 verified .lvl bundles, before M33).
python tools\g6p127_crown_blend_patch.py || exit /b 1
rem G6-P140 (D-370): native 3:2 (1.5x, 1920x1080) D3D12 renderer (recovered from G6-P89/P92; off by default).
python tools\g6p89_scale32_patch.py || exit /b 1
rem G6-P182: experimental opt-in 120 Hz D3D12 frame synthesis (inert unless R3HD_EXP_FRAMEGEN=1).
python tools\g6p182_framegen_patch.py || exit /b 1
rem G6-P190: log DXGI UMD graphics driver version once at D3D12 init.
python tools\g6p190_diag_runtime_patch.py || exit /b 1
rem G6-P191: strictly opt-in native 120 FPS vblank cadence prototype (inert unless R3HD_EXP_NATIVE_120 is set; mutually exclusive with R3HD_EXP_FRAMEGEN=1).
python tools\g6p191_native120_patch.py || exit /b 1
rem G6-P202 (D-428): mod-supplied larger textures in the D3D12 texture cache (inert without R3HD_TEXTURE_REPLACE).
python tools\g6p202_texture_replace_patch.py || exit /b 1
rem G6-P206 (D-433): Vulkan Present pacer, GPU adapter diagnostics/preference, and Vulkan high-res texture replacement.
python tools\g6p206_vulkan_modern_patch.py || exit /b 1
rem G6-P208 (D-435): native 3:2 (1.5x, 1920x1080) Vulkan renderer (off unless R3HD_RENDER_SCALE_3_2=1).
python tools\g6p208_vulkan_scale32_patch.py || exit /b 1
rem G6-P209 (D-436): optional Vulkan image-based Frame Generation (inert unless R3HD_EXP_FRAMEGEN is set).
python tools\g6p209_framegen_vulkan_patch.py || exit /b 1
rem G6-P210 (D-437): native 16:10 aspect ratio support (auto on 16:10 surfaces; inert on 16:9 and during Bink).
python tools\g6p210_aspect_patch.py || exit /b 1
rem G6-P215: probe RenderDoc only when already loaded (RTLD_NOLOAD / GetModuleHandleExW).
python tools\g6p215_renderdoc_noload_patch.py || exit /b 1
rem G6-P218 (D-447): XMA streams start at the guest's subframe and play to their end (R3HD_XMA_STREAM_END=legacy: SDK behaviour).
python tools\g6p218_xma_stream_end_patch.py || exit /b 1
rem The emulated D3D12 renderer on Qualcomm Adreno: vertex fetch through an R32_UINT view (black picture otherwise).
python tools\r3hd_adreno_patch.py || exit /b 1
rem G6-P221 (D-450): settings that change while the game runs (installs r3hd_live.h for the consumers above).
python tools\g6p221_live_settings_patch.py || exit /b 1
REM G6-P242 (D-466): 4x multisampling of the world, both renderers.
python tools\g6p242_msaa_patch.py || exit /b 1
REM G6-P243 (D-467): the render resolution of the running game, both renderers.
python tools\g6p243_live_scale_patch.py || exit /b 1
REM G6-P245 (D-468): the HUD as a mask for Frame Generation, both renderers.
python tools\g6p245_hud_mask_patch.py || exit /b 1
REM G6-P263 (D-490): Brightness (display gamma ramp, both renderers) and Vibration Strength.
python tools\r3hd_comfort_patch.py || exit /b 1
REM G6-P272 (D-501): Picture Scaling, the SDK's FSR 1 passes, both renderers.
python tools\r3hd_upscale_patch.py || exit /b 1
REM G6-P311 (D-540): shader constants outside c0..c255 read as zero; the card's fault records after a lost card.
python tools\g6p311_gpu_safety_patch.py || exit /b 1
REM G6-P313 (D-544): two Vulkan corrections of later official versions (window pipeline, compute writes).
python tools\g6p313_vulkan_upstream_patch.py || exit /b 1
rem Linux only (threading_posix.cpp): threads that wait for several objects sleep instead of polling (last).
python tools\r3hd_posix_wait_patch.py || exit /b 1
rem M29 (D-066): the binaries carry no absolute path of the build machine. Source paths (__FILE__, debug info) are
rem written relative to the repository and the PDB reference is the file name only. A repository path with a space
rem cannot be one compiler argument inside CMAKE_*_FLAGS, so there the map is left out (the binaries then keep it).
set "R3HD_PATHMAP=-ffile-prefix-map=%CD:\=/%=. -ffile-prefix-map=%CD%=."
if not "%CD: =%"=="%CD%" set "R3HD_PATHMAP="
if not defined R3HD_PATHMAP echo M29 note: the repository path contains a space; binaries keep absolute source paths
cmake -S external/rexglue-sdk -B external/rexglue-sdk/out/build/win-amd64 "-DCMAKE_C_FLAGS=-march=x86-64-v2 %R3HD_PATHMAP%" "-DCMAKE_CXX_FLAGS=-march=x86-64-v2 %R3HD_PATHMAP%" "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,/pdbaltpath:%%_PDB%%" "-DCMAKE_EXE_LINKER_FLAGS=-Wl,/pdbaltpath:%%_PDB%%" >nul
if errorlevel 1 exit /b 1
cmake --build external/rexglue-sdk/out/build/win-amd64 --config Release --target rexglue rexgpu-xenos SDL3_test -j %R3HD_J4%
if errorlevel 1 exit /b 1
cmake --install external/rexglue-sdk/out/build/win-amd64 --config Release
if errorlevel 1 exit /b 1
python tools\m2_prepare.py prepare || exit /b 1
python tools\m3_prepare.py || exit /b 1
python tools\m4_prepare.py || exit /b 1
python tools\m5_prepare.py || exit /b 1
python tools\m6_prepare.py || exit /b 1
python tools\m8_prepare.py || exit /b 1
python tools\m10_prepare.py || exit /b 1
python tools\m11_prepare.py || exit /b 1
python tools\m16_prepare.py || exit /b 1
python tools\m18_prepare.py || exit /b 1
python tools\m20_prepare.py || exit /b 1
python tools\m21_prepare.py || exit /b 1
python tools\m23_prepare.py || exit /b 1
python tools\m26_prepare.py || exit /b 1
python tools\m31_prepare.py || exit /b 1
python tools\m32_prepare.py || exit /b 1
python tools\m33_prepare.py || exit /b 1
external\rexglue-sdk\out\win-amd64\Release\rexglue.exe --log-level debug codegen --ignore-stamp private/work/rex/r3hd_manifest.toml
if errorlevel 1 exit /b 1
python tools\m4_validate_emission.py || exit /b 1
python tools\r3hd_build_step.py audit || exit /b 1
cmake -S private/work/rex -B private/work/rex/out/build/win-amd64-release -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang++ "-DCMAKE_PREFIX_PATH=%CD%/external/rexglue-sdk/out/install/win-amd64" "-DCMAKE_CXX_FLAGS=%R3HD_PATHMAP%" "-DCMAKE_EXE_LINKER_FLAGS=-Wl,/pdbaltpath:%%_PDB%%"
if errorlevel 1 exit /b 1
cmake --build private/work/rex/out/build/win-amd64-release --target r3hd -j %R3HD_J6%
if errorlevel 1 exit /b 1
copy /y external\rexglue-sdk\out\install\win-amd64\bin\*.dll private\work\rex\out\build\win-amd64-release\ >nul
cmake --build private/work/rex/out/build/win-amd64-release --target m26_texture_orient_test m23_haptics_test m23_water_test m21_host_test m20_save_commit_test m18_revisit_test m16_sysui_test m10_input_test m8_crash_test m6_input_test m2_nonlocal_test m3_exception_test m4_exception_test m4_generated_test m4_input_test m32_keymap_test m33_mod_overlay_test -j %R3HD_J4%
if errorlevel 1 exit /b 1
private\work\rex\out\build\win-amd64-release\m2_nonlocal_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m3_exception_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m4_exception_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m4_generated_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m4_input_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m6_input_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m10_input_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m16_sysui_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m18_revisit_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m20_save_commit_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m21_host_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m23_water_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m23_haptics_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m26_texture_orient_test.exe || exit /b 1
private\work\rex\out\build\win-amd64-release\m33_mod_overlay_test.exe || exit /b 1
if exist "%R3HD_GAME_DIR%\GAMEDATAbin\fact_55\fact_55_2.btf" private\work\rex\out\build\win-amd64-release\m26_texture_orient_test.exe "%R3HD_GAME_DIR%\GAMEDATAbin\fact_55\fact_55_2.btf" || exit /b 1
if exist "%R3HD_GAME_DIR%\GAMEDATAbin\swamp_50\swamp_50_2.btf" private\work\rex\out\build\win-amd64-release\m26_texture_orient_test.exe "%R3HD_GAME_DIR%\GAMEDATAbin\swamp_50\swamp_50_2.btf" || exit /b 1
rem M30 (D-067): the Settings launcher (tools\launcher; static runtime, no PDB), staged into the installer payload.
call tools\launcher\build_launcher.bat || exit /b 1
python tools\m6_capture_regression.py || exit /b 1
python tools\combo_playable_binding_regression.py || exit /b 1
python tools\m8_crash_regression.py || exit /b 1
python tools\m9_license_regression.py || exit /b 1
python tools\m11_shutdown_regression.py || exit /b 1
python tools\m12_memory_regression.py || exit /b 1
python tools\m13_testlevel_regression.py || exit /b 1
python tools\m14_scenario_regression.py || exit /b 1
python tools\m15_resolution_regression.py || exit /b 1
python tools\m16_regression.py || exit /b 1
python tools\m17_regression.py || exit /b 1
python tools\m18_regression.py || exit /b 1
python tools\combo_countdown_regression.py || exit /b 1
python tools\m20_regression.py || exit /b 1
python tools\m21_regression.py || exit /b 1
python tools\m22_regression.py || exit /b 1
python tools\m23_regression.py || exit /b 1
python tools\hdl_regression.py || exit /b 1
python tools\linux\test_red_correction_upload.py || exit /b 1
python tools\uvs_regression.py || exit /b 1
python tools\m5_vb_residency_regression.py || exit /b 1
rem LM-A (D1-D4): both M4 backends on the synthetic suite and on real extracted owners (incl. the setjmp owners).
python tools\m4_portable_test.py || exit /b 1
python tools\m4_real_owner_test.py || exit /b 1
python tools\linux\thread_teardown_test.py || exit /b 1
python tools\r3hd_vulkan_parity_regression.py || exit /b 1
python tools\r3hd_xex_case_regression.py || exit /b 1
python tools\linux\test_r3hd_play.py || exit /b 1
python tools\m23_haptics_regression.py --binaries || exit /b 1
python tools\m24_regression.py || exit /b 1
python tools\m26_regression.py || exit /b 1
python tools\r3hd_intake.py selftest || exit /b 1
python tools\m27_settings_regression.py || exit /b 1
python tools\r3hd_bootstrap.py selftest || exit /b 1
python tools\r3hd_build_step.py selftest || exit /b 1
python tools\r3hd_release_audit.py selftest || exit /b 1
python tools\m28_portable_regression.py || exit /b 1
python tools\m29_installer_regression.py || exit /b 1
call tools\build_utf8_path_test.bat || exit /b 1
python tools\r3hd_portable_regression.py || exit /b 1
python tools\r3hd_portable_preflight_regression.py || exit /b 1
python tools\r3hd_portable_lgpl_regression.py || exit /b 1
python tools\m30_launcher_regression.py || exit /b 1
python tools\combo_settings_regression.py || exit /b 1
python tools\m31_regression.py || exit /b 1
python tools\m32_regression.py || exit /b 1
python tools\r3hd_mods.py selftest || exit /b 1
python tools\g6p239_damaged_mods_regression.py || exit /b 1
python tools\m33_regression.py || exit /b 1
python tools\m34_regression.py || exit /b 1
python tools\m35_regression.py || exit /b 1
python tools\m36_regression.py || exit /b 1
python tools\m37_regression.py || exit /b 1
python tools\m38_regression.py || exit /b 1
python tools\m39_regression.py || exit /b 1
python tools\m47_regression.py || exit /b 1
python tools\m43_regression.py || exit /b 1
python tools\m44_regression.py || exit /b 1
python tools\m45_regression.py --build-tree || exit /b 1
python tools\m46_lgpl.py check --build-tree || exit /b 1
python tools\m49_regression.py || exit /b 1
python tools\g6p191_native120_unit.py || exit /b 1
python tools\r3hd_modkit.py selftest || exit /b 1
python tools\r3hd_bundled_mods.py selftest || exit /b 1
call tools\build_discord_test.bat || exit /b 1
call tools\build_release_ux_tests.bat || exit /b 1
call tools\build_r3hd_release_tests.bat || exit /b 1
python tools\release_discord_settings_test.py || exit /b 1
python tools\release_dualsense_settings_test.py || exit /b 1
python tools\r3hd_padmap_regression.py || exit /b 1
python tools\r3hd_padtune_regression.py || exit /b 1
python tools\r3hd_mouse_feature_regression.py || exit /b 1
python tools\r3hd_pcset_regression.py || exit /b 1
call tools\build_button_prompt_test.bat || exit /b 1
python tools\button_prompt_module_test.py --bin private\work\rex\out\build\win-amd64-release || exit /b 1
python tools\button_prompt_settings_test.py || exit /b 1
python tools\button_prompt_bundle_test.py || exit /b 1
python tools\mod_prompt_precedence_test.py || exit /b 1
python tools\g6p236_painted_pages_regression.py || exit /b 1
python tools\g6p220_glyphs_regression.py || exit /b 1
call tools\build_swirl_test.bat || exit /b 1
call tools\build_beam_test.bat || exit /b 1
rem G6-P251: everything big is written by now; what follows are tests.
python tools\r3hd_disk_preflight.py after windows-build
call tools\build_display_vsync_test.bat || exit /b 1
call tools\build_lockon_test.bat || exit /b 1
call tools\build_pad_motors_test.bat || exit /b 1
call tools\build_comfort_test.bat || exit /b 1
python tools\g6p152_sdl_order_test.py || exit /b 1
python tools\g6p154_sdl_watch_test.py || exit /b 1
python tools\g6p79_handoff_regression.py || exit /b 1
python tools\g6p82_signin_notify_regression.py || exit /b 1
python tools\g6p106_sdl_audio_migration_regression.py || exit /b 1
python tools\g6p108_audio_client_lifetime_regression.py || exit /b 1
python tools\g6p127_crown_blend_regression.py || exit /b 1
python tools\g6p89_scale32_regression.py || exit /b 1
python tools\g6p141_scale32_acceptance.py || exit /b 1
python tools\g6p182_framegen_regression.py || exit /b 1
python tools\g6p190_crash_diagnostics_regression.py || exit /b 1
python tools\g6p202_texture_replace_regression.py || exit /b 1
python tools\g6p206_vulkan_modern_regression.py || exit /b 1
python tools\g6p208_vulkan_scale32_regression.py || exit /b 1
python tools\g6p210_aspect_regression.py || exit /b 1
python tools\g6p211_subtitle_bg_regression.py || exit /b 1
python tools\g6p215_renderdoc_regression.py || exit /b 1
python tools\g6p232_ultrawide_regression.py || exit /b 1
python tools\g6p235_picture_regression.py || exit /b 1
python tools\g6p242_msaa_regression.py || exit /b 1
python tools\g6p243_live_scale_regression.py || exit /b 1
python tools\g6p245_hud_mask_regression.py || exit /b 1
python tools\g6p218_seamless_loops_regression.py || exit /b 1
python tools\g6p270_saves_regression.py || exit /b 1
python tools\g6p272_upscale_regression.py || exit /b 1
python tools\g6p276_settings_file_regression.py || exit /b 1
python tools\g6p280_view_angle_regression.py || exit /b 1
python tools\g6p281_safe_graphics_regression.py || exit /b 1
python tools\g6p282_mod_lists_regression.py || exit /b 1
python tools\g6p283_performance_report_regression.py || exit /b 1
python tools\g6p284_slower_computer_regression.py || exit /b 1
python tools\g6p291_first_shaders_regression.py || exit /b 1
python tools\g6p295_subtitle_size_regression.py || exit /b 1
python tools\g6p301_object_copies_regression.py || exit /b 1
python tools\g6p311_gpu_safety_regression.py || exit /b 1
python tools\g6p313_vulkan_upstream_regression.py || exit /b 1
python tools\g6p312_console_setup_regression.py || exit /b 1
rem G6-P290 (D-519): no test opens a window on the person's desktop
python tools\g6p200_focus_safety_regression.py || exit /b 1
python tools\r3hd_adreno_regression.py || exit /b 1
echo M8_BUILD_OK
exit /b 0
