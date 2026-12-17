"""Counts how much Claude she uses (requests and tokens per day, usage.json) and a window to see it."""
import datetime
import tkinter as tk

import storage

BG, INK, MUTED, ACCENT, BAR = "#fffaf5", "#3a2a22", "#8a7a70", "#c15f3c", "#f0d9cc"


class Usage:
    def __init__(self, limit=0):
        self.path = storage.path("usage.json")
        self.data = storage.load("usage.json", {})
        self.limit = limit          # Claude requests per day; 0 = no limit

    @staticmethod
    def _today():
        return datetime.date.today().isoformat()

    def add(self, kind, data=None):
        """kind: 'claude' or 'local'. data: Claude Code's JSON reply (has usage + cost)."""
        d = self.data.setdefault(self._today(), {"claude": 0, "local": 0, "tokens_in": 0, "tokens_out": 0, "cost": 0.0})
        d[kind] = d.get(kind, 0) + 1
        if data:
            u = data.get("usage") or {}
            d["tokens_in"] += (u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                               + u.get("cache_read_input_tokens", 0))
            d["tokens_out"] += u.get("output_tokens", 0)
            d["cost"] = round(d.get("cost", 0.0) + float(data.get("total_cost_usd") or 0), 4)
        for k in sorted(self.data)[:-30]:          # keep a month
            del self.data[k]
        storage.write_json(self.path, self.data)

    def today(self):
        return self.data.get(self._today(), {"claude": 0, "local": 0, "tokens_in": 0, "tokens_out": 0, "cost": 0.0})

    def over(self):
        return bool(self.limit) and self.today().get("claude", 0) >= self.limit

    def week(self):
        days = [(datetime.date.today() - datetime.timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        return [(d, self.data.get(d, {})) for d in days]


def open_usage(app):
    u = app.usage
    win = tk.Toplevel(app.root)
    win.title("AI usage")
    win.config(bg=BG)
    win.attributes("-topmost", True)
    t = u.today()
    tk.Label(win, text="Today", bg=BG, fg=ACCENT, font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
    lim = f" of {u.limit} (then {'local model' if app.brain.local else 'quiet'})" if u.limit else ""
    tk.Label(win, bg=BG, fg=INK, justify="left", font=("Segoe UI", 10), text=(
        f"Claude: {t.get('claude', 0)} requests{lim}\n"
        f"Tokens: {t.get('tokens_in', 0):,} read, {t.get('tokens_out', 0):,} written\n"
        f"Local model: {t.get('local', 0)} requests (free)\n"
        f"API-price equivalent: ${t.get('cost', 0):.2f}  (with a subscription you don't pay this; "
        "it shows how much of your limit she uses)")).pack(anchor="w", padx=16)
    tk.Label(win, text="Last 7 days (Claude requests)", bg=BG, fg=ACCENT,
             font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=16, pady=(12, 2))
    c = tk.Canvas(win, width=380, height=150, bg=BG, highlightthickness=0)
    c.pack(padx=16, pady=(0, 14))
    week = u.week()
    top = max([d.get("claude", 0) for _, d in week] + [1])
    for i, (day, d) in enumerate(week):
        x = 10 + i * 53
        h = int(95 * d.get("claude", 0) / top)
        c.create_rectangle(x, 120 - h, x + 36, 120, fill=ACCENT if i == 6 else BAR, outline="")
        c.create_text(x + 18, 114 - h, text=str(d.get("claude", 0)), fill=INK, anchor="s", font=("Segoe UI", 8))
        c.create_text(x + 18, 135, text=datetime.date.fromisoformat(day).strftime("%a"), fill=MUTED,
                      font=("Segoe UI", 8))
    return win
