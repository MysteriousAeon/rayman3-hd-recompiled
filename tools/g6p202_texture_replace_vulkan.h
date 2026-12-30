// G6-P206 (D-433): host-side high-resolution texture replacement, Vulkan residency.
// Installed as include/rex/g6p202_texture_replace_vulkan.h by tools/r3hd_vulkan_parity_patch.py and included by
// src/graphics/vulkan/texture_cache.cpp only. Reuses tools/g6p202_texture_replace.h verbatim for manifest parsing,
// XXH64 base-level identity hashing, PNG/DDS decode, BC1/BC3 compression, HD+ transforms and budget rules.
//
// Off unless R3HD_TEXTURE_REPLACE names a manifest (or R3HD_TEXTURE_REPLACE_LOG=1 asks for the identification log):
// then the texture cache pays one predictable branch per base-level load and nothing per draw.
//
// Lifetimes:
// - One VulkanReplacement per identity, shared (std::shared_ptr) by every guest VulkanTexture whose base bytes match.
// - Pictures are read, decoded, mirrored, mip-generated and compressed on one CPU worker thread (zero Vulkan calls on
//   the worker thread, so VmaAllocator / VkDevice are only ever touched on the render thread).
// - Render thread Pump() creates the VMA staging VkBuffer + device-local VkImage, copies mip planes into the staging
//   buffer, and records UNDEFINED -> TRANSFER_DST -> vkCmdCopyBufferToImage -> SHADER_READ_ONLY_OPTIMAL via the
//   VulkanCommandProcessor's DeferredCommandBuffer.
// - Staging buffers and evicted VulkanReplacements (VkImageViews + VmaImage) are destroyed only after the submission
//   that last referenced them has completed.
#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include <rex/g6p202_texture_replace.h>
#include <rex/ui/vulkan/device.h>
#include <rex/ui/vulkan/mem_alloc.h>

namespace r3hd_texrepl {

inline VkFormat ToVkFormat(HostFormat f) {
  switch (f) {
    case HostFormat::kBC1: return VK_FORMAT_BC1_RGBA_UNORM_BLOCK;
    case HostFormat::kBC2: return VK_FORMAT_BC2_UNORM_BLOCK;
    case HostFormat::kBC3: return VK_FORMAT_BC3_UNORM_BLOCK;
    default: return VK_FORMAT_R8G8B8A8_UNORM;
  }
}

inline const char* VkFormatShortName(VkFormat f) {
  switch (f) {
    case VK_FORMAT_BC1_RGBA_UNORM_BLOCK: return "BC1";
    case VK_FORMAT_BC2_UNORM_BLOCK: return "BC2";
    case VK_FORMAT_BC3_UNORM_BLOCK: return "BC3";
    default: return "RGBA8";
  }
}

struct VulkanReplacement {
  uint32_t entry = 0;
  uint32_t id = 0;
  uint32_t scale_log2 = 0;
  uint32_t image_levels = 0;
  VkFormat format = VK_FORMAT_UNDEFINED;
  uint64_t bytes = 0;
  VkImage image = VK_NULL_HANDLE;
  VmaAllocation allocation = VK_NULL_HANDLE;
  uint64_t last_used_submission = 0;
  uint64_t last_used_frame = 0;
  // (host_swizzle << 4 | view_levels) -> VkImageView
  std::unordered_map<uint32_t, VkImageView> views;
};

class VulkanManager {
 public:
  using LogFn = void (*)(const char*);

  ~VulkanManager() { Shutdown(); }

  bool Init(const rex::ui::vulkan::VulkanDevice* vulkan_device, VmaAllocator allocator, LogFn log) {
    vulkan_device_ = vulkan_device;
    allocator_ = allocator;
    log_ = log;
    const char* lm = std::getenv("R3HD_TEXTURE_REPLACE_LOG");
    log_mode_ = lm && lm[0] == '1' && lm[1] == 0;
    const char* path = std::getenv("R3HD_TEXTURE_REPLACE");
    if (path && *path) {
      std::string err;
      if (LoadManifestFile(PathFromUtf8(path), err)) {
        active_ = true;
        states_.assign(manifest_.entries.size(), State::kIdle);
        const uint64_t card = CardMemory();
        manifest_.budget_bytes = LimitBudget(manifest_.budget_bytes, card);
        room_bytes_ = manifest_.budget_bytes;
        Log("G6P202 texture_replace=on backend=vulkan entries=%zu shapes=%zu budget_mb=%llu card_mb=%llu",
            manifest_.entries.size(), manifest_.shapes.size(),
            (unsigned long long)(manifest_.budget_bytes >> 20), (unsigned long long)(card >> 20));
        worker_ = std::thread([this] { WorkerMain(); });
      } else {
        Log("G6P202 texture_replace=refused backend=vulkan reason=%s", err.c_str());
      }
    } else {
      Log("G6P202 texture_replace=off backend=vulkan");
    }
    if (log_mode_) Log("G6P202 identify_log=on backend=vulkan (every DXT base load is hashed once per identity)");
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

  bool Wants(GuestFormat f, uint32_t w, uint32_t h) const {
    if (log_mode_) return true;
    return active_ && manifest_.shapes.count(ShapeOf(f, w, h)) != 0;
  }

  std::shared_ptr<VulkanReplacement> OnBaseLoaded(const Key& key, uint32_t guest_levels, uint64_t hash_us,
                                                  bool* pending, const char* detail_for_log,
                                                  bool* listed = nullptr) {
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

  std::shared_ptr<VulkanReplacement> Retry(const Key& key, bool* pending) {
    if (pending) *pending = false;
    if (!active_) return nullptr;
    auto it = manifest_.index.find(key);
    if (it == manifest_.index.end()) return nullptr;
    stats_retried_++;
    return Request(it->second, pending);
  }

  uint32_t retry_epoch() const { return retry_epoch_.load(std::memory_order_relaxed); }

  bool TakeDetachRequest() { return detach_request_.exchange(false, std::memory_order_acq_rel); }

  void NoteDetached(uint32_t n) {
    stats_detached_ += n;
    budget_pressure_.store(true, std::memory_order_release);
  }

  static constexpr uint64_t kStaleFrames = 900;

  bool HasPrepared() const { return prepared_flag_.load(std::memory_order_acquire); }

  std::shared_ptr<VulkanReplacement> FindResident(const Key& key) {
    auto it = manifest_.index.find(key);
    if (it == manifest_.index.end()) return nullptr;
    std::lock_guard<std::mutex> lock(mutex_);
    auto r = resident_.find(it->second);
    return r == resident_.end() ? nullptr : r->second;
  }

  bool IsFailed(const Key& key) {
    auto it = manifest_.index.find(key);
    if (it == manifest_.index.end()) return false;
    std::lock_guard<std::mutex> lock(mutex_);
    return states_[it->second] == State::kFailed;
  }

  // Render thread: create or return cached 2D_ARRAY VkImageView for a replacement.
  template <class SwizzleFn>
  VkImageView GetOrCreateView(VulkanReplacement& r, uint32_t host_swizzle, uint32_t guest_levels,
                              SwizzleFn&& component_swizzle) {
    if (!vulkan_device_ || r.image == VK_NULL_HANDLE) return VK_NULL_HANDLE;
    if (!vulkan_device_->properties().imageViewFormatSwizzle) {
      host_swizzle = 0x688u;  // XE_GPU_TEXTURE_SWIZZLE_RGBA
    }
    const uint32_t view_levels = ViewLevels(guest_levels, r.scale_log2, r.image_levels);
    const uint32_t view_key = (host_swizzle << 5) | (view_levels & 0x1Fu);
    auto it = r.views.find(view_key);
    if (it != r.views.end()) return it->second;

    VkImageViewCreateInfo ci{};
    ci.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO;
    ci.image = r.image;
    ci.viewType = VK_IMAGE_VIEW_TYPE_2D_ARRAY;
    ci.format = r.format;
    ci.components.r = component_swizzle(host_swizzle, 0);
    ci.components.g = component_swizzle(host_swizzle, 1);
    ci.components.b = component_swizzle(host_swizzle, 2);
    ci.components.a = component_swizzle(host_swizzle, 3);
    ci.subresourceRange.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
    ci.subresourceRange.baseMipLevel = 0;
    ci.subresourceRange.levelCount = view_levels;
    ci.subresourceRange.baseArrayLayer = 0;
    ci.subresourceRange.layerCount = 1;

    VkImageView view = VK_NULL_HANDLE;
    if (vulkan_device_->functions().vkCreateImageView(vulkan_device_->device(), &ci, nullptr, &view) != VK_SUCCESS) {
      return VK_NULL_HANDLE;
    }
    r.views.emplace(view_key, view);
    return view;
  }

  // Render thread, inside an open submission. `record(VkImage, VkBuffer, const VkBufferImageCopy*, uint32_t)`
  // records UNDEFINED->TRANSFER_DST barrier, copies, and TRANSFER_DST->SHADER_READ_ONLY_OPTIMAL barrier.
  template <class Record>
  uint32_t Pump(uint64_t submission, uint64_t frame, Record&& record) {
    if (!prepared_flag_.exchange(false, std::memory_order_acq_rel)) return 0;
    std::deque<PreparedCpu> done;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      done.swap(prepared_);
    }
    cv_.notify_one();
    uint32_t n = 0;
    for (PreparedCpu& p : done) {
      const Entry& e = manifest_.entries[p.entry];
      const VkFormat vk_fmt = ToVkFormat(p.image.format);
      const uint32_t levels = uint32_t(p.image.levels.size());
      if (levels == 0 || !allocator_ || !vulkan_device_) {
        MarkFailed(p.entry, "vulkan_unavailable");
        continue;
      }

      // Compute tightly-packed staging layout (16-byte aligned per mip for BC blocks).
      uint64_t total_staging = 0;
      std::vector<VkBufferImageCopy> regions(levels);
      for (uint32_t m = 0; m < levels; ++m) {
        total_staging = (total_staging + 15ull) & ~15ull;
        const Level& lvl = p.image.levels[m];
        VkBufferImageCopy& reg = regions[m];
        reg = {};
        reg.bufferOffset = total_staging;
        reg.bufferRowLength = 0;
        reg.bufferImageHeight = 0;
        reg.imageSubresource.aspectMask = VK_IMAGE_ASPECT_COLOR_BIT;
        reg.imageSubresource.mipLevel = m;
        reg.imageSubresource.baseArrayLayer = 0;
        reg.imageSubresource.layerCount = 1;
        reg.imageExtent.width = lvl.width;
        reg.imageExtent.height = lvl.height;
        reg.imageExtent.depth = 1;
        total_staging += uint64_t(lvl.row_bytes) * uint64_t(lvl.rows);
      }

      // Check budget before allocating GPU resources.
      const uint64_t est_need = total_staging * 2ull;
      if (committed_bytes_ + est_need > room_bytes_) {
        budget_pressure_.store(true, std::memory_order_release);
        std::lock_guard<std::mutex> lock(mutex_);
        states_[p.entry] = State::kIdle;
        stats_budget_refused_++;
        continue;
      }

      VkImageCreateInfo ici{};
      ici.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO;
      ici.imageType = VK_IMAGE_TYPE_2D;
      ici.format = vk_fmt;
      ici.extent = {p.image.width, p.image.height, 1};
      ici.mipLevels = levels;
      ici.arrayLayers = 1;
      ici.samples = VK_SAMPLE_COUNT_1_BIT;
      ici.tiling = VK_IMAGE_TILING_OPTIMAL;
      ici.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
      ici.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
      ici.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;

      VmaAllocationCreateInfo img_aci{};
      img_aci.usage = VMA_MEMORY_USAGE_GPU_ONLY;
      VkImage vk_image = VK_NULL_HANDLE;
      VmaAllocation img_alloc = VK_NULL_HANDLE;
      VmaAllocationInfo img_info{};
      if (vmaCreateImage(allocator_, &ici, &img_aci, &vk_image, &img_alloc, &img_info) != VK_SUCCESS) {
        MarkFailed(p.entry, "vma_create_image");
        continue;
      }

      VkBufferCreateInfo bci{};
      bci.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
      bci.size = total_staging;
      bci.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT;
      bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;

      VmaAllocationCreateInfo buf_aci{};
      buf_aci.usage = VMA_MEMORY_USAGE_CPU_ONLY;
      buf_aci.flags = VMA_ALLOCATION_CREATE_MAPPED_BIT;
      VkBuffer staging_buf = VK_NULL_HANDLE;
      VmaAllocation staging_alloc = VK_NULL_HANDLE;
      VmaAllocationInfo staging_info{};
      if (vmaCreateBuffer(allocator_, &bci, &buf_aci, &staging_buf, &staging_alloc, &staging_info) != VK_SUCCESS ||
          !staging_info.pMappedData) {
        vmaDestroyImage(allocator_, vk_image, img_alloc);
        MarkFailed(p.entry, "vma_create_staging");
        continue;
      }

      uint8_t* dst = static_cast<uint8_t*>(staging_info.pMappedData);
      for (uint32_t m = 0; m < levels; ++m) {
        const Level& lvl = p.image.levels[m];
        const size_t level_bytes = size_t(lvl.row_bytes) * size_t(lvl.rows);
        std::memcpy(dst + regions[m].bufferOffset, p.image.data.data() + lvl.offset, level_bytes);
      }
      vmaFlushAllocation(allocator_, staging_alloc, 0, total_staging);

      const uint64_t image_bytes = uint64_t(img_info.size);
      const uint64_t staging_bytes = uint64_t(staging_info.size);
      committed_bytes_ += image_bytes + staging_bytes;
      if (committed_bytes_ > peak_bytes_) peak_bytes_ = committed_bytes_;

      record(vk_image, staging_buf, regions.data(), levels);
      staging_release_.push_back({submission, staging_buf, staging_alloc, staging_bytes});

      auto r = std::make_shared<VulkanReplacement>();
      r->entry = p.entry;
      r->id = ++next_id_;
      r->scale_log2 = e.scale_log2;
      r->image_levels = levels;
      r->format = vk_fmt;
      r->bytes = image_bytes;
      r->image = vk_image;
      r->allocation = img_alloc;
      r->last_used_submission = submission;
      r->last_used_frame = frame;
      {
        std::lock_guard<std::mutex> lock(mutex_);
        resident_[p.entry] = r;
        states_[p.entry] = State::kReady;
      }
      stats_ready_++;
      Log("G6P202 ready backend=vulkan fmt=%s w=%u h=%u hash=%016llx scale=%u host=%ux%u %s levels=%u mb=%.2f "
          "prep_ms=%.1f mod=%s",
          GuestFormatName(e.key.format), e.key.width, e.key.height, (unsigned long long)e.key.hash,
          1u << e.scale_log2, e.ReplacementWidth(), e.ReplacementHeight(), VkFormatShortName(vk_fmt), r->image_levels,
          double(image_bytes) / 1048576.0, p.prep_ms, e.mod_id.c_str());
      ++n;
    }
    return n;
  }

  void Collect(uint64_t completed_submission) {
    bool freed = false;
    while (!staging_release_.empty() && staging_release_.front().submission <= completed_submission) {
      auto& s = staging_release_.front();
      if (allocator_ && s.buffer != VK_NULL_HANDLE) {
        vmaDestroyBuffer(allocator_, s.buffer, s.allocation);
      }
      committed_bytes_ = (committed_bytes_ >= s.bytes) ? (committed_bytes_ - s.bytes) : 0;
      staging_release_.pop_front();
      freed = true;
    }
    if (!active_) return;
    if (AskRoom()) freed = true;
    if (budget_pressure_.exchange(false, std::memory_order_acq_rel)) {
      // The oldest first and only as many as needed, as the D3D12 renderer does since G6-P203 (D-429).
      std::vector<std::pair<uint64_t, uint32_t>> candidates;
      std::vector<std::shared_ptr<VulkanReplacement>> victims;
      {
        std::lock_guard<std::mutex> lock(mutex_);
        for (auto& [e, r] : resident_)
          if (r && r.use_count() == 1 && r->last_used_submission <= completed_submission)
            candidates.emplace_back(r->last_used_submission, e);
        std::sort(candidates.begin(), candidates.end());
        uint64_t left = committed_bytes_;
        for (auto& [used, e] : candidates) {
          auto it = resident_.find(e);
          left -= std::min(left, uint64_t(it->second->bytes));
          victims.push_back(std::move(it->second));
          resident_.erase(it);
          states_[e] = State::kIdle;
          if (left <= room_bytes_ * 9 / 10) break;
        }
      }
      if (victims.empty()) {
        detach_request_.store(true, std::memory_order_release);
      } else {
        for (auto& v : victims) {
          DestroyReplacement(*v);
          committed_bytes_ = (committed_bytes_ >= v->bytes) ? (committed_bytes_ - v->bytes) : 0;
          stats_evicted_++;
        }
        freed = true;
      }
    }
    if (freed) {
      retry_epoch_.fetch_add(1, std::memory_order_relaxed);
    }
  }

  void ReleaseAll() {
    Shutdown();
    for (auto& s : staging_release_) {
      if (allocator_ && s.buffer != VK_NULL_HANDLE) {
        vmaDestroyBuffer(allocator_, s.buffer, s.allocation);
      }
    }
    staging_release_.clear();
    {
      std::lock_guard<std::mutex> lock(mutex_);
      for (auto& [e, r] : resident_) {
        if (r) DestroyReplacement(*r);
      }
      resident_.clear();
    }
    committed_bytes_ = 0;
  }

  void MaybeLogStats(uint64_t frame) {
    if (!enabled() || frame == 0 || (frame % 1800) != 0) return;
    Log("G6P202 stats backend=vulkan frame=%llu hashed=%llu hash_ms=%.1f matched=%llu ready=%llu evicted=%llu "
        "detached=%llu retried=%llu budget_refused=%llu failed=%llu mb=%.2f peak_mb=%.2f",
        (unsigned long long)frame, (unsigned long long)stats_hashed_, double(stats_hash_us_) / 1000.0,
        (unsigned long long)stats_matched_, (unsigned long long)stats_ready_, (unsigned long long)stats_evicted_,
        (unsigned long long)stats_detached_, (unsigned long long)stats_retried_,
        (unsigned long long)stats_budget_refused_, (unsigned long long)stats_failed_,
        double(committed_bytes_) / 1048576.0, double(peak_bytes_) / 1048576.0);
  }

 private:
  // D-482: about once a second, what the system leaves the pictures now. Returns whether there is more room.
  bool AskRoom() {
    const auto now = std::chrono::steady_clock::now();
    if (now < next_room_) return false;
    next_room_ = now + std::chrono::seconds(1);
    uint64_t usage = 0;
    const uint64_t budget = CardMemory(&usage), before = room_bytes_;
    room_bytes_ = room_guard_.Update(manifest_.budget_bytes, budget, usage, committed_bytes_);
    // Asked again every second while they hold too much: what is on the screen now may be unused in a moment.
    if (committed_bytes_ > room_bytes_) budget_pressure_.store(true, std::memory_order_release);
    if (room_bytes_ == before) return false;
    Log("G6P202 room_mb=%llu was_mb=%llu card_mb=%llu card_used_mb=%llu pictures_mb=%llu backend=vulkan",
        (unsigned long long)(room_bytes_ >> 20), (unsigned long long)(before >> 20), (unsigned long long)(budget >> 20),
        (unsigned long long)(usage >> 20), (unsigned long long)(committed_bytes_ >> 20));
    return room_bytes_ > before;
  }

  // What the largest memory of the card itself offers this process (VMA's estimate without VK_EXT_memory_budget);
  // `usage`: what the process uses of it.
  uint64_t CardMemory(uint64_t* usage = nullptr) const {
    if (usage) *usage = 0;
    if (const uint64_t test = TestCardBytes(std::chrono::duration<double>(std::chrono::steady_clock::now() - born_).count()))
      return test;
    const VkPhysicalDeviceMemoryProperties* memory = nullptr;
    VmaBudget room[VK_MAX_MEMORY_HEAPS] = {};
    vmaGetMemoryProperties(allocator_, &memory);
    vmaGetHeapBudgets(allocator_, room);
    uint64_t best = 0;
    for (uint32_t i = 0; i < memory->memoryHeapCount; ++i) {
      if (!(memory->memoryHeaps[i].flags & VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) || room[i].budget <= best) continue;
      best = room[i].budget;
      if (usage) *usage = room[i].usage;
    }
    return best;
  }

  enum class State : uint8_t { kIdle, kQueued, kPrepared, kReady, kFailed };
  static constexpr size_t kMaxPrepared = 4;
  static constexpr size_t kMaxSeen = 4096;

  struct PreparedCpu {
    uint32_t entry = 0;
    Image image;
    double prep_ms = 0.0;
  };

  bool LoadManifestFile(const std::filesystem::path& path, std::string& err) {
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    if (!f) {
      err = "open_failed";
      return false;
    }
    const auto sz = f.tellg();
    if (sz <= 0 || size_t(sz) > kMaxManifestBytes) {
      err = "manifest_size";
      return false;
    }
    std::string text(size_t(sz), '\0');
    f.seekg(0);
    if (!f.read(text.data(), sz)) {
      err = "read_failed";
      return false;
    }
    return ParseManifest(text, manifest_, err);
  }

  struct PendingStaging {
    uint64_t submission = 0;
    VkBuffer buffer = VK_NULL_HANDLE;
    VmaAllocation allocation = VK_NULL_HANDLE;
    uint64_t bytes = 0;
  };

  std::shared_ptr<VulkanReplacement> Request(uint32_t e, bool* pending) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (states_[e] == State::kReady) {
      auto r = resident_[e];
      if (r) return r;
      states_[e] = State::kIdle;
    }
    if (states_[e] == State::kIdle) {
      if (EstimateHostBytes(manifest_.entries[e]) > manifest_.budget_bytes) {
        states_[e] = State::kFailed;
        stats_failed_++;
        const Entry& ent = manifest_.entries[e];
        Log("G6P202 failed backend=vulkan fmt=%s w=%u h=%u hash=%016llx reason=exceeds_budget mod=%s",
            GuestFormatName(ent.key.format), ent.key.width, ent.key.height,
            (unsigned long long)ent.key.hash, ent.mod_id.c_str());
        if (pending) *pending = false;
        return nullptr;
      }
      states_[e] = State::kQueued;
      queue_.push_back(e);
      cv_.notify_one();
    }
    if (pending) *pending = states_[e] == State::kQueued || states_[e] == State::kPrepared;
    return nullptr;
  }

  void DestroyReplacement(VulkanReplacement& r) {
    if (vulkan_device_) {
      const auto& dfn = vulkan_device_->functions();
      const VkDevice dev = vulkan_device_->device();
      for (auto& [k, v] : r.views) {
        if (v != VK_NULL_HANDLE) dfn.vkDestroyImageView(dev, v, nullptr);
      }
      r.views.clear();
    }
    if (allocator_ && r.image != VK_NULL_HANDLE) {
      vmaDestroyImage(allocator_, r.image, r.allocation);
      r.image = VK_NULL_HANDLE;
      r.allocation = VK_NULL_HANDLE;
    }
  }

  void MarkFailed(uint32_t entry_idx, const char* reason) {
    const Entry& e = manifest_.entries[entry_idx];
    {
      std::lock_guard<std::mutex> lock(mutex_);
      states_[entry_idx] = State::kFailed;
    }
    stats_failed_++;
    Log("G6P202 failed backend=vulkan fmt=%s w=%u h=%u hash=%016llx reason=%s mod=%s",
        GuestFormatName(e.key.format), e.key.width, e.key.height, (unsigned long long)e.key.hash,
        reason ? reason : "unknown", e.mod_id.c_str());
  }

  void WorkerMain() {
    while (true) {
      uint32_t e = 0;
      {
        std::unique_lock<std::mutex> lock(mutex_);
        cv_.wait(lock, [this] { return stop_ || (!queue_.empty() && prepared_.size() < kMaxPrepared); });
        if (stop_) return;
        e = queue_.front();
        queue_.pop_front();
      }
      const auto t0 = std::chrono::steady_clock::now();
      Image img;
      std::string err;
      const bool ok = PrepareEntry(manifest_.entries[e], img, err);
      const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
      if (!ok) {
        MarkFailed(e, err.c_str());
        continue;
      }
      {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stop_) return;
        prepared_.push_back(PreparedCpu{e, std::move(img), ms});
        states_[e] = State::kPrepared;
        prepared_flag_.store(true, std::memory_order_release);
      }
    }
  }

  void Log(const char* fmt, ...) const {
    if (!log_) return;
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    std::vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    log_(buf);
  }

  const rex::ui::vulkan::VulkanDevice* vulkan_device_ = nullptr;
  VmaAllocator allocator_ = VK_NULL_HANDLE;
  LogFn log_ = nullptr;
  bool active_ = false;
  bool log_mode_ = false;
  Manifest manifest_;
  std::unordered_set<Key, KeyHasher> seen_;

  std::mutex mutex_;
  std::condition_variable cv_;
  bool stop_ = false;
  std::thread worker_;
  std::vector<State> states_;
  std::deque<uint32_t> queue_;
  std::deque<PreparedCpu> prepared_;
  std::atomic<bool> prepared_flag_{false};
  std::unordered_map<uint32_t, std::shared_ptr<VulkanReplacement>> resident_;
  std::deque<PendingStaging> staging_release_;

  uint32_t next_id_ = 0;
  uint64_t committed_bytes_ = 0;
  uint64_t peak_bytes_ = 0;
  std::atomic<bool> budget_pressure_{false};
  uint64_t room_bytes_ = kDefaultBudgetBytes;  // D-482: the limit right now (render thread), never above the manifest's
  RoomGuard room_guard_;
  std::chrono::steady_clock::time_point next_room_{}, born_ = std::chrono::steady_clock::now();
  std::atomic<bool> detach_request_{false};
  std::atomic<uint32_t> retry_epoch_{1};

  uint64_t stats_hashed_ = 0;
  uint64_t stats_hash_us_ = 0;
  uint64_t stats_matched_ = 0;
  uint64_t stats_ready_ = 0;
  uint64_t stats_evicted_ = 0;
  uint64_t stats_detached_ = 0;
  uint64_t stats_retried_ = 0;
  uint64_t stats_budget_refused_ = 0;
  uint64_t stats_failed_ = 0;
};

}  // namespace r3hd_texrepl
