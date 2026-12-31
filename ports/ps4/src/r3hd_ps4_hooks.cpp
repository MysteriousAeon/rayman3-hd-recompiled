// Rayman 3 HD Recompiled — PS4 midasm hooks & HD+ gameplay fixes.
// Implements every midasm hook symbol emitted by config/rexglue/*.toml so the
// recompiled code links cleanly with zero undefined or weak-import symbols.
#include <atomic>
#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <mutex>
#include <sched.h>
#include <unistd.h>

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/r3hd_live.h>
#include <rex/runtime.h>
#include <rex/input/ps4/r3hd_ps4_lightbar.h>
#include <rex/input/ps4/r3hd_ps4_padspk.h>
#include <rex/input/ps4/r3hd_ps4_trophies.h>
#include <rex/system/kernel_state.h>
#include "r3hd_seamless_loops.h"
#include "r3hd_swirl_policy.h"

// M2 observational hooks (low-overhead on PS4).
void M2ObjectCallA(PPCRegister&, PPCRegister&, PPCRegister&) {}
void M2ObjectCallB(PPCRegister&, PPCRegister&, PPCRegister&) {}
void M2ObjectRead(PPCRegister&, PPCRegister&, PPCRegister&) {}

// M11 GPU wait step: on PS4 Orbis OS, usleep(100) rounds up to a full ~1.04 ms
// kernel tick, which turned 1800-iteration fence polls into 1.835 s freezes!
// Yield cleanly with sched_yield() first so the command-processor core runs
// immediately (~2 us), and only sleep briefly if genuinely stalled > 4096 polls.
void M11GpuWaitStep(PPCRegister&) {
  static std::atomic<unsigned long long> sleeps{0};
  thread_local long long last_ns = 0;
  thread_local unsigned streak = 0;
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  const long long now_ns =
      static_cast<long long>(ts.tv_sec) * 1000000000LL + static_cast<long long>(ts.tv_nsec);
  if (now_ns - last_ns > 500000LL) streak = 0;
  last_ns = now_ns;
  ++streak;
  if (streak <= 64) return;
  if (streak <= 4096) {
    sched_yield();
    return;
  }
  usleep(500);
  streak = 0;
  auto n = ++sleeps;
  if ((n & (n - 1)) == 0) REXLOG_INFO("R3HD-PS4: M11 gpu_wait sleeps={}", n);
}

// M18 revisit compatibility hooks (safe default pass-through).
bool M18RevisitRedirect(PPCRegister&) { return false; }
void M18TestWorldEnd(PPCRegister&) {}

// HD+ Sky / Combo hooks.
void ComboTimedCloseTest(PPCRegister&, PPCRegister&, PPCRegister&, PPCRegister&) {}

static inline uint8_t* R3hdMemBase() {
  auto* ks = rex::system::kernel_state();
  auto* mem = ks ? ks->memory() : nullptr;
  return mem ? mem->virtual_membase() : nullptr;
}
static inline uint32_t R3hdLoadBE32(const uint8_t* b, uint32_t a) {
  uint32_t v = 0;
  std::memcpy(&v, b + a, 4);
  return __builtin_bswap32(v);
}
static inline void R3hdStoreBE32(uint8_t* b, uint32_t a, uint32_t v) {
  v = __builtin_bswap32(v);
  std::memcpy(b + a, &v, 4);
}

static bool ComboPlayableLayout(const uint8_t* b) {
  const auto valid = [](uint32_t p) { return p >= 0x40000000u && p <= 0x41FFF000u && !(p & 3u); };
  if (R3hdLoadBE32(b, 0x40CD65D8u) != 2u || R3hdLoadBE32(b, 0x40CD65DCu) != 0x40CD6340u) return false;
  const uint32_t stdgame = R3hdLoadBE32(b, 0x40CD6344u), brain = R3hdLoadBE32(b, 0x40CD634Cu);
  if (!valid(stdgame) || R3hdLoadBE32(b, stdgame + 12u) != 0x40CD65D8u || !valid(brain)) return false;
  const uint32_t mind = R3hdLoadBE32(b, brain);
  if (!valid(mind)) return false;
  const uint32_t mem = R3hdLoadBE32(b, mind + 12u);
  if (!valid(mem) || R3hdLoadBE32(b, mem + 8u) != 0x40CDD5BCu) return false;
  const uint32_t model = R3hdLoadBE32(b, mem);
  if (!valid(model)) return false;
  const uint32_t vars = R3hdLoadBE32(b, model);
  if (!valid(vars) || R3hdLoadBE32(b, vars + 8u) != 325u) return false;
  const uint32_t infos = R3hdLoadBE32(b, vars + 4u);
  return valid(infos) && R3hdLoadBE32(b, infos + 24u * 16u) == 136u &&
         R3hdLoadBE32(b, infos + 25u * 16u) == 140u && R3hdLoadBE32(b, infos + 26u * 16u) == 144u &&
         R3hdLoadBE32(b, infos + 29u * 16u) == 322u && R3hdLoadBE32(b, infos + 36u * 16u) == 188u;
}

static bool ComboPlayableObject(const uint8_t* b, uint32_t object) {
  const uint32_t handle = R3hdLoadBE32(b, 0x8288D658u), count = R3hdLoadBE32(b, 0x829A3E18u);
  if (!handle || !count || count > 256u) return false;
  for (uint32_t i = 0; i < count; ++i) {
    const uint32_t entry = 0x82890598u + i * 16u;
    if (R3hdLoadBE32(b, entry) == handle) {
      const uint32_t payload = R3hdLoadBE32(b, entry + 8u);
      return payload >= 0x82800000u && payload <= 0x828FFFA0u &&
             !(payload & 3u) && object == payload + 16u;
    }
  }
  return false;
}

void ComboCountdownTest(PPCRegister& object) {
  static r3hd_live::Cached<bool> enabled;
  if (!enabled.Get([] { return r3hd_live::Env("R3HD_COMBO_CLOSE").text() == "delayed"; })) return;
  uint8_t* b = R3hdMemBase();
  if (!b || !ComboPlayableObject(b, object.u32) || !ComboPlayableLayout(b)) return;
  if (object.u32 < 0x82800000u || object.u32 > 0x82900000u ||
      R3hdLoadBE32(b, object.u32) != 0x8200FE2Cu || R3hdLoadBE32(b, object.u32 + 0x58u) != 1u ||
      b[0x40CDD6FEu] != 1u || R3hdLoadBE32(b, 0x8288D618u) != 2u) {
    return;
  }
  const uint32_t window = R3hdLoadBE32(b, 0x40CDD648u), start = R3hdLoadBE32(b, 0x40CDD64Cu);
  const uint32_t now = R3hdLoadBE32(b, 0x82C0628Cu), age = now - start;
  if (age >= window || window < 2000u || window > 6000u || window - age > 1000u) return;
  const float duration = static_cast<float>(window - age) / 1000.0f;
  const float reciprocal = 1.0f / duration;
  uint32_t dur_bits = 0, rec_bits = 0;
  std::memcpy(&dur_bits, &duration, 4);
  std::memcpy(&rec_bits, &reciprocal, 4);
  R3hdStoreBE32(b, 0x8288D5ACu, dur_bits);
  R3hdStoreBE32(b, 0x8288D5B0u, rec_bits);
  R3hdStoreBE32(b, 0x8288D614u, 0u);
  R3hdStoreBE32(b, 0x8288D618u, 3u);
}
void SkyClearTest(PPCRegister& r7) {
  static r3hd_live::Cached<bool> enabled;
  if (!enabled.Get([] { return r3hd_live::Env("R3HD_SKY_CLEAR").text() == "background"; })) {
    return;
  }
  auto* ks = rex::system::kernel_state();
  auto* mem = ks ? ks->memory() : nullptr;
  if (!mem) return;
  const uint8_t* base = mem->virtual_membase();
  char level[16] = {};
  std::memcpy(level, base + 0x82C06221u, 15);
  for (int i = 0; i < 15 && level[i]; ++i) {
    level[i] = static_cast<char>(std::tolower(static_cast<unsigned char>(level[i])));
  }
  if (std::strcmp(level, "wood_11") != 0 && std::strcmp(level, "swamp_60") != 0) {
    return;
  }
  uint32_t bg = 0;
  std::memcpy(&bg, base + 0x829A471Cu, 4);
  bg = __builtin_bswap32(bg);
  r7.u64 = bg;
}

// HUD toggle gates (HUD always visible by default on PS4).
void HudScoreGate(PPCRegister&) {}
void HudPlayerHealthGate(PPCRegister&) {}
void HudBossHealthGate(PPCRegister&) {}

// Native high-FPS hooks (PS4 targets locked 60 FPS original cadence).
void Native120StepFloor(PPCRegister&) {}
bool Native120SimGate() { return false; }
bool Native120TimerGate() { return false; }
void Native120PreRender() {}
void Native120PostRender() {}
bool Native120PostGpuGate() { return false; }
bool Native120HudUpdateGate() { return false; }
bool Native120MenuUpdateGate() { return false; }
bool Native120MenuAnimGate() { return false; }
bool Native120InputEdgeGate() { return false; }
void Native120RandSeedProbe(PPCRegister&) {}
void Native120SkelColorPre(PPCRegister&) {}
void Native120SkelShadowPre(PPCRegister&) {}

// 16:10 aspect hook (PS4 outputs standard 16:9 1080p/720p TV).
void Aspect1610ProjectionY(PPCRegister&) {}

// Subtitle background hooks (original presentation).
void SubtitleBgGameplayGate(PPCRegister&) {}
void SubtitleBgGameplayAlpha(PPCRegister&) {}
void SubtitleBgBinkGate(PPCRegister&) {}
void SubtitleBgBinkAlpha(PPCRegister&) {}

// Seamless audio loop hooks (G6-P218 / D-447): preserve each bank wave's declared
// XMA2 LoopBegin / LoopLength so loops and music chains skip the encoder lead-in/padding.
static std::atomic<uint32_t> g_seamless_banks{0};

static r3hd_seamless::Region SeamlessRegion(uint32_t return_address, uint32_t sound,
                                            uint32_t bytes, bool loop) {
  static std::once_flag logged;
  std::call_once(logged, [] {
    REXLOG_INFO("R3HD_SEAMLESS_LOOPS mode={}", r3hd_seamless::Enabled() ? "seamless" : "original");
  });
  if (!r3hd_seamless::Enabled()) return {};
  uint8_t* const base = R3hdMemBase();
  if (!base) return {};
  const auto region = r3hd_seamless::ForSubmission(base, return_address, sound, bytes, loop);
  if (!region.play_begin && g_seamless_banks == 1) {
    static std::atomic<uint32_t> skipped{0};
    if (skipped++ < 8) {
      REXLOG_WARN("R3HD_SEAMLESS_LOOPS original submission kept: caller={:08X} sound={:08X}",
                  return_address, sound);
    }
  } else if (region.play_begin) {
    static std::atomic<uint32_t> applied{0};
    if (applied++ < 4) {
      REXLOG_INFO("R3HD_SEAMLESS_LOOPS applied sound={:08X} begin={} len={} loop={}",
                  sound, region.play_begin, loop ? region.loop_length : region.play_length, loop);
    }
  }
  return region;
}

void SeamlessFormatLoopBegin(PPCRegister& r11, PPCRegister& r31) {
  const bool on = r3hd_seamless::Enabled();
  g_seamless_banks |= on ? 1u : 2u;
  uint8_t* const base = R3hdMemBase();
  if (on && base) {
    r11.u64 = r3hd_seamless::Be32(base + r31.u32 + r3hd_seamless::kRecordLoopBegin);
  }
}

void SeamlessFormatLoopLength(PPCRegister& r11, PPCRegister& r31) {
  uint8_t* const base = R3hdMemBase();
  if (r3hd_seamless::Enabled() && base) {
    r11.u64 = r3hd_seamless::Be32(base + r31.u32 + r3hd_seamless::kRecordLoopLength);
  }
}

void SeamlessFormatLoopCount(PPCRegister& r11) { r11.u64 = 0; }

void SeamlessPlayRegion(PPCRegister& r1, PPCRegister& r5, PPCRegister& r6, PPCRegister& r9,
                        PPCRegister& r11, PPCRegister& r12, PPCRegister& r30) {
  const uint32_t field = r11.u32 + 4u - r1.u32 - 0x50u;
  r9.u64 = 0;
  if (field != 0x0Cu && field != 0x10u) return;
  const auto region = SeamlessRegion(r12.u32, r30.u32, r5.u32, (r6.u32 & 0xFFu) != 0);
  r9.u64 = (field == 0x0Cu) ? region.play_begin : region.play_length;
}

void SeamlessLoopBegin(PPCRegister& r5, PPCRegister& r8, PPCRegister& r9, PPCRegister& r12,
                       PPCRegister& r30) {
  r9.u64 = SeamlessRegion(r12.u32, r30.u32, r5.u32, r8.u32 != 0).loop_begin;
}

void SeamlessLoopLength(PPCRegister& r5, PPCRegister& r8, PPCRegister& r9, PPCRegister& r12,
                        PPCRegister& r30) {
  r9.u64 = SeamlessRegion(r12.u32, r30.u32, r5.u32, r8.u32 != 0).loop_length;
}

// Inject "Controller-Lautsprecher" (EN: "Controller Speaker") directly into
// "Hilfe und Optionen -> Steuerung -> Erweiterte Optionen" (page 16, type 6, item 3).
// The game draws its own native "Ein" / "Aus" value from offset +568.
void SettingsMenuAddEntry() {
  auto* rt = rex::Runtime::instance();
  if (!rt || !rt->memory()) return;
  uint8_t* base = rt->memory()->virtual_membase();
  if (!base) return;
  auto load_be = [&](uint32_t addr) -> uint32_t {
    uint32_t v = 0;
    std::memcpy(&v, base + addr, 4);
    return (v >> 24) | ((v >> 8) & 0xFF00u) | ((v << 8) & 0xFF0000u) | (v << 24);
  };
  auto store_be = [&](uint32_t addr, uint32_t val) {
    const uint32_t be = (val >> 24) | ((val >> 8) & 0xFF00u) | ((val << 8) & 0xFF0000u) | (val << 24);
    std::memcpy(base + addr, &be, 4);
  };
  constexpr uint32_t kPages = 0x82BF8F40u, kPageBytes = 592u, kAdvPage = 16u;
  constexpr uint32_t kType = 4u, kItems = 58u, kItemBytes = 50u, kSkip = 558u, kToggle = 568u;
  constexpr uint32_t kVisible = 580u, kTotal = 584u;
  const uint32_t at = kPages + kAdvPage * kPageBytes;
  if (load_be(at + kType) != 6u || load_be(at + kTotal) != 3u) {
    REXLOG_WARN("[DS4-Menu] p=16 unexpected type={} tot={}, skipping inject",
                load_be(at + kType), load_be(at + kTotal));
    return;
  }
  rex::r3hd_ps4_padspk::LoadConfig();
  const bool on = rex::r3hd_ps4_padspk::IsEnabled();
  const bool de = rex::r3hd_ps4_trophies::IsGerman();
  const char* label = rex::r3hd_ps4_padspk::MenuItemLabel(de, on);
  std::memset(base + at + kItems + 3u * kItemBytes, 0, kItemBytes);
  std::strncpy(reinterpret_cast<char*>(base + at + kItems + 3u * kItemBytes), label, kItemBytes - 1);
  base[at + kSkip + 3u] = 0;                 // selectable
  base[at + kToggle + 3u] = on ? 1u : 0u;    // native "Ein" / "Aus" state
  store_be(at + kVisible, 4u);
  store_be(at + kTotal, 4u);
  REXLOG_INFO("[DS4-Menu] Injected p=16 item[3]='{}' state={}", label, on ? "An" : "Aus");

  // Compact Xbox Live "Bestenlisten" (Leaderboards) out of pause menu (p=10 item 4) &
  // title menu (p=27 item 5) so there is zero empty gap. Matching cursor remaps live in
  // r3hd_recomp.61.cpp (loc_821086BC) and r3hd_recomp.9.cpp (loc_82108E28).
  auto compact_remove = [&](uint32_t page, uint32_t idx) {
    const uint32_t pat = kPages + page * kPageBytes;
    const uint32_t tot = load_be(pat + kTotal);
    const uint32_t vis = load_be(pat + kVisible);
    if (idx >= tot || tot == 0) return;
    const uint32_t tail = tot - idx - 1u;
    if (tail > 0) {
      std::memmove(base + pat + kItems + idx * kItemBytes,
                   base + pat + kItems + (idx + 1u) * kItemBytes, tail * kItemBytes);
      std::memmove(base + pat + kSkip + idx, base + pat + kSkip + idx + 1u, tail);
    }
    std::memset(base + pat + kItems + (tot - 1u) * kItemBytes, 0, kItemBytes);
    base[pat + kSkip + (tot - 1u)] = 0;
    store_be(pat + kTotal, tot - 1u);
    store_be(pat + kVisible, vis > 0 ? vis - 1u : 0u);
  };
  compact_remove(10u, 4u);
  compact_remove(27u, 5u);
  REXLOG_INFO("[DS4-Menu] Compacted 'Bestenlisten' out of p=10 (now {}) and p=27 (now {})",
              load_be(kPages + 10u * kPageBytes + kTotal),
              load_be(kPages + 27u * kPageBytes + kTotal));
}
bool SettingsMenuActivate(PPCRegister&) { return false; }
void SettingsMenuHideSave(PPCRegister&, PPCRegister&) {}

// Clean PS4 exit / quit-menu handler (invoked from compacted p=10 / p=27 switches).
extern "C" void R3hdPs4LogMenuSelect(uint32_t, uint32_t) {}
extern "C" void R3hdPs4ExitToHome() {
  exit(0);
}

// Power-up swirl initializer & HD+ startup report.
void R3hdSwirlInitialize() {
  REXLOG_INFO("R3HD-PS4: hooks initialized (v2.0.0 Plume native Vulkan renderer, 60 FPS 1080p TV mode)");
  REXLOG_INFO(
      "R3HD-PS4 HD+: red={} lit_uv={} layers={} tex_orient={} beam={} lockon={} crown={} sky={} combo={} swirl={} seamless={} aa={} filter={}",
      r3hd_live::Peek("R3HD_RED_CORRECTION"),
      r3hd_live::Peek("R3HD_LIT_UV_SCROLL"),
      r3hd_live::Peek("R3HD_LAYER_COORDS"),
      r3hd_live::Peek("R3HD_TEXTURE_ORIENT"),
      r3hd_live::Peek("R3HD_BEAM_COLOR"),
      r3hd_live::Peek("R3HD_LOCKON_COLOR"),
      r3hd_live::Peek("R3HD_CROWN_CUTOUT"),
      r3hd_live::Peek("R3HD_SKY_CLEAR"),
      r3hd_live::Peek("R3HD_COMBO_CLOSE"),
      r3hd_live::Peek("R3HD_POWER_SWIRL"),
      r3hd_live::Peek("R3HD_SEAMLESS_LOOPS"),
      r3hd_live::Peek("R3HD_NATIVE_AA"),
      r3hd_live::Peek("R3HD_NATIVE_FILTERING"));
}

// Upstream HD+ power-up swirl helix hook (D-218).
extern "C" void __imp__sub_821E21B0(PPCContext&, uint8_t*);
extern "C" void sub_821E1CE8(PPCContext&, uint8_t*);
extern "C" void sub_8231A608(PPCContext&, uint8_t*);
extern "C" void sub_8231A6E0(PPCContext&, uint8_t*);
extern "C" void sub_821D1BE8(PPCContext&, uint8_t*);

extern "C" void sub_821E21B0(PPCContext& ctx, uint8_t* base) {
  __imp__sub_821E21B0(ctx, base);
  static r3hd_live::Cached<bool> swirl_on;
  if (!swirl_on.Get([] { return r3hd::swirl::Enabled(r3hd_live::Env("R3HD_POWER_SWIRL").c_str()); })) return;
  if (static_cast<uint32_t>(ctx.lr) != 0x821E8688u) return;
  const uint32_t old_sp = ctx.r1.u32;
  if (old_sp < 0x20000u || !r3hd::swirl::Owns(static_cast<uint32_t>(ctx.lr), R3hdLoadBE32(base, old_sp + 152u))) return;
  const uint32_t particle = R3hdLoadBE32(base, old_sp + 148u);
  if (particle < 0x82C21D80u || particle >= 0x82C21D80u + 800u * 132u ||
      (particle - 0x82C21D80u) % 132u ||
      !r3hd::swirl::Owns(static_cast<uint32_t>(ctx.lr), R3hdLoadBE32(base, old_sp + 152u), R3hdLoadBE32(base, particle))) {
    return;
  }
  r3hd::swirl::Quad q{};
  const uint32_t corners[] = {ctx.r27.u32, ctx.r26.u32, ctx.r25.u32, ctx.r24.u32};
  auto load_f = [&](uint32_t a) {
    uint32_t v = R3hdLoadBE32(base, a);
    float f = 0.0f;
    std::memcpy(&f, &v, 4);
    return f;
  };
  for (unsigned i = 0; i < 4; ++i)
    for (unsigned j = 0; j < 3; ++j) q[i][j] = load_f(corners[i] + 4u * j);
  r3hd::swirl::Basis basis{};
  if (!r3hd::swirl::MakeBasis(q, basis)) return;
  const uint32_t device = R3hdLoadBE32(base, 0x829A45D0u);
  const uint32_t color = R3hdLoadBE32(base, ctx.r31.u32 + 0x5A660u);
  PPCContext call = ctx;
  const uint32_t sp = old_sp - 16384u, saved = sp + 256u;
  call.r1.u64 = sp;
  R3hdStoreBE32(base, sp, old_sp);
  auto put_pt = [&](uint32_t a, const r3hd::swirl::Point& p) {
    for (unsigned i = 0; i < 3; ++i) {
      uint32_t v = 0;
      std::memcpy(&v, &p[i], 4);
      R3hdStoreBE32(base, a + 4u * i, v);
    }
  };
  put_pt(sp + 80u, basis.center);
  put_pt(sp + 96u, basis.x);
  put_pt(sp + 112u, basis.y);
  std::memcpy(base + saved, base + device + 1920u, 8192);
  call.r3.u64 = sp + 80u;
  call.r6.u64 = color;
  call.r7.u64 = sp + 96u;
  call.r8.u64 = sp + 112u;
  call.f1.f64 = 1.0;
  call.f2.f64 = 1.0;
  sub_821E1CE8(call, base);
  for (unsigned bank = 0; bank < 2; ++bank) {
    auto mask = r3hd::swirl::ChangedGroups(base + saved + bank * 4096u, base + device + 1920u + bank * 4096u);
    for (unsigned group = 0; group < 64; ++group) {
      const uint64_t bit = uint64_t(1) << (63 - group);
      if (!(mask & bit)) continue;
      call.r3.u64 = device;
      call.r4.u64 = group * 4u;
      call.r5.u64 = saved + bank * 4096u + group * 64u;
      call.r6.u64 = 4u;
      call.r7.u64 = bit;
      if (bank) sub_8231A6E0(call, base);
      else sub_8231A608(call, base);
    }
  }
  sub_821D1BE8(call, base);
}

extern "C" void __imp__sub_821C3538(PPCContext&, uint8_t*);
extern "C" void sub_821C3538(PPCContext& ctx, uint8_t* base) {
  __imp__sub_821C3538(ctx, base);
}

// v2.0.0 native renderer host bridges (standard 16:9 PS4 TV output).
extern "C" {
void R3HDAspectUpdateSurface(uint32_t, uint32_t) {}
float R3HDAspectProjectionYScale() { return 1.0f; }
float R3HDAspectWide() { return 1.0f; }
}
void R3hdUltrawideBefore823266E0(PPCContext&) {}
void R3hdUltrawideBefore823262C8(PPCContext&) {}
bool R3hdSkipNoSmoothingDraw() { return false; }
void Native120FastForward(bool) {}
