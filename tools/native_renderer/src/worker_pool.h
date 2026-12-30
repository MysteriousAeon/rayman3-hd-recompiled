// A few threads that share one loop over independent items (decoding textures). The calling thread takes part, so a loop
// with one item costs nothing extra.
#pragma once

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>

namespace r3plume {

class WorkerPool {
 public:
  WorkerPool() {
    const unsigned n = std::clamp(std::thread::hardware_concurrency() / 2, 1u, 6u);
    static auto* poolThreads = new std::vector<std::thread>();  // avoid std::thread::detach() (throws on Switch/libnx)
    static std::mutex poolMu;
    std::lock_guard<std::mutex> l(poolMu);
    for (unsigned i = 0; i < n; ++i) poolThreads->emplace_back([this] { Work(); });  // lives until the end of the process
  }

  // Calls fn(0) ... fn(count - 1) and returns when all of them are done. One loop at a time.
  void For(size_t count, const std::function<void(size_t)>& fn) {
    if (count <= 1) {
      if (count) fn(0);
      return;
    }
    {
      std::lock_guard<std::mutex> l(mu_);
      fn_ = &fn;
      count_ = count;
      next_ = 0;
      ++round_;
    }
    wake_.notify_all();
    Run(fn, count);
    std::unique_lock<std::mutex> l(mu_);
    done_.wait(l, [this] { return busy_ == 0; });
    fn_ = nullptr;  // a thread that wakes up only now finds nothing to do
  }

 private:
  void Run(const std::function<void(size_t)>& fn, size_t count) {
    for (size_t i; (i = next_.fetch_add(1)) < count;) fn(i);
  }

  void Work() {
    uint64_t seen = 0;
    std::unique_lock<std::mutex> l(mu_);
    for (;;) {
      wake_.wait(l, [&] { return round_ != seen; });
      seen = round_;
      if (!fn_) continue;
      const auto* fn = fn_;
      const size_t count = count_;
      ++busy_;
      l.unlock();
      Run(*fn, count);
      l.lock();
      if (--busy_ == 0) done_.notify_all();
    }
  }

  std::mutex mu_;
  std::condition_variable wake_, done_;
  const std::function<void(size_t)>* fn_ = nullptr;
  size_t count_ = 0;
  std::atomic<size_t> next_{0};
  uint64_t round_ = 0;
  int busy_ = 0;
};

}  // namespace r3plume
