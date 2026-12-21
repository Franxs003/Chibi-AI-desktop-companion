"""Companion extras: day log & evening summary, daily streak & stickers, clipboard history,
Steam watcher and sticky notes."""
import ctypes
import datetime
import os
import random
import re
import time
import tkinter as tk
import winreg

import storage

BG, ACCENT, INK = "#fffaf5", "#c15f3c", "#3a2a22"
user32 = ctypes.windll.user32

# ---------- what you did today ----------
CATS = {
    "coding": {"code.exe", "idea64.exe", "netbeans64.exe", "netbeans.exe", "devenv.exe", "pycharm64.exe",
               "sublime_text.exe", "notepad++.exe", "windowsterminal.exe", "cursor.exe", "eclipse.exe",
               "android studio.exe", "studio64.exe", "claude.exe"},
    "browsing": {"chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "opera_gx.exe"},
    "chatting": {"discord.exe", "telegram.exe", "whatsapp.exe", "slack.exe", "teams.exe", "ms-teams.exe"},
    "studying": {"winword.exe", "excel.exe", "powerpnt.exe", "acrord32.exe", "acrobat.exe", "onenote.exe",
                 "notion.exe", "obsidian.exe"},
}
LABEL = {"coding": "coding", "gaming": "gaming", "browsing": "browsing", "chatting": "chatting",
         "studying": "studying", "watching": "watching videos", "other": "other stuff"}


def nice(sec):
    m = int(sec // 60)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m} min"


class DayLog:
    FILE = "daylog.json"

    def __init__(self):
        self.days = storage.load(self.FILE, {})
        self.last_save = time.time()

    def today(self):
        key = datetime.date.today().isoformat()
        if key not in self.days:
            for old in sorted(self.days)[:-13]:       # keep two weeks
                del self.days[old]
            self.days[key] = {"time": {}, "apps": {}, "count": {}, "games": {}}
        return self.days[key]

    def add(self, seconds, exe, in_game=False, game="", video=False):
        d = self.today()
        cat = ("gaming" if in_game and not video else "watching" if video else
               next((c for c, s in CATS.items() if exe in s), "other"))
        d["time"][cat] = d["time"].get(cat, 0) + seconds
        if exe:
            d["apps"][exe] = d["apps"].get(exe, 0) + seconds
        if game and cat == "gaming":
            d["games"][game] = d["games"].get(game, 0) + seconds
        if time.time() - self.last_save > 120:
            self.save()

    def count(self, what, n=1):
        d = self.today()
        d["count"][what] = d["count"].get(what, 0) + n

    def save(self):
        self.last_save = time.time()
        storage.save(self.FILE, self.days)

    def summary(self, which="today"):
        if which == "week":
            keys = sorted(self.days)[-7:]
            tot = {}
            for k in keys:
                for c, s in self.days[k]["time"].items():
                    tot[c] = tot.get(c, 0) + s
            if not tot:
                return "I haven't watched a whole week yet~"
            parts = [f"{LABEL.get(c, c)} {nice(s)}" for c, s in sorted(tot.items(), key=lambda x: -x[1]) if s >= 300]
            return f"This week ({len(keys)} days): " + ", ".join(parts) + "."
        d = self.today()
        t = {c: s for c, s in d["time"].items() if s >= 120 and c != "other"}
        c = d["count"]
        if not t and not c:
            return "We haven't done much today yet~ The day's still young!"
        bits = [f"{LABEL[k]} {nice(s)}" for k, s in sorted(t.items(), key=lambda x: -x[1])]
        out = "Today you did: " + (", ".join(bits) if bits else "a little bit of everything") + "."
        if d["games"]:
            g = max(d["games"].items(), key=lambda x: x[1])
            out += f" Most played: {g[0]} ({nice(g[1])})."
        extra = []
        if c.get("focus"):
            extra.append(f"{c['focus']} focus round{'s' if c['focus'] > 1 else ''} 🍅")
        if c.get("questions"):
            extra.append(f"{c['questions']} question{'s' if c['questions'] > 1 else ''} for me")
        if c.get("code_jobs"):
            extra.append(f"{c['code_jobs']} coding job{'s' if c['code_jobs'] > 1 else ''} together")
        if c.get("quiz"):
            extra.append(f"{c['quiz']} quiz answer{'s' if c['quiz'] > 1 else ''} right")
        if extra:
            out += " Plus " + ", ".join(extra) + "."
        total = sum(d["time"].values())
        if t.get("gaming", 0) > 4 * 3600:
            out += " That's a LOT of gaming... rest your eyes, okay? 💤"
        elif t.get("coding", 0) + t.get("studying", 0) > 2 * 3600:
            out += " You worked really hard today, I'm proud of you! ✨"
        elif total > 8 * 3600:
            out += " Long day at the PC... get some rest~"
        return out


# ---------- daily streak & stickers ----------
STICKERS = {   # emoji: (name, rarity)
    "🌸": ("Sakura", 1), "🍓": ("Strawberry", 1), "⭐": ("Star", 1), "🍪": ("Cookie", 1), "🎀": ("Ribbon", 1),
    "☁️": ("Cloud", 1), "🍙": ("Onigiri", 1), "🐱": ("Kitty", 1), "🎵": ("Music note", 1), "🍵": ("Matcha", 1),
    "🌙": ("Moon", 2), "🦊": ("Fox", 2), "🎮": ("Controller", 2), "🧁": ("Cupcake", 2), "🐰": ("Bunny", 2),
    "🌈": ("Rainbow", 2), "🍰": ("Cake", 2), "💌": ("Love letter", 2),
    "👑": ("Crown", 3), "🦄": ("Unicorn", 3), "💎": ("Gem", 3), "🌟": ("Shooting star", 3), "🐉": ("Dragon", 3),
}
MILESTONES = {3: 2, 7: 3, 14: 3, 30: 3, 50: 3, 100: 3}


class Streak:
    FILE = "streak.json"

    def __init__(self):
        d = storage.load(self.FILE, {})
        self.last = d.get("last", "")
        self.days = int(d.get("days", 0))
        self.best = int(d.get("best", 0))
        self.stickers = dict(d.get("stickers", {}))

    def save(self):
        storage.save(self.FILE, {"last": self.last, "days": self.days, "best": self.best, "stickers": self.stickers})

    def check_in(self):
        """Call when you're at the PC. Returns (message, sticker) once per day, else None."""
        today = datetime.date.today()
        if self.last == today.isoformat():
            return None
        yesterday = (today - datetime.timedelta(days=1)).isoformat()
        broke = self.last and self.last != yesterday and self.days > 1
        self.days = self.days + 1 if self.last == yesterday else 1
        self.best = max(self.best, self.days)
        self.last = today.isoformat()
        rarity = MILESTONES.get(self.days) or (2 if random.random() < 0.2 else 1)
        pool = [e for e, (_, r) in STICKERS.items() if r == rarity]
        new = [e for e in pool if e not in self.stickers]
        e = random.choice(new or pool)
        self.stickers[e] = self.stickers.get(e, 0) + 1
        self.save()
        name, r = STICKERS[e]
        rare = {2: " (rare!)", 3: " (SUPER rare!!)"}.get(r, "")
        if self.days == 1:
            msg = ("Our streak reset... but let's start again! " if broke else "Day 1 of our streak! ")
        elif self.days in MILESTONES:
            msg = f"{self.days} days in a row!! 🎉 "
        else:
            msg = f"Day {self.days} of our streak! "
        msg += f"Here's a sticker for you: {e} {name}{rare}"
        return msg, e

    def collection_text(self):
        have = len(self.stickers)
        return (f"Streak: {self.days} day{'s' if self.days != 1 else ''} (best {self.best}). "
                f"Stickers: {have}/{len(STICKERS)} " + "".join(self.stickers))


def open_stickers(app):
    s = app.streak
    win = tk.Toplevel(app.root)
    win.title(f"{app.name}'s sticker book")
    win.config(bg=BG)
    win.attributes("-topmost", True)
    tk.Label(win, text=f"🔥 Streak: {s.days} day{'s' if s.days != 1 else ''}   (best: {s.best})",
             bg=BG, fg=ACCENT, font=("Segoe UI", 12, "bold")).pack(pady=(10, 2))
    tk.Label(win, text=f"{len(s.stickers)} / {len(STICKERS)} stickers — come say hi every day for more!",
             bg=BG, fg="#8a7a70").pack()
    grid = tk.Frame(win, bg=BG)
    grid.pack(padx=12, pady=10)
    for i, (e, (name, r)) in enumerate(sorted(STICKERS.items(), key=lambda x: x[1][1])):
        have = s.stickers.get(e, 0)
        cell = tk.Frame(grid, bg={1: "#fbeee6", 2: "#e8f0fb", 3: "#fdf3d0"}[r], padx=6, pady=4)
        cell.grid(row=i // 6, column=i % 6, padx=3, pady=3, sticky="nsew")
        tk.Label(cell, text=e if have else "?", font=("Segoe UI Emoji", 20), bg=cell["bg"],
                 fg=INK if have else "#c9b8ac").pack()
        tk.Label(cell, text=(name + (f" x{have}" if have > 1 else "")) if have else "???", bg=cell["bg"],
                 fg="#6a5a50", font=("Segoe UI", 8)).pack()
    tk.Button(win, text="Close", command=win.destroy, relief="flat", bg=ACCENT, fg="white").pack(pady=(0, 10))
    app.beside(win)


# ---------- clipboard history ----------
class ClipHistory:
    """Remembers the last 30 things you copied (text only, only while she's running, never saved to disk)."""

    def __init__(self):
        self.items = []          # (time, text)
        self.seq = user32.GetClipboardSequenceNumber()

    def poll(self, root):
        seq = user32.GetClipboardSequenceNumber()
        if seq == self.seq:
            return
        self.seq = seq
        try:
            text = root.clipboard_get()
        except tk.TclError:
            return                     # not text (an image or files)
        if not text.strip() or len(text) > 20000:
            return
        import pc
        if time.time() - pc.OWN_CLIPS.get(text, 0) < 10:
            return                     # she pasted this herself (e.g. typing on Discord for you)
        if self.items and self.items[-1][1] == text:
            return
        self.items = [i for i in self.items if i[1] != text][-29:] + [(time.time(), text)]

    def ago(self, minutes):
        """The thing copied closest to `minutes` ago."""
        if not self.items:
            return None
        target = time.time() - minutes * 60
        return min(self.items, key=lambda i: abs(i[0] - target))


def open_clipboard(app):
    win = tk.Toplevel(app.root)
    win.title("Things you copied")
    win.config(bg=BG)
    win.attributes("-topmost", True)
    items = list(reversed(app.clips.items))
    tk.Label(win, text="Click one to copy it again (only kept while I'm running, never saved).",
             bg=BG, fg="#8a7a70").pack(padx=10, pady=(8, 2), anchor="w")
    if not items:
        tk.Label(win, text="You haven't copied anything since I woke up~", bg=BG, fg=INK).pack(padx=10, pady=10)
    box = tk.Frame(win, bg=BG)
    box.pack(fill="both", expand=True, padx=8, pady=4)

    def copy(text):
        app.root.clipboard_clear()
        app.root.clipboard_append(text)
        app.clips.seq = -1
        app.say("Copied it again! 📋", 2)
        win.destroy()

    for t, text in items[:20]:
        mins = int((time.time() - t) // 60)
        ago = "just now" if mins < 1 else f"{mins} min ago" if mins < 60 else f"{mins // 60} h ago"
        short = re.sub(r"\s+", " ", text)[:90] + ("…" if len(text) > 90 else "")
        b = tk.Button(box, text=f"{ago:>11}   {short}", anchor="w", justify="left", relief="flat", bg="#fbeee6",
                      fg=INK, font=("Consolas", 9), command=lambda x=text: copy(x))
        b.pack(fill="x", pady=1)
    tk.Button(win, text="Forget all", command=lambda: (app.clips.items.clear(), win.destroy()),
              relief="flat").pack(side="left", padx=10, pady=8)
    tk.Button(win, text="Close", command=win.destroy, relief="flat", bg=ACCENT, fg="white").pack(side="right", padx=10, pady=8)
    app.beside(win)


# ---------- Steam ----------
class Steam:
    """Reads Steam's own registry keys: what's running and what just finished downloading."""
    KEY = r"Software\Valve\Steam"

    def __init__(self):
        self.updating = {}
        self.running = 0
        self.names = {}
        self.first = True

    def _read(self):
        out = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY) as k:
                running = int(winreg.QueryValueEx(k, "RunningAppID")[0] or 0)
                path = winreg.QueryValueEx(k, "SteamPath")[0]
        except OSError:
            return None
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY + r"\Apps") as apps:
                i = 0
                while True:
                    try:
                        aid = winreg.EnumKey(apps, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        with winreg.OpenKey(apps, aid) as a:
                            up = int(winreg.QueryValueEx(a, "Updating")[0] or 0)
                            try:
                                name = winreg.QueryValueEx(a, "Name")[0]
                            except OSError:
                                name = ""
                    except OSError:
                        continue
                    out[aid] = up
                    if name:
                        self.names.setdefault(aid, name)
        except OSError:
            pass
        return running, path, out

    def name(self, aid, path):
        aid = str(aid)
        if aid in self.names:
            return self.names[aid]
        libs = [os.path.join(path, "steamapps")]
        try:
            vdf = open(os.path.join(path, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore").read()
            libs += [os.path.join(p.replace("\\\\", "\\"), "steamapps") for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]
        except OSError:
            pass
        for lib in libs:
            try:
                acf = open(os.path.join(lib, f"appmanifest_{aid}.acf"), encoding="utf-8", errors="ignore").read()
                m = re.search(r'"name"\s+"([^"]+)"', acf)
                if m:
                    self.names[aid] = m.group(1)
                    return m.group(1)
            except OSError:
                continue
        return "a game"

    def poll(self):
        """Returns a list of ("done", name) / ("started", name) events."""
        r = self._read()
        if not r:
            return []
        running, path, ups = r
        events = []
        if not self.first:
            for aid, up in ups.items():
                if self.updating.get(aid) and not up:
                    events.append(("done", self.name(aid, path)))
            if running and running != self.running:
                events.append(("started", self.name(running, path)))
        self.first = False
        self.updating, self.running = ups, running
        self.path = path
        return events

    def status(self):
        r = self._read()
        if not r:
            return "I can't find Steam on this PC~"
        running, path, ups = r
        busy = [self.name(a, path) for a, u in ups.items() if u]
        bits = []
        if running:
            bits.append(f"You're playing {self.name(running, path)}.")
        bits.append("Downloading: " + ", ".join(busy) + "." if busy else "Nothing is downloading on Steam right now.")
        return " ".join(bits)

    def current_game(self):
        return self.name(self.running, self.path) if self.running and getattr(self, "path", None) else ""


# ---------- sticky notes ----------
class StickyNotes:
    FILE = "sticky.json"

    def __init__(self, app):
        self.app = app
        self.notes = storage.load(self.FILE, [])     # {"text", "x", "y", "time"}
        self.wins = []

    def save(self):
        storage.save(self.FILE, self.notes)

    def restore(self):
        for n in list(self.notes):
            self._show(n)

    def add(self, text, x=None, y=None):
        if x is None:
            l, t, r, b = self.app.area
            x = int(min(max(self.app.x - 200, l + 20), r - 240))
            y = int(max(t + 40, self.app.y + 40))
        n = {"text": text.strip(), "x": x, "y": y, "time": time.time()}
        self.notes.append(n)
        self.save()
        self._show(n)

    def _show(self, n):
        win = tk.Toplevel(self.app.root)
        win.overrideredirect(True)
        win.attributes("-topmost", False)
        win.config(bg="#e8c95a")
        top = tk.Frame(win, bg="#f3d86a", height=18, cursor="fleur")
        top.pack(fill="x")
        pin = tk.Label(top, text=f"📌 from {self.app.name}", bg="#f3d86a", fg="#7a6020", cursor="fleur",
                       font=("Segoe UI", 8))
        pin.pack(side="left", padx=4)
        x_btn = tk.Label(top, text="✕", bg="#f3d86a", fg="#7a6020", cursor="hand2", font=("Segoe UI", 9, "bold"))
        x_btn.pack(side="right", padx=4)
        body = tk.Label(win, text=n["text"], bg="#fff1a8", fg="#4a3a10", font=("Segoe Print", 10), wraplength=200,
                        justify="left", padx=10, pady=8, cursor="fleur")
        body.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        win.geometry(f"+{int(n['x'])}+{int(n['y'])}")
        drag = {}

        def press(e):
            drag["p"] = (e.x_root - win.winfo_x(), e.y_root - win.winfo_y())
            win.lift()

        def move(e):
            if "p" not in drag:
                return
            dx, dy = drag["p"]
            win.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

        def release(_):
            if drag.pop("p", None) is None:
                return
            win.update_idletasks()                 # let the move land before reading the position
            n["x"], n["y"] = win.winfo_x(), win.winfo_y()
            self.save()

        def close(_=None):
            if n in self.notes:
                self.notes.remove(n)
                self.save()
            win.destroy()
            self.app.say(random.choice(["Note done! ✔", "Bye bye, note~"]), 2)
        for w in (win,):          # a Toplevel's bindings cover all its parts: grab the note anywhere
            w.bind("<ButtonPress-1>", press)
            w.bind("<B1-Motion>", move)
            w.bind("<ButtonRelease-1>", release)
        x_btn.bind("<Button-1>", close)
        self.wins.append(win)

HELP = [
    ("Ask & chat", "Click me, press the hotkey or say my name, then ask anything (I search the web).\n"
                   "\"let's talk\" opens a chat window and I keep listening · \"bye\" ends it"),
    ("Your screen", "\"what's on my screen?\" · \"watch my screen\" / \"stop watching my screen\" (I react while you play)\n"
                    "\"don't react to this game\" · Ctrl+Alt+W pauses watching for an hour"),
    ("Your PC", "\"put Discord on my second monitor\" · \"snap Chrome to the left\" · \"minimize everything except VS Code\"\n"
                "\"how's my PC?\" · \"switch to headphones\" · \"volume 30\" · \"open steam\" · \"close chrome\""),
    ("Files", "\"find my java project\" · \"open my last downloaded pdf\" · \"what did I copy?\" · \"type: hello\""),
    ("Code", "\"make me a Java program that...\" (I write files in your code folder) · \"run my code\" · \"undo\""),
    ("Time", "\"remind me at 18:30 to call mom\" · \"timer 5 minutes\" · \"focus 25\" · \"show my reminders\""),
    ("Study", "\"quiz me on photosynthesis\" · \"make flashcards about the French revolution\" · \"study my flashcards\""),
    ("Games", "\"what's downloading on steam?\" · \"add Path of Exile 2 to my watchlist\" · \"gaming mode\""),
    ("Wikis & brain", "\"get the wiki for Hades\" · \"set up your offline brain\" (free, answers without Claude)\n"
                       "\"that's wrong\" / \"that's wrong, it's ...\" (I write it down and do better) · \"show your mistakes\""),
    ("Your day", "\"how was my day?\" · \"how was my week?\" · \"my stickers\" · \"daily briefing\""),
    ("Fun", "\"throw a paper plane\" · \"blow bubbles\" · \"rock paper scissors\" · \"have a cookie\" · \"sticky note: drink water\""),
    ("Phone", "Settings > Phone: text me from Telegram for reminders, notes, your PC and Steam."),
]


def open_help(app):
    win = tk.Toplevel(app.root)
    win.title(f"What {app.name} can do")
    win.config(bg=BG)
    win.attributes("-topmost", True)
    tk.Label(win, text=f"Things you can say to {app.name} ✨", bg=BG, fg=ACCENT,
             font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=14, pady=(12, 4))
    for title, text in HELP:
        f = tk.Frame(win, bg=BG)
        f.pack(fill="x", padx=14, pady=3)
        tk.Label(f, text=title, bg=BG, fg=ACCENT, width=13, anchor="nw", font=("Segoe UI", 10, "bold")).pack(side="left", anchor="n")
        tk.Label(f, text=text, bg=BG, fg=INK, justify="left", wraplength=560, anchor="w").pack(side="left", fill="x")
    tk.Button(win, text="Close", command=win.destroy, relief="flat", bg=ACCENT, fg="white").pack(pady=10)
    app.beside(win)
