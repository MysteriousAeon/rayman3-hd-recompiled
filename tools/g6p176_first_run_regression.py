#!/usr/bin/env python3
"""G6-P176 (D-392), G6-P177 (D-393): the HD+ fresh-install default and the RecompLauncher Settings choice, offline.

Model-level checks of the one preset source (r3hd_settings.FRESH_PRESET), the engine's fresh settings, the Windows
setup wizard's preselection (static, from r3hd_setup.iss), the Linux console prompt, the portable record restore and
the RecompLauncher Settings relay lifecycle with fake processes. No game, Settings window, launcher or installer is
started. The packaged-relay checks (real portable fixture, manifest, prepare/Play dry runs) are in
g6p162_recomplauncher_regression.py.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_installer as engine  # noqa: E402
import r3hd_portable as portable  # noqa: E402
import r3hd_portable_zip as pack  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "tools/installer/r3hd_setup.iss"


class FreshDefault(unittest.TestCase):
    def setUp(self):
        self.reg = engine.presets.load_registry()

    def test_one_fresh_preset_and_it_is_the_recommended_one(self):
        self.assertEqual(engine.presets.FRESH_PRESET, "hdplus")
        self.assertIn(engine.presets.FRESH_PRESET, engine.presets.FIXED_PRESETS)
        self.assertIn("Recommended", self.reg["preset_ui"][engine.presets.FRESH_PRESET]["name"])

    def test_runtime_fallback_without_a_settings_file_stays_vanilla(self):
        # The launcher parameter defaults (play.ps1) equal the vanilla column; only new homes get HD+.
        self.assertEqual(engine.presets.resolve_presets(self.reg)["preset"], "vanilla")

    def test_fresh_hdplus_turns_gameplay_subtitles_on_through_the_resolver(self):
        hd = engine.settings_from_args("hdplus", None, (), False, fresh=True)
        van = engine.settings_from_args("vanilla", None, (), False, fresh=True)
        self.assertEqual((hd["preset"], engine.presets.resolve(self.reg, settings=hd)["values"]["gameplay_subtitles"]), ("hdplus", "all"))
        self.assertEqual(van["preset"], "vanilla")
        self.assertEqual(engine.presets.resolve(self.reg, settings=van)["values"]["gameplay_subtitles"], "original")
        # D-549: an older HD+ file without the choice has them on; a stored Off stays off
        for stored, want in (({}, "all"), ({"gameplay_subtitles": "original"}, "original")):
            file = {"schema": 3, "preset": "hdplus", "preferences": stored}
            self.assertEqual(engine.presets.resolve(self.reg, settings=file)["values"]["gameplay_subtitles"], want)
        out = engine.presets.resolve(self.reg, settings=hd)
        for key, s in self.reg["settings"].items():
            if engine.presets.scope(s) == "preset":
                self.assertEqual(out["values"][key], s["hdplus"], key)  # HD+ is unchanged, not redefined

    def test_explicit_custom_and_vanilla_stay_authoritative(self):
        c = engine.settings_from_args("custom", "vanilla", (), False, fresh=True)
        self.assertEqual((c["preset"], c["base"]), ("custom", "vanilla"))
        self.assertEqual(engine.settings_from_args("vanilla", None, (), False, fresh=True)["preset"], "vanilla")


class WindowsSetupWizard(unittest.TestCase):
    """Static: the compiled wizard is not run here (an attended or ISCC check remains)."""

    def setUp(self):
        self.text = ISS.read_text(encoding="utf-8-sig")

    def test_order_and_hdplus_preselection(self):
        adds = re.findall(r"PresetPage\.Add\(CustomMessage\('(\w+)'\)\)", self.text)
        self.assertEqual(adds, ["PresetVanilla", "PresetHdplus", "PresetCustom", "PresetKeep"])
        self.assertIn("PresetPage.SelectedValueIndex := 1;", self.text)
        self.assertNotIn("PresetPage.SelectedValueIndex := 0;", self.text)
        # a new folder never keeps "Keep": it falls back to HD+; an installed one preselects Keep (index 3)
        self.assertIn("if (PresetPage.SelectedValueIndex = 3) and not Installed then PresetPage.SelectedValueIndex := 1;",
                      self.text)
        self.assertIn("else if Installed and not PresetVisited then PresetPage.SelectedValueIndex := 3;", self.text)
        self.assertRegex(self.text, r"1: Result := ' --preset hdplus';")

    def test_silent_install_still_needs_an_explicit_preset(self):
        # /PRESET absent -> no --preset: the engine refuses a new home (PRESET_REQUIRED), keeps an existing choice.
        self.assertIn("if ExpandConstant('{param:PRESET|}') <> '' then begin", self.text)
        self.assertIn('raise Refusal("PRESET_REQUIRED"', (ROOT / "tools/r3hd_installer.py").read_text(encoding="utf-8"))

    def test_labels_say_recommended(self):
        for isl, word in (("r3hd_en.isl", "Recommended"), ("r3hd_tr.isl", "Önerilen")):
            line = next(l for l in (ROOT / "tools/installer" / isl).read_text(encoding="utf-8-sig").splitlines()
                        if l.startswith("PresetHdplus="))
            self.assertIn(word, line)


class LinuxPrompt(unittest.TestCase):
    def ask(self, *answers):
        it = iter(answers)
        return portable.ask_preset(lambda *_: None, ask=lambda prompt: (self.prompts.append(prompt), next(it))[1])

    def setUp(self):
        self.prompts = []

    def test_enter_takes_hdplus_and_explicit_answers_win(self):
        self.assertEqual(self.ask(""), "hdplus")
        self.assertIn("Enter = 2", self.prompts[-1])
        self.assertEqual(self.ask("1"), "vanilla")
        self.assertEqual(self.ask("3"), "custom")
        self.assertEqual(self.ask("x", "2"), "hdplus")


class RecordedSettings(unittest.TestCase):
    def test_only_a_resolving_record_is_restored(self):
        good = engine.settings_from_args("vanilla", None, (), False, fresh=True)
        self.assertEqual(portable.recorded_settings({"settings": good}), good)
        self.assertIsNone(portable.recorded_settings(None))
        self.assertIsNone(portable.recorded_settings({}))
        self.assertIsNone(portable.recorded_settings({"settings": {"schema": 2, "preset": "nonsense"}}))
        self.assertIsNone(portable.recorded_settings({"settings": "x"}))


class FakeWindow:
    def __init__(self, pid, polls, code, on_close=None):
        self.pid, self._polls, self.code, self.returncode, self.on_close = pid, polls, code, None, on_close

    def poll(self):
        if self._polls > 0:
            self._polls -= 1
            return None
        if self.returncode is None and self.on_close:
            self.on_close()
        self.returncode = self.code
        return self.code


class FakeProcesses:
    """Scripted supervisors: pid -> (running, exit code); a pid missing from the table cannot be opened."""

    def __init__(self, table):
        self.table, self.opened, self.closed, self.waited = table, [], [], []

    def open(self, pid):
        if pid not in self.table:
            return None
        self.opened.append(pid)
        return pid

    def running(self, h):
        return self.table[h][0]

    def wait(self, h):
        self.waited.append(h)
        return self.table[h][1]

    def close(self, h):
        self.closed.append(h)


class SettingsRelay(unittest.TestCase):
    """The --open-settings lifecycle (G6-P176/G6-P177): scripted session records and processes, nothing is started."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="g6p177_")
        self.home = Path(self.tmp.name)
        (self.home / "app").mkdir()
        (self.home / "app/r3hd_launcher.exe").write_bytes(b"synthetic")

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, stamp, pid, ended=False, raw=None):
        d = self.home / "sessions" / stamp
        d.mkdir(parents=True, exist_ok=True)
        # play.ps1 writes UTF-8 with a BOM (Windows PowerShell 5.1 Set-Content -Encoding UTF8)
        text = raw if raw is not None else json.dumps({"session": stamp, "supervisor_pid": pid, "profile": "default"})
        (d / "launch.json").write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
        if ended:
            (d / "session.json").write_bytes(b"\xef\xbb\xbf{}")

    def relay(self, procs, steps=(), polls=2, code=0, on_close=None):
        calls, steps = [], list(steps)

        def popen(args, **kw):
            with engine.Lock(self.home):  # nothing may hold the home lock while the window is open: its Save takes it
                pass
            calls.append((args, kw))
            return FakeWindow(10, polls, code, on_close)

        def sleep(_):
            if steps:
                steps.pop(0)()
        rc = portable.recomplauncher_settings(self.home, popen=popen, procs=procs, sleep=sleep,
                                              out=lambda *a, **k: None)
        return rc, calls

    def test_closing_settings_ends_the_session_and_starts_nothing(self):
        procs = FakeProcesses({})
        rc, calls = self.relay(procs)
        self.assertEqual(rc, 0)
        self.assertEqual(calls[0][0], [str(self.home / "app/r3hd_launcher.exe")])  # the window, no --play
        self.assertEqual(calls[0][1]["cwd"], self.home)
        self.assertEqual(procs.opened, [])

    def test_a_clean_game_from_settings_returns_0_and_a_crash_returns_1(self):
        for game_exit, expected in ((0, 0), (0xC0000005, 1), (1, 1)):
            shutil.rmtree(self.home / "sessions", ignore_errors=True)
            procs = FakeProcesses({20: (True, game_exit)})
            rc, _ = self.relay(procs, [lambda: self.session("20261206-100000", 20)])
            self.assertEqual(rc, expected, game_exit)
            self.assertEqual((procs.waited, procs.closed), ([20], [20]))

    def test_the_running_session_decides_and_an_ended_one_is_not_followed(self):
        # A start that failed and ended while the window stayed open, then a running one: the running one decides.
        procs = FakeProcesses({20: (False, 1), 21: (True, 0)})
        rc, _ = self.relay(procs, [lambda: self.session("20261206-100000", 20, ended=True),
                                   lambda: self.session("20261206-100005", 21)], polls=3)
        self.assertEqual(rc, 0)
        self.assertEqual(procs.waited, [21])
        self.assertIn(20, procs.closed)  # opened, then dropped: its session.json was already written
        shutil.rmtree(self.home / "sessions")
        procs = FakeProcesses({20: (False, 1)})
        self.assertEqual(self.relay(procs, [lambda: self.session("20261206-100000", 20, ended=True)])[0], 0)
        self.assertEqual(procs.waited, [])  # the failure was shown in the window; closing it ends cleanly

    def test_the_latest_running_session_decides(self):
        procs = FakeProcesses({20: (True, 0), 21: (True, 3)})
        rc, _ = self.relay(procs, [lambda: self.session("20261206-100000", 20),
                                   lambda: self.session("20261206-100007", 21)], polls=3)
        self.assertEqual(rc, 1)
        self.assertEqual(sorted(procs.waited), [20, 21])

    def test_a_session_written_as_the_window_closes_is_still_followed(self):
        procs = FakeProcesses({22: (True, 5)})
        rc, _ = self.relay(procs, on_close=lambda: self.session("20261206-100009", 22))
        self.assertEqual(rc, 1)

    def test_an_incomplete_record_is_read_again(self):
        procs = FakeProcesses({23: (True, 0)})
        rc, _ = self.relay(procs, [lambda: self.session("20261206-100000", None, raw='{"session": "2026'),
                                   lambda: self.session("20261206-100000", 23)], polls=3)
        self.assertEqual((rc, procs.waited), (0, [23]))

    def test_older_sessions_and_unopenable_supervisors_are_not_followed(self):
        self.session("20261205-090000", 40)  # from before this window: another Play of this home, not this one
        procs = FakeProcesses({40: (True, 1)})
        rc, _ = self.relay(procs, [lambda: self.session("20261206-100000", 41)])  # 41 cannot be opened (gone)
        self.assertEqual(rc, 0)
        self.assertEqual(procs.opened, [])
        for bad in ('{"supervisor_pid": true}', '{"supervisor_pid": "12"}', '{"supervisor_pid": 0}', "[]"):
            self.assertIsNone(portable.session_supervisor(self._raw(bad)), bad)

    def _raw(self, text):
        self.session("20261206-110000", None, raw=text)
        return self.home / "sessions" / "20261206-110000"

    def test_a_window_that_cannot_read_the_home_is_a_pre_start_refusal(self):
        self.assertEqual(self.relay(FakeProcesses({}), code=2)[0], 2)

    def test_missing_settings_program_is_refused(self):
        (self.home / "app/r3hd_launcher.exe").unlink()
        with self.assertRaises(engine.Refusal) as e:
            portable.recomplauncher_settings(self.home, popen=lambda *a, **k: self.fail("started"))
        self.assertEqual(e.exception.code, "PORTABLE_DAMAGED")

    def test_dry_run_starts_nothing(self):
        out = []
        self.assertEqual(portable.recomplauncher_settings(
            self.home, dry_run=True, popen=lambda *a, **k: self.fail("started"), out=lambda *a, **k: out.append(a[0])),
            0)
        self.assertIn("SETTINGS DRY RUN", out[0])

    def test_no_process_name_wait_termination_or_ctypes(self):
        source = (ROOT / "tools/r3hd_portable.py").read_text(encoding="utf-8")
        body = source[source.index("class WindowsProcesses:"):source.index("def recomplauncher_prepare(")]
        for banned in ("game_running", '"r3hd.exe"', "TerminateProcess", "taskkill", ".kill(", ".terminate(",
                       "Toolhelp32", "tasklist"):
            self.assertNotIn(banned, body)
        # D-393: the shipped Windows embeddable runtime has no ctypes (G6-P177 real-app finding); _winapi only.
        # (linux_runtime_versions uses ctypes with the Linux system Python, which has it.)
        self.assertNotRegex(body, r"(import|from) ctypes|WinDLL|windll")
        self.assertIn("import _winapi", body)

    def test_play_ps1_records_its_own_process_before_the_game_starts(self):
        play = (ROOT / "tools/play.ps1").read_text(encoding="utf-8-sig")
        record = play.index("supervisor_pid = $PID")
        self.assertLess(record, play.index("'launch.json'", record))
        self.assertLess(record, play.index("Start-R3hdGameProcess $exe"))  # the game's start comes after the record


@unittest.skipUnless(os.name == "nt", "Windows processes")
class SettingsRelayRealProcesses(unittest.TestCase):
    """Real, windowless processes (CREATE_NO_WINDOW, below normal): a stand-in for the Settings window starts a real
    powershell.exe 'supervisor' that writes this home's session record as play.ps1 does; an unrelated powershell.exe,
    an unrelated process named r3hd.exe and another installation's running session exist beside it."""
    FLAGS = 0x08000000 | 0x4000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="g6p177_real_")
        self.home = Path(self.tmp.name) / "home"
        (self.home / "app").mkdir(parents=True)
        (self.home / "app/r3hd_launcher.exe").write_bytes(b"synthetic")
        self.ps = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
        self.others = []

    def tearDown(self):
        for p in self.others:
            p.wait(60)  # every helper ends by itself; nothing is killed
        self.tmp.cleanup()

    def supervisor(self, home, stamp, game_exit, game_seconds):
        d = str(home / "sessions" / stamp).replace("'", "''")
        return [self.ps, "-NoProfile", "-NonInteractive", "-Command",
                f"New-Item -ItemType Directory -Path '{d}' -Force | Out-Null; "
                f"[ordered]@{{ session = '{stamp}'; supervisor_pid = $PID }} | ConvertTo-Json | "
                f"Set-Content -LiteralPath (Join-Path '{d}' 'launch.json') -Encoding UTF8; "
                f"Start-Sleep -Milliseconds {int(game_seconds * 1000)}; "
                f"'{{}}' | Set-Content -LiteralPath (Join-Path '{d}' 'session.json') -Encoding UTF8; exit {game_exit}"]

    def window(self, stamp, game_exit, game_seconds, close_after):
        # The stand-in starts its 'supervisor' and exits after close_after seconds, as the Settings window closes
        # itself once the game exists.
        args = self.supervisor(self.home, stamp, game_exit, game_seconds)
        code = (f"import subprocess,time; subprocess.Popen({args!r},creationflags={self.FLAGS},stdin=subprocess.DEVNULL,"
                f"stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); time.sleep({close_after})")
        return lambda a, **kw: subprocess.Popen([sys.executable, "-c", code], creationflags=self.FLAGS,
                                                stdin=subprocess.DEVNULL)

    def unrelated(self, seconds):
        self.others.append(subprocess.Popen([self.ps, "-NoProfile", "-NonInteractive", "-Command",
                                             f"Start-Sleep -Seconds {seconds}; exit 9"], creationflags=self.FLAGS))
        fake_game = Path(self.tmp.name) / "other install" / "r3hd.exe"
        fake_game.parent.mkdir(exist_ok=True)
        shutil.copyfile(sys.executable, fake_game)  # an unrelated process with the game's image name
        self.others.append(subprocess.Popen([str(fake_game), "-c", f"import time; time.sleep({seconds})"],
                                            creationflags=self.FLAGS))
        # another installation's live session (its own sessions folder), ending unclean
        self.others.append(subprocess.Popen(self.supervisor(Path(self.tmp.name) / "other install", "other", 4, seconds),
                                            creationflags=self.FLAGS, stdin=subprocess.DEVNULL))

    def run_relay(self, popen):
        began = time.monotonic()
        rc = portable.recomplauncher_settings(self.home, popen=popen, out=lambda *a, **k: None)
        return rc, time.monotonic() - began

    def test_the_real_supervisor_result_is_returned(self):
        self.unrelated(30)
        rc, took = self.run_relay(self.window("a1", 0, 5, 2.0))
        self.assertEqual(rc, 0)
        self.assertGreater(took, 4.0)   # waited for the exact supervisor, not just the window
        self.assertLess(took, 20)       # and not for the unrelated processes or the other installation (30 s)
        rc, took = self.run_relay(self.window("a2", 3, 4, 2.0))
        self.assertEqual(rc, 1)         # an unclean game exit reaches RecompLauncher as 1
        self.assertLess(took, 20)

    def test_closing_the_window_ignores_unrelated_processes(self):
        self.unrelated(20)
        code = "import time; time.sleep(1.0)"
        rc, took = self.run_relay(lambda args, **kw: subprocess.Popen([sys.executable, "-c", code],
                                                                      creationflags=self.FLAGS))
        self.assertEqual(rc, 0)
        self.assertLess(took, 10)


@unittest.skipUnless(os.environ.get("R3HD_SHIPPED_PYTHON"), "set R3HD_SHIPPED_PYTHON to a package's app/python/python.exe")
class ShippedRuntime(unittest.TestCase):
    """G6-P177 real-app finding: the package's embeddable Python has no ctypes. The relay's process calls run there."""

    def test_process_calls_work_in_the_shipped_runtime(self):
        code = ("import subprocess,sys; sys.path.insert(0, sys.argv[1]); import r3hd_portable as p; w = p.WindowsProcesses(); "
                "c = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(1.5); raise SystemExit(7)'], "
                "creationflags=0x08000000); h = w.open(c.pid); r = w.running(h); x = w.wait(h); w.close(h); "
                "print(r, x, w.open(0) is None, 'ctypes' in sys.modules)")
        out = subprocess.run([os.environ["R3HD_SHIPPED_PYTHON"], "-I", "-B", "-c", code, str(ROOT / "tools")],
                             capture_output=True, text=True, timeout=60, creationflags=0x08000000)
        self.assertEqual(out.stdout.split(), ["True", "7", "True", "False"], out.stderr[-2000:])
        probe = subprocess.run([os.environ["R3HD_SHIPPED_PYTHON"], "-I", "-c", "import ctypes"], capture_output=True,
                               timeout=60, creationflags=0x08000000)
        self.assertNotEqual(probe.returncode, 0)  # the premise: ctypes really is absent there


class ManifestContract(unittest.TestCase):
    def setUp(self):
        self.raw = pack.RECOMPLAUNCHER_SOURCE.read_bytes()
        self.meta = json.loads(self.raw)
        self.members = {"app/python/pythonw.exe", "app/python/python.exe", "app/tools/r3hd_portable.py",
                        "app/r3hd_launcher.exe"}

    def check(self, meta, members=None):
        pack.check_recomplauncher(json.dumps(meta).encode(), members or self.members, b"[switch]$RecompLauncher")

    def test_profile_option_and_settings_choice(self):
        (option,) = self.meta["prepare"]["options"]
        self.assertEqual((option["args"], option["default"]), (["--first-profile=vanilla"], False))
        self.assertIn("new setup only", option["note"])
        first = self.meta["settings"][0]
        self.assertEqual((first["id"], first["in"]), ("on_play", "args"))
        self.assertEqual([c["args"] for c in first["choices"]], [[], ["--open-settings"]])  # Play stays direct
        self.assertNotIn("config", self.meta)  # no launcher-written settings.json (D-387)
        self.assertNotIn("actions", self.meta)
        self.check(self.meta)

    def test_packer_refuses_arguments_the_relay_does_not_accept(self):
        bad = json.loads(self.raw)
        bad["prepare"]["options"][0]["args"] = ["--first-profile=custom"]
        with self.assertRaises(ValueError):
            self.check(bad)
        bad = json.loads(self.raw)
        bad["settings"][0]["choices"][1]["args"] = ["--preset=vanilla"]
        with self.assertRaises(ValueError):
            self.check(bad)
        with self.assertRaises(ValueError):
            self.check(self.meta, self.members - {"app/r3hd_launcher.exe"})

    def test_relay_parser_accepts_every_manifest_argument(self):
        for s in self.meta["settings"]:
            for c in s["choices"]:
                for a in c["args"]:
                    self.assertTrue(a.split("=")[0] in ("--render-scale", "--vsync", "--open-settings"), a)


if __name__ == "__main__":
    unittest.main(verbosity=2)
