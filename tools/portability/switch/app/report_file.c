/*
 * One file for all there is to know about a start: the log, error output, the performance lines and a crash. Horizon lets one writer
 * at a time have a file open, so one part owns the file and all others hand their text to it. "report:" is a device for stdio, and
 * stdout and stderr go there too.
 */
#include "report_file.h"

#include <malloc.h>
#include <stdio.h>
#include <string.h>
#include <sys/iosupport.h>
#include <sys/stat.h>

#include <switch.h>

#define ROOM 0x4000
#define LARGEST (48ll << 20) /* a long session with a chatty log must not fill the card */

static Mutex g_lock;
static char g_text[ROOM];
static size_t g_held;
static FsFile g_file;
static s64 g_at;
static bool g_open, g_full;

static void Put(const char* data, size_t length, u32 option) {
    if (!g_open || g_full || !length) return;
    if (g_at + (s64)length > LARGEST) {
        static const char kEnd[] = "\nThe report is full; the rest of this start is not in it.\n";
        fsFileWrite(&g_file, g_at, kEnd, sizeof(kEnd) - 1, FsWriteOption_Flush);
        g_full = true;
        return;
    }
    if (R_SUCCEEDED(fsFileWrite(&g_file, g_at, data, length, option))) g_at += (s64)length;
}

static void Empty(u32 option) {
    Put(g_text, g_held, option);
    g_held = 0;
}

void R3hdReportWrite(const char* data, size_t length) {
    mutexLock(&g_lock);
    if (g_held + length > ROOM) Empty(FsWriteOption_None);
    if (length > ROOM) {
        Put(data, length, FsWriteOption_None);
    } else {
        memcpy(g_text + g_held, data, length);
        g_held += length;
    }
    mutexUnlock(&g_lock);
}

void R3hdReportFlush(void) {
    mutexLock(&g_lock);
    if (g_held) Empty(FsWriteOption_Flush);
    mutexUnlock(&g_lock);
}

#define WARNED 3
static char g_warned[WARNED][200];
static unsigned g_warnings;

void R3hdReportWarned(const char* text, size_t length) {
    mutexLock(&g_lock);
    char* line = g_warned[g_warnings++ % WARNED];
    if (length >= sizeof(g_warned[0])) length = sizeof(g_warned[0]) - 1;
    memcpy(line, text, length);
    line[length] = 0;
    line[strcspn(line, "\r\n")] = 0;
    mutexUnlock(&g_lock);
}

size_t R3hdReportWarnings(char* text, size_t room) {
    size_t n = 0;
    text[0] = 0;
    mutexLock(&g_lock);
    for (unsigned i = g_warnings > WARNED ? g_warnings - WARNED : 0; i < g_warnings && n + 2 < room; ++i) {
        const int put = snprintf(text + n, room - n, "%s\n", g_warned[i % WARNED]);
        if (put < 0) break;
        n += (size_t)put < room - n ? (size_t)put : room - n - 1;
    }
    mutexUnlock(&g_lock);
    return n;
}

/* A system call is made only when the program that started us says that it is allowed: a forbidden one ends the program. */
static s64 Limit(unsigned number, Result (*call)(s64*, Handle, LimitableResource)) {
    u64 pool = 0;
    s64 value = 0;
    if (!envIsSyscallHinted(number) || R_FAILED(svcGetInfo(&pool, InfoType_ResourceLimit, INVALID_HANDLE, 0))) return 0;
    const bool ok = R_SUCCEEDED(call(&value, (Handle)pool, LimitableResource_Memory));
    svcCloseHandle((Handle)pool);
    return ok ? value : 0;
}

__attribute__((weak)) int R3hdWatchedView(void); /* guest_memory_switch.cpp */
__attribute__((weak)) int R3hdGuestPieces(unsigned* pieces, unsigned* watched);

void R3hdReportMemory(void) {
    static u64 next, last;
    static size_t most;
    extern char *fake_heap_start, *fake_heap_end;
    const u64 now = armTicksToNs(armGetSystemTick()) / 1000000000ull;
    if (now < next) return;
    next = now + 10;
    static u64 first;
    static bool played;
    if (!first) first = now;
    if (!played && now - first >= 180) {
        static const char kPlayed[] = "R3HD played for three minutes\n"; /* start_guard.h */
        played = true;
        R3hdReportWrite(kPlayed, sizeof(kPlayed) - 1);
    }
    static unsigned told_pieces;
    static int told_empty;
    unsigned pieces = 0, watched = 0;
    const int empty = R3hdGuestPieces ? R3hdGuestPieces(&pieces, &watched) : 0;
    if (pieces >= told_pieces + 100 || empty != told_empty) {
        char kernel[120];
        told_pieces = pieces;
        told_empty = empty;
        const int k = snprintf(kernel, sizeof(kernel), "R3HD_SWITCH_KERNEL pieces=%u watched=%u no_room=%d\n", pieces, watched, empty);
        if (k > 0) R3hdReportWrite(kernel, (size_t)k);
    }
    const size_t in_use = mallinfo().uordblks;
    if (in_use > most) most = in_use;
    u64 total = 0, used = 0;
    svcGetInfo(&total, InfoType_TotalMemorySize, CUR_PROCESS_HANDLE, 0);
    svcGetInfo(&used, InfoType_UsedMemorySize, CUR_PROCESS_HANDLE, 0);
    const s64 pool = Limit(0x30, svcGetResourceLimitLimitValue), taken = Limit(0x31, svcGetResourceLimitCurrentValue);
    const s64 peak = hosversionAtLeast(11, 0, 0) ? Limit(0x37, svcGetResourceLimitPeakValue) : 0;
    const u64 state = (u64)(most >> 22) ^ used >> 22 << 16 ^ (u64)(peak >> 22) << 32 ^ (u64)(taken >> 22) << 48;
    if (state == last) return;
    last = state;
    const int view = R3hdWatchedView ? R3hdWatchedView() : -1;
    char line[300];
    const int n = snprintf(line, sizeof(line), "R3HD_SWITCH_MEMORY program_mb=%llu of_mb=%llu own_use_mb=%llu own_peak_mb=%llu own_room_mb=%llu pool_mb=%lld pool_taken_mb=%lld pool_peak_mb=%lld view=%s\n",
                           (unsigned long long)used >> 20, (unsigned long long)total >> 20, (unsigned long long)in_use >> 20, (unsigned long long)most >> 20,
                           (unsigned long long)(fake_heap_end - fake_heap_start) >> 20, (long long)pool >> 20, (long long)taken >> 20, (long long)peak >> 20,
                           view > 0 ? "code" : view == 0 ? "mirrors" : "none");
    if (n > 0) R3hdReportWrite(line, (size_t)n < sizeof(line) ? (size_t)n : sizeof(line) - 1);
}

void R3hdReportCrash(const char* data, size_t length) {
    bool mine = false;
    for (int i = 0; i < 50 && !(mine = mutexTryLock(&g_lock)); ++i) svcSleepThread(1000000);
    if (g_held <= ROOM) Empty(FsWriteOption_Flush);
    Put(data, length, FsWriteOption_Flush);
    if (mine) mutexUnlock(&g_lock);
}

static ssize_t DeviceWrite(struct _reent* r, void* fd, const char* data, size_t length) {
    (void)r;
    (void)fd;
    R3hdReportWrite(data, length);
    return (ssize_t)length;
}

static int DeviceOpen(struct _reent* r, void* fd, const char* path, int flags, int mode) {
    (void)r, (void)path, (void)flags, (void)mode;
    (void)fd;
    return 0;
}

static int DeviceClose(struct _reent* r, void* fd) {
    (void)r;
    (void)fd;
    return 0;
}

static const devoptab_t kDevice = {
    .name = "report",
    .open_r = DeviceOpen,
    .close_r = DeviceClose,
    .write_r = DeviceWrite,
};

/*
 * The hard end. Asked to close, the system takes its time or, short of page tables itself, never answers; the title's threads would go on with memory
 * that is not there. This thread is made at the start, when there is room for it, and ends the process two seconds after it is called.
 */
static Semaphore g_end;
static Thread g_end_thread;
static bool g_end_ready;

static void HardEnd(void* unused) {
    (void)unused;
    semaphoreWait(&g_end);
    svcSleepThread(2000000000ll);
    svcExitProcess();
}

static void HardEndReady(void) {
    semaphoreInit(&g_end, 0);
    g_end_ready = R_SUCCEEDED(threadCreate(&g_end_thread, HardEnd, NULL, NULL, 0x2000, 0x20, -2)) && R_SUCCEEDED(threadStart(&g_end_thread));
}

void R3hdHardEnd(void) {
    if (!g_end_ready) svcExitProcess();
    semaphoreSignal(&g_end);
}

void R3hdReportOpen(const char* folder) {
    HardEndReady();
    char now[FS_MAX_PATH], before[FS_MAX_PATH], path[FS_MAX_PATH];
    snprintf(now, sizeof(now), "%sR3HD_REPORT.txt", folder);
    snprintf(before, sizeof(before), "%sR3HD_REPORT_previous.txt", folder);
    struct stat st;
    if (stat(now, &st) == 0) {
        remove(before);
        rename(now, before);
    }
    FsFileSystem* card = NULL;
    if (fsdevTranslatePath(now, &card, path) >= 0 && card) {
        fsFsCreateFile(card, path, 0, 0);
        g_open = R_SUCCEEDED(fsFsOpenFile(card, path, FsOpenMode_Write | FsOpenMode_Append, &g_file));
    }
    AddDevice(&kDevice);
    devoptab_list[STD_OUT] = &kDevice;
    devoptab_list[STD_ERR] = &kDevice;
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);
}
