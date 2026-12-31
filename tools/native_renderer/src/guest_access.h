// Access to guest memory through the runtime.
#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>

#include <rex/hook.h>
#include <rex/logging.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>
#include <rex/types.h>
#define XXH_INLINE_ALL
#include <xxhash.h>

namespace r3host {

// The page table takes a lock for every question, so the answer for a 4 KB page is kept until the end of the frame
// (NextFrame at Present). Memory that is freed between frames (level change) is always checked again.
inline std::atomic<uint32_t> g_pageEpoch{1};
inline std::atomic<uint32_t> g_pageSeen[1u << 20];
inline void NextFrame() { g_pageEpoch.fetch_add(1, std::memory_order_relaxed); }

inline rex::memory::Memory* Memory() {
  auto* ks = rex::system::kernel_state();
  return ks ? ks->memory() : nullptr;
}
inline bool Ready() { return Memory() != nullptr; }

// Host address, or nullptr if the page cannot be read.
inline const unsigned char* Translate(uint32_t addr) {
  static rex::memory::Memory* const m = Memory();
  if (!m) return nullptr;
  auto& seen = g_pageSeen[addr >> 12];
  const uint32_t now = g_pageEpoch.load(std::memory_order_relaxed);
  if (seen.load(std::memory_order_relaxed) != now) {
    rex::memory::BaseHeap* heap = m->LookupHeap(addr);
#if defined(__PS4__)  // the port's heap keeps the protection by page, not in the table that IsPageReadable reads
    uint32_t protect = 0;
    if (!heap || !heap->QueryProtect(addr, &protect) || !(protect & rex::memory::kMemoryProtectRead)) return nullptr;
#else
    if (!heap || !heap->IsPageReadable(addr)) return nullptr;
#endif
    seen.store(now, std::memory_order_relaxed);
  }
  return m->TranslateVirtual<const unsigned char*>(addr);
}

inline uint64_t Hash(const void* p, size_t n) { return XXH3_64bits(p, n); }

}  // namespace r3host
