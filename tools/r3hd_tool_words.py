#!/usr/bin/env python3
"""D-492, D-493: the languages of the tool windows (Mod Workshop, level editor). The tools speak English; what a window shows goes through
Words, which knows config/settings/<name>_tr.json. So the command line, files and logs are the same in every language, and a text without an
entry is shown in English. The language is the one chosen in Settings.

    words.use("level_editor", words.ui_language(home))   before the first widget; from then on the toolkit itself shows translated texts
    words.show(text)                                     the same for a text that is compared or kept (the rows of a drop-down list)

Entries: a whole text, one line of it or one sentence of it. {} stands for a name or a number and is looked up as well.
"""
import functools
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SENTENCE = re.compile(r"(?<=[.!?]) +(?=[A-Z\[(0-9])")


class Words:
    def __init__(self, language="en", name="workshop"):
        self.exact, self.patterns, self.missed = {}, [], set()
        if language == "tr":
            rows = json.loads((ROOT / f"config/settings/{name}_tr.json").read_text(encoding="utf-8"))["strings"]
            self.exact = {k: v for k, v in rows.items() if "{}" not in k}
            made = [(max(k.split("{}"), key=len), re.compile(("(.+)" if k == "{} ({})" else "(.+?)").join(map(re.escape, k.split("{}")))), v, len(k))
                    for k, v in rows.items() if "{}" in k]   # "Level exit (invisible) (NIN_m_ChangeMap)": the last brackets are the second part
            self.patterns = sorted(made, key=lambda p: -p[3])   # the most particular one first
            self.line = functools.lru_cache(20000)(self.line)

    def line(self, text, note=True):
        if text in self.exact:
            return self.exact[text]
        for part, pattern, to, _ in self.patterns:
            m = part in text and pattern.fullmatch(text)
            if m:   # names stay; a list such as "3 x voice, 1 x text" is looked up piece by piece
                whole = [self.line(g, False) for g in m.groups()]
                return to.format(*(w if w != g else ", ".join(self.line(x, False) for x in g.split(", ")) for w, g in zip(whole, m.groups())))
        parts = SENTENCE.split(text)
        if len(parts) > 1:
            return " ".join(self.line(x, note) for x in parts)
        name, colon, rest = text.partition(": ")
        if colon:   # "my.wav: not a WAV file"
            return self.line(name, False) + colon + self.line(rest, note)
        parts = text.split("; ")   # two reasons in one line
        if len(parts) > 1 and any(self.line(x, False) != x for x in parts):
            return "; ".join(self.line(x, note) for x in parts)
        if note and self.exact and text:
            self.missed.add(text)
        return text

    def __call__(self, text):
        text = str(text)
        if not self.exact:
            return text
        if text in self.exact:
            return self.exact[text]
        return "\n".join(x[:len(x) - len(x.lstrip())] + self.line(x.strip()) + x[len(x.rstrip()):] if x.strip() else x for x in text.split("\n"))


def ui_language(home) -> str:
    """The language chosen in Settings; English without a home or with settings that cannot be read."""
    import r3hd_settings as settings
    try:
        return settings.resolve(settings.load_registry(), settings=settings.load_settings_file(Path(home) / "settings.json"))["values"]["ui_language"]
    except (settings.Refused, OSError, KeyError, TypeError, ValueError):
        return "en"


def fold(text) -> str:
    """For searching: small letters, and the four i of Turkish as one."""
    return str(text).replace("İ", "i").replace("ı", "i").lower()


# ---------------------------------------------------------------------------------------------------------------
# One place for a whole window: tkinter passes the options of every widget, menu entry, picture text and dialog through Misc._options.

now = Words()
SHOWN = ("text", "label", "title", "message", "detail")
_plain = None


def show(text) -> str:
    return now(text)


def use(name, language) -> Words:
    """From here on every text the toolkit gets is shown in this language. Safe to call again (another language, or back to English)."""
    global now, _plain
    import tkinter as tk
    now = Words(language, name)
    if _plain is None:
        _plain = {"options": tk.Misc._options, "title": tk.Wm.wm_title, "text": tk.Text.insert, "list": tk.Listbox.insert}

        def options(self, cnf, kw=None):
            both = tk._cnfmerge((cnf, kw) if kw else cnf)
            if now.exact and both:
                both = {k: now(v) if k in SHOWN and isinstance(v, str) else [(now(t[0]), *t[1:]) for t in v] if k == "filetypes" and v else v for k, v in both.items()}
            return _plain["options"](self, both)

        def title(self, string=None):
            return _plain["title"](self, string if string is None else now(string))
        tk.Misc._options = options
        tk.Wm.wm_title = tk.Wm.title = title
        tk.Text.insert = lambda self, index, chars, *args: _plain["text"](self, index, now(chars), *args)
        tk.Listbox.insert = lambda self, index, *rows: _plain["list"](self, index, *map(now, rows))
    return now
