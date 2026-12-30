// G6-P323 / G6-P325 (D-553): Optional, non-blocking Nintendo Switch SaltyNX telemetry publisher.
//
// License: MIT (original clean-room implementation against the public SaltyNX / NX-FPS /
// ReverseNX-RT shared-memory and raw HIPC binary ABI; no code copied from GPL-3.0 sources).
//
// Behaviour:
//   - Completely optional and non-blocking:
//       * If R3HD_SALTYNX=off: disabled immediately, zero syscalls.
//       * If svcConnectToNamedPort("SaltySD") returns 0xEA01 (Kernel::NotFound): SaltyNX is
//         absent; logs once and stops permanently with zero retries.
//       * If svcConnectToNamedPort("SaltySD") returns 0xE01 (Kernel::OutOfSessions, because
//         SaltySD registers max_sessions=1): retries non-blocking on 1-second Update() ticks
//         up to kMaxBusyRetries (15) times, never sleeping or blocking the render thread.
//   - Uses SaltySD's raw HIPC wire format (HipcHeader type=4, 16-byte aligned u64 cmd_id/args,
//     no CMIF SFCI/SFCO magic).
//   - Publishes actual presented FPS, per-frame tick durations (FPSticks[10]), frame count,
//     and live dynamic internal rendering resolution (renderCalls[0] / viewportCalls[0]) to
//     Status Monitor Overlay, Horizon OC Monitor, and compatible overlays.
//   - Automatically re-initializes MAGIC/header fields if SaltyNX zeroes shmem+4..4095 on a
//     title/focus transition.
//   - Never manipulates clocks, refresh rate, or FPS lock fields (all remain 0/false).
//   - Optionally exposes the 9-byte ReverseNX-RT shared block so handheld/docked display
//     mode changes follow ReverseNX-RT when not system-controlled, without forcing 1080p
//     internal rendering.
#pragma once

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#ifdef __SWITCH__
#include <switch.h>
#endif

namespace r3hd_saltynx {

#if defined(__GNUC__) || defined(__clang__)
#define R3HD_PACKED __attribute__((packed))
#else
#define R3HD_PACKED
#endif

struct R3HD_PACKED ResolutionCalls {
  uint16_t width;
  uint16_t height;
  uint16_t calls;
};
static_assert(sizeof(ResolutionCalls) == 6, "ResolutionCalls ABI mismatch");

// Public NX-FPS shared memory block ABI (SaltyNX 0.7.0+ / Status Monitor Overlay / Horizon OC Monitor).
struct R3HD_PACKED NxFpsSharedBlock {
  uint32_t MAGIC;
  uint8_t FPS;
  float FPSavg;
  bool pluginActive;
  uint8_t FPSlocked;
  uint8_t FPSmode;
  uint8_t ZeroSync;
  uint8_t patchApplied;
  uint8_t API;
  uint32_t FPSticks[10];
  uint8_t Buffers;
  uint8_t SetBuffers;
  uint8_t ActiveBuffers;
  uint8_t SetActiveBuffers;
  uint8_t displaySync;
  ResolutionCalls renderCalls[8];
  ResolutionCalls viewportCalls[8];
  bool forceOriginalRefreshRate;
  bool dontForce60InDocked;
  bool forceSuspend;
  uint8_t currentRefreshRate;
  float readSpeedPerSecond;
  uint8_t FPSlockedDocked;
  uint64_t frameNumber;
  int8_t expectedSetBuffers;
};
static_assert(sizeof(NxFpsSharedBlock) == 174, "NxFpsSharedBlock ABI size must be 174 bytes");

// Public ReverseNX-RT shared memory block ABI (9 bytes).
struct R3HD_PACKED ReverseNxSharedBlock {
  uint32_t MAGIC;
  bool isDocked;
  bool def;
  bool pluginActive;
  uint8_t res;
  bool wasDDRused;
};
static_assert(sizeof(ReverseNxSharedBlock) == 9, "ReverseNxSharedBlock ABI size must be 9 bytes");

#undef R3HD_PACKED

constexpr uint32_t kNxFpsMagic = 0x00465053u;      // "FPS"
constexpr uint32_t kReverseNxMagic = 0x5452584Eu;  // "NXRT"
constexpr uint8_t kApiVulkan = 3u;
constexpr uint32_t kShmemSize = 0x1000u;

// Horizon OS kernel Result codes returned by svcConnectToNamedPort("SaltySD").
constexpr uint32_t kRcOutOfSessions = 0xE01u;  // Module 1, Desc 7 (SaltySD max_sessions=1 busy)
constexpr uint32_t kRcNotFound = 0xEA01u;      // Module 1, Desc 117 (SaltyNX absent)
constexpr uint32_t kRcLimitReached = 0x10801u; // Module 1, Desc 132 (process SessionCountMax limit)
constexpr int kMaxBusyRetries = 15;

enum class ConnectOutcome : int {
  kPending = 0,
  kConnected = 1,
  kAbsent = 2,
  kBusyRetry = 3,
  kFailed = 4,
  kDisabled = 5,
};

inline ConnectOutcome ClassifyPortResult(uint32_t rc) {
  if (rc == 0) return ConnectOutcome::kConnected;
  if (rc == kRcNotFound) return ConnectOutcome::kAbsent;
  if (rc == kRcOutOfSessions || rc == kRcLimitReached) return ConnectOutcome::kBusyRetry;
  return ConnectOutcome::kFailed;
}

struct ReverseState {
  bool present = false;
  bool docked = false;
  bool system_controlled = true;
  bool plugin_active = false;
};

// Computes live internal rendering dimensions from packed r3hd_live::Shared().draw_scale_x2.
inline void InternalResolutionFromScaleX2(uint32_t packed_x2, uint32_t* width_out, uint32_t* height_out) {
  const uint32_t x2 = packed_x2 >> 16;
  const uint32_t y2 = packed_x2 & 0xFFFFu;
  *width_out = x2 ? (1280u * x2) / 2u : 1280u;
  *height_out = y2 ? (720u * y2) / 2u : 720u;
}

class Publisher {
 public:
  // Non-blocking initialization. Returns immediately once settled (connected, absent, disabled,
  // or retries exhausted). If SaltySD port was transiently busy (0xE01), caller's next 1-second
  // Update() tick retries without sleeping.
  void EnsureInitialized() {
    const int st = init_state_.load(std::memory_order_acquire);
    if (st == 2) return;  // terminal: connected, absent, disabled, or failed
    int expected = 0;
    if (!init_state_.compare_exchange_strong(expected, 1, std::memory_order_acq_rel)) return;
    const char* env = std::getenv("R3HD_SALTYNX");
    if (env && std::strcmp(env, "off") == 0) {
      outcome_ = ConnectOutcome::kDisabled;
      LogOnce("R3HD saltynx: disabled (R3HD_SALTYNX=off)\n");
      init_state_.store(2, std::memory_order_release);
      return;
    }
#ifdef __SWITCH__
    // G6-P336: Rate-limit busy/limit retries to >= 1 second apart (19.2 MHz Switch CNTFRQ)
    // so rapid EffectiveDocked() calls during startup do not exhaust all 15 attempts in < 0.2s.
    const uint64_t now_tick = armGetSystemTick();
    if (busy_retries_ > 0 && last_retry_tick_ != 0 && (now_tick - last_retry_tick_) < 19200000ull) {
      init_state_.store(0, std::memory_order_release);
      return;
    }
    last_retry_tick_ = now_tick;
    const ConnectOutcome res = TryConnectSwitch();
    outcome_ = res;
    if (res == ConnectOutcome::kBusyRetry && ++busy_retries_ < kMaxBusyRetries) {
      init_state_.store(0, std::memory_order_release);  // retry on next 1-second Update() tick
      return;
    }
    if (res == ConnectOutcome::kBusyRetry) {
      outcome_ = ConnectOutcome::kFailed;
      LogOnce("R3HD saltynx: failed stage=connect rc=0x%X (busy/limit after %d attempts)\n",
              static_cast<unsigned>(last_connect_rc_), busy_retries_);
    }
#endif
    init_state_.store(2, std::memory_order_release);
  }

  // Hot-path per-present heartbeat: pure shared-memory writes (~30 bytes), zero IPC, zero locks.
  void Heartbeat(uint32_t width, uint32_t height, uint64_t now_ticks) {
    NxFpsSharedBlock* b = fps_block_.load(std::memory_order_acquire);
    if (!b) return;
    if (b->MAGIC != kNxFpsMagic) {
      ReinitFpsHeader(b);
    }
    const uint16_t w = static_cast<uint16_t>(std::min<uint32_t>(width, 65535u));
    const uint16_t h = static_cast<uint16_t>(std::min<uint32_t>(height, 65535u));
    if (last_tick_ != 0 && now_ticks >= last_tick_) {
      const uint64_t dt = now_ticks - last_tick_;
      b->FPSticks[tick_index_ % 10u] = static_cast<uint32_t>(std::min<uint64_t>(dt, 0xFFFFFFFFu));
      tick_index_ = (tick_index_ + 1u) % 10u;
    }
    last_tick_ = now_ticks;
    b->renderCalls[0] = {w, h, 1u};
    b->viewportCalls[0] = {w, h, 1u};
    b->frameNumber = b->frameNumber + 1u;
    b->pluginActive = true;
  }

  void Heartbeat(uint32_t width, uint32_t height) {
#ifdef __SWITCH__
    Heartbeat(width, height, armGetSystemTick());
#else
    Heartbeat(width, height, test_tick_);
#endif
  }

  // 1-second summary update from the background perf thread.
  void Update(double fps, double fps_avg, uint32_t width, uint32_t height, uint64_t frame_number) {
    EnsureInitialized();
    NxFpsSharedBlock* b = fps_block_.load(std::memory_order_acquire);
    if (!b) return;
    if (b->MAGIC != kNxFpsMagic) {
      ReinitFpsHeader(b);
    }
    const uint16_t w = static_cast<uint16_t>(std::min<uint32_t>(width, 65535u));
    const uint16_t h = static_cast<uint16_t>(std::min<uint32_t>(height, 65535u));
    const double clamped_fps = std::clamp(fps, 0.0, 255.0);
    b->FPS = static_cast<uint8_t>(clamped_fps + 0.5);
    b->FPSavg = static_cast<float>(std::max(0.0, fps_avg));
    b->renderCalls[0] = {w, h, 1u};
    b->viewportCalls[0] = {w, h, 1u};
    b->pluginActive = true;
    if (frame_number > b->frameNumber) b->frameNumber = frame_number;
  }

  // ReverseNX-RT handheld/docked mode query. Non-blocking; falls back to real_docked when absent.
  bool EffectiveDocked(bool real_docked) {
    EnsureInitialized();
    ReverseNxSharedBlock* r = reverse_block_.load(std::memory_order_acquire);
    if (!r) return real_docked;
    if (r->MAGIC != kReverseNxMagic) {
      r->def = true;
      r->isDocked = real_docked;
      r->pluginActive = true;
      r->MAGIC = kReverseNxMagic;
    }
    r->pluginActive = true;
    if (r->def) {
      r->isDocked = real_docked;
      return real_docked;
    }
    return r->isDocked;
  }

  ReverseState QueryReverseState() const {
    const ReverseNxSharedBlock* r = reverse_block_.load(std::memory_order_acquire);
    if (!r) return {};
    return {true, r->isDocked, r->def, r->pluginActive};
  }

  ConnectOutcome LastOutcome() const { return outcome_; }
  int BusyRetries() const { return busy_retries_; }

  // Host test hooks (zero cost in production).
  void AttachForTest(NxFpsSharedBlock* fps, ReverseNxSharedBlock* rev) {
    InitBlocks(fps, rev);
    outcome_ = ConnectOutcome::kConnected;
    init_state_.store(2, std::memory_order_release);
  }
  void ResetForTest() {
    fps_block_.store(nullptr, std::memory_order_release);
    reverse_block_.store(nullptr, std::memory_order_release);
    init_state_.store(0, std::memory_order_release);
    outcome_ = ConnectOutcome::kPending;
    busy_retries_ = 0;
    logged_ = false;
    last_tick_ = 0;
    last_retry_tick_ = 0;
    tick_index_ = 0;
    test_tick_ = 0;
  }
  void SetTickForTest(uint64_t tick) { test_tick_ = tick; }

  // Simulates a SaltySD connect attempt sequence on host for deterministic retry testing.
  ConnectOutcome SimulateConnectStepForTest(uint32_t port_rc, NxFpsSharedBlock* fps, ReverseNxSharedBlock* rev) {
    if (init_state_.load(std::memory_order_acquire) == 2) return outcome_;
    const ConnectOutcome res = ClassifyPortResult(port_rc);
    outcome_ = res;
    if (res == ConnectOutcome::kConnected) {
      InitBlocks(fps, rev);
      init_state_.store(2, std::memory_order_release);
      return res;
    }
    if (res == ConnectOutcome::kBusyRetry && ++busy_retries_ < kMaxBusyRetries) {
      return res;
    }
    if (res == ConnectOutcome::kBusyRetry) outcome_ = ConnectOutcome::kFailed;
    init_state_.store(2, std::memory_order_release);
    return outcome_;
  }

 private:
  static void ReinitFpsHeader(NxFpsSharedBlock* fps) {
    fps->API = kApiVulkan;
    fps->Buffers = 3u;
    fps->ActiveBuffers = 3u;
    fps->currentRefreshRate = 60u;
    fps->pluginActive = true;
    fps->MAGIC = kNxFpsMagic;
  }

  void InitBlocks(NxFpsSharedBlock* fps, ReverseNxSharedBlock* rev) {
    if (fps) {
      std::memset(fps, 0, sizeof(*fps));
      fps->renderCalls[0] = {1280u, 720u, 1u};
      fps->viewportCalls[0] = {1280u, 720u, 1u};
      ReinitFpsHeader(fps);  // MAGIC published last after fields are initialized
      fps_block_.store(fps, std::memory_order_release);
    }
    if (rev) {
      std::memset(rev, 0, sizeof(*rev));
      rev->def = true;
      rev->pluginActive = true;
      rev->MAGIC = kReverseNxMagic;
      reverse_block_.store(rev, std::memory_order_release);
    }
  }

  template <typename... Args>
  void LogOnce(const char* fmt, Args... args) {
    if (logged_) return;
    logged_ = true;
    std::fprintf(stderr, fmt, args...);
  }

#ifdef __SWITCH__
  // SaltySD uses raw HIPC (type=4, 16-byte aligned u64 payload starting directly at cmd_id,
  // with NO CMIF SFCI/SFCO magic).
  static Result IpcAllocOffset(Handle port, uint64_t size, uint64_t* offset_out) {
    void* tls = armGetTls();
    HipcMetadata meta = {};
    meta.type = 4;            // CmifCommandType_Request
    meta.num_data_words = 10; // 16-byte alignment slack + 3 x u64 (cmd_id, size, reserved)
    HipcRequest req = hipcMakeRequest(tls, meta);
    auto* raw = static_cast<uint64_t*>(cmifGetAlignedDataStart(req.data_words, tls));
    raw[0] = 6u;  // SaltySD CheckIfSharedMemoryAvailable
    raw[1] = size;
    raw[2] = 0u;
    Result rc = svcSendSyncRequest(port);
    if (R_FAILED(rc)) return rc;
    HipcResponse resp = hipcParseResponse(tls);
    if (resp.num_data_words < 4) return MAKERESULT(Module_Libnx, LibnxError_BadInput);
    const auto* out = static_cast<const uint64_t*>(cmifGetAlignedDataStart(resp.data_words, tls));
    rc = static_cast<Result>(out[0]);
    if (R_FAILED(rc)) return rc;
    *offset_out = out[1];
    return 0;
  }

  static Result IpcGetShmemHandle(Handle port, Handle* handle_out) {
    void* tls = armGetTls();
    HipcMetadata meta = {};
    meta.type = 4;
    meta.num_data_words = 8;
    HipcRequest req = hipcMakeRequest(tls, meta);
    auto* raw = static_cast<uint64_t*>(cmifGetAlignedDataStart(req.data_words, tls));
    raw[0] = 7u;  // SaltySD GetSharedMemoryHandle
    raw[1] = 0u;
    Result rc = svcSendSyncRequest(port);
    if (R_FAILED(rc)) return rc;
    HipcResponse resp = hipcParseResponse(tls);
    if (resp.num_data_words < 2 || resp.num_copy_handles < 1) {
      return MAKERESULT(Module_Libnx, LibnxError_BadInput);
    }
    const auto* out = static_cast<const uint64_t*>(cmifGetAlignedDataStart(resp.data_words, tls));
    rc = static_cast<Result>(out[0]);
    if (R_FAILED(rc)) return rc;
    *handle_out = resp.copy_handles[0];
    return 0;
  }

  static void IpcTermAndClose(Handle port) {
    void* tls = armGetTls();
    HipcMetadata meta = {};
    meta.type = 4;
    meta.num_data_words = 8;
    HipcRequest req = hipcMakeRequest(tls, meta);
    auto* raw = static_cast<uint64_t*>(cmifGetAlignedDataStart(req.data_words, tls));
    raw[0] = 0u;  // SaltySD Term
    raw[1] = 0u;
    svcSendSyncRequest(port);
    svcCloseHandle(port);
  }

  ConnectOutcome TryConnectSwitch() {
    Handle port = INVALID_HANDLE;
    const Result connect_rc = svcConnectToNamedPort(&port, "SaltySD");
    last_connect_rc_ = static_cast<uint32_t>(connect_rc);
    if (R_FAILED(connect_rc)) {
      const ConnectOutcome res = ClassifyPortResult(static_cast<uint32_t>(connect_rc));
      if (res == ConnectOutcome::kAbsent) {
        LogOnce("R3HD saltynx: absent rc=0x%X\n", static_cast<unsigned>(connect_rc));
      } else if (res == ConnectOutcome::kFailed) {
        LogOnce("R3HD saltynx: failed stage=connect rc=0x%X\n", static_cast<unsigned>(connect_rc));
      }
      return res;
    }

    uint64_t fps_off = 0;
    uint64_t rev_off = 0;
    const Result fps_rc = IpcAllocOffset(port, sizeof(NxFpsSharedBlock), &fps_off);
    const bool has_fps = R_SUCCEEDED(fps_rc) && fps_off + sizeof(NxFpsSharedBlock) <= kShmemSize;
    const Result rev_rc = IpcAllocOffset(port, sizeof(ReverseNxSharedBlock), &rev_off);
    const bool has_rev = R_SUCCEEDED(rev_rc) && rev_off + sizeof(ReverseNxSharedBlock) <= kShmemSize &&
                         (!has_fps || rev_off + sizeof(ReverseNxSharedBlock) <= fps_off ||
                          rev_off >= fps_off + sizeof(NxFpsSharedBlock));

    Handle shmem_handle = INVALID_HANDLE;
    Result handle_rc = 0;
    const bool got_handle = (has_fps || has_rev) &&
                            R_SUCCEEDED(handle_rc = IpcGetShmemHandle(port, &shmem_handle)) &&
                            shmem_handle != INVALID_HANDLE;
    IpcTermAndClose(port);

    if (!has_fps && !has_rev) {
      LogOnce("R3HD saltynx: failed stage=alloc fps_rc=0x%X rev_rc=0x%X\n",
              static_cast<unsigned>(fps_rc), static_cast<unsigned>(rev_rc));
      return ConnectOutcome::kFailed;
    }
    if (!got_handle) {
      LogOnce("R3HD saltynx: failed stage=shmem_handle rc=0x%X\n", static_cast<unsigned>(handle_rc));
      return ConnectOutcome::kFailed;
    }

    shmemLoadRemote(&shmem_, shmem_handle, kShmemSize, Perm_Rw);
    const Result map_rc = shmemMap(&shmem_);
    if (R_FAILED(map_rc)) {
      shmemClose(&shmem_);
      LogOnce("R3HD saltynx: failed stage=shmem_map rc=0x%X\n", static_cast<unsigned>(map_rc));
      return ConnectOutcome::kFailed;
    }
    auto* base = static_cast<uint8_t*>(shmemGetAddr(&shmem_));
    if (!base) {
      shmemClose(&shmem_);
      LogOnce("R3HD saltynx: failed stage=shmem_addr null\n");
      return ConnectOutcome::kFailed;
    }
    NxFpsSharedBlock* fps = has_fps ? reinterpret_cast<NxFpsSharedBlock*>(base + fps_off) : nullptr;
    ReverseNxSharedBlock* rev = has_rev ? reinterpret_cast<ReverseNxSharedBlock*>(base + rev_off) : nullptr;
    InitBlocks(fps, rev);
    LogOnce("R3HD saltynx: connected fps=%d(off=0x%llX) rev=%d(off=0x%llX) retries=%d\n",
            has_fps ? 1 : 0, static_cast<unsigned long long>(fps_off),
            has_rev ? 1 : 0, static_cast<unsigned long long>(rev_off), busy_retries_);
    return ConnectOutcome::kConnected;
  }

  SharedMemory shmem_{};
#endif

  std::atomic<int> init_state_{0};
  std::atomic<NxFpsSharedBlock*> fps_block_{nullptr};
  std::atomic<ReverseNxSharedBlock*> reverse_block_{nullptr};
  ConnectOutcome outcome_ = ConnectOutcome::kPending;
  uint32_t last_connect_rc_ = 0;
  int busy_retries_ = 0;
  bool logged_ = false;
  uint64_t last_tick_ = 0;
  uint64_t last_retry_tick_ = 0;
  uint32_t tick_index_ = 0;
  uint64_t test_tick_ = 0;
};

inline Publisher& Instance() {
  static Publisher p;
  return p;
}

}  // namespace r3hd_saltynx
