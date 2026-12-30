#!/usr/bin/env python3
"""G6-P200 (D-425) regression: a hidden/withdrawn GUI window is not focus safety; unattended GUI tests run isolated.

Demonstrated failure: the v1.6.0 packaging acceptance started the packaged level editor (pythonw.exe, withdrawn Tk
root, CREATE_NO_WINDOW) on the person's input desktop and interfered with a full-screen game. A withdrawn Tk root
still makes its TkTopLevel wrapper the foreground window of its desktop at startup.

Checks (every GUI process here runs on a private non-input desktop; nothing is created on the input desktop, no
cursor is moved, no input is injected, the active desktop is never switched):
  1. mechanism, contained: a withdrawn-Tk child and its Tk grandchild, run by tools/r3hd_isolated_run.py, both
     activate TkTopLevel windows on the private desktop (recorded by the hook) while the input desktop's foreground
     HWND/PID are unchanged and no violation is recorded; the grandchild inherited the desktop and the job;
  2. detection, fail closed: inside an isolated desktop the runner in --guard-only mode (the runner's own desktop
     plays the "input desktop") flags the Tk window of its job and exits 90;
  3. refusal: the acceptance guard refuses on the input desktop and passes inside an isolated run;
  4. source invariants: the package/editor acceptance entry points and the installed-editor holder call the guard;
     the runner contains no SwitchDesktop / SendInput / SetCursorPos / keybd_event / mouse_event; AGENTS.md
     states the rule.
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tools" / "r3hd_isolated_run.py"
MF = ROOT / "tools" / "experiments" / "modding_feasibility"
checks = failures = 0

TK_CHILD = r'''
import subprocess, sys, tkinter as tk
r = tk.Tk(); r.withdraw(); r.update()
if len(sys.argv) > 1 and sys.argv[1] == "spawn":
    subprocess.run([sys.executable, __file__], timeout=60)
r.after(600, r.destroy); r.mainloop()
'''


def check(name, ok, detail=""):
    global checks, failures
    checks += 1
    failures += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail and not ok else ""), flush=True)


def isolated(tmp, tag, cmd, extra=()):
    log, rep = tmp / f"{tag}.log", tmp / f"{tag}.json"
    p = subprocess.run([sys.executable, str(RUNNER), *extra, "--log", str(log), "--report", str(rep), "--timeout",
                        "120", "--", *cmd], capture_output=True, text=True, timeout=300)
    rec = json.loads(rep.read_text(encoding="utf-8")) if rep.is_file() else {}
    return p.returncode, rec, (log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""), p.stdout


# Programs for people: they may open windows. Every other tracked Python file that can must go through the guard (D-519).
PROGRAMS = {"tools/linux/r3hd_settings_gui.py", "tools/r3hd_level_editor.py", "tools/r3hd_saves_window.py", "tools/r3hd_scene_view.py",
            "tools/r3hd_workshop.py", "tools/save_converter/convert_gui.py", "tools/portability/setup_device_window.py",
            "tools/r3hd_scene_gl.py"}   # the last is the library behind the 3D window
OPENS = re.compile(r"\bTk\(\)|\.Context\(|R3HD_GUI_SMOKE")
GUARDS = ("r3hd_gui_test.private(", "require_isolated_desktop(", "require_isolation(", "RUNNER")
# What would act on the person's own desktop. A name that only a check of its absence holds is written there as text.
FORBIDDEN = ("SendInput", "SetCursorPos", "mouse_event", "keybd_event", "SwitchDesktop", "pyautogui", "SendKeys", "AppActivate",
             "AttachThreadInput", "SwitchToThisWindow", "SetForegroundWindow")


def unguarded(text):
    return bool(OPENS.search(text)) and not any(g in text for g in GUARDS)


def calls(text):
    """The forbidden functions that this source calls: names and attributes, not words in texts and comments."""
    found = set()
    for n in ast.walk(ast.parse(text)):
        name = n.func.attr if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) else \
            n.func.id if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) else ""
        if name in FORBIDDEN:
            found.add(name)
    return found


def windows():
    sys.path.insert(0, str(ROOT / "tools"))
    files = subprocess.run(["git", "ls-files", "tools/*.py"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    text = {f: (ROOT / f).read_text(encoding="utf-8-sig") for f in files if (ROOT / f).is_file()}
    check("5a every test that can open a window goes through the guard", not (bad := [
        f for f, s in text.items() if f not in PROGRAMS and unguarded(s)]), bad)
    check("5b no tool calls a function that moves the pointer, types or takes the focus of the desktop", not (bad := {
        f: c for f, s in text.items() if (c := calls(s))}), bad)
    check("5c the check itself finds an unguarded window and a forbidden call",
          unguarded("import tkinter as tk\nr = tk.Tk()\nr.withdraw()\n") and calls("user32.SetForegroundWindow(h)") == {"SetForegroundWindow"}
          and not calls("x = 'SetForegroundWindow'"))
    import r3hd_isolated_run as iso
    here_input = iso.current_desktop_is_input()
    with tempfile.TemporaryDirectory(prefix="g6p290_") as t:
        test = Path(t, "test.py")
        test.write_text("import sys\nsys.path.insert(0, r'%s')\nimport r3hd_gui_test\nr3hd_gui_test.private(__file__)\n"
                        "import r3hd_isolated_run as i\nprint('INPUT', i.current_desktop_is_input(), sys.argv[1:])\nsys.exit(7)\n" % (ROOT / "tools"),
                        encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in ("R3HD_ATTENDED_GUI_TEST", "R3HD_GUI_TEST_INSIDE")}
        p = subprocess.run([sys.executable, str(test), "a b"], capture_output=True, text=True, env=env, timeout=120)
        check("5d a test started on the person's desktop runs on a private one, with its arguments, output and exit code",
              p.returncode == 7 and "INPUT False ['a b']" in p.stdout and ("private desktop" in p.stdout) == bool(here_input), p.stdout + p.stderr)
        if here_input:
            p = subprocess.run([sys.executable, str(test)], capture_output=True, text=True, env={**env, "R3HD_GUI_TEST_INSIDE": "1"}, timeout=120)
            check("5e without a private desktop it refuses and starts nothing", p.returncode == 91 and "INPUT" not in p.stdout, (p.returncode, p.stdout))


def main():
    with tempfile.TemporaryDirectory(prefix="g6p200_focus_") as t:
        tmp = Path(t)
        child = tmp / "tk_child.py"
        child.write_text(TK_CHILD, encoding="utf-8")

        for turn in range(3):   # a person who changes windows meanwhile says nothing about the run: then once more
            code, rec, _, out = isolated(tmp, f"contained{turn or ''}", [sys.executable, str(child), "spawn"])
            if rec.get("foreground_preserved") is True or code != 0 or any(e["ours"] for e in rec.get("input_foreground_changes", [])):
                break
        acts = [a for a in rec.get("private_activations", []) if a.get("class") == "TkTopLevel"]
        check("1a isolated run exits 0 with zero violations", code == 0 and rec.get("violations") == [], out)
        check("1b private desktop verified non-input and hooked",
              rec.get("private_desktop_uoi_io") is False and rec.get("private_monitor") == "hooked", rec)
        check("1c the withdrawn Tk roots of child AND grandchild activated (mechanism reproduced, contained)",
              len({a["pid"] for a in acts}) >= 2, acts)
        check("1d input desktop foreground HWND/PID preserved, no foreground change to a job process",
              rec.get("foreground_preserved") is True
              and not any(e["ours"] for e in rec.get("input_foreground_changes", [])), rec.get("foreground_before"))
        check("1e the grandchild inherited the job (>= 2 job processes seen, none left over)",
              rec.get("job_pids_seen", 0) >= 2 and not rec.get("leftover_job_processes"), rec.get("job_pids_seen"))

        inner_rep = tmp / "inner.json"
        code, rec, log, out = isolated(tmp, "detect", [sys.executable, str(RUNNER), "--guard-only", "--log",
                                                       str(tmp / "inner.log"), "--report", str(inner_rep),
                                                       "--timeout", "60", "--", sys.executable, str(child), "spawn"])
        inner = json.loads(inner_rep.read_text(encoding="utf-8")) if inner_rep.is_file() else {}
        kinds = {v["kind"] for v in inner.get("violations", [])}
        wpids = {v["pid"] for v in inner.get("violations", []) if v["kind"] == "job_window_on_input_desktop"}
        check("2a guard-only runner flags job windows on its own desktop and fails closed (exit 90)",
              code == 90 and "job_window_on_input_desktop" in kinds, (code, kinds, log[-300:]))
        check("2c the census also flags the grandchild's window (job membership, not just the root pid)",
              len(wpids - {inner.get("root_pid")}) >= 1, (wpids, inner.get("root_pid")))
        check("2b the outer isolation recorded no violation on the real input desktop",
              rec.get("violations") == [] and rec.get("foreground_preserved") is True, rec.get("violations"))

        probe = ("import sys; sys.path.insert(0, r'%s'); import g6p31_package_acceptance as g; "
                 "g.require_isolation('probe'); print('ALLOWED')" % MF)
        env_free = {k: v for k, v in __import__("os").environ.items() if k != "R3HD_ATTENDED_GUI_TEST"}
        sys.path.insert(0, str(ROOT / "tools"))
        import r3hd_isolated_run as iso
        here_input = iso.current_desktop_is_input()
        p = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=env_free, timeout=60)
        if here_input:
            check("3a the acceptance guard refuses on the input desktop",
                  p.returncode != 0 and "REFUSED" in (p.stderr + p.stdout), p.stdout + p.stderr)
        else:
            check("3a (running isolated) the guard allows a non-input desktop", "ALLOWED" in p.stdout, p.stderr)
        code, rec, log, out = isolated(tmp, "guard_ok", [sys.executable, "-c", probe])
        check("3b the acceptance guard allows an isolated run", code == 0 and "ALLOWED" in log, log[-300:])

    src = {n: (MF / n).read_text(encoding="utf-8") for n in
           ("g6p31_package_acceptance.py", "g6p36_release_acceptance.py", "g6p39_release_acceptance.py")}
    check("4a g6p31/g6p36/g6p39 main() call the isolation guard",
          all('require_isolation("G6-P' in s for s in src.values()))
    s36 = src["g6p36_release_acceptance.py"]
    check("4b the installed-editor holder is guarded before its Popen",
          0 <= s36.find('require_isolation("the installed editor holder")') < s36.find("holder = subprocess.Popen"))
    runner = RUNNER.read_text(encoding="utf-8")
    code_only = "\n".join(l for l in runner.splitlines() if not l.lstrip().startswith("#"))
    body = code_only.split('"""', 2)[2]
    check("4c the runner never switches desktops, injects input or moves the cursor",
          not any(w in body for w in ("SwitchDesktop", "SendInput", "SetCursorPos", "keybd_event", "mouse_event")))
    windows()
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    check("4d AGENTS.md states that hidden windows are not focus safety (D-425)",
          "D-425" in agents and "r3hd_isolated_run.py" in agents)

    print(f"G6P200_FOCUS_SAFETY_REGRESSION {'PASS' if failures == 0 else 'FAIL'} pass={checks - failures} "
          f"fail={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
