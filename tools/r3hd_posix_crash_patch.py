"""Linux, Android and macOS: a crash that nobody answers for ends the program and says where, instead of freezing it.

ExceptionHandlerCallback simply returned when none of its handlers took a fault (one in a graphics driver, a read at
address 0). The processor then ran into the same instruction again, for ever: the game stood still at full load, without a
message, a core dump or an end; not even SIGTERM closed it. Windows passes such a fault on and the program ends (E-781).

Now the fault goes back to whoever had the signal before, normally the system, which ends the program and may write a core
dump. One line on stderr names the instruction, the address and the library. It does so only after 1000 faults nobody took:
a fault that is gone at the next try stays without consequence, as before.

src/core/exception_handler_posix.cpp only, which Windows does not compile and no other step touches.
Test: tools/linux/posix_crash_test.py.
"""
from m3_runtime_patch import SDK  # noqa: F401
from m8_runtime_patch import patch_once

REL = 'src/core/exception_handler_posix.cpp'

EDITS = [
    ('#include <signal.h>\n\n#include <cstdint>\n#include <cstring>\n',
     '#include <fcntl.h>\n#include <signal.h>\n#include <unistd.h>\n\n#include <atomic>\n#include <cstdint>\n#include <cstring>\n'),
    ('static void ExceptionHandlerCallback(int signal_number, siginfo_t* signal_info,\n',
     '''// A fault nobody took (tools/r3hd_posix_crash_patch.py). Only functions that are allowed in a signal handler.
static void PassFaultOn(int signal_number, uint64_t pc, uint64_t address) {
  static std::atomic<uint32_t> untaken{0};
  if (untaken.fetch_add(1) + 1 != 1000) {
    return;  // again; it may be gone. Others that come after the 1000th end with the program.
  }
  char line[640];
  size_t n = 0;
  const auto text = [&](const char* s) {
    while (*s && n < sizeof(line) - 1) line[n++] = *s++;
  };
  const auto hex = [&](uint64_t v) {
    text("0x");
    int shift = 60;
    while (shift && !(v >> shift)) shift -= 4;
    for (; shift >= 0 && n < sizeof(line) - 1; shift -= 4) line[n++] = "0123456789abcdef"[(v >> shift) & 15];
  };
  text(signal_number == SIGILL ? "r3hd crashed: unknown instruction at " : "r3hd crashed: no access, instruction at ");
  hex(pc);
  text(", address ");
  hex(address);
#if REX_PLATFORM_LINUX
  // The line of /proc/self/maps that holds the instruction: "from-to rights offset device inode   path"
  if (const int maps = open("/proc/self/maps", O_RDONLY | O_CLOEXEC); maps >= 0) {
    char part[1024], entry[512];
    size_t length = 0;
    for (ssize_t got; (got = read(maps, part, sizeof(part))) > 0;) {
      for (ssize_t i = 0; i < got; ++i) {
        if (part[i] != '\\n') {
          if (length < sizeof(entry) - 1) entry[length++] = part[i];
          continue;
        }
        entry[length] = 0;
        length = 0;
        uint64_t number[3] = {};
        const char* at = entry;
        for (int k = 0; k < 3; ++k) {
          for (;; ++at) {
            const char c = *at;
            const int digit = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
            if (digit < 0) break;
            number[k] = number[k] << 4 | uint64_t(digit);
          }
          if (*at) ++at;
          if (k == 1) {
            while (*at && *at != ' ') ++at;  // the rights
            if (*at) ++at;
          }
        }
        if (pc < number[0] || pc >= number[1]) continue;
        while (*at && *at != '/' && *at != '[') ++at;
        text(", in ");
        text(*at ? at : "memory without a name");
        text(" + ");
        hex(pc - number[0] + number[2]);
      }
    }
    close(maps);
  }
#endif
  text("\\n");
  [[maybe_unused]] const ssize_t written = write(STDERR_FILENO, line, n);
  sigaction(SIGILL, &original_sigill_handler_, nullptr);
  sigaction(SIGSEGV, &original_sigsegv_handler_, nullptr);
#if REX_PLATFORM_MAC
  sigaction(SIGBUS, &original_sigbus_handler_, nullptr);
#endif
}

static void ExceptionHandlerCallback(int signal_number, siginfo_t* signal_info,
'''),
    ('#endif  // REX_ARCH\n      return;\n    }\n  }\n}\n\nvoid ExceptionHandler::Install(',
     '#endif  // REX_ARCH\n      return;\n    }\n  }\n'
     '  PassFaultOn(signal_number, ex.pc(), signal_info ? reinterpret_cast<uint64_t>(signal_info->si_addr) : 0);\n'
     '}\n\nvoid ExceptionHandler::Install('),
]

if __name__ == '__main__':
    patch_once(REL, EDITS)
