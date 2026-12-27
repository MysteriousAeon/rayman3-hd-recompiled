#include "m2_trace.h"
#include "r3hd_native120.h"
#include "r3hd_native120_skel.h"
#include <rex/logging.h>
#include <rex/m24_event_trace.h>
#include <rex/g6p195_scene_history.h>
#include <rex/g6p210_aspect.h>
#include "r3hd_subtitle_bg.h"
#include "r3hd_music_splice.h"
#include "r3hd_seamless_loops.h"
#include "r3hd_settings_menu.h"
#include "r3hd_aspect_cull.h"
#include <rex/hook.h>
#include <spdlog/sinks/base_sink.h>
#include <mutex>
#include <windows.h>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <cstdlib>
// M8: last-chance crash record. Optional so the M2..M6 build scripts keep working unchanged.
#if defined(_WIN32) && __has_include("m8_crash_report.h")
#include "m8_crash_report.h"
#define R3HD_M8_CRASH_REPORT 1
#endif
thread_local const char* m2_current_function = nullptr;
thread_local PPCContext* m2_current_context = nullptr;
static std::atomic<bool> entered{false};
static std::atomic<bool> bink_entered{false};
static thread_local bool object_trace = false;
static thread_local unsigned object_trace_count = 0;
// M11 (D-036): this runs at the entry of every translated function. The two stores keep the fault and crash
// records ("last entered function", guest lr / sp) and are all that a normal run needs. The M2 / M3 research
// probes below (string compares, strtoul and a probe table per call) took about three quarters of the title's
#if defined(_WIN32)  // main thread; they now run only with R3HD_M2_PROBES set, which m2_summarize.py / m3_summarize.py runs need.
static const bool m2_probes = std::getenv("R3HD_M2_PROBES") != nullptr;
void M2Enter(const char* name, PPCContext& ctx) {
  m2_current_function = name;
  m2_current_context = &ctx;
  if (!m2_probes) return;
  if (!std::strcmp(name, "__imp__sub_823E4AC8")) object_trace = true;
  if (object_trace && object_trace_count++ < 128)
    REXLOG_INFO("M2 object_call function={} sp={:08X} r31={:08X} lr={:08X}", name, ctx.r1.u32, ctx.r31.u32, unsigned(ctx.lr));
  if ((!std::strcmp(name, "__imp__xstart") || !std::strcmp(name, "xstart")) && !entered.exchange(true)) {
    REXLOG_INFO("M2 guest_entry_executed pc=820E13F8 lr={:08X} sp={:08X}", ctx.lr, ctx.r1.u32);
  }
  auto length = std::strlen(name);
  if (length >= 8) {
    auto address = std::strtoul(name + length - 8, nullptr, 16);
    if (address >= 0x8280C600 && address < 0x828225E4 && !bink_entered.exchange(true))
      REXLOG_INFO("M2 bink_code_entered function={:08X}", unsigned(address));
    // M3 shader-provenance / exception probes: entry counts only (first and power-of-two hits).
    static const uint32_t probes[] = {
        0x822019E0, 0x822065D8,              // reference *ShaderCache_xenon.bin names
        0x82204830,                          // references the .psh/.vsh/.hlsl source-name table
        0x822308E0, 0x822309F0,              // format "0x%016I64x.hlsl"
        0x82230A58, 0x82230C18,              // reference "ps_3_0" / "vs_3_0"
        0x82366910, 0x823681C0,              // D3DX compile front end (profiles, CompareBackEnds)
        0x823C2D08, 0x82550FF0,              // shader assembler profile check / ucode driver
        0x826B8650, 0x826B8A30,              // _CxxThrowException / C++ frame handler
        0x826BF880, 0x826CAB60,              // RtlUnwind wrappers (nonlocal/local unwind)
        0x8249E3C0};                         // XMACreateContext caller
    static std::atomic<unsigned long long> probe_counts[sizeof(probes) / sizeof(probes[0])];
    for (size_t i = 0; i < sizeof(probes) / sizeof(probes[0]); ++i) {
      if (address != probes[i]) continue;
      auto n = ++probe_counts[i];
      if ((n & (n - 1)) == 0)
        REXLOG_INFO("M3 probe function={:08X} count={} lr={:08X}", unsigned(address), n, unsigned(ctx.lr));
    }
  }
}
static LONG CALLBACK M2Fault(EXCEPTION_POINTERS* fault) {
  // An observational first-chance record, never consumes or changes an exception.
  thread_local bool in_m2_fault = false;
  if (in_m2_fault || !fault || !fault->ExceptionRecord) return EXCEPTION_CONTINUE_SEARCH;
  struct FaultGuard { bool& f; ~FaultGuard() { f = false; } } guard{in_m2_fault};
  in_m2_fault = true;
  auto* ctx = m2_current_context;
  char line[512];
  int n = std::snprintf(line, sizeof(line), "M2 exception code=%08lX host_pc=%p last_entered_function=%s lr=%08X indirect=%08X sp=%08X fault_address=%p\n",
    fault->ExceptionRecord->ExceptionCode, fault->ExceptionRecord->ExceptionAddress,
    m2_current_function ? m2_current_function : "host", ctx ? unsigned(ctx->lr) : 0,
    ctx ? ctx->last_indirect_target : 0, ctx ? ctx->r1.u32 : 0,
    fault->ExceptionRecord->NumberParameters >= 2 ? reinterpret_cast<void*>(fault->ExceptionRecord->ExceptionInformation[1]) : nullptr);
  FILE* file = std::fopen("m2_faults.log", "a");
  if (file) {
    if (n > 0) {
      const size_t len = static_cast<size_t>(n) < sizeof(line) ? static_cast<size_t>(n) : sizeof(line) - 1;
      std::fwrite(line, 1, len, file);
    }
    HMODULE fault_module = nullptr;
    char fault_path[MAX_PATH] = {};
    GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                      reinterpret_cast<LPCSTR>(fault->ExceptionRecord->ExceptionAddress), &fault_module);
    if (fault_module) GetModuleFileNameA(fault_module, fault_path, MAX_PATH);
    std::fprintf(file, "M2 exception_location module=%s offset=%llX\n", fault_path,
      static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(fault->ExceptionRecord->ExceptionAddress) - reinterpret_cast<uintptr_t>(fault_module)));
    void* frames[32];
    auto count = CaptureStackBackTrace(0, 32, frames, nullptr);
    for (unsigned i = 0; i < count; ++i) {
      HMODULE module = nullptr;
      char path[MAX_PATH] = {};
      GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                        reinterpret_cast<LPCSTR>(frames[i]), &module);
      if (module) GetModuleFileNameA(module, path, MAX_PATH);
      std::fprintf(file, "M2 stack %u module=%s offset=%llX\n", i, path,
                   static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(frames[i]) - reinterpret_cast<uintptr_t>(module)));
    }
    std::fclose(file);
  }
  return EXCEPTION_CONTINUE_SEARCH;
}
class M2FatalSink : public spdlog::sinks::base_sink<std::mutex> {
  void sink_it_(const spdlog::details::log_msg& msg) override {
    if (msg.level != spdlog::level::critical) return;
    EXCEPTION_RECORD record{};
    record.ExceptionCode = 0xDEADC0DE; // Observer record for a fatal log, not a raised exception.
    EXCEPTION_POINTERS pointers{&record, nullptr};
    M2Fault(&pointers);
  }
  void flush_() override {}
};
#ifdef R3HD_M8_CRASH_REPORT
static int M8Describe(char* out, int size) {
  // Runs on the faulting thread, so the observer's thread-local guest context is the relevant one.
  auto* ctx = m2_current_context;
  return std::snprintf(out, size, "last_entered_function=%s lr=%08X indirect=%08X sp=%08X\n",
                       m2_current_function ? m2_current_function : "host", ctx ? unsigned(ctx->lr) : 0,
                       ctx ? ctx->last_indirect_target : 0, ctx ? ctx->r1.u32 : 0);
}
#endif
void M2InstallEarlyCrashHandler() {
  static std::atomic<bool> early_installed{false};
  if (early_installed.exchange(true)) return;
  AddVectoredExceptionHandler(1, M2Fault);
#ifdef R3HD_M8_CRASH_REPORT
  m8crash::Install(M8Describe);
#endif
}
void M2InstallCrashHandler() {
  M2InstallEarlyCrashHandler();
  static std::atomic<bool> sink_installed{false};
  if (!sink_installed.exchange(true)) rex::AddSink(std::make_shared<M2FatalSink>());
}
static void M2Object(const char* site, PPCRegister& object, PPCRegister& result, PPCRegister& stack) {
  REXLOG_INFO("M2 object_site={} object={:08X} r3={:08X} sp={:08X}", site, object.u32, result.u32, stack.u32);
}
void M2ObjectCallA(PPCRegister& r31, PPCRegister& r3, PPCRegister& r1) { M2Object("823E4BE8", r31, r3, r1); }
void M2ObjectCallB(PPCRegister& r31, PPCRegister& r3, PPCRegister& r1) { M2Object("823E4BF0", r31, r3, r1); }
void M2ObjectRead(PPCRegister& r31, PPCRegister& r3, PPCRegister& r1) { M2Object("823E4BFC", r31, r3, r1); }
#endif
// M11 (D-037): the title's D3D library waits for the GPU's command-buffer position in a spin loop built from
// SMT-priority hint no-ops (0x82316B40, called in a loop from 0x8232A0A8). On the console that parks a hardware
// thread; here it kept one host core fully busy for the whole session. This hook runs at the top of each spin
// step. A wait that ends within a few hundred steps is left alone; a longer one sleeps the host thread for a
// fraction of a millisecond per step on a high-resolution timer. The guest loop, its exit condition and its
#if defined(_WIN32)  // timeout are untouched. R3HD_GPU_WAIT=spin restores the unmodified behaviour for comparison.
void M11GpuWaitStep(PPCRegister&) {
  static const bool spin = [] { const char* v = std::getenv("R3HD_GPU_WAIT"); return v && !std::strcmp(v, "spin"); }();
  if (spin) return;
  static const long long gap = [] { LARGE_INTEGER f; QueryPerformanceFrequency(&f); return f.QuadPart / 5000; }();
  static std::atomic<unsigned long long> sleeps{0};
  thread_local long long last = 0;
  thread_local unsigned streak = 0;
  thread_local HANDLE timer = nullptr;
  LARGE_INTEGER now;
  QueryPerformanceCounter(&now);
  // M24: observation only, when R3HD_M24_EVENTS is set: one record per finished wait that slept.
  thread_local long long m24_start = 0, m24_longest = 0;
  thread_local unsigned m24_sleeps = 0;
  if (now.QuadPart - last > gap) {  // more than 200 us since the previous step: a new wait
    if (m24_sleeps && m24ev::Enabled()) {
      const long long per_us = gap / 200;  // counter ticks per microsecond
      const unsigned long long longest = static_cast<unsigned long long>(m24_longest / per_us);
      m24ev::EventAt(m24ev::kGpuWait, m24_start, uint32_t((last - m24_start) / per_us),
                     (m24_sleeps > 0xFFFF ? 0xFFFFu : m24_sleeps) << 16 | uint32_t(longest > 0xFFFF ? 0xFFFF : longest));
    }
    streak = 0;
    m24_start = now.QuadPart;
    m24_sleeps = 0;
    m24_longest = 0;
  }
  last = now.QuadPart;
  if (++streak <= 256) return;
  const long long m24_before = now.QuadPart;
  if (!timer) timer = CreateWaitableTimerExW(nullptr, nullptr, 0x00000002 /* high resolution */, TIMER_ALL_ACCESS);
  if (timer) {
    LARGE_INTEGER due;
    due.QuadPart = -1000;  // 100 us; the system rounds it up to its timer resolution
    SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE);
    WaitForSingleObject(timer, 2);
  } else {
    SwitchToThread();
  }
  QueryPerformanceCounter(&now);
  last = now.QuadPart;
  ++m24_sleeps;
  if (now.QuadPart - m24_before > m24_longest) m24_longest = now.QuadPart - m24_before;
  auto n = ++sleeps;
  if ((n & (n - 1)) == 0) REXLOG_INFO("M11 gpu_wait mode=timed sleeps={}", n);
}
#endif
// M18 (D-047): guest-title compatibility correction for the end of revisit mode. Rationale, the decision table
// and the switch are in tools/m18_revisit.h; the hook sites are in config/rexglue/r3hd_compat.toml. This is
// the only place where the host changes what the title does, and R3HD_REVISIT=original turns it off.
#if __has_include("m18_revisit.h")
#include "m18_revisit.h"
#include "r3hd_hud_state.h"
#include <rex/ppc/func.h>
#include <rex/system/kernel_state.h>
REX_EXTERN(sub_82104BE0);
namespace {
constexpr uint32_t kM18Flag = 0x82876108, kM18OneShot = 0x82875F28, kM18RevWorld = 0x8287611C,
                   kM18IntWorld = 0x82876120, kM18EndOfGame = 0x82876130, kM18Backup = 0x82BF7440,
                   kM18ScoreWorld = 0x82836F68, kM18ScoreTable = 0x82BF7A00, kM18NameTable = 0x82837004;
uint8_t* M18Base() { return REX_KERNEL_MEMORY()->virtual_membase(); }
uint32_t M18Load(uint32_t address) {
  uint32_t v;
  std::memcpy(&v, M18Base() + address, 4);
  return _byteswap_ulong(v);
}
void M18Store(uint32_t address, uint32_t value) {
  value = _byteswap_ulong(value);
  std::memcpy(M18Base() + address, &value, 4);
}
// Copies a guest string of at most kNameLimit - 1 characters; false when it is longer.
bool M18String(uint32_t address, char* out, bool lower) {
  const char* p = reinterpret_cast<const char*>(M18Base() + address);
  for (std::size_t i = 0; i < m18::kNameLimit; ++i) {
    char c = p[i];
    if (lower && c >= 'A' && c <= 'Z') c = char(c - 'A' + 'a');
    out[i] = c;
    if (!c) return true;
  }
  out[m18::kNameLimit - 1] = 0;
  return false;
}
bool M18Original() {
  static const bool original = m18::OriginalSelected(std::getenv("R3HD_REVISIT"));
  return original;
}
}  // namespace

// At 82102E3C: the title is about to replace the requested level (its lower-case copy is at r1 + 0x50, the name
// it will request at r1 + 0x80) by "endgame". Returns true when the request must go ahead unreplaced.
bool M18RevisitRedirect(PPCRegister& r1) {
  char name[m18::kNameLimit], backup[m18::kNameLimit];
  const bool name_ok = M18String(r1.u32 + 0x50, name, false);
  const bool backup_ok = M18String(kM18Backup, backup, false);
  const uint32_t world = M18Load(kM18RevWorld), end_of_game = M18Load(kM18EndOfGame);
  auto action = m18::Action::kOriginal;
  if (!M18Original() && name_ok)
    action = m18::Decide({name, world, end_of_game, backup_ok ? backup : nullptr});
  const uint32_t interrupted = M18Load(kM18IntWorld);
  PPCContext* ctx = m2_current_context;
  if (action == m18::Action::kReturnToCampaign && (interrupted > 9 || !ctx)) action = m18::Action::kOriginal;
  REXLOG_INFO("M18 revisit redirect name={} revisited_world={} end_of_game={} backup={} mode={} action={}", name, world,
              end_of_game, backup_ok ? backup : "?", M18Original() ? "original" : "fixed", m18::Name(action));
  if (action == m18::Action::kOriginal) return false;
  if (action == m18::Action::kPass) return true;
  // The title's own transition back to the interrupted game (menu branch 82108518 .. 82108578), in its order:
  // clear the flag, let the title settle its score bookkeeping, restore the interrupted world's index and
  // running score, request the interrupted level.
  M18Store(kM18Flag, 0);
  const PPCContext saved = *ctx;
  sub_82104BE0(*ctx, M18Base());
  *ctx = saved;
  M18Store(kM18ScoreWorld, interrupted);
  M18Store(kM18RevWorld, 0);
  const uint32_t score = M18Load(kM18ScoreTable + 4 + interrupted * 8);
  M18Store(0x8287610C, score);
  M18Store(0x82876110, score);
  M18Store(0x82876128, score);
  std::memcpy(M18Base() + r1.u32 + 0x80, backup, std::strlen(backup) + 1);
  return true;
}

// At 82102CC4, hidden test runs only (R3HD_TEST_WORLD_END=1): in revisit mode, turn a request for the revisited
// world's own first level into the request its last level makes, by pointing r3 at the next world's name in the
// title's table. Reads guest memory, writes none.
void M18TestWorldEnd(PPCRegister& r3) {
  static const bool enabled = [] { const char* v = std::getenv("R3HD_TEST_WORLD_END"); return v && !std::strcmp(v, "1"); }();
  if (!enabled || M18Load(kM18Flag) != 1 || M18Load(kM18OneShot) != 0) return;
  const uint32_t world = M18Load(kM18RevWorld);
  char name[m18::kNameLimit];
  if (world < 1 || world > 8 || !M18String(r3.u32, name, true) || std::strcmp(name, m18::kFirstLevels[world - 1])) return;
  const uint32_t next = M18Load(kM18NameTable + 4 + world * 4);
  REXLOG_INFO("M18 test world_end revisited_world={} asked={} substituted={:08X}", world, name, next);
  r3.u64 = next;
}

// E-304: a bounded experiment, deliberately not a player setting. At 8219E9D4
// f13 holds vector2.y; changing that operand lets the original routine set its
// duration/reciprocal and run its own timed close. No command vector, scoring
// field, timer, handle or generated translation is written by this hook.
void ComboTimedCloseTest(PPCRegister& object, PPCRegister& command,
                         PPCRegister& duration, PPCRegister& scalar) {
  static const int mode = [] {
    const char* v = std::getenv("R3HD_TEST_COMBO_CLOSE");
    if (!std::getenv("R3HD_NONINTRUSIVE") || !v) return 0;
    if (!std::strcmp(v, "timed")) return 2;
    if (!std::strcmp(v, "observe")) return 1;
    if (!std::strcmp(v, "countdown")) return 3;
    if (!std::strcmp(v, "delayed-countdown")) return 4;
    return 0;
  }();
  if (!mode) return;
  // Scope the prototype and command log to the already verified nonzero fixture.
  // No assumptions about designer-buffer relocation in any other level.
  if (std::memcmp(M18Base() + 0x82C06221, "knaar_69\0", 9)) return;
  if (object.u32 < 0x82800000 || object.u32 > 0x82900000 ||
      M18Load(object.u32) != 0x8200FE2C) return;
  const auto selector = M18Load(object.u32 + 0x58);
  if (selector > 1 || command.u32 < 0x40000000 || command.u32 > 0x83000000) return;
  const auto action = M18Load(command.u32);
  const auto old_duration = duration.f64;
  const bool selected = mode == 2 && selector == 1 && action == 0x40000000 &&
      old_duration == -1.0 && scalar.f64 == 0.0 &&
      M18Base()[0x40CDD6FE] == 1;
  if (selected) duration.f64 = 6.0;
  REXLOG_INFO("ComboTest command selector={} action_bits={:08X} duration={} selected={} object={:08X} scalar={} state={} score={} bonus_bits={:08X} pending={}",
      selector, action, old_duration, selected, object.u32, scalar.f64,
      M18Load(0x8288D618), M18Load(0x40CDD678), M18Load(0x40CDD644),
      unsigned(M18Base()[0x40CDD6FE]));
}

// E-305 / Model B: use the remaining *gameplay* timer to initialize the
// existing Combo closing state, then leave interpolation to 8219F2C0. The
// native update-disable gate is before this site. The ordinary expiry command
// remains immediate, and original scoring open(-1) cancels/restarts the close.
// No polling thread, allocation, synthetic command or gameplay timer write.
// Explicit playable developer session only. The shared fix actor is present at
// these same addresses in intro_10, knaar_69 and swamp_81 scans. Fail closed if
// its live reciprocal link or designer-buffer identity differs; never guess a
// relocated buffer. Existing hidden experiments retain their original gates.
static bool ComboProfileEnabled() {
  static r3hd_live::Cached<bool> enabled;  // G6-P221 (D-450)
  return enabled.Get([] {
    const bool selected = r3hd_live::Env("R3HD_COMBO_CLOSE").text() == "delayed";
    REXLOG_INFO("ComboClose profile_mode={}", selected ? "delayed" : "original");
    return selected;
  });
}

static bool ComboPlayableTest() {
  static const bool selected = [] {
    const char* mode = std::getenv("R3HD_TEST_COMBO_CLOSE");
    const char* manual = std::getenv("R3HD_TEST_COMBO_PLAYTEST");
    return mode && !std::strcmp(mode, "delayed-countdown") && manual &&
        !std::strcmp(manual, "1");
  }();
  return ComboProfileEnabled() || selected;
}

static bool ComboPlayableLayout() {
  const auto valid = [](uint32_t p) { return p >= 0x40000000 && p <= 0x41FFF000 && !(p & 3); };
  if (M18Load(0x40CD65D8) != 2 || M18Load(0x40CD65DC) != 0x40CD6340) return false;
  const auto stdgame = M18Load(0x40CD6344), brain = M18Load(0x40CD634C);
  if (!valid(stdgame) || M18Load(stdgame + 12) != 0x40CD65D8 || !valid(brain)) return false;
  const auto mind = M18Load(brain);
  if (!valid(mind)) return false;
  const auto mem = M18Load(mind + 12);
  if (!valid(mem) || M18Load(mem + 8) != 0x40CDD5BC) return false;
  const auto model = M18Load(mem);
  if (!valid(model)) return false;
  const auto vars = M18Load(model);
  if (!valid(vars) || M18Load(vars + 8) != 325) return false;
  const auto infos = M18Load(vars + 4);
  return valid(infos) && M18Load(infos + 24 * 16) == 136 &&
      M18Load(infos + 25 * 16) == 140 && M18Load(infos + 26 * 16) == 144 &&
      M18Load(infos + 29 * 16) == 322 && M18Load(infos + 36 * 16) == 188;
}

// E-311: command10029 owns a handle, not a permanent heap address. Mirror
// 821ABC88's read-only handle lookup (16-byte records, payload+16). A real
// front-end -> intro_15 load recreates the Combo handle; the former fixed
// 828A3E98 address is reused before the human's first pickup.
static bool ComboPlayableObject(uint32_t object) {
  const uint32_t handle = M18Load(0x8288D658), count = M18Load(0x829A3E18);
  if (!handle || !count || count > 256) return false;
  for (uint32_t i = 0; i < count; ++i) {
    const uint32_t entry = 0x82890598 + i * 16;
    if (M18Load(entry) == handle) {
      const uint32_t payload = M18Load(entry + 8);
      return payload >= 0x82800000 && payload <= 0x828FFFA0 &&
          !(payload & 3) && object == payload + 16;
    }
  }
  return false;
}

static void ComboDiagnostic(uint32_t object, int enabled) {
  static const bool selected = [] {
    const char* v = std::getenv("R3HD_TEST_COMBO_CAPTURE");
    return v && !std::strcmp(v, "1");
  }();
  if (!selected || object < 0x82800000 || object > 0x828FFFA0 ||
      M18Load(object) != 0x8200FE2C || M18Load(object + 0x58) != 1) return;
  const auto now = M18Load(0x82C0628C), start = M18Load(0x40CDD64C);
  const auto window = M18Load(0x40CDD648), age = now - start;
  const auto state = M18Load(0x8288D618), pending = unsigned(M18Base()[0x40CDD6FE]);
  const bool binding = ComboPlayableObject(object), layout = ComboPlayableLayout();
  const unsigned rejected = (!enabled ? 1 : 0) | (!binding ? 2 : 0) | (!layout ? 4 : 0) |
      (pending != 1 ? 8 : 0) | (state != 2 ? 16 : 0) |
      (window < 2000 || window > 6000 ? 32 : 0) | (age >= window ? 64 : 0) |
      (age < window && window - age > 1000 ? 128 : 0);
  const uint32_t row[] = {object, start, window, state, pending, rejected, M18Load(0x40CDD678)};
  static uint32_t last[7] = {};
  if (!std::memcmp(last, row, sizeof(row))) return;
  std::memcpy(last, row, sizeof(row));
  REXLOG_INFO("ComboEligibility pc=8219F2D8 now={} object={:08X} handle={} start={} window={} age={} state={} pending={} rejected={} score={}",
      now, object, M18Load(0x8288D658), start, window, age, state, pending, rejected, row[6]);
}

void ComboCountdownTest(PPCRegister& object) {
  static r3hd_live::Cached<int> cached;
  const int enabled = cached.Get([] {
    const char* v = std::getenv("R3HD_TEST_COMBO_CLOSE");
    if (!v) return ComboProfileEnabled() ? 2 : 0;
    if ((!std::getenv("R3HD_NONINTRUSIVE") && !ComboPlayableTest()) || !v) return 0;
    if (!std::strcmp(v, "countdown")) return 1;
    if (!std::strcmp(v, "delayed-countdown")) return 2;
    return 0;
  });
  ComboDiagnostic(object.u32, enabled);
  if (!enabled) return;
  if (ComboPlayableTest() ? (!ComboPlayableObject(object.u32) || !ComboPlayableLayout()) :
      std::memcmp(M18Base() + 0x82C06221, "knaar_69\0", 9)) return;
  if (
      object.u32 < 0x82800000 || object.u32 > 0x82900000 ||
      M18Load(object.u32) != 0x8200FE2C || M18Load(object.u32 + 0x58) != 1 ||
      M18Base()[0x40CDD6FE] != 1 || M18Load(0x8288D618) != 2) return;
  const uint32_t window = M18Load(0x40CDD648), start = M18Load(0x40CDD64C);
  const uint32_t now = M18Load(0x82C0628C), age = now - start;
  // E-307: scoring after a long event preserves max(2000, remaining), then
  // refreshes start. Delayed mode must accept these game-owned intermediate
  // windows too. Keep the earlier full-window experiment's exact guard.
  if (age >= window || (enabled == 2 ? (window < 2000 || window > 6000)
                                    : (window != 2000 && window != 6000))) return;
  // E-306: leave the game-owned open state alone until the final second.
  // Scoring's original open/reset restores the row and refreshes start; the
  // same guard then waits for the refreshed deadline. No extra tracking state.
  if (enabled == 2 && window - age > 1000) return;
  const float duration = float(window - age) / 1000.0f, reciprocal = 1.0f / duration;
  uint32_t duration_bits, reciprocal_bits;
  std::memcpy(&duration_bits, &duration, sizeof(duration_bits));
  std::memcpy(&reciprocal_bits, &reciprocal, sizeof(reciprocal_bits));
  M18Store(0x8288D5AC, duration_bits);
  M18Store(0x8288D5B0, reciprocal_bits);
  M18Store(0x8288D614, 0);
  M18Store(0x8288D618, 3);
  REXLOG_INFO("{} begin now={} start={} window={} remaining={} duration={} object={:08X} score={} bonus_bits={:08X}",
      enabled == 2 ? "ComboDelayed" : "ComboCountdown",
      now, start, window, window - age, duration, object.u32,
      M18Load(0x40CDD678), M18Load(0x40CDD644));
}
// E-350 / D-153: hidden diagnostic only, not a player setting. At 821C354C, in the scene clear 821C3538 after its
// `li r7, 0` and before the D3D Clear call, r7 is the clear colour. With R3HD_NONINTRUSIVE and
// R3HD_TEST_SKY_CLEAR=background, r7 takes the D3DCOLOR the title stored for this frame at 829A471C (from the
// level's background light; 0 in a level without one, the same as the literal). R3HD_TEST_SKY_CLEAR=alternate
// switches between the two every 120 scene clears and logs each switch, so frames of one run show both with the
// same camera. Reads one guest word, writes none.
// E-351 / D-155, D-156: the correction. Without a test mode, R3HD_SKY_CLEAR=background (play.ps1 -SkyClear, registry
// sky_clear: Vanilla original, HD+ background) does the same, but only while the engine's
// current level name (82C06221, as in r3hd_ds_state.h) is wood_11 (Clearleaf Forest) or swamp_60 (Bog of Murk), the
// two levels compared with 2003 PC screenshots; every other level keeps the title's black. Also reads that name.
void SkyClearTest(PPCRegister& r7) {
  static r3hd_live::Cached<int> cached;  // G6-P221 (D-450)
  const int mode = cached.Get([] {
    const char* v = std::getenv("R3HD_TEST_SKY_CLEAR");
    const r3hd_live::Value live = r3hd_live::Env("R3HD_SKY_CLEAR");
    const char* p = live.c_str();
    int m = !std::getenv("R3HD_NONINTRUSIVE") || !v ? 0 : !std::strcmp(v, "background") ? 1
        : !std::strcmp(v, "alternate") ? 2 : 0;
    if (!m && p && !std::strcmp(p, "background")) m = 3;
    REXLOG_INFO("SkyClearTest mode={}", m == 1 ? "background" : m == 2 ? "alternate" : m == 3 ? "levels" : "original");
    return m;
  });
  if (!mode) return;
  if (mode == 2) {
    static uint64_t calls = 0;
    const bool on = (calls / 120) % 2 == 1;
    if (calls % 120 == 0) REXLOG_INFO("SkyClearTest alternate background={} call={}", on, calls);
    ++calls;
    if (!on) return;
  }
  if (mode == 3) {
    char level[m18::kNameLimit];
    M18String(0x82C06221, level, true);
    const bool on = !std::strcmp(level, "wood_11") || !std::strcmp(level, "swamp_60");
    static char last_level[m18::kNameLimit] = "";
    if (std::strcmp(level, last_level)) REXLOG_INFO("SkyClearTest level={} background={}", level, on);
    std::memcpy(last_level, level, sizeof level);
    if (!on) return;
  }
  static uint32_t last = 0xFFFFFFFF;
  const uint32_t colour = M18Load(0x829A471C);
  if (colour != last) REXLOG_INFO("SkyClearTest colour={:08X}", colour);
  last = colour;
  r7.u64 = colour;
}
// Issue #6 / D-301 & G6-P189: the opt-in F5 HUD toggle (registry hud_toggle, off by default; play.ps1
// -HudToggle f5 -> R3HD_HUD_TOGGLE). Gates three pure-draw entry comparisons:
// - Score / Combo (0x821A0158 in 0x821A0128, word 0x82837E9C, branch 0x821A015C -> 0x821A0584)
// - Player health bar (0x821E4F3C in 0x821E4F10, alpha word 0x82B38338, branch 0x821E4F4C -> 0x821E5C10)
// - Boss health bar (0x821E5C40 in 0x821E5C20, alpha word 0x82B3833C, branch 0x821E5C48 -> 0x821E65D8)
// While hidden only the temporary comparison register r11 becomes 0; all guest words, health calculations,
// scoring, timers, Combo updates (0x8219F2C0) and bar descriptor updates (0x821E4E58 / 0x821E4EB8) keep running.
// Off: each hook returns at once. Reads level name 82C06221, pause word 82875F2C and cinematic word 82876194.
static bool HudGateHidden(const char* component, uint32_t native_word, bool& previous) {
  char level[m18::kNameLimit];
  const bool named = M18String(0x82C06221, level, true);
  const bool ordinary = named && r3hd_hud::OrdinaryContext(level, M18Load(0x82875F2C), M18Load(0x82876194));
  r3hd_hud::state.Context(ordinary, named ? level : "");
  const bool hidden = r3hd_hud::state.Hidden();
  if (hidden != previous)
    REXLOG_INFO("R3HD hud_toggle component={} hidden={} native={:08X} level={}", component, hidden, native_word, level);
  previous = hidden;
  return hidden;
}
void HudScoreGate(PPCRegister& r11) {
  if (!r3hd_hud::Enabled()) return;
  static bool previous = false;
  if (HudGateHidden("score", r11.u32, previous)) r11.u64 = 0;
}
void HudPlayerHealthGate(PPCRegister& r11) {
  if (!r3hd_hud::Enabled()) return;
  static bool previous = false;
  if (HudGateHidden("player_health", r11.u32, previous)) r11.u64 = 0;
}
void HudBossHealthGate(PPCRegister& r11) {
  if (!r3hd_hud::Enabled()) return;
  static bool previous = false;
  if (HudGateHidden("boss_health", r11.u32, previous)) r11.u64 = 0;
}
// G6-P191: strictly opt-in native 120 FPS research prototype hooks (inert when R3HD_EXP_NATIVE_120 is off).
void Native120StepFloor(PPCRegister& f0) {
  if (r3hd_native120::GetMode() != r3hd_native120::Mode::kSimFloor) return;
  f0.f64 = 1000.0 / 120.0;
}
bool Native120SimGate() {
  if (r3hd_live::PresentEpoch() != r3hd_native120::InForce().epoch) {
    r3hd_native120::Controller().AdoptAtFrameStart(M18Base());
  }
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().OnSimGate(M18Base());
}
bool Native120TimerGate() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().OnTimerGate(M18Base());
}
// Read the pose the viewport is about to use, after native interpolation and
// before the render can replace the cutscene camera's global matrix.
static void RecordFrameGenScene(const uint8_t* base) {
  using namespace r3hd_native120;
  static thread_local PageCache pages;
  static thread_local char previous_level[32]{};
  static thread_local bool previous_paused = false;
  static thread_local uint32_t previous_cinema = 0;
  static thread_local uint32_t previous_camera = 0;
  static thread_local R3Matrix previous_pose{};
  static thread_local bool previous_pose_valid = false;
  constexpr uint32_t kCinematicCameraState = 0x82C06220 + 6996;

  if (!pages.Readable(base, kLevelNameAddr, 31) ||
      !pages.Readable(base, kPauseWordAddr, 4) ||
      !pages.Readable(base, kCinematicCameraState, 4)) return;
  char level[32]{};
  std::memcpy(level, base + kLevelNameAddr, 31);
  const bool paused = LoadBE32(base, kPauseWordAddr) != 0;
  const uint32_t cinema = LoadBE32(base, kCinematicCameraState) != 0;
  uint32_t reasons = 0;
  if (std::strcmp(level, previous_level) != 0) {
    pages.Clear();
    std::memcpy(previous_level, level, sizeof(level));
    reasons |= r3hd_fg::kSceneModeChange;
  }
  if (paused != previous_paused || cinema != previous_cinema) {
    reasons |= r3hd_fg::kSceneModeChange;
  }
  previous_paused = paused;
  previous_cinema = cinema;
  const auto read = [&](uint32_t addr) {
    return pages.Readable(base, addr, 4) ? LoadBE32(base, addr) : 0u;
  };
  const uint32_t camera = read(read(kViewportTablePtr));
  const uint32_t matrix = camera <= 0xFFFFFFDBu ? read(camera + 0x24) : 0;
  const bool pose_valid = pages.Readable(base, matrix, sizeof(R3Matrix));
  if (camera != previous_camera || pose_valid != previous_pose_valid) reasons |= r3hd_fg::kCameraChange;
  if (pose_valid) {
    R3Matrix pose;
    std::memcpy(pose.raw, base + matrix, sizeof(pose.raw));
    if (previous_pose_valid && !paused && camera == previous_camera) {
      bool snap = false;
      float distance;
      R3Matrix unused;
      InterpolateMidpoint(previous_pose, pose, unused, distance, snap);
      if (snap) reasons |= r3hd_fg::kCameraSnap;
    }
    previous_pose = pose;
  }
  previous_pose_valid = pose_valid;
  previous_camera = camera;
  R3HDFGRecordScene(reasons);
}

void Native120PreRender() {
  if (r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) {
    auto& ctrl = r3hd_native120::Controller();
    ctrl.OnPreRender(M18Base());
    if (!ctrl.IsOddFrame() && !ctrl.CanInterpThisFrame() && r3hd_native120::IsSkelProbeEnabled()) {
      r3hd_native120::GetSkelProbe().Reset();
    }
  }
  if (R3HDFGTrackScene()) RecordFrameGenScene(M18Base());
}
void Native120PostRender() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return;
  r3hd_native120::Controller().OnPostRender(M18Base());
}
bool Native120PostGpuGate() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().OnPostGpuGate(M18Base());
}
bool Native120HudUpdateGate() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().IsOddFrame();
}
bool Native120MenuUpdateGate() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().IsOddFrame();
}
bool Native120MenuAnimGate() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().IsOddFrame();
}
bool Native120InputEdgeGate() {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return false;
  return r3hd_native120::Controller().IsOddFrame();
}
void Native120RandSeedProbe(PPCRegister& r3) {
  if (!r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode())) return;
  r3hd_native120::Controller().OnRandCall(r3.u32);
}
void Native120SkelColorPre(PPCRegister& r30) {
  if (!r3hd_native120::IsSkelProbeEnabled()) return;
  auto& ctrl = r3hd_native120::Controller();
  r3hd_native120::GetSkelProbe().OnUpload(
      M18Base(), r30.u32, 0, ctrl.IsRenderOnlyPhase(), ctrl.CurrentAlpha(),
      ctrl.TargetFps(), ctrl.CanInterpThisFrame());
}
void Native120SkelShadowPre(PPCRegister& r29) {
  if (!r3hd_native120::IsSkelProbeEnabled()) return;
  auto& ctrl = r3hd_native120::Controller();
  r3hd_native120::GetSkelProbe().OnUpload(
      M18Base(), r29.u32, 1, ctrl.IsRenderOnlyPhase(), ctrl.CurrentAlpha(),
      ctrl.TargetFps(), ctrl.CanInterpThisFrame());
}
static r3hd_aspect_cull::ViewShape g_view_shape;
void Aspect1610ProjectionY(PPCRegister& f7) {
  const float scale = g_view_shape.Build(R3HDAspectProjectionYScale());
  if (scale != 1.0f) {
    f7.f64 = double(float(f7.f64 * double(scale)));
  }
}
// Banks loaded so far with the option on (bit 0) and off (bit 1).
static std::atomic<uint32_t> g_seamless_banks{0};
// G6-P218 (D-447): the buffer sub_82173500 builds at r1 + 0x50 gets the region its wave declares.
static r3hd_seamless::Region SeamlessRegion(uint32_t return_address, uint32_t sound, uint32_t bytes, bool loop) {
  static std::once_flag logged;
  std::call_once(logged, [] { REXLOG_INFO("R3HD_SEAMLESS_LOOPS mode={}", r3hd_seamless::Enabled() ? "seamless" : "original"); });
  const auto region = r3hd_seamless::ForSubmission(M18Base(), return_address, sound, bytes, loop);
  if (!region.play_begin && g_seamless_banks == 1) {  // every bank so far was loaded with the option on
    static std::atomic<uint32_t> skipped{0};
    if (skipped++ < 8) REXLOG_WARN("R3HD_SEAMLESS_LOOPS original submission kept: caller={:08X} sound={:08X}", return_address, sound);
  }
  return region;
}
// The loader sub_82173DC8 stores r11 = 0 for these fields of the format it builds; r31 = the bank's record.
void SeamlessFormatLoopBegin(PPCRegister& r11, PPCRegister& r31) {
  const bool on = r3hd_seamless::Enabled();
  g_seamless_banks |= on ? 1 : 2;
  if (on) r11.u64 = r3hd_seamless::Be32(M18Base() + r31.u32 + r3hd_seamless::kRecordLoopBegin);
}
void SeamlessFormatLoopLength(PPCRegister& r11, PPCRegister& r31) {
  if (r3hd_seamless::Enabled()) r11.u64 = r3hd_seamless::Be32(M18Base() + r31.u32 + r3hd_seamless::kRecordLoopLength);
}
void SeamlessFormatLoopCount(PPCRegister& r11) { r11.u64 = 0; }
// `stwu r9, 4(r11)` clears the structure word by word; r6 = loop flag, r5 = bytes.
void SeamlessPlayRegion(PPCRegister& r1, PPCRegister& r5, PPCRegister& r6, PPCRegister& r9, PPCRegister& r11,
                        PPCRegister& r12, PPCRegister& r30) {
  const uint32_t field = r11.u32 + 4 - r1.u32 - 0x50;
  r9.u64 = 0;
  if (field != 0x0C && field != 0x10) return;
  const auto region = SeamlessRegion(r12.u32, r30.u32, r5.u32, (r6.u32 & 0xFF) != 0);
  // G6-P228 (D-457): a segment that follows another starts a little earlier; the decoder makes that part silent.
  const uint32_t head = region.play_length ? r3hd_music_splice::StartHead(r30.u32) : 0;
  r9.u64 = field == 0x0C ? region.play_begin - head : region.play_length + head;
}
// `stw r9, 0x64(r1)` and `stw r9, 0x68(r1)`; r8 = loop flag.
void SeamlessLoopBegin(PPCRegister& r5, PPCRegister& r8, PPCRegister& r9, PPCRegister& r12, PPCRegister& r30) {
  r9.u64 = SeamlessRegion(r12.u32, r30.u32, r5.u32, r8.u32 != 0).loop_begin;
}
void SeamlessLoopLength(PPCRegister& r5, PPCRegister& r8, PPCRegister& r9, PPCRegister& r12, PPCRegister& r30) {
  r9.u64 = SeamlessRegion(r12.u32, r30.u32, r5.u32, r8.u32 != 0).loop_length;
}
// 16:10: widen the culling planes to match (r3hd_aspect_cull.h). A whole-function hook rather than a [[midasm_hook]],
// so the translated code and its pinned digest stay the same.
REX_EXTERN(__imp__sub_821C0DC0);
REX_HOOK_RAW(sub_821C0DC0) {
  const uint32_t camera = ctx.r5.u32;
  __imp__sub_821C0DC0(ctx, base);
  const float scale = g_view_shape.InUse();  // the projection hook ran inside the call for every perspective camera
  if (scale == 1.0f || !camera || !r3hd_aspect_cull::WidenCameraPlanes(base + camera, scale)) return;
  static std::once_flag logged;
  std::call_once(logged, [scale] { REXLOG_INFO("R3HD aspect culling planes widened y_scale={:.3f}", scale); });
}
// The title sets up a view again only when its field of view or its bars change (sub_8211DAA8, sub_82110270). When the
// picture changes shape while the camera holds still (another window size, full screen, the end of a movie), projection
// and planes would keep the old shape. sub_82110468 is the title's own "set up every active view with its camera", which
// it also runs on every level load; it runs once per change, at the start of the camera update of a frame (E-740).
REX_EXTERN(__imp__sub_8211DAA8);
REX_EXTERN(sub_82110468);
REX_HOOK_RAW(sub_8211DAA8) {
  const float scale = R3HDAspectProjectionYScale();
  if (g_view_shape.NeedsSetUp(scale)) {
    const PPCContext saved = ctx;
    sub_82110468(ctx, base);
    const auto fpscr = ctx.fpscr;  // mirrors the host's rounding and flush mode, so it is not put back
    ctx = saved;
    ctx.fpscr = fpscr;
    REXLOG_INFO("R3HD aspect views set up again y_scale={:.3f}", scale);
  }
  __imp__sub_8211DAA8(ctx, base);
}
// Signs, particles and the other 2D parts of a picture (r3 = viewport). sub_82196290 moves them, ends the old ones and
// draws, sub_821947E0 only draws. Native120HudUpdateGate leaves the first one out of the main picture of a render-only
// frame, but the title also calls it for the picture in a reflecting floor, before the main picture. There it ended
// everything that lives for one step of the simulation: the ring around the target flickered above 60 FPS.
REX_EXTERN(__imp__sub_82196290);
REX_EXTERN(sub_821947E0);
REX_HOOK_RAW(sub_82196290) {
  if (r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode()) && r3hd_native120::Controller().IsRenderOnlyPhase()) {
    sub_821947E0(ctx, base);
    return;
  }
  __imp__sub_82196290(ctx, base);
}
// Particles and signs such as the ring around the target (r3 = entry). Drawing one changes it: a sign (type 17), which the
// title makes anew in every step of the simulation, is used up by its first draw, others move or fade a little. Above
// 60 FPS a sign was therefore seen in one frame per step only and flickered. In a render-only frame the draw takes a used
// sign once more, and leaves every entry as it was. Used entries of other types stay out: they have ended or are not in view.
REX_EXTERN(__imp__sub_8218C338);
REX_HOOK_RAW(sub_8218C338) {
  constexpr uint32_t kEntries = 0x82C21D80, kCount = 800, kSize = 132, kUsed = 0x01000000, kSign = 17;
  const uint32_t index = ctx.r3.u32;
  if (index >= kCount || !r3hd_native120::IsDecoupledMode(r3hd_native120::GetMode()) ||
      !r3hd_native120::Controller().IsRenderOnlyPhase()) {
    __imp__sub_8218C338(ctx, base);
    return;
  }
  uint8_t* entry = base + kEntries + index * kSize;
  uint8_t before[kSize];
  std::memcpy(before, entry, kSize);
  const uint32_t word = r3hd_native120::LoadBE32(before, 0);
  if ((word & 0xFF) == kSign) r3hd_native120::StoreBE32(entry, 0, word & ~kUsed);
  __imp__sub_8218C338(ctx, base);
  std::memcpy(entry, before, kSize);
}
static r3hd_subbg::Mode SubtitleBgModeOnce() {
  const auto mode = r3hd_subbg::ActiveMode();
  static std::once_flag logged;
  std::call_once(logged, [mode] {
    REXLOG_INFO("R3HD_SUBBG mode={}", r3hd_subbg::ModeName(mode));
  });
  return mode;
}
void SubtitleBgGameplayGate(PPCRegister& r11) {
  if (r3hd_subbg::ShouldSkipBackground(SubtitleBgModeOnce())) r11.u64 = 0;
}
void SubtitleBgGameplayAlpha(PPCRegister& f1) {
  const auto mode = SubtitleBgModeOnce();
  if (mode == r3hd_subbg::Mode::kSubtle) {
    f1.f64 = double(r3hd_subbg::ApplyAlpha(mode, float(f1.f64)));
  }
}
void SubtitleBgBinkGate(PPCRegister& r3) {
  if (r3hd_subbg::ShouldSkipBackground(SubtitleBgModeOnce())) r3.u64 = 0;
}
void SubtitleBgBinkAlpha(PPCRegister& f1) {
  const auto mode = SubtitleBgModeOnce();
  if (mode == r3hd_subbg::Mode::kSubtle) {
    f1.f64 = double(r3hd_subbg::ApplyAlpha(mode, float(f1.f64)));
  }
}
// G6-P227 (D-453): the Help & Options entry of the settings page. The label and its place: r3hd_settings_menu.h.
static bool settings_menu_added = false;  // the guest's main thread only
static r3hd_settings_menu::Place settings_menu_place = r3hd_settings_menu::Place::kOff;
struct SettingsMenuGuest {
  uint32_t Load(uint32_t a) { return M18Load(a); }
  void Store(uint32_t a, uint32_t v) { M18Store(a, v); }
  uint8_t* At(uint32_t a) { return M18Base() + a; }
};
void SettingsMenuAddEntry() {
  const auto place = r3hd_settings_menu::PlaceFrom(std::getenv("R3HD_SETTINGS_MENU"));
  if (place == r3hd_settings_menu::Place::kOff) {
    REXLOG_INFO("R3HD settings_menu=off");
    return;
  }
  const char* refused = r3hd_settings_menu::AddEntry(SettingsMenuGuest{}, place);
  settings_menu_added = !refused;
  settings_menu_place = place;
  REXLOG_INFO("R3HD settings_menu={} place={}", refused ? refused : "added",
              place == r3hd_settings_menu::Place::kTop ? "top" : "last");
}
// 0x8210906C, the A handler of the page type: the entry opens the host page; any other item is given the title's own
// number, so its switch does what it did before the entry moved (D-454).
bool SettingsMenuActivate(PPCRegister& r11) {
  if (!settings_menu_added || !r3hd_settings_menu::OnHelpPage(SettingsMenuGuest{})) return false;
  const uint32_t original = r3hd_settings_menu::OriginalItem(settings_menu_place, r11.u32);
  if (original != r3hd_settings_menu::kNone) {
    r11.u64 = original;
    return false;
  }
  const bool asked = r3hd_settings_menu::opener.Call();
  REXLOG_INFO("R3HD settings_menu=chosen asked={}", asked);
  return true;
}
// 0x82106E44, `stbx r8, r6, r7` in sub_82106E20: r7 is the address of Save Options' skip byte less the page offset, r11
// the cursor it then compares with Save Options' number. Both follow the item's new place; registers only (D-454).
void SettingsMenuHideSave(PPCRegister& r7, PPCRegister& r11) {
  if (!settings_menu_added || settings_menu_place != r3hd_settings_menu::Place::kTop) return;
  const uint32_t shown = r3hd_settings_menu::ShownItem(settings_menu_place, r3hd_settings_menu::kSaveOptions);
  r7.u64 = r7.u32 + (shown - r3hd_settings_menu::kSaveOptions);
  // The title compares whatever page's cursor is current; only Help & Options' own cursor is renumbered.
  if (r3hd_settings_menu::OnHelpPage(SettingsMenuGuest{})) {
    const uint32_t original = r3hd_settings_menu::OriginalItem(settings_menu_place, r11.u32);
    r11.u64 = original == r3hd_settings_menu::kNone ? r3hd_settings_menu::kTitleItems : original;
  }
}
#endif
#if !defined(_WIN32)
// Linux (LM-1): the Windows vectored exception handler, the fatal-log fault record, the M8 crash report and the
// timer-based GPU wait are Windows-only and unavailable here. Everything the generated code calls stays available.
// Signal ownership is the SDK's: no signal handler is installed by this file. Bodies mirror the Windows ones above.
static const bool m2_probes = std::getenv("R3HD_M2_PROBES") != nullptr;
void M2Enter(const char* name, PPCContext& ctx) {
  m2_current_function = name;
  m2_current_context = &ctx;
  if (!m2_probes) return;
  if (!std::strcmp(name, "__imp__sub_823E4AC8")) object_trace = true;
  if (object_trace && object_trace_count++ < 128)
    REXLOG_INFO("M2 object_call function={} sp={:08X} r31={:08X} lr={:08X}", name, ctx.r1.u32, ctx.r31.u32, unsigned(ctx.lr));
  if ((!std::strcmp(name, "__imp__xstart") || !std::strcmp(name, "xstart")) && !entered.exchange(true)) {
    REXLOG_INFO("M2 guest_entry_executed pc=820E13F8 lr={:08X} sp={:08X}", ctx.lr, ctx.r1.u32);
  }
  auto length = std::strlen(name);
  if (length >= 8) {
    auto address = std::strtoul(name + length - 8, nullptr, 16);
    if (address >= 0x8280C600 && address < 0x828225E4 && !bink_entered.exchange(true))
      REXLOG_INFO("M2 bink_code_entered function={:08X}", unsigned(address));
    static const uint32_t probes[] = {
        0x822019E0, 0x822065D8, 0x82204830, 0x822308E0, 0x822309F0, 0x82230A58, 0x82230C18, 0x82366910,
        0x823681C0, 0x823C2D08, 0x82550FF0, 0x826B8650, 0x826B8A30, 0x826BF880, 0x826CAB60, 0x8249E3C0};
    static std::atomic<unsigned long long> probe_counts[sizeof(probes) / sizeof(probes[0])];
    for (size_t i = 0; i < sizeof(probes) / sizeof(probes[0]); ++i) {
      if (address != probes[i]) continue;
      auto n = ++probe_counts[i];
      if ((n & (n - 1)) == 0)
        REXLOG_INFO("M3 probe function={:08X} count={} lr={:08X}", unsigned(address), n, unsigned(ctx.lr));
    }
  }
}
void M2InstallEarlyCrashHandler() {}
void M2InstallCrashHandler() {
  REXLOG_INFO("M2 crash_report unavailable on Linux: the vectored exception handler and the M8 crash report are Windows-only");
}
static void M2Object(const char* site, PPCRegister& object, PPCRegister& result, PPCRegister& stack) {
  REXLOG_INFO("M2 object_site={} object={:08X} r3={:08X} sp={:08X}", site, object.u32, result.u32, stack.u32);
}
void M2ObjectCallA(PPCRegister& r31, PPCRegister& r3, PPCRegister& r1) { M2Object("823E4BE8", r31, r3, r1); }
void M2ObjectCallB(PPCRegister& r31, PPCRegister& r3, PPCRegister& r1) { M2Object("823E4BF0", r31, r3, r1); }
void M2ObjectRead(PPCRegister& r31, PPCRegister& r3, PPCRegister& r1) { M2Object("823E4BFC", r31, r3, r1); }
void M11GpuWaitStep(PPCRegister&) {
  // G6-P206 (D-433): POSIX counterpart of D-037 timed GPU wait sleep (R3HD_GPU_WAIT=spin restores unmodified spin).
  static const bool spin = [] { const char* v = std::getenv("R3HD_GPU_WAIT"); return v && !std::strcmp(v, "spin"); }();
  if (spin) return;
  static std::atomic<unsigned long long> sleeps{0};
  thread_local long long last_ns = 0;
  thread_local unsigned streak = 0;
  timespec ts{};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  const long long now_ns = static_cast<long long>(ts.tv_sec) * 1000000000ll + static_cast<long long>(ts.tv_nsec);
  if (now_ns - last_ns > 200000ll) streak = 0;
  last_ns = now_ns;
  if (++streak <= 256) return;
  timespec req{0, 100000L};  // 100 us
  clock_nanosleep(CLOCK_MONOTONIC, 0, &req, nullptr);
  clock_gettime(CLOCK_MONOTONIC, &ts);
  last_ns = static_cast<long long>(ts.tv_sec) * 1000000000ll + static_cast<long long>(ts.tv_nsec);
  auto n = ++sleeps;
  if ((n & (n - 1)) == 0) REXLOG_INFO("M11 gpu_wait mode=timed sleeps={}", n);
}
#endif
