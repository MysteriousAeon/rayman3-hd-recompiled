// The two parts of GCC 13's C++ library that the game uses and GCC 12's does not have. They are linked into each program file and stay
// private to it. Everything else comes from the system's own library, so strings and exceptions pass between the files as before.
#include <ios>
#include <string>

// 3.4.31: the slow half of string::replace, a function of its own since GCC 13
template void std::string::_M_replace_cold(char*, std::string::size_type, const char*, const std::string::size_type,
                                           const std::string::size_type);

// 3.4.32: since GCC 13 the library itself prepares std::cout and the others; before, each program file did it, like this
extern "C" void r3hd_ios_base_library_init() __asm__("_ZSt21ios_base_library_initv");
extern "C" void r3hd_ios_base_library_init() {}
__attribute__((init_priority(101))) static std::ios_base::Init r3hd_streams;
