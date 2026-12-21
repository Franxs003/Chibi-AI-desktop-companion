"""An optional bigger model for when no game is running, through Magnitude (it spreads a model over the graphics card and
memory). Loaded when she's free, stopped the moment a game starts, and never needed: without it her usual model answers."""
import os
import re
import shutil
import subprocess
import threading
import time

import llm
from storage import log

URL = "http://127.0.0.1:10100/inference/v1"
SETTLE = 60           # seconds without a game before it comes back (alt-tab and loading screens aren't "done playing")


def cli():
    return shutil.which("magnitude") or next((p for p in (
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Magnitude CLI\magnitude.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Magnitude\resources\magnitude.exe")) if os.path.exists(p)), None)


def run(*args, timeout=20):
    exe = cli()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, *args], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired) as e:
        log.info("Magnitude didn't answer: %s", str(e)[:120])
        return None


def status_of(listing, model):
    """"Ready", "Unloaded", "Loading"... from `magnitude models list` (the id can wrap onto its own line)."""
    at = (listing or "").find(model)
    if at < 0:
        return ""
    start = listing.rfind("\n", 0, at) + 1
    row = listing[start:at]
    if not row.strip():
        row = listing[listing.rfind("\n", 0, max(0, start - 1)) + 1:start]
    m = re.search(r"\b([A-Z][a-z]+)(?: \d+%)?\s*$", row)      # the last column before the id
    return m.group(1) if m else ""


class Big:
    def __init__(self, model, url="", free_ram=None):
        self.model, self.url = model, url or URL
        self.local = llm.Local(self.url, model)
        self.free_ram = free_ram               # () -> GB of memory free
        self.gaming, self.game_over = False, 0.0
        self.state, self.busy = "", threading.Lock()
        self.failed_until = 0.0

    def ready(self):
        return bool(self.state == "Ready" and not self.gaming and time.time() > self.failed_until)

    def failed(self):
        """It didn't answer: her usual model takes over for a while."""
        self.failed_until = time.time() + 120

    def game(self, on):
        """A game started (stop it right away: the game needs the graphics card) or ended."""
        if on and not self.gaming:
            self.gaming, self.state = True, ""
            threading.Thread(target=self._stop, daemon=True, name="big-stop").start()
        elif not on and self.gaming:
            self.gaming, self.game_over = False, time.time()

    def _stop(self):
        with self.busy:
            if status_of(run("models", "list"), self.model) not in ("", "Unloaded"):
                run("models", "stop", self.model, timeout=40)
                log.info("Big model stopped for the game")

    def check(self):
        """Called now and then from a background thread: load it when nothing is in the way."""
        if self.gaming or not self.busy.acquire(blocking=False):
            return
        try:
            state = status_of(run("models", "list"), self.model)
            if state == "Unloaded" and time.time() - self.game_over > SETTLE and time.time() > self.failed_until:
                free = self.free_ram() if self.free_ram else None
                if free is not None and free < 15:
                    self.failed_until = time.time() + 300
                    log.info("Not loading the big model: only %.0f GB of memory free", free)
                    return
                log.info("Loading the big model (no game running)")
                if run("models", "load", self.model) is None:            # it loads by itself from here (about a minute)
                    self.failed_until = time.time() + 600
                state = status_of(run("models", "list"), self.model)
            if self.gaming:                    # a game started while it was loading
                run("models", "stop", self.model, timeout=40)
                state = ""
            if state != self.state:
                log.info("Big model: %s", state or "not there (is Magnitude open?)")
            self.state = state
        finally:
            self.busy.release()
