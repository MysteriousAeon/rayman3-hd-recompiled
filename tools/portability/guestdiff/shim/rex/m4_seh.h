// Functions with guest exception scopes run their normal path here; the exception backend has its own tests.
#pragma once
#include <cstdint>
struct M4Scope { uint32_t begin, end, a, b; };
struct GdM4 { uint32_t resume = 0, resume_index = 0, count = 0, pc = 0, return_value = 0; bool unwind = false, in_call = false, normal = false; };
#define REX_LOOKUP_FUNC(x, y) (nullptr)
#define M4_FRAME(n) GdM4 m4; (void)m4scopes; (void)m4resolve;
#define M4_TRY_BEGIN {
#define M4_FAIL(code) ::gd::Stop(6)
#define M4_RETURN { m4.normal = true; return; }
#define M4_TRY_END } if (0) goto m4_retry;
inline void M4BeforeCall(GdM4& m4, PPCContext&) { m4.in_call = true; }
