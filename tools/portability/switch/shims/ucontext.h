// Compile check only: newlib has no fibers. Declared so that the files behind this header show their own missing pieces;
// a port writes src/core/fiber_posix.cpp anew (save the callee-saved registers and the stack pointer, switch, restore).
#pragma once
#include <stddef.h>
typedef struct { void* ss_sp; int ss_flags; size_t ss_size; } r3hd_stack_t;
typedef struct ucontext_t { struct ucontext_t* uc_link; r3hd_stack_t uc_stack; } ucontext_t;
extern "C" {
int getcontext(ucontext_t*);
int setcontext(const ucontext_t*);
int swapcontext(ucontext_t*, const ucontext_t*);
void makecontext(ucontext_t*, void (*)(void), int, ...);
}
