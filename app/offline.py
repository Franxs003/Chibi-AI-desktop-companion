"""One window that sets up everything she needs to work without Claude: a brain, eyes and game wikis.

The brain and the eyes are the same free model (one download through Ollama). While a game runs she uses a copy of
it that only runs on the processor, so the game keeps the whole graphics card. Nothing here runs without a click.
"""
import json
import os
import shutil
import threading
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import ttk

import hwscan
import modelpicker
from storage import log

BG, INK, MUTED, ACCENT, OK = "#fffaf5", "#3a2a22", "#8a7a70", "#c15f3c", "#3c7a32"
BOTH = ("qwen3-vl:4b-instruct", 3.3)          # talks and sees pictures
COPY = "companion:4b-cpu"                     # the same model, on the processor only
SMALL = ("qwen3:1.7b", 1.4)                   # for small PCs: talks, can't see
OLLAMA_URL = "http://localhost:11434/v1"


def plan(pc):
    """What suits this PC: {"model", "gb", "eyes": bool, "copy": bool, "why"}; model "" when it's too small."""
    if pc["ram"] >= 12 and pc["threads"] >= 6:
        fast = hwscan.fit(4.5, pc) == "gpu"
        return {"model": BOTH[0], "gb": BOTH[1], "eyes": True, "copy": True,
                "why": "Runs on your graphics card, and on the processor while you play." if fast else
                       "Runs on your processor, so answers take a few seconds longer."}
    if pc["ram"] >= 6:
        return {"model": SMALL[0], "gb": SMALL[1], "eyes": False, "copy": False,
                "why": "A small model that fits this PC. It can't look at your screen."}
    return {"model": "", "gb": 0, "eyes": False, "copy": False, "why": "This PC doesn't have enough memory for a local model."}


def settings_for(p, use_claude):
    """The config changes that make her use what was installed."""
    return {"ai_backend": "hybrid" if use_claude else "local", "local_url": OLLAMA_URL, "local_model": p["model"],
            "game_model": COPY if p["copy"] else p["model"], "eyes_model": COPY if p["eyes"] else "",
            "claude_pictures_only": False, "local_web": True}


def is_set_up(cfg, have):
    """Does she already have a working local brain?"""
    m = cfg.get("local_model", "")
    return cfg.get("ai_backend", "claude") != "claude" and bool(m) and (m in have or m + ":latest" in have)


def make_copy(source, name=COPY, threads=None):
    """A copy of a model that never touches the graphics card (it shares the download, so it takes no extra space).
    Returns '' or an error."""
    threads = threads or max(2, min(6, (os.cpu_count() or 8) // 4))
    body = json.dumps({"model": name, "from": source, "stream": False,
                       "parameters": {"num_gpu": 0, "num_thread": threads, "num_ctx": 6144, "temperature": 0.1}}).encode()
    try:
        req = urllib.request.Request(modelpicker.OLLAMA + "/api/create", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read().decode().strip().splitlines()[-1])
        return d.get("error", "")
    except Exception as e:
        return str(e)


def free_gb():
    try:
        return shutil.disk_usage(os.environ.get("OLLAMA_MODELS") or os.path.expanduser("~")).free / 2**30
    except OSError:
        return 999.0


def install(p, progress):
    """Download and prepare the model. progress(fraction or None, text). Returns '' or an error."""
    if not modelpicker.ensure_running():
        return "Ollama isn't answering. Open it from the Start menu and try again."
    if p["model"] not in modelpicker.installed():
        if free_gb() < p["gb"] + 2:
            return f"Not enough free disk space: {p['gb'] + 2:.0f} GB needed."
        err = modelpicker.pull(p["model"], progress)
        if err:
            return err
    if p["model"] not in modelpicker.installed():
        return "The download didn't finish. Try again: it carries on where it stopped."
    if p["copy"]:
        progress(None, "Almost done...")
        return make_copy(p["model"])
    return ""


class Job:
    """The running download. It lives outside the window, so closing the window doesn't stop it."""
    def __init__(self):
        self.busy, self.fraction, self.text, self.error, self.done = False, None, "", "", False

    def start(self, p, finished):
        if self.busy:
            return
        self.busy, self.error, self.done, self.fraction, self.text = True, "", False, None, "Starting..."

        def prog(f, text):
            self.fraction, self.text = f, text

        def work():
            try:
                self.error = install(p, prog)
            except Exception as e:
                log.exception("Offline setup failed")
                self.error = str(e) or "Something went wrong."
            self.busy, self.done = False, not self.error
            log.info("Offline setup: %s", self.error or "done")
            if self.done:
                finished()
        threading.Thread(target=work, daemon=True, name="offline-setup").start()


JOB = Job()


def open_setup(app):
    old = getattr(app, "offline_win", None)
    if old is not None and old.winfo_exists():
        old.deiconify()
        old.lift()
        return old
    win = app.offline_win = tk.Toplevel(app.root)
    win.title("Set up her offline brain")
    win.config(bg=BG)
    win.resizable(False, False)
    win.attributes("-topmost", True)
    tk.Label(win, text="Set up her offline brain", bg=BG, fg=ACCENT, font=("Segoe UI", 14, "bold")).pack(
        anchor="w", padx=18, pady=(14, 0))
    tk.Label(win, text="Free and private: she answers on your own PC, without Claude.", bg=BG, fg=MUTED).pack(anchor="w", padx=18)

    def box(title):
        f = tk.LabelFrame(win, text=title, bg=BG, fg=INK, padx=12, pady=8)
        f.pack(fill="x", padx=18, pady=(10, 0))
        return f

    # ---------- 1. brain and eyes ----------
    b1 = box(" 1. Brain and eyes ")
    info = tk.Label(b1, text="Looking at your PC...", bg=BG, fg=INK, justify="left", wraplength=520)
    info.pack(anchor="w")
    use_claude = tk.BooleanVar(value=False)
    tick = tk.Checkbutton(b1, text="Also use Claude when she needs it (needs a Claude subscription)", variable=use_claude, bg=BG)
    line = tk.Frame(b1, bg=BG)
    line.pack(anchor="w", pady=(6, 0), side="bottom")
    btn = tk.Button(line, relief="flat", bg=ACCENT, fg="white")
    bar = ttk.Progressbar(line, length=220, maximum=1.0)
    stat = tk.Label(line, text="", bg=BG, fg=MUTED, justify="left", wraplength=430)
    state = {"plan": None, "pc": None, "seen": None, "claude": False, "have": {}, "ollama": False, "n": 0}

    def look():
        """Everything slow happens here, off the window's thread."""
        try:
            if state["pc"] is None:
                pc = hwscan.scan()
                from firstrun import claude_status
                state["claude"] = claude_status() == "ok"
                state["plan"], state["pc"] = plan(pc), pc
            up = modelpicker.running()
            state["ollama"] = up or bool(modelpicker.ollama_exe())
            state["have"] = modelpicker.installed() if up else {}
        except Exception:
            log.exception("PC scan failed")
        state["looking"] = False

    def go(p):
        want_claude = bool(use_claude.get())

        def finished():
            def apply():
                app.save_cfg(settings_for(p, want_claude))
                app.apply_ai()
                app.say("My offline brain is ready! Ask me anything~ 🧠", 6)
            app.root.after(0, apply)
        JOB.start(p, finished)

    def redraw():
        """Every half second; only touches the window when something changed."""
        if not win.winfo_exists():
            return
        p = state["plan"]
        if p and state["pc"]:
            ready = is_set_up(app.cfg, state["have"])
            eyes = app.cfg.get("eyes_model", "")
            now = (state["ollama"], ready, eyes, JOB.busy, JOB.error)
            if now != state["seen"]:
                if state["seen"] is None:
                    use_claude.set(state["claude"])
                state["seen"] = now
                for w in (btn, bar, stat, tick):
                    w.pack_forget()
                pc = "Your PC: " + hwscan.describe(state["pc"])
                if JOB.busy:
                    info.config(text=pc + "\nYou can close this window: she keeps going and tells you when it's done.", fg=INK)
                    bar.pack(side="left")
                    stat.pack(side="left", padx=8)
                elif ready:
                    info.config(text="✔ She has her own brain (" + app.cfg.get("local_model", "") + ")"
                                     + (" and eyes (" + eyes + ")." if eyes else ", but no eyes: she can't look at your screen without Claude."),
                                fg=OK)
                    if p["eyes"] and not eyes:
                        btn.config(text=f"Give her eyes ({p['gb']:g} GB)", command=lambda: go(p))
                        btn.pack(side="left")
                elif not p["model"]:
                    info.config(text=pc + "\n" + p["why"] + " She can still use Claude, and the wikis below.", fg=INK)
                elif not state["ollama"]:
                    info.config(text=pc + "\nFirst install Ollama, the free app that runs AI models on your PC. "
                                          "Come back here afterwards: this window notices by itself.", fg=INK)
                    btn.config(text="Get Ollama (ollama.com)", command=lambda: webbrowser.open("https://ollama.com/download"))
                    btn.pack(side="left")
                else:
                    info.config(text=pc + "\n" + p["why"], fg=INK)
                    tick.pack(anchor="w", pady=(4, 0))
                    btn.config(text=f"Download and set up ({p['gb']:g} GB)", command=lambda: go(p))
                    btn.pack(side="left")
                if JOB.error and not JOB.busy:
                    stat.config(text=JOB.error[:160], fg=ACCENT)
                    stat.pack(side="left", padx=8)
            if JOB.busy:
                bar.config(value=JOB.fraction or 0)
                stat.config(text=f"{JOB.fraction * 100:.0f}%" if JOB.fraction else JOB.text[:40], fg=MUTED)
        if state["n"] % 8 == 0 and not state.get("looking"):
            state["looking"] = True
            threading.Thread(target=look, daemon=True, name="offline-look").start()
        state["n"] += 1
        win.after(500, redraw)

    # ---------- 2. wikis ----------
    b2 = box(" 2. Game wikis ")
    tk.Label(b2, text="She reads a downloaded copy of a game's wiki, so she can answer questions about that game.",
             bg=BG, fg=INK, justify="left", wraplength=520).pack(anchor="w")
    row = tk.Frame(b2, bg=BG)
    row.pack(anchor="w", pady=(6, 0), fill="x")
    wstat = tk.Label(row, text="", bg=BG, fg=MUTED, justify="left", wraplength=320)
    tk.Label(b2, text="For any other game, tell her: \"get the wiki for ...\"", bg=BG, fg=MUTED).pack(anchor="w", pady=(6, 0), side="bottom")
    listing = tk.Frame(b2, bg=BG)
    picks = []

    def show(found):
        if not win.winfo_exists():
            return
        find.config(state="normal")
        for w in listing.winfo_children():
            w.destroy()
        picks.clear()
        if not found:
            wstat.config(text="No new wikis found for the games on this PC.")
            return
        wstat.config(text="Choose which ones to get:")
        listing.pack(anchor="w", fill="x", pady=(6, 0))
        area = tk.Canvas(listing, bg=BG, highlightthickness=0, height=min(200, 26 * len(found)), width=500)
        inner = tk.Frame(area, bg=BG)
        area.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: area.config(scrollregion=area.bbox("all")))
        area.grid(row=0, column=0, sticky="w")
        if len(found) > 7:
            sb = tk.Scrollbar(listing, command=area.yview)
            sb.grid(row=0, column=1, sticky="ns")
            area.config(yscrollcommand=sb.set)
        for name, api, n in found:
            v = tk.BooleanVar(value=False)
            tk.Checkbutton(inner, text=f"{name}  ·  {n:,} pages, about {max(1, round(n / 2500))} min", variable=v, bg=BG).pack(anchor="w")
            picks.append((v, name, api))
        tk.Button(listing, text="Get these wikis", relief="flat", bg=ACCENT, fg="white", command=get).grid(
            row=1, column=0, sticky="w", pady=(6, 0))

    def search():
        find.config(state="disabled")
        listing.pack_forget()
        wstat.config(text="Looking for wikis...")

        def work():
            found = []
            try:
                import steamctl
                import wikifetch
                lib = getattr(app.brain, "library", None)
                queued = app.cfg.get("wiki_downloads", [])
                for title in sorted(set(steamctl.installed().values())):
                    if lib is not None and lib.covers(title):
                        continue
                    app.root.after(0, lambda t=title: wstat.winfo_exists() and wstat.config(text=f"Looking for wikis... {t[:40]}"))
                    w = wikifetch.find_wiki(title)
                    if w and w[1] not in queued and w[1] not in [f[1] for f in found]:
                        found.append(w)
            except Exception:
                log.exception("Looking for wikis failed")
            app.root.after(0, lambda: show(found))
        threading.Thread(target=work, daemon=True, name="wiki-search").start()

    def get():
        want = [(name, api) for v, name, api in picks if v.get()]
        if not want:
            wstat.config(text="Tick at least one wiki first.")
            return
        app.get_wikis(want)
        listing.pack_forget()
        wstat.config(text="Downloading in the background. She'll tell you when each one is ready.")

    find = tk.Button(row, text="Find wikis for my Steam games", relief="flat", bg=ACCENT, fg="white", command=search)
    find.pack(side="left")
    wstat.pack(side="left", padx=8)

    foot = tk.Frame(win, bg=BG)
    foot.pack(fill="x", padx=18, pady=12)

    def use(model):
        backend = app.cfg.get("ai_backend", "claude")
        app.save_cfg({"local_url": OLLAMA_URL, "local_model": model, "ai_backend": backend if backend != "claude" else "local"})
        app.apply_ai()
        state["seen"] = None
    tk.Button(foot, text="Other models...", relief="flat", command=lambda: modelpicker.open_picker(win, use)).pack(side="left")
    tk.Button(foot, text="Close", relief="flat", command=win.destroy).pack(side="right")
    redraw()
    return win
