// G6-P221 (D-450): bundle artwork that changes while the game runs (button prompts and the HD+ page corrections).
//
// These options are byte overlays on file reads: the title reads a texture page once, straight into the memory the GPU
// samples, and never again until the bundle is loaded the next time (fix.btf: never). So a new choice would wait for a
// read that may not come. This header remembers where each *listed* byte range went and, after a live change, gives the
// same file range through the same overlay chain again (stock file, corrections, mods, prompts: a mod keeps its
// precedence because nothing here decides who wins).
//
// A range is rewritten only while its memory still holds exactly what the last delivery put there (a 64-bit hash); memory
// the title has freed or reused is left alone and its record is dropped. Installed files are never written.
//
// Pure: the host supplies the list of ranges, the file read and the memory access. tools/r3hd_live_textures_test.cpp.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <mutex>
#include <utility>
#include <vector>

namespace r3hd_live_tex {

struct Range {
  uint64_t offset, length;
};

// Sorted and without overlaps, so one byte belongs to one record only.
inline std::vector<Range> Merge(std::vector<Range> in) {
  std::sort(in.begin(), in.end(), [](const Range& a, const Range& b) { return a.offset < b.offset; });
  std::vector<Range> out;
  for (const Range& r : in) {
    if (!r.length) continue;
    if (!out.empty() && r.offset <= out.back().offset + out.back().length)
      out.back().length = std::max(out.back().offset + out.back().length, r.offset + r.length) - out.back().offset;
    else
      out.push_back(r);
  }
  return out;
}

inline uint64_t Hash(const uint8_t* p, size_t n) {
  uint64_t h = 0x9E3779B97F4A7C15ull ^ n;
  for (; n >= 8; p += 8, n -= 8) {
    uint64_t w;
    std::memcpy(&w, p, 8);
    h = (h ^ w) * 0xFF51AFD7ED558CCDull;
    h ^= h >> 32;
  }
  uint64_t w = 0;
  std::memcpy(&w, p, n);
  h = (h ^ w) * 0xFF51AFD7ED558CCDull;
  return h ^ (h >> 32);
}

struct Record {
  void* file;           // the host's file entry; only passed back to `read`
  uint64_t offset;      // in the file
  uint32_t address;     // guest address of the first byte
  uint32_t length;
  uint64_t hash;        // of the bytes delivered last
  uint32_t generation;  // of the settings they were made with
};

struct Result {
  size_t same = 0, rewritten = 0, dropped = 0, failed = 0;
  uint64_t bytes = 0;
};

class Tracker {
 public:
  // A successful read of `length` bytes at `offset` to guest `address`; `bytes` is what the title received and
  // `generation` the settings' generation before the read began. `ranges` must be merged.
  void Delivered(void* file, const std::vector<Range>& ranges, uint64_t offset, uint32_t address,
                 const uint8_t* bytes, uint32_t length, uint32_t generation) {
    std::lock_guard lock(mutex_);
    // Whatever was there before is gone.
    std::erase_if(records_, [&](const Record& r) {
      return r.address < uint64_t(address) + length && address < uint64_t(r.address) + r.length;
    });
    for (const Range& r : ranges) {
      const uint64_t lo = std::max(offset, r.offset), hi = std::min(offset + length, r.offset + r.length);
      if (hi <= lo) continue;
      const uint32_t at = uint32_t(lo - offset), n = uint32_t(hi - lo);
      records_.push_back({file, lo, address + at, n, Hash(bytes + at, n), generation});
      if (oldest_ > generation) oldest_ = generation;
    }
  }
  // Cheap enough for every frame: whether a record was made with older settings than `generation`.
  bool Stale(uint32_t generation) {
    std::lock_guard lock(mutex_);
    return !records_.empty() && oldest_ < generation;
  }
  size_t size() {
    std::lock_guard lock(mutex_);
    return records_.size();
  }
  // read(file, offset, buffer, length): the file range through the overlay chain. memory(address, length): the current
  // bytes or nullptr. written(address, length): after a rewrite.
  Result Refresh(uint32_t generation,
                 const std::function<bool(void*, uint64_t, uint8_t*, uint32_t)>& read,
                 const std::function<uint8_t*(uint32_t, uint32_t)>& memory,
                 const std::function<void(uint32_t, uint32_t)>& written) {
    std::lock_guard lock(mutex_);
    Result out;
    std::vector<uint8_t> fresh;
    std::erase_if(records_, [&](Record& r) {
      if (r.generation >= generation) return false;
      fresh.resize(r.length);
      if (!read(r.file, r.offset, fresh.data(), r.length)) {  // kept as delivered; the next change tries again
        r.generation = generation;
        ++out.failed;
        return false;
      }
      const uint64_t hash = Hash(fresh.data(), r.length);
      r.generation = generation;
      if (hash == r.hash) {
        ++out.same;
        return false;
      }
      uint8_t* now = memory(r.address, r.length);
      if (!now || Hash(now, r.length) != r.hash) {
        ++out.dropped;
        return true;
      }
      std::memcpy(now, fresh.data(), r.length);
      written(r.address, r.length);
      r.hash = hash;
      ++out.rewritten;
      out.bytes += r.length;
      return false;
    });
    oldest_ = UINT32_MAX;
    for (const Record& r : records_) oldest_ = std::min(oldest_, r.generation);
    return out;
  }

 private:
  std::mutex mutex_;
  std::vector<Record> records_;
  uint32_t oldest_ = UINT32_MAX;
};

// Once per guest frame, before the title's next one: brings what an option changed up to date. Defined in the runtime
// (src/system/xfile.cpp), where the reads are.
void OnSwap();

}  // namespace r3hd_live_tex
