#!/usr/bin/env python3
"""G6-P200 (D-425): run an unattended GUI-capable test on an isolated, non-input desktop with verified focus safety.

Why: a hidden or withdrawn window is NOT proof of focus safety. In G6-P200 the packaging acceptance started the
packaged level editor (pythonw.exe, a withdrawn Tk root, a never-shown OpenGL window, CREATE_NO_WINDOW) on the
person's interactive desktop and interfered with a full-screen game. CREATE_NO_WINDOW only suppresses a console;
a withdrawn Tk root and a WS_POPUP window are still real top-level windows of the input desktop, and focus calls
(Tk focus_set / focus_force, SetFocus, SetForegroundWindow, a first ShowWindow) can activate them.

What this does:
  * creates a uniquely named desktop in WinSta0 (CreateDesktopW), checks it is NOT the input desktop
    (UOI_IO false), and never calls SwitchDesktop: the person's desktop is never changed or shown another one;
  * starts the command suspended on that desktop (STARTUPINFO.lpDesktop), in a job object with
    KILL_ON_JOB_CLOSE: every descendant inherits the desktop (lpDesktop NULL inherits the parent's) and the job, and
    only processes of this job are ever terminated;
  * guards the input desktop for the whole run (20 ms poll of GetForegroundWindow + its process, and an EnumWindows
    census of top-level windows): a foreground change to a process of the job, or ANY top-level window (visible or
    not) of a job process on the input desktop, is a violation;
  * attributes a window to the job by process identity, not by id alone (G6-P203, D-430): an id in the job's current
    list is a job process; an id seen in the job earlier is one unless the process now holding it provably started
    at another time than the job process first recorded under that id (Windows reuses ids). Unknown or unreadable
    creation times count as job processes; ignored matches are listed under pid_reuse_ignored in the report;
  * monitors the private desktop with an out-of-context EVENT_SYSTEM_FOREGROUND hook, so activation that the
    isolation contained is recorded as evidence (the positive control of the regression);
  * records the input desktop's foreground HWND / PID before and after; refuses rather than falling back to a
    visible or interactive run if any of this cannot be established.
It moves no cursor, injects no input and never touches a process outside its own job.

usage: r3hd_isolated_run.py --log LOG --report REPORT.json [--timeout S] [--cwd DIR] -- COMMAND [ARGS...]
Exit code: the command's exit code; 90 = a focus-safety violation; 91 = isolation could not be established
(nothing was started); 92 = timeout (the job was terminated).
"""
import ctypes
import ctypes.wintypes as wt
import json
import msvcrt
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GENERIC_ALL = 0x10000000
UOI_NAME, UOI_IO = 2, 6
CREATE_SUSPENDED, CREATE_NO_WINDOW, BELOW_NORMAL = 0x4, 0x08000000, 0x4000
CREATE_UNICODE_ENVIRONMENT = 0x400
STARTF_USESTDHANDLES = 0x100
EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0
WM_QUIT = 0x0012
JobObjectBasicProcessIdList, JobObjectExtendedLimitInformation = 3, 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
VIOLATION, NO_ISOLATION, TIMEOUT = 90, 91, 92


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
                ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE),
                ("hStdError", wt.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


WINEVENTPROC = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

user32.CreateDesktopW.restype = wt.HANDLE
user32.CreateDesktopW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
user32.OpenInputDesktop.restype = wt.HANDLE
user32.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
user32.GetThreadDesktop.restype = wt.HANDLE
user32.GetUserObjectInformationW.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
user32.SetThreadDesktop.argtypes = [wt.HANDLE]
user32.CloseDesktop.argtypes = [wt.HANDLE]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.SetWinEventHook.restype = wt.HANDLE
user32.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HMODULE, WINEVENTPROC, wt.DWORD, wt.DWORD, wt.DWORD]
user32.UnhookWinEvent.argtypes = [wt.HANDLE]
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumDesktopWindows.argtypes = [wt.HANDLE, WNDENUMPROC, wt.LPARAM]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PeekMessageW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.UINT, wt.UINT]
kernel32.CreateJobObjectW.restype = wt.HANDLE
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
kernel32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
kernel32.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p]
kernel32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
kernel32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
kernel32.CreateProcessW.argtypes = [wt.LPCWSTR, wt.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL, wt.DWORD,
                                    ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(STARTUPINFOW),
                                    ctypes.POINTER(PROCESS_INFORMATION)]
kernel32.ResumeThread.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4


def creation_time(pid):
    """A live process's creation time (FILETIME ticks), or None when it cannot be read."""
    h = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        t = [wt.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return None
        return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
    finally:
        kernel32.CloseHandle(h)


def is_job_owner(pid, live, seen, born, ctime_of=creation_time):
    """Does the live process `pid` (it owns a window now) belong to the job? Fail closed: a pid in the job's current
    list is ours; a pid seen in the job earlier is ours unless the process now holding that id provably started at
    another time than the job process recorded under it (the id was reused by an unrelated program). Unknown
    creation times (never read, or unreadable now) count as ours."""
    if pid in live:
        return True
    if pid not in seen:
        return False
    first, now = born.get(pid), ctime_of(pid)
    return first is None or now is None or now == first


def object_info(h, kind):
    if kind == UOI_IO:
        v, n = wt.BOOL(), wt.DWORD()
        ok = user32.GetUserObjectInformationW(h, UOI_IO, ctypes.byref(v), ctypes.sizeof(v), ctypes.byref(n))
        return bool(v.value) if ok else None
    buf, n = ctypes.create_unicode_buffer(256), wt.DWORD()
    ok = user32.GetUserObjectInformationW(h, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(n))
    return buf.value if ok else None


def current_desktop_is_input():
    """True when this thread's desktop receives the person's input (None if unknown). Used by GUI test entry points."""
    h = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    return object_info(h, UOI_IO) if h else None


def require_isolated_desktop(what):
    """Refuse an unattended GUI test that would run on the person's input desktop (D-425). A person-attended run may
    set R3HD_ATTENDED_GUI_TEST=1; agents never set it."""
    if os.environ.get("R3HD_ATTENDED_GUI_TEST") == "1":
        return
    io = current_desktop_is_input()
    if io is not False:
        raise SystemExit(f"REFUSED {what}: this would run GUI processes on the input desktop (UOI_IO={io}); "
                         "run it through tools/r3hd_isolated_run.py (D-425)")


def window_pid(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def enum_windows(desk=None):
    out = []

    def cb(h, _):
        out.append(h)
        return True
    proc = WNDENUMPROC(cb)
    if desk is None:
        user32.EnumWindows(proc, 0)
    else:
        user32.EnumDesktopWindows(desk, proc, 0)
    return out


class Job:
    def __init__(self):
        self.h = kernel32.CreateJobObjectW(None, None)
        if not self.h:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW")
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(self.h, JobObjectExtendedLimitInformation, ctypes.byref(info),
                                                ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject")
        self.seen = set()
        self.born = {}   # pid -> creation time when first listed (None: exited before it could be read)

    def pids(self):
        buf = (ctypes.c_ulonglong * 2050)()
        if not kernel32.QueryInformationJobObject(self.h, JobObjectBasicProcessIdList, buf, ctypes.sizeof(buf), None):
            return set(self.seen)
        n = ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[1]
        now = {int(buf[1 + i]) for i in range(n)} - {0}   # ULONG_PTR ids follow the two DWORD counts
        for pid in now - self.seen:
            self.born[pid] = creation_time(pid)
        self.seen |= now
        return now


class Isolated:
    def __init__(self):
        self.name = f"r3hd-iso-{uuid.uuid4().hex[:12]}"
        self.h = user32.CreateDesktopW(self.name, None, None, 0, GENERIC_ALL, None)
        if not self.h:
            raise OSError(ctypes.get_last_error(), "CreateDesktopW")
        if object_info(self.h, UOI_IO) is not False:
            user32.CloseDesktop(self.h)
            raise OSError(0, "the new desktop is not verifiably non-input")
        self.lpdesktop = "WinSta0\\" + self.name

    def close(self):
        user32.CloseDesktop(self.h)


def run(cmd, log, report, timeout=7200, cwd=None, guard_only=False):
    rec = {"command": [str(c) for c in cmd], "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "violations": [],
           "pid_reuse_ignored": [], "input_foreground_changes": [], "private_activations": [], "mode": "guard-only" if guard_only else "isolated"}
    try:
        desk = None if guard_only else Isolated()
        job = Job()
        ind = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        rec["input_desktop"] = object_info(ind, UOI_NAME) if ind else None
        rec["runner_desktop_is_input"] = current_desktop_is_input()
        if desk:
            rec["private_desktop"] = desk.name
            rec["private_desktop_uoi_io"] = object_info(desk.h, UOI_IO)
    except OSError as e:
        rec["refused"] = f"isolation not established: {e}"
        Path(report).write_text(json.dumps(rec, indent=1), encoding="utf-8")
        print(f"R3HD_ISOLATED_RUN REFUSED {rec['refused']}", flush=True)
        return NO_ISOLATION
    fg0 = user32.GetForegroundWindow()
    rec["foreground_before"] = {"hwnd": int(fg0 or 0), "pid": window_pid(fg0) if fg0 else 0}
    stop = threading.Event()
    my_pid = os.getpid()

    def guard():
        last = fg0
        n = 0
        while not stop.is_set():
            pids = job.pids()
            fg = user32.GetForegroundWindow()
            if fg != last:
                pid = window_pid(fg) if fg else 0
                ev = {"t": round(time.time(), 3), "hwnd": int(fg or 0), "pid": pid,
                      "ours": bool(pid) and is_job_owner(pid, pids, job.seen, job.born)}
                if pid in job.seen and not ev["ours"]:
                    rec["pid_reuse_ignored"].append({**ev, "kind": "foreground"})
                rec["input_foreground_changes"].append(ev)
                if ev["ours"]:
                    rec["violations"].append({"kind": "input_foreground_to_job_process", **ev,
                                              "class": class_name(fg)})
                last = fg
            if n % 12 == 0:  # ~250 ms window census of the input desktop (the runner thread's desktop)
                for h in enum_windows():
                    pid = window_pid(h)
                    if pid == my_pid or pid not in job.seen:
                        continue
                    v = {"kind": "job_window_on_input_desktop", "hwnd": int(h), "pid": pid,
                         "class": class_name(h), "visible": bool(user32.IsWindowVisible(h)), "live": pid in pids}
                    if not is_job_owner(pid, pids, job.seen, job.born):
                        if len(rec["pid_reuse_ignored"]) < 200 and v not in rec["pid_reuse_ignored"]:
                            rec["pid_reuse_ignored"].append(v)   # recorded, not a violation
                    elif v not in rec["violations"]:
                        rec["violations"].append(v)
            n += 1
            time.sleep(0.02)

    mon = {"tid": None}

    def private_monitor():
        mon["tid"] = kernel32.GetCurrentThreadId()
        if not user32.SetThreadDesktop(desk.h):
            rec["private_monitor"] = f"SetThreadDesktop failed {ctypes.get_last_error()}"
            return

        def cb(hook, event, hwnd, obj, child, thread, t):
            rec["private_activations"].append({"hwnd": int(hwnd or 0), "pid": window_pid(hwnd) if hwnd else 0,
                                               "class": class_name(hwnd) if hwnd else ""})
        proc = WINEVENTPROC(cb)
        hook = user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, proc, 0, 0,
                                      WINEVENT_OUTOFCONTEXT)
        rec["private_monitor"] = "hooked" if hook else f"hook failed {ctypes.get_last_error()}"
        msg = wt.MSG()
        while not stop.is_set():
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.01)
        if hook:
            user32.UnhookWinEvent(hook)

    out = open(log, "wb")
    nul = open(os.devnull, "rb")
    hout, hin = msvcrt.get_osfhandle(out.fileno()), msvcrt.get_osfhandle(nul.fileno())
    os.set_handle_inheritable(hout, True)
    os.set_handle_inheritable(hin, True)
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = desk.lpdesktop if desk else None
    si.dwFlags = STARTF_USESTDHANDLES
    si.hStdInput, si.hStdOutput, si.hStdError = hin, hout, hout
    pi = PROCESS_INFORMATION()
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(c) for c in cmd]))
    threads = [threading.Thread(target=guard, daemon=True)]
    if desk:
        threads.append(threading.Thread(target=private_monitor, daemon=True))
    for t in threads:
        t.start()
    time.sleep(0.2)
    if not kernel32.CreateProcessW(None, line, None, None, True, CREATE_SUSPENDED | CREATE_NO_WINDOW | BELOW_NORMAL,
                                   None, str(cwd) if cwd else None, ctypes.byref(si), ctypes.byref(pi)):
        stop.set()
        rec["refused"] = f"CreateProcessW failed {ctypes.get_last_error()}"
        Path(report).write_text(json.dumps(rec, indent=1), encoding="utf-8")
        print(f"R3HD_ISOLATED_RUN REFUSED {rec['refused']}", flush=True)
        return NO_ISOLATION
    if not kernel32.AssignProcessToJobObject(job.h, pi.hProcess):
        err = ctypes.get_last_error()
        kernel32.TerminateProcess(pi.hProcess, NO_ISOLATION)  # our own suspended process, never started
        stop.set()
        rec["refused"] = f"AssignProcessToJobObject failed {err}"
        Path(report).write_text(json.dumps(rec, indent=1), encoding="utf-8")
        print(f"R3HD_ISOLATED_RUN REFUSED {rec['refused']}", flush=True)
        return NO_ISOLATION
    job.seen.add(pi.dwProcessId)
    job.born[pi.dwProcessId] = creation_time(pi.dwProcessId)   # the handle stays open: this id cannot be reused
    rec["root_pid"] = pi.dwProcessId
    kernel32.ResumeThread(pi.hThread)
    t0 = time.time()
    timed_out = kernel32.WaitForSingleObject(pi.hProcess, int(timeout * 1000)) != 0
    if timed_out:
        rec["timeout"] = True
        kernel32.TerminateJobObject(job.h, TIMEOUT)   # this job's processes only
    code = wt.DWORD()
    kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    left = job.pids()
    for _ in range(0 if timed_out else 40):   # Windows' own console helper leaves a moment after the program (D-519)
        if not left:
            break
        time.sleep(0.05)
        left = job.pids()
    if left:
        rec["leftover_job_processes"] = sorted(left)
        kernel32.TerminateJobObject(job.h, TIMEOUT)
    if desk:
        rec["private_desktop_windows_at_end"] = len(enum_windows(desk.h))
    time.sleep(0.3)
    stop.set()
    for t in threads:
        t.join(timeout=5)
    fg1 = user32.GetForegroundWindow()
    rec["foreground_after"] = {"hwnd": int(fg1 or 0), "pid": window_pid(fg1) if fg1 else 0}
    rec["foreground_preserved"] = rec["foreground_after"] == rec["foreground_before"]
    rec["job_pids_seen"] = len(job.seen)
    rec["exit_code"] = code.value
    rec["seconds"] = round(time.time() - t0, 1)
    for h in (pi.hThread, pi.hProcess):
        kernel32.CloseHandle(h)
    out.close()
    nul.close()
    if desk:
        desk.close()
    verdict = "VIOLATION" if rec["violations"] else ("TIMEOUT" if timed_out else "OK")
    rec["verdict"] = verdict
    Path(report).write_text(json.dumps(rec, indent=1), encoding="utf-8")
    print(f"R3HD_ISOLATED_RUN {verdict} exit={code.value} violations={len(rec['violations'])} "
          f"input_fg_changes={len(rec['input_foreground_changes'])} (ours={sum(e['ours'] for e in rec['input_foreground_changes'])}) "
          f"private_activations={len(rec['private_activations'])} foreground_preserved={rec['foreground_preserved']} "
          f"job_pids={len(job.seen)} seconds={rec['seconds']}", flush=True)
    if rec["violations"]:
        return VIOLATION
    return TIMEOUT if timed_out else code.value


def main(argv):
    if "--" not in argv:
        print(__doc__)
        return 2
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    get = lambda k, d=None: opts[opts.index(k) + 1] if k in opts else d  # noqa: E731
    return run(cmd, get("--log"), get("--report"), float(get("--timeout", 7200)), get("--cwd"),
               guard_only="--guard-only" in opts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
