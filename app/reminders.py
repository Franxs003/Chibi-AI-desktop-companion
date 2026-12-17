"""Timers and reminders that survive a restart (reminders.json)."""
import datetime
import time

import storage

FILE = "reminders.json"


class Reminders:
    def __init__(self):
        items = storage.load(FILE, [])
        self.items = [i for i in items if isinstance(i, dict) and isinstance(i.get("due"), (int, float))]

    def _save(self):
        storage.save(FILE, self.items)

    def add(self, secs, label="", reminder=False):
        self.items.append({"due": time.time() + secs, "label": label or "", "reminder": bool(reminder)})
        self.items.sort(key=lambda i: i["due"])
        self._save()

    def due(self, now=None):
        now = now or time.time()
        return [i for i in self.items if i["due"] <= now]

    def done(self, items):
        self.items = [i for i in self.items if i not in items]
        self._save()

    def cancel(self, text=""):
        """Cancel everything matching the text ('' = all). Returns how many."""
        text = text.lower().strip()
        gone = [i for i in self.items if not text or text in i["label"].lower()]
        if gone:
            self.done(gone)
        return len(gone)

    @staticmethod
    def message(items, now=None):
        now = now or time.time()
        parts = []
        for i in items:
            label = i["label"]
            if i["reminder"]:
                s = f"Reminder: {label or 'you asked me to remind you!'}"
            else:
                s = f"Time's up{' for ' + label if label else ''}!"
            if now - i["due"] > 120:
                s += f" (this was for {when(i['due'])}, sorry I'm late!)"
            parts.append(s)
        return "\n".join(parts)

    def listing(self):
        if not self.items:
            return "You have no timers or reminders right now!"
        return "Coming up:\n" + "\n".join(
            f"{when(i['due'])} - {i['label'] or ('reminder' if i['reminder'] else 'timer')}" for i in self.items[:12])


def when(ts):
    d = datetime.datetime.fromtimestamp(ts)
    today = datetime.date.today()
    if d.date() == today:
        return f"{d:%H:%M}"
    if d.date() == today + datetime.timedelta(days=1):
        return f"tomorrow {d:%H:%M}"
    return f"{d:%b %d %H:%M}"
