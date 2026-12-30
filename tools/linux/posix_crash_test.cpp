// tools/r3hd_posix_crash_patch.py: a fault somebody takes, one that is gone at the second try, one nobody takes.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <sys/mman.h>
#include <unistd.h>

#include <rex/exception_handler.h>

namespace rex {  // the runtime's own, in another of its files
bool bit_scan_forward(uint32_t v, uint32_t* first) { return *first = v ? __builtin_ctz(v) : 0, v != 0; }
}  // namespace rex

static char* page;
static int tries;

static bool Handler(rex::arch::Exception* ex, void*) {
  if (ex->fault_address() != reinterpret_cast<uint64_t>(page)) return false;
  mprotect(page, 4096, PROT_READ | PROT_WRITE);
  return ++tries != 1;  // the first time: repaired, but not taken
}

int main(int, char** argv) {
  page = static_cast<char*>(mmap(nullptr, 4096, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0));
  rex::arch::ExceptionHandler::Install(Handler, nullptr);
  *const_cast<volatile char*>(page) = 1;
  mprotect(page, 4096, PROT_NONE);
  *const_cast<volatile char*>(page) = 2;
  printf("taken %d, value %d\n", tries, *page);
  fflush(stdout);
  if (!strcmp(argv[1], "good")) return 0;
  if (!strcmp(argv[1], "ill")) __builtin_trap();
  *reinterpret_cast<volatile int*>(0x18) = 1;
  puts("still here");
}
