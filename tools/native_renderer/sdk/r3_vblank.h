// Vblank on request while V-Sync of the guest is off (--vsync=false). The title releases one frame per vblank
// (WAIT_REG_MEM in the command queue). The runtime then sends one every 1 ms and wakes up another 0.9 ms late on
// average, so at several hundred frames per second the title mostly waited for it. Here the queue thread asks for a
// vblank when it starts to wait. With V-Sync on (normal play, 60 Hz) nothing changes.
#pragma once
#include <atomic>
#include <chrono>

#include <rex/thread.h>
#if defined(_WIN32)
#include <windows.h>
#endif

namespace r3_vblank {
#if defined(_WIN32)
inline std::atomic<bool> g_pending{false};
inline HANDLE Event() {
  static const HANDLE event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
  return event;
}
// Command queue thread, on every turn of its wait loop.
inline void Request() {
  if (!g_pending.load(std::memory_order_relaxed) && !g_pending.exchange(true)) SetEvent(Event());
}
// Vblank thread, instead of a 1 ms sleep: true = send a vblank now, then call Done().
inline bool WaitRequest() { return WaitForSingleObject(Event(), 1) == WAIT_OBJECT_0; }
inline void Done() { g_pending.store(false); }
#else
inline void Request() {}
inline bool WaitRequest() {
  rex::thread::Sleep(std::chrono::milliseconds(1));
  return false;
}
inline void Done() {}
#endif
}  // namespace r3_vblank
