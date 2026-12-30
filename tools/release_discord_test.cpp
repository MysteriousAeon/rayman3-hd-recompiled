#define R3HD_DISCORD_TEST
#include "m2_host/r3hd_discord.h"
#include <chrono>
#include <iostream>
#include <string>
#if !defined(_WIN32)
#include <dirent.h>
#endif

// Handles (Windows) or open files (elsewhere) of this process: none may stay behind.
static unsigned OpenHandles() {
#if defined(_WIN32)
  DWORD n = 0;
  GetProcessHandleCount(GetCurrentProcess(), &n);
  return n;
#else
  unsigned n = 0;
  DIR* folder = opendir("/dev/fd");
  while (folder && readdir(folder)) ++n;
  if (folder) closedir(folder);
  return n;
#endif
}
static void Set(const char* name, const char* value) {
#if defined(_WIN32)
  SetEnvironmentVariableA(name, value);
  _putenv_s(name, value);  // CRT getenv uses its own environment snapshot.
#else
  *value ? setenv(name, value, 1) : unsetenv(name);
#endif
}

static int Test(const r3hd::discord_ipc::Prefix& prefix, int milliseconds) {
  Set("R3HD_NONINTRUSIVE", "1");
  if (r3hd::DiscordPresence::Enabled()) return 3;
  Set("R3HD_NONINTRUSIVE", "");
  Set("R3HD_DISCORD", "off");
  if (r3hd::DiscordPresence::Enabled()) return 4;
  Set("R3HD_DISCORD", "on");
  if (!r3hd::DiscordPresence::Enabled()) return 5;
#if !defined(_WIN32)
  // Where a client is looked for: the runtime folder first, each folder once, nothing relative.
  Set("XDG_RUNTIME_DIR", "/run/user/1000"), Set("TMPDIR", "/tmp"), Set("TMP", "here"), Set("TEMP", "");
  const auto places = r3hd::discord_ipc::Places();
  if (places.size() != 8 || places[0] != "/run/user/1000/discord-ipc-" ||
      places[1] != "/run/user/1000/app/com.discordapp.Discord/discord-ipc-" || places[4] != "/tmp/discord-ipc-")
    return 7;
#endif
  // Warm up the CRT thread machinery before comparing live handles.
  std::thread([] {}).join();
  const unsigned before = OpenHandles();
  r3hd::DiscordPresence presence;
  presence.StartTest(prefix);
  presence.StartTest(prefix); // idempotent
  std::this_thread::sleep_for(std::chrono::milliseconds(milliseconds));
  const auto time = std::chrono::steady_clock::now();
  presence.Stop();
  presence.Stop();
  const auto elapsed =
      std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - time).count();
  const unsigned after = OpenHandles();
  std::cout << "{\"stop_ms\":" << elapsed << ",\"handles_before\":" << before
            << ",\"handles_after\":" << after << "}" << std::endl;
  return elapsed < 1000 && after == before ? 0 : 6;
}

#if defined(_WIN32)
int wmain(int argc, wchar_t** argv) { return argc == 3 ? Test(argv[1], _wtoi(argv[2])) : 2; }
#else
int main(int argc, char** argv) { return argc == 3 ? Test(argv[1], std::atoi(argv[2])) : 2; }
#endif
