// See texture_replacement.h.
#include "texture_replacement.h"

#define XXH_INLINE_ALL
#include "../../g6p202_texture_replace.h"

#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <thread>

#include "gpu_backend.h"
#include "platform.h"

namespace r3plume {
namespace {

using namespace plume;
using r3hd_texrepl::Entry;
using r3hd_texrepl::GuestFormat;
using r3hd_texrepl::HostFormat;
using r3hd_texrepl::Image;
using r3hd_texrepl::Manifest;

struct Pack {
  Manifest list;  // no entries: nothing to replace
  std::string error;
};

const Pack& ThePack() {
  static const Pack pack = [] {
    Pack p;
    const std::filesystem::path path = platform::PathFromEnvironment("R3HD_TEXTURE_REPLACE");
    if (path.empty()) return p;
    std::ifstream in(path, std::ios::binary);
    std::string text;
    if (in) text.assign(std::istreambuf_iterator<char>(in), {});
    if (!in) p.error = "cannot be read";
    else if (!r3hd_texrepl::ParseManifest(text, p.list, p.error)) p.list = {};
    return p;
  }();
  return pack;
}

constexpr uint32_t Align(uint32_t v, uint32_t to) { return (v + to - 1) / to * to; }

// A picture without a mip chain of its own (PNG) gets the same one as the title's textures (BuildMips): leaves, grass and
// grates do not become thinner with distance. DDS files are used as they are.
bool Prepare(const Entry& entry, Image& image, std::string& error) {
  Entry plain = entry;
  plain.compress = false;
  if (!r3hd_texrepl::PrepareEntry(plain, image, error)) return false;
  const bool dds = entry.path.size() >= 4 && (entry.path.compare(entry.path.size() - 4, 4, ".dds") == 0 ||
                                              entry.path.compare(entry.path.size() - 4, 4, ".DDS") == 0);
  if (dds || image.format != HostFormat::kRGBA8) return true;
  const uint32_t w = image.width, h = image.height;
  std::vector<std::vector<uint8_t>> levels, mips;
  levels.emplace_back(image.data.begin(), image.data.begin() + ptrdiff_t(size_t(w) * h * 4));
  image.data = {};
  BuildMips(w, h, levels[0], mips);
  for (auto& m : mips) levels.push_back(std::move(m));
  const bool dxt1 = entry.key.format == GuestFormat::kDXT1;
  const bool compress = entry.compress && !(w & 3) && !(h & 3);
  r3hd_texrepl::BuildFromRGBA(levels, w, h, !compress ? HostFormat::kRGBA8 : dxt1 ? HostFormat::kBC1 : HostFormat::kBC3,
                              dxt1, image);
  return true;
}

RenderFormat FormatOf(HostFormat f) {
  switch (f) {
    case HostFormat::kBC1: return RenderFormat::BC1_UNORM;
    case HostFormat::kBC2: return RenderFormat::BC2_UNORM;
    case HostFormat::kBC3: return RenderFormat::BC3_UNORM;
    default: return RenderFormat::R8G8B8A8_UNORM;
  }
}

double Ms(std::chrono::steady_clock::duration d) { return std::chrono::duration<double, std::milli>(d).count(); }

}  // namespace

uint32_t FindPicture(const XenosTextureInfo& t, const std::function<const uint8_t*(uint32_t, size_t)>& bytes) {
  const Manifest& list = ThePack().list;
  if (list.entries.empty() || t.format < 18 || t.format > 20) return 0;  // 18-20 = DXT1, DXT3, DXT5
  r3hd_texrepl::Key key;
  key.format = t.format == 18 ? GuestFormat::kDXT1 : t.format == 19 ? GuestFormat::kDXT3 : GuestFormat::kDXT5;
  key.width = t.width;
  key.height = t.height;
  if (!list.shapes.count(r3hd_texrepl::ShapeOf(key.format, key.width, key.height))) return 0;
  // The hash covers level 0 up to the last block of the last row, with rows of 32 blocks and 256 bytes (read_part() in
  // r3hd_mods.py).
  const uint32_t blockBytes = t.format == 18 ? 8 : 16;
  const uint32_t pitch = Align(Align((t.width + 3) / 4, 32) * blockBytes, 256);
  if (t.pitch && t.pitch / 4 * blockBytes != pitch) return 0;
  const size_t size = size_t(pitch) * ((t.height + 3) / 4 - 1) + (t.width + 3) / 4 * blockBytes;
  const uint8_t* p = bytes(t.base, size);
  if (!p) return 0;
  key.hash = r3hd_texrepl::HashGuestBase(p, size);
  const auto it = list.index.find(key);
  return it == list.index.end() ? 0 : it->second + 1;
}

void PictureStore::Log(const char* format, ...) const {
  if (!log_) return;
  va_list args;
  va_start(args, format);
  std::vfprintf(log_, format, args);
  va_end(args);
  std::fflush(log_);
}

void PictureStore::Start(RenderDevice* device, const GpuBackend* gpu, FILE* log) {
  device_ = device;
  gpu_ = gpu;
  log_ = log;
  const Pack& pack = ThePack();
  if (!pack.error.empty()) Log("texture mods: list refused (%s)\n", pack.error.c_str());
  if (pack.list.entries.empty()) return;
  pictures_.resize(pack.list.entries.size());
  const unsigned threads = std::clamp(std::thread::hardware_concurrency() / 4, 1u, 4u);
  Log("texture mods: %zu pictures, at most %.0f MB, %u threads\n", pictures_.size(),
      double(pack.list.budget_bytes) / 1048576.0, threads);
  static auto* loaderThreads = new std::vector<std::thread>();  // avoid std::thread::detach() (throws on Switch/libnx)
  for (unsigned i = 0; i < threads; ++i) loaderThreads->emplace_back([this] { Work(); });  // until the end of the process
}

void PictureStore::Work() {
  platform::SetThreadPriority(platform::Priority::kBelowNormal);
  std::unique_lock<std::mutex> l(mu_);
  for (;;) {
    // Not more finished pictures than the renderer takes in a few frames: each one has a buffer of its size.
    wake_.wait(l, [this] { return !wanted_.empty() && loaded_.size() < 8; });
    const uint32_t picture = wanted_.front();
    wanted_.pop_front();
    l.unlock();
    Loaded done = Load(picture);
    l.lock();
    loaded_.push_back(std::move(done));
  }
}

PictureStore::Loaded PictureStore::Load(uint32_t picture) const {
  const auto start = Clock::now();
  Loaded r;
  r.picture = picture;
  Image image;
  if (!Prepare(ThePack().list.entries[picture], image, r.error)) return r;
  r.bytes = image.data.size();
  r.format = FormatOf(image.format);
  const uint32_t block = r3hd_texrepl::BlockSide(image.format), blockBytes = r3hd_texrepl::BlockBytes(image.format);
  uint64_t total = 0;
  for (const auto& level : image.levels) {
    total = (total + 511) & ~uint64_t(511);  // Direct3D 12: offsets of 512, rows of 256 bytes
    const uint32_t row = Align(level.row_bytes, 256);
    r.levels.push_back({level.width, level.height, row / blockBytes * block, total});
    total += uint64_t(row) * level.rows;
  }
  r.texture = device_->createTexture(
      RenderTextureDesc::Texture2D(image.width, image.height, uint32_t(image.levels.size()), r.format));
  r.upload = device_->createBuffer(RenderBufferDesc::UploadBuffer(total));
  auto* dst = r.texture && gpu_->Valid(r.texture.get()) && r.upload ? static_cast<uint8_t*>(r.upload->map()) : nullptr;
  if (!dst) {
    r.error = "no memory on the graphics card";
    r.texture.reset();
    r.upload.reset();
    return r;
  }
  for (size_t i = 0; i < image.levels.size(); ++i) {
    const auto& level = image.levels[i];
    const uint32_t row = Align(level.row_bytes, 256);
    for (uint32_t y = 0; y < level.rows; ++y)
      std::memcpy(dst + r.levels[i].offset + size_t(y) * row, image.data.data() + level.offset + size_t(y) * level.row_bytes,
                  level.row_bytes);
  }
  r.upload->unmap();
  r.ms = Ms(Clock::now() - start);
  return r;
}

void PictureStore::Update(RenderCommandList* list, std::vector<std::unique_ptr<RenderBuffer>>& keep,
                          const std::function<void(uint32_t)>& forget) {
  if (pictures_.empty()) return;
  now_ = Clock::now();
  constexpr uint64_t kFrameBytes = 32u << 20;  // per frame, about 2 ms of copying at worst
  for (uint64_t copied = 0; copied < kFrameBytes;) {
    Loaded r;
    {
      std::lock_guard<std::mutex> l(mu_);
      if (loaded_.empty()) break;
      r = std::move(loaded_.front());
      loaded_.pop_front();
    }
    wake_.notify_one();
    Picture& p = pictures_[r.picture];
    const Entry& entry = ThePack().list.entries[r.picture];
    used_ += r.bytes - p.bytes;  // instead of the estimate
    p.bytes = r.bytes;
    if (!r.texture) {
      used_ -= p.bytes;
      p.bytes = 0;
      p.state = State::kFailed;
      Log("texture mods: %s not used (%s)\n", entry.path.c_str(), r.error.c_str());
      continue;
    }
    list->barriers(RenderBarrierStage::COPY, RenderTextureBarrier(r.texture.get(), RenderTextureLayout::COPY_DEST));
    for (uint32_t m = 0; m < r.levels.size(); ++m) {
      const Level& level = r.levels[m];
      list->copyTextureRegion(RenderTextureCopyLocation::Subresource(r.texture.get(), m),
                              RenderTextureCopyLocation::PlacedFootprint(r.upload.get(), r.format, level.width, level.height,
                                                                         1, level.rowWidth, level.offset));
    }
    list->barriers(RenderBarrierStage::GRAPHICS, RenderTextureBarrier(r.texture.get(), RenderTextureLayout::SHADER_READ));
    keep.push_back(std::move(r.upload));
    copied += r.bytes;
    p.texture = std::move(r.texture);
    p.format = r.format;
    p.state = State::kReady;
    p.lastUse = now_;
    ++count_;
    Log("texture mods: %ux%u for %ux%u ready, %.1f MB, %.0f ms, together %.0f MB, %s\n", entry.ReplacementWidth(),
        entry.ReplacementHeight(), entry.key.width, entry.key.height, double(p.bytes) / 1048576.0, r.ms, UsedMb(),
        entry.path.c_str());
  }

  // Some wait for room: once per second the pictures go that were not drawn for 15 s, the longest unused first.
  if (!noRoomBytes_ || now_ < retry_) return;
  retry_ = now_ + std::chrono::seconds(1);
  const uint64_t budget = ThePack().list.budget_bytes;
  const uint64_t goal = std::min(budget / 4 * 3, budget - std::min(budget, noRoomBytes_));
  std::vector<uint32_t> old;
  for (uint32_t i = 0; i < pictures_.size(); ++i)
    if (pictures_[i].state == State::kReady && now_ - pictures_[i].lastUse > std::chrono::seconds(15)) old.push_back(i);
  std::sort(old.begin(), old.end(), [this](uint32_t a, uint32_t b) { return pictures_[a].lastUse < pictures_[b].lastUse; });
  for (const uint32_t i : old) {
    if (used_ <= goal) break;
    forget(i + 1);
    Picture& p = pictures_[i];
    used_ -= p.bytes;
    --count_;
    p = {};  // the GPU finished its last frame with it long ago
  }
  if (used_ + noRoomBytes_ > budget) return;
  noRoomBytes_ = 0;
  for (Picture& p : pictures_)
    if (p.state == State::kNoRoom) p.state = State::kIdle;  // may ask again
}

const RenderTexture* PictureStore::Use(uint32_t picture) {
  if (!picture || picture > pictures_.size()) return nullptr;
  Picture& p = pictures_[picture - 1];
  p.lastUse = now_;
  if (p.state != State::kIdle) return p.texture.get();
  const Manifest& list = ThePack().list;
  const uint64_t bytes = r3hd_texrepl::EstimateHostBytes(list.entries[picture - 1]);
  if (used_ + bytes > list.budget_bytes) {
    p.state = State::kNoRoom;
    noRoomBytes_ = noRoomBytes_ ? std::min(noRoomBytes_, bytes) : bytes;
    if (!noRoomLogged_)
      Log("texture mods: %.0f of %.0f MB in use, some textures keep their original size\n", UsedMb(),
          double(list.budget_bytes) / 1048576.0);
    noRoomLogged_ = true;
    return nullptr;
  }
  p.state = State::kLoading;
  p.bytes = bytes;
  used_ += bytes;
  {
    std::lock_guard<std::mutex> l(mu_);
    wanted_.push_back(picture - 1);
  }
  wake_.notify_one();
  return nullptr;
}

}  // namespace r3plume
