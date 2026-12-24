"""Linux: waiting for one of several objects sleeps until one of them is signaled, instead of looking again and again.

PosixConditionBase::WaitMultiple looked at its objects, slept for 1 ms and looked again. Two faults:
  * The rest of a timeout was cut to whole milliseconds. In the last millisecond the sleep was 0, so the thread looked
    without a pause. The title's audio code waits for several objects with short timeouts all the time: its thread ("Audio
    Worker") used 44 % of a core for nothing (perf: pthread_mutex_trylock, unlock, clock_gettime).
  * A signal was noticed up to 1 ms late.

Now every signal advances a counter and wakes the threads in WaitMultiple, which sleep on that counter (futex). The counter
is read before the objects are looked at, so a signal in between is not lost. No lock is added: threads are cancelled
asynchronously here, and a cancelled thread must not leave one behind. As a safety net a sleep takes 10 ms at most. With no
thread in WaitMultiple a signal costs two atomic operations more.

src/core/threading_posix.cpp only, which Windows does not compile. Runs after r3hd_thread_teardown_patch.py, last in the
chain.
Test: tools/linux/posix_wait_test.py.
"""
from m3_runtime_patch import SDK
from m8_runtime_patch import patch_once

REL = 'src/core/threading_posix.cpp'

EDITS = [
    ('class PosixConditionBase {\n public:\n',
     '// Lets WaitMultiple sleep until any object is signaled (tools/r3hd_posix_wait_patch.py). A counter of all signals,\n'
     '// used as a futex; no lock, because threads can be cancelled at any point.\n'
     'class AnySignal {\n'
     ' public:\n'
     '  struct Waiter {\n'
     '    Waiter() { waiters_.fetch_add(1); }\n'
     '    ~Waiter() { waiters_.fetch_sub(1); }\n'
     '  };\n'
     '\n'
     '  static uint32_t Count() { return count_.load(); }\n'
     '\n'
     '  static void Notify() {\n'
     '    count_.fetch_add(1);\n'
     '#if REX_PLATFORM_LINUX\n'
     '    if (waiters_.load() != 0) {\n'
     '      syscall(SYS_futex, &count_, FUTEX_WAKE_PRIVATE, INT_MAX, nullptr, nullptr, 0);\n'
     '    }\n'
     '#endif\n'
     '  }\n'
     '\n'
     '  // Returns at the next signal after `seen` was read, after `longest`, or earlier.\n'
     '  static void Wait(uint32_t seen, std::chrono::nanoseconds longest) {\n'
     '#if REX_PLATFORM_LINUX\n'
     '    const auto ns = std::min<std::chrono::nanoseconds>(longest, std::chrono::milliseconds(10)).count();\n'
     '    timespec relative{};\n'
     '    relative.tv_nsec = static_cast<long>(std::max<long long>(ns, 1));\n'
     '    pthread_testcancel();\n'
     '    syscall(SYS_futex, &count_, FUTEX_WAIT_PRIVATE, seen, &relative, nullptr, 0);\n'
     '#else\n'
     '    std::this_thread::sleep_for(std::min<std::chrono::nanoseconds>(longest, std::chrono::milliseconds(1)));\n'
     '#endif\n'
     '  }\n'
     '\n'
     ' private:\n'
     '  static inline std::atomic<uint32_t> count_{0};\n'
     '  static inline std::atomic<uint32_t> waiters_{0};\n'
     '};\n'
     '\n'
     'class PosixConditionBase {\n public:\n'),
    ('    while (true) {\n'
     '      size_t first_signaled = std::numeric_limits<size_t>::max();\n',
     '    AnySignal::Waiter waiter;\n'
     '    while (true) {\n'
     '      const uint32_t signals = AnySignal::Count();\n'
     '      size_t first_signaled = std::numeric_limits<size_t>::max();\n'),
    ('      if (timeout == std::chrono::milliseconds::max()) {\n'
     '        std::this_thread::sleep_for(std::chrono::milliseconds(1));\n'
     '      } else {\n'
     '        auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(end_time - now);\n'
     '        auto sleep_time = std::min(remaining, std::chrono::milliseconds(1));\n'
     '        std::this_thread::sleep_for(sleep_time);\n'
     '      }\n',
     '      AnySignal::Wait(signals, end_time - now);\n'),
    (' protected:\n'
     '  inline virtual bool signaled() const = 0;\n',
     ' protected:\n'
     '  void NotifyAll() {\n'
     '    cond_.notify_all();\n'
     '    AnySignal::Notify();\n'
     '  }\n'
     '  inline virtual bool signaled() const = 0;\n'),
    ('#include <sys/syscall.h>\n', '#include <sys/syscall.h>\n#include <climits>\n#include <linux/futex.h>\n'),
]


def notify_edits(text):
    """Every place that wakes the waiters of one object now also wakes WaitMultiple."""
    head, mark, tail = text.partition('  void NotifyAll() {\n    cond_.notify_all();\n')
    assert mark, REL
    for before, after in (('    cond_.notify_all();\n', '    NotifyAll();\n'),
                          ('thread->handle_.cond_.notify_all();', 'thread->handle_.NotifyAll();')):
        assert before not in head
        tail = tail.replace(before, after)
    assert tail.count('NotifyAll();') == 7 and ' cond_.notify_all' not in tail, REL
    return head + mark + tail


if __name__ == '__main__':
    patch_once(REL, EDITS)
    path = SDK / REL
    old = path.read_text()
    new = notify_edits(old)
    if new != old:
        path.write_text(new)
        print('patched', REL, '(signals)')
