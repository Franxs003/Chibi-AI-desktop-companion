"""Study helper: quizzes and flashcards made by Claude, reviewed with simple spaced repetition."""
import datetime
import json
import random
import re
import tkinter as tk

import storage

BG, ACCENT, INK = "#fffaf5", "#c15f3c", "#3a2a22"
BOXES = [0, 1, 2, 4, 8, 16]          # days until the next review, per box


def quiz_prompt(topic, source=""):
    src = f"\n\nBase every question ONLY on this text:\n<<<\n{source[:12000]}\n>>>" if source else ""
    return (f"Make a 6-question multiple-choice study quiz about: {topic}.{src}\n"
            "Mix easy and harder questions that check real understanding, not trivia. Write in the same language "
            "as the topic/text (Spanish if it's Spanish). Reply with ONLY a JSON array, no other text:\n"
            '[{"q": "question", "options": ["A", "B", "C", "D"], "answer": 0, "why": "one-sentence explanation"}]\n'
            '"answer" is the index (0-3) of the right option.')


def cards_prompt(topic, source=""):
    src = f"\n\nUse ONLY this text:\n<<<\n{source[:12000]}\n>>>" if source else ""
    return (f"Make 10 study flashcards about: {topic}.{src}\nShort front (a question or term), short back "
            "(the answer in 1-2 sentences). Same language as the topic/text. Reply with ONLY a JSON array:\n"
            '[{"front": "...", "back": "..."}]')


def parse_json_list(reply):
    if not reply:
        return None
    m = re.search(r"\[.*\]", reply, re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def clean_quiz(data):
    out = []
    for q in data or []:
        try:
            opts = [str(o) for o in q["options"]][:4]
            a = int(q["answer"])
            if len(opts) >= 2 and 0 <= a < len(opts) and str(q["q"]).strip():
                out.append({"q": str(q["q"]), "options": opts, "answer": a, "why": str(q.get("why", ""))})
        except (KeyError, TypeError, ValueError):
            continue
    return out


class Deck:
    FILE = "flashcards.json"

    def __init__(self):
        self.cards = [c for c in storage.load(self.FILE, []) if isinstance(c, dict) and c.get("front")]

    def save(self):
        storage.save(self.FILE, self.cards)

    def add(self, cards, topic):
        have = {c["front"].lower() for c in self.cards}
        n = 0
        for c in cards or []:
            if not isinstance(c, dict):
                continue
            f, b = str(c.get("front", "")).strip(), str(c.get("back", "")).strip()
            if f and b and f.lower() not in have:
                self.cards.append({"front": f, "back": b, "topic": topic, "box": 0,
                                   "due": datetime.date.today().isoformat()})
                have.add(f.lower())
                n += 1
        self.save()
        return n

    def due(self):
        today = datetime.date.today().isoformat()
        return [c for c in self.cards if c.get("due", "") <= today]

    def grade(self, card, knew):
        card["box"] = min(len(BOXES) - 1, card.get("box", 0) + 1) if knew else 0
        card["due"] = (datetime.date.today() + datetime.timedelta(days=BOXES[card["box"]])).isoformat()
        self.save()


def _window(app, title):
    win = tk.Toplevel(app.root)
    win.title(title)
    win.config(bg=BG)
    win.attributes("-topmost", True)
    win.minsize(460, 300)
    return win


def open_quiz(app, topic, questions):
    """One question at a time; wrong answers become flashcards."""
    win = _window(app, f"Quiz: {topic}")
    state = {"i": 0, "right": 0, "wrong": []}
    head = tk.Label(win, bg=BG, fg=ACCENT, font=("Segoe UI", 10, "bold"))
    head.pack(anchor="w", padx=14, pady=(10, 0))
    qlabel = tk.Label(win, bg=BG, fg=INK, font=("Segoe UI", 12), wraplength=440, justify="left")
    qlabel.pack(anchor="w", padx=14, pady=8)
    box = tk.Frame(win, bg=BG)
    box.pack(fill="x", padx=14)
    note = tk.Label(win, bg=BG, fg="#6a5a50", wraplength=440, justify="left")
    note.pack(anchor="w", padx=14, pady=6)
    nxt = tk.Button(win, text="Next ▶", relief="flat", bg=ACCENT, fg="white")

    def show():
        for w in box.winfo_children():
            w.destroy()
        note.config(text="")
        nxt.pack_forget()
        if state["i"] >= len(questions):
            return finish()
        q = questions[state["i"]]
        head.config(text=f"Question {state['i'] + 1} of {len(questions)}")
        qlabel.config(text=q["q"])
        btns = []
        for n, o in enumerate(q["options"]):
            b = tk.Button(box, text=f"{'ABCD'[n]})  {o}", anchor="w", justify="left", wraplength=420,
                          relief="flat", bg="#fbeee6", fg=INK, command=lambda n=n: pick(n, btns))
            b.pack(fill="x", pady=2)
            btns.append(b)

    def pick(n, btns):
        q = questions[state["i"]]
        for b in btns:
            b.config(state="disabled")
        btns[q["answer"]].config(bg="#cfe8c4")
        if n == q["answer"]:
            state["right"] += 1
            note.config(text="✔ Correct! " + q["why"])
            app.day.count("quiz")
        else:
            btns[n].config(bg="#f4c7c0")
            state["wrong"].append({"front": q["q"], "back": q["options"][q["answer"]] + (" — " + q["why"] if q["why"] else "")})
            note.config(text="✖ Not quite. " + q["why"])
        state["i"] += 1
        nxt.config(text="Next ▶" if state["i"] < len(questions) else "See my score", command=show)
        nxt.pack(pady=(0, 10))

    def finish():
        r, n = state["right"], len(questions)
        head.config(text="Done!")
        added = app.deck.add(state["wrong"], topic) if state["wrong"] else 0
        qlabel.config(text=f"You got {r} out of {n}! " + ("Perfect!! 🎉" if r == n else "Great job! ✨" if r >= n * 0.7
                                                          else "Keep going, you'll get it! 💪"))
        if added:
            note.config(text=f"I made {added} flashcard{'s' if added > 1 else ''} from the ones you missed. "
                             "Say \"study my flashcards\" later!")
        tk.Button(box, text="Close", relief="flat", bg=ACCENT, fg="white", command=win.destroy).pack(pady=6)
        app.mood.bump(1 + r * 0.5)
        if r == n:
            app.set_state(app.pose("cheer", "happy"), 5)
        app.say(f"{r}/{n} on the {topic} quiz!" + (" You're amazing! 🎉" if r == n else ""), 5)
    show()
    app.beside(win)


def open_flashcards(app):
    due = app.deck.due()
    random.shuffle(due)
    if not app.deck.cards:
        app.say("You don't have flashcards yet! Say \"make flashcards about <topic>\" 📚", 5)
        return
    if not due:
        nxt = min(c["due"] for c in app.deck.cards)
        app.say(f"No cards due today! Next review: {nxt}. You've got {len(app.deck.cards)} cards~ ✨", 5)
        return
    win = _window(app, "Flashcards")
    st = {"i": 0, "knew": 0}
    head = tk.Label(win, bg=BG, fg=ACCENT, font=("Segoe UI", 10, "bold"))
    head.pack(anchor="w", padx=14, pady=(10, 0))
    card = tk.Label(win, bg="#fbeee6", fg=INK, font=("Segoe UI", 13), wraplength=420, justify="center",
                    padx=14, pady=24)
    card.pack(fill="both", expand=True, padx=14, pady=8)
    row = tk.Frame(win, bg=BG)
    row.pack(pady=(0, 12))

    def buttons(*bs):
        for w in row.winfo_children():
            w.destroy()
        for text, color, cmd in bs:
            tk.Button(row, text=text, relief="flat", bg=color, fg="white", padx=10, command=cmd).pack(side="left", padx=5)

    def front():
        if st["i"] >= len(due):
            head.config(text="All done for today!")
            card.config(text=f"You knew {st['knew']} of {len(due)} 🎉")
            app.mood.bump(1)
            return buttons(("Close", ACCENT, win.destroy))
        c = due[st["i"]]
        head.config(text=f"Card {st['i'] + 1} of {len(due)}" + (f"  ·  {c.get('topic', '')}" if c.get("topic") else ""))
        card.config(text=c["front"], bg="#fbeee6")
        buttons(("Show answer", ACCENT, back))

    def back():
        card.config(text=due[st["i"]]["back"], bg="#eef6ea")
        buttons(("✔ Knew it", "#7bbf6a", lambda: grade(True)), ("✖ Didn't know", "#d9645a", lambda: grade(False)))

    def grade(knew):
        app.deck.grade(due[st["i"]], knew)
        st["knew"] += knew
        st["i"] += 1
        front()
    front()
    app.beside(win)
