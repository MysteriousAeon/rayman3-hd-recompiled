#!/usr/bin/env python3
"""D-542: the window of setup_device.py: choose the game, choose a folder, one button. The work runs beside it, so that it can be stopped.
The start files of the archives start this file itself (tools/portability/pack_setup.py)."""
import locale
import os
import queue
import sys
import threading
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import r3hd_tool_words as words  # noqa: E402
import setup_device as setup  # noqa: E402

PHASES = {"check": "Checking your game files", "extract": "Writing the game files", "verify": "Comparing every file", "shaders": "Preparing the graphics file"}
HINT = ("Choose your own Rayman 3 HD of the Xbox 360: the package file, or a folder with the extracted game. Your files are only read. "
        "Then choose a folder on this computer. The setup makes the folder switch in it. Afterwards you copy that folder to the console in the way you like.")
HINT_GRAPHICS = ("Choose your own Rayman 3 HD of the Xbox 360: the package file, or a folder with the extracted game. Your files are only read. "
                 "Then choose a folder for the graphics file. It is made from your game and is for you alone: do not give it to others.")


def language() -> str:
    try:
        return "tr" if (locale.getlocale()[0] or "").lower().startswith(("tr", "turk", "türk")) else "en"
    except ValueError:
        return "en"


class Window:
    def __init__(self, root, lang="en", part=None, releases=None):
        import tkinter as tk
        from tkinter import ttk
        words.use("device_setup", lang)
        self.root, self.part, self.releases = root, part, releases
        self.only_graphics = bool((part or {}).get("graphics_only"))   # for the Android app
        self.news, self.worker, self.stopping, self.result, self.card = queue.Queue(), None, False, None, False
        root.title("Rayman 3 HD Recompiled - Console Setup")
        root.minsize(560, 440)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.lines = [ttk.Label(root, text=HINT_GRAPHICS if self.only_graphics else HINT, justify="left")]
        self.lines[0].pack(fill="x", padx=12, pady=(12, 8))
        self.source, self.to = tk.StringVar(), tk.StringVar()
        self.choosers = []
        for title, var, buttons in (("Your game", self.source, (("File...", self.pick_file), ("Folder...", self.pick_folder))),
                                    ("Folder for the graphics file" if self.only_graphics else "Folder for the prepared files", self.to, (("Choose...", self.pick_place),))):
            box = ttk.LabelFrame(root, text=title)
            box.pack(fill="x", padx=12, pady=4)
            for text, act in reversed(buttons):
                b = ttk.Button(box, text=text, command=act)
                b.pack(side="right", padx=(0, 6), pady=6)
                self.choosers.append(b)
            e = ttk.Entry(box, textvariable=var)
            e.pack(side="left", fill="x", expand=True, padx=6)
            self.choosers.append(e)
        bar = ttk.Frame(root)
        bar.pack(side="bottom", fill="x", padx=12, pady=12)
        self.go = ttk.Button(bar, text="Make the graphics file" if self.only_graphics else "First setup", command=self.start)
        self.go.pack(side="left")
        self.renew = ttk.Button(bar, text="Update", command=lambda: self.start("update"))   # the two words of the Android app
        self.test = ttk.Button(bar, text="Check the files", command=lambda: self.start("check"))
        if not self.only_graphics:
            self.renew.pack(side="left", padx=6)
            self.test.pack(side="left")
        self.end = ttk.Button(bar, text="Close", command=self.close)
        self.end.pack(side="right")
        self.bar = ttk.Progressbar(root, maximum=1000)
        self.bar.pack(side="bottom", fill="x", padx=12)
        self.status, self.detail = tk.StringVar(), tk.StringVar()
        for var, colour in ((self.status, None), (self.detail, "#666666")):
            self.lines.append(ttk.Label(root, textvariable=var, justify="left", **({"foreground": colour} if colour else {})))
            self.lines[-1].pack(fill="x", padx=12, pady=(6, 0))
        root.bind("<Configure>", lambda e: e.widget is root and [x.configure(wraplength=max(200, e.width - 24)) for x in self.lines], add="+")

    def say(self, text, detail=""):
        self.status.set(" ".join(words.show(x) for x in ([text] if isinstance(text, str) else text)))
        self.detail.set(detail)

    def pick_file(self):
        from tkinter import filedialog
        self.source.set(filedialog.askopenfilename(parent=self.root, title=words.show("Your game")) or self.source.get())

    def pick_folder(self):
        from tkinter import filedialog
        self.source.set(filedialog.askdirectory(parent=self.root, title=words.show("Your game"), mustexist=True) or self.source.get())

    def pick_place(self):
        from tkinter import filedialog
        self.to.set(filedialog.askdirectory(parent=self.root, title=words.show("Folder for the prepared files"), mustexist=True) or self.to.get())

    def buttons(self, state):
        for w in (*self.choosers, self.go, self.renew, self.test):
            w.configure(state=state)

    def start(self, what="first"):
        if self.worker:
            return
        to, source = self.to.get().strip(), self.source.get().strip()
        if not to:
            self.say("Choose a folder first.")
            return
        self.stopping, self.card = False, os.path.ismount(to)   # a whole drive is the card itself: nothing is left to copy
        self.buttons("disabled")
        self.end.configure(text="Stop")
        self.say("Checking your game files")
        progress = setup.Progress(lambda *a: self.news.put(("at", a)), lambda: self.stopping)

        def work():
            try:
                if self.only_graphics:
                    r = setup.graphics(Path(to), Path(source) if source else None, releases=self.releases, progress=progress)
                elif what == "check":
                    r = setup.verify(Path(to), part=self.part, releases=self.releases, progress=progress)
                else:
                    r = (setup.update if what == "update" else setup.prepare)(Path(to), Path(source) if source else None, part=self.part, releases=self.releases, progress=progress)
                self.news.put(("done", r))
            except Exception as e:   # shown, not lost in the other thread
                self.news.put(("failed", e))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.root.after(50, self.listen)

    def listen(self):
        try:
            while True:
                kind, what = self.news.get_nowait()
                if kind == "at":
                    if not self.stopping:
                        share, phase, left = what
                        self.bar.configure(value=share * 1000)
                        self.say(PHASES[phase], "" if left is None else words.show(f"about {left // 60 + 1} minutes left"))
                    continue
                self.finish(kind, what)
                return
        except queue.Empty:
            self.root.after(50, self.listen)

    def finish(self, kind, what):
        self.worker, self.result = None, (kind, what)
        self.buttons("normal")
        self.end.configure(text="Close")
        self.bar.configure(value=1000 if kind == "done" else 0)
        if kind == "failed":
            self.say(*setup.explain(what))
        elif "ok" in what:
            self.say("Everything is complete and unchanged." if what["ok"] else "Something is missing or damaged. Choose your game and press First setup.", "\n".join(what["wrong"])[:600])
        elif what["game"] == "none":
            self.say(["The graphics file is ready.", "Copy it to your phone and choose it in the app: Bring in a graphics file made on a computer."], what["home"])
        else:
            text = [{"new": "Done. Everything is in its place.", "update": "The update is ready. It holds no settings.txt, no saved games and no game, so yours stay."}.get(
                what["game"], "Done. The program is renewed; the game files were complete already.")]
            made = what.get("graphics")
            if made and made["state"] == "failed":
                text.append("The graphics file could not be made. The game works without it, with the compatible renderer.")
            elif made and made["on"]:
                text.append("The native renderer is ready.")
            elif made:
                text.append("The native renderer is ready, but your own settings.txt does not turn it on. The line for it is R3HD_RENDERER=plume.")
            if what["kept"]:
                text.append("Your own settings stay as they are.")
            if what["set_aside"]:
                text.append("The game files that were not complete are in the folder content_old. You can delete it.")
            if self.top() == "switch" and not self.card:
                text.append("Now copy the folder switch from there to the top of the console's memory card, in the way you like, and let it merge with the one there.")
                if what["game"] == "new":
                    text.append("For a console that has the game already, choose Update instead, so that its settings stay.")
            self.say(text, what["home"] + (f"\n{made['why'][1]}" if made and made["state"] == "failed" else ""))

    def top(self):
        return ((self.part or {}).get("folder") or setup.program()["folder"]).split("/")[0]

    def close(self):
        if self.worker:   # the first press stops the work; it cleans up and says so
            self.stopping = True
            self.say("Stopping...")
            return
        self.root.destroy()


def run(lang=None) -> int:
    import tkinter as tk
    root = tk.Tk()
    part = problem = None
    try:
        part = setup.program()
    except setup.Refused as e:
        problem = e
    w = Window(root, lang or language(), part)
    if problem:
        w.say(*setup.explain(problem))
        for b in (w.go, w.renew, w.test):
            b.configure(state="disabled")
    root.mainloop()
    return 0


def main() -> int:
    """What the start files call. Whatever keeps the window from opening is said in the window of the start file, which then waits."""
    try:
        return run()
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
