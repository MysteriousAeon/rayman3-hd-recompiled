// The translated game is written for Clang. GCC does not know this hint for the optimiser, and it ignores, without an error, an
// attribute in front of extern "C": then no function of the game has its public name.
#pragma once
#ifndef __clang__
#define __builtin_assume(x) __attribute__((assume(x)))
#define DEFINE_REX_FUNC(name)                                                                             \
  extern "C" void name(PPCContext& __restrict, uint8_t*) __attribute__((alias("__imp__" #name), weak, noinline)); \
  extern "C" void __imp__##name([[maybe_unused]] PPCContext& __restrict ctx, uint8_t* base)
#endif
