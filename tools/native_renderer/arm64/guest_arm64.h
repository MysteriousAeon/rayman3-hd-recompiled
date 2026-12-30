// Instructions of the title for processors with ARM64, in place of what rexglue writes for x64 (guest_arm64.py puts them in).
// Every function returns the same bits as the original: "guest_arm64.py test" compares them.
#pragma once

#include <array>
#include <cstdint>

#include <arm_neon.h>
#include <rex/ppc/intrinsics.h>

namespace r3arm {

// The byte orders of lvlx, lvrx, stvlx and stvrx. In rexglue the same tables are variables, so the compiler has to load them
// again after every write to memory. From constants it makes a byte swap of two instructions.
template <typename F>
constexpr std::array<uint8_t, 256> Table(F value) {
  std::array<uint8_t, 256> t{};
  for (int row = 0; row < 16; ++row)
    for (int i = 0; i < 16; ++i) t[row * 16 + i] = uint8_t(value(row, i));
  return t;
}
alignas(16) inline constexpr auto kMaskL = Table([](int row, int i) { return i < row ? 0xFF : 15 + row - i; });
alignas(16) inline constexpr auto kMaskR = Table([](int row, int i) { return i < row ? row - 1 - i : 0xFF; });
alignas(16) inline constexpr auto kShiftL = Table([](int row, int i) { return 15 + row - i; });
alignas(16) inline constexpr auto kShiftR = Table([](int row, int i) { return 31 - row - i; });
inline constexpr const uint8_t* VectorMaskL = kMaskL.data();
inline constexpr const uint8_t* VectorMaskR = kMaskR.data();
inline constexpr const uint8_t* VectorShiftTableL = kShiftL.data();
inline constexpr const uint8_t* VectorShiftTableR = kShiftR.data();

// vperm: ARM64 looks bytes up in two vectors at once.
inline simde__m128i Permute(simde__m128i a, simde__m128i b, simde__m128i c) {
  const uint8x16x2_t both = {{simde__m128i_to_neon_u8(b), simde__m128i_to_neon_u8(a)}};
  const uint8x16_t index = vandq_u8(vmvnq_u8(simde__m128i_to_neon_u8(c)), vdupq_n_u8(0x1F));
  return simde__m128i_from_neon_u8(vqtbl2q_u8(both, index));
}

// vctsxs, vcfux: ARM64 rounds, saturates and treats NaN like the processor of the Xbox 360.
inline simde__m128i ToS32(simde__m128 v) { return simde__m128i_from_neon_i32(vcvtq_s32_f32(simde__m128_to_neon_f32(v))); }
inline simde__m128 FromU32(simde__m128i v) { return simde__m128_from_neon_f32(vcvtq_f32_u32(simde__m128i_to_neon_u32(v))); }

// fctiwz, fctidz: only NaN is different, with the values of rexglue.
inline int64_t ToS32(double v) {
  int32_t r;
  __asm__("fcvtzs %w0, %d1" : "=r"(r) : "w"(v));
  return v != v ? int64_t(0x80000000u) : int64_t(r);
}
inline int64_t ToS64(double v) { return v != v ? INT64_MIN : vcvtd_s64_f64(v); }

}  // namespace r3arm
