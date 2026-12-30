// G6-P206 (D-433): Focused standalone unit tests for r3hd_texrepl::VulkanManager
// (tools/g6p202_texture_replace_vulkan.h) using mock VulkanDevice and VMA stubs.
// Verifies upload layout, deferred staging destruction, image-view caching & swizzle fallback,
// pre-decode & runtime memory budget enforcement, submission-safe eviction, retry epoch recovery,
// and leak-free ReleaseAll(). Synthetic DDS data only; no GPU or game data required.
#define XXH_INLINE_ALL
#define G6P202_NO_STB

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>
#include <thread>
#include <vector>

#include <g6p202_texture_replace_vulkan.h>

using namespace r3hd_texrepl;

static int g_pass = 0, g_fail = 0;
#define CHECK(cond, what)                                   \
  do {                                                      \
    if (cond) {                                             \
      ++g_pass;                                             \
    } else {                                                \
      ++g_fail;                                             \
      std::printf("FAIL %s (line %d)\n", what, __LINE__);   \
    }                                                       \
  } while (0)

static std::vector<uint8_t> MakeBc1Dds(uint32_t w, uint32_t h, uint32_t levels) {
  std::vector<uint8_t> d(128, 0);
  std::memcpy(d.data(), "DDS ", 4);
  auto put = [&](size_t at, uint32_t v) {
    d[at] = uint8_t(v);
    d[at + 1] = uint8_t(v >> 8);
    d[at + 2] = uint8_t(v >> 16);
    d[at + 3] = uint8_t(v >> 24);
  };
  put(4, 124);
  put(8, 0x1007u | (levels > 1 ? 0x20000u : 0u));
  put(12, h);
  put(16, w);
  put(28, levels);
  put(76, 32);
  put(80, 0x4u);
  std::memcpy(d.data() + 84, "DXT1", 4);
  put(108, 0x1000u);
  uint32_t lw = w, lh = h;
  for (uint32_t m = 0; m < levels; ++m) {
    size_t blocks = size_t((lw + 3) / 4) * size_t((lh + 3) / 4);
    size_t bytes = blocks * 8;
    size_t old_sz = d.size();
    d.resize(old_sz + bytes, uint8_t(0xA0 + m));
    lw = std::max(1u, lw >> 1);
    lh = std::max(1u, lh >> 1);
  }
  return d;
}

static bool WaitForPrepared(VulkanManager& mgr, int timeout_ms = 3000) {
  for (int i = 0; i < timeout_ms / 5; ++i) {
    if (mgr.HasPrepared()) return true;
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  return false;
}

static std::vector<std::string> g_logs;
static void CaptureLog(const char* line) { g_logs.emplace_back(line ? line : ""); }

static VkComponentSwizzle TestSwizzle(uint32_t swiz, uint32_t idx) {
  uint32_t c = (swiz >> (idx * 3)) & 7u;
  switch (c) {
    case 0: return VK_COMPONENT_SWIZZLE_R;
    case 1: return VK_COMPONENT_SWIZZLE_G;
    case 2: return VK_COMPONENT_SWIZZLE_B;
    case 3: return VK_COMPONENT_SWIZZLE_A;
    case 4: return VK_COMPONENT_SWIZZLE_ZERO;
    case 5: return VK_COMPONENT_SWIZZLE_ONE;
    default: return VK_COMPONENT_SWIZZLE_IDENTITY;
  }
}

int main() {
  namespace fs = std::filesystem;
  const fs::path tmp = fs::temp_directory_path() / "r3hd_g6p206_vk_texrepl_test";
  fs::remove_all(tmp);
  fs::create_directories(tmp);

  // Create two synthetic 2x BC1 DDS textures (guest 64x64 -> replacement 128x128, 3 mips).
  auto dds1 = MakeBc1Dds(128, 128, 3);
  auto dds2 = MakeBc1Dds(128, 128, 3);
  // Create a third entry whose declared size exceeds budget_mb (64 MB minimum budget).
  const fs::path p1 = tmp / "tex1.dds";
  const fs::path p2 = tmp / "tex2.dds";
  const fs::path p3 = tmp / "huge.dds";
  {
    std::ofstream f1(p1, std::ios::binary);
    f1.write(reinterpret_cast<const char*>(dds1.data()), std::streamsize(dds1.size()));
    std::ofstream f2(p2, std::ios::binary);
    f2.write(reinterpret_cast<const char*>(dds2.data()), std::streamsize(dds2.size()));
    std::ofstream f3(p3, std::ios::binary);
    f3.write("DDS ", 4);
  }

  const uint64_t h1 = 0x1111222233334444ull;
  const uint64_t h2 = 0x5555666677778888ull;
  const uint64_t h3 = 0x9999aaaabbbbccccull;
  const uint64_t huge_size = 70ull << 20;  // 70 MiB > 64 MiB budget

  const fs::path manifest_path = tmp / "manifest.txt";
  {
    std::ofstream mf(manifest_path, std::ios::binary);
    mf << "R3HD_TEXTURE_REPLACE 2\n";
    mf << "budget_mb 64\n";
    mf << "tex DXT1 64 64 1111222233334444 2 c none " << dds1.size() << " mod_a " << p1.string() << "\n";
    mf << "tex DXT1 64 64 5555666677778888 2 c none " << dds2.size() << " mod_b " << p2.string() << "\n";
    mf << "tex DXT1 64 64 9999aaaabbbbcccc 2 c none " << huge_size << " mod_c " << p3.string() << "\n";
    mf << "end 3\n";
  }

  setenv("R3HD_TEXTURE_REPLACE", manifest_path.c_str(), 1);
  unsetenv("R3HD_TEXTURE_REPLACE_LOG");

  rex::ui::vulkan::VulkanDevice mock_dev;
  VmaAllocator mock_alloc = reinterpret_cast<VmaAllocator>(0x2);

  // 0. D-478: the card's own memory limits the budget; other memory of the computer does not count.
  for (const auto& [card_mb, want_mb] : {std::pair{8192, 1024}, std::pair{1600, 400}, std::pair{128, 32}}) {
    const fs::path big = tmp / "big.txt";
    std::ofstream(big, std::ios::binary) << "R3HD_TEXTURE_REPLACE 2\nbudget_mb 1024\ntex DXT1 64 64 1111222233334444 2 c none "
                                         << dds1.size() << " mod_a " << p1.string() << "\nend 1\n";
    setenv("R3HD_TEXTURE_REPLACE", big.c_str(), 1);
    r3hd_mock_vma::GlobalState().memory.memoryHeaps[1].size = uint64_t(card_mb) << 20;
    g_logs.clear();
    VulkanManager mgr;
    CHECK(mgr.Init(&mock_dev, mock_alloc, CaptureLog), "init_with_card_memory");
    const std::string want = "budget_mb=" + std::to_string(want_mb) + " card_mb=" + std::to_string(card_mb);
    CHECK(!g_logs.empty() && g_logs.front().ends_with(want), "budget_follows_the_card");
    mgr.ReleaseAll();
  }
  // 0b. D-482: the room shrinks while the game runs; more room than the first answer's limit is never taken.
  {
    auto& card = r3hd_mock_vma::GlobalState().memory.memoryHeaps[1].size;
    card = 8ull << 30;
    g_logs.clear();
    VulkanManager mgr;
    CHECK(mgr.Init(&mock_dev, mock_alloc, CaptureLog), "init_before_the_room_shrinks");
    mgr.Collect(1);
    card = 80ull << 20;
    std::this_thread::sleep_for(std::chrono::milliseconds(1100));
    mgr.Collect(2);
    CHECK(g_logs.back().starts_with("G6P202 room_mb=70 was_mb=1024 card_mb=80"), "less_room_counts_within_a_second");
    const size_t n = g_logs.size();
    card = 64ull << 20;
    mgr.Collect(3);
    CHECK(g_logs.size() == n, "the_system_is_not_asked_every_time");
    mgr.ReleaseAll();
  }
  // 0c. D-482: with room for one of two unused pictures, only the one used longer ago goes.
  {
    auto& card = r3hd_mock_vma::GlobalState().memory.memoryHeaps[1].size;
    card = 8ull << 30;
    const fs::path two = tmp / "two.txt";
    std::ofstream(two, std::ios::binary) << "R3HD_TEXTURE_REPLACE 2\nbudget_mb 1024\ntex DXT1 64 64 1111222233334444 2 c none "
                                         << dds1.size() << " mod_a " << p1.string() << "\ntex DXT1 64 64 5555666677778888 2 c none "
                                         << dds2.size() << " mod_b " << p2.string() << "\nend 2\n";
    setenv("R3HD_TEXTURE_REPLACE", two.c_str(), 1);
    r3hd_mock_vma::GlobalState().override_image_size = 40ull << 20;
    VulkanManager mgr;
    CHECK(mgr.Init(&mock_dev, mock_alloc, CaptureLog), "init_with_two_pictures");
    const Key old_key{h1, 64, 64, GuestFormat::kDXT1}, new_key{h2, 64, 64, GuestFormat::kDXT1};
    uint64_t used = 7;
    for (const Key& k : {new_key, old_key}) {  // loaded in the other order than they were used
      bool pending = false, listed = false;
      mgr.OnBaseLoaded(k, 1, used, &pending, "two", &listed);
      CHECK(WaitForPrepared(mgr), "one_of_two_prepared");
      mgr.Pump(1, 1, [](VkImage, VkBuffer, const VkBufferImageCopy*, uint32_t) {});
      if (auto r = mgr.FindResident(k)) r->last_used_submission = used;
      used -= 4;
    }
    card = 80ull << 20;  // 70 MB of room for 80 MB of pictures
    std::this_thread::sleep_for(std::chrono::milliseconds(1100));
    mgr.Collect(10);
    CHECK(!mgr.FindResident(old_key) && mgr.FindResident(new_key), "only_the_older_picture_goes");
    // The other one is on the screen when the room shrinks again: it stays, and unused ones are asked for every second.
    auto held = mgr.FindResident(new_key);
    card = 32ull << 20;
    for (int again = 0; again < 2; ++again) {
      std::this_thread::sleep_for(std::chrono::milliseconds(1100));
      mgr.Collect(11);
      CHECK(mgr.TakeDetachRequest(), "unused_pictures_are_asked_for_every_second_while_over_the_limit");
      mgr.Collect(11);
      CHECK(!mgr.TakeDetachRequest(), "but_not_more_often");
      CHECK(mgr.FindResident(new_key) != nullptr, "a_picture_on_the_screen_stays");
    }
    held.reset();
    std::this_thread::sleep_for(std::chrono::milliseconds(1100));
    mgr.Collect(12);
    CHECK(mgr.FindResident(new_key) == nullptr, "it_goes_once_unused");
    mgr.ReleaseAll();
    r3hd_mock_vma::GlobalState().override_image_size = 0;
    r3hd_mock_vma::GlobalState().flushes = 0;
  }
  r3hd_mock_vma::GlobalState().memory.memoryHeaps[1].size = 8ull << 30;
  setenv("R3HD_TEXTURE_REPLACE", manifest_path.c_str(), 1);

  {
    VulkanManager mgr;
    CHECK(mgr.Init(&mock_dev, mock_alloc, CaptureLog), "init_active");
    CHECK(mgr.enabled() && mgr.active(), "enabled_and_active");
    CHECK(mgr.Wants(GuestFormat::kDXT1, 64, 64), "wants_matching_shape");
    CHECK(!mgr.Wants(GuestFormat::kDXT5, 64, 64), "ignores_unlisted_shape");

    // 1. Pre-decode single-entry budget refusal (h3 > 64 MiB).
    Key k3{h3, 64, 64, GuestFormat::kDXT1};
    bool pending3 = true, listed3 = false;
    auto r3 = mgr.OnBaseLoaded(k3, 1, 10, &pending3, "k3", &listed3);
    CHECK(listed3 && !r3 && !pending3, "huge_entry_refused_pre_decode");
    CHECK(mgr.IsFailed(k3), "huge_entry_marked_failed");

    // 2. Normal upload + 16-byte aligned staging + deferred staging destruction.
    Key k1{h1, 64, 64, GuestFormat::kDXT1};
    bool pending1 = false, listed1 = false;
    auto r1 = mgr.OnBaseLoaded(k1, 2, 12, &pending1, "k1", &listed1);
    CHECK(listed1 && !r1 && pending1, "k1_queued");
    CHECK(WaitForPrepared(mgr), "k1_prepared");

    uint32_t recorded_regions = 0;
    std::vector<VkBufferImageCopy> copied;
    uint32_t pumped = mgr.Pump(10, 1, [&](VkImage, VkBuffer, const VkBufferImageCopy* regs, uint32_t cnt) {
      recorded_regions = cnt;
      copied.assign(regs, regs + cnt);
    });
    CHECK(pumped == 1, "k1_pumped");
    CHECK(recorded_regions == 3, "k1_3_mips");
    CHECK((copied[0].bufferOffset & 15ull) == 0 && (copied[1].bufferOffset & 15ull) == 0 &&
              (copied[2].bufferOffset & 15ull) == 0,
          "staging_16byte_aligned");
    CHECK(copied[0].imageExtent.width == 128 && copied[1].imageExtent.width == 64 && copied[2].imageExtent.width == 32,
          "mip_extents_exact");
    CHECK(r3hd_mock_vma::GlobalState().flushes == 1, "staging_flushed");
    CHECK(r3hd_mock_vma::GlobalState().live_buffers.size() == 1, "staging_alive_before_collect");

    // Submission 9 has NOT completed submission 10 -> staging must stay alive!
    mgr.Collect(9);
    CHECK(r3hd_mock_vma::GlobalState().live_buffers.size() == 1, "staging_deferred_until_sub_complete");
    // Submission 10 completes -> staging destroyed!
    mgr.Collect(10);
    CHECK(r3hd_mock_vma::GlobalState().live_buffers.empty(), "staging_freed_on_sub_complete");

    // 3. GetOrCreateView caching, swizzle fallback, and failure fallback.
    auto res1 = mgr.FindResident(k1);
    CHECK(res1 != nullptr, "k1_resident");
    VkImageView v_a = mgr.GetOrCreateView(*res1, 0x688u, 2, TestSwizzle);
    VkImageView v_a2 = mgr.GetOrCreateView(*res1, 0x688u, 2, TestSwizzle);
    CHECK(v_a != VK_NULL_HANDLE && v_a == v_a2, "view_cached");
    CHECK(r3hd_mock_vk::GlobalState().last_view_ci.viewType == VK_IMAGE_VIEW_TYPE_2D_ARRAY, "view_is_2d_array");
    CHECK(r3hd_mock_vk::GlobalState().last_view_ci.subresourceRange.levelCount == 3, "view_levels_clamped_to_3");

    // When imageViewFormatSwizzle == false, custom swizzle normalizes to 0x688u (reuses cached v_a).
    mock_dev.mutable_properties().imageViewFormatSwizzle = false;
    VkImageView v_noswiz = mgr.GetOrCreateView(*res1, 0x123u, 2, TestSwizzle);
    CHECK(v_noswiz == v_a, "no_swizzle_cap_reuses_rgba_view");
    mock_dev.mutable_properties().imageViewFormatSwizzle = true;

    // View creation failure returns VK_NULL_HANDLE cleanly (caller falls back to guest view).
    r3hd_mock_vk::GlobalState().fail_create_view = true;
    VkImageView v_fail = mgr.GetOrCreateView(*res1, 0x123u, 2, TestSwizzle);
    CHECK(v_fail == VK_NULL_HANDLE, "view_failure_returns_null");
    r3hd_mock_vk::GlobalState().fail_create_view = false;

    // 4. Runtime budget pressure -> detach request -> submission-safe eviction -> retry_epoch recovery.
    res1->last_used_submission = 20;
    // Also test Pump() runtime budget refusal with k2 when committed_bytes_ is near the 64 MiB cap:
    r3hd_mock_vma::GlobalState().override_image_size = (64ull << 20) - 4096;
    Key k2{h2, 64, 64, GuestFormat::kDXT1};
    bool pending2 = false, listed2 = false;
    auto r2 = mgr.OnBaseLoaded(k2, 2, 10, &pending2, "k2", &listed2);
    CHECK(listed2 && !r2 && pending2, "k2_queued");
    CHECK(WaitForPrepared(mgr), "k2_prepared");
    CHECK(mgr.Pump(21, 2, [&](VkImage, VkBuffer, const VkBufferImageCopy*, uint32_t) {}) == 1, "k2_pumped_large");
    r3hd_mock_vma::GlobalState().override_image_size = 0;
    mgr.Collect(21);
    mgr.NoteDetached(1);
    // While res1 is still held by caller (use_count == 2), Collect(25) must NOT evict it!
    mgr.Collect(25);
    CHECK(mgr.FindResident(k1) != nullptr, "attached_replacement_not_evicted");
    CHECK(!mgr.TakeDetachRequest(), "k2_unattached_evicted_before_detach_request");
    CHECK(mgr.FindResident(k2) == nullptr, "k2_evicted_when_unattached");

    // Now trigger pressure again with only res1 attached -> must request detach!
    mgr.NoteDetached(1);
    mgr.Collect(25);
    CHECK(mgr.FindResident(k1) != nullptr, "attached_replacement_still_protected");
    CHECK(mgr.TakeDetachRequest(), "budget_pressure_requests_detach_when_no_unattached_victims");

    // Now detach caller handle (use_count drops to 1), but GPU submission 19 < last_used_submission (20):
    res1.reset();
    mgr.NoteDetached(1);
    mgr.Collect(19);
    CHECK(mgr.FindResident(k1) != nullptr, "in_flight_replacement_not_evicted_before_sub_complete");

    // Now GPU submission 20 completes -> k1 safely evicted and retry_epoch increments!
    const uint32_t ep_before = mgr.retry_epoch();
    mgr.NoteDetached(1);
    mgr.Collect(20);
    CHECK(mgr.FindResident(k1) == nullptr, "completed_unattached_replacement_evicted");
    CHECK(mgr.retry_epoch() > ep_before, "retry_epoch_incremented_on_eviction");
    CHECK(r3hd_mock_vk::GlobalState().live_views.empty(), "evicted_views_destroyed");
    CHECK(r3hd_mock_vma::GlobalState().live_images.empty(), "evicted_image_destroyed");

    // Retry re-queues k1 cleanly after eviction.
    bool retry_pending = false;
    auto r1_retry = mgr.Retry(k1, &retry_pending);
    CHECK(!r1_retry && retry_pending, "retry_requeues_after_eviction");
    CHECK(WaitForPrepared(mgr), "retry_prepared");
    CHECK(mgr.Pump(30, 5, [&](VkImage, VkBuffer, const VkBufferImageCopy*, uint32_t) {}) == 1, "retry_pumped");

    // 5. ReleaseAll cleans up everything (zero leaks).
    mgr.ReleaseAll();
    CHECK(r3hd_mock_vk::GlobalState().live_views.empty(), "no_leaked_views");
    CHECK(r3hd_mock_vma::GlobalState().live_images.empty(), "no_leaked_images");
    CHECK(r3hd_mock_vma::GlobalState().live_buffers.empty(), "no_leaked_buffers");
  }

  fs::remove_all(tmp);
  std::printf("G6P206_VULKAN_TEXREPL_TEST %s pass=%d fail=%d\n", g_fail == 0 ? "PASS" : "FAIL", g_pass, g_fail);
  return g_fail == 0 ? 0 : 1;
}
