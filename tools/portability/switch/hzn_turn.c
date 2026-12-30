// hzn.py's end of a thread's turn: Unicorn keeps the program counter exact only when it is stopped from inside its own
// block hook, so the hook looks at a word that a timer sets (G6-P275). Any C compiler:  cc -O2 -shared -o hzn_turn.dll hzn_turn.c
#include <stdint.h>
#if defined(_WIN32)
__declspec(dllexport)
#endif
void hzn_turn(void* uc, uint64_t address, uint32_t size, void* data) {
  struct Turn { volatile int32_t over; int32_t pad; int (*stop)(void*); } *turn = data;
  (void)address; (void)size;
  if (turn->over) { turn->over = 0; turn->stop(uc); }
}
