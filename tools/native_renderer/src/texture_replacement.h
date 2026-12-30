// Larger textures of mods (the `hires` pictures, Settings -> Mods). The same mods work with both renderers: play.ps1 /
// r3hd_play.py write a list of the pictures (R3HD_TEXTURE_REPLACE), and tools/g6p202_texture_replace.h reads the list and
// the PNG and DDS files for both. This file recognizes the textures of the title, loads the pictures on its own threads
// and keeps them within the memory budget of the list. Until a picture is ready the texture of the title is drawn.
#pragma once

#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "plume_render_interface.h"
#include "texture_decode.h"

namespace r3plume {

class GpuBackend;

// Number of the picture that replaces a texture, 0 = none. The list names a texture by format, size and a hash of its
// bytes, so this has to be asked again when the contents change. `bytes` gives a pointer to guest memory, or nullptr.
// Game thread; a texture whose format and size are not in the list costs nothing.
uint32_t FindPicture(const XenosTextureInfo& t, const std::function<const uint8_t*(uint32_t address, size_t size)>& bytes);

// The pictures on the graphics card. Renderer thread; never destroyed, like the renderer.
class PictureStore {
 public:
  void Start(plume::RenderDevice* device, const GpuBackend* gpu, FILE* log);

  // Once per frame, before the first Use: copies finished pictures to the graphics card (`keep` holds what the GPU needs
  // until it has done so) and makes room when others wait for memory; `forget` is called for each picture that goes.
  void Update(plume::RenderCommandList* list, std::vector<std::unique_ptr<plume::RenderBuffer>>& keep,
              const std::function<void(uint32_t picture)>& forget);
  // The picture, or nullptr as long as it is not ready (this asks for it) or cannot be used.
  const plume::RenderTexture* Use(uint32_t picture);

  plume::RenderFormat Format(uint32_t picture) const { return pictures_[picture - 1].format; }
  double UsedMb() const { return double(used_) / 1048576.0; }
  size_t Count() const { return count_; }

 private:
  using Clock = std::chrono::steady_clock;
  enum class State : uint8_t { kIdle, kLoading, kReady, kNoRoom, kFailed };
  struct Picture {
    State state = State::kIdle;
    uint64_t bytes = 0;  // counted in used_
    Clock::time_point lastUse{};
    plume::RenderFormat format = plume::RenderFormat::UNKNOWN;
    std::unique_ptr<plume::RenderTexture> texture;
  };
  struct Level {
    uint32_t width, height, rowWidth;  // in texels; rowWidth: aligned as Direct3D 12 wants it
    uint64_t offset;
  };
  struct Loaded {
    uint32_t picture = 0;
    std::string error;
    uint64_t bytes = 0;
    double ms = 0;
    plume::RenderFormat format = plume::RenderFormat::UNKNOWN;
    std::vector<Level> levels;
    std::unique_ptr<plume::RenderTexture> texture;
    std::unique_ptr<plume::RenderBuffer> upload;
  };

  void Work();
  Loaded Load(uint32_t picture) const;
  void Log(const char* format, ...) const;

  plume::RenderDevice* device_ = nullptr;
  const GpuBackend* gpu_ = nullptr;
  FILE* log_ = nullptr;
  std::vector<Picture> pictures_;
  uint64_t used_ = 0;  // bytes on the graphics card, with the estimate for those on their way
  size_t count_ = 0;
  Clock::time_point now_{};
  Clock::time_point retry_{};  // when pictures without room may ask again
  uint64_t noRoomBytes_ = 0;  // the smallest picture that waits for room, 0 = none waits
  bool noRoomLogged_ = false;

  std::mutex mu_;
  std::condition_variable wake_;
  std::deque<uint32_t> wanted_;  // guarded by mu_, like loaded_
  std::deque<Loaded> loaded_;
};

}  // namespace r3plume
