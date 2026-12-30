// G6-P221 (D-450): settings that change while the game runs.
//
// A launch hands every player setting to the runtime as an environment variable (tools/r3hd_settings.py resolves it,
// play.ps1 / r3hd_play.py set it) and each consumer used to parse its variable once per process. This header keeps
// that contract and adds one thing: a table of overrides above the environment, with a generation number.
//
//   Env("R3HD_X")            the override if there is one, else the launch environment (nullptr: unset or empty).
//   Cached<T>.Get(parse)     what a consumer holds instead of a function static: parse() runs on the first use and
//                            again after the generation moved. Between changes a read is two relaxed-cost loads.
//   Change({{name, value}})  one atomic batch: all values first, then one generation step. "" means unset.
//   Adopted / Failed / Find  what really happened. A lookup by the consumer (inside its parse) is what marks a name
//                            adopted, so "adopted" is never a claim of the writer.
//
// One table per process, owned by rexruntime (R3HDLiveTable). A program that does not link the runtime (the
// standalone unit tests) gets a table of its own through the linker fallback below. Without an override nothing
// changes: the same getenv, the same parser, the same value.
//
// Not a general cvar system: the SDK's own cvars (keyboard map, mouse, fullscreen) are already live and stay there.
#pragma once
#include <atomic>
#include <concepts>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

namespace r3hd_live {

struct Record {
  std::string value;             // the override; "" = unset
  uint32_t changed = 0;          // generation that set it
  uint32_t adopted = 0;          // latest generation at which a consumer read it
  std::string failed;            // a consumer's reason, cleared by the next change
};

struct Table {
  std::atomic<uint32_t> generation{1};
  std::atomic<uint32_t> present_epoch{1};  // see PresentEpoch()
  std::mutex mutex;
  std::map<std::string, Record> records;
  void (*log)(const char* line) = nullptr;  // set by the host program; called outside the lock
  std::atomic<uint32_t> frame_gen{0};       // FrameGen: what the presenter's generator really does
  std::atomic<uint32_t> away{0};            // 1 while another window has the keyboard (G6-P269, Sound in the Background)
  std::atomic<uint32_t> draw_scale_x2{0};   // the renderer's scale in halves (3 = 1.5x), columns << 16 | rows; 0: not started
  // G6-P286: the last ten seconds, from the renderer (0: not known): the time of a picture, the card's part of it, memory.
  std::atomic<uint32_t> picture_us{0}, gpu_us{0}, video_used_mb{0}, video_budget_mb{0};
  std::atomic<uint32_t> chosen_scale_x2{0}; // what was chosen, while the renderer runs a lower scale because it was slow (G6-P273); 0: that one runs
};

}  // namespace r3hd_live

extern "C" r3hd_live::Table* R3HDLiveTable();

// The fallback for programs without rexruntime. Windows: an alternate name, used only when the symbol is undefined
// after every library was searched. ELF: a weak definition, which the runtime's strong one replaces.
#if !defined(R3HD_LIVE_RUNTIME)
#if defined(_WIN32)
extern "C" __attribute__((used)) inline r3hd_live::Table* R3HDLiveTableLocal() {
  static r3hd_live::Table table;
  return &table;
}
#pragma comment(linker, "/alternatename:R3HDLiveTable=R3HDLiveTableLocal")
#else
extern "C" __attribute__((weak, visibility("default"))) r3hd_live::Table* R3HDLiveTable() {
  static r3hd_live::Table table;
  return &table;
}
#endif
#endif

namespace r3hd_live {

#define R3HD_LIVE_DRAW_SCALE 1  // the member above exists
// The table never moves, so each module asks for it once.
inline Table& Shared() {
  static Table* const table = R3HDLiveTable();
  return *table;
}

inline uint32_t Generation() { return Shared().generation.load(std::memory_order_acquire); }

// V-Sync, frame generation and the frame rate belong together: the swap chain, the generator, the vblank worker, the
// pacer and the native renderer must never run on two different choices. They do not follow the generation but this
// epoch, and only the presenter moves it, while nothing is connected to the window (ReconfigureFromUIThread): what is
// torn down still sees the old values, what is built afterwards sees the new ones.
inline uint32_t PresentEpoch() { return Shared().present_epoch.load(std::memory_order_acquire); }
inline void NextPresentEpoch() { Shared().present_epoch.fetch_add(1, std::memory_order_acq_rel); }

// One value as a consumer sees it. c_str() is nullptr when the setting is unset or empty, which every parser already
// treats alike. Keep the object for as long as the pointer is used.
class Value {
 public:
  Value() = default;
  explicit Value(std::string text) : text_(std::move(text)) {}
  const char* c_str() const { return text_.empty() ? nullptr : text_.c_str(); }
  const std::string& text() const { return text_; }

 private:
  std::string text_;
};

inline std::string Launch(const char* name) {
  const char* v = std::getenv(name);
  return v ? v : "";
}

// Without marking the name adopted: for status, logs and the writer.
inline std::string Peek(const char* name) {
  Table& t = Shared();
  {
    std::lock_guard<std::mutex> lock(t.mutex);
    auto it = t.records.find(name);
    if (it != t.records.end()) return it->second.value;
  }
  return Launch(name);
}

// The consumer's lookup.
inline Value Env(const char* name) {
  Table& t = Shared();
  std::string value, line;
  void (*log)(const char*) = nullptr;
  bool found = false;
  {
    std::lock_guard<std::mutex> lock(t.mutex);
    auto it = t.records.find(name);
    if (it != t.records.end()) {
      found = true;
      Record& r = it->second;
      value = r.value;
      if (r.adopted < r.changed) {
        line = std::string("R3HD live adopted name=") + name + " value=" + (value.empty() ? "(unset)" : value) +
               " generation=" + std::to_string(r.changed);
        log = t.log;
      }
      r.adopted = t.generation.load(std::memory_order_relaxed);
    }
  }
  if (log) log(line.c_str());
  return Value(found ? std::move(value) : Launch(name));
}

using Changes = std::vector<std::pair<std::string, std::string>>;

// Publishes a batch and returns the number of names whose value really changed (0: the generation stays).
inline size_t Change(const Changes& changes) {
  Table& t = Shared();
  std::vector<std::string> lines;
  void (*log)(const char*) = nullptr;
  {
    std::lock_guard<std::mutex> lock(t.mutex);
    const uint32_t next = t.generation.load(std::memory_order_relaxed) + 1;
    for (const auto& [name, value] : changes) {
      auto it = t.records.find(name);
      const std::string before = it != t.records.end() ? it->second.value : Launch(name.c_str());
      if (before == value) continue;
      Record& r = t.records[name];
      r.value = value;
      r.changed = next;
      r.failed.clear();
      lines.push_back("R3HD live change name=" + name + " from=" + (before.empty() ? "(unset)" : before) +
                      " to=" + (value.empty() ? "(unset)" : value) + " generation=" + std::to_string(next));
    }
    if (!lines.empty()) t.generation.store(next, std::memory_order_release);
    log = t.log;
  }
  if (log) {
    for (const auto& line : lines) log(line.c_str());
  }
  return lines.size();
}

// A consumer that could not take a value says why; the writer decides what to restore.
inline void Fail(const char* name, const std::string& why) {
  Table& t = Shared();
  void (*log)(const char*) = nullptr;
  {
    std::lock_guard<std::mutex> lock(t.mutex);
    auto it = t.records.find(name);
    if (it == t.records.end()) return;
    it->second.failed = why;
    log = t.log;
  }
  if (log) log((std::string("R3HD live failed name=") + name + " reason=" + why).c_str());
}

enum class State {
  kLaunch,   // never changed in this session
  kPending,  // changed; no consumer has read it yet
  kAdopted,  // a consumer read this value after the change
  kFailed,
};
inline State Find(const char* name, std::string* why = nullptr) {
  Table& t = Shared();
  std::lock_guard<std::mutex> lock(t.mutex);
  auto it = t.records.find(name);
  if (it == t.records.end()) return State::kLaunch;
  const Record& r = it->second;
  if (!r.failed.empty()) {
    if (why) *why = r.failed;
    return State::kFailed;
  }
  return r.adopted >= r.changed ? State::kAdopted : State::kPending;
}

// G6-P228 (D-457): "applied" says that the presenter took the setting, not that frames are generated: a guard can pause or
// stop the generator. The engine of either renderer reports its state here; the settings page shows it.
enum class FrameGen : uint32_t {
  kOff,           // not selected
  kStarting,      // connected, too few frames to judge
  kActive,        // most source frames get a generated one
  kUneven,        // on, but the source has no steady rate (loading, a movie, a slow scene)
  kDisplayPause,  // V-Sync: the display fell behind; tries again
  kDisplayLimit,  // the same three times: stopped until it is connected again
  kGpuPause,      // synthesis took too long; tries again
  kFailed,        // the graphics driver refused it
};
inline const char* FrameGenName(FrameGen s) {
  static constexpr const char* kNames[] = {"off", "starting", "active", "uneven", "display_pause", "display_limit",
                                           "gpu_pause", "failed"};
  return kNames[uint32_t(s)];
}
inline FrameGen FrameGenNow() { return FrameGen(Shared().frame_gen.load(std::memory_order_acquire)); }
inline void ReportFrameGen(FrameGen s) {
  Table& t = Shared();
  const auto before = FrameGen(t.frame_gen.exchange(uint32_t(s), std::memory_order_acq_rel));
  if (before == s) return;
  void (*log)(const char*) = nullptr;
  {
    std::lock_guard<std::mutex> lock(t.mutex);
    log = t.log;
  }
  if (log) log((std::string("R3HD live frame_gen state=") + FrameGenName(s) + " before=" + FrameGenName(before)).c_str());
}
// One per engine, the presenting thread only: a state from the engine's decision for each new source frame.
class FrameGenWatch {
 public:
  void Reset() { *this = {}; }
  FrameGen Source(bool generated, bool display_limit, bool display_pause, bool gpu_pause) {
    if (frames_ < kJudge) ++frames_;
    share_ += ((generated ? 1.0 : 0.0) - share_) / 32;
    if (display_limit) return state_ = FrameGen::kDisplayLimit;
    if (display_pause) return state_ = FrameGen::kDisplayPause;
    if (gpu_pause) return state_ = FrameGen::kGpuPause;
    if (share_ > 0.6) return state_ = FrameGen::kActive;
    if (share_ < 0.4 && frames_ == kJudge) return state_ = FrameGen::kUneven;
    return state_ == FrameGen::kActive || state_ == FrameGen::kUneven ? state_ : state_ = FrameGen::kStarting;
  }

 private:
  static constexpr uint32_t kJudge = 120;
  uint32_t frames_ = 0;
  double share_ = 0;
  FrameGen state_ = FrameGen::kStarting;
};

// Parsers may log and may read other cached values, so one recursive lock per module serializes the (rare) refresh.
inline std::recursive_mutex& RefreshMutex() {
  static std::recursive_mutex m;
  return m;
}

// A parsed value that follows the table. Declare it `static` (constant initialized, no guard). A reader keeps a
// reference safely: superseded values are retained for the life of the process, one small node per real change.
template <typename T, uint32_t (*Clock)() = Generation>
class Cached {
 public:
  constexpr Cached() = default;
  Cached(const Cached&) = delete;
  Cached& operator=(const Cached&) = delete;

  template <typename Parse>
  const T& Get(Parse&& parse) {
    const uint32_t g = Clock();
    const Node* n = node_.load(std::memory_order_acquire);
    if (n && n->generation.load(std::memory_order_relaxed) == g) [[likely]] return n->value;
    return Refresh(parse);
  }

 private:
  struct Node {
    Node(uint32_t g, T v) : generation(g), value(std::move(v)) {}
    mutable std::atomic<uint32_t> generation;
    const T value;
  };
  template <typename Parse>
  const T& Refresh(Parse&& parse) {
    std::lock_guard<std::recursive_mutex> lock(RefreshMutex());
    uint32_t g = Clock();
    const Node* n = node_.load(std::memory_order_acquire);
    if (n && n->generation.load(std::memory_order_relaxed) == g) return n->value;
    T value = parse();
    // A change during the parse may have mixed two batches: read again until one generation covers the whole parse.
    for (uint32_t now = Clock(); now != g; now = Clock()) {
      g = now;
      value = parse();
    }
    if constexpr (std::equality_comparable<T>) {
      if (n && n->value == value) {
        n->generation.store(g, std::memory_order_relaxed);
        return n->value;
      }
    }
    const Node* fresh = new Node(g, std::move(value));
    node_.store(fresh, std::memory_order_release);
    return fresh->value;
  }
  std::atomic<const Node*> node_{nullptr};
};

// A value of the presentation group.
template <typename T>
using Presented = Cached<T, PresentEpoch>;

}  // namespace r3hd_live
