// Three costs of the translated code that do not change what it calculates. m2_trace.h includes this file at the end of
// the precompiled header of the translated code (r3hd_recomp) when R3HD_FAST_GUEST_CODE is defined, so the generated
// files stay as they are and keep their digest. See docs/development/NATIVE_RENDERER.md, "Faster translated code".
#pragma once

#include <cstddef>

// 1. No M2Enter call at the start of each of the 45,858 functions. It keeps the name of the current function and the
//    context for crash reports; the reports still have the module and the offset (tools/m11_symbolize.py).
#define M2Enter(name, ctx) ((void)0)

namespace r3hd_fast {

// True when the text of an address starts with the guest's stack pointer.
consteval bool OnStack(const char* text) {
  const char* stack = "ctx.r1.u32";
  while (*stack)
    if (*stack++ != *text++) return false;
  return *text == ' ' || *text == '\0' || *text == ')';
}

}  // namespace r3hd_fast

// 2. Memory accesses through the stack pointer do not ask whether the address is in the range from 0xE0000000, which
//    Windows maps with an offset. The stacks of the guest are far below it. ReXGlue 0.15 does the same.
#if defined(_WIN32)
#undef REX_PHYS_HOST_OFFSET
#define REX_PHYS_HOST_OFFSET(addr) \
  (r3hd_fast::OnStack(#addr) ? 0u : ((u32)(addr) >= 0xE0000000u) ? 0x1000u : 0u)
#endif

// 3. __savegprlr_N and __restgprlr_N, which most functions call at their start and end (the compiler of the console put
//    the saving of the registers rN to r31 into shared helper functions), become part of the calling function.
namespace r3hd_fast {

template <int N>
[[gnu::always_inline]] inline void SaveGprLr(PPCContext& __restrict ctx, uint8_t* base) {
#define R3HD_SAVE(n) \
  if constexpr (N <= n) REX_STORE_U64(ctx.r1.u32 + -(33 - n) * 8, ctx.r##n.u64)
  R3HD_SAVE(14); R3HD_SAVE(15); R3HD_SAVE(16); R3HD_SAVE(17); R3HD_SAVE(18); R3HD_SAVE(19);
  R3HD_SAVE(20); R3HD_SAVE(21); R3HD_SAVE(22); R3HD_SAVE(23); R3HD_SAVE(24); R3HD_SAVE(25);
  R3HD_SAVE(26); R3HD_SAVE(27); R3HD_SAVE(28); R3HD_SAVE(29); R3HD_SAVE(30); R3HD_SAVE(31);
#undef R3HD_SAVE
  REX_STORE_U32(ctx.r1.u32 + -8, ctx.r12.u32);
}

template <int N>
[[gnu::always_inline]] inline void RestGprLr(PPCContext& __restrict ctx, uint8_t* base) {
#define R3HD_REST(n) \
  if constexpr (N <= n) ctx.r##n.u64 = REX_LOAD_U64(ctx.r1.u32 + -(33 - n) * 8)
  R3HD_REST(14); R3HD_REST(15); R3HD_REST(16); R3HD_REST(17); R3HD_REST(18); R3HD_REST(19);
  R3HD_REST(20); R3HD_REST(21); R3HD_REST(22); R3HD_REST(23); R3HD_REST(24); R3HD_REST(25);
  R3HD_REST(26); R3HD_REST(27); R3HD_REST(28); R3HD_REST(29); R3HD_REST(30); R3HD_REST(31);
#undef R3HD_REST
  ctx.r12.u64 = REX_LOAD_U32(ctx.r1.u32 + -8);
  ctx.lr = ctx.r12.u64;
}

}  // namespace r3hd_fast

// The helpers are still defined and declared as functions: with the name in parentheses it is not the macro below.
#undef REX_FUNC
#define REX_FUNC(x) void(x)([[maybe_unused]] PPCContext & __restrict ctx, uint8_t* base)

#define __savegprlr_14(ctx, base) r3hd_fast::SaveGprLr<14>(ctx, base)
#define __savegprlr_15(ctx, base) r3hd_fast::SaveGprLr<15>(ctx, base)
#define __savegprlr_16(ctx, base) r3hd_fast::SaveGprLr<16>(ctx, base)
#define __savegprlr_17(ctx, base) r3hd_fast::SaveGprLr<17>(ctx, base)
#define __savegprlr_18(ctx, base) r3hd_fast::SaveGprLr<18>(ctx, base)
#define __savegprlr_19(ctx, base) r3hd_fast::SaveGprLr<19>(ctx, base)
#define __savegprlr_20(ctx, base) r3hd_fast::SaveGprLr<20>(ctx, base)
#define __savegprlr_21(ctx, base) r3hd_fast::SaveGprLr<21>(ctx, base)
#define __savegprlr_22(ctx, base) r3hd_fast::SaveGprLr<22>(ctx, base)
#define __savegprlr_23(ctx, base) r3hd_fast::SaveGprLr<23>(ctx, base)
#define __savegprlr_24(ctx, base) r3hd_fast::SaveGprLr<24>(ctx, base)
#define __savegprlr_25(ctx, base) r3hd_fast::SaveGprLr<25>(ctx, base)
#define __savegprlr_26(ctx, base) r3hd_fast::SaveGprLr<26>(ctx, base)
#define __savegprlr_27(ctx, base) r3hd_fast::SaveGprLr<27>(ctx, base)
#define __savegprlr_28(ctx, base) r3hd_fast::SaveGprLr<28>(ctx, base)
#define __savegprlr_29(ctx, base) r3hd_fast::SaveGprLr<29>(ctx, base)
#define __savegprlr_30(ctx, base) r3hd_fast::SaveGprLr<30>(ctx, base)
#define __savegprlr_31(ctx, base) r3hd_fast::SaveGprLr<31>(ctx, base)
#define __restgprlr_14(ctx, base) r3hd_fast::RestGprLr<14>(ctx, base)
#define __restgprlr_15(ctx, base) r3hd_fast::RestGprLr<15>(ctx, base)
#define __restgprlr_16(ctx, base) r3hd_fast::RestGprLr<16>(ctx, base)
#define __restgprlr_17(ctx, base) r3hd_fast::RestGprLr<17>(ctx, base)
#define __restgprlr_18(ctx, base) r3hd_fast::RestGprLr<18>(ctx, base)
#define __restgprlr_19(ctx, base) r3hd_fast::RestGprLr<19>(ctx, base)
#define __restgprlr_20(ctx, base) r3hd_fast::RestGprLr<20>(ctx, base)
#define __restgprlr_21(ctx, base) r3hd_fast::RestGprLr<21>(ctx, base)
#define __restgprlr_22(ctx, base) r3hd_fast::RestGprLr<22>(ctx, base)
#define __restgprlr_23(ctx, base) r3hd_fast::RestGprLr<23>(ctx, base)
#define __restgprlr_24(ctx, base) r3hd_fast::RestGprLr<24>(ctx, base)
#define __restgprlr_25(ctx, base) r3hd_fast::RestGprLr<25>(ctx, base)
#define __restgprlr_26(ctx, base) r3hd_fast::RestGprLr<26>(ctx, base)
#define __restgprlr_27(ctx, base) r3hd_fast::RestGprLr<27>(ctx, base)
#define __restgprlr_28(ctx, base) r3hd_fast::RestGprLr<28>(ctx, base)
#define __restgprlr_29(ctx, base) r3hd_fast::RestGprLr<29>(ctx, base)
#define __restgprlr_30(ctx, base) r3hd_fast::RestGprLr<30>(ctx, base)
#define __restgprlr_31(ctx, base) r3hd_fast::RestGprLr<31>(ctx, base)
