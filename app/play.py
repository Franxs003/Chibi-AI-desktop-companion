"""Snacks and rock-paper-scissors."""
import random
import time
import tkinter as tk

SNACKS = {
    "strawberry": ("🍓", ["A strawberry! So sweet~ 🍓", "*nom nom* ...can I have another? 🍓"]),
    "cookie": ("🍪", ["Crunchy! Thank you~ 🍪", "Cookie!! You're the best! 🍪"]),
    "onigiri": ("🍙", ["Onigiri! What's inside? ...Tuna! 🍙", "*happy munching* 🍙"]),
    "cake": ("🍰", ["C-cake?! Is it a special day? 🍰", "I'm saving the strawberry for last~ 🍰"]),
    "pizza": ("🍕", ["Pizza party! Just the two of us~ 🍕", "So cheesy! I love it! 🍕"]),
}
FULL = ["I'm so full... maybe later? 😵", "*pats tummy* No more, I'll burst!", "Save it for me? I really can't eat more~"]

MOVES = {"rock": "✊", "paper": "✋", "scissors": "✌"}
BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}


class Tummy:
    """She gets full after 4 snacks within an hour."""
    def __init__(self):
        self.eaten = []

    def feed(self, snack=""):
        """Returns (line, was_eaten)."""
        now = time.time()
        self.eaten = [t for t in self.eaten if now - t < 3600]
        if len(self.eaten) >= 4:
            return random.choice(FULL), False
        self.eaten.append(now)
        key = next((k for k in SNACKS if k in snack.lower()), None) or random.choice(list(SNACKS))
        return random.choice(SNACKS[key][1]), True


def judge(you, her):
    return 0 if you == her else (1 if BEATS[you] == her else -1)


def rps_round(mood, you):
    her = random.choice(list(MOVES))
    r = judge(you, her)
    mood.rps[0 if r > 0 else 1 if r < 0 else 2] += 1
    show = f"I picked {her} {MOVES[her]}! "
    line = {1: ["You win! One more!", "Aww, you got me!", "No fair, you read my mind!"],
            -1: ["I win! Hehe~ 🏆", "Victory! Bow before me! 😆", "Too easy~ ✨"],
            0: ["A tie! Again!", "Same! Are we twins?"]}[r]
    return show + random.choice(line), r


def open_rps(app):
    if getattr(app, "rps_win", None):
        return
    win = tk.Toplevel(app.root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.config(bg="#c15f3c")
    box = tk.Frame(win, bg="#fffaf5")
    box.pack(padx=2, pady=2)
    score = tk.Label(box, bg="#fffaf5", fg="#3a2a22", font=("Segoe UI", 9))

    def refresh():
        w, l, t = app.mood.rps
        score.config(text=f"You {w}  -  {l} {app.name}   (ties {t})")

    def close():
        app.rps_win = None
        win.destroy()

    def play(move):
        if app.busy:
            return
        line, r = rps_round(app.mood, move)
        app.interacted(0.5)
        app.set_state(app.pose("cheer", "happy") if r < 0 else "happy" if r == 0 else app.pose("angry", "dragged"), 2.5)
        app.say(line, 4)
        refresh()

    row = tk.Frame(box, bg="#fffaf5")
    row.pack(padx=8, pady=(6, 2))
    for m, icon in MOVES.items():
        tk.Button(row, text=f"{icon} {m.title()}", command=lambda m=m: play(m), bg="#c15f3c", fg="white",
                  relief="flat", font=("Segoe UI", 10), padx=8).pack(side="left", padx=3)
    tk.Button(row, text="✖", command=close, relief="flat", bg="#fffaf5").pack(side="left", padx=3)
    score.pack(pady=(0, 5))
    refresh()
    app.rps_win = win
    app.beside(win)
