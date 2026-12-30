@echo off
rem G6-P263 (D-490): Brightness and Vibration Strength. The curve, the live change and the motor strength; no game, no controller.
setlocal
cd /d "%~dp0.."
set "CF_OUT=private\work\comfort"
if not exist %CF_OUT% mkdir %CF_OUT%
set "CF_CXX=clang++ -std=c++20 -O1 -Wall -Wextra -Werror -D_CRT_SECURE_NO_WARNINGS tools/r3hd_comfort_test.cpp -o %CF_OUT%\r3hd_comfort_test.exe"
rem Inside the full replay clang++ is already on PATH: reuse it (another devenv call can end the whole chain).
where clang++ >nul 2>nul
if errorlevel 1 (call tools\devenv.bat %CF_CXX%) else (%CF_CXX%)
if errorlevel 1 exit /b 1
%CF_OUT%\r3hd_comfort_test.exe || exit /b 1
exit /b 0
