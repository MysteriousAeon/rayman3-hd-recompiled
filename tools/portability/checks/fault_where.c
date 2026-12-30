/* fault_where.so (LD_PRELOAD, ARM64 or x86-64): prints where the first few bad reads and writes of guest page 0 happen, then lets the
 * program's own handler go on. It changes nothing else. Addresses are "file+offset", for nm / llvm-symbolizer.
 *   clang --target=aarch64-linux-gnu -shared -fPIC -O1 fault_where.c -o fault_where.so -ldl */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ucontext.h>
#include <unistd.h>

static struct sigaction real_segv;
static int shown;

static void line(int fd, const char* what, uintptr_t pc) {
  Dl_info in; char b[512]; int n;
  if (dladdr((void*)pc, &in) && in.dli_fname)
    n = snprintf(b, sizeof b, "FAULT %s %s+0x%lx %s\n", what, in.dli_fname, (unsigned long)(pc - (uintptr_t)in.dli_fbase), in.dli_sname ? in.dli_sname : "-");
  else
    n = snprintf(b, sizeof b, "FAULT %s 0x%lx\n", what, (unsigned long)pc);
  if (write(fd, b, n) < 0) return;
}

/* FAULT_CTX=N: host register xN holds the guest's registers (r0 .. r31, 8 bytes each). Prints them and the memory around r29, r30, r31. */
static void dump_guest(const uint64_t* r) {
  char b[256]; int n;
  for (int i = 0; i < 32; i++) { n = snprintf(b, sizeof b, "GUEST r%d %08x\n", i, (unsigned)r[i]); if (write(2, b, n) < 0) return; }
  for (int i = 29; i < 32; i++) {
    uint32_t at = (uint32_t)r[i] & ~15u;
    if (at < 0x10000) continue;
    for (int o = i == 29 ? 0 : -512; o < 192; o += 16) {
      const uint8_t* p = (const uint8_t*)(0x100000000ull + at + o);
      n = snprintf(b, sizeof b, "GUEST r%d%+d %08x:", i, o, at + o);
      for (int k = 0; k < 16; k++) n += snprintf(b + n, sizeof b - n, "%s%02x", k % 4 ? "" : " ", p[k]);
      b[n++] = '\n';
      if (write(2, b, n) < 0) return;
    }
  }
}

static void on_segv(int sig, siginfo_t* si, void* uc) {
  uintptr_t at = (uintptr_t)si->si_addr;
  if (at >= 0x100000000ull && at < 0x100010000ull && __sync_fetch_and_add(&shown, 1) < 3) {
    char b[256]; mcontext_t* m = &((ucontext_t*)uc)->uc_mcontext;
    int n = snprintf(b, sizeof b, "FAULT address guest 0x%lx\n", (unsigned long)(at - 0x100000000ull));
    if (write(2, b, n) < 0) n = 0;
#if defined(__aarch64__)
    line(2, "pc", m->pc); line(2, "lr", m->regs[30]);
    for (int i = 0; i < 30; i++) { n = snprintf(b, sizeof b, "FAULT x%d 0x%llx\n", i, (unsigned long long)m->regs[i]); if (write(2, b, n) < 0) n = 0; }
    if (getenv("FAULT_CTX")) dump_guest((const uint64_t*)m->regs[atoi(getenv("FAULT_CTX"))]);
    uintptr_t fp = m->regs[29], sp = m->sp;
#else
    line(2, "pc", m->gregs[REG_RIP]);
    uintptr_t fp = m->gregs[REG_RBP], sp = m->gregs[REG_RSP];
#endif
    for (int i = 0; i < 24 && fp >= sp && fp < sp + 0x100000 && !(fp & 7); i++) {
      uintptr_t* f = (uintptr_t*)fp; line(2, "caller", f[1]);
      if (f[0] <= fp) break;
      fp = f[0];
    }
  }
  if (real_segv.sa_flags & SA_SIGINFO) real_segv.sa_sigaction(sig, si, uc);
  else if (real_segv.sa_handler == SIG_DFL || real_segv.sa_handler == SIG_IGN) { signal(sig, SIG_DFL); raise(sig); }
  else real_segv.sa_handler(sig);
}

int sigaction(int sig, const struct sigaction* act, struct sigaction* old) {
  static int (*next)(int, const struct sigaction*, struct sigaction*);
  if (!next) next = dlsym(RTLD_NEXT, "sigaction");
  if (sig != SIGSEGV) return next(sig, act, old);
  if (old) *old = real_segv;
  if (!act) return 0;
  real_segv = *act;
  struct sigaction mine = *act;
  mine.sa_sigaction = on_segv; mine.sa_flags |= SA_SIGINFO;
  return next(sig, &mine, 0);
}
