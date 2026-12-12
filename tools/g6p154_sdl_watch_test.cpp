#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <latch>
#include <memory>
#include <string_view>
#include <thread>

namespace rex::input::sdl {
namespace {
struct Schedule {
  std::latch callback_entered{1};
  std::latch shutdown_boundary{1};
  std::latch resume_callback{1};
  std::atomic<bool> removal_started{false};
  std::atomic<bool> callback_finished{false};
};

Schedule* schedule = nullptr;
bool retired = false;
int stale_calls = 0;

bool WatchProbeBeforeEnqueue() {
  // The failing build calls the watch with retired userdata. Record the
  // dispatch without dereferencing it or touching a destroyed queue.
  if (retired) {
    ++stale_calls;
    return false;
  }
  if (schedule) {
    schedule->callback_entered.count_down();
    schedule->resume_callback.wait();
  }
  return true;
}

void WatchProbeAfterEnqueue() {
  if (schedule) {
    schedule->callback_finished = true;
  }
}

[[maybe_unused]] void WatchProbeRemovalStarted() {
  if (schedule) {
    schedule->removal_started = true;
    schedule->shutdown_boundary.count_down();
  }
}
}  // namespace
}  // namespace rex::input::sdl

#include "driver.inc"

namespace {
using namespace rex::input::sdl;
using namespace rex::ui;

class TestContext final : public WindowedAppContext {
  void NotifyUILoopOfPendingFunctions() override {}
  void PlatformQuitFromUIThread() override {}
};

// Only the common listener bookkeeping is needed. This object has no HWND.
class TestWindow final : public Window {
 public:
  explicit TestWindow(TestContext& context) : Window(context, "watch test", 1, 1) {}
  ~TestWindow() override { EnterDestructor(); }

 private:
  bool OpenImpl() override { std::abort(); }
  void RequestCloseImpl() override { std::abort(); }
  std::unique_ptr<Surface> CreateSurfaceImpl(Surface::TypeFlags) override { std::abort(); }
  void RequestPaintImpl() override { std::abort(); }
};

int checks = 0;
int failures = 0;

void Check(bool passed, const char* label) {
  ++checks;
  failures += !passed;
  std::printf("%s %s\n", passed ? "PASS" : "FAIL", label);
}

void Require(bool ok, const char* label) {
  if (!ok) {
    std::fprintf(stderr, "Harness error: %s (%s)\n", label, SDL_GetError());
    std::exit(2);
  }
}

void Post() {
  SDL_Event event{};
  event.type = SDL_EVENT_GAMEPAD_BUTTON_DOWN;
  Require(SDL_PushEvent(&event), "push in-process synthetic event");
}

bool CountUnchangedAfterPost() {
  const int before = stale_calls;
  Post();
  return stale_calls == before;
}

void RunClose(TestWindow& window) {
  SDLInputDriver driver(nullptr, 0);
  driver.OnWindowAvailable(&window);
  Post();
  Check(driver.pending_events_.size() == 1, "watch completes synchronous enqueue before close");

  Schedule gate;
  schedule = &gate;
  std::thread producer(Post);
  gate.callback_entered.wait();
  std::thread release([&] {
    gate.shutdown_boundary.wait();
    gate.resume_callback.count_down();
  });
  UIEvent event(&window);
  driver.OnClosing(event);
  const bool finished_at_close = gate.callback_finished;
  if (!gate.removal_started) {
    // Negative control reaches close return without even attempting removal.
    gate.shutdown_boundary.count_down();
  }
  producer.join();
  release.join();
  schedule = nullptr;
  Check(gate.removal_started, "close reaches removal with an active watch");
  Check(finished_at_close && driver.pending_events_.size() == 2,
        "in-flight callback finishes its enqueue before close returns");
  retired = true;
  Check(CountUnchangedAfterPost(), "event posted after close cannot enter the retired watch");
}

void RunDestroy(TestWindow& window, bool detach) {
  auto driver = std::make_unique<SDLInputDriver>(nullptr, 0);
  driver->OnWindowAvailable(&window);
  Post();
  Require(driver->pending_events_.size() == 1, "driver watch registered");
  if (detach) {
    driver->OnWindowAvailable(nullptr);
    retired = true;
    Check(CountUnchangedAfterPost(), "event posted between title detach and destruction is ignored");
  }
  // The synthetic window stays alive with no platform loop. Remove the
  // unrelated listener explicitly to model destruction of the host window.
  window.RemoveListener(driver.get());
  driver.reset();
  retired = true;
  Check(CountUnchangedAfterPost(), detach ? "no callback after title detach and destruction"
                                         : "destructor fallback removes watch after partial setup");
}
}  // namespace

int main(int argc, char** argv) {
  // G6-P196 (D-416): piped stdout lost every buffered line in 2 of 90 exits (status 0, all checks
  // passed); unbuffered output printed all markers in 90 of 90 runs. Results are written as they
  // happen so the harness never depends on process-exit stream flushing.
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  Require(argc == 2, "expected close, detach or destroy");
  Require(SDL_Init(SDL_INIT_EVENTS), "keep an independent reference to the event subsystem");
  TestContext context;
  TestWindow window(context);
  const std::string_view mode(argv[1]);
  if (mode == "close") {
    RunClose(window);
  } else {
    Require(mode == "detach" || mode == "destroy", "unknown mode");
    RunDestroy(window, mode == "detach");
  }
  Check(SDL_WasInit(0) == SDL_INIT_EVENTS, "only the SDL event subsystem is initialized");
  SDL_Quit();
  std::printf("G6P154_SDL_WATCH %.*s %d/%d\n", int(mode.size()), mode.data(), checks - failures, checks);
  return failures ? 1 : 0;
}
