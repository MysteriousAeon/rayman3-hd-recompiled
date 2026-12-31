#pragma once

#include <atomic>
#include <cctype>
#include <chrono>
#include <cstdint>
#include <cstring>

#include <rex/input/ps4/r3hd_ps4_padspk.h>
#include <rex/input/ps4/r3hd_ps4_trophies.h>

namespace rex::r3hd_ps4_lightbar {

// Rayman 3 HD (Xbox 360) guest memory addresses for active Laser-Detergent can:
//   0x82836F60: current world (1..9)
//   0x82C06221: current level name (menumap / staff / endgame = front end)
//   0x82875F2C: pause menu active (0 = running, 1 = paused)
//   0x40CA9A2C: GlobalActorModel Perso -> Brain (+0xC) -> Mind (+0) ->
//               AIModel (+0) & DsgMem (+0xC) -> DsgVar 0 (Int):
//                 0 = Vortex (Green can)
//                 1 = Throttle Copter (Yellow can)
//                 2 = LockJaw (Blue can)
//                 3 = Shock Rocket (Orange can)
//                 4 = Heavy Metal Fist (Red can)
//                 5 = None
inline constexpr uint32_t kWorldAddr = 0x82836F60u;
inline constexpr uint32_t kLevelNameAddr = 0x82C06221u;
inline constexpr uint32_t kPauseAddr = 0x82875F2Cu;
inline constexpr uint32_t kGlobalPersoAddr = 0x40CA9A2Cu;
inline constexpr uint32_t kDsgVarInt = 5u;
inline constexpr int kPowerNone = 5;

// Static.hsx XMA2 clips used by Rayman 3 HD for can pickup, <2s expiry alert, and expiry:
inline constexpr uint32_t kAlertSize = 0x2000u;
inline constexpr uint64_t kAlertFnv = 0x89E14B998AE79070ull;      // RSb_TimerOffAlert01 (< 2s left)
inline constexpr uint32_t kPickupSize = 0x9800u;
inline constexpr uint64_t kPickupFnv = 0xA0EC8EFBB8920117ull;     // OI_WheelFistCan (pickup/refresh)
inline constexpr uint32_t kPowerDownSize = 0x1000u;
inline constexpr uint64_t kPowerDownFnv = 0xBE40B703286E972Full;  // MJ_Rm_02PoweDown01 (expired)

struct Rgb {
  uint8_t r, g, b;
};

// Upstream r3hd_dualsense.h colours (1:1 port for DualShock 4):
// Idle/player colours (SDL_hidapi_ps5.c / upstream IdleLight):
inline constexpr Rgb kPlayerIdleColor[7] = {
    {0x00, 0x00, 0x40}, {0x40, 0x00, 0x00}, {0x00, 0x40, 0x00}, {0x20, 0x00, 0x20},
    {0x20, 0x10, 0x00}, {0x00, 0x10, 0x10}, {0x10, 0x10, 0x10},
};
inline constexpr Rgb kDefaultColor = {0x00, 0x00, 0x40};

inline Rgb IdleLight(int player_index = 0) {
  return kPlayerIdleColor[(player_index < 0 ? 0 : player_index) % 7];
}

// Indexed by Rayman 3 power code (0..4) — upstream r3hd_dualsense.h kPowerColour:
inline constexpr Rgb kPowerColor[5] = {
    {30, 230, 60},  // 0: Vortex (Rouade) - green
    {255, 215, 0},  // 1: Throttle Copter (Helico) - yellow
    {20, 80, 255},  // 2: LockJaw (Grappin) - blue
    {255, 110, 0},  // 3: Shock Rocket (Snipe) - orange
    {255, 25, 15},  // 4: Heavy Metal Fist (PoingGeant) - red
};

// World colours (index = 0x82836F60, 1..9) — upstream r3hd_dualsense.h kWorldColour:
inline constexpr Rgb kWorldColor[10] = {
    {0, 0, 0},
    {70, 40, 255},    // 1 The Fairy Council: night blue / indigo (intro_10)
    {70, 170, 20},    // 2 Clearleaf Forest: forest green (wood_10)
    {170, 110, 10},   // 3 The Bog of Murk: murky amber (swamp_60)
    {110, 160, 255},  // 4 The Land of the Livid Dead: pale sky blue (moor_00)
    {255, 60, 10},    // 5 The Desert of the Knaaren: lava red-orange (knaar_10)
    {255, 160, 20},   // 6 The Longest Shortcut: gold (flash_10)
    {40, 220, 255},   // 7 The Summit Beyond the Clouds: ice cyan (sea_10, mount_50)
    {255, 30, 110},   // 8 Hoodlum Headquarters: magenta (fact_22)
    {170, 40, 255},   // 9 The Tower of the Leptys: violet (tower_10 / lept_15)
};

// Packed state shared between VdSwap, XmaContext, and PS4InputDriver:
//   bits 0..3: active power code (0..4) or 5 (none)
//   bit 4:     paused (freeze blink while pause menu is open)
//   bit 5:     warning_blink (last ~2 seconds before power-up expires)
struct SharedState {
  std::atomic<int> power_code{kPowerNone};
  std::atomic<bool> paused{false};
  std::atomic<bool> warning_blink{false};
  // Debug menu overrides:
  //   override_code == -1: follow the game automatically
  //   override_code == 0..4: force power-up LED color
  //   override_code == 5: force Rayman default purple LED
  std::atomic<int> override_code{-1};
  std::atomic<bool> override_blink{false};
  std::atomic<uint32_t> current_world{0};
  char current_level[16]{};
  // Debug menu level warp request (set from ImGui thread, consumed on game thread):
  std::atomic<bool> level_warp_requested{false};
  char pending_level_warp[32]{};
};

inline SharedState& State() {
  static SharedState s;
  return s;
}

inline void RequestLevelWarp(const char* level_name) {
  if (!level_name || !level_name[0]) return;
  auto& st = State();
  std::strncpy(st.pending_level_warp, level_name, sizeof(st.pending_level_warp) - 1);
  st.pending_level_warp[sizeof(st.pending_level_warp) - 1] = '\0';
  st.level_warp_requested.store(true, std::memory_order_release);
}

inline bool TakePendingLevelWarp(char* out, size_t out_size) {
  auto& st = State();
  if (!st.level_warp_requested.load(std::memory_order_acquire)) return false;
  if (!st.level_warp_requested.exchange(false, std::memory_order_acq_rel)) return false;
  if (out && out_size > 0) {
    std::strncpy(out, st.pending_level_warp, out_size - 1);
    out[out_size - 1] = '\0';
  }
  return true;
}

inline uint32_t LoadBE32(const uint8_t* base, uint32_t addr) {
  uint32_t v = 0;
  std::memcpy(&v, base + addr, 4);
  return (v >> 24) | ((v >> 8) & 0xFF00u) | ((v << 8) & 0xFF0000u) | (v << 24);
}

inline uint64_t Fnv1a64(const uint8_t* p, size_t n) {
  uint64_t h = 0xCBF29CE484222325ull;
  for (size_t i = 0; i < n; ++i) {
    h = (h ^ p[i]) * 0x100000001B3ull;
  }
  return h;
}

template <typename Readable>
inline void OnVdSwap(uint8_t* membase, Readable&& readable) {
  if (!membase) return;

  // Sync native toggle in "Hilfe und Optionen -> Steuerung -> Erweiterte Optionen" (page 16, item 3).
  // Note: these are static XEX image globals (0x82xxxxxx), NOT heap addresses (0x40..0x7F),
  // so read/write them directly just like kWorldAddr/kLevelNameAddr below.
  constexpr uint32_t kMenuCurrentPageAddr = 0x828760ECu;
  constexpr uint32_t kMenuCursorAddr = 0x82876100u;
  constexpr uint32_t kAdvPageAddr = 0x82BF8F40u + 16u * 592u;
  constexpr uint32_t kAdvToggle3Addr = kAdvPageAddr + 568u + 3u;
  {
    const uint32_t cur_page = LoadBE32(membase, kMenuCurrentPageAddr);
    const uint32_t cur_item = LoadBE32(membase, kMenuCursorAddr);
    const bool on_spk_item = (cur_page == 16u && cur_item == 3u);
    rex::r3hd_ps4_padspk::OnSpeakerMenuItem().store(on_spk_item, std::memory_order_relaxed);

    const bool our_on = rex::r3hd_ps4_padspk::IsEnabled();
    const int action = on_spk_item ? rex::r3hd_ps4_padspk::TakeMenuAction() : 0;
    if (action != 0) {
      const bool next = (action == 1) ? !our_on : (action == 2);
      if (next != our_on) {
        rex::r3hd_ps4_padspk::SetEnabled(next);
        membase[kAdvToggle3Addr] = next ? 1u : 0u;
        if (next) rex::r3hd_ps4_padspk::PlayTestChime();
      }
    } else if (cur_page == 16u) {
      // Keep the game's display byte pinned to our saved setting so page-open never resets it.
      membase[kAdvToggle3Addr] = our_on ? 1u : 0u;
    }
  }

  char level[16] = {};
  std::memcpy(level, membase + kLevelNameAddr, 15);
  for (int i = 0; i < 15 && level[i]; ++i) {
    level[i] = static_cast<char>(std::tolower(static_cast<unsigned char>(level[i])));
  }
  const uint32_t world = LoadBE32(membase, kWorldAddr);
  const uint32_t pause_word = LoadBE32(membase, kPauseAddr);
  const bool front_end = !level[0] || !std::strcmp(level, "menumap") ||
                         !std::strcmp(level, "staff") || !std::strcmp(level, "endgame");
  const bool in_level = !front_end && world >= 1 && world <= 9;

  auto& st = State();
  st.paused.store(pause_word != 0, std::memory_order_relaxed);
  st.current_world.store(in_level ? world : 0u, std::memory_order_relaxed);
  std::memcpy(st.current_level, level, 15);
  st.current_level[15] = '\0';

  if (!in_level) {
    st.power_code.store(kPowerNone, std::memory_order_relaxed);
    st.warning_blink.store(false, std::memory_order_relaxed);
    return;
  }
  if (pause_word != 0) {
    // Keep current power-up state intact while paused (no blink while paused).
    return;
  }

  auto read_word = [&](uint32_t addr, uint32_t& out) -> bool {
    if (!readable(addr, 4u)) return false;
    out = LoadBE32(membase, addr);
    return true;
  };

  uint32_t brain, mind, model, dsgmem, model_vars, dsgmem_vars, info, length, count, offset, type,
      buffer, code;
  if (!read_word(kGlobalPersoAddr + 0xCu, brain) || !read_word(brain, mind) ||
      !read_word(mind, model) || !read_word(mind + 0xCu, dsgmem) ||
      !read_word(model + 8u, model_vars) || !read_word(dsgmem, dsgmem_vars) ||
      dsgmem_vars != model + 8u || !read_word(model_vars + 4u, info) ||
      !read_word(model_vars + 8u, length) || !read_word(model_vars + 0xCu, count) ||
      (count >> 24) < 3u || !read_word(info, offset) || !read_word(info + 4u, type) ||
      type != kDsgVarInt || offset + 4u > length || !read_word(dsgmem + 8u, buffer) ||
      !read_word(buffer + offset, code) || code > static_cast<uint32_t>(kPowerNone)) {
    return;
  }

  const int new_code = static_cast<int>(code);
  const int prev_code = st.power_code.exchange(new_code, std::memory_order_relaxed);
  if (new_code != prev_code) {
    // Switched power-up, picked up a new one, or expired: reset warning blink.
    st.warning_blink.store(false, std::memory_order_relaxed);
  }
}

inline void OnXmaBuffer(uint32_t context_id, uint32_t phys_addr, const uint8_t* buf,
                        uint32_t size, uint32_t read_bits) {
  if (!buf || !phys_addr || context_id >= 320u) return;

  struct Watch {
    uint32_t phys = 0;
    uint32_t bits = 0;
  };
  static Watch watches[320] = {};
  Watch& w = watches[context_id];
  const bool fresh = (phys_addr != w.phys) || (read_bits < w.bits);
  w.phys = phys_addr;
  w.bits = read_bits;
  if (!fresh) return;
  if (size != kAlertSize && size != kPickupSize && size != kPowerDownSize) return;

  const uint64_t h = Fnv1a64(buf, size);
  auto& st = State();
  if (size == kAlertSize && h == kAlertFnv) {
    if (st.power_code.load(std::memory_order_relaxed) < kPowerNone) {
      st.warning_blink.store(true, std::memory_order_relaxed);
    }
  } else if ((size == kPickupSize && h == kPickupFnv) ||
             (size == kPowerDownSize && h == kPowerDownFnv)) {
    st.warning_blink.store(false, std::memory_order_relaxed);
  }
}

// Compute desired lightbar color using upstream r3hd_dualsense.h 1:1 priority:
//   power > world (1..9 in active gameplay) > IdleLight(player_index)
// Also keeps the <2s expiry blink (alternating power colour <-> world/idle colour).
inline bool DesiredColor(Rgb& out, int player_index = 0) {
  const auto& st = State();
  const int ov = st.override_code.load(std::memory_order_relaxed);
  const bool paused = st.paused.load(std::memory_order_relaxed);
  const uint32_t world = st.current_world.load(std::memory_order_relaxed);
  const Rgb idle = IdleLight(player_index);
  const Rgb world_rgb = (world >= 1u && world <= 9u) ? kWorldColor[world] : idle;

  if (ov >= 0) {
    if (ov >= kPowerNone) {
      out = idle;
      return true;
    }
    const Rgb base = kPowerColor[ov];
    if (st.override_blink.load(std::memory_order_relaxed)) {
      const auto now_ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                              std::chrono::steady_clock::now().time_since_epoch())
                              .count();
      if (((now_ms / 150) & 1) != 0) {
        out = world_rgb;
        return true;
      }
    }
    out = base;
    return true;
  }

  // Upstream policy: custom colour only during active gameplay (world 1..9, not paused).
  if (paused || world < 1u || world > 9u) {
    out = idle;
    return true;
  }
  const int code = st.power_code.load(std::memory_order_relaxed);
  if (code < 0 || code >= kPowerNone) {
    out = world_rgb;
    return true;
  }
  const Rgb base = kPowerColor[code];
  if (st.warning_blink.load(std::memory_order_relaxed)) {
    const auto now_ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                            std::chrono::steady_clock::now().time_since_epoch())
                            .count();
    if (((now_ms / 150) & 1) != 0) {
      out = world_rgb;
      return true;
    }
  }
  out = base;
  return true;
}

}  // namespace rex::r3hd_ps4_lightbar
