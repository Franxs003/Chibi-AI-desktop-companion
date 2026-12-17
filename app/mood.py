"""The companion's mood and affection, saved between runs in state.json."""
import datetime
import random
import time

import storage

FILE = "state.json"

# Bond only ever grows; each level unlocks new lines.
BOND = [(0, "Acquaintances"), (25, "Friends"), (75, "Good friends"), (200, "Best friends"),
        (450, "Partners in crime"), (900, "Inseparable")]
UNLOCKED = {
    1: {"idle": ["I'm glad I live on your desktop~", "Wanna play rock-paper-scissors later? ✊"],
        "pat": ["You pat better than anyone else! 😊"]},
    2: {"idle": ["I've been practicing my waves. See? 👋", "I saved you the best spot on the taskbar~"],
        "pat": ["I was hoping you'd do that~ 💕"]},
    3: {"idle": ["Best friends share snacks, you know. 🍪 Just saying.", "We make a pretty good team, huh? ✨"],
        "pat": ["Official best friend pats! 🥰"]},
    4: {"idle": ["Today's plan: cause a little trouble, then snacks. 😆", "I already know what you're about to open~"],
        "pat": ["*secret handshake* ...and pats! ✨"]},
    5: {"idle": ["Wherever your cursor goes, I go! 💖", "Thanks for spending so much time with me~"],
        "pat": ["A thousand pats and I still love them! 💖"]},
}


class Mood:
    def __init__(self):
        self.char = None            # the character pack, for its own lines
        self.affection = 50.0       # 0..100
        self.last_interaction = time.time()
        self.last_seen_day = ""
        self.total_pats = 0
        self.last_briefing = ""
        self.bond = 0.0
        self.rps = [0, 0, 0]        # you won, she won, ties
        self.level_up = None        # set when a new bond level was just reached
        d = storage.load(FILE, {})
        try:
            self.affection = float(d.get("affection", 50))
            self.last_interaction = float(d.get("last_interaction", time.time()))
            self.last_seen_day = d.get("last_seen_day", "")
            self.total_pats = int(d.get("total_pats", 0))
            self.last_briefing = d.get("last_briefing", "")
            self.bond = float(d.get("bond", min(40, self.total_pats)))   # old friends start ahead
            self.rps = [int(n) for n in d.get("rps", [0, 0, 0])][:3]
        except (TypeError, ValueError):
            pass
        self.away_at_start = time.time() - self.last_interaction

    def save(self):
        storage.save(FILE, {"affection": round(self.affection, 1),
                            "last_interaction": self.last_interaction,
                            "last_seen_day": self.last_seen_day,
                            "total_pats": self.total_pats,
                            "last_briefing": self.last_briefing,
                            "bond": round(self.bond, 1),
                            "rps": self.rps})

    def bond_level(self):
        return max(i for i, (need, _) in enumerate(BOND) if self.bond >= need)

    def bond_text(self):
        lv = self.bond_level()
        s = f"Bond level {lv + 1}: {BOND[lv][1]}! 💕"
        if lv + 1 < len(BOND):
            s += f" {BOND[lv + 1][0] - self.bond:.0f} more points to the next level."
        return s + f" ({self.total_pats} pats so far)"

    def _unlocked(self, kind):
        return [l for lv in range(1, self.bond_level() + 1) for l in UNLOCKED[lv][kind]]

    def bump(self, amount):
        self.affection = max(0.0, min(100.0, self.affection + amount))
        before = self.bond_level()
        self.bond += max(0.0, amount)
        if self.bond_level() > before:
            self.level_up = self.bond_level()
        self.last_interaction = time.time()
        self.save()

    def lonely(self):
        return time.time() - self.last_interaction > 3600

    def level(self):
        if self.affection >= 75:
            return "love"
        if self.affection >= 40:
            return "friendly"
        return "shy"

    def decay(self, dt):
        # slowly drifts back toward 50 when you're not around
        self.affection += (50 - self.affection) * min(1.0, dt / (6 * 3600))

    # ---------- lines ----------
    def own(self, kind):
        return self.char.line_pool(kind) if self.char else []

    def greeting(self, name):
        h = datetime.datetime.now().hour
        part = ("Good morning" if 5 <= h < 12 else "Good afternoon" if h < 18
                else "Good evening" if h < 23 else "You're up late")
        today = datetime.date.today().isoformat()
        first_today = self.last_seen_day != today
        self.last_seen_day = today
        self.save()
        if self.away_at_start > 2 * 86400:
            return f"{part}! It's been days... I missed you! 🥺💕"
        if first_today and self.level() == "love":
            return f"{part}! I was waiting for you~"
        own = self.own("greeting")
        if own and random.random() < 0.7:
            try:
                return random.choice(own).format(part=part, name=name)
            except (KeyError, IndexError, ValueError):
                return random.choice(own)
        if first_today:
            return f"{part}! {name} reporting for duty!"
        return f"{part}! I'm back~"

    def pat_line(self):
        self.total_pats += 1
        lvl = self.level()
        if self.total_pats % 50 == 0:
            return f"That's {self.total_pats} pats! I'm keeping count, you know~"
        return random.choice(self._unlocked("pat") + self.own("pat") * 2 + {
            "love": ["Ehehe~ I like you a lot, you know? 💕", "More, more! 🥰", "*melts happily* 💖",
                     "Best. Pats. Ever."],
            "friendly": ["Ehehe~ 😊", "Hehe, that tickles! 💕", "*happy noises*", "Yay, pats!"],
            "shy": ["O-oh! Um... thanks.", "*blushes* 😳", "...that was nice."],
        }[lvl])

    def poke_line(self, count):
        if count >= 5:
            return random.choice(self.own("annoyed") or ["HEY! Stop poking me!", "That's enough!",
                                                         "I'm gonna bite your cursor!"])
        return random.choice(self.own("poke") or ["Hm?", "What is it?", "*poke back*", "Yes yes, I'm here!"])

    def welcome_line(self):
        return random.choice(self.own("welcome_back") or ["Oh! You're back~", "*yawn* ...welcome back!"])

    def sulk_line(self):
        return random.choice(self.own("sulk") or ["Hmph... you forgot about me for so long.",
                              "Oh, NOW you remember I exist?",
                              "...I wasn't lonely or anything. Hmph."])

    def idle_line(self):
        lvl = self.level()
        lines = {
            "love": ["I like hanging out with you~", "Don't forget to rest, okay? I worry!",
                     "Need anything? I'm right here~"],
            "friendly": ["Need anything looked up? Just ask!", "Remember to drink some water~ 💧",
                         "Stretch break? Your back will thank you."],
            "shy": ["...", "Um, I'm here if you need me.", "*fidgets*"],
        }[lvl]
        return random.choice(lines + self._unlocked("idle") + self.own("idle") * 2)
