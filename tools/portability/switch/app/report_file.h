/* The one report file of a start on the console, R3HD_REPORT.txt beside the program. See report_file.c. */
#pragma once
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
/* `folder`: with a '/' at its end. The report of the start before is kept as R3HD_REPORT_previous.txt. */
void R3hdReportOpen(const char* folder);
void R3hdReportWrite(const char* data, size_t length);
/* Everything written so far is on the card afterwards. Cheap when there is nothing new. */
void R3hdReportFlush(void);
/* The last lines that warned of something; the screen shows them when a start fails. */
void R3hdReportWarned(const char* text, size_t length);
size_t R3hdReportWarnings(char* text, size_t room);
/* One line about memory now and at most, every ten seconds at most and only when something changed. For a thread of its own. */
void R3hdReportMemory(void);
/* For the fault handler: never waits long for a lock, uses no heap and no stdio. */
void R3hdReportCrash(const char* data, size_t length);
#ifdef __cplusplus
}
#endif
