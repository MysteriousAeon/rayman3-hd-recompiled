// G6-P221 (D-450): the delivery tracker of tools/r3hd_live_textures.h against a synthetic file and memory.
#include "r3hd_live_textures.h"

#include <cstdio>

using namespace r3hd_live_tex;
static int checks = 0, fails = 0;
static void Check(bool ok, const char* what) {
  ++checks;
  if (!ok) ++fails, std::printf("FAIL %s\n", what);
}

int main() {
  const auto merged = Merge({{100, 50}, {20, 10}, {140, 20}, {30, 5}, {300, 0}});
  Check(merged.size() == 2 && merged[0].offset == 20 && merged[0].length == 15 && merged[1].offset == 100 &&
            merged[1].length == 60, "ranges are sorted, joined and never overlap");

  std::vector<uint8_t> file(4096), memory(8192, 0xEE);
  for (size_t i = 0; i < file.size(); ++i) file[i] = uint8_t(i * 7);
  bool on = false, readable = true;
  size_t touched = 0;
  void* const name = &file;
  const auto chain = [&](void*, uint64_t offset, uint8_t* out, uint32_t n) {
    if (!readable || offset + n > file.size()) return false;
    std::memcpy(out, file.data() + offset, n);
    for (uint32_t i = 0; on && i < n; ++i)
      if (offset + i >= 1000 && offset + i < 1100) out[i] ^= 0xFF;  // the "correction"
    return true;
  };
  const auto at = [&](uint32_t a, uint32_t n) { return a + n <= memory.size() ? memory.data() + a : nullptr; };
  const auto wrote = [&](uint32_t, uint32_t n) { touched += n; };
  Tracker t;
  const auto deliver = [&](uint64_t offset, uint32_t address, uint32_t n, uint32_t generation) {
    chain(name, offset, memory.data() + address, n);
    t.Delivered(name, merged, offset, address, memory.data() + address, n, generation);
  };
  const std::vector<Range> wide = {{900, 400}};
  // Two reads split a listed page in the middle, as a streaming loader may.
  chain(name, 0, memory.data() + 4096, 1050);
  t.Delivered(name, wide, 0, 4096, memory.data() + 4096, 1050, 1);
  chain(name, 1050, memory.data() + 4096 + 1050, 2000);
  t.Delivered(name, wide, 1050, 4096 + 1050, memory.data() + 4096 + 1050, 2000, 1);
  Check(t.size() == 2, "each read keeps its part of the listed range");
  Check(!t.Stale(1) && t.Stale(2), "a later generation makes the records stale");

  on = true;
  auto r = t.Refresh(2, chain, at, wrote);
  Check(r.rewritten == 2 && !r.dropped && touched == 400 && r.bytes == 400, "both parts are rewritten");
  std::vector<uint8_t> want(3050);
  chain(name, 0, want.data(), 3050);
  Check(!std::memcmp(want.data(), memory.data() + 4096, 3050), "memory equals a fresh load with the new setting");
  Check(!t.Stale(2) && t.Refresh(2, chain, at, wrote).rewritten == 0, "the same generation does nothing");
  Check(t.Refresh(3, chain, at, wrote).same == 2 && touched == 400, "an unrelated change rewrites nothing");
  on = false;
  t.Refresh(4, chain, at, wrote);
  Check(!std::memcmp(file.data(), memory.data() + 4096, 3050), "switching back restores the original bytes");

  // Partly corrected page: a read that began before the change ends after it.
  on = true;
  deliver(0, 0, 10, 4);
  t.Delivered(name, wide, 900, 0, memory.data(), 0, 4);
  t.Refresh(5, chain, at, wrote);
  on = false;
  chain(name, 1050, memory.data() + 4096 + 1050, 2000);
  t.Delivered(name, wide, 1050, 4096 + 1050, memory.data() + 4096 + 1050, 2000, 4);
  on = true;
  Check(t.Stale(5), "a read made with older settings is stale at once");
  t.Refresh(5, chain, at, wrote);
  Check(!std::memcmp(want.data(), memory.data() + 4096, 3050), "and is brought up to date: no half-corrected page");

  // Reused memory.
  memory[4096 + 1060] ^= 1;
  std::vector<uint8_t> before = memory;
  on = false;
  r = t.Refresh(6, chain, at, wrote);
  Check(r.dropped == 1 && r.rewritten == 1, "memory that changed since is left alone and forgotten");
  Check(!std::memcmp(before.data() + 4096 + 1050, memory.data() + 4096 + 1050, 250), "not one byte of it is written");
  const size_t size = t.size();
  t.Delivered(name, {}, 0, 4096, file.data(), 4000, 6);
  Check(t.size() < size && !t.size(), "a new read into the same memory replaces the old records");

  deliver(0, 0, 200, 6);
  readable = false;
  on = true;
  r = t.Refresh(7, chain, at, wrote);
  Check(r.failed == t.size() && !r.rewritten, "an unreadable file changes nothing");
  std::printf("R3HD_LIVE_TEXTURES_TEST %s checks=%d fails=%d\n", fails ? "FAIL" : "PASS", checks, fails);
  return fails ? 1 : 0;
}
