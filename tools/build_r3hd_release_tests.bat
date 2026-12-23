@echo off
rem D-101 / D-102 host tests: DualSense policy with a mock pad, achievement display text; D-115: the controller
rem button map; D-138: the mouse state and camera mapping (no SDK, no device, no game).
setlocal
cd /d "%~dp0.."
if not exist private\work\ds mkdir private\work\ds
rem Reuse the full replay's toolchain. Repeated vcvars calls grow PATH until cmd aborts.
if defined VCToolsInstallDir if defined WindowsSdkDir (
  where clang++ >nul 2>nul
  if not errorlevel 1 goto toolchain_ready
)
call tools\devenv.bat where clang++ >nul || exit /b 1
:toolchain_ready
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_dualsense_test.cpp -o private\work\ds\r3hd_dualsense_test.exe || exit /b 1
private\work\ds\r3hd_dualsense_test.exe || exit /b 1
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_achtext_test.cpp -o private\work\ds\r3hd_achtext_test.exe || exit /b 1
private\work\ds\r3hd_achtext_test.exe || exit /b 1
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_padmap_test.cpp -o private\work\ds\r3hd_padmap_test.exe || exit /b 1
private\work\ds\r3hd_padmap_test.exe || exit /b 1
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_mouse_test.cpp -o private\work\ds\r3hd_mouse_test.exe || exit /b 1
private\work\ds\r3hd_mouse_test.exe || exit /b 1
rem G6-P205 (D-432): the controller stick deadzones and camera sensitivity.
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_padtune_test.cpp -o private\work\ds\r3hd_padtune_test.exe || exit /b 1
private\work\ds\r3hd_padtune_test.exe || exit /b 1
rem D-141: the controller-speaker rule and XMA2 splitter; with a game data root, also the person's own clip.
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_ds_speaker_test.cpp -o private\work\ds\r3hd_ds_speaker_test.exe || exit /b 1
if defined R3HD_GAME_DIR (private\work\ds\r3hd_ds_speaker_test.exe "%R3HD_GAME_DIR%" || exit /b 1) else (private\work\ds\r3hd_ds_speaker_test.exe || exit /b 1)
rem G6-P221 (D-450): the table of live settings and the texture pages it refreshes.
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_live_test.cpp -o private\work\ds\r3hd_live_test.exe || exit /b 1
private\work\ds\r3hd_live_test.exe || exit /b 1
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_live_textures_test.cpp -o private\work\ds\r3hd_live_textures_test.exe || exit /b 1
private\work\ds\r3hd_live_textures_test.exe || exit /b 1
clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools\r3hd_live_apply_test.cpp -o private\work\ds\r3hd_live_apply_test.exe || exit /b 1
private\work\ds\r3hd_live_apply_test.exe || exit /b 1
python tools\g6p221_live_settings_regression.py private\work\ds\r3hd_live_apply_test.exe || exit /b 1
python tools\r3hd_achievements.py selftest || exit /b 1
echo R3HD_RELEASE_TESTS_OK
