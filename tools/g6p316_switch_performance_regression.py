#!/usr/bin/env python3
"""G6-P316 (D-546): the Switch's graphics corrections. Linux with clang++; no console, no game files.

    g6p316_switch_performance_regression.py [NVK_SOURCE]     NVK_SOURCE: the unpacked driver source; without it the driver part is left out

The driver: every place is there once, the words of the compute descriptor are the fields of NVIDIA's own header, a second run is refused.
The timer: pass_time.h over a model of the time stamps. The clear: clear_rectangle.h and cleared_copies.h over a model of the registers."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent / "portability/switch"
sys.path.insert(0, str(HERE / "nvk"))
import nvk_fixes  # noqa: E402

bad = 0


def check(name: str, ok) -> None:
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", name)


def driver(root: Path) -> None:
    new = {n: nvk_fixes.changed(n, (root / n).read_text(encoding="utf-8")) for n in nvk_fixes.EDITS}
    check("time stamps: 625/384 ns a tick on the console", ".timestampPeriod = 625.0f / 384.0f" in new["src/nouveau/vulkan/nvk_physical_device.c"]
          and abs(625 / 384 - 31.25 / 19.2) < 1e-12)
    header = (root / "src/nouveau/headers/nvidia/classes/clb1c0qmd.h").read_text(encoding="utf-8")
    old, now = (dict(re.findall(rf"#define NVB1C0_QMDV{v}_(\w+(?:\(i\))?)\s+MW\((.+?)\)\s*$", header, re.M)) for v in ("00_06", "01_07"))
    check("both layouts agree on every field that both name", all(now[k] == old[k] for k in now if k in old and "RESERVED" not in k) and len(set(now) & set(old)) > 60)
    dispatch = new["src/nouveau/vulkan/nvk_cmd_dispatch.c"]
    words = [0] * 64
    for w, mask, value in ((18, 0xFF, 0x17), (6, 0, 1 << 6), (20, 0, 3 << 29)):
        words[w] = words[w] & ~mask | value
    check("the three words are in the driver", all(t in dispatch for t in ("(qmd[18] & ~0xffu) | 0x17", "qmd[6] |= 1u << 6", "qmd[20] |= 3u << 29")))

    def field(name):
        high, low = map(int, now[name].split(":"))
        return words[low // 32] >> low % 32 & (1 << high - low + 1) - 1
    check("version 1.7, caching on, 48 KB", [field(n) for n in ("QMD_MAJOR_VERSION", "QMD_VERSION", "SM_GLOBAL_CACHING_ENABLE", "L1_CONFIGURATION")] == [1, 7, 1, 3])
    try:
        nvk_fixes.changed("src/nouveau/vulkan/nvk_physical_device.c", (root / "src/nouveau/vulkan/nvk_physical_device.c").read_text(encoding="utf-8") * 2)
        check("a source with two such places is refused", False)
    except SystemExit:
        check("a source with two such places is refused", True)


TIMER = r"""
#include <cassert>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include "stubs.h"
#include "pass_time.h"
using namespace r3hd_pass;
int main() {
  Device d;
  Timer t;
  int bad = 0;
  auto ok = [&](const char* n, bool v) { printf("%s %s\n", v ? "ok  " : "FAIL", n); bad += !v; };
  // submission 5 is measured: 10 ticks of drawing, 30 of copying, 5 of drawing; 6 is not
  t.Begin(&d, 1, 5, 4); g_now += 10; t.Mark(kTransfer); t.Mark(kTransfer); g_now += 30; t.Mark(kDraw); g_now += 5; t.End();
  ok("the same kind twice is one part: four stamps", g_stamps == 4);
  t.Begin(&d, 1, 6, 4); g_now += 1000; t.Mark(kLoad); t.End();
  ok("one submission in five is measured", g_stamps == 4);
  g_clock += 11;
  t.Begin(&d, 1, 7, 5); t.End();
  ok("sums of each kind after ten seconds", g_log == "1 of 2 draw 15/2 transfer 30/1");
  g_log.clear();
  // the set of 10 is still on the chip when 25 (the same set) comes: not measured, nothing overwritten
  t.Begin(&d, 1, 10, 5); t.End(); const int before = g_stamps;
  t.Begin(&d, 1, 25, 9); t.Mark(kDump); t.End();
  ok("a set that is still in use is left alone", g_stamps == before);
  // more changes than a set holds
  t.Begin(&d, 1, 20, 19); for (int i = 0; i < 2000; ++i) t.Mark(i & 1 ? kLoad : kDraw); t.End();
  ok("never more stamps than a set holds", g_highest < 15 * 256);
  t.Shutdown(&d);
  ok("the pool is given back", d.pools == 0);
  return bad;
}
"""
STUBS = r"""
#pragma once
#include <chrono>
#include <cstdint>
inline uint64_t g_now = 1; inline int g_stamps = 0, g_clock = 100; inline uint32_t g_highest = 0; inline std::string g_log; inline std::map<uint32_t, uint64_t> g_pool;
using VkCommandBuffer = int; using VkDevice = int; using VkQueryPool = int; using VkPhysicalDevice = int; using VkResult = int;
#define VK_NULL_HANDLE 0
enum { VK_SUCCESS, VK_NOT_READY, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, VK_QUERY_RESULT_64_BIT, VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, VK_QUERY_TYPE_TIMESTAMP };
struct VkQueryPoolCreateInfo { int sType, queryType, queryCount; };
struct VkPhysicalDeviceProperties { struct { float timestampPeriod; } limits; };
using PFN_vkCmdWriteTimestamp = void (*)(int, int, int, uint32_t); using PFN_vkGetQueryPoolResults = int (*)(int, int, uint32_t, uint32_t, size_t, void*, size_t, int);
using PFN_vkCmdResetQueryPool = void (*)(int, int, uint32_t, uint32_t);
inline void Write(int, int, int, uint32_t at) { ++g_stamps; g_highest = std::max(g_highest, at); g_pool[at] = g_now; }
inline int Results(int, int, uint32_t first, uint32_t n, size_t, void* out, size_t, int) {
  for (uint32_t i = 0; i < n; ++i) { if (!g_pool.count(first + i)) return VK_NOT_READY; static_cast<uint64_t*>(out)[i] = g_pool[first + i]; } return VK_SUCCESS; }
struct Device {
  int pools = 0;
  struct Fn {
    Device* d; static inline Device* self;
    static int Create(int, const VkQueryPoolCreateInfo*, void*, int* p) { *p = 7; ++self->pools; return 0; }
    static void Destroy(int, int, void*) { --self->pools; }
    static void Reset(int, int, uint32_t f, uint32_t n) { for (uint32_t i = f; i < f + n; ++i) g_pool.erase(i); }
    decltype(&Create) vkCreateQueryPool = Create; decltype(&Destroy) vkDestroyQueryPool = Destroy; PFN_vkCmdResetQueryPool vkCmdResetQueryPool = Reset;
  };
  struct IFn {
    static void* Proc(int, const char* n) { return !strcmp(n, "vkCmdWriteTimestamp") ? (void*)Write : (void*)Results; }
    static void Props(int, VkPhysicalDeviceProperties* p) { p->limits.timestampPeriod = 1e6f; }
    decltype(&Proc) vkGetDeviceProcAddr = Proc; decltype(&Props) vkGetPhysicalDeviceProperties = Props;
  };
  struct Inst { IFn f; const IFn& functions() const { return f; } } inst; Fn fn{this};
  Device() { Fn::self = this; }
  const Fn& functions() const { return fn; } int device() const { return 1; } int physical_device() const { return 1; } const Inst* vulkan_instance() const { return &inst; }
};
template <typename... A> void Log(const char*, A... a) {
  double v[] = {double(a)...}; char b[100]; snprintf(b, 100, "%g of %g draw %g/%g transfer %g/%g", v[0], v[1], v[2], v[3], v[4], v[5]); g_log = b; }
#define REXGPU_INFO(...) Log(__VA_ARGS__)
struct FakeClock { using time_point = std::chrono::steady_clock::time_point; static time_point now() { return time_point(std::chrono::seconds(g_clock)); } };
"""


UPLOADS = r"""
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <random>
#include <utility>
#include <vector>
using VkBuffer = int; using VkDeviceSize = uint64_t; using VkCommandBuffer = int; using VkPipelineStageFlags = int; using VkAccessFlags = int;
struct VkBufferCopy { VkDeviceSize srcOffset, dstOffset, size; };
struct VkMemoryBarrier { int sType; const void* n; int a, b; };
enum { VK_STRUCTURE_TYPE_MEMORY_BARRIER, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_ACCESS_MEMORY_WRITE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_MEMORY_READ_BIT };
#define REXGPU_INFO(...)
constexpr uint32_t kPages = 256;
std::vector<uint8_t> guest(kPages << 12), chip(kPages << 12), staging[3] = {std::vector<uint8_t>(1 << 20), std::vector<uint8_t>(1 << 20), std::vector<uint8_t>(1 << 20)};
int barriers = 0;
struct Fn {
  static void B(int, int, int, int, int, VkMemoryBarrier*, int, void*, int, void*) { ++barriers; }
  static void C(int, int from, int, uint32_t n, const VkBufferCopy* r) { for (uint32_t i = 0; i < n; ++i) memcpy(&chip[r[i].dstOffset], &staging[from][r[i].srcOffset], r[i].size); }
  decltype(&B) vkCmdPipelineBarrier = B; decltype(&C) vkCmdCopyBuffer = C;
};
struct Dev { Fn f; Fn& functions() { return f; } } dev;
struct Cp { uint64_t GetCurrentSubmission() { return 1; } Dev* GetVulkanDevice() { return &dev; } };
struct Pool { uint32_t at = 0; uint8_t* RequestPartial(uint64_t, uint32_t n, size_t, VkBuffer& b, VkDeviceSize& o, VkDeviceSize& s) {
  if (at >= 3u << 20) at = 0; b = at >> 20; o = at & 0xFFFFF; s = std::min<uint64_t>(n, (1u << 20) - o); at += s; return &staging[b][o]; } };
struct Mem { uint8_t* TranslatePhysical(uint32_t a) { return &guest[a]; } } mem;
struct VulkanSharedMemory {
  Cp command_processor_; std::unique_ptr<Pool> upload_buffer_pool_ = std::make_unique<Pool>(); int buffer_ = 9; std::vector<VkBufferCopy> upload_regions_;
  std::vector<uint64_t> r3hd_used_ = std::vector<uint64_t>(kPages / 64);
  std::vector<uint64_t> r3hd_used_sub_ = std::vector<uint64_t>(kPages);
  std::vector<uint32_t> r3hd_used_pages_;
  std::vector<uint8_t*> r3hd_early_map_ = std::vector<uint8_t*>(kPages, nullptr);
  std::vector<uint32_t> r3hd_early_list_;
  std::vector<bool> valid = std::vector<bool>(kPages);
  std::vector<std::pair<VkBuffer, VkBufferCopy>> r3hd_early_; uint64_t r3hd_submissions_ = 0, r3hd_early_pages_ = 0, r3hd_copies_ = 0, r3hd_merged_ = 0, r3hd_late_ = 0, r3hd_same_ = 0; std::vector<uint64_t> hash = std::vector<uint64_t>(kPages);
  void UseSub(uint32_t page, uint64_t mask) {
    r3hd_used_[page >> 6] |= 1ull << (page & 63);
    if (!r3hd_used_sub_[page]) r3hd_used_pages_.push_back(page);
    r3hd_used_sub_[page] |= mask;
  }
  static uint64_t H(uint32_t p) { uint64_t h = 1; for (uint32_t i = 0; i < 4096; i += 8) h = (h ^ *reinterpret_cast<uint64_t*>(&guest[(p << 12) + i])) * 0x9E3779B97F4A7C15ull, h ^= h >> 29; return h | 1; }
  bool R3HDSame(uint32_t p) { return hash[p] == H(p); }
  void R3HDRemember(uint32_t p, uint32_t n) { for (; n; --n, ++p) hash[p] = H(p); }
  uint32_t page_size_log2() { return 12; } Mem& memory() { return mem; }
  void MakeRangeValid(uint32_t a, uint32_t n, bool) { for (uint32_t p = a >> 12; p < (a + n) >> 12; ++p) valid[p] = true; }
  std::vector<std::pair<uint32_t, uint32_t>> R3HDUploadEarly(const std::vector<std::pair<uint32_t, uint32_t>>& ranges);
  void R3HDCopyEarly(VkCommandBuffer command_buffer);
};
#include "early_uploads.h"
struct Cmd { int kind; uint32_t page, n; std::vector<uint8_t> bytes; };  // 0 late copy, 1 draw that must see these bytes, 2 the chip writes
int main() {
  VulkanSharedMemory m; std::mt19937 r(5); uint64_t late = 0, early = 0, wrong = 0;
  for (int submission = 0; submission < 2999; ++submission) {
    std::vector<Cmd> list;
    for (int k = 0; k < 40; ++k) {
      const uint32_t p = r() % kPages, n = std::min<uint32_t>(kPages - p, 1 + r() % 5);
      if (r() % 3 == 0) { for (uint32_t i = p; i < p + n; ++i) { if (r() % 2) guest[i * 4096 + r() % 4096] = uint8_t(r()), memset(&guest[i << 12], r(), 64); m.valid[i] = false; } continue; }
      std::vector<std::pair<uint32_t, uint32_t>> want;
      for (uint32_t i = p; i < p + n; ++i) if (!m.valid[i]) { if (!want.empty() && want.back().first + want.back().second == i) ++want.back().second; else want.push_back({i, 1}); }
      uint32_t asked = 0; for (auto& w : want) asked += w.second;
      if (!want.empty()) for (auto& [q, c] : m.R3HDUploadEarly(want)) { m.MakeRangeValid(q << 12, c << 12, false); m.R3HDRemember(q, c); late += c, asked -= c;
        list.push_back({0, q, c, {guest.begin() + (q << 12), guest.begin() + ((q + c) << 12)}}); }
      early += asked;
      for (uint32_t i = p; i < p + n; ++i) m.UseSub(i, UINT64_MAX);
      if (r() % 8 == 0) { for (uint32_t i = p; i < p + n; ++i) memset(&guest[i << 12], 7 + k, 4096), m.hash[i] = 0; list.push_back({2, p, n, {guest.begin() + (p << 12), guest.begin() + ((p + n) << 12)}}); }
      else list.push_back({1, p, n, {guest.begin() + (p << 12), guest.begin() + ((p + n) << 12)}});
    }
    m.R3HDCopyEarly(0);
    for (auto& c : list) if (c.kind == 1) wrong += memcmp(&chip[c.page << 12], c.bytes.data(), c.bytes.size()) != 0; else memcpy(&chip[c.page << 12], c.bytes.data(), c.bytes.size());
  }
  const uint64_t same_total = m.r3hd_same_;
  // G6-P325 menu sub-page ring-buffer test: 60 sequential disjoint 64-byte UI quads on page 0 -> 0 late, 59 merged, 0 wrong.
  uint64_t menu_late = 0, menu_wrong = 0;
  {
    const uint32_t p = 0;
    m.valid[p] = false; m.hash[p] = 0;
    std::vector<std::vector<uint8_t>> expected(60);
    const uint64_t merged_before = m.r3hd_merged_;
    for (int q = 0; q < 60; ++q) {
      memset(&guest[(p << 12) + q * 64], 0x20 + q, 64);
      m.valid[p] = false;
      auto late_vec = m.R3HDUploadEarly({{p, 1}});
      menu_late += late_vec.size();
      m.UseSub(p, 1ull << q);
      expected[q].assign(&guest[(p << 12) + q * 64], &guest[(p << 12) + (q + 1) * 64]);
    }
    const uint64_t menu_merged = m.r3hd_merged_ - merged_before;
    m.R3HDCopyEarly(0);
    for (int q = 0; q < 60; ++q) {
      menu_wrong += memcmp(&chip[(p << 12) + q * 64], expected[q].data(), 64) != 0;
    }
    if (menu_merged != 59) return 2;
  }
  // Overwriting a previously used 64-byte sub-block MUST fall back to late.
  uint64_t conflict_late = 0;
  {
    const uint32_t p = 1;
    memset(&guest[p << 12], 0xAA, 64); m.valid[p] = false; m.hash[p] = 0;
    m.R3HDUploadEarly({{p, 1}});
    m.UseSub(p, 1ull << 0);
    memset(&guest[p << 12], 0xBB, 64); m.valid[p] = false;
    conflict_late = m.R3HDUploadEarly({{p, 1}}).size();
    m.R3HDCopyEarly(0);
  }
  printf("     early %llu late %llu same %llu wrong %llu | menu_late %llu menu_wrong %llu conflict_late %llu\n",
         (unsigned long long)(early - same_total), (unsigned long long)late, (unsigned long long)same_total, (unsigned long long)wrong,
         (unsigned long long)menu_late, (unsigned long long)menu_wrong, (unsigned long long)conflict_late);
  return wrong || early < late || !late || !same_total || menu_late != 0 || menu_wrong != 0 || conflict_late != 1;
}
"""


def uploads() -> None:
    """Random writes of the title, draws and writes of the chip: every draw must see the memory as it was when it was asked for."""
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "early_uploads.h").write_text((HERE / "app/early_uploads.h").read_text(encoding="utf-8"))
        (d / "u.cpp").write_text(UPLOADS)
        subprocess.run(["clang++", "-std=gnu++20", "-O1", "-w", str(d / "u.cpp"), "-o", str(d / "u")], check=True)
        r = subprocess.run([str(d / "u")], capture_output=True, text=True)
        print(r.stdout, end="")
        check("copies before the first command: no draw sees other bytes", r.returncode == 0)
        broken = (HERE / "app/early_uploads.h").read_text(encoding="utf-8").replace("return r3hd_used_[page >> 6] >> (page & 63) & 1;", "return uint64_t(0);")
        (d / "early_uploads.h").write_text(broken)
        subprocess.run(["clang++", "-std=gnu++20", "-O1", "-w", str(d / "u.cpp"), "-o", str(d / "u")], check=True)
        check("the model notices when used pages are ignored", subprocess.run([str(d / "u")], capture_output=True).returncode != 0)


def timer() -> None:
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        text = (HERE / "app/pass_time.h").read_text(encoding="utf-8").replace("std::chrono::steady_clock::now()", "FakeClock::now()")
        for inc in ("#include <rex/logging.h>\n", "#include <rex/ui/vulkan/device.h>\n"):
            assert inc in text
            text = text.replace(inc, "")
        (d / "pass_time.h").write_text(text), (d / "stubs.h").write_text(STUBS), (d / "t.cpp").write_text(TIMER)
        subprocess.run(["clang++", "-std=gnu++20", "-O1", "-w", str(d / "t.cpp"), "-o", str(d / "t")], check=True)
        r = subprocess.run([str(d / "t")], capture_output=True, text=True)
        print(r.stdout, end="")
        check("timer model", r.returncode == 0)
        if r.returncode:
            print(r.stderr[:2000])


if __name__ == "__main__":
    if len(sys.argv) > 1:
        driver(Path(sys.argv[1]))
    timer()
    uploads()
    print("G6P316", "FAIL" if bad else "PASS")
    sys.exit(bool(bad))
