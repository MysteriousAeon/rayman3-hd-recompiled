#!/usr/bin/env python3
"""D-497: Earlier Saves, the window for tools/r3hd_saves.py (Windows and Linux)."""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r3hd_saves as history  # noqa: E402
import r3hd_tool_words as words  # noqa: E402

COLUMNS = (("time", "When", 150), ("slot", "Player", 110), ("place", "Place", 220), ("level", "Level", 90), ("cages", "Cages", 60), ("score", "Score", 80), ("note", "", 190))
NOTES = {"finished": "game finished", "revisit": "played again", "hub_unfinished": "", "campaign": ""}
HINT = ("The game keeps one save per player name and writes over it at every level. Here is every earlier one this program has copied. "
        "Bring one back, then choose Load in the game.")


def cells(r: dict) -> list:
    note = "the save the game has now" if r["now"] else NOTES[r["state"]]
    return [r["time"][:16], r["slot"].strip(), r["place"] or "-", r["level"].lower(), r["cages"], r["score"], words.show(note)]


class Window:
    def __init__(self, root, home, language="en"):
        import tkinter as tk
        from tkinter import ttk
        words.use("saves", language)
        self.root, self.home, self.rows = root, Path(home), []
        root.title("Rayman 3 HD Recompiled - Earlier Saves")
        root.minsize(640, 360)
        root.geometry(f"{min(980, root.winfo_screenwidth() - 80)}x{min(560, root.winfo_screenheight() - 120)}")
        self.hint = ttk.Label(root, text=HINT, justify="left")
        self.hint.pack(fill="x", padx=12, pady=(12, 6))
        root.bind("<Configure>", lambda e: e.widget is root and self.hint.configure(wraplength=max(200, e.width - 24)), add="+")
        self.status = tk.StringVar()
        bar = ttk.Frame(root)
        bar.pack(side="bottom", fill="x", padx=12, pady=12)
        self.message = ttk.Label(root, textvariable=self.status, justify="left")
        self.message.pack(side="bottom", fill="x", padx=12)
        root.bind("<Configure>", lambda e: e.widget is root and self.message.configure(wraplength=max(200, e.width - 24)), add="+")
        self.button = ttk.Button(bar, text="Bring back this save", command=self.ask)
        self.button.pack(side="left")
        ttk.Button(bar, text="PC save...", command=self.ask_pc).pack(side="left", padx=(6, 0))   # D-499
        ttk.Button(bar, text="Look again", command=self.load).pack(side="left", padx=6)
        ttk.Button(bar, text="Close", command=root.destroy).pack(side="right")
        ttk.Label(bar, text="Player").pack(side="left", padx=(18, 4))
        self.player = ttk.Combobox(bar, state="readonly", width=18)
        self.player.pack(side="left")
        self.player.bind("<<ComboboxSelected>>", lambda _e: self.fill())
        box = ttk.Frame(root)
        box.pack(fill="both", expand=True, padx=12, pady=6)
        self.tree = ttk.Treeview(box, columns=[c[0] for c in COLUMNS], show="headings", selectmode="browse")
        for key, label, width in COLUMNS:
            self.tree.heading(key, text=words.show(label), anchor="e" if key in ("cages", "score") else "w")
            self.tree.column(key, width=width, anchor="e" if key in ("cages", "score") else "w", stretch=key in ("place", "note"))
        scroll = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.chosen())
        self.tree.bind("<Return>", lambda _e: self.ask())
        self.load()

    def say(self, text):
        self.status.set(words.show(text))

    def load(self, message=""):
        self.rows = history.states(self.home)
        names = sorted({r["slot"].strip() for r in self.rows})
        keep = self.player.get()
        self.player.configure(values=[words.show("All"), *names])
        self.player.set(keep if keep in names else words.show("All"))
        self.fill()
        self.say(message or (f"{len(self.rows)} saves." if self.rows else "Nothing here yet. The first copy is made the next time you play."))

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        name = self.player.get()
        for i, r in enumerate(self.rows):
            if self.player.current() <= 0 or r["slot"].strip() == name:
                self.tree.insert("", "end", iid=str(i), values=cells(r))
        self.chosen()

    def chosen(self):
        picked = self.tree.selection()
        self.button.configure(state="normal" if picked and not self.rows[int(picked[0])]["now"] else "disabled")

    def ask(self):
        picked = self.tree.selection()
        if not picked or self.rows[int(picked[0])]["now"]:
            return
        r = self.rows[int(picked[0])]
        from tkinter import messagebox
        if messagebox.askyesno("Bring back this save", words.show(f"Bring back the save of {r['slot'].strip()} from {r['time'][:16]} ({r['level'].lower()})?")
                               + "\n\n" + words.show("Today's save is copied into this list first, so you can go back to it."), parent=self.root):
            self.bring(r)

    def ask_pc(self):
        """D-499: the progress of a save of the PC game of 2003, for one player name the game has already."""
        names = [r["slot"] for r in history.saves(history.user_of(self.home))]
        chosen = [n for n in names if n.strip() == self.player.get()] if self.player.current() > 0 else names
        if not names:
            self.say("Start a new game first and leave it: a PC save needs a player name to go to.")
            return
        if len(chosen) != 1:
            self.say("Choose the player whose save it should replace under Player first.")
            return
        from tkinter import filedialog, messagebox
        path = filedialog.askopenfilename(parent=self.root, title=words.show("A save of the PC game Rayman 3 (2003)"),
                                          filetypes=[(words.show("PC save"), "*.sav *.SAV"), (words.show("All"), "*")])
        if not path:
            return
        try:
            _, r = history.read_pc(path)
        except (history.Refused, OSError) as e:
            self.say(f"Not done: {e}.")
            return
        if messagebox.askyesno("PC save", words.show(f"This PC save is in {r['place'] or r['level']} ({r['level'].lower()}), with {r['cages']} cages and {r['score']} points. "
                                                     f"Put it in the place of the save of {chosen[0].strip()}?")
                               + "\n\n" + words.show("Today's save is copied into this list first, so you can go back to it."), parent=self.root):
            self.finish(lambda: history.bring_pc(self.home, path, chosen[0]))

    def bring(self, r):
        self.finish(lambda: history.bring(self.home, r["id"], r["slot"]))

    def finish(self, act):
        try:
            done = act()
        except (history.Refused, OSError) as e:
            self.load(f"Not done: {e}.")
            return
        self.load("The game has this save already." if done["result"] == "same" else "Done. Choose Load in the game to continue from there.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--home", required=True)
    a = ap.parse_args(argv)
    import tkinter as tk
    lock = None
    if os.name == "nt":   # the installer waits while a tool of this folder is open
        from r3hd_level_editor import hold_home_lock, release_home_lock
        lock = hold_home_lock(a.home)
    try:
        root = tk.Tk()
        Window(root, a.home, words.ui_language(a.home))
        root.mainloop()
    finally:
        if lock:
            release_home_lock(lock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
