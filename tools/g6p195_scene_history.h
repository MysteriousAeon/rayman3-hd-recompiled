// Source timeline carried from the title render hook to the D3D12 paint mailbox.
#pragma once

#include <cstdint>
#include <utility>

namespace r3hd_fg {

inline constexpr uint32_t kSceneSwapTag = 0x52334647u;

enum SceneBreak : uint32_t {
  kSceneModeChange = 1,
  kCameraChange = 2,
  kCameraSnap = 4,
};

class RenderSceneHistory {
 public:
  void Record(uint32_t reasons) {
    if (epoch_ == 0 || reasons != 0) {
      if (++epoch_ == 0) ++epoch_;
    }
    pending_ = epoch_;
  }

  uint32_t TakeForSwap() {
    return std::exchange(pending_, 0);
  }

 private:
  uint32_t epoch_ = 0;
  uint32_t pending_ = 0;
};

inline bool CompatibleScenes(uint32_t previous, uint32_t current) {
  return previous != 0 && previous == current;
}

}  // namespace r3hd_fg

#if defined(_WIN32)
extern "C" bool R3HDFGTrackScene();
extern "C" void R3HDFGRecordScene(uint32_t reasons);
extern "C" void R3HDFGSetSwapScene(uint32_t scene);
extern "C" uint32_t R3HDFGSwapScene();
extern "C" void R3HDFGLogSceneBoundary(uint64_t source, uint32_t previous, uint32_t current,
                                       int64_t source_dt_us, bool consecutive, bool cadence_ok);
// G6-P196 continuation: bounded hybrid cadence-loss diagnostics (supersede / interval break).
extern "C" void R3HDFGLogCadenceEvent(const char* kind, uint64_t source, int64_t source_dt_us,
                                      int64_t due_in_us, int64_t last_present_call_us,
                                      int64_t since_last_present_us);
#endif
