// G6-P206 (D-433): POSIX C++ unit tests for modernized Linux runtime primitives:
// 1. m16_vblank.h PosixVblankEvent instant wakeup (SignalVblank / RegisterWait)
// 2. g6p191_native120_vblank.h POSIX SleepUntilVblank and RunCappedVblankLoop
// 3. g6p191_native120_pacer.h POSIX PacerState + MonotonicNowNs
// Compile with -DR3HD_TEST_HOST_PART to run the m2_host/r3hd_native120.h POSIX PageCache test.
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <sys/mman.h>
#include <thread>

#include <rex/logging.h>

#if defined(R3HD_TEST_HOST_PART)
#define REX_LOGGING_H_STUB 1
#define REXLOG_WARN(...) ((void)0)
#include "m2_host/r3hd_native120.h"

int main() {
  // POSIX PageCache via /proc/self/maps (RW, RO, unmapped).
  void* mem = mmap(nullptr, 192u * 1024u, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  assert(mem != MAP_FAILED);
  uintptr_t aligned = (reinterpret_cast<uintptr_t>(mem) + 0xFFFFu) & ~uintptr_t(0xFFFFu);
  uint8_t* base = reinterpret_cast<uint8_t*>(aligned - 0x10000u);

  r3hd_native120::PageCache cache;
  assert(cache.Readable(base, 0x10000u, 64));
  assert(cache.Writable(base, 0x10000u, 64));

  assert(mprotect(reinterpret_cast<void*>(aligned), 0x10000u, PROT_READ) == 0);
  cache.Clear();
  assert(cache.Readable(base, 0x10000u, 64));
  assert(!cache.Writable(base, 0x10000u, 64));

  assert(munmap(mem, 192u * 1024u) == 0);
  cache.Clear();
  assert(!cache.Readable(base, 0x10000u, 64));
  std::printf("ok   native120 POSIX PageCache RW/RO/unmapped\n");
  std::printf("G6P206_POSIX_HOST_TEST PASS checks=1\n");
  return 0;
}
#else
#include "m16_vblank.h"
#include "g6p191_native120_vblank.h"
#define REX_LOGGING_H_STUB 1
#include "g6p191_native120_pacer.h"

static uint64_t MonoUs() {
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return uint64_t(ts.tv_sec) * 1000000ull + uint64_t(ts.tv_nsec) / 1000ull;
}

int main() {
  // 1. M16 POSIX VblankEvent wakes waiter promptly (< 500 ms vs 2000 ms timeout).
  {
    std::atomic<bool> woke{false};
    const uint64_t t0 = MonoUs();
    std::thread waiter([&] {
      const bool waited = m16vb::RegisterWait(2000u * 0x100u, true, 0x82000000u);
      assert(waited);
      woke.store(true);
    });
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
    m16vb::SignalVblank();
    waiter.join();
    const uint64_t dt_ms = (MonoUs() - t0) / 1000ull;
    assert(woke.load());
    assert(dt_ms < 500);
    std::printf("ok   m16_vblank POSIX condvar wakeup (%llu ms)\n", (unsigned long long)dt_ms);
  }

  // 2. G6-P191 POSIX SleepUntilVblank (short 2 ms sleep).
  {
    const uint64_t t0 = MonoUs();
    r3hd_native120::SleepUntilVblank(t0 + 2000ull, 1000000ull, MonoUs);
    const uint64_t dt = MonoUs() - t0;
    assert(dt >= 1500ull);
    std::printf("ok   native120 POSIX SleepUntilVblank (%llu us)\n", (unsigned long long)dt);
  }

  // 3. G6-P196 POSIX RunCappedVblankLoop delivers frames on 120 Hz grid and exits cleanly.
  {
    std::atomic<int> fires{0};
    std::atomic<bool> running{true};
    r3hd_native120::RunCappedVblankLoop(
        [&] { return running.load(); },
        [&] {
          if (++fires >= 5) running.store(false);
        },
        [](uint64_t) {},
        MonoUs,
        [] { return true; },
        1000000ull,
        240u,  // 120 Hz (rate_x2 = 240)
        600ull);
    assert(fires.load() >= 5);
    std::printf("ok   native120 POSIX RunCappedVblankLoop (fires=%d)\n", fires.load());
  }

  // 4. PacerState locks cleanly at 144 Hz.
  {
    r3hd_native120::PacerState st;
    const double period = 1000000.0 / 144.0;
    r3hd_native120::PaceDecision last{};
    for (int i = 0; i < 8; ++i) {
      last = st.Plan(100000.0 + i * period, 144.0, 600.0);
    }
    assert(last.locked && !last.late && last.wait_us > 0);
    std::printf("ok   native120 PacerState 144 Hz lock (wait=%lld us)\n", (long long)last.wait_us);
  }

  std::printf("G6P206_POSIX_SDK_TEST PASS checks=4\n");
  return 0;
}
#endif
