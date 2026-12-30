"""G6-P290 (D-519): the one way for a test to open a window. Extends D-425.

    import r3hd_gui_test
    if __name__ == "__main__":
        r3hd_gui_test.private(__file__)     # before the first window; also before unittest.main()

Windows: started on the desktop a person uses, the same command starts once more under tools/r3hd_isolated_run.py on a private
desktop, prints that run's output and ends with its exit code. If the private desktop cannot be made, nothing is started and the
exit code is 91. A window that is withdrawn or never shown is no exception: Tk activates it when it is made.
Linux and others: a window is opened only on a screen named in R3HD_PRIVATE_DISPLAY (a virtual one, made for the test). Any other
screen is taken out of this process's environment, and tests that need one skip themselves.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

NO_ISOLATION = 91


def allowed():
    """Whether this process may open a window now."""
    if sys.platform == "win32":
        import r3hd_isolated_run
        return os.environ.get("R3HD_ATTENDED_GUI_TEST") == "1" or r3hd_isolated_run.current_desktop_is_input() is False
    return bool(os.environ.get("DISPLAY")) and os.environ.get("R3HD_PRIVATE_DISPLAY") == os.environ["DISPLAY"]


def private(script, timeout=600):
    if allowed():
        return
    if sys.platform != "win32":
        for name in ("DISPLAY", "WAYLAND_DISPLAY"):
            os.environ.pop(name, None)
        return
    if os.environ.get("R3HD_GUI_TEST_INSIDE") == "1":   # started by the lines below and still not private
        print("REFUSED: no private desktop, so no window is opened (D-519)", file=sys.stderr)
        sys.exit(NO_ISOLATION)
    with tempfile.TemporaryDirectory(prefix="r3hd_gui_test_") as t:
        log, report = Path(t, "log"), Path(t, "report.json")
        r = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("r3hd_isolated_run.py")), "--log", str(log), "--report", str(report),
                            "--timeout", str(timeout), "--", sys.executable, "-B", str(Path(script).resolve()), *sys.argv[1:]],
                           env={**os.environ, "R3HD_GUI_TEST_INSIDE": "1"}, capture_output=True)
        text = log.read_bytes() if log.is_file() else r.stdout + r.stderr
    sys.stdout.flush()
    sys.stdout.buffer.write(text)
    sys.stdout.flush()
    print(f"R3HD_GUI_TEST private desktop, exit={r.returncode}")
    sys.exit(r.returncode)
