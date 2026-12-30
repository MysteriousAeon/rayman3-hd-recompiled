// WaitMultiple of the runtime on Linux (tools/r3hd_posix_wait_patch.py): processor use, delay and lost signals.
// Every check holds on a busy machine too: processor time instead of clock time, and signals that wait for their answer.
#include <rex/thread.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <ctime>
#include <thread>
#include <vector>

using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
namespace rt = rex::thread;
constexpr auto kForever = std::chrono::milliseconds::max();

static double CpuSeconds() {
  timespec t;
  clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
  return t.tv_sec + t.tv_nsec * 1e-9;
}

static double Since(Clock::time_point start) { return std::chrono::duration<double, std::micro>(Clock::now() - start).count(); }

int main() {
  // 1. Timeouts of 1 ms in a row must sleep, and none may end early. Polling needs about 1000 us of processor time each.
  auto e1 = rt::Event::CreateAutoResetEvent(false), e2 = rt::Event::CreateAutoResetEvent(false);
  rt::WaitHandle* two[] = {e1.get(), e2.get()};
  int bad = 0;
  double cpu = CpuSeconds();
  for (int i = 0; i < 300; ++i) {
    const auto start = Clock::now();
    bad += rt::WaitMultiple(two, 2, i & 1, false, 1ms).first != rt::WaitResult::kTimeout || Since(start) < 1000;
  }
  cpu = (CpuSeconds() - cpu) * 1e6 / 300;
  bad += rt::WaitAny(two, 2, false, 0ms).first != rt::WaitResult::kTimeout;

  // 2. Every signal of an auto-reset event ends one wait. The next signal comes only after that, so two never become one.
  //    The delay is that of the fastest quarter: a wait that only its 10 ms limit ends would take milliseconds.
  constexpr int kRounds = 200;
  std::atomic<int64_t> set{0};
  std::atomic<int> answered{0};
  std::vector<double> delay;
  std::thread signaler([&] {
    for (int i = 0; i < kRounds; ++i) {
      while (answered.load() != i) std::this_thread::sleep_for(100us);
      std::this_thread::sleep_for(1ms);
      set = Clock::now().time_since_epoch().count();
      e2->Set();
    }
  });
  int wrong = 0;
  for (int i = 0; i < kRounds; ++i) {
    const auto r = rt::WaitAny(two, 2, false, 20s);
    wrong += r.first != rt::WaitResult::kSuccess || r.second != 1;
    delay.push_back(double(Clock::now().time_since_epoch().count() - set) * 1e-3);
    ++answered;
  }
  signaler.join();
  std::sort(delay.begin(), delay.end());

  // 3. No signal is lost or counted twice: two semaphores, four producers, three consumers.
  constexpr int kEach = 20000;
  auto s1 = rt::Semaphore::Create(0, 1 << 30), s2 = rt::Semaphore::Create(0, 1 << 30);
  auto stop = rt::Event::CreateManualResetEvent(false);
  std::atomic<int> taken{0};
  auto consume = [&] {
    rt::WaitHandle* h[] = {s1.get(), s2.get(), stop.get()};
    for (;;) {
      const auto r = rt::WaitAny(h, 3, false, kForever);
      if (r.first != rt::WaitResult::kSuccess || r.second == 2) return;
      ++taken;
    }
  };
  std::thread consumers[3], producers[4];
  for (auto& t : consumers) t = std::thread(consume);
  for (int p = 0; p < 4; ++p)
    producers[p] = std::thread([&, p] { for (int i = 0; i < kEach; ++i) (p & 1 ? s1 : s2)->Release(1, nullptr); });
  for (auto& t : producers) t.join();
  const auto limit = Clock::now() + 60s;
  while (taken < 4 * kEach && Clock::now() < limit) std::this_thread::sleep_for(1ms);
  stop->Set();
  for (auto& t : consumers) t.join();
  rt::WaitHandle* sems[] = {s1.get(), s2.get()};
  const bool counted = taken == 4 * kEach && rt::WaitAny(sems, 2, false, 0ms).first == rt::WaitResult::kTimeout;

  // 4. WaitAll needs both, and takes nothing while one is missing.
  auto a = rt::Event::CreateAutoResetEvent(false), b = rt::Event::CreateAutoResetEvent(false);
  rt::WaitHandle* both[] = {a.get(), b.get()};
  a->Set();
  bool all = rt::WaitAll(both, 2, false, 5ms) == rt::WaitResult::kTimeout &&
             rt::Wait(a.get(), false, 0ms) == rt::WaitResult::kSuccess;
  std::atomic<bool> second{false};
  std::thread later([&] { a->Set(); std::this_thread::sleep_for(20ms); second = true; b->Set(); });
  all = all && rt::WaitAll(both, 2, false, kForever) == rt::WaitResult::kSuccess && second &&
        rt::WaitAny(both, 2, false, 0ms).first == rt::WaitResult::kTimeout;
  later.join();

  // 5. Two mutants asked for in both orders: never held by two threads, no deadlock.
  auto m1 = rt::Mutant::Create(false), m2 = rt::Mutant::Create(false);
  int inside = 0;  // guarded by the mutants
  std::atomic<int> clashes{0};
  std::thread owners[4];
  for (int i = 0; i < 4; ++i)
    owners[i] = std::thread([&, i] {
      rt::WaitHandle* h[] = {i & 1 ? m1.get() : m2.get(), i & 1 ? m2.get() : m1.get()};
      for (int k = 0; k < 1000; ++k) {
        clashes += rt::WaitAll(h, 2, false, kForever) != rt::WaitResult::kSuccess || inside++ != 0;
        --inside;
        m1->Release();
        m2->Release();
      }
    });
  for (auto& t : owners) t.join();

  const double quarter = delay[kRounds / 4];
  std::printf("processor %.0f us per wait of 1 ms, early or wrong ends %d, delay %.0f us (slowest %.0f), wrong %d, "
              "semaphores %d of %d, wait all %d, mutant clashes %d\n",
              cpu, bad, quarter, delay.back(), wrong, taken.load(), 4 * kEach, int(all), clashes.load());
  const bool ok = cpu < 200 && !bad && quarter < 1000 && !wrong && counted && all && !clashes;
  std::puts(ok ? "PASS" : "FAIL");
  return ok ? 0 : 1;
}
