/*
 * The first thing that runs on the console: can the game start at all? If not, the screen says why in plain words, instead of a black
 * picture or an error number. Facts about this start go to the report (report_file.c).
 * It reads no serial number and no account. Only homebrew functions of libnx.
 */
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>

#include <switch.h>

#include "report_file.h"

extern u32 __nx_applet_exit_mode;
NX_NORETURN void __libnx_exit(int rc);

void R3hdThreadPointer(void); /* thread_pointer.c */

#define MB(x) ((unsigned long long)(x) >> 20)

static u64 Info(u32 what) {
    u64 v = 0;
    return R_SUCCEEDED(svcGetInfo(&v, what, CUR_PROCESS_HANDLE, 0)) ? v : 0;
}

/* The version of Atmosphere as it names itself, or an empty text. 65000 is its own question; another system answers with an error. */
static void Atmosphere(char* text, size_t room) {
    u64 v = 0;
    text[0] = 0;
    if (!hosversionIsAtmosphere() || R_FAILED(splInitialize())) return;
    if (R_SUCCEEDED(splGetConfig((SplConfigItem)65000, &v)) && v >> 56)
        snprintf(text, room, ", Atmosphere %u.%u.%u", (unsigned)(v >> 56), (unsigned)(v >> 48 & 0xFF), (unsigned)(v >> 40 & 0xFF));
    splExit();
}

/* Shows the text until + is pressed, then ends the program the way an application should. */
static NX_NORETURN void Stop(const char* format, ...) {
    char text[1500];
    va_list args;
    va_start(args, format);
    vsnprintf(text, sizeof(text), format, args);
    va_end(args);
    fprintf(stderr, "first check: stopped\n%s\n", text);
    R3hdReportFlush();
    consoleInit(NULL);
    printf("\n  RAYMAN 3 HD RECOMPILED\n\n  The game cannot start:\n\n%s\n\n  Press + to close.\n", text);
    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    PadState pad;
    padInitializeDefault(&pad);
    while (appletMainLoop()) {
        padUpdate(&pad);
        if (padGetButtonsDown(&pad) & HidNpadButton_Plus) break;
        consoleUpdate(NULL);
    }
    consoleExit(NULL);
    R3hdReportFlush();
    __nx_applet_exit_mode = 1;
    __libnx_exit(0);
}

/* The start failed after the checks: in the graphics, the memory or the files. The window may still belong to the graphics driver, so the
   console's own error page shows the text; without it the program would close and say nothing. */
static void Page(const char* title) {
    char text[1500], why[640];
    R3hdReportWarnings(why, sizeof(why));
    snprintf(text, sizeof(text), "%s\n\n%s\nThe file R3HD_REPORT.txt beside the program says more.", title, why[0] ? why : "No reason was given.\n");
    fprintf(stderr, "%s The console's error page is shown.\n", title);
    R3hdReportFlush();
    ErrorApplicationConfig page;
    Result r = errorApplicationCreate(&page, title, text);
    if (R_SUCCEEDED(r)) r = errorApplicationShow(&page);
    fprintf(stderr, "error page 0x%x\n", r);
    R3hdReportFlush();
}

void R3hdSwitchStartFailed(void) {
    Page("Rayman 3 HD could not start its graphics or read the game.");
}

/* rex::FatalError, from any thread; the program ends after it. Only the first one shows the page. */
void R3hdSwitchFatal(const char* message) {
    static bool shown;
    if (__atomic_exchange_n(&shown, true, __ATOMIC_ACQ_REL)) return;
    R3hdReportWarned(message, strlen(message));
    Page("Rayman 3 HD had to stop.");
}

/* files.txt beside the program: "size path" a line, from pack.py. Returns how many are missing or have another size. */
static int Files(const char* home, char* first, size_t room, int* all) {
    char path[FS_MAX_PATH];
    snprintf(path, sizeof(path), "%sfiles.txt", home);
    FILE* list = fopen(path, "r");
    int wrong = 0;
    *all = 0;
    if (!list) return 0;
    char line[FS_MAX_PATH];
    while (fgets(line, sizeof(line), list)) {
        line[strcspn(line, "\r\n")] = 0;
        char* name;
        const unsigned long long size = strtoull(line, &name, 10);
        if (*name != ' ' || !name[1]) continue;
        ++*all;
        struct stat st;
        snprintf(path, sizeof(path), "%scontent/%s", home, name + 1);
        const int there = stat(path, &st) == 0;
        if (there && (unsigned long long)st.st_size == size) continue;
        if (!wrong++) snprintf(first, room, "%s (%s)", name + 1, there ? "another size" : "missing");
    }
    fclose(list);
    return wrong;
}

/* `home`: the program's folder with a '/' at its end. */
void R3hdSwitchFirstCheck(const char* home) {
    R3hdThreadPointer();
    const u32 version = hosversionGet();
    const u64 total = Info(InfoType_TotalMemorySize), used = Info(InfoType_UsedMemorySize), cores = Info(InfoType_CoreMask);
    SetSysProductModel model = SetSysProductModel_Invalid;
    if (R_SUCCEEDED(setsysInitialize())) {
        if (R_FAILED(setsysGetProductModel(&model))) model = SetSysProductModel_Invalid;
        setsysExit();
    }
    struct statvfs card;
    const unsigned long long left = statvfs(home, &card) == 0 ? (unsigned long long)card.f_bavail * card.f_frsize : 0;
    const AppletType type = appletGetAppletType();
    char custom[40];
    Atmosphere(custom, sizeof(custom));
    fprintf(stderr, "first check: system %u.%u.%u%s model %d %s, type %d, memory %llu MB (%llu used), cores 0x%llx, addresses %llu GB, card %llu MB free\n",
            HOSVER_MAJOR(version), HOSVER_MINOR(version), HOSVER_MICRO(version), custom, (int)model,
            appletGetOperationMode() == AppletOperationMode_Console ? "docked" : "handheld", (int)type, MB(total), MB(used),
            (unsigned long long)cores, (unsigned long long)Info(InfoType_AslrRegionSize) >> 30, left >> 20);

    if (type != AppletType_Application && type != AppletType_SystemApplication)
        Stop("  It was started from the album, and there a program gets too little\n  memory (%llu MB).\n\n"
             "  Hold R while you start any installed game. The homebrew menu opens\n  in its place. Start Rayman 3 HD from there.", MB(total));
    if (total && MB(total) < 2048) Stop("  The system gives it only %llu MB of memory. It needs about 2,500.", MB(total));

    char path[FS_MAX_PATH], first[300] = "";
    struct stat st;
    snprintf(path, sizeof(path), "%scontent/Default.xex", home);
    if (stat(path, &st) != 0)
        Stop("  The game's own files are not on the card.\n\n  Copy your extracted Rayman 3 HD (default.xex and the folders beside\n  it) into\n  %scontent", home);
    int all = 0;
    const int wrong = Files(home, first, sizeof(first), &all);
    fprintf(stderr, "first check: %d of %d game files are as they should be %s\n", all - wrong, all, first);
    if (wrong) Stop("  %d of the %d game files on the card are missing or incomplete.\n  The first one:\n  %s\n\n  Copy the game's files to the card again.", wrong, all, first);
    if (left && left < (200ull << 20)) Stop("  The memory card is nearly full (%llu MB free). Saves and prepared\n  shaders need about 200 MB.", left >> 20);
}
