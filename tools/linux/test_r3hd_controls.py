#!/usr/bin/env python3
"""G6-P264 (D-491): keys and controller buttons in the Linux Settings window, against the real engine.

  python3 tools/linux/test_r3hd_controls.py        (the window's part needs tkinter and a virtual X11 screen named in R3HD_PRIVATE_DISPLAY)
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import r3hd_controls as C  # noqa: E402
import r3hd_installer as engine  # noqa: E402
import r3hd_settings_gui as G  # noqa: E402
from test_r3hd_settings_gui import fresh, saved  # noqa: E402

import r3hd_gui_test  # noqa: E402

DISPLAY = sys.platform.startswith("linux") and r3hd_gui_test.allowed()   # D-519: a virtual screen named in R3HD_PRIVATE_DISPLAY
KEYSYMS = {"a": "A", "z": "Z", "1": "1", "0": "0", "F1": "F1", "F10": "F10", "F11": "F11", "F12": "F12", "space": "Space",
           "Escape": "Escape", "Return": "Return", "KP_Enter": "Return", "Shift_L": "Shift", "Shift_R": "Shift",
           "Control_L": "Control", "Control_R": "Control", "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
           "Home": "Home", "End": "End", "Prior": "PageUp", "Next": "PageDown", "Insert": "Insert", "Delete": "Delete",
           "KP_Divide": "NumpadSlash", "KP_Add": "NumpadPlus", "KP_Multiply": "NumpadStar", "KP_Begin": "Numpad5",
           "minus": "Minus", "comma": "Comma", "Tab": "Tab", "BackSpace": "Backspace", "Caps_Lock": "CapsLock"}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = fresh(tmp.name, "hdplus")
        self.m = G.Model(self.home)

    @property
    def c(self):
        return self.m.controls

    def save(self):
        """Saves, and checks that a launch then uses exactly what the window showed."""
        shown, pad = {i: list(v) for i, v in self.c.keys.items()}, dict(self.c.pad)
        ok, message = self.m.save()
        self.assertTrue(ok, message)
        self.assertEqual(self.c.keys, shown)
        self.assertEqual(self.c.pad, pad)
        self.assertEqual(engine.keyboard_state(self.home)["state"] == "invalid", False)
        return saved(self.home)


class Keys(Case):
    def test_unchanged_controls_are_not_written(self):
        self.m.set_value("brightness", "120")
        data = self.save()
        self.assertNotIn("keyboard", data)
        self.assertNotIn("controller", data)

    def test_a_free_key(self):
        self.assertEqual(self.c.assign_key("a", 1, "H")[0], True)
        self.assertEqual(self.save()["keyboard"], {"layout": "modern", "keys": {"a": ["Space", "H"]}})
        self.assertIn("--keybind_a=Space,H", engine.keyboard_state(self.home)["args"])

    def test_a_key_in_use_swaps(self):
        done, message = self.c.assign_key("a", 0, "R")   # Look Mode's key
        self.assertTrue(done and "swapped" in message, message)
        self.assertEqual((self.c.keys["a"], self.c.keys["y"]), (["R", ""], ["Space", ""]))
        self.save()

    def test_walks_key_moves_too(self):
        self.c.assign_key("x", 0, "Control")
        self.assertEqual((self.c.keys["x"], self.c.keys["walk"]), (["Control", "LMB"], ["E", ""]))
        self.save()

    def test_the_two_slots_exchange(self):
        self.c.assign_key("x", 0, "LMB")
        self.assertEqual(self.c.keys["x"], ["LMB", "E"])
        self.save()

    def test_refusals_change_nothing(self):
        before = {i: list(v) for i, v in self.c.keys.items()}
        for key in self.c.km["reserved"]:
            self.assertEqual(self.c.assign_key("a", 0, key)[0], False, key)
        _done, message = self.c.assign_key("x", 1, "Space")
        self.assertEqual(self.c.keys["a"], ["LMB", ""], message)    # a filled place swaps
        self.c.keys = {i: list(v) for i, v in before.items()}
        self.c.assign_key("left_trigger", 1, "Space")                # an empty one would leave Jump without a key
        self.assertEqual(self.c.keys, before)
        self.c.clear_key("a", 0)
        self.assertEqual(self.c.keys, before)

    def test_remove_a_key(self):
        self.c.clear_key("x", 0)
        self.assertEqual(self.c.keys["x"], ["LMB", ""])
        self.c.clear_key("x", 0)
        self.save()
        self.assertIn("--keybind_x=None", engine.keyboard_state(self.home)["args"])

    def test_the_shared_key_of_2003(self):
        self.c.use_layout("original_pc")
        self.assertEqual(self.save()["keyboard"]["layout"], "original_pc")
        before = {i: list(v) for i, v in self.c.keys.items()}
        _done, message = self.c.assign_key("y", 0, "V")
        self.assertIn("shared", message)
        self.assertEqual(self.c.keys, before)
        self.c.use_layout("modern")
        self.assertNotIn("keyboard", self.save())

    def test_every_single_change_is_one_the_engine_accepts(self):
        """Each shown input takes each key once, from a fresh map: refused with a reason, or a complete map."""
        km = self.c.km
        start = {i: list(v) for i, v in self.c.keys.items()}
        for i in km["inputs"]:
            for key in km["_labels"]:
                for slot in (0, 1):
                    self.c.keys = {k: list(v) for k, v in start.items()}
                    self.c.keys_changed = True
                    self.c.assign_key(i["id"], slot, key)
                    layout, changes = self.c.keyboard_arg()
                    section = engine.presets.keyboard_section(km, layout, changes)
                    got = engine.presets.resolve_keyboard(km, section)
                    self.assertEqual(got["keys"], self.c.keys, (i["id"], key, slot))

    def test_f4_first_then_the_window(self):
        self.c.assign_key("a", 1, "H")
        engine.set_preset(self.home, "vanilla")
        ok, message = self.m.save()
        self.assertFalse(ok)
        self.assertIn("elsewhere", message)
        self.assertEqual(self.c.keys["a"], ["Space", ""])

    def test_a_saved_map_stays_when_only_a_setting_changes(self):
        self.c.assign_key("a", 1, "H")
        self.c.assign_pad("a", "b")
        first = self.save()
        self.m.set_value("brightness", "80")
        second = self.save()
        self.assertEqual((first["keyboard"], first["controller"]), (second["keyboard"], second["controller"]))


class Pad(Case):
    def test_swap_save_and_restore(self):
        done, message = self.c.assign_pad("a", "b")
        self.assertTrue(done and "Roll" in message, message)
        self.assertEqual(self.save()["controller"], {"buttons": {"a": "b", "b": "a"}})
        self.assertEqual(engine.controller_state(self.home)["env"], "a=b,b=a")
        self.c.restore_pad()
        self.assertNotIn("controller", self.save())

    def test_a_button_without_an_action_of_its_own(self):
        _done, message = self.c.assign_pad("start", "back")
        self.assertIn("now does what", message)
        self.save()

    def test_sticks_and_triggers_stay_among_themselves(self):
        self.assertEqual(self.c.pad_choices("left_trigger"), ["left_trigger", "right_trigger"])
        self.assertFalse(self.c.assign_pad("left_trigger", "a")[0])
        self.c.assign_pad("left_stick", "right_stick")
        self.assertEqual(self.save()["controller"]["analog"], {"left_stick": "right_stick", "right_stick": "left_stick"})


class Places(unittest.TestCase):
    def test_every_bindable_key_has_a_place_on_x11(self):
        km = engine.presets.load_keymap()
        reached = {C.scan_of(code) for code in range(9, 256)} - {None}
        for k in km["keys"]:
            for scan in k.get("scan", []):
                if scan not in ("E01C", "E045"):  # the number pad's Enter shares Return's name; E045 is no key of its own
                    self.assertIn(scan, reached, k["name"])

    @unittest.skipUnless(DISPLAY, "needs an X11 display")
    def test_the_x_servers_own_keys(self):
        import tkinter as tk
        root = tk.Tk()
        self.addCleanup(root.destroy)
        by_scan = {s: k["name"] for k in engine.presets.load_keymap()["keys"] for s in k.get("scan", [])}
        got = {}
        w = tk.Frame(root, width=50, height=50)
        w.pack()
        w.bind("<KeyPress>", lambda e: got.__setitem__("name", by_scan.get(C.scan_of(e.keycode))))
        root.update()
        w.focus_force()
        root.update()
        for keysym, name in KEYSYMS.items():
            got.clear()
            w.event_generate("<KeyPress>", keysym=keysym)
            self.assertEqual(got.get("name"), name, keysym)


@unittest.skipUnless(DISPLAY and G.gui_available(), "needs an X11 display and tkinter")
class Window(Case):
    def test_the_two_tabs(self):
        import tkinter as tk
        from tkinter import ttk
        root = tk.Tk()
        self.addCleanup(root.destroy)
        book = ttk.Notebook(root)
        book.pack()
        status, changes = tk.StringVar(), []
        view = C.pages(book, self.m, status, lambda: (changes.append(1), view()))
        view()
        book.select(0)
        root.update()
        root.focus_force()   # without a window manager the pointer's place decides otherwise
        root.update()
        b, sink = view.key_buttons["a", 1], view.sink
        b.invoke()
        root.update()
        self.assertEqual(b.cget("text"), "...")
        sink.event_generate("<KeyPress>", keysym="Caps_Lock")
        self.assertIn("cannot be used", status.get())
        sink.event_generate("<KeyPress>", keysym="h")
        self.assertEqual((b.cget("text"), self.c.keys["a"], len(changes)), ("H", ["Space", "H"], 1))
        b.invoke()
        root.update()
        sink.event_generate("<KeyPress>", keysym="Escape")
        self.assertEqual((b.cget("text"), status.get()), ("H", "Key not changed."))
        for inside, want in ((True, "MMB"), (False, "MMB")):   # on the waiting button it is the choice, elsewhere it cancels
            b.invoke()
            root.update()
            x, y = (b.winfo_rootx() + 5, b.winfo_rooty() + 5) if inside else (b.winfo_rootx() - 90, b.winfo_rooty() + 5)
            sink.event_generate("<Button>", button=2 if inside else 1, rootx=x, rooty=y)
            sink.event_generate("<ButtonRelease>", button=2 if inside else 1, rootx=x, rooty=y)
            root.update()
            self.assertEqual(self.c.keys["a"][1], want)
            self.assertIsNone(root.grab_current())
        b.event_generate("<Button-3>")
        self.assertEqual(self.c.keys["a"], ["Space", ""])
        box, ids = view.pad_boxes["a"]
        box.current(ids.index("b"))
        box.event_generate("<<ComboboxSelected>>")
        root.update()
        self.assertEqual((self.c.pad["a"], self.c.pad["b"]), ("b", "a"))
        self.assertEqual(view.pad_boxes["b"][0].get(), "A / Cross")
        if os.environ.get("R3HD_PRINT_SIZE"):
            print("size", [(w.winfo_reqwidth(), w.winfo_reqheight()) for w in book.winfo_children()])


if __name__ == "__main__":
    import r3hd_gui_test  # D-519: windows only on a private desktop
    r3hd_gui_test.private(__file__)
    unittest.main()
