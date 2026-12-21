""""That's wrong": keeps her wrong answers in mistakes.json on this PC, with the right answer if you tell her.

A corrected answer is used again when you ask about the same thing. Nothing is sent anywhere, and no screenshots
are kept: only the text she read on the screen.
"""
import datetime
import re
import time
import tkinter as tk
from tkinter import ttk

import storage

FILE = "mistakes.json"
MAX = 300
BG, INK, MUTED, ACCENT = "#fffaf5", "#3a2a22", "#8a7a70", "#c15f3c"
FILLER = set("a an the is are was were do does did can could would will what whats which who whos where wheres when why how "
             "i me my you your it its this that these those of in on at to for from with and or tell about please hey".split())

WRONG = re.compile(r"(?i)^\W*(?:no+\W+|nope\W+|hey\W+|sorry\W+|but\W+)*(?:(?:that|this|it|your answer|what you said)(?:'?s| is| was)|you(?:'?re| are| were)|"
                   r"you got (?:that|it)|wrong answer|incorrect answer)\s*(?:just |totally |completely |all |actually )*"
                   r"(?:wrong|not right|incorrect|not true|not correct|false|a mistake)?\b(.*)$")
SAID_WRONG = re.compile(r"(?i)\b(?:wrong|not right|incorrect|not true|not correct|false|a mistake)\b")
RIGHT = re.compile(r"(?i)^\W*(?:because |and |but |actually |it(?:'?s| is| was| should be)|the (?:right|correct) (?:answer|one) (?:is|was)|"
                   r"the answer is|should be)\s*(?:actually |because |really |it(?:'?s| is| was) )*(.{1,300})$")


def said_wrong(text):
    """None, or what she was told: "" for "that's wrong", "Slash" for "that's wrong, it's Slash"."""
    m = WRONG.match(text.strip())
    if not m or not SAID_WRONG.search(text[:len(text.strip()) - len(m.group(1)) + 1]) or len(text) > 350:
        return None
    rest = m.group(1).strip(" .,!?~-:;")
    if not rest:
        return ""
    return right_answer(rest)                          # None: "that's wrong of them to do" isn't about her


def right_answer(text):
    """The answer in "it's X" / "the right answer is X", or None."""
    if text.strip().endswith("?") or len(text.split()) > 40:
        return None
    m = RIGHT.match(text.strip())
    return m.group(1).strip(" .!~") if m and m.group(1).strip(" .!~") else None


def _words(s):
    return {w for w in re.findall(r"[\w'+-]+", s.lower().replace("'s", "")) if w not in FILLER}


class Mistakes:
    def __init__(self):
        self.items = storage.load(FILE, [])

    def add(self, question, answer, right="", by="", game="", notes="", screen=""):
        self.items.append({"t": time.time(), "q": question[:500], "a": answer[:1500], "right": right[:300], "by": by or "",
                           "game": game or "", "notes": notes[:1500], "screen": screen[:1500]})
        self.save()

    def correct(self, right):
        """The right answer for the last one."""
        if self.items:
            self.items[-1]["right"] = right[:300]
            self.save()

    def save(self):
        self.items = self.items[-MAX:]
        storage.save(FILE, self.items)

    def hint(self, question, game=""):
        """What you told her last time about (almost) the same question, or ""."""
        want = _words(question)
        if len(want) < 2:
            return ""
        for m in reversed(self.items):
            if not m.get("right") or not m.get("q") or (m.get("game") and game and m["game"] != game):
                continue
            have = _words(m["q"])
            if len(have) >= 2 and len(want & have) / len(want | have) >= 0.7:
                return f"You answered \"{m['q']}\" wrong before. The user told you the right answer: {m['right']}"
        return ""

    def text(self, n=20):
        out = []
        for m in self.items[-n:]:
            out.append(f"[{datetime.datetime.fromtimestamp(m['t']):%Y-%m-%d %H:%M}] {m.get('game') or 'no game'} | {m.get('by') or '?'}\n"
                       f"  Asked: {m['q']}\n  She said: {m['a']}\n  Right answer: {m.get('right') or '(not given)'}"
                       + (f"\n  Her notes: {m['notes'][:600]}" if m.get("notes") else "")
                       + (f"\n  On the screen: {m['screen'][:600]}" if m.get("screen") else ""))
        return "\n\n".join(out)


def open_list(app):
    old = getattr(app, "mistakes_win", None)
    if old is not None and old.winfo_exists():
        old.destroy()
    book = app.mistakes
    win = app.mistakes_win = tk.Toplevel(app.root)
    win.title("Answers she got wrong")
    win.config(bg=BG)
    win.attributes("-topmost", True)
    win.geometry("760x420")
    win.minsize(560, 300)
    tk.Label(win, text="Answers she got wrong", bg=BG, fg=ACCENT, font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
    tk.Label(win, text="Say \"that's wrong\" after an answer to add it here. If you tell her the right answer, she uses it next time.\n"
                       "This list stays on your PC.", bg=BG, fg=MUTED, justify="left").pack(anchor="w", padx=12)
    foot = tk.Frame(win, bg=BG)
    foot.pack(side="bottom", fill="x", padx=12, pady=10)
    mid = tk.Frame(win, bg=BG)
    mid.pack(fill="both", expand=True, padx=12, pady=(8, 0))
    tree = ttk.Treeview(mid, columns=("q", "a", "r"), show="headings")
    for c, t, w in (("q", "You asked", 210), ("a", "She said", 300), ("r", "Right answer", 180)):
        tree.heading(c, text=t)
        tree.column(c, width=w)
    sb = ttk.Scrollbar(mid, command=tree.yview)
    tree.config(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)

    def fill():
        tree.delete(*tree.get_children())
        for i in range(len(book.items) - 1, -1, -1):
            m = book.items[i]
            tree.insert("", "end", iid=str(i), values=(m["q"].replace("\n", " "), m["a"].replace("\n", " "), m.get("right", "")))

    def fix():
        sel = tree.selection()
        if not sel:
            return
        from tkinter import simpledialog
        i = int(sel[0])
        r = simpledialog.askstring("Right answer", "What's the right answer?", initialvalue=book.items[i].get("right", ""), parent=win)
        if r is not None:
            book.items[i]["right"] = r.strip()[:300]
            book.save()
            fill()

    def delete():
        for i in sorted((int(s) for s in tree.selection()), reverse=True):
            del book.items[i]
        book.save()
        fill()

    def copy():
        win.clipboard_clear()
        win.clipboard_append(book.text(MAX))
    for text, cmd in (("Write the right answer...", fix), ("Delete", delete), ("Copy all", copy)):
        tk.Button(foot, text=text, relief="flat", command=cmd).pack(side="left", padx=(0, 6))
    tk.Button(foot, text="Close", relief="flat", bg=ACCENT, fg="white", command=win.destroy).pack(side="right")
    tree.bind("<Double-1>", lambda e: fix())
    fill()
    return win
