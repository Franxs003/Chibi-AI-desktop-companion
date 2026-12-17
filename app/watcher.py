"""Screen watching: now and then she looks at your screen and reacts to what's happening in your game.

Privacy: off unless you turn it on; pictures are never kept (deleted right after Claude sees them) and never
go in the chat history; private apps and windows are never looked at.
"""
import collections
import json
import os
import random
import re
import time

import numpy as np
from PIL import Image, ImageGrab

import storage

PRIVATE_EXES = {"keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "dashlane.exe", "lastpass.exe",
                "enpass.exe", "nordpass.exe", "proton pass.exe", "authy desktop.exe", "mstsc.exe", "credentialuibroker.exe",
                "consent.exe", "logonui.exe", "lockapp.exe", "signal.exe", "whatsapp.exe", "telegram.exe", "outlook.exe",
                "thunderbird.exe", "olk.exe"}
PRIVATE_WORDS = re.compile(r"incognito|inprivate|private brows|navegaci[oó]n privada|password|contrase[nñ]a|"
                           r"\bbank|\bbanco|paypal|bizum|revolut|wallet|log ?in\b|sign ?in\b|iniciar sesi[oó]n|"
                           r"\bgmail\b|\boutlook\b|inbox|bandeja de entrada|tax|hacienda|medical|m[eé]dico", re.I)


def thumb(img):
    return np.asarray(img.convert("L").resize((96, 54), Image.BILINEAR), dtype=np.float32)


def change(a, b):
    """0 = identical, ~100 = completely different."""
    return float(np.mean(np.abs(a - b))) if a is not None and b is not None else 100.0


class Watcher:
    NOTES = "watch_notes.json"

    def __init__(self, cfg):
        self.cfg = cfg
        self.paused_until = 0
        self.next_look = time.time() + random.uniform(60, 180)
        self.looks = collections.deque()          # times of recent looks (hourly cap)
        self.last_thumb = None
        self.looking = False
        self.said = collections.deque(maxlen=20)  # recent lines, so she doesn't repeat herself
        self.notes = storage.load(self.NOTES, {})  # game -> short facts she learned

    # ---------- when ----------
    def enabled(self):
        return bool(self.cfg.get("watch_screen", False)) and time.time() > self.paused_until

    def muted(self, game):
        return game.lower() in [g.lower() for g in self.cfg.get("watch_muted", [])]

    def private(self, exe, title):
        never = {x.strip().lower() for x in self.cfg.get("watch_never", []) if x.strip()}
        return (exe in PRIVATE_EXES or exe in never or bool(PRIVATE_WORDS.search(title or ""))
                or any(n and n in (title or "").lower() for n in never))

    def due(self, now, in_game, exe, title, game):
        if not self.enabled() or self.looking or now < self.next_look:
            return False
        if self.cfg.get("watch_where", "games") == "games" and not in_game:
            return False
        if self.private(exe, title) or self.muted(game):
            return False
        while self.looks and now - self.looks[0] > 3600:
            self.looks.popleft()
        if len(self.looks) >= int(self.cfg.get("watch_per_hour", 10)):
            return False
        return True

    def schedule(self, soon=False):
        lo, hi = (0.5, 1.5) if soon else (float(self.cfg.get("watch_min_minutes", 3)),
                                          float(self.cfg.get("watch_max_minutes", 8)))
        self.next_look = time.time() + random.uniform(lo, max(lo, hi)) * 60

    # ---------- look ----------
    def grab(self, bbox, hide_rects):
        """A picture of the monitor with her (and her windows) painted out, plus how 'busy' it is."""
        a = ImageGrab.grab(bbox=bbox, all_screens=True)
        time.sleep(0.35)
        b = ImageGrab.grab(bbox=bbox, all_screens=True)
        motion = change(thumb(a), thumb(b))       # lots of movement = intense moment
        img = b.convert("RGB")
        if hide_rects:
            from PIL import ImageDraw
            d = ImageDraw.Draw(img)
            for l, t, r, bt in hide_rects:
                d.rectangle((l - bbox[0], t - bbox[1], r - bbox[0], bt - bbox[1]), fill=(0, 0, 0))
        return img, motion

    def worth_it(self, img, motion):
        """Skip boring (nothing changed since last time) and frantic moments (she talks when it's calm)."""
        th = thumb(img)
        diff = change(th, self.last_thumb)
        self.last_thumb = th
        if diff < float(self.cfg.get("watch_min_change", 6)):
            return False, "same as last time"
        if motion > 18 and random.random() < 0.75:
            return False, "too intense right now"
        return True, ""

    def prompt(self, game, situation, path):
        notes = self.notes.get(game, [])[-8:]
        return (f"(A screenshot of the user's screen right now is saved at: {path}. Read that image.)\n"
                f"Situation: {situation}\n"
                + (f"Things you know about how they play {game}: " + "; ".join(notes) + "\n" if notes else "")
                + ("Lines you said recently (never repeat or paraphrase these): " + " | ".join(self.said) + "\n"
                   if self.said else "")
                + "You're watching them over their shoulder. React to what's ACTUALLY on screen (the fight, the "
                  "menu, the scenery, a death, a win, loot, a funny moment) like a playful friend would: ONE short "
                  "line, max 14 words, at most one emoji, in the language they talk to you in. Be specific to what "
                  "you see. If nothing interesting is happening, set line to \"\".\n"
                  "Never read out or mention private info (names, messages, emails, numbers) even if visible.\n"
                  "Reply with ONLY JSON: {\"line\": \"...\", \"pose\": \"cheer|angry|happy|talking|thinking\", "
                  "\"note\": \"a short new fact about how they play this game, or empty\"}")

    def parse(self, reply):
        m = re.search(r"\{.*\}", reply or "", re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except ValueError:
            d = {}
        line = str(d.get("line", "")).strip().strip('"')[:160]
        pose = str(d.get("pose", "talking"))
        if pose not in ("cheer", "angry", "happy", "talking", "thinking"):
            pose = "talking"
        return line, pose, str(d.get("note", "")).strip()[:120]

    def learned(self, game, note):
        if not note or not game:
            return
        lst = self.notes.setdefault(game, [])
        if note.lower() not in (n.lower() for n in lst):
            lst.append(note)
            self.notes[game] = lst[-15:]
            storage.save(self.NOTES, self.notes)
