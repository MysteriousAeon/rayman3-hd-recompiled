// Runs every translated function with made-up registers and memory; writes one record for each (function, seed).
//   guestdiff OUT FIRST LAST SEEDS        records
//   guestdiff dump INDEX SEED             the whole end state as text, to look at one difference
#include "r3hd_pch.h"

#include <cfenv>
#include <csetjmp>
#include <csignal>
#include <cstdio>
#include <vector>

struct Entry { uint32_t address; PPCFunc* function; };
extern const Entry kFunctions[];
extern const size_t kFunctionCount;

namespace gd {
uint8_t* arena; static uint8_t* pristine;
uint8_t touched[kLines + 2]; uint32_t list[kLines + 2], count; int fuel; uint32_t clock;
static jmp_buf out; static uint32_t calls;
void Stop(int why) { longjmp(out, why); }
static void OnTrap(int) { longjmp(out, 7); }  // a guest `tw` that fires is __builtin_trap: SIGILL on x86, SIGTRAP on ARM
static uint64_t Mix(uint64_t x) {
  x += 0x9E3779B97F4A7C15ull; x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
  x = (x ^ (x >> 27)) * 0x94D049BB133111EBull; return x ^ (x >> 31);
}
// An unknown callee and a kernel call both count as "returned a made-up value"; volatile registers get new contents.
void Indirect(PPCContext& ctx, uint32_t target) {
  Fuel(); ++calls;
  uint64_t v = Mix(target * 31ull + calls);
  ctx.r3.u64 = (v & 7) ? uint32_t(v >> 8) & 0xFFFFF0 : v & 1; ctx.f1.f64 = double(int32_t(v >> 32)) / 65536.0;
}
void Trap(PPCContext&, uint32_t) { Fuel(); }
}  // namespace gd
extern "C" void GdImport(PPCContext& ctx, uint32_t id) { gd::Indirect(ctx, 0xF0000000u + id); }

using namespace gd;
static uint32_t Word(uint64_t r) {  // plausible guest data: coordinates, small numbers, pointers, a few hard cases
  switch (r % 16) {
    case 0: case 1: case 2: case 3: case 4: case 5: {
      float f = float(int32_t(uint32_t(r >> 32))) / 2097152.0f; uint32_t b; std::memcpy(&b, &f, 4); return b; }
    case 6: { float f = float(int32_t(uint32_t(r >> 32))) * 4.656612873e-10f; uint32_t b; std::memcpy(&b, &f, 4); return b; }
    case 7: case 8: return uint32_t(r >> 32) & 0xFF;
    case 9: return uint32_t(r >> 32) & 0xFFFF;
    case 10: case 11: case 12: return 0x40000000u | (uint32_t(r >> 32) & (kMask & ~3u));
    case 13: return 0;
    case 14: return uint32_t(r >> 32);
    default: { static const uint32_t hard[] = {0x80000000u, 0x3F800000u, 0xFFFFFFFFu, 0x7FFFFFFFu, 0x00000001u,
               0x4F000000u, 0xCF000000u, 0x7F7FFFFFu, 0x00800000u, 0x007FFFFFu, 0x7F800000u, 0xBF800000u, 0x4EFFFFFFu, 0x2B8CBCCCu, 0x3EFFFFFFu, 0x5F000000u};
               return hard[(r >> 40) & 15]; }
  }
}
// used: fuel, plus bit 31 when the run met a NaN (an invalid operation, or a NaN in a floating register). Which NaN comes
// out is where processors differ by design; the console makes a positive one, like ARM, and x86 a negative one.
struct Record { uint64_t exact, canon; uint32_t why, used; };
static bool AnyNan(const PPCContext& ctx) {
  const PPCRegister* f = &ctx.f0; for (int i = 0; i < 32; ++i) if (f[i].f64 != f[i].f64) return true;
  return false;
}
static uint64_t CanonF64(uint64_t v) { return (v & 0x7FF0000000000000ull) == 0x7FF0000000000000ull && (v & 0xFFFFFFFFFFFFFull) ? 0x7FF8000000000000ull : v; }
static uint32_t CanonF32(uint32_t v) { return (v & 0x7F800000u) == 0x7F800000u && (v & 0x7FFFFFu) ? 0x7FC00000u : v; }
static uint64_t CanonWords(uint64_t v) { return (uint64_t(CanonF32(uint32_t(v >> 32))) << 32) | CanonF32(uint32_t(v)); }

static Record Run(size_t index, uint32_t seed, bool dump) {
  static PPCContext ctx, start;
  uint64_t s = Mix(index * 1000003ull + seed);
  std::memset((void*)&ctx, 0, sizeof ctx);
  ctx.msr = 0x200A000;
  auto next = [&] { return s = Mix(s); };
  PPCRegister* r = &ctx.r3; for (int i = 0; i < 32; ++i) r[i].u64 = Word(next());
  for (PPCRegister* a : {&ctx.r3, &ctx.r4, &ctx.r5, &ctx.r6}) if (next() % 4) a->u64 = 0x40000000u | (next() & 0xFFFFF0);
  ctx.r1.u64 = 0x70800000u; ctx.lr = 0x82000000u; ctx.ctr.u64 = next() % 40;
  PPCRegister* f = &ctx.f0; for (int i = 0; i < 32; ++i) {
    uint32_t w = Word(next()); float x; std::memcpy(&x, &w, 4); f[i].f64 = x; }
  PPCVRegister* v = &ctx.v0; for (int i = 0; i < 128; ++i) for (int k = 0; k < 4; ++k) v[i].u32[k] = Word(next());
  ctx.fpscr.InitHost(); ctx.fpscr.disableFlushModeUnconditional(); ctx.fpscr.storeFromGuest(0);
  start = ctx; bool nan = AnyNan(ctx); std::feclearexcept(FE_ALL_EXCEPT);
  count = 0; fuel = 4000; gd::clock = 1000; calls = 0;
  int why = setjmp(out);
  if (!why) kFunctions[index].function(ctx, arena);
  nan |= std::fetestexcept(FE_INVALID) != 0 || AnyNan(ctx);
  uint32_t mode = ctx.fpscr.loadFromHost();
  ctx.fpscr.disableFlushModeUnconditional(); ctx.fpscr.storeFromGuest(0);
  uint64_t e = 1, c = 1;
  auto add = [&](uint64_t x, uint64_t y) { e = Mix(e ^ x); c = Mix(c ^ y); };
  for (int i = 0; i < 32; ++i) add(r[i].u64, r[i].u64);
  for (int i = 0; i < 32; ++i) add(f[i].u64, CanonF64(f[i].u64));
  for (int i = 0; i < 128; ++i) for (int k = 0; k < 2; ++k) add(v[i].u64[k], CanonWords(v[i].u64[k]));
  PPCCRRegister* cr = &ctx.cr0; uint64_t bits = 0;
  for (int i = 0; i < 8; ++i) bits = bits * 16 + (cr[i].raw() & 15);
  add(bits, bits); add(ctx.lr, ctx.lr); add(ctx.ctr.u64, ctx.ctr.u64);
  add(ctx.xer.ca | ctx.xer.ov << 1 | ctx.xer.so << 2 | mode << 4 | ctx.vscr_sat << 8, ctx.xer.ca | ctx.xer.ov << 1 | ctx.xer.so << 2 | mode << 4 | ctx.vscr_sat << 8);
  uint64_t me = 0, mc = 0;
  for (uint32_t i = 0; i < count; ++i) {
    uint32_t line = list[i]; uint64_t he = line, hc = line;
    for (uint32_t k = 0; k < kLine; k += 8) {
      uint64_t x; std::memcpy(&x, arena + line * kLine + k, 8); he = Mix(he ^ x); hc = Mix(hc ^ CanonWords(__builtin_bswap64(x)));
      if (dump) { uint64_t o; std::memcpy(&o, pristine + line * kLine + k, 8);
        if (o != x) std::printf("mem %06X %016llX\n", line * kLine + k, (unsigned long long)__builtin_bswap64(x)); }
    }
    me += he; mc += hc;
    std::memcpy(arena + line * kLine, pristine + line * kLine, kLine); touched[line] = 0;
  }
  add(me, mc);
  if (dump) {
    static const char* names[] = {"r3", "r0", "r1", "r2"};
    for (int i = 0; i < 32; ++i) { char n[8]; std::snprintf(n, 8, "r%d", i); std::printf("%s %016llX\n", i < 4 ? names[i] : n, (unsigned long long)r[i].u64); }
    for (int i = 0; i < 32; ++i) std::printf("f%d %016llX\n", i, (unsigned long long)f[i].u64);
    for (int i = 0; i < 128; ++i) std::printf("v%d %016llX%016llX\n", i, (unsigned long long)v[i].u64[1], (unsigned long long)v[i].u64[0]);
    std::printf("cr %llX lr %llX ctr %llX mode %u why %d fuel %d\n", (unsigned long long)bits, (unsigned long long)ctx.lr, (unsigned long long)ctx.ctr.u64, mode, why, fuel);
  }
  return {e, c, uint32_t(why), uint32_t(4000 - fuel) | (nan ? 0x80000000u : 0)};
}

int main(int argc, char** argv) {
  struct sigaction trap{}; trap.sa_handler = gd::OnTrap; trap.sa_flags = SA_NODEFER;
  sigaction(SIGILL, &trap, nullptr); sigaction(SIGTRAP, &trap, nullptr);
  arena = static_cast<uint8_t*>(std::aligned_alloc(4096, kWindow + 4096));
  pristine = static_cast<uint8_t*>(std::aligned_alloc(4096, kWindow + 4096));
  uint64_t s = 42;
  for (uint32_t i = 0; i < kWindow + 4096; i += 4) { s = Mix(s); uint32_t w = __builtin_bswap32(Word(s)); std::memcpy(pristine + i, &w, 4); }
  std::memcpy(arena, pristine, kWindow + 4096);
  if (argc == 4 && !std::strcmp(argv[1], "dump")) { Run(std::atoi(argv[2]), std::atoi(argv[3]), true); return 0; }
  if (argc != 5) return 2;
  size_t first = std::atoi(argv[2]), last = std::min<size_t>(std::atoi(argv[3]), kFunctionCount); int seeds = std::atoi(argv[4]);
  FILE* file = std::fopen(argv[1], "wb"); if (!file) return 3;
  for (size_t i = first; i < last; ++i) for (int k = 0; k < seeds; ++k) { Record rec = Run(i, k, false); std::fwrite(&rec, sizeof rec, 1, file); }
  return std::fclose(file);
}
