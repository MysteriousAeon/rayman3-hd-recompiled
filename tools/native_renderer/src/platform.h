// Operating system functions of the native renderer: files, threads, timers and the game window.
#pragma once

#include <chrono>
#include <cstdio>
#include <filesystem>

#include "plume_render_interface_types.h"

namespace r3plume::platform {

std::FILE* Open(const std::filesystem::path& path, const char* mode);
// The cache folder of the game home (next to bin/), or the folder of the program.
std::filesystem::path CacheFolder();
// A path in an environment variable, empty if it is not set.
std::filesystem::path PathFromEnvironment(const char* name);

enum class Priority { kBelowNormal, kLowest };
void SetThreadPriority(Priority priority);
void LocalTime(int& hour, int& minute, int& second, int& millisecond);
// Sleeps until `due`, the last part of it actively: accurate to some 10 us.
void WaitUntil(std::chrono::steady_clock::time_point due);

// window: r3port::GameWindow().
plume::RenderWindow SwapChainWindow(void* window);
bool WindowSize(void* window, int& width, int& height);  // false: the window was destroyed
void PumpMessages();  // messages of the renderer thread (Windows)
double RefreshRate(void* window);  // Hz, 0 = unknown
bool KeyHeld(int key);  // virtual key code, while the game window is active
void ErrorBox(void* window, const char* text);

}  // namespace r3plume::platform
