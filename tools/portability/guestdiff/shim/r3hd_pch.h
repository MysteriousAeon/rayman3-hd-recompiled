// Host-independent stand-in for the generated r3hd_pch.h: the translated functions are compiled unchanged against it,
// so that the same function with the same made-up input can be compared between two processors. No game runs here.
// Guest memory is a 16 MiB window filled with made-up data; every access is folded into it and journalled.
#pragma once
#define REX_CONFIG_H_INCLUDED
#define REX_IMAGE_BASE 0x82000000ull
#define REX_IMAGE_SIZE 0xCE0000ull
#define REX_CODE_BASE 0x820E0000ull
#define REX_CODE_SIZE 0x7425E4ull

#include <atomic>
#include <cassert>
#include <climits>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string_view>

#include <rex/types.h>
#include <rex/ppc/context.h>
#include <rex/ppc/intrinsics.h>

namespace gd {
constexpr uint32_t kWindow = 1u << 24, kMask = kWindow - 1, kLine = 64, kLines = kWindow / kLine;
extern uint8_t* arena;                 // kWindow + one line of padding
extern uint8_t touched[kLines + 2];
extern uint32_t list[kLines + 2], count;
extern int fuel;
extern uint32_t clock;
[[noreturn]] void Stop(int why);
void Indirect(PPCContext& ctx, uint32_t target);
void Trap(PPCContext& ctx, uint32_t type);
inline void Mark(uint32_t line) {
  if (!touched[line]) { touched[line] = 1; list[count++] = line; }
}
inline uint8_t* At(uint32_t address) {  // no access is larger than 16 bytes; the line after covers unaligned ones
  uint32_t offset = address & kMask;
  Mark(offset / kLine);
  if ((offset & (kLine - 1)) > kLine - 16) Mark(offset / kLine + 1);
  return arena + offset;
}
template <int Bits> inline uint8_t* Aligned(uint32_t a) { return At(a & ~uint32_t(Bits / 8 - 1)); }
inline void Fuel() { if (--fuel < 0) [[unlikely]] Stop(1); }
template <class T> inline T Load(uint32_t a) { T v; std::memcpy(&v, At(a), sizeof v); return v; }
template <class T> inline void Store(uint32_t a, T v) { std::memcpy(At(a), &v, sizeof v); }
}  // namespace gd

#define DECLARE_REX_FUNC(name) REX_EXTERN(name); REX_EXTERN(__imp__##name)
#define DEFINE_REX_FUNC(name)                                                                      \
  __attribute__((alias("__imp__" #name))) __attribute__((weak, noinline)) extern "C" REX_FUNC(name); \
  REX_EXTERN(__imp__##name)
#define REXLOG_INFO(...) ((void)0)  // one read-only input trace (M5)
#define REX_FUNC_PROLOGUE() ::gd::Fuel()
#define REX_RAW_ADDR(x) (::gd::At((uint32_t)(x)))
#define REX_LOAD_U8(x) (::gd::Load<uint8_t>((uint32_t)(x)))
#define REX_LOAD_U16(x) __builtin_bswap16(::gd::Load<uint16_t>((uint32_t)(x)))
#define REX_LOAD_U32(x) __builtin_bswap32(::gd::Load<uint32_t>((uint32_t)(x)))
#define REX_LOAD_U64(x) __builtin_bswap64(::gd::Load<uint64_t>((uint32_t)(x)))
#define REX_STORE_U8(x, y) ::gd::Store<uint8_t>((uint32_t)(x), (uint8_t)(y))
#define REX_STORE_U16(x, y) ::gd::Store<uint16_t>((uint32_t)(x), __builtin_bswap16(y))
#define REX_STORE_U32(x, y) ::gd::Store<uint32_t>((uint32_t)(x), __builtin_bswap32(y))
#define REX_STORE_U64(x, y) ::gd::Store<uint64_t>((uint32_t)(x), __builtin_bswap64(y))
#define REX_MM_LOAD_U8 REX_LOAD_U8
#define REX_MM_LOAD_U16 REX_LOAD_U16
#define REX_MM_LOAD_U32 REX_LOAD_U32
#define REX_MM_LOAD_U64 REX_LOAD_U64
#define REX_MM_STORE_U8 REX_STORE_U8
#define REX_MM_STORE_U16 REX_STORE_U16
#define REX_MM_STORE_U32 REX_STORE_U32
#define REX_MM_STORE_U64 REX_STORE_U64
#define REX_CALL_FUNC(x) x(ctx, base)
#define REX_CALL_INDIRECT_FUNC(x) ::gd::Indirect(ctx, (uint32_t)(x))
#define REX_SET_FLUSH_MODE(enable) \
  do { if (enable) ctx.fpscr.enableFlushMode(); else ctx.fpscr.disableFlushMode(); } while (0)
#define REX_UNIMPLEMENTED(addr, opcode) ::gd::Stop(5)
#define REX_QUERY_TIMEBASE() (uint64_t(::gd::clock += 977))
#define ppc_setjmp(a) (::gd::Stop(4), 0)
#define ppc_longjmp(a, v) ::gd::Stop(4)
#define ppc_trap(c, b, t) ::gd::Trap(c, t)
#define REX_CHECK_GLOBAL_LOCK() (uint64_t(0x8000))
#define REX_ENTER_GLOBAL_LOCK() ((void)0)
#define REX_LEAVE_GLOBAL_LOCK() ((void)0)
