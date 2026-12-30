/*
 * The thread pointer that compiled Rust code expects. The driver's Rust parts are built for ARM64 Linux, whose code finds its
 * thread-local data through TPIDR_EL0; libnx keeps the same pointer in the console's thread area and leaves the register alone. Only
 * Rust's handling of an internal error reads it, so without this an error in the shader compiler would be a crash at a small address
 * and not a message. Both kinds of code are linked into one program, so one value is right for both.
 */
#include <stdlib.h>

#include <switch.h>

Result __real_threadCreate(Thread* t, ThreadFunc entry, void* arg, void* stack, size_t size, int prio, int core);

typedef struct {
    ThreadFunc entry;
    void* arg;
} Start;

void R3hdThreadPointer(void) {
    __asm__ volatile("msr tpidr_el0, %0" : : "r"(__builtin_thread_pointer()));
}

static void Begin(void* p) {
    const Start start = *(Start*)p;
    free(p);
    R3hdThreadPointer();
    start.entry(start.arg);
}

/* Every thread of the program comes through here (the linker's --wrap), also those of pthread and std::thread. */
Result __wrap_threadCreate(Thread* t, ThreadFunc entry, void* arg, void* stack, size_t size, int prio, int core) {
    Start* start = malloc(sizeof(*start));
    if (!start) return __real_threadCreate(t, entry, arg, stack, size, prio, core);
    *start = (Start){entry, arg};
    const Result r = __real_threadCreate(t, Begin, start, stack, size, prio, core);
    if (R_FAILED(r)) free(start);
    return r;
}
