// G6-P202 (D-428): host-side high-resolution texture replacement, D3D12 residency. Installed as
// include/rex/g6p202_texture_replace_d3d12.h by tools/g6p202_texture_replace_patch.py and included by
// src/graphics/d3d12/texture_cache.cpp only. See tools/g6p202_texture_replace.h for identity and the manifest.
//
// Off unless R3HD_TEXTURE_REPLACE names a manifest (or R3HD_TEXTURE_REPLACE_LOG=1 asks for the identification log):
// then the texture cache pays one predictable branch per base-level load and nothing per draw.
//
// Lifetimes.
// - One Replacement per identity, shared (std::shared_ptr) by every guest texture whose base bytes have it; the
//   manager keeps one reference while resident.
// - A picture is read, decoded, mirrored, given its mip chain, compressed and written into a fresh upload buffer on
//   one worker thread; the render thread only records the copies and one barrier, inside a submission, so no disk
//   access or decode ever happens while a frame is recorded.
// - A Replacement leaves residency only when no guest texture holds it and the last submission that sampled it has
//   completed; its descriptors are then returned through the cache's own release path. Upload buffers are released
//   once the submission that copied them has completed.
// - Budget: the video memory of resident replacements (GetResourceAllocationInfo) plus their upload buffers until
//   the GPU has copied them never exceeds the manifest's budget; a picture is checked against an estimate before it
//   is decoded and exactly before its resources are created. A load that would exceed it is refused for now (the
//   guest texture stays) and unused replacements are evicted first. At most kMaxPrepared uploads wait at a time.
//   The worker's transient CPU memory (one decoded picture and its chain, up to 8192x8192: about 0.6 GB) is bounded
//   per picture but not counted.
#pragma once

#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdarg>
#include <deque>
#include <memory>
#include <mutex>
#include <thread>

#include <rex/g6p202_texture_replace.h>

namespace r3hd_texrepl {

inline DXGI_FORMAT ToDxgi(HostFormat f) {
  switch (f) {
    case HostFormat::kBC1: return DXGI_FORMAT_BC1_UNORM;
    case HostFormat::kBC2: return DXGI_FORMAT_BC2_UNORM;
    case HostFormat::kBC3: return DXGI_FORMAT_BC3_UNORM;
    default: return DXGI_FORMAT_R8G8B8A8_UNORM;
  }
}

struct Replacement {
  uint32_t entry = 0;
  uint32_t id = 0;  // never 0 once ready; part of the SRV key
  uint32_t scale_log2 = 0;
  uint32_t image_levels = 0;
  DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
  uint64_t bytes = 0;
  Microsoft::WRL::ComPtr<ID3D12Resource> resource;
  uint64_t last_used_submission = 0;
  uint64_t last_used_frame = 0;
  // (host swizzle << 4 | view levels) -> descriptor index
  std::unordered_map<uint32_t, uint32_t> srv;
};

class Manager {
 public:
  using LogFn = void (*)(const char*);

  ~Manager() { Shutdown(); }

  // Reads the environment and the manifest once, at texture cache creation. Returns whether anything is on.
  bool Init(ID3D12Device* device, LogFn log) {
    device_ = device;
    log_ = log;
    // Read as Unicode (a home folder may hold any character; M33 reads R3HD_MODS_PLAN the same way).
    const wchar_t* lm = _wgetenv(L"R3HD_TEXTURE_REPLACE_LOG");
    log_mode_ = lm && lm[0] == L'1' && lm[1] == 0;
    const wchar_t* path = _wgetenv(L"R3HD_TEXTURE_REPLACE");
    if (path && *path) {
      std::string err;
      if (LoadManifest(std::filesystem::path(path), err)) {
        active_ = true;
        states_.assign(manifest_.entries.size(), State::kIdle);
        const uint64_t card = CardMemory();
        manifest_.budget_bytes = LimitBudget(manifest_.budget_bytes, card);
        room_bytes_ = manifest_.budget_bytes;
        Log("G6P202 texture_replace=on entries=%zu shapes=%zu budget_mb=%llu card_mb=%llu", manifest_.entries.size(),
            manifest_.shapes.size(), (unsigned long long)(manifest_.budget_bytes >> 20), (unsigned long long)(card >> 20));
        worker_ = std::thread([this] { WorkerMain(); });
      } else {
        Log("G6P202 texture_replace=refused reason=%s", err.c_str());
      }
    } else {
      Log("G6P202 texture_replace=off");
    }
    if (log_mode_) Log("G6P202 identify_log=on (every DXT base load is hashed once per identity)");
    return active_ || log_mode_;
  }

  void Shutdown() {
    {
      std::lock_guard<std::mutex> lock(mutex_);
      stop_ = true;
    }
    cv_.notify_all();
    if (worker_.joinable()) worker_.join();
  }

  bool enabled() const { return active_ || log_mode_; }
  bool active() const { return active_; }

  // Cheap prefilter on the render thread: is this base load worth hashing?
  bool Wants(GuestFormat f, uint32_t w, uint32_t h) const {
    if (log_mode_) return true;
    return active_ && manifest_.shapes.count(ShapeOf(f, w, h)) != 0;
  }

  // A base level with identity `key` was (re)loaded. Returns the ready replacement, or nullptr; `pending` is set when
  // a load was queued or is in flight (the caller re-asks after Pump reports new replacements).
  // G6-P203 (D-429): `listed` is set when the manifest has the identity (the texture keeps it for Retry).
  std::shared_ptr<Replacement> OnBaseLoaded(const Key& key, uint32_t guest_levels, uint64_t hash_us, bool* pending,
                                            const char* detail_for_log, bool* listed = nullptr) {
    if (pending) *pending = false;
    if (listed) *listed = false;
    stats_hashed_++;
    stats_hash_us_ += hash_us;
    if (log_mode_ && seen_.size() < kMaxSeen && seen_.insert(key).second) {
      Log("G6P202 seen fmt=%s w=%u h=%u hash=%016llx levels=%u %s", GuestFormatName(key.format), key.width,
          key.height, (unsigned long long)key.hash, guest_levels, detail_for_log ? detail_for_log : "");
    }
    if (!active_) return nullptr;
    auto it = manifest_.index.find(key);
    if (it == manifest_.index.end()) return nullptr;
    if (listed) *listed = true;
    stats_matched_++;
    return Request(it->second, pending);
  }

  // G6-P203 (D-429): a texture that holds a listed identity without its replacement (refused for room, or detached
  // while unused) asks again, without hashing, once per retry epoch (the epoch advances when an eviction or a
  // finished upload frees room). Same result as OnBaseLoaded.
  std::shared_ptr<Replacement> Retry(const Key& key, bool* pending) {
    if (pending) *pending = false;
    if (!active_) return nullptr;
    auto it = manifest_.index.find(key);
    if (it == manifest_.index.end()) return nullptr;
    stats_retried_++;
    return Request(it->second, pending);
  }
  uint32_t retry_epoch() const { return retry_epoch_.load(std::memory_order_relaxed); }

  // G6-P203 (D-429): set by Collect when a picture was refused for room and nothing unheld could be evicted; the
  // cache then detaches replacements its textures hold but have not drawn for kStaleFrames (NoteDetached).
  bool TakeDetachRequest() { return detach_request_.exchange(false, std::memory_order_acq_rel); }
  void NoteDetached(uint32_t n) {
    stats_detached_ += n;
    budget_pressure_.store(true, std::memory_order_release);   // the next Collect evicts them
  }
  // G6-P203 (D-429): ~15 s at 60 FPS. Long enough that a picture briefly out of view inside a level is not let go
  // and prepared again (a 5 s value churned at a 64 MB budget: 237 retries, 104 loads for 77 pictures).
  static constexpr uint64_t kStaleFrames = 900;

 private:
  std::shared_ptr<Replacement> Request(uint32_t e, bool* pending) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (states_[e] == State::kReady) {
      auto r = resident_[e];
      if (r) return r;
      states_[e] = State::kIdle;
    }
    if (states_[e] == State::kIdle) {
      states_[e] = State::kQueued;
      queue_.push_back(e);
      cv_.notify_one();
    }
    if (pending) *pending = states_[e] == State::kQueued || states_[e] == State::kPrepared;
    return nullptr;
  }

 public:
  bool HasPrepared() const { return prepared_flag_.load(std::memory_order_acquire); }

  // The resident replacement of an identity (render thread, after Pump), or nullptr.
  std::shared_ptr<Replacement> FindResident(const Key& key) {
    auto it = manifest_.index.find(key);
    if (it == manifest_.index.end()) return nullptr;
    std::lock_guard<std::mutex> lock(mutex_);
    auto r = resident_.find(it->second);
    return r == resident_.end() ? nullptr : r->second;
  }

  // Returns every replacement view to the cache (its descriptor cache is cleared); views are made again on use.
  template <class ReleaseSrv>
  void ForgetDescriptors(ReleaseSrv&& release_srv) {
    std::lock_guard<std::mutex> lock(mutex_);
    for (auto& [e, r] : resident_)
      if (r) {
        for (auto& [k, idx] : r->srv) release_srv(idx);
        r->srv.clear();
      }
  }

  // Render thread, inside a submission. `record(dst, footprint_src_buffer, footprints, count)` records the copies
  // and the barrier. Returns how many replacements became ready.
  template <class Record>
  uint32_t Pump(uint64_t submission, uint64_t frame, Record&& record) {
    if (!prepared_flag_.exchange(false, std::memory_order_acq_rel)) return 0;
    std::deque<Prepared> done;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      done.swap(prepared_);
    }
    cv_.notify_one();  // room for the worker's next upload (kMaxPrepared)
    uint32_t n = 0;
    for (Prepared& p : done) {
      record(p.texture.Get(), p.upload.Get(), p.footprints.data(), uint32_t(p.footprints.size()));
      upload_release_.push_back({submission, std::move(p.upload), p.upload_bytes});
      auto r = std::make_shared<Replacement>();
      r->entry = p.entry;
      r->id = ++next_id_;
      r->scale_log2 = manifest_.entries[p.entry].scale_log2;
      r->image_levels = uint32_t(p.footprints.size());
      r->format = p.format;
      r->bytes = p.bytes;
      r->resource = std::move(p.texture);
      r->last_used_submission = submission;
      r->last_used_frame = frame;
      {
        std::lock_guard<std::mutex> lock(mutex_);
        resident_[p.entry] = r;
        states_[p.entry] = State::kReady;
      }
      stats_ready_++;
      const Entry& e = manifest_.entries[p.entry];
      Log("G6P202 ready fmt=%s w=%u h=%u hash=%016llx scale=%u host=%ux%u %s levels=%u mb=%.2f prep_ms=%.1f mod=%s",
          GuestFormatName(e.key.format), e.key.width, e.key.height, (unsigned long long)e.key.hash,
          1u << e.scale_log2, e.ReplacementWidth(), e.ReplacementHeight(), DxgiName(p.format), r->image_levels,
          double(p.bytes) / 1048576.0, p.prep_ms, e.mod_id.c_str());
      ++n;
    }
    return n;
  }

  // Render thread. Releases upload buffers of completed submissions; evicts resident replacements that no guest
  // texture holds and the GPU finished with, least recently used first, while over budget or a load waits for room.
  // `release_srv(index)` returns a descriptor to the cache.
  template <class ReleaseSrv>
  void Collect(uint64_t completed_submission, ReleaseSrv&& release_srv) {
    while (!upload_release_.empty() && upload_release_.front().submission <= completed_submission) {
      committed_bytes_ -= upload_release_.front().bytes;  // upload buffers count against the budget until released
      upload_release_.pop_front();
    }
    if (!active_) return;
    // G6-P203 (D-429): while a picture waits for room, look for stale held replacements every 60 frames (what was
    // drawn just before a level change becomes stale kStaleFrames later).
    if (budget_waiting_.load(std::memory_order_acquire) && ++detach_tick_ >= 60) {
      detach_tick_ = 0;
      detach_request_.store(true, std::memory_order_release);
    }
    AskRoom();
    bool pressure = budget_pressure_.exchange(false, std::memory_order_acq_rel);
    if (!pressure && committed_bytes_.load() <= room_bytes_.load()) {
      // G6-P203 (D-429): refused pictures may fit again once uploads in flight are released.
      // Only real room counts: the committed bytes fell below their value at the (lowest) refusal.
      if (budget_waiting_.load(std::memory_order_acquire) && committed_bytes_.load() < refused_mark_.load())
        ReleaseBudgetWaits();
      return;
    }
    std::vector<std::pair<uint64_t, uint32_t>> candidates;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      for (auto& [e, r] : resident_)
        if (r && r.use_count() == 1 && r->last_used_submission <= completed_submission)
          candidates.emplace_back(r->last_used_frame, e);
    }
    std::sort(candidates.begin(), candidates.end());
    bool evicted_any = false;
    for (auto& c : candidates) {
      std::shared_ptr<Replacement> r;
      {
        std::lock_guard<std::mutex> lock(mutex_);
        r = std::move(resident_[c.second]);
        resident_.erase(c.second);
        states_[c.second] = State::kIdle;
      }
      for (auto& [k, idx] : r->srv) release_srv(idx);
      committed_bytes_ -= r->bytes;
      stats_evicted_++;
      evicted_any = true;
      // G6-P203 (D-429): only as much as needed, also under pressure: evicting every unheld replacement at once
      // dropped a 64 MB budget to 5 MB resident and made pictures be prepared again moments later.
      if (committed_bytes_.load() <= room_bytes_.load() * 9 / 10) break;
    }
    if (evicted_any) {  // entries refused for room may be asked again (their textures retry in the new epoch)
      ReleaseBudgetWaits();
    } else if (pressure) {  // G6-P203 (D-429): everything resident is held by a texture: ask for stale detaches
      detach_request_.store(true, std::memory_order_release);
    }
  }

  // D-482: about once a second, what the system leaves the pictures now.
  void AskRoom() {
    const auto now = std::chrono::steady_clock::now();
    if (now < next_room_) return;
    next_room_ = now + std::chrono::seconds(1);
    uint64_t budget = 0, usage = 0;
    CardMemory(&budget, &usage);
    const uint64_t before = room_bytes_.load(), ours = committed_bytes_.load();
    const uint64_t room = room_guard_.Update(manifest_.budget_bytes, budget, usage, ours);
    // Asked again every second while they hold too much: what is on the screen now may be unused in a moment.
    if (ours > room) budget_pressure_.store(true, std::memory_order_release);
    if (room == before) return;
    room_bytes_ = room;
    Log("G6P202 room_mb=%llu was_mb=%llu card_mb=%llu card_used_mb=%llu pictures_mb=%llu", (unsigned long long)(room >> 20),
        (unsigned long long)(before >> 20), (unsigned long long)(budget >> 20), (unsigned long long)(usage >> 20),
        (unsigned long long)(ours >> 20));
    if (room > before && budget_waiting_.load(std::memory_order_acquire)) ReleaseBudgetWaits();
  }

  void ReleaseBudgetWaits() {
    {
      std::lock_guard<std::mutex> lock(mutex_);
      for (State& s : states_)
        if (s == State::kBudget) s = State::kIdle;
      budget_waiting_.store(false, std::memory_order_release);
      refused_mark_.store(UINT64_MAX);
    }
    retry_epoch_.fetch_add(1, std::memory_order_relaxed);
  }

  // Every replacement's descriptors at cache destruction (the GPU is idle then).
  template <class ReleaseSrv>
  void ReleaseAll(ReleaseSrv&& release_srv) {
    Shutdown();
    std::lock_guard<std::mutex> lock(mutex_);
    size_t released = 0;
    for (auto& [e, r] : resident_)
      if (r) {
        for (auto& [k, idx] : r->srv) release_srv(idx);
        ++released;
      }
    resident_.clear();
    upload_release_.clear();
    if (enabled()) {  // G6-P203 (D-429): the shutdown evidence (every texture and upload released)
      LogStats();
      Log("G6P202 shutdown released=%zu", released);
    }
  }

  void MaybeLogStats(uint64_t frame) {
    if (!enabled() || frame < next_stats_frame_) return;
    next_stats_frame_ = frame + 3600;
    LogStats();
  }
  // G6-P203 (D-429): peak_mb is the most ever committed (textures + uploads in flight), prep_ms the worker's total.
  void LogStats() {
    Log("G6P202 stats hashed=%llu hash_us=%llu matched=%llu ready=%llu failed=%llu refused_budget=%llu evicted=%llu "
        "resident_mb=%.1f budget_mb=%llu peak_mb=%.1f prep_ms=%.0f detached=%llu retried=%llu",
        (unsigned long long)stats_hashed_, (unsigned long long)stats_hash_us_, (unsigned long long)stats_matched_,
        (unsigned long long)stats_ready_.load(), (unsigned long long)stats_failed_.load(),
        (unsigned long long)stats_budget_.load(), (unsigned long long)stats_evicted_,
        double(committed_bytes_.load()) / 1048576.0, (unsigned long long)(manifest_.budget_bytes >> 20),
        double(peak_bytes_.load()) / 1048576.0, double(stats_prep_us_.load()) / 1000.0,
        (unsigned long long)stats_detached_, (unsigned long long)stats_retried_);
  }

  const Manifest& manifest() const { return manifest_; }
  uint64_t committed_bytes() const { return committed_bytes_.load(); }

  void Log(const char* fmt, ...) {
    if (!log_) return;
    char line[768];
    va_list ap;
    va_start(ap, fmt);
    std::vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    log_(line);
  }

 private:
  // What the system lets this process use on its card, in bytes; 0 if it does not say. `usage`: what it uses.
  uint64_t CardMemory(uint64_t* budget = nullptr, uint64_t* usage = nullptr) {
    DXGI_QUERY_VIDEO_MEMORY_INFO info = {};
    const double age = std::chrono::duration<double>(std::chrono::steady_clock::now() - born_).count();
    if (const uint64_t test = TestCardBytes(age)) {
      info.Budget = test;
    } else if (!adapter_asked_) {
      adapter_asked_ = true;
      using Create = HRESULT(WINAPI*)(REFIID, void**);
      const HMODULE dxgi = GetModuleHandleW(L"dxgi.dll");
      const Create create = dxgi ? reinterpret_cast<Create>(GetProcAddress(dxgi, "CreateDXGIFactory1")) : nullptr;
      Microsoft::WRL::ComPtr<IDXGIFactory4> factory;
      if (create && device_ && SUCCEEDED(create(IID_PPV_ARGS(&factory))))
        factory->EnumAdapterByLuid(device_->GetAdapterLuid(), IID_PPV_ARGS(&adapter_));
    }
    if (adapter_ && !info.Budget && FAILED(adapter_->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &info))) info = {};
    if (budget) *budget = info.Budget;
    if (usage) *usage = info.CurrentUsage;
    return info.Budget;
  }

  enum class State : uint8_t { kIdle, kQueued, kPrepared, kReady, kFailed, kBudget };
  static constexpr size_t kMaxSeen = 8192;
  // At most this many prepared uploads wait for the render thread (bounds upload memory in flight).
  static constexpr size_t kMaxPrepared = 2;
  struct UploadRelease {
    uint64_t submission;
    Microsoft::WRL::ComPtr<ID3D12Resource> buffer;
    uint64_t bytes;
  };

  struct Prepared {
    uint32_t entry = 0;
    DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
    uint64_t bytes = 0;
    uint64_t upload_bytes = 0;
    double prep_ms = 0;
    Microsoft::WRL::ComPtr<ID3D12Resource> texture;
    Microsoft::WRL::ComPtr<ID3D12Resource> upload;
    std::vector<D3D12_PLACED_SUBRESOURCE_FOOTPRINT> footprints;
  };

  static const char* DxgiName(DXGI_FORMAT f) {
    switch (f) {
      case DXGI_FORMAT_BC1_UNORM: return "BC1";
      case DXGI_FORMAT_BC2_UNORM: return "BC2";
      case DXGI_FORMAT_BC3_UNORM: return "BC3";
      default: return "RGBA8";
    }
  }

  bool LoadManifest(const std::filesystem::path& p, std::string& err) {
    std::error_code ec;
    uint64_t size = std::filesystem::file_size(p, ec);
    if (ec) return err = "manifest_missing", false;
    if (size > kMaxManifestBytes) return err = "too_large", false;
    std::string text(size_t(size), '\0');
    std::ifstream in(p, std::ios::binary);
    if (!in || !in.read(text.data(), std::streamsize(size))) return err = "manifest_read", false;
    return ParseManifest(text, manifest_, err);
  }

  void Fail(uint32_t e, const char* why) {
    const Entry& en = manifest_.entries[e];
    Log("G6P202 failed fmt=%s w=%u h=%u hash=%016llx reason=%s mod=%s (the game's own texture stays)",
        GuestFormatName(en.key.format), en.key.width, en.key.height, (unsigned long long)en.key.hash, why,
        en.mod_id.c_str());
    stats_failed_++;
    std::lock_guard<std::mutex> lock(mutex_);
    states_[e] = State::kFailed;
  }

  // Refuses an entry for the budget: kBudget until an eviction frees memory (Collect). One log line per entry.
  void RefuseBudget(uint32_t e, uint64_t need, uint64_t resident) {
    if (need > manifest_.budget_bytes) {  // G6-P203 (D-429): can never fit; not retried
      Fail(e, "larger_than_budget");
      return;
    }
    // G6-P203 (D-429): it may be retried once the committed bytes fall below what they were now.
    for (uint64_t mark = refused_mark_.load(); resident < mark && !refused_mark_.compare_exchange_weak(mark, resident);) {
    }
    stats_budget_++;
    budget_pressure_.store(true, std::memory_order_release);
    {
      std::lock_guard<std::mutex> lock(mutex_);
      states_[e] = State::kBudget;
      budget_waiting_.store(true, std::memory_order_release);
    }
    if (budget_logged_.insert(e).second)
      Log("G6P202 budget entry=%u needs_mb=%.1f resident_mb=%.1f budget_mb=%llu (the game's own texture stays)", e,
          double(need) / 1048576.0, double(resident) / 1048576.0, (unsigned long long)(room_bytes_.load() >> 20));
  }

  void WorkerMain() {
    for (;;) {
      uint32_t e;
      {
        std::unique_lock<std::mutex> lock(mutex_);
        cv_.wait(lock, [this] { return stop_ || (!queue_.empty() && prepared_.size() < kMaxPrepared); });
        if (stop_) return;
        e = queue_.front();
        queue_.pop_front();
      }
      // A failure of any kind (including running out of memory) skips this picture; the game's texture stays.
      try {
        if (!WorkOne(e)) return;
      } catch (const std::exception&) {
        Fail(e, "exception");
      } catch (...) {
        Fail(e, "exception");
      }
    }
  }

  // Prepares one entry. Returns false only when the manager stops.
  bool WorkOne(uint32_t e) {
    {
      auto t0 = std::chrono::steady_clock::now();
      // Before decoding: a picture that cannot fit the budget is not read at all.
      uint64_t estimate = EstimateHostBytes(manifest_.entries[e]);
      uint64_t now_committed = committed_bytes_.load();
      if (now_committed + estimate > room_bytes_.load()) {
        RefuseBudget(e, estimate, now_committed);
        return true;
      }
      Image img;
      std::string err;
      if (!PrepareEntry(manifest_.entries[e], img, err)) {
        Fail(e, err.c_str());
        return true;
      }
      Prepared p;
      p.entry = e;
      p.format = ToDxgi(img.format);
      D3D12_RESOURCE_DESC desc = {};
      desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
      desc.Width = img.width;
      desc.Height = img.height;
      desc.DepthOrArraySize = 1;
      desc.MipLevels = uint16_t(img.levels.size());
      desc.Format = p.format;
      desc.SampleDesc.Count = 1;
      desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
      D3D12_RESOURCE_ALLOCATION_INFO info = device_->GetResourceAllocationInfo(0, 1, &desc);
      p.bytes = info.SizeInBytes;
      p.upload_bytes = 0;
      {
        UINT64 total = 0;
        device_->GetCopyableFootprints(&desc, 0, UINT(img.levels.size()), 0, nullptr, nullptr, nullptr, &total);
        p.upload_bytes = total;
      }
      // The texture and its upload buffer (until the GPU has copied it) both count against the budget.
      uint64_t need = p.bytes + p.upload_bytes;
      uint64_t prior = committed_bytes_.fetch_add(need);
      if (prior + need > room_bytes_.load()) {
        committed_bytes_ -= need;
        RefuseBudget(e, need, prior);
        return true;
      }
      for (uint64_t peak = peak_bytes_.load(); prior + need > peak && !peak_bytes_.compare_exchange_weak(peak, prior + need);) {
      }
      D3D12_HEAP_PROPERTIES heap_default = {D3D12_HEAP_TYPE_DEFAULT};
      D3D12_HEAP_PROPERTIES heap_upload = {D3D12_HEAP_TYPE_UPLOAD};
      if (FAILED(device_->CreateCommittedResource(&heap_default, D3D12_HEAP_FLAG_NONE, &desc,
                                                  D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                                  IID_PPV_ARGS(&p.texture)))) {
        committed_bytes_ -= need;
        Fail(e, "create_texture");
        return true;
      }
      p.footprints.resize(img.levels.size());
      std::vector<UINT> rows(img.levels.size());
      std::vector<UINT64> row_bytes(img.levels.size());
      UINT64 upload_size = 0;
      device_->GetCopyableFootprints(&desc, 0, UINT(img.levels.size()), 0, p.footprints.data(), rows.data(),
                                     row_bytes.data(), &upload_size);
      D3D12_RESOURCE_DESC buf = {};
      buf.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
      buf.Width = upload_size;
      buf.Height = 1;
      buf.DepthOrArraySize = 1;
      buf.MipLevels = 1;
      buf.SampleDesc.Count = 1;
      buf.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
      void* mapped = nullptr;
      if (FAILED(device_->CreateCommittedResource(&heap_upload, D3D12_HEAP_FLAG_NONE, &buf,
                                                  D3D12_RESOURCE_STATE_GENERIC_READ, nullptr,
                                                  IID_PPV_ARGS(&p.upload))) ||
          FAILED(p.upload->Map(0, nullptr, &mapped))) {
        committed_bytes_ -= need;
        Fail(e, "create_upload");
        return true;
      }
      for (size_t i = 0; i < img.levels.size(); ++i) {
        const Level& l = img.levels[i];
        uint8_t* dst = static_cast<uint8_t*>(mapped) + p.footprints[i].Offset;
        for (uint32_t r = 0; r < l.rows && r < rows[i]; ++r)
          std::memcpy(dst + size_t(r) * p.footprints[i].Footprint.RowPitch,
                      img.data.data() + l.offset + size_t(r) * l.row_bytes,
                      std::min<size_t>(l.row_bytes, size_t(row_bytes[i])));
      }
      p.upload->Unmap(0, nullptr);
      p.prep_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
      stats_prep_us_ += uint64_t(p.prep_ms * 1000.0);
      {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stop_) return false;
        states_[e] = State::kPrepared;
        prepared_.push_back(std::move(p));
      }
      prepared_flag_.store(true, std::memory_order_release);
    }
    return true;
  }

  ID3D12Device* device_ = nullptr;
  LogFn log_ = nullptr;
  bool active_ = false;
  bool log_mode_ = false;
  Manifest manifest_;

  std::mutex mutex_;
  std::condition_variable cv_;
  bool stop_ = false;
  std::thread worker_;
  std::deque<uint32_t> queue_;
  std::deque<Prepared> prepared_;
  std::vector<State> states_;
  std::unordered_map<uint32_t, std::shared_ptr<Replacement>> resident_;
  std::unordered_set<uint32_t> budget_logged_;
  std::atomic<bool> prepared_flag_{false};
  std::atomic<bool> budget_pressure_{false};
  std::atomic<uint64_t> room_bytes_{kDefaultBudgetBytes};  // D-482: the limit right now, never above the manifest's
  RoomGuard room_guard_;                                   // render thread
  std::chrono::steady_clock::time_point next_room_{}, born_ = std::chrono::steady_clock::now();
  Microsoft::WRL::ComPtr<IDXGIAdapter3> adapter_;
  bool adapter_asked_ = false;
  std::atomic<uint64_t> committed_bytes_{0};

  // Render thread only.
  std::deque<UploadRelease> upload_release_;
  std::unordered_set<Key, KeyHasher> seen_;
  uint32_t next_id_ = 0;
  uint64_t next_stats_frame_ = 600;
  uint64_t stats_hashed_ = 0, stats_hash_us_ = 0, stats_matched_ = 0, stats_evicted_ = 0;
  std::atomic<uint64_t> stats_ready_{0}, stats_failed_{0}, stats_budget_{0};
  std::atomic<uint64_t> peak_bytes_{0}, stats_prep_us_{0};  // G6-P203 (D-429)
  // G6-P203 (D-429): stale-detach and retry (stats render thread only).
  std::atomic<bool> budget_waiting_{false};
  std::atomic<uint64_t> refused_mark_{UINT64_MAX};
  std::atomic<bool> detach_request_{false};
  std::atomic<uint32_t> retry_epoch_{1};
  uint64_t stats_detached_ = 0, stats_retried_ = 0;
  uint32_t detach_tick_ = 0;
};

}  // namespace r3hd_texrepl
