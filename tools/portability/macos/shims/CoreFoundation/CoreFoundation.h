// Stand-in for the compile check only: the two functions the runtime uses. A real Mac has this header.
#pragma once
typedef const struct __CFString* CFStringRef;
typedef const void* CFPropertyListRef;
typedef const struct __CFBoolean* CFBooleanRef;
typedef unsigned char Boolean;
#ifdef __cplusplus
extern "C" {
#endif
extern const CFBooleanRef kCFBooleanFalse;
extern const CFStringRef kCFPreferencesCurrentApplication;
CFStringRef __CFStringMakeConstantString(const char* text);
#define CFSTR(text) __CFStringMakeConstantString(text)
void CFPreferencesSetAppValue(CFStringRef key, CFPropertyListRef value, CFStringRef application);
Boolean CFPreferencesAppSynchronize(CFStringRef application);
#ifdef __cplusplus
}
#endif
