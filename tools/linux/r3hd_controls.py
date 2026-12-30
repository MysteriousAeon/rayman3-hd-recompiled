"""G6-P264 (D-491): changing keyboard keys and controller buttons in the Linux Settings window.

Controls holds the choices and answers like the Windows window: a key or button that is already in use swaps places, so
nothing is ever assigned twice and nothing the menus need is left without a key. What may be bound, the layouts and the
final check belong to the engine (config/controls/*.json, r3hd_settings.py). pages() is only the view.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r3hd_installer as engine  # noqa: E402

presets = engine.presets
# X11's key codes are the kernel's plus 8. The kernel's 1..83, 87 and 88 are the PC's own scan codes; these have an E0 there.
EXTENDED = {96: "E01C", 97: "E01D", 98: "E035", 100: "E038", 102: "E047", 103: "E048", 104: "E049", 105: "E04B", 106: "E04D",
            107: "E04F", 108: "E050", 109: "E051", 110: "E052", 111: "E053"}
MOUSE = {1: "LMB", 2: "MMB", 3: "RMB", 8: "MB4", 9: "MB5"}


def scan_of(keycode):
    """The PC scan code of an X11 key code: the key's place, whatever the desktop's language makes of it."""
    code = keycode - 8
    if 1 <= code <= 83 or code in (87, 88):
        return f"{code:02X}"
    return EXTENDED.get(code)


def compact(slots, size=2):
    left = [k for k in slots if k]
    return left + [""] * (size - len(left))


class Controls:
    def __init__(self, home):
        self.km = presets.load_keymap()
        self.pm = presets.load_padmap(self.km)
        self.inputs = {i["id"]: i for i in self.km["inputs"]}
        self.by_scan = {s: k["name"] for k in self.km["keys"] for s in k.get("scan", [])}
        kb, pad = engine.keyboard_state(home), engine.controller_state(home)
        self.warnings = kb["warnings"] + pad["warnings"]
        self.layout = kb["layout"]
        self.keys = {i: list(v) for i, v in kb["keys"].items()}
        self.pad = dict(pad["buttons"])
        self.keys_changed = self.pad_changed = False

    # --- keyboard and mouse buttons
    def key_label(self, key):
        return self.km["_labels"][key] if key else ""

    def shared(self, key, a, b):
        return presets.shared_key(self.km, key, a, b)

    def collides(self, keys):
        try:
            presets.check_map(self.km, keys)
        except presets.Refused as e:
            return e.code
        return None

    def assign_key(self, input_id, slot, key):
        """(done, message). Not done: nothing changed; a reserved key lets the person press another one."""
        action, label = self.inputs[input_id]["action"], self.key_label(key)
        if key in self.km["reserved"]:
            why = self.km["reserved"][key].replace("Windows uses", "the desktop uses")
            return False, f"{label} cannot be used: {why}. Press another key or Esc."
        mine = self.keys[input_id]
        if mine[slot] == key:
            return True, f"{label} is already assigned here."
        if key in mine:
            self.keys[input_id] = compact(reversed(mine))
        else:
            new = {i: list(v) for i, v in self.keys.items()}
            other = next((i for i, v in new.items() if i != input_id and key in v and not self.shared(key, input_id, i)), None)
            if other:
                new[other] = compact(mine[slot] if k == key else k for k in new[other])
            new[input_id][slot] = key
            new[input_id] = compact(new[input_id])
            problem = self.collides(new)
            if problem == "KEY_REQUIRED":
                return True, f"{self.inputs[other]['action']}: needs a key. Give it another one before moving {label}."
            if problem:
                return True, "This key is shared. Remove one assignment before swapping it."
            self.keys = new
            if other:
                self.keys_changed = True
                return True, f"Keys swapped: {self.inputs[other]['action']} / {action}."
        self.keys_changed = True
        return True, f"{label} assigned: {action}."

    def clear_key(self, input_id, slot):
        old = self.keys[input_id][slot]
        if not old:
            return True, ""
        left = compact("" if n == slot else k for n, k in enumerate(self.keys[input_id]))
        if input_id in self.km["required"] and not left[0]:
            return True, f"{self.inputs[input_id]['action']}: needs at least one key."
        self.keys[input_id] = left
        self.keys_changed = True
        return True, f"{self.key_label(old)} removed: {self.inputs[input_id]['action']}."

    def use_layout(self, layout):
        self.keys = {i: list(v) for i, v in presets.layout_keys(self.km, layout).items()}
        self.layout = layout
        self.keys_changed = True
        return True, f"Keys of {self.km['layouts'][layout]['name']}."

    # --- controller
    def pad_choices(self, input_id):
        """The buttons this action may have: of its own kind, since a stick is no button."""
        kind = self.pm["_kind"][input_id]
        return [i for i in self.pm["_ids"] if self.pm["_kind"][i] == kind]

    def assign_pad(self, input_id, button):
        if self.pm["_kind"][button] != self.pm["_kind"][input_id]:
            return False, "That is another kind of control."
        old, label = self.pad[input_id], self.pm["_labels"]
        if old == button:
            return True, ""
        other = next(i for i, b in self.pad.items() if b == button)
        self.pad[input_id], self.pad[other] = button, old
        self.pad_changed = True
        names = {a["input"]: a["name"] for a in self.pm["actions"]}
        if other in names:
            return True, f"{label[button]} assigned: {names[input_id]}. {names[other]} moved to {label[old]}."
        return True, f"{label[button]} assigned: {names[input_id]}. {label[old]} now does what {label[button]} did."

    def restore_pad(self):
        self.pad = {i: i for i in self.pad}
        self.pad_changed = True
        return True, "The original controller buttons."

    # --- what the engine is given: None keeps what is saved
    def keyboard_arg(self):
        if not self.keys_changed:
            return None
        base = presets.layout_keys(self.km, self.layout)
        return self.layout, {i: [k for k in v if k] for i, v in self.keys.items() if v != base[i]}

    def controller_arg(self):
        return {i: b for i, b in self.pad.items() if b != i} if self.pad_changed else None


def scrolled(book, title):  # pragma: no cover - view
    """A page of the notebook that scrolls when the window is lower than its content. Returns the frame to fill."""
    import tkinter as tk
    from tkinter import ttk
    outer = ttk.Frame(book)
    book.add(outer, text=title)
    canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0, background=ttk.Style().lookup("TFrame", "background") or None)
    bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(side="left", fill="both", expand=True)
    page = ttk.Frame(canvas, padding=10)
    item = canvas.create_window(0, 0, window=page, anchor="nw")

    def fit(_event=None):
        need, have = page.winfo_reqheight(), canvas.winfo_height()
        canvas.configure(scrollregion=(0, 0, 1, max(need, have)))
        canvas.itemconfigure(item, width=canvas.winfo_width())
        if need > have > 1:
            bar.pack(side="right", fill="y")
        else:
            bar.pack_forget()
            canvas.yview_moveto(0)
    page.bind("<Configure>", lambda _e: (canvas.configure(width=page.winfo_reqwidth(), height=page.winfo_reqheight()), fit()))
    canvas.bind("<Configure>", fit)

    def wheel(event):
        if page.winfo_reqheight() > canvas.winfo_height():
            canvas.yview_scroll(-3 if event.num == 4 or event.delta > 0 else 3, "units")
        return "break"

    def everywhere(widget):  # a list or a slider would take the wheel and change its choice while the page scrolls
        for event in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            widget.bind(event, wheel)
        for child in widget.winfo_children():
            everywhere(child)
    canvas.configure(yscrollincrement=20)
    page.finish = lambda: everywhere(canvas)

    def show(event):  # the keyboard's focus stays in view
        w = event.widget
        if page.winfo_reqheight() <= canvas.winfo_height():
            return
        top, y = canvas.canvasy(0), w.winfo_rooty() - page.winfo_rooty()
        if y < top or y + w.winfo_height() > top + canvas.winfo_height():
            canvas.yview_moveto(max(0, y - canvas.winfo_height() // 3) / page.winfo_reqheight())
    page.show = show
    book.bind_all("<FocusIn>", lambda e, page=page: show(e) if str(e.widget).startswith(str(page) + ".") else None, add="+")
    return page


def pages(book, model, status, changed):  # pragma: no cover - view, exercised by the window's smoke test
    """Two tabs, Keyboard and Buttons. `model.controls` is the present Controls; changed() after a change. Returns refresh()."""
    import tkinter as tk
    from tkinter import ttk
    c = model.controls
    keyboard, buttons = scrolled(book, "Keyboard"), scrolled(book, "Buttons")
    key_buttons, pad_boxes, capture = {}, {}, {}

    def did(result):
        done, message = result
        if message:
            status.set(message)
        changed()
        return done

    # A frame of its own takes keys and clicks while a new key is awaited, so Space or Tab do nothing else meanwhile.
    sink = tk.Frame(keyboard, width=1, height=1, takefocus=0)
    sink.place(x=0, y=0)

    def stop(_event=None):
        if capture:
            capture.clear()
            sink.grab_release()
            book.focus_set()
            refresh()
        return "break"

    def take(key):
        if key is None:
            status.set("This key cannot be used. Press another key or Esc.")
            return
        input_id, slot = capture["at"]
        done, message = model.controls.assign_key(input_id, slot, key)
        status.set(message)
        if done:
            stop()
            changed()

    def key_pressed(event):
        if capture:
            name = model.controls.by_scan.get(scan_of(event.keycode))
            if name == "Escape":
                status.set("Key not changed.")
                stop()
            else:
                take(name)
        return "break"

    def mouse_pressed(event):
        if capture:  # like the Windows window: a click on the waiting button is the choice, one elsewhere cancels
            b = key_buttons[capture["at"]]
            x, y = event.x_root - b.winfo_rootx(), event.y_root - b.winfo_rooty()
            if not (0 <= x < b.winfo_width() and 0 <= y < b.winfo_height()):
                status.set("Key not changed.")
                stop()
            elif event.num in MOUSE:
                take(MOUSE[event.num])
        return "break"
    sink.bind("<KeyPress>", key_pressed)
    sink.bind("<Button>", mouse_pressed)
    # The message may still be that of the last capture: only a focus that is elsewhere now ends this one.
    sink.bind("<FocusOut>", lambda _e: "break" if sink.focus_get() is sink else stop())

    def start(input_id, slot):
        capture["at"] = (input_id, slot)
        key_buttons[input_id, slot].configure(text="...")
        status.set(f"{model.controls.inputs[input_id]['action']}: press a key, or click here with a mouse button. Esc cancels.")
        sink.focus_set()
        sink.grab_set()

    head = ttk.Frame(keyboard)
    head.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
    ttk.Label(head, text="Start from:").pack(side="left")
    for key, layout in c.km["layouts"].items():
        ttk.Button(head, text=layout["name"], command=lambda k=key: did(model.controls.use_layout(k))).pack(side="left", padx=6)
    ttk.Label(head, text="Click a key to change it, right-click to remove it. A key in use swaps places.",
              foreground="#555").pack(side="left", padx=6)
    columns = [ttk.Frame(keyboard), ttk.Frame(keyboard)]
    for n, f in enumerate(columns):
        f.grid(row=1, column=n, sticky="nw", padx=(0, 18))
    rows = [0, 0]
    for g in c.km["groups"]:
        shown = [i for i in c.km["inputs"] if i["group"] == g["key"] and not i.get("hidden")]
        if not shown:
            continue
        n = 0 if g["key"] in ("movement", "camera") else 1
        ttk.Label(columns[n], text=g["name"], font=("TkDefaultFont", 10, "bold")).grid(row=rows[n], column=0, sticky="w", pady=(6, 0))
        rows[n] += 1
        for i in shown:
            ttk.Label(columns[n], text=i["action"], wraplength=250).grid(row=rows[n], column=0, sticky="w")
            for slot in range(2):
                b = ttk.Button(columns[n], width=11, command=lambda i=i["id"], s=slot: start(i, s))
                b.bind("<Button-3>", lambda _e, i=i["id"], s=slot: did(model.controls.clear_key(i, s)))
                b.grid(row=rows[n], column=1 + slot, padx=2, pady=1)
                key_buttons[i["id"], slot] = b
            rows[n] += 1
    ttk.Label(keyboard, foreground="#555", wraplength=700, text="Mouse buttons act in the game only with Mouse Buttons "
              "(Mouse tab) switched on. Esc always goes back and Enter always presses Start unless you give them another job."
              ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

    ttk.Label(buttons, foreground="#555", wraplength=700, text="Which button of the controller does what. A button in use "
              "swaps places. The names are those of an Xbox and a PlayStation controller; the place of the button counts. "
              "One choice serves every controller; Steam Input's own changes come before it.").grid(
              row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
    columns = [ttk.Frame(buttons), ttk.Frame(buttons)]
    for n, f in enumerate(columns):
        f.grid(row=1, column=n, sticky="nw", padx=(0, 30))
    rows = [0, 0]
    for g in c.pm["groups"]:
        n = 0 if g["key"] == "actions" else 1
        ttk.Label(columns[n], text=g["name"], font=("TkDefaultFont", 10, "bold")).grid(row=rows[n], column=0, sticky="w", pady=(6, 0))
        rows[n] += 1
        for a in (a for a in c.pm["actions"] if a["group"] == g["key"]):
            ttk.Label(columns[n], text=a["name"]).grid(row=rows[n], column=0, sticky="w", padx=(0, 8))
            ids = c.pad_choices(a["input"])
            box = ttk.Combobox(columns[n], state="readonly", width=24, values=[c.pm["_labels"][i] for i in ids])
            box.bind("<<ComboboxSelected>>", lambda _e, i=a["input"], ids=ids, box=box:
                     did(model.controls.assign_pad(i, ids[box.current()])))
            box.grid(row=rows[n], column=1, pady=1)
            pad_boxes[a["input"]] = (box, ids)
            rows[n] += 1
    ttk.Button(buttons, text="Restore the original buttons", command=lambda: did(model.controls.restore_pad())).grid(
        row=2, column=0, sticky="w", pady=(8, 0))

    keyboard.finish()
    buttons.finish()

    def refresh():
        now = model.controls
        for (input_id, slot), b in key_buttons.items():
            if capture.get("at") != (input_id, slot):
                b.configure(text=now.key_label(now.keys[input_id][slot]) or "-")
        for input_id, (box, ids) in pad_boxes.items():
            box.current(ids.index(now.pad[input_id]))
    refresh.key_buttons, refresh.pad_boxes, refresh.sink = key_buttons, pad_boxes, sink
    if c.warnings:
        status.set(" ".join(c.warnings))
    return refresh
