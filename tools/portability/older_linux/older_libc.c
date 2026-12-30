// Functions of glibc 2.36 to 2.38 that the game's libraries use, for systems without them. Linked into each program file, private to it.
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/random.h>
#include <wchar.h>

// 2.38 gave fmod a new version that no longer sets errno; the old one is still there under its first version
double r3hd_old_fmod(double, double);
float r3hd_old_fmodf(float, float);
#if defined(__aarch64__)
__asm__(".symver r3hd_old_fmod,fmod@GLIBC_2.17\n.symver r3hd_old_fmodf,fmodf@GLIBC_2.17");
#elif defined(__x86_64__)
__asm__(".symver r3hd_old_fmod,fmod@GLIBC_2.2.5\n.symver r3hd_old_fmodf,fmodf@GLIBC_2.2.5");
#endif
double fmod(double a, double b) { return r3hd_old_fmod(a, b); }
float fmodf(float a, float b) { return r3hd_old_fmodf(a, b); }

// 2.36
uint32_t arc4random(void) {
  uint32_t v = 0;
  while (getrandom(&v, sizeof v, 0) != (ssize_t)sizeof v) {
  }
  return v;
}

// 2.38: copy and append with a limit; the result is the length that was wanted
#define LIMITED(CHAR, COPY, APPEND)                                 \
  size_t COPY(CHAR* to, const CHAR* from, size_t size) {            \
    size_t n = 0;                                                   \
    for (; from[n]; n++)                                            \
      if (n + 1 < size) to[n] = from[n];                            \
    if (size) to[n < size ? n : size - 1] = 0;                      \
    return n;                                                       \
  }                                                                 \
  size_t APPEND(CHAR* to, const CHAR* from, size_t size) {          \
    size_t n = 0;                                                   \
    while (n < size && to[n]) n++;                                  \
    return n + COPY(to + n, from, size - n);                        \
  }
LIMITED(char, strlcpy, strlcat)
LIMITED(wchar_t, wcslcpy, wcslcat)

// 2.38: the names under which C23 programs read numbers. They differ from the old ones in one point: they also know binary ("0b101").
#define READS(TYPE, CHAR, NAME)                                                 \
  TYPE r3hd_old_##NAME(const CHAR*, CHAR**, int) __asm__(#NAME);                \
  TYPE r3hd_new_##NAME(const CHAR*, CHAR**, int) __asm__("__isoc23_" #NAME);    \
  TYPE r3hd_new_##NAME(const CHAR* s, CHAR** end, int base) { return r3hd_old_##NAME(s, end, base); }
READS(long, char, strtol)
READS(unsigned long, char, strtoul)
READS(long long, char, strtoll)
READS(unsigned long long, char, strtoull)
READS(long, wchar_t, wcstol)

int r3hd_old_vsscanf(const char*, const char*, va_list) __asm__("__isoc99_vsscanf");
int r3hd_old_vfscanf(FILE*, const char*, va_list) __asm__("__isoc99_vfscanf");
int r3hd_new_vsscanf(const char*, const char*, va_list) __asm__("__isoc23_vsscanf");
int r3hd_new_sscanf(const char*, const char*, ...) __asm__("__isoc23_sscanf");
int r3hd_new_fscanf(FILE*, const char*, ...) __asm__("__isoc23_fscanf");
int r3hd_new_vsscanf(const char* s, const char* format, va_list a) { return r3hd_old_vsscanf(s, format, a); }
int r3hd_new_sscanf(const char* s, const char* format, ...) {
  va_list a;
  va_start(a, format);
  int n = r3hd_old_vsscanf(s, format, a);
  va_end(a);
  return n;
}
int r3hd_new_fscanf(FILE* f, const char* format, ...) {
  va_list a;
  va_start(a, format);
  int n = r3hd_old_vfscanf(f, format, a);
  va_end(a);
  return n;
}
