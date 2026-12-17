"""Game watchlist: Claude checks once in a while for patches, new seasons and sales."""
import json
import re
import time

import storage

FILE = "watchlist.json"


class Watchlist:
    def __init__(self):
        d = storage.load(FILE, {})
        self.games = d.get("games", [])
        self.seen = d.get("seen", [])          # headlines already told
        self.last_check = d.get("last_check", 0)
        self.last_try = 0

    def save(self):
        storage.save(FILE, {"games": self.games, "seen": self.seen[-80:], "last_check": self.last_check})

    def add(self, game):
        game = game.strip()
        if not game or any(g.lower() == game.lower() for g in self.games):
            return False
        self.games.append(game)
        self.save()
        return True

    def remove(self, game):
        g = game.lower().strip()
        before = len(self.games)
        self.games = [x for x in self.games if not g or g not in x.lower()]
        self.save()
        return before - len(self.games)

    def is_due(self, hours):
        now = time.time()
        return bool(self.games) and now - self.last_check > hours * 3600 and now - self.last_try > 3600

    def question(self):
        days = min(14, max(2, round((time.time() - self.last_check) / 86400))) if self.last_check else 7
        told = "\n".join(f"- {h}" for h in self.seen[-30:]) or "(nothing yet)"
        return (f"Search the web for important news from the last {days} days about these games: "
                f"{', '.join(self.games)}. Only count patches or updates, new seasons/leagues/expansions, "
                "and sales or free weekends. Skip rumours and anything already reported:\n" + told +
                "\n\nReply with ONLY a JSON array (no other text), at most one item per game, newest first: "
                '[{"game": "...", "news": "<one short sentence>", "url": "https://..."}]. '
                "If there is nothing new, reply []")

    def parse(self, reply):
        """Turn the reply into news items, or None if it wasn't a valid answer."""
        m = re.search(r"\[.*\]", reply or "", re.S)
        try:
            items = json.loads(m.group(0)) if m else None
        except ValueError:
            return None
        if not isinstance(items, list):
            return None
        out = []
        for i in items:
            if isinstance(i, dict) and i.get("news") and i.get("game"):
                line = f"{i['game']}: {i['news']}"
                if line not in self.seen:
                    url = str(i.get("url", ""))
                    out.append((line, url if url.startswith(("https://", "http://")) else ""))
        self.seen += [line for line, _ in out]
        self.last_check = time.time()
        self.save()
        return out
