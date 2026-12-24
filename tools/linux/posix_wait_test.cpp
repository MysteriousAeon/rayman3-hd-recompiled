// WaitMultiple of the runtime on Linux (tools/r3hd_posix_wait_patch.py): processor use, delay and lost signals.
#include <rex/thread.h>

#include <atomic>
#include <chrono>
#include <cstdio>
#include <ctime>
#include <thread>

using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
namespace rt = rex::thread;

static double CpuSeconds() {
  timespec t;
  clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
  return t.tv_sec + t.tv_nsec * 1e-9;
}

int main() {
  // 1. Timeouts of 1 ms in a row must sleep.
  auto e1 = rt::Event::CreateAutoResetEvent(false), e2 = rt::Event::CreateAutoResetEvent(false);
  rt::WaitHandle* two[] = {e1.get(), e2.get()};
  const double cpu = CpuSeconds();
  const auto start = Clock::now();
  int timeouts = 0;
  while (Clock::now() - start < 1s) timeouts += rt::WaitAny(two, 2, false, 1ms).first == rt::WaitResult::kTimeout;
  const double used = CpuSeconds() - cpu;

  // 2. Delay between a signal and the end of the wait.
  std::atomic<int64_t> set{0};
  double delay = 0;
  std::thread signaler([&] {
    for (int i = 0; i < 200; ++i) {
      std::this_thread::sleep_for(3ms);
      set = Clock::now().time_since_epoch().count();
      e2->Set();
    }
  });
  int wrong = 0;
  for (int i = 0; i < 200; ++i) {
    const auto r = rt::WaitAny(two, 2, false, 2s);
    wrong += r.first != rt::WaitResult::kSuccess || r.second != 1;
    delay += double(Clock::now().time_since_epoch().count() - set) * 1e-3 / 200;
  }
  signaler.join();

  // 3. No signal is lost: two semaphores, four producers, three consumers; all of it must arrive.
  constexpr int kEach = 20000;
  auto s1 = rt::Semaphore::Create(0, 1 << 30), s2 = rt::Semaphore::Create(0, 1 << 30);
  auto stop = rt::Event::CreateManualResetEvent(false);
  std::atomic<int> taken{0};
  auto consume = [&] {
    rt::WaitHandle* h[] = {s1.get(), s2.get(), stop.get()};
    for (;;) {
      const auto r = rt::WaitAny(h, 3, false, std::chrono::milliseconds::max());
      if (r.first != rt::WaitResult::kSuccess || r.second == 2) return;
      ++taken;
    }
  };
  std::thread consumers[3], producers[4];
  for (auto& t : consumers) t = std::thread(consume);
  for (int p = 0; p < 4; ++p)
    producers[p] = std::thread([&, p] { for (int i = 0; i < kEach; ++i) (p & 1 ? s1 : s2)->Release(1, nullptr); });
  for (auto& t : producers) t.join();
  const auto limit = Clock::now() + 20s;
  while (taken < 4 * kEach && Clock::now() < limit) std::this_thread::sleep_for(1ms);
  stop->Set();
  for (auto& t : consumers) t.join();

  // 4. WaitAll needs both.
  auto a = rt::Event::CreateAutoResetEvent(false), b = rt::Event::CreateAutoResetEvent(false);
  rt::WaitHandle* both[] = {a.get(), b.get()};
  std::thread later([&] { a->Set(); std::this_thread::sleep_for(20ms); b->Set(); });
  const auto t0 = Clock::now();
  const bool all = rt::WaitAll(both, 2, false, 2s) == rt::WaitResult::kSuccess && Clock::now() - t0 > 15ms;
  later.join();

  std::printf("cpu %.1f %% of a core in %d timeouts, delay %.0f us, wrong %d, lost %d, wait all %d\n", used * 100, timeouts,
              delay, wrong, 4 * kEach - taken.load(), int(all));
  const bool ok = used < 0.10 && timeouts > 300 && delay < 400 && !wrong && taken == 4 * kEach && all;
  std::puts(ok ? "PASS" : "FAIL");
  return ok ? 0 : 1;
}
