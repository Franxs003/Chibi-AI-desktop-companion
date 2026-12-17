"""Chat history: saved in history.json, shown in a small searchable window."""
import datetime
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

import storage

FILE = "history.json"
MAX = 500
BG, FG, ACCENT = "#fffaf5", "#3a2a22", "#c15f3c"


class History:
    def __init__(self):
        self.items = storage.load(FILE, [])
        self.on_add = None

    def add(self, question, answer, sources=()):
        self.items.append({"t": time.time(), "q": question, "a": answer, "src": list(sources)})
        self.items = self.items[-MAX:]
        storage.save(FILE, self.items)
        if self.on_add:
            self.on_add()

    def clear(self):
        self.items = []
        storage.save(FILE, self.items)

    def search(self, text):
        text = text.lower().strip()
        return [i for i in reversed(self.items) if text in (i["q"] + " " + i["a"]).lower()]


def open_history(app):
    if getattr(app, "history_win", None):
        app.history_win.deiconify()
        app.history_win.lift()
        return
    h = app.history
    win = tk.Toplevel(app.root)
    app.history_win = win
    win.title(f"{app.name} - Chat history")
    win.configure(bg=BG)
    win.geometry("760x460")
    win.minsize(520, 300)

    top = tk.Frame(win, bg=BG)
    top.pack(fill="x", padx=10, pady=(10, 4))
    tk.Label(top, text="Search", bg=BG, fg=FG).pack(side="left")
    query = tk.StringVar()
    tk.Entry(top, textvariable=query, width=32).pack(side="left", padx=6)

    body = tk.PanedWindow(win, orient="horizontal", bg=BG, sashwidth=6, bd=0)
    body.pack(fill="both", expand=True, padx=10)
    left = tk.Frame(body, bg=BG)
    tree = ttk.Treeview(left, columns=("when", "q"), show="headings", selectmode="browse")
    tree.heading("when", text="When")
    tree.heading("q", text="You asked")
    tree.column("when", width=95, stretch=False)
    tree.column("q", width=210)
    sb = ttk.Scrollbar(left, command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    txt = tk.Text(body, wrap="word", font=("Segoe UI", 11), bg="white", fg=FG, relief="flat",
                  padx=10, pady=8, state="disabled")
    txt.tag_configure("q", font=("Segoe UI", 11, "bold"), foreground=ACCENT, spacing3=6)
    body.add(left, width=330)
    body.add(txt)

    shown = {}

    def show(_=None):
        sel = tree.selection()
        item = shown.get(sel[0]) if sel else None
        txt.config(state="normal")
        txt.delete("1.0", "end")
        if item:
            txt.insert("end", item["q"] + "\n", "q")
            txt.insert("end", item["a"] + "\n")
            if item.get("src"):
                txt.insert("end", "\nSources (click to open)\n", "q")
            for n, url in enumerate(item.get("src", [])):
                tag = f"link{n}"
                txt.tag_configure(tag, foreground="#1a5fb4", underline=True)
                txt.tag_bind(tag, "<Button-1>", lambda e, u=url: webbrowser.open(u))
                txt.tag_bind(tag, "<Enter>", lambda e: txt.config(cursor="hand2"))
                txt.tag_bind(tag, "<Leave>", lambda e: txt.config(cursor=""))
                txt.insert("end", url, tag)
                txt.insert("end", "\n")
        elif not h.items:
            txt.insert("end", "Nothing here yet. Ask me something!")
        txt.config(state="disabled")

    def refresh(*_):
        tree.delete(*tree.get_children())
        shown.clear()
        for i in h.search(query.get()):
            d = datetime.datetime.fromtimestamp(i["t"])
            shown[tree.insert("", "end", values=(f"{d:%b %d %H:%M}", i["q"].replace("\n", " ")))] = i
        kids = tree.get_children()
        if kids:
            tree.selection_set(kids[0])
        show()

    def copy():
        sel = tree.selection()
        if sel and sel[0] in shown:
            win.clipboard_clear()
            win.clipboard_append(shown[sel[0]]["a"])
            copy_btn.config(text="Copied!")
            win.after(1200, lambda: copy_btn.winfo_exists() and copy_btn.config(text="Copy answer"))

    def clear():
        if h.items and messagebox.askyesno("Clear history", f"Delete all {len(h.items)} saved answers? "
                                           "This can't be undone.", parent=win):
            h.clear()
            refresh()

    def close():
        h.on_add = None
        app.history_win = None
        win.destroy()

    btns = tk.Frame(win, bg=BG)
    btns.pack(fill="x", padx=10, pady=8)
    copy_btn = tk.Button(btns, text="Copy answer", command=copy, bg=ACCENT, fg="white", relief="flat", padx=12)
    copy_btn.pack(side="left")
    tk.Button(btns, text="Clear history...", command=clear, relief="flat", padx=12).pack(side="right")

    tree.bind("<<TreeviewSelect>>", show)
    query.trace_add("write", refresh)
    h.on_add = refresh
    win.protocol("WM_DELETE_WINDOW", close)
    refresh()
