#pragma once

// Lines NAME=VALUE; # starts a comment. Only names that begin with R3HD_ count, so that a file on the console cannot
// change anything else. No memory is asked for: this runs before the program starts.

#include <cstring>

namespace r3hd_ps4_settings {

inline char* Trim(char* a, char* z) {
  while (a < z && (*a == ' ' || *a == '\t')) ++a;
  while (z > a && (z[-1] == ' ' || z[-1] == '\t' || z[-1] == '\r')) --z;
  *z = 0;
  return a;
}

template <class F>
void ForEach(const char* text, F&& use) {
  char line[256];
  while (*text) {
    const char* end = std::strchr(text, '\n');
    const size_t length = end ? size_t(end - text) : std::strlen(text);
    if (length < sizeof(line)) {
      std::memcpy(line, text, length);
      line[length] = 0;
      char* const equals = std::strchr(line, '=');
      if (equals) {
        char* const name = Trim(line, equals);
        char* const value = Trim(equals + 1, line + length);
        if (!std::strncmp(name, "R3HD_", 5) && *value) use(name, value);
      }
    }
    if (!end) break;
    text = end + 1;
  }
}

}  // namespace r3hd_ps4_settings
