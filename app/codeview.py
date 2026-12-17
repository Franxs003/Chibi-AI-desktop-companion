"""The code window: shows code from an answer, or what a coding job changed."""
import os
import re
import tkinter as tk
from tkinter import filedialog, ttk

BG, FG, ACCENT = "#fffaf5", "#3a2a22", "#c15f3c"
EXT = {"python": ".py", "py": ".py", "java": ".java", "javascript": ".js", "js": ".js", "typescript": ".ts",
       "html": ".html", "css": ".css", "c#": ".cs", "csharp": ".cs", "cpp": ".cpp", "c++": ".cpp", "c": ".c",
       "sql": ".sql", "json": ".json", "powershell": ".ps1", "bash": ".sh", "xml": ".xml", "kotlin": ".kt"}


def split_code(reply):
    """Take ```fenced``` code out of a reply. Returns (text, [(language, code)])."""
    blocks = []

    def take(m):
        if m.group(2).strip():
            blocks.append((m.group(1).strip().lower(), m.group(2).rstrip("\n")))
        return "\n"
    text = re.sub(r"^[ \t]*```([^\n`]*)\n(.*?)(?:^[ \t]*```[ \t]*$|\Z)", take, reply or "", flags=re.S | re.M)
    return re.sub(r"\n{2,}", "\n", text).strip(), blocks


def file_name(lang, code):
    m = re.search(r"public\s+(?:final\s+|abstract\s+)?(?:class|interface|enum|record)\s+(\w+)", code)
    if lang == "java" and m:
        return m.group(1) + ".java"
    return "code" + EXT.get(lang, ".txt")


def show(app, title, views, buttons=()):
    """views: [(tab title, text, suggested file name or None)]; buttons: [(label, function)]"""
    if getattr(app, "code_win", None):
        app.code_win.destroy()
    win = app.code_win = tk.Toplevel(app.root)
    win.title(f"{app.name} - {title}")
    win.configure(bg=BG)
    l, t, r, b = app.area
    w, h = min(860, r - l - 60), min(580, b - t - 80)
    win.geometry(f"{w}x{h}+{l + (r - l - w) // 2}+{t + (b - t - h) // 3}")

    btns = tk.Frame(win, bg=BG)
    btns.pack(side="bottom", fill="x", padx=10, pady=8)
    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True, padx=10, pady=(10, 0))
    texts = []
    for name, text, fname in views:
        f = tk.Frame(nb)
        box = tk.Text(f, wrap="none", font=("Consolas", 11), bg="#1f1b1a", fg="#f3e9e2", insertbackground="white",
                      relief="flat", padx=10, pady=8)
        sy, sx = ttk.Scrollbar(f, command=box.yview), ttk.Scrollbar(f, orient="horizontal", command=box.xview)
        box.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sy.pack(side="right", fill="y")
        sx.pack(side="bottom", fill="x")
        box.pack(fill="both", expand=True)
        box.insert("1.0", text)
        if name.startswith("changed: "):
            box.tag_configure("add", foreground="#8fd694")
            box.tag_configure("del", foreground="#f0908a")
            for n, line in enumerate(text.splitlines(), 1):
                if line.startswith(("+", "-")):
                    box.tag_add("add" if line[0] == "+" else "del", f"{n}.0", f"{n}.end")
        box.config(state="disabled")
        nb.add(f, text=name if len(name) < 42 else name[:12] + "..." + name[-26:])
        texts.append((text, fname))

    def current():
        return texts[nb.index("current")]

    def copy():
        win.clipboard_clear()
        win.clipboard_append(current()[0])
        copy_btn.config(text="Copied!")
        win.after(1200, lambda: copy_btn.winfo_exists() and copy_btn.config(text="Copy"))

    def save():
        text, fname = current()
        p = filedialog.asksaveasfilename(parent=win, initialdir=app.code_folder() if os.path.isdir(app.code_folder())
                                         else None, initialfile=fname or "code.txt")
        if p:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text + "\n")

    def close():
        app.code_win = None
        win.destroy()

    copy_btn = tk.Button(btns, text="Copy", command=copy, bg=ACCENT, fg="white", relief="flat", padx=14)
    copy_btn.pack(side="left")
    if any(f for _, f in texts):
        tk.Button(btns, text="Save as...", command=save, relief="flat", padx=12).pack(side="left", padx=6)
    for label, fn in buttons:
        tk.Button(btns, text=label, command=fn, relief="flat", padx=12).pack(side="left", padx=6)
    tk.Button(btns, text="Close", command=close, relief="flat", padx=12).pack(side="right")
    win.protocol("WM_DELETE_WINDOW", close)
    win.attributes("-topmost", True)       # come to the front once, then behave like a normal window
    win.after(400, lambda: win.winfo_exists() and win.attributes("-topmost", False))
