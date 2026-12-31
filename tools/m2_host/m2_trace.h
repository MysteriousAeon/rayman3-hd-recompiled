#pragma once
#include <windows.h>
#include <rex/ppc/context.h>
#include <rex/platform/exceptions.h>
void M2InstallEarlyCrashHandler();
void M2InstallCrashHandler();
void M2Enter(const char* name, PPCContext& ctx);
// constinit: no start-up code, so a user of them needs no reference to an initialization function (_ZTH...), which the PS4
// tools refuse when nobody defines it.
extern constinit thread_local const char* m2_current_function;
extern constinit thread_local PPCContext* m2_current_context;
#if !defined(_WIN32)
#define _byteswap_ulong(x) __builtin_bswap32(x)  // Linux: the one Win32 intrinsic the M18 guest-memory helpers use
#endif
