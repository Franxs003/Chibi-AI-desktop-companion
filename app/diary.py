"""Her diary: a few lines per day about what you talked about, so she can remember past days
("how did the raid go yesterday?"). Written once a day from the chat history, kept in diary.json,
never leaves this PC except as part of her own prompt."""
import datetime
import re

import storage
from storage import log

FILE = "diary.json"
KEEP_DAYS = 30
NOTHING = "NOTHING"
COMMON = {"about", "their", "there", "they're", "which", "would", "could", "should", "really", "think",
          "user", "users", "discussed", "talked", "asked", "wanted", "mentioned", "shared", "something",
          "things", "where", "while", "after", "before", "today", "yesterday", "because", "playing"}
ROUTINE = re.compile(r"(?i)^(open|close|launch|start|play|pon|abre|set a timer|timer|volume|mute|pause|skip|next|"
                     r"stop|snap|type|send|install|search)\b")


class Diary:
    def __init__(self):
        self.days = storage.load(FILE, {})

    def save(self):
        keep = sorted(self.days)[-KEEP_DAYS:]
        self.days = {d: self.days[d] for d in keep}
        storage.save(FILE, self.days)

    @staticmethod
    def _day(t):
        return datetime.date.fromtimestamp(t).isoformat()

    def pending(self, items, today=None):
        """Past days (newest first, at most 3) that have chats but no diary entry yet."""
        today = today or datetime.date.today().isoformat()
        days = sorted({self._day(i.get("t", 0)) for i in items} - set(self.days) - {today}, reverse=True)
        return days[:3]

    def write(self, day, items, ask):
        """Summarise one day's chats with `ask(prompt) -> text or None`. True if an entry was saved."""
        chats = [i for i in items if self._day(i.get("t", 0)) == day]
        lines = []
        for i in chats:
            q, a = i.get("q", ""), i.get("a", "")
            if ROUTINE.match(q.lstrip("📱 ")):
                continue                                  # "open steam" isn't worth remembering
            lines.append(f"User: {q[:300]}\nYou: {a[:300]}")
        if not lines:
            self.days[day] = ""
            self.save()
            return True
        when = datetime.date.fromisoformat(day).strftime("%A %B %d")
        prompt = ("Here are your chats with the user on " + when + ":\n\n" + "\n\n".join(lines[-40:]) +
                  "\n\nWrite 1 to 4 very short bullet points (one line each, third person, e.g. '- They had an exam "
                  "on Friday and were nervous') about things a good friend would remember and might ask about "
                  "later: plans, events, worries, wins, games they played, people they mentioned. Skip routine "
                  f"commands and small talk. Reply with only the bullet points, or just {NOTHING} if there's "
                  "nothing personal worth remembering.")
        try:
            text = (ask(prompt) or "").strip()
        except Exception:
            log.exception("Diary entry failed")
            return False
        if not text:
            return False                                  # the AI didn't answer; try again later
        bullets = [l.strip() for l in text.splitlines() if l.strip().startswith(("-", "*", "•"))]
        # small models invent things ("a hike on Saturday"); keep only lines backed by the real chats
        said = set(re.findall(r"\w{5,}", " ".join(lines).lower()))
        bullets = [b for b in bullets if len(set(re.findall(r"\w{5,}", b.lower())) & said - COMMON) >= 2]
        self.days[day] = "" if NOTHING in text.upper() and not bullets else "\n".join(bullets[:4])[:600]
        self.save()
        log.info("Diary: wrote %s (%d lines)", day, len(bullets))
        return True

    def prompt(self, today=None):
        """The last few days, for her system prompt."""
        today = datetime.date.fromisoformat(today) if today else datetime.date.today()
        out = []
        for day in sorted(self.days, reverse=True)[:3]:
            text = self.days[day]
            if not text:
                continue
            n = (today - datetime.date.fromisoformat(day)).days
            if n < 1 or n > 14:
                continue
            label = "Yesterday" if n == 1 else f"{datetime.date.fromisoformat(day):%A} ({n} days ago)"
            out.append(f"{label}:\n{text}")
        if not out:
            return ""
        return ("\nFrom your diary of earlier days with the user (bring one up only when it fits naturally, "
                "e.g. ask how something went - at most once per conversation, and never list it all):\n"
                + "\n".join(reversed(out)))
