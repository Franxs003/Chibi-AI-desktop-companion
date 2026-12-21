"""Chibi Companion - a little character on your desktop that researches things for you.

Left-click her or press the hotkey to ask something. Drag her around.
Double-click to pat. Right-click for the menu (Game mode, Quit).
"""
import sys
if sys.platform != "win32":          # Linux: answer the Windows calls below with X11 / Linux tools
    import linuxport
    linuxport.install()
import ctypes
import ctypes.wintypes as wt
import datetime
import json
import math
import os
import queue
import random
import re
import subprocess
import sys
import threading
import webbrowser
import time
import tkinter as tk

import storage
import world as world_mod
from codeview import file_name, show as show_code, split_code
from draw import draw_nova
from storage import log

HERE = storage.HERE
from branding import APP_ID, APP_NAME
KEY = "#ff00fe"          # transparent key colour (click-through)
W, H = 340, 330
GROUND_PAD = 2

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


def load_config():
    storage.first_run()
    with open(storage.CONFIG, encoding="utf-8-sig") as f:
        return json.load(f)


def work_area():
    r = wt.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


def idle_seconds():
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    lii = LII()
    lii.cbSize = ctypes.sizeof(LII)
    user32.GetLastInputInfo(ctypes.byref(lii))
    return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0


def fullscreen_app_running(own_hwnds):
    hwnd = user32.GetForegroundWindow()
    if not hwnd or hwnd in own_hwnds:
        return False
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    if buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "XamlExplorerHostIslandWindow", "MultitaskingViewFrame",
                     "ForegroundStaging", "TaskSwitcherWnd"):       # the desktop, and Alt+Tab's own fullscreen window
        return False
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    mon = world_mod.monitor_of(hwnd)
    if user32.IsZoomed(hwnd):          # maximized normal window, not a game
        return False
    style = user32.GetWindowLongW(hwnd, -16)
    if style & 0x00C00000:             # has a title bar -> not borderless fullscreen
        return False
    return bool(mon) and r.left <= mon[0] and r.top <= mon[1] and r.right >= mon[2] and r.bottom >= mon[3]


def still_a_game(hwnd):
    """After alt-tabbing: is that game window still there, fullscreen-sized or minimized?"""
    if not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):                 # exclusive-fullscreen games minimize when you alt-tab
        return True
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    mon = world_mod.monitor_of(hwnd)
    return bool(mon) and r.left <= mon[0] and r.top <= mon[1] and r.right >= mon[2] and r.bottom >= mon[3]


def keep_on_top(hwnd):
    # HWND_TOPMOST, SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE
    user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


def covered_by(hwnd, other):
    """Is `other` above `hwnd` in the window stack? (Walks up from hwnd; cheap, no redraw.)"""
    w = hwnd
    for _ in range(300):
        w = user32.GetWindow(ctypes.c_void_p(w), 3)      # GW_HWNDPREV: the window just above
        if not w:
            return False
        if w == other:
            return True
    return True                                         # very deep stack: assume we need to rise


class Sprites:
    """PNG character: characters/<name>/<state>.png (missing states fall back to idle.png).
    Images face forward/right; walking left uses a mirrored copy."""
    def __init__(self, folder, max_h=260):
        self.imgs = {}
        if not (folder and os.path.isdir(folder)):
            return
        import re
        from PIL import Image, ImageOps
        frames = {}
        for f in sorted(os.listdir(folder)):
            if not f.lower().endswith(".png"):
                continue
            im = Image.open(os.path.join(folder, f)).convert("RGBA")
            bbox = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
            if bbox:
                im = im.crop(bbox)
            if im.height > max_h:
                im = im.resize((round(im.width * max_h / im.height), max_h), Image.LANCZOS)
            # idle.png, or animation frames idle_1.png, idle_2.png ...
            m = re.match(r"^(.+?)[_-](\d+)$", f[:-4].lower())
            state, idx = (m.group(1), int(m.group(2))) if m else (f[:-4].lower(), 0)
            frames.setdefault(state, []).append((idx, im))
        self.imgs = {k: [im for _, im in sorted(v, key=lambda x: x[0])] for k, v in frames.items()}
        if self.imgs and "idle" not in self.imgs:
            self.imgs["idle"] = next(iter(self.imgs.values()))
        self.flipped = {k: [ImageOps.mirror(im) for im in v] for k, v in self.imgs.items()}

    def get(self, state, facing=1, t=0.0, fps=4):
        src = self.flipped if facing < 0 and state == "walk" else self.imgs
        frames = src.get(state) or (src.get("thinking") if state == "coding" else None) or src.get("idle")
        return frames[int(t * fps) % len(frames)]

    @property
    def height(self):
        return max(im.height for v in self.imgs.values() for im in v)


class Nova:
    def __init__(self):
        global W, H
        self.cfg = load_config()
        import character as charpack
        self.char = charpack.Character(charpack.find(self.cfg.get("character", "")))
        self.name = self.cfg.get("name") or self.char.name
        self.events = queue.Queue()
        self.root = tk.Tk()
        self.root.report_callback_exception = lambda t, v, tb: log.error("Error in a click/window", exc_info=(t, v, tb))
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        from firstrun import set_icon
        set_icon(self.root)
        self.sprites = Sprites(self.char.folder,
                               self.cfg.get("sprite_height", 260))
        self.layered = bool(self.sprites.imgs)
        if self.layered:
            W, H = 440, self.sprites.height + 230
        else:
            self.root.config(bg=KEY)
            self.root.wm_attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(self.root, width=W, height=H, bg=KEY, highlightthickness=0)
        self.c.pack()
        self.bubble_bottom = 0
        if self.layered:
            import layered
            from PIL import ImageFont
            self._layered = layered
            self.root.geometry(f"{W}x{H}+0+0")
            self.hwnd = layered.make_layered(self.root)
            def font(names, size):
                for n in names:
                    try:
                        return ImageFont.truetype(n, size)
                    except OSError:
                        pass
                return ImageFont.load_default(size)
            text = ("segoeui.ttf", "DejaVuSans.ttf", "NotoSans-Regular.ttf", "LiberationSans-Regular.ttf")
            self.font = font(text, 15)
            self.font_big = font(("seguisym.ttf", "DejaVuSans.ttf") + text, 22)
            self.font_emoji = font(("seguiemj.ttf", "DejaVuSans.ttf") + text, 15)
            self.font_small = font(text, 11)

        self.perch = None
        l, t, r, b = work_area()
        self.area = (l, t, r, b)
        self.mons = world_mod.monitors() or [((l, t, r, b), (l, t, r, b))]
        self.span = (l, r)
        self.x = float(r - W - 40)
        self.y = float(self.ground())
        self.vy = 0.0
        self.facing = -1
        self.state = "idle"
        self.mode_until = 0
        self.busy = False          # listening/thinking/talking
        self.bubble = None
        self.bubble_until = 0
        self.blink_until = 0
        self.next_blink = time.time() + 3
        self.next_chatter = time.time() + random.randint(180, 360)
        self.game_mode = self.cfg.get("game_mode", False)
        self.auto_hidden = False
        self.drag = None
        self.entry_win = None
        self.t0 = time.time()

        # world & mood
        import world
        from mood import Mood
        self.world = world
        self.mood = Mood()
        self.mood.char = self.char
        self.cpu = world.CPU()
        self.perch = None          # hwnd of the window she's standing on
        self.perch_dx = 0
        self.jump = None           # (x0, y0, hwnd, start_time)
        self.chase_until = 0
        self.clicks = []
        self.shake = []            # (time, direction) while dragging
        self.last_dx_sign = 0
        self.fg_exe = ""
        self.reacted = {}          # exe -> last reaction time
        self.game_start = None
        self.game_last_seen = 0
        self.game_hours_said = 0
        self.cpu_hot = 0
        self.cpu_warned = 0
        self.batt_warned = set()
        self.next_world = 0
        self.next_slow = 0
        self.in_game = False
        self.menu_open = False
        self.next_pose = None
        self.looked = False

        # questions in progress, voice control, small windows
        from voice import VoiceControl
        self.job = 0               # number of the current question; older answers are ignored
        self.cancellable = False
        self.ctl = VoiceControl()
        self.asked_by_voice = False
        self.entry_box = None
        self.approvals = []
        self.history_win = self.rps_win = None
        self.focus = None          # {"phase", "until", "round", "work", "rest"}
        self.pending_news = None
        self.checking_games = False
        self.rang = set()
        self.coding = None         # the coding job she's working on: {"folder", "task", "start"}
        self.last_change = None    # what it changed, for undo
        self.last_job = ""
        self.code_win = None
        self.fg_hwnd = None
        self.last_errors = {}

        from history import History
        from play import Tummy
        from reminders import Reminders
        from watchlist import Watchlist
        self.history = History()
        self.tummy = Tummy()
        self.reminders = Reminders()
        self.watchlist = Watchlist()
        import companion
        import study
        self.day = companion.DayLog()
        from night import Night
        self.night = Night()
        self.night.seed([i["t"] for i in self.history.items if i.get("t")])
        self.night_mode = bool(self.night.state.get("mode"))
        self._night_rec = 0
        self.streak = companion.Streak()
        self.clips = companion.ClipHistory()
        self.steam = companion.Steam()
        self.deck = study.Deck()
        self.sticky = companion.StickyNotes(self)
        self.convo = False         # conversation mode: chat window + always listening for a reply
        self.chat_win = None
        self.feeling = "normal"    # normal / sleepy / sad / excited (changes how she looks and moves)
        self.excited_until = 0
        self.bubbles = []          # soap bubbles she blows: (x, start_time, size, drift)
        self.plane = None
        self.next_toy = time.time() + 600
        self.away_news = []        # things that happened while you were away (for a sticky note)
        self.summary_day = ""
        self.cpu_last = 0.0
        self.last_day_tick = time.time()
        self.phone = None
        from watcher import Watcher
        self.watcher = Watcher(self.cfg)

        self.c.bind("<ButtonPress-1>", self.on_press)
        self.c.bind("<B1-Motion>", self.on_drag)
        self.c.bind("<ButtonRelease-1>", self.on_release)
        self.c.bind("<Double-Button-1>", self.on_pat)
        self.c.bind("<Button-3>", self.on_menu)

        # XP-style: a short main menu with categories that open sub-menus
        self.menu = tk.Menu(self.root, tearoff=0)
        sub = lambda: tk.Menu(self.menu, tearoff=0)
        act = lambda t, **kw: (lambda: self.do_actions("", [dict(type=t, **kw)]))
        self.menu.add_command(label=f"Ask {self.name}...", command=self.open_entry)
        self.menu.add_command(label="Stop thinking (Esc)", command=self.cancel_job)
        self.menu.add_separator()

        chat = sub()
        chat.add_command(label="Chat window (conversation)", command=act("convo", on=True))
        chat.add_command(label="Chat history...", command=self.open_history)
        chat.add_command(label="Daily briefing", command=lambda: self.briefing(force=True))
        chat.add_command(label="Today's summary", command=act("day_summary"))
        chat.add_command(label="What can you do?", command=act("help"))
        self.menu.add_cascade(label="💬 Chat", menu=chat)

        fun = sub()
        from play import SNACKS
        fm = tk.Menu(fun, tearoff=0)
        for n, (icon, _) in SNACKS.items():
            fm.add_command(label=f"{icon} {n.title()}", command=lambda n=n: self.do_actions("", [{"type": "feed", "snack": n}]))
        fun.add_cascade(label="Give a snack", menu=fm)
        fun.add_command(label="Rock paper scissors", command=act("rps"))
        fun.add_command(label="Throw a paper plane", command=act("paper_plane"))
        fun.add_command(label="Leave a sticky note...", command=lambda: self.prompt_action(
            "Sticky note", "What should the note say?", "sticky", "text"))
        fun.add_command(label="Sticker book", command=act("stickers"))
        fun.add_command(label="Our bond", command=act("bond"))
        self.menu.add_cascade(label="🎉 Fun", menu=fun)

        work = sub()
        work.add_command(label="Reminders", command=act("reminders"))
        work.add_command(label="Focus timer: start / stop", command=self.toggle_focus)
        sm = tk.Menu(work, tearoff=0)
        sm.add_command(label="Quiz me...", command=lambda: self.prompt_action("Quiz", "Quiz you about what?", "quiz", "topic"))
        sm.add_command(label="Make flashcards...", command=lambda: self.prompt_action("Flashcards", "Flashcards about what?",
                                                                                     "make_cards", "topic"))
        sm.add_command(label="Study my flashcards", command=act("flashcards"))
        work.add_cascade(label="Study", menu=sm)
        cm = tk.Menu(work, tearoff=0)
        for label, kind in (("Open code folder", "open_code_folder"), ("Choose code folder...", "pick_code_folder"),
                            ("Stop coding", "stop_coding"), ("Undo last code changes", "undo_code")):
            cm.add_command(label=label, command=act(kind))
        work.add_cascade(label="Coding", menu=cm)
        import actions
        self.actions = actions
        self.routines = actions.load_routines(self.cfg)
        if self.routines:
            rm = tk.Menu(work, tearoff=0)
            for n in self.routines:
                rm.add_command(label=n.title(), command=lambda n=n: self.do_actions("", [{"type": "routine", "name": n}]))
            work.add_cascade(label="Routines", menu=rm)
        self.menu.add_cascade(label="📋 Productivity", menu=work)

        pm = sub()
        for label, a in (("How's my PC?", {"type": "pc_health"}), ("Clipboard history", {"type": "clip_history"}),
                         ("Find a file...", None), ("Switch sound device", {"type": "audio_output", "device": ""}),
                         ("Steam downloads", {"type": "steam"}), ("Run my code project", {"type": "run_project"}),
                         ("Show desktop", {"type": "window", "op": "show_desktop"})):
            pm.add_command(label=label, command=(lambda a=a: self.do_actions("", [a])) if a else
                           lambda: self.prompt_action("Find a file", "What should I look for?", "find_file", "query"))
        pm.add_separator()
        self.watch_var = tk.BooleanVar(value=bool(self.cfg.get("watch_screen", False)))
        pm.add_checkbutton(label="Watch my screen && react", variable=self.watch_var,
                           command=lambda: self.do_actions("", [{"type": "watch", "on": self.watch_var.get()}]))
        pm.add_command(label="Don't react to this game", command=act("mute_game"))
        self.menu.add_cascade(label="🖥️ PC", menu=pm)

        modes = sub()
        self.game_var = tk.BooleanVar(value=self.game_mode)
        modes.add_checkbutton(label="Game mode (quiet, no wake word)", variable=self.game_var, command=self.toggle_game)
        modes.add_command(label="Night mode on / off", command=self.toggle_night)
        self.mute_var = tk.BooleanVar(value=not self.cfg.get("voice", {}).get("enabled", True))
        modes.add_checkbutton(label="Mute her voice", variable=self.mute_var, command=self.toggle_mute)
        self.menu.add_cascade(label="🌙 Modes", menu=modes)

        setup = sub()
        setup.add_command(label="Settings...", command=self.open_settings)
        setup.add_command(label="Set up her offline brain...", command=self.open_offline)
        setup.add_command(label="Connect your phone...", command=self.open_phone_link)
        setup.add_command(label="AI usage", command=lambda: __import__("usage").open_usage(self))
        setup.add_command(label="Check for updates", command=lambda: self.check_updates(True))
        setup.add_separator()
        setup.add_command(label="That answer was wrong", command=act("wrong_answer"))
        setup.add_command(label="Answers she got wrong...", command=self.open_mistakes)
        setup.add_command(label="Something went wrong? Save a report", command=self.save_report)
        setup.add_command(label="Open error log", command=self.open_log)
        self.menu.add_cascade(label="⚙️ Settings", menu=setup)

        self.menu.add_separator()
        self.menu.add_command(label="Hide", command=self.toggle_visible)
        self.menu.add_command(label="Restart", command=self.restart)
        self.menu.add_command(label="Quit", command=self.quit)

        from brain import Brain
        from memory import Memory
        from speech import Voice
        self.memory = Memory()
        self.voice = Voice(self.cfg)
        self.voice.enabled = not self.mute_var.get()
        self.hidden = False
        self.settings_win = None
        self.fg_title = ""
        self.brain = Brain(self.name, self.cfg.get("model", ""), self.cfg.get("effort", ""), self.cfg.get("location", ""))
        from diary import Diary
        self.diary = Diary()
        self.brain.memory_fn = self.remembered
        from mistakes import Mistakes
        self.mistakes = Mistakes()
        self.last_said = None          # (time, question, answer, by): what "that's wrong" is about
        self.wrong_until = 0.0         # just told her it's wrong: "it's X" is then the right answer
        self.brain.hint_fn = self.mistakes.hint
        threading.Thread(target=self.diary_loop, daemon=True, name="diary").start()
        threading.Thread(target=self.update_loop, daemon=True, name="updates").start()
        self.brain.personality = self.char.personality
        self.setup_ai(self.brain)
        self.root.after(60000, self.wiki_worker)            # carry on with a wiki that was still downloading
        self.coder = Brain(self.name, self.cfg.get("model", ""))      # separate, so you can chat while she codes
        self.coder.on_usage = self.usage.add
        self.coder.personality = self.char.personality
        self.apps = actions.load_apps(self.cfg)
        words = {self.name.lower()}
        for p in list(self.cfg.get("wake_phrases", [])) + list(self.cfg.get("wake_sounds_like", [])):
            w = re.sub(r"^(hey|okay|ok)\s+", "", p.lower()).strip()
            if w:
                words.add(w)
        actions.WAKE_NAMES[:] = sorted(words, key=len, reverse=True)
        self.brain.extra = actions.ACTION_HELP.format(apps=", ".join(sorted(self.apps)),
                                                      routines=", ".join(self.routines) or "none")
        self.approve_win = None
        self.start_hotkey()
        try:
            from voice import start_voice
            self.ctl = start_voice(self.cfg, self.events, lambda: self.game_mode or self.auto_hidden or self.busy
                                   or self.hidden or self.voice.speaking)
            msg = self.ctl.message
        except Exception as e:
            log.exception("Voice couldn't start")
            msg = f"Voice off ({e})"
        from music import Music
        self.music = Music(lambda song: self.events.put(("song", song)))
        if self.cfg.get("music_aware", True) and "--selftest" not in sys.argv:
            self.music.start()
        hk = self.cfg.get("hotkey", "<ctrl>+<alt>+<space>").replace("<", "").replace(">", "")
        greet = self.mood.greeting(self.name)
        if self.mood.away_at_start > 3600 and self.mood.away_at_start < 2 * 86400 and self.mood.level() != "love":
            greet = self.mood.sulk_line() + " ...but welcome back."
        self.say(f"{greet} (Click me or press {hk}. {msg}.)", 9)
        self.speak(greet)
        self.set_state(self.pose("wave", "happy"), 4)
        self.place()
        self.start_tray()
        self.update_area()
        self.root.after(1500, self.sticky.restore)
        self.start_phone()
        self.start_phone_link()
        if self.cfg.get("daily_briefing", True) and "--selftest" not in sys.argv:
            self.root.after(12000, self.briefing)
        self.tick()

    # ---------- voice, tray, settings ----------
    def speak(self, text):
        if self.game_mode or (self.in_game and not self.cfg.get("voice", {}).get("in_games", False)):
            return
        self.voice.say(text)

    def toggle_mute(self):
        self.voice.enabled = not self.mute_var.get()
        if not self.voice.enabled:
            self.voice.stop()
        self.say("Okay, I'll be quiet~ (bubbles only)" if not self.voice.enabled else "I can talk again! 💕", 3)

    def toggle_visible(self):
        self.hidden = not self.hidden
        if self.hidden:
            self.voice.stop()
            self.root.withdraw()
        else:
            self.root.deiconify()
            self.say("I'm back~ 💕", 3)
        try:
            self.menu.entryconfig("Hide" if self.hidden else "Show", label="Show" if self.hidden else "Hide")
        except tk.TclError:
            pass

    def steam_install(self, game, reply):
        """Finds the game on Steam and installs it, clicking through Steam's boxes (runs in a thread)."""
        import steamctl
        say = (lambda s: self.events.put(("say", (s, 8)))) if reply == self.later else reply
        try:
            found = steamctl.find_game(game)
            if not found:
                return say(f"I couldn't find \"{game}\" on Steam. Is that the full name?")
            app_id, name, _ = found
            if app_id in steamctl.installed():
                return say(f"{name} is already installed! Want me to open it? 🎮")
            back = user32.GetForegroundWindow()
            result = steamctl.install(app_id)
            if back:
                pc_focus = __import__("pc").focus
                pc_focus(back, 1.5)
            say({"started": f"{name} is installing! I accepted Steam's boxes for you. ✨",
                 "clicked": f"I clicked through Steam's boxes for {name}. Check Steam's Downloads to be sure~",
                 "no_dialog": f"Steam didn't offer to install {name}, so it's probably not in your library "
                              "(or Steam is closed).",
                 "stuck": f"Steam opened {name}, but I couldn't find its button. Can you click Install?",
                 "already": f"{name} is already installed!"}[result])
        except Exception:
            log.exception("Steam install failed")
            say("Something went wrong talking to Steam, sorry!")

    def setup_ai(self, brain):
        """Claude, a local model, or both (local first, Claude when the web is needed)."""
        if not hasattr(self, "usage"):
            from usage import Usage
            self.usage = Usage(int(self.cfg.get("claude_daily_limit", 0) or 0))
            self.limit_warned = ""
        backend = self.cfg.get("ai_backend", "claude")
        if backend != "claude" and "11434" in (self.cfg.get("local_url") or "11434"):
            import modelpicker      # start Ollama in the background if it isn't running yet
            threading.Thread(target=lambda: modelpicker.ensure_running() and modelpicker.fix_flashing(),
                             daemon=True).start()
        brain.use_local(backend, self.cfg.get("local_url", "") if backend != "claude" or self.usage.limit else "",
                        self.cfg.get("local_model", ""), self.cfg.get("local_key", ""))
        brain.local_web = bool(self.cfg.get("local_web", True))
        brain.eyes_model = (self.cfg.get("eyes_model") or "").strip() if backend != "claude" else ""
        brain.claude_pictures_only = bool(self.cfg.get("claude_pictures_only", False))
        brain.game_ai = self.cfg.get("game_ai", "auto")
        brain.game_model = (self.cfg.get("game_model") or "").strip()
        brain.vram_free = self.vram_free
        name = (self.cfg.get("big_model") or "").strip() if backend != "claude" else ""
        if name and getattr(getattr(self, "big", None), "model", "") != name:
            import bigbrain
            self.big = bigbrain.Big(name, self.cfg.get("big_url", ""), self.ram_free)
            self.big.gaming = getattr(self, "gaming", False)
            threading.Thread(target=self.big_loop, args=(self.big,), daemon=True, name="big-model").start()
        elif not name:
            self.big = None
        brain.big = self.big
        brain.on_route = self.game_route_note
        brain.on_slow = self.slow_note
        brain.slow_after = float(self.cfg.get("slow_note_after", 12))
        brain.local_timeout = float(self.cfg.get("local_timeout", 30))
        if self.cfg.get("library", True):                       # offline Wikipedia & co. (Kiwix .zim files)
            import library
            brain.library = library.Library(self.cfg.get("library_dir") or os.path.join(storage.DATA, "library"))
            import actions as _actions
            _actions.WIKI_DIR = self.cfg.get("library_dir") or os.path.join(storage.DATA, "library")
        import websearch
        websearch.YOUTUBE_LANGUAGE = self.cfg.get("youtube_language", "")
        brain.gaming = getattr(self, "gaming", False) and self.cfg.get("free_gpu_in_games", True)
        brain.on_usage = self.usage.add
        brain.over_limit = self.over_limit

    def ram_free(self):
        """GB of memory free right now (None if there's no telling)."""
        try:
            if os.name != "nt":
                with open("/proc/meminfo") as f:
                    return next(int(x.split()[1]) for x in f if x.startswith("MemAvailable")) / 2**20
            import ctypes
            buf = (ctypes.c_ulonglong * 8)()
            ctypes.cast(buf, ctypes.POINTER(ctypes.c_ulong))[0] = 64
            return buf[2] / 2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(buf) else None
        except Exception:
            return None

    def big_loop(self, big):
        while getattr(self, "big", None) is big:
            try:
                big.check()
            except Exception:
                log.exception("Big model check failed")
            time.sleep(20)

    def over_limit(self):
        if not self.usage.over():
            return False
        day = self.usage._today()
        if self.limit_warned != day:
            self.limit_warned = day
            msg = (f"That's my {self.usage.limit} Claude questions for today! I'll use the local model until tomorrow~"
                   if self.brain.local else
                   f"We've used today's {self.usage.limit} Claude questions. I'll stay quieter until tomorrow~")
            self.events.put(("say", (msg, 8)))
        return True

    def restart(self):
        subprocess.Popen(storage.launch_command("--restart"), cwd=HERE)
        self.quit()

    def open_history(self):
        from history import open_history
        open_history(self)

    def remembered(self):
        """Facts she knows about you + her diary of the last few days."""
        return self.memory.prompt() + (self.diary.prompt() if self.cfg.get("diary", True) else "")

    def diary_loop(self):
        """Once a day, write a few lines about yesterday's chats. Waits while you game (no GPU use then)."""
        time.sleep(90)
        while True:
            try:
                if self.cfg.get("diary", True) and not self.in_game and not self.busy:
                    for day in self.diary.pending(self.history.items):
                        ask = lambda p: self.brain.quick(p, prefer_claude=True)    # noqa: E731
                        if self.in_game or not self.diary.write(day, self.history.items, ask):
                            break
            except Exception:
                log.exception("Diary failed")
            time.sleep(1800)

    # ---------- night routine ----------
    def night_tick(self, now, idle):
        """Every ~2 s: learn when you sleep, nudge around your usual bedtime, and end night mode in the morning."""
        import night as nt
        n = self.night
        if now - self._night_rec >= 60:
            self._night_rec = now
            if idle < 300:
                n.record(now)
            if os.name == "nt" and not (n.light.get("on") and n.light.get("off")):
                nt.nl_learn(n)                            # learns from you flipping Night light yourself
        dt = datetime.datetime.now()
        if self.night_mode and self.cfg.get("night_auto_off", False) and 6 <= dt.hour < 20 and idle < 60:
            self.night_off(greet=True)                    # you're up and using the PC in the daytime
            return
        if not self.cfg.get("night_routine", True):
            return
        st = n.tonight(now)
        usual, late = n.usual(now, self.cfg.get("night_earliest", "21:00"), self.cfg.get("night_latest", "04:00"),
                              self.cfg.get("night_default", "23:30"))
        _, m = nt.night_of(dt)
        if idle > 120 or self.busy or self.bubble or (getattr(self, "gaming", False) and not self.cfg.get("night_in_games", False)):
            return                                        # not at the PC, busy, or in a game: don't interrupt
        if st.get("nudges", 0) == 0 and usual - 30 <= m < usual + 240:
            st["nudges"] = 1
            n.save(force=True)
            self.set_state("sleep" if "sleep" in self.sprites.imgs else "idle", 4)
            if self.cfg.get("night_auto", False):
                self.night_on()
                self.say(f"🌙 It's almost your usual bedtime (around {nt.clock(usual)})~ I switched on night mode. "
                         "Say \"good night\" when you head to bed!", 10)
            else:
                self.say(f"🌙 It's almost your usual bedtime (around {nt.clock(usual)})~ "
                         "Say \"night mode\" if you want me to dim things down.", 10)
        elif st.get("nudges", 0) == 1 and m >= max(usual + 90, late):
            st["nudges"] = 2
            n.save(force=True)
            self.say("*yawn*... it's really late now 😴 Maybe one more thing and then sleep?", 8)

    def night_on(self):
        """Night light on (if learned), volume down, no chatter, sleepy pose."""
        import night as nt
        if self.night_mode:
            return True
        self.night_mode = True
        st = self.night.tonight()
        st["mode"] = True
        lit = None
        if self.cfg.get("night_light", True) and os.name == "nt":
            if nt.nl_is_on(self.night):
                lit = "already"
            elif nt.nl_set(self.night, True):
                lit = "done"
                st["light_by_me"] = True
        if self.cfg.get("night_volume", 30):
            try:
                import volume
                v = volume.get()
                if v is not None and v > int(self.cfg.get("night_volume", 30)):
                    st["volume_was"] = v
                    volume.set(int(self.cfg.get("night_volume", 30)))
            except Exception:
                log.exception("Night volume failed")
        self.night.save(force=True)
        self.feeling = "sleepy"
        return lit

    def toggle_night(self):
        if self.night_mode:
            self.say(self.night_off(greet=True) or "Night mode is off ☀️", 5)
        else:
            self.night_on()
            self.say("🌙 Night mode on~ Say \"good morning\" or use this menu to turn it off.", 6)

    def night_off(self, greet=False):
        import night as nt
        if not self.night_mode:
            return None
        self.night_mode = False
        st = self.night.tonight()
        st["mode"] = False
        if st.pop("light_by_me", False):
            nt.nl_set(self.night, False)
        was = st.pop("volume_was", None)
        if was is not None:
            try:
                import volume
                volume.set(was)
            except Exception:
                log.exception("Restoring volume failed")
        self.night.save(force=True)
        if greet:
            self.say(random.choice(["Good morning! ☀️ I turned night mode off~", "Morning~! ☀️ Night mode is off."]), 6)
        return "Night mode off! ☀️"

    def good_night(self):
        import night as nt
        self.night.said_good_night()
        lit = self.night_on()
        self.set_state("sleep" if "sleep" in self.sprites.imgs else "idle", 8)
        extra = ""
        if self.cfg.get("night_light", True) and os.name == "nt" and lit is None:
            if not (self.night.light.get("on") and self.night.light.get("off")):
                try:
                    os.startfile("ms-settings:nightlight")
                except OSError:
                    pass
                extra = (" I opened Night light for you: flip it on and off once there and I'll learn to do it "
                         "myself next time~")
        return ("Good night~ 🌙 Sleep well! Night mode is on. Want a wake-up reminder? Say \"wake me at 8\"."
                + extra)

    def update_loop(self):
        time.sleep(120)
        while True:
            if self.cfg.get("check_updates", True):
                self.check_updates(False)
            time.sleep(6 * 3600)

    def check_updates(self, asked=False):
        """Say when a newer version is on GitHub (asked=True: check now and always answer)."""
        def work():
            import updates
            from branding import VERSION
            got = updates.check(force=asked)
            if got:
                self.update_url = got[1]
                self.later(f"✨ Version {got[0]} is out (you have {VERSION})! I opened the download page~"
                           if asked else f"✨ A new version of me is out: {got[0]} (you have {VERSION})! "
                           "Right-click me → Check for updates to get it~", 10)
                if asked:
                    webbrowser.open(got[1])
            elif asked:
                self.later(f"You're up to date! (version {VERSION}) ✅" if updates.latest() is not None
                           else "I couldn't reach GitHub to check right now~", 5)
        threading.Thread(target=work, daemon=True, name="update-check").start()

    def save_report(self, quiet=False):
        """One file with her last answers, settings (secrets hidden) and log lines - stays on this PC."""
        import report
        try:
            path = report.save(self)
        except Exception:
            log.exception("Report failed")
            return None if quiet else self.say("I couldn't write the report, sorry! 😣", 5)
        quiet or self.say("Saved what just happened to a report file 📝 Add a line about what went wrong, "
                 "then send it over!", 8)
        try:
            os.startfile(path) if os.name == "nt" else subprocess.Popen(["xdg-open", path])
        except Exception:
            log.exception("Couldn't open the report")
        return None

    def open_offline(self):
        import offline
        return offline.open_setup(self)

    def open_mistakes(self):
        import mistakes
        return mistakes.open_list(self)

    def apply_ai(self):
        """Use changed AI settings right away, without a restart."""
        for b in (self.brain, getattr(self, "phone_brain", None)):
            if b:
                self.setup_ai(b)

    def wrong_answer(self, right=""):
        """You said her last answer (or comment) was wrong: keep it, and don't build on it."""
        last = self.last_said
        if not last or time.time() - last[0] > 1800:
            return "Hmm, which answer do you mean? I haven't said anything lately~"
        _, q, a, by = last
        b, trace = self.brain, dict(getattr(self.brain, "trace", {}) or {})
        about = trace if trace.get("q") == q else {}
        self.mistakes.add(q, a, right, by, getattr(b, "game_title", "") if getattr(b, "gaming", False) else "",
                          about.get("notes", ""), about.get("screen", ""))
        self.last_said = None
        if b.history and b.history[-1].get("role") == "assistant" and q:
            b.history = b.history[:-2]                       # or she'd repeat it
        self.wrong_until = 0.0 if right else time.time() + 120
        if right:
            return f"Oh, it's {right}? Sorry! I'll remember that~ 📝"
        return "Oh no, sorry! I wrote it down 📝 What's the right answer? (or just carry on)"

    def open_log(self):
        if os.path.exists(storage.LOG):
            os.startfile(storage.LOG)
        else:
            self.say("No errors so far! ✨", 4)

    def update_area(self):
        """Which monitor is she on, and how far can she walk?"""
        cur = self.world.nearest(self.mons, self.x + W / 2, self.y + H - 30)
        self.area = cur[1]
        self.span = (self.world.walk_span(self.mons, cur) if self.cfg.get("roam_monitors", True)
                     else (cur[1][0], cur[1][2]))

    def beside(self, win):
        """Put a small window next to her, on the same monitor."""
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        l, t, r, b = self.area
        x = self.x + W / 2 + 90
        if x + w > r:
            x = self.x + W / 2 - 90 - w
        win.geometry(f"+{int(max(l, min(r - w, x)))}+{int(max(t, min(b - h, self.y + H - h - 10)))}")

    def quit(self):
        self.brain.cancel()
        self.coder.cancel()
        self.music.stop()
        self.voice.stop()
        if getattr(self, "tray", None):
            self.tray.stop()
        self.root.destroy()

    def start_tray(self):
        self.tray = None
        if "--selftest" in sys.argv:
            return
        try:
            import pystray
            from PIL import Image
            icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            spr = self.sprites.get("idle") if self.sprites.imgs else None
            if spr:
                head = spr.crop((0, 0, spr.width, min(spr.height, spr.width)))
                head.thumbnail((64, 64))
                icon.alpha_composite(head, ((64 - head.width) // 2, 0))
            else:
                from PIL import ImageDraw
                ImageDraw.Draw(icon).ellipse((4, 4, 60, 60), fill=(217, 119, 87, 255))
            ev = lambda name: (lambda icon_, item: self.events.put((name, None)))
            menu = pystray.Menu(
                pystray.MenuItem(f"Ask {self.name}", ev("wake"), default=True),
                pystray.MenuItem("Show / Hide", ev("toggle_visible")),
                pystray.MenuItem("Stop thinking", ev("cancel")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("💬 Chat", pystray.Menu(
                    pystray.MenuItem("Chat history", ev("history")))),
                pystray.MenuItem("🌙 Modes", pystray.Menu(
                    pystray.MenuItem("Game mode on / off", ev("game_toggle")),
                    pystray.MenuItem("Night mode on / off", ev("night_toggle")))),
                pystray.MenuItem("⚙️ Settings", pystray.Menu(
                    pystray.MenuItem("Settings", ev("settings")),
                    pystray.MenuItem("Something went wrong? Save a report", ev("report")))),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Restart", ev("restart")),
                pystray.MenuItem("Quit", ev("quit")))
            self.tray = pystray.Icon(APP_ID, icon, self.name, menu)
            self.tray.run_detached()
        except Exception as e:
            log.warning("Tray icon unavailable: %r", e)

    def open_settings(self):
        import settings
        settings.open_settings(self)

    def briefing(self, force=False):
        today = datetime.date.today().isoformat()
        if not force and (self.mood.last_briefing == today or self.busy):
            return
        self.mood.last_briefing = today
        self.mood.save()
        loc = self.cfg.get("location") or "the user's city (ask if unknown)"
        q = (f"Give me my daily briefing in at most 5 short sentences: today's weather in {loc}, "
             "one fun or useful thing about today's date, and if you know games I play (from what you remember), "
             "one quick piece of recent news about one of them. Start with a cheerful greeting.")
        self.asked_by_voice = False
        self.start_job(lambda: self.brain.ask(q, fresh=True), "Preparing your daily briefing... ☀️", "Daily briefing")

    # ---------- questions in progress ----------
    def start_job(self, fn, message, question=None, cancellable=True):
        """Run fn in the background; its text comes back as an 'answer' event."""
        self.job += 1
        jid = self.job
        self.busy, self.cancellable = True, cancellable
        self.set_state("thinking")
        self.say(message, 120)

        def work():
            try:
                ans = fn()
            except Exception as e:
                log.exception("Question failed")
                ans = f"Something went wrong: {str(e)[:120]}"
            self.events.put(("answer", (jid, question, ans)))
        threading.Thread(target=work, daemon=True, name="question").start()

    def thinking(self):
        return self.busy and self.cancellable and self.state == "thinking"

    def cancel_job(self):
        if not self.thinking():
            return
        self.job += 1              # whatever still comes back is ignored
        self.busy = self.cancellable = False
        threading.Thread(target=self.brain.cancel, daemon=True).start()
        self.set_state("idle")
        self.say(random.choice(["Okay, I stopped!", "Never mind then~", "Alright, forget I was looking!"]), 3)

    def context_text(self):
        bits = []
        if self.fg_title:
            bits.append(f"focused window is '{self.fg_title}' ({self.fg_exe})")
        bits.append(f"their code folder is {self.code_folder()}")
        if self.coding:
            bits.append(f"you are busy coding this in the background: {self.coding['task'][:200]}")
        elif self.last_job:
            bits.append(f"your last coding job: {self.last_job}")
        if self.music.playing and self.music.describe():
            bits.append(f"playing right now: {self.music.describe()}")
        if self.in_game:
            bits.append("they are playing a fullscreen game right now - if they ask for game help, "
                        "assume it's about that game")
        return "; ".join(bits)

    # ---------- helpers ----------
    def ground(self):
        if self.perch:
            rc = self.world.rect(self.perch)
            if rc:
                return rc[1] - H + 8
        return self.area[3] - H + GROUND_PAD

    def own_hwnds(self):
        own = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        return {self.root.winfo_id(), own}

    def try_perch_here(self):
        """After being dropped: land on a window if her feet are near its top edge."""
        feet_x, feet_y = self.x + W / 2, self.y + H - 6
        for hwnd in self.world.perch_candidates(self.own_hwnds(), self.area):
            rc = self.world.rect(hwnd)
            if rc and rc[0] + 30 < feet_x < rc[2] - 30 and rc[1] - 60 < feet_y < rc[1] + 40:
                self.perch, self.perch_dx = hwnd, self.x - rc[0]
                return True
        return False

    def interacted(self, amount=0.0):
        """Call on any user interaction; returns a sulk line if she was lonely."""
        line = self.mood.sulk_line() if self.mood.lonely() and self.mood.level() != "love" else None
        self.mood.bump(amount)
        return line

    def place(self):
        self.root.geometry(f"{W}x{H}+{int(self.x)}+{int(self.y)}")

    # fullscreen here means a video, not a game
    VIDEO_APPS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "zen.exe",
                  "vlc.exe", "mpv.exe", "mpc-hc64.exe", "netflix.exe"}
    # shown for a moment, without walking off
    HELD = ("happy", "talking", "wave", "snack", "dance", "angry", "cheer")

    def pose(self, name, fallback):
        """Use an extra pose if its picture exists, otherwise a basic one."""
        return name if name in self.sprites.imgs else fallback

    def set_state(self, s, secs=0):
        if s == "cheer":
            self.excited_until = time.time() + 120
        self.state = s
        self.mode_until = time.time() + secs if secs else 0

    def say(self, text, secs=None):
        if not self.layered:   # the simple drawn fallback can't show color emoji
            text = "".join(ch for ch in text if not (ord(ch) >= 0x1F000 or 0x2600 <= ord(ch) <= 0x27BF
                                                      or 0xFE00 <= ord(ch) <= 0xFE0F or ord(ch) == 0x200D))
        self.bubble = text.strip()
        self.bubble_page, self.bubble_pages, self.page_until = 0, 1, None
        self.bubble_until = time.time() + (secs or min(120, 4 + len(text) / 14))

    def start_hotkey(self):
        try:
            from pynput import keyboard
            hk = self.cfg.get("hotkey", "<ctrl>+<alt>+<space>")
            keys = {hk: lambda: self.events.put(("wake", None))}
            wk = self.cfg.get("watch_hotkey", "<ctrl>+<alt>+w")
            if wk and wk != hk:
                keys[wk] = lambda: self.events.put(("watch_pause", None))
            keyboard.GlobalHotKeys(keys).start()
        except Exception as e:
            log.warning("Hotkey unavailable: %r", e)

    def toggle_game(self):
        self.game_mode = self.game_var.get()
        self.say("Game mode on, I'll stay quiet!" if self.game_mode else "Game mode off!", 4)

    # ---------- interaction ----------
    def on_press(self, e):
        self.drag = (e.x_root, e.y_root, self.x, self.y, False)

    def on_drag(self, e):
        if not self.drag:
            return
        sx, sy, ox, oy, moved = self.drag
        dx, dy = e.x_root - sx, e.y_root - sy
        if moved or abs(dx) + abs(dy) > 6:
            self.drag = (sx, sy, ox, oy, True)
            # shake detection: count quick left/right reversals
            step = (ox + dx) - self.x
            sign = (step > 4) - (step < -4)
            now = time.time()
            if sign and sign != self.last_dx_sign:
                self.shake = [s for s in self.shake if now - s < 1.5] + [now]
                self.last_dx_sign = sign
            self.x, self.y = ox + dx, oy + dy
            self.perch = None
            self.jump = None
            if not self.busy:
                self.set_state("dragged")
            self.place()

    def on_release(self, e):
        if not self.drag:
            return
        moved = self.drag[4]
        self.drag = None
        if moved:
            self.vy = 0
            dizzy = len(self.shake) >= 6
            self.shake = []
            self.last_dx_sign = 0
            self.update_area()
            landed = self.try_perch_here()
            if dizzy and not self.busy:
                self.mood.bump(-1)
                self.set_state(self.pose("angry", "dragged"), 2.5)
                self.say(random.choice(["Waaah~ the world is spinning!", "S-stop shaking me!",
                                        "@_@ ...I see stars..."]), 3)
            elif not self.busy:
                self.set_state("sit" if landed else "idle", 4 if landed else 0)
                if landed:
                    self.say(random.choice(["Nice view from up here!", "Comfy spot~", "Ooh, a window seat!"]), 3)
        elif self.bubble and e.y < self.bubble_bottom:
            if self.bubble_page < self.bubble_pages - 1:   # click bubble: next page
                self.bubble_page += 1
                self.page_until = None
            elif not self.busy:
                self.bubble = None                         # ...or dismiss on the last page
        elif self.thinking():
            self.cancel_job()
        elif not self.busy:
            now = time.time()
            self.clicks = [c for c in self.clicks if now - c < 1.5] + [now]
            self.root.after(350, self._maybe_click)

    def _maybe_click(self):
        if self.busy or self.state == "happy":
            return
        now = time.time()
        n = len([c for c in self.clicks if now - c < 1.5])
        if self.state == "sleep":
            self.interacted(0.5)
            self.set_state("happy", 2)
            self.say(random.choice(["Hwah?! I'm awake, I'm awake!", "*yawn* ...you poked me?"]), 3)
        elif n >= 3:   # poking
            self.mood.bump(-0.5 if n >= 5 else 0.2)
            self.set_state(self.pose("angry", "dragged") if n >= 5 else "listening", 2.5 if n >= 5 else 1.2)
            self.say(self.mood.poke_line(n), 2.5)
        elif n == 1:
            sulk = self.interacted(0.5)
            self.open_entry()
            if sulk:
                self.say(sulk + " ...what do you need?", 60)

    def on_pat(self, e):
        if self.busy:
            return
        if self.entry_win:
            self.entry_win.destroy()
            self.entry_win = None
            self.busy = False
        sulk = self.interacted(2)
        self.set_state("happy", 2.5)
        self.say(sulk or self.mood.pat_line(), 2.5)

    def on_menu(self, e):
        self.menu_open = True
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()
            self.root.after(300, lambda: setattr(self, "menu_open", False))

    def raise_popups(self):
        """Keep her own little windows (question box, approval, settings) above her."""
        for w in (self.entry_win, getattr(self, "approve_win", None), getattr(self, "settings_win", None),
                  self.rps_win, getattr(self, "chat_win", None)):
            try:
                if w and w.winfo_exists():
                    keep_on_top(user32.GetParent(w.winfo_id()) or w.winfo_id())
            except tk.TclError:
                pass

    def dropdown_open(self):
        """Is a dropdown list (Settings > Claude model...) open? Raising windows then would cover it."""
        def find(w):
            for c in w.winfo_children():
                if c.winfo_class() == "TCombobox":
                    pop = f"{c}.popdown"
                    if int(c.tk.call("winfo", "exists", pop)) and int(c.tk.call("winfo", "ismapped", pop)):
                        return True
                elif find(c):
                    return True
            return False
        w = getattr(self, "settings_win", None)
        try:
            return bool(w and w.winfo_exists() and find(w))
        except tk.TclError:
            return False

    def show_quietly(self, win):
        """Show a window WITHOUT taking focus from the app in front (your game keeps the keyboard and mouse)."""
        if os.name != "nt":
            win.deiconify()
            return
        win.update_idletasks()
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        GWL_EXSTYLE, WS_EX_NOACTIVATE = -20, 0x08000000
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, user32.GetWindowLongW(hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE)
        user32.ShowWindow(hwnd, 4)                      # SW_SHOWNOACTIVATE
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)    # topmost, no move/size/activate

    def fullscreen_app_in_front(self):
        """Is another app covering a whole monitor (a game, a video)? Then don't steal focus."""
        if os.name != "nt":
            return False
        try:
            fg = user32.GetForegroundWindow()
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
            if not fg or pid.value == os.getpid():
                return False
            r = ctypes.wintypes.RECT()
            user32.GetWindowRect(fg, ctypes.byref(r))
            mon = user32.MonitorFromWindow(fg, 2)

            class MI(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", ctypes.wintypes.RECT),
                            ("rcWork", ctypes.wintypes.RECT), ("dwFlags", ctypes.c_ulong)]
            mi = MI()
            mi.cbSize = ctypes.sizeof(MI)
            user32.GetMonitorInfoW(mon, ctypes.byref(mi))
            m = mi.rcMonitor
            return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
        except Exception:
            return False

    def open_entry(self, by_voice=False):
        if self.entry_win or self.approve_win or self.thinking():
            return
        if not by_voice:
            self.ctl.abort.set()
        self.ctl.followup_until = 0
        self.set_state("listening")
        self.busy = True
        self.say("Yes? I'm listening~" if by_voice else "Yes? What should I look up?", 60)
        win = tk.Toplevel(self.root)
        if by_voice:
            win.withdraw()                  # shown below without taking focus
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.config(bg="#c15f3c")
        ent = tk.Entry(win, width=34, font=("Segoe UI", 11), relief="flat",
                       bg="#fffaf5", fg="#3a2a22", insertbackground="#c15f3c")
        ent.pack(padx=2, pady=2, ipady=4)
        win.geometry(f"+{int(self.x) + 20}+{int(self.y) + H - 30}")
        self.entry_win, self.entry_box = win, ent

        def submit(_=None):
            q = ent.get().strip()
            self.ctl.abort.set()     # typed instead: ignore the microphone
            win.destroy()
            self.entry_win = None
            if q:
                self.ask(q)
            else:
                self.busy = False
                self.bubble = None
                self.set_state("idle")

        def cancel(_=None):
            ent.delete(0, "end")
            submit()

        ent.bind("<Return>", submit)
        ent.bind("<Escape>", cancel)
        def grab_focus():
            win.update_idletasks()
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            # tapping Alt lets a background app take the foreground (needed for the hotkey)
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(hwnd)
            win.focus_force()
            ent.focus_set()
        if by_voice:
            # you're talking, not typing: your game keeps focus. Click the box to type instead.
            self.show_quietly(win)

            def click_to_type(_=None):
                hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
                user32.SetWindowLongW(hwnd, -20, user32.GetWindowLongW(hwnd, -20) & ~0x08000000)
                grab_focus()
            ent.bind("<Button-1>", click_to_type, add="+")
            return
        win.after(50, grab_focus)
        win.after(300, grab_focus)

    def ask(self, q, by_voice=False):
        self.mood.bump(1)
        self.day.count("questions")
        self.chat_add("You", q)
        self.voice.stop()
        self.asked_by_voice = by_voice
        self.ctl.followup_until = 0
        question = q
        if self.compose_step(q) or self.video_list(q):
            self.busy = False
            self.set_state("idle")
            return
        import mistakes
        told = mistakes.said_wrong(q)
        right = mistakes.right_answer(q) if time.time() < self.wrong_until else None
        self.wrong_until = 0.0
        if told is not None or right:
            self.busy = False
            if right and told is None:
                self.mistakes.correct(right)
                line = "Got it, thank you! I'll remember that~ 📝"
            else:
                line = self.wrong_answer(told)
            self.chat_add(self.name, line)
            self.set_state("talking", 3)
            self.say(line, 6)
            self.speak(line)
            if by_voice and self.wrong_until and not self.in_game:
                self.ctl.followup_until = time.time() + 15       # she just asked you something
            return
        quick = self.actions.quick_parse(q, self.apps, self.routines)
        kwargs = {"context": self.context_text()}
        if quick and quick["type"] == "clipboard":
            try:
                clip = self.root.clipboard_get()
            except tk.TclError:
                clip = ""
            if not clip.strip():
                self.busy = False
                self.set_state("idle")
                self.say("Your clipboard is empty! Copy some text first~", 4)
                return
            q = (f"Please {quick['task']}. The text is from my clipboard (sent below). "
                 "Reply in at most 4 short sentences; for a translation just give the translation.")
            kwargs = {"stdin_text": clip, "fresh": True}
            busy_msg = "Reading your clipboard... 📋"
        elif quick and quick["type"] == "screen":
            self.ask_about_screen(question)
            return
        elif quick:   # instant local command, no Claude needed
            self.busy = False
            self.do_actions("", [quick])
            return
        elif self.brain.game_question_on_screen(question):
            self.ask_about_screen(question)
            return
        else:
            busy_msg = "Hmm, let me check..."
        self.start_job(lambda: self.brain.ask(q, **kwargs), busy_msg, question)

    def ask_about_screen(self, question):
        """Answer with a picture of the monitor you're working on."""
        try:
            path = self.capture_screen()
        except Exception:
            log.exception("Screen capture failed")
            self.busy = False
            self.set_state("idle")
            self.say("I couldn't take a picture of your screen just now. Try again?", 5)
            return
        ctx = self.context_text()
        self.looked = True
        self.start_job(lambda: self.brain.ask(question, image=path, context=ctx),
                       "Let me look at your screen... 👀", question)

    def capture_screen(self):
        from PIL import ImageGrab
        mine = [w for w in (self.root, self.rps_win) if w]
        for w in mine:                       # don't photograph herself
            w.withdraw()
        self.root.update_idletasks()
        time.sleep(0.2)
        try:
            # the window you were using before talking to her decides which monitor
            hwnd = self.fg_hwnd if self.fg_hwnd and user32.IsWindow(self.fg_hwnd) else None
            img = ImageGrab.grab(bbox=self.world.monitor_of(hwnd) if hwnd else None, all_screens=bool(hwnd))
        finally:
            for w in mine:
                if w is not self.root or not (self.hidden or self.auto_hidden):
                    w.deiconify()
        img.thumbnail((2000, 2000))          # small text (code) must stay readable
        path = os.path.join(self.brain.workdir, "screen.png")
        img.convert("RGB").save(path)
        return path

    # ---------- coding ----------
    def code_folder(self):
        from coder import DEFAULT_FOLDER
        return os.path.expandvars(self.cfg.get("code_folder") or DEFAULT_FOLDER)

    def start_coding(self, task):
        import coder
        if self.coding:
            return "I'm still working on the last one! Say \"stop coding\" if you don't want it anymore."
        folder = self.code_folder()
        problem = coder.folder_problem(folder)
        if problem:
            return problem + " (right-click me > Coding > Choose code folder)"
        os.makedirs(folder, exist_ok=True)
        self.coding = {"folder": folder, "task": task, "start": time.time()}
        self.day.count("code_jobs")
        effort, system = self.cfg.get("code_effort", "medium"), coder.SYSTEM.format(name=self.name)

        def work():
            reply, change = "Something went wrong while I was coding. Try again?", None
            try:
                before = coder.snapshot(folder)
                if before is None:
                    reply = "That folder is too big for me to back up safely. Choose a smaller project folder?"
                else:
                    reply, _ = self.coder.code(task, folder, system, effort)
                    after = coder.snapshot(folder)
                    change = coder.Change(folder, before, after) if after is not None else None
            except Exception:
                log.exception("Coding job failed")
            self.events.put(("code_done", (task, reply, change)))
        threading.Thread(target=work, daemon=True, name="coding").start()
        return f"On it! I'm working in {os.path.basename(folder)}. You can keep chatting with me~ 💻"

    def finish_coding(self, task, reply, change):
        self.coding = None
        files = list(change.files) if change else []
        if files:
            self.last_change = change
        if reply is None:
            reply = "Okay, I stopped coding." + (" Some files were already changed, say \"undo\" to put them back."
                                                 if files else "")
        self.last_job = f"{task[:200]} -> {reply[:300]} (files: {', '.join(files[:10]) or 'none changed'})"
        self.history.add("Coding: " + task, reply + ("\n\nFiles: " + ", ".join(files) if files else ""))
        if files:
            from codeview import show
            show(self, "what I changed", [(t, x, None) for t, x in change.views()],
                 [("▶ Run it", lambda: self.run_project_now(change.folder)),
                  ("Open folder", lambda: os.startfile(change.folder)),
                  ("Undo these changes", lambda: self.do_actions("", [{"type": "undo_code"}]))])
        if not self.busy:
            self.set_state(self.pose("cheer", "happy") if files else "talking", 4)
            self.say(reply)
            self.speak(reply)
        else:
            self.pending_news = [(reply, "")]

    def pick_code_folder(self):
        from tkinter import filedialog

        import coder
        p = filedialog.askdirectory(title=f"Where should {self.name} write code?",
                                    initialdir=self.code_folder() if os.path.isdir(self.code_folder()) else None)
        if not p:
            return
        p = os.path.normpath(p)
        problem = coder.folder_problem(p)
        if problem:
            self.say(problem, 6)
            return
        cfg = load_config()
        cfg["code_folder"] = self.cfg["code_folder"] = p
        storage.write_json(storage.CONFIG, cfg)
        self.coder.session = None            # a different project is a new conversation
        self.say(f"Okay, I'll work in {os.path.basename(p)} from now on! 💻", 5)

    # ---------- PC actions ----------
    def do_actions(self, text, acts):
        msgs = [text] if text else []
        pending = []
        for a in acts:
            if a.get("type") == "remember":
                new = self.memory.add(a.get("fact", ""))
                if not text:
                    msgs.append("Got it, I'll remember that! 💕" if new else "I already knew that~")
                continue
            if a.get("type") == "forget":
                n = self.memory.forget(a.get("fact", ""))
                if not text:
                    msgs.append("Okay, forgotten!" if n else "Hmm, I don't remember anything like that.")
                continue
            if a.get("type") == "routine":
                r = self.run_routine(a.get("name", ""), pending)
            else:
                r = self.app_action(a)
                if r is None:
                    r = self.actions.execute(a, self.apps, self.schedule_timer)
            if isinstance(r, tuple) and r[0] == "approve":
                pending.append(r)
            elif r and (not text or a.get("type") == "code" or r.startswith(("That didn't work", "I don't know where"))):
                msgs.append(r)
        out = " ".join(m for m in msgs if m)
        if not out and not pending and not any(a.get("type") in self.SILENT for a in acts):
            out = "Done!"
        pose, self.next_pose = self.next_pose, None
        if out:
            self.set_state(self.pose(pose, "happy") if pose else "talking", 2 + len(out) / 25)
            self.say(out)
            self.speak(out)
        elif not pending and not self.busy and self.state == "listening":
            self.set_state("idle")
        self.approvals += [(p[1], p[2]) for p in pending]
        self.next_approval()

    SILENT = ("history", "briefing", "pick_code_folder", "clip_history", "flashcards", "audio_output")       # these show something else instead of "Done!"

    def app_action(self, a, reply=None):
        """Things the companion does herself. Returns a line for the bubble, or None if it's not one of these.
        `reply` gets results of slow jobs (her bubble by default, or your phone)."""
        kind = a.get("type")
        reply = reply or self.later
        r = self.jarvis_action(kind, a, reply)
        if r is not None:
            return r
        if kind == "cancel":
            return "Okay, never mind~"
        if kind == "look_at_screen":
            return ""                        # handled with the answer itself
        if kind == "youtube":                # the real title follows once the search is done
            return self.actions.play_youtube(a, reply)
        if kind == "code":
            task = str(a.get("task", "")).strip()
            return self.start_coding(task) if task else "What should I build?"
        if kind == "stop_coding":
            if not self.coding:
                return "I'm not coding anything right now~"
            threading.Thread(target=self.coder.cancel, daemon=True).start()
            return "Stopping..."
        if kind == "undo_code":
            if self.coding:
                return "I'm still coding! Say \"stop coding\" first."
            if not self.last_change:
                return "There's nothing to undo!"
            n, skipped = self.last_change.undo()
            self.last_change = None
            self.last_job = "they undid your last changes"
            return f"Undone! {n} file{'s' if n != 1 else ''} put back." + (
                f" I left {', '.join(skipped[:3])} alone because you changed it since." if skipped else "")
        if kind == "open_code_folder":
            os.makedirs(self.code_folder(), exist_ok=True)
            os.startfile(self.code_folder())
            return "Here's our code folder! 💻"
        if kind == "pick_code_folder":
            self.root.after(50, self.pick_code_folder)
            return ""
        if kind == "reminders":
            return self.reminders.listing()
        if kind == "cancel_reminder":
            n = self.reminders.cancel(str(a.get("text", "")))
            return f"Cancelled {n} of them!" if n > 1 else "Cancelled!" if n else "I couldn't find one like that."
        if kind == "quiet":
            on = bool(a.get("on", True))
            self.game_mode = on
            self.game_var.set(on)
            return "Quiet mode on! Click me if you need me~" if on else "Quiet mode off, I'm all ears!"
        if kind == "focus":
            return self.start_focus(int(a.get("minutes") or 0))
        if kind == "focus_stop":
            if not self.focus:
                return "You're not in a focus session right now!"
            self.focus = None
            return "Okay, focus session over. Good work! 💕"
        if kind == "song":
            s = self.music.describe()
            if not s:
                return "I can't hear anything playing right now~"
            return f"It's {s}! 🎵" if self.music.playing else f"It's paused, but that was {s}~"
        if kind == "watch_game":
            g = str(a.get("game", "")).strip()
            return (f"I'll keep an eye on {g} for you! 👀" if self.watchlist.add(g)
                    else f"I'm already watching {g}~" if g else "Which game?")
        if kind == "unwatch_game":
            g = str(a.get("game", "")).strip()
            return f"Okay, no more news about {g}." if g and self.watchlist.remove(g) else "That one isn't on my list~"
        if kind == "watchlist":
            return ("I'm watching: " + ", ".join(self.watchlist.games) if self.watchlist.games
                    else "My watchlist is empty! Say \"add <game> to my watchlist\".")
        if kind == "check_games":
            if not self.watchlist.games:
                return "My watchlist is empty! Say \"add <game> to my watchlist\"."
            self.check_games(manual=True)
            return "Checking your games... I'll tell you in a minute! 👀"
        if kind == "feed":
            line, ate = self.tummy.feed(str(a.get("snack", "")))
            self.interacted(2 if ate else 0)
            self.next_pose = "snack" if ate else None
            return line
        if kind == "rps":
            from play import open_rps
            open_rps(self)
            return "Rock, paper, scissors! Pick one~"
        if kind == "bond":
            return self.mood.bond_text()
        if kind == "history":
            self.open_history()
            return ""
        if kind == "briefing":
            self.root.after(50, lambda: self.briefing(force=True))
            return ""
        return None

    def jarvis_action(self, kind, a, reply):
        import pc
        if kind == "window":
            return pc.window_action(str(a.get("op") or "focus"), str(a.get("app") or ""), a.get("monitor"),
                                    self.own_hwnds())
        if kind == "find_file":
            q, k = str(a.get("query") or "").strip(), str(a.get("kind") or "").strip()
            opn, newest, folder = bool(a.get("open")), bool(a.get("newest")), str(a.get("folder") or "")
            phone = reply != self.later

            def work():
                res = pc.find_files(q, k, newest, folder, extra_roots=[self.code_folder()])
                if phone:
                    reply("\n".join(f"{os.path.basename(p)} ({pc.when(m)}) — {os.path.dirname(p)}" for p, m, _ in res[:8])
                          or "I couldn't find it~")
                else:
                    self.events.put(("files", (q or k, res, opn)))
            threading.Thread(target=work, daemon=True, name="find").start()
            return f"Looking for {q or (k + 's') or 'it'}... 🔍"
        if kind == "pc_health":
            cpu = self.cpu_last
            threading.Thread(target=lambda: reply(pc.health_report(cpu)), daemon=True).start()
            return "Checking your PC... 🩺"
        if kind == "audio_output":
            def work():
                import volume
                try:
                    reply(volume.switch_output(str(a.get("device") or "")))
                except Exception:
                    log.exception("Audio switch failed")
                    reply("I couldn't switch the sound device~")
            threading.Thread(target=work, daemon=True).start()
            return ""
        if kind == "compose":
            if reply != self.later:
                return "I can only type when you're at the PC~"
            app = str(a.get("app") or "discord").strip()
            self.compose = {"stage": "text", "app": app, "text": "", "until": time.time() + 60}
            self.ctl.followup_until = time.time() + 45        # just say the message, no wake word
            return f"Okay! What should I write on {app.title()}? 💬"
        if kind == "type_text":
            text = str(a.get("text") or "").strip()[:3000]
            target = str(a.get("app") or "").strip()
            if not text:
                return "What should I type?"
            if reply != self.later:
                return "I can only type when you're at the PC~"
            back = self.fg_hwnd if self.in_game and self.fg_hwnd and user32.IsWindow(self.fg_hwnd) else None
            if target:
                found = pc.find_window(target, self.own_hwnds())
                if not found:
                    return f"I can't find {target} open. Open it first?"
                hw = found[0]
            else:
                hw = self.fg_hwnd
                if back:     # the last window is your game: don't type into it
                    return "Where should I type it? Say e.g. \"type hello on Discord\"~"
                if not hw or not user32.IsWindow(hw):
                    return "Click the box you want me to type in first, then ask me again~"
            exe = self.world.exe_of(hw)
            if exe in pc.TERMINALS:
                return "I don't type into terminals, that could run commands! Copy it from my bubble instead."
            if hw == back:
                back = None
            send = bool(a.get("send"))
            self.root.after(300, lambda: self.type_into(hw, text, send, back))
            name = target.title() if target else (self.world.title(hw)[:30] or exe)
            return f"{'Sending' if send else 'Typing'} it in {name}... ⌨️"
        if kind == "clip_history":
            from companion import open_clipboard
            open_clipboard(self)
            return ""
        if kind == "clip_last":
            it = self.clips.ago(float(a.get("minutes") or 0))
            if not it:
                return "You haven't copied anything since I woke up~"
            mins = int((time.time() - it[0]) // 60)
            return f"{mins} min ago you copied: \u201c{it[1][:300]}\u201d"
        if kind == "run_project":
            folder = (self.last_change.folder if self.last_change else self.code_folder())
            cmd = pc.project_command(folder) if os.path.isdir(folder) else None
            if not cmd:
                return f"I can't find a program to run in {os.path.basename(folder)} (no main method or main.py)~"
            return ("approve", pc.terminal_command(folder, cmd), f"build and run your newest program in {os.path.basename(folder)}")
        if kind == "steam":
            return self.steam.status()
        if kind == "steam_install":
            game = str(a.get("game", "")).strip()
            if not game:
                return "Which game should I install?"
            threading.Thread(target=self.steam_install, args=(game, reply), daemon=True).start()
            return f"Looking for {game} in your Steam library~ 🎮"
        if kind == "day_summary":
            return self.day.summary("week" if a.get("week") else "today")
        if kind == "stickers":
            if reply == self.later:
                from companion import open_stickers
                open_stickers(self)
            return self.streak.collection_text()
        if kind in ("quiz", "make_cards"):
            topic, source = str(a.get("topic") or "").strip(), ""
            if not topic:
                return "About what?"
            if re.search(r"\b(what i copied|my clipboard|the clipboard|this|that|it)$", topic.lower()):
                source = self.clips.items[-1][1] if self.clips.items else ""
                if not source:
                    return "Copy the text you want to study first~"
                topic = "the text you copied"
            self.start_study(kind, topic, source)
            return f"Making {'a quiz' if kind == 'quiz' else 'flashcards'} about {topic}... 📝"
        if kind == "flashcards":
            from study import open_flashcards
            open_flashcards(self)
            return ""
        if kind == "flashcards_due":
            return f"{len(self.deck.due())} flashcards are waiting for you~"
        if kind == "sticky":
            text = str(a.get("text") or "").strip()
            if not text:
                return "What should the note say?"
            self.sticky.add(text)
            return "Left you a note! 📌"
        if kind == "paper_plane":
            return "Catch! ✈️" if self.throw_plane() else "My plane is still flying~"
        if kind == "bubbles":
            self.blow_bubbles()
            return "Fuu~ 🫧"
        if kind == "streak":
            return self.streak.collection_text()
        if kind == "watch":
            on = bool(a.get("on", True))
            self.save_cfg({"watch_screen": on})
            self.watcher.cfg = self.cfg
            self.watcher.paused_until = 0
            self.watch_var.set(on)
            if on:
                self.watcher.schedule(soon=True)
                where = "while you play" if self.cfg.get("watch_where", "games") == "games" else "now and then"
                return (f"Okay! I'll peek at your screen {where} and cheer you on 👀 "
                        "(pictures are never saved; Ctrl+Alt+W pauses me)")
            return "Okay, no more peeking at your screen!"
        if kind == "mute_game":
            game = self.current_game()
            muted = list(self.cfg.get("watch_muted", []))
            if game.lower() in (g.lower() for g in muted):
                self.save_cfg({"watch_muted": [g for g in muted if g.lower() != game.lower()]})
                return f"Okay, I'll react to {game} again!"
            self.save_cfg({"watch_muted": muted + [game]})
            return f"Got it, I won't comment on {game} anymore 🤐"
        if kind == "wrong_answer":
            return self.wrong_answer()
        if kind == "offline_setup":
            self.root.after(0, self.open_offline)
            return "Let's set up my own brain! 🧠"
        if kind == "mistakes":
            self.root.after(0, self.open_mistakes)
            return "Here's what I got wrong~ 📝"
        if kind == "get_wiki":
            game = str(a.get("game", ""))[:60]

            def look():
                import wikifetch
                found = wikifetch.find_wiki(game)
                if found:
                    self.events.put(("offer_wiki", (game, found)))
                else:
                    reply(f"I couldn't find a wiki for {game}, sorry!")
            if getattr(self.brain, "library", None) and self.brain.library.covers(game):
                return f"I already have a wiki for {game}! 📚"
            threading.Thread(target=look, daemon=True, name="wiki-find").start()
            return f"Looking for a {game} wiki... 📚"
        if kind == "brain":
            use = str(a.get("use") or "auto")
            for b in {id(x): x for x in (self.brain, getattr(self, "phone_brain", None)) if x}.values():
                b.force = None if use == "auto" else use
            if use == "claude":
                return "Okay, Claude answers everything for now ☁️ Say \"go back to automatic\" to undo."
            if use == "small":
                m = self.brain.small_model() if self.brain.local else ""
                if not m:
                    for b in {id(x): x for x in (self.brain, getattr(self, "phone_brain", None)) if x}.values():
                        b.force = None
                return f"Okay, I'll answer with my small model ({m}) 🎮" if m else "I don't have a small model installed~"
            if use == "normal":
                return f"Okay, my usual model ({self.brain.local.model if self.brain.local else 'Claude'}) answers, even in games."
            return "Back to automatic: I pick the model by myself again~"
        if kind == "weather":
            place = str(a.get("place") or self.cfg.get("location") or "").strip()
            if not place:
                return "Which city? Tell me once in Settings (location) and I'll remember~"
            day = a.get("day") or "today"

            def work():
                import websearch
                w = websearch.weather_data(place)
                self.later(websearch.weather_line(w, day, place if a.get("place") else "") if w else
                           "I couldn't get the weather right now 😣", 10)
            threading.Thread(target=work, daemon=True, name="weather").start()
            return "Checking the sky… 🌤️"
        if kind == "move_me":
            return self.move_me(str(a.get("dir") or ""), str(a.get("amount") or ""))
        if kind == "good_night":
            return self.good_night()
        if kind == "good_morning":
            return self.night_off(greet=True) or "Good morning! ☀️"
        if kind == "updates":
            self.check_updates(True)
            return "Checking for a new version... 🔎"
        if kind == "report":
            self.save_report(quiet=True)
            return "Saved what just happened to a report file and opened it 📝 Add a line about what went wrong!"
        if kind == "help":
            if reply == self.later:
                from companion import open_help
                open_help(self)
            return "Here's everything I can do! ✨"
        if kind == "convo":
            if a.get("on", True):
                self.convo = True
                self.open_chat()
                return "Let's talk! I'm all ears~ 💬"
            was = self.convo
            self.convo = False
            self.ctl.followup_until = 0
            if self.chat_win:
                try:
                    self.chat_win.destroy()
                except tk.TclError:
                    pass
                self.chat_win = None
            return "Bye bye! Talk to you later~ 💕" if was else "Bye~! 👋"
        return None

    def run_routine(self, name, pending):
        name = name.lower().strip()
        steps = self.routines.get(name)
        if not steps:
            return f"I don't have a routine called {name or 'that'}."
        bad = []
        for s in steps:
            a = self.actions.quick_parse(s, self.apps)
            if not a or a["type"] in ("clipboard", "screen", "cancel", "remember", "forget"):
                bad.append(s)
                continue
            r = self.app_action(a)
            if r is None:
                r = self.actions.execute(a, self.apps, self.schedule_timer)
            if isinstance(r, tuple):
                pending.append(r)
            elif r and r.startswith(("That didn't work", "I don't know where")):
                bad.append(s)
        return f"{name.title()}, go! ✨" + (f" (I couldn't do: {', '.join(bad)})" if bad else "")

    # ---------- focus timer ----------
    def toggle_focus(self):
        self.do_actions("", [{"type": "focus_stop" if self.focus else "focus"}])

    def start_focus(self, minutes=0):
        work = max(1, min(180, minutes or int(self.cfg.get("focus_minutes", 25))))
        rest = max(1, int(self.cfg.get("break_minutes", 5)))
        self.focus = {"phase": "work", "until": time.time() + work * 60, "round": 1, "work": work, "rest": rest}
        return f"Focus time: {work} minutes! I'll sit here quietly. You can do it! 💪"

    def check_focus(self, now):
        f = self.focus
        if not f or now < f["until"] or self.thinking():
            return
        if f["phase"] == "work":
            if f["round"] >= 4:
                self.focus = None
                msg = "Four rounds done! That was amazing, go take a long break! 🎉"
            else:
                f["phase"], f["until"] = "break", now + f["rest"] * 60
                msg = f"Round {f['round']} done! Take a {f['rest']} minute break~ 🎉"
            self.mood.bump(2)
            self.day.count("focus")
        else:
            f["phase"], f["until"], f["round"] = "work", now + f["work"] * 60, f["round"] + 1
            msg = f"Break's over! Round {f['round']}, let's go! 💪"
        self.beep()
        if not self.busy:
            self.set_state(self.pose("cheer", "happy"), 5)
        self.say(msg, 12)
        self.speak(msg)

    # ---------- timers & reminders ----------
    def beep(self):
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    def schedule_timer(self, secs, label, reminder=False):
        self.reminders.add(secs, label, reminder)

    def check_reminders(self, now):
        due = self.reminders.due(now)
        if not due or now - self.t0 < 8:       # let the greeting finish first
            return
        new = [i for i in due if id(i) not in self.rang]
        msg = self.reminders.message(due, now)
        if new:
            self.rang.update(id(i) for i in new)
            self.beep()
            if self.phone and idle_seconds() > 300:        # you're away: tell your phone too
                threading.Thread(target=self.phone.send, args=("⏰ " + msg,), daemon=True).start()
            if self.auto_hidden and getattr(self, "tray", None):
                try:
                    self.tray.notify(msg[:250], self.name)
                except Exception as e:
                    log.warning("Notification failed: %r", e)
        # wait for an answer in progress (but not forever), or for a game to stop hiding her
        if self.auto_hidden or self.approve_win or (self.thinking() and now - due[0]["due"] < 180):
            return
        self.reminders.done(due)
        self.rang.clear()
        if self.hidden:
            self.toggle_visible()
        if not self.busy:
            self.set_state("talking", 4)
        self.say(msg, 25)
        self.speak(msg)

    # ---------- game watchlist ----------
    def check_games(self, manual=False):
        if self.checking_games:
            return
        self.checking_games = True
        self.watchlist.last_try = time.time()
        q = self.watchlist.question()

        def work():
            reply = None
            try:
                reply = self.brain.background(q)
            finally:
                self.events.put(("news", (reply, manual)))
        threading.Thread(target=work, daemon=True, name="watchlist").start()

    def tell_news(self, items):
        text = ("Game news! 🎮\n" if any(u for _, u in items) else "") + "\n".join(line for line, _ in items)
        self.set_state("talking", 4)
        self.say(text)
        self.speak(text)

    def next_approval(self):
        if self.approvals and not self.approve_win:
            self.ask_approval(*self.approvals.pop(0))

    # ---------- wikis for new games ----------
    def wiki_folder(self):
        return self.cfg.get("library_dir") or os.path.join(storage.DATA, "library")

    def wiki_check(self, game):
        """You just closed a game: if there's no wiki for it, look for one and ask once whether to get it."""
        lib = getattr(self.brain, "library", None)
        asked = self.cfg.get("wiki_asked", [])
        if (not game or not self.cfg.get("library", True) or not self.cfg.get("offer_wikis", True) or lib is None
                or game.lower() in asked or lib.covers(game)):
            return

        def work():
            import wikifetch
            found = wikifetch.find_wiki(game)
            log.info("Wiki for %r: %s", game, found)
            if found:
                self.events.put(("offer_wiki", (game, found)))
        threading.Thread(target=work, daemon=True, name="wiki-find").start()

    def offer_wiki(self, game, found):
        if self.busy or self.approve_win or self.in_game:
            return                                               # another time: the next time the game closes
        name, api, n = found
        self.save_cfg({"wiki_asked": (self.cfg.get("wiki_asked", []) + [game.lower()])[-200:]})
        self.ask_approval(f"{name}\n{n:,} pages, about {max(1, round(n / 2500))} min\n{api.split('/')[2]}", "",
                          say=f"I don't have a wiki for {game}. Want me to get it, so I can help you there? 📚",
                          on_yes=lambda: self.get_wiki(name, api))

    def get_wiki(self, name, api):
        """Download a wiki in the background (it carries on after a restart), then start using it."""
        self.busy = False
        self.set_state("idle")
        self.say(f"Getting the {name}! I'll tell you when I've read it~ 📚", 5)
        self.get_wikis([(name, api)])

    def get_wikis(self, wikis):
        """[(name, api)]: add them to the downloads."""
        todo = list(self.cfg.get("wiki_downloads", []))
        self.save_cfg({"wiki_downloads": todo + [api for _, api in wikis if api not in todo]})
        self.wiki_worker()

    def wiki_worker(self):
        if getattr(self, "_wiki_busy", False) or not self.cfg.get("wiki_downloads"):
            return
        self._wiki_busy = True

        def work():
            import library
            import wikifetch
            try:
                failed = set()                               # one site that's down doesn't hold up the others
                while [a for a in self.cfg.get("wiki_downloads", []) if a not in failed]:
                    api = next(a for a in self.cfg["wiki_downloads"] if a not in failed)
                    failed.add(api)                              # once per run, even if the list can't be saved
                    os.makedirs(self.wiki_folder(), exist_ok=True)
                    try:
                        path = wikifetch.fetch(api, self.wiki_folder())
                    except Exception as e:
                        log.warning("Wiki download stopped (%s): %r", api, e)
                        continue                                 # what's there is kept; she goes on next time she starts
                    self.save_cfg({"wiki_downloads": [a for a in self.cfg["wiki_downloads"] if a != api]})
                    if path:
                        new = library.Library(self.wiki_folder())
                        for b in (self.brain, getattr(self, "phone_brain", None)):
                            if b:
                                b.library = new
                        self.later(f"I've read the {os.path.basename(path)[:-12].replace('_', ' ')}! Ask me anything about it~ 📚", 5)
            finally:
                self._wiki_busy = False
        threading.Thread(target=work, daemon=True, name="wiki-get").start()

    def ask_approval(self, cmd, why, say="", on_yes=None):
        if self.approve_win or not cmd:
            return
        self.cancellable = False
        self.busy = True
        self.set_state("listening")
        self.say(say or f"Can I run this?{' (' + why + ')' if why else ''}", 120)
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.config(bg="#c15f3c")
        box = tk.Frame(win, bg="#fffaf5")
        box.pack(padx=2, pady=2)
        tk.Label(box, text=cmd, font=("Consolas", 10), bg="#fffaf5", fg="#3a2a22",
                 wraplength=360, justify="left").pack(padx=8, pady=(6, 4), anchor="w")
        row = tk.Frame(box, bg="#fffaf5")
        row.pack(pady=(0, 6))
        self.approve_win = win

        def close():
            win.destroy()
            self.approve_win = None

        def yes():
            close()
            if on_yes:
                on_yes()
                return
            self.start_job(lambda: self.actions.run_command(cmd), "Running it...", cancellable=False)

        def no():
            close()
            self.busy = False
            self.set_state("idle")
            self.say("Okay, I won't!", 3)
            self.next_approval()

        tk.Button(row, text="✔ Allow", command=yes, bg="#7bbf6a", fg="white",
                  relief="flat", padx=10).pack(side="left", padx=4)
        tk.Button(row, text="✖ Deny", command=no, bg="#d9645a", fg="white",
                  relief="flat", padx=10).pack(side="left", padx=4)
        win.update_idletasks()
        win.geometry(f"+{int(self.x) + 10}+{int(self.y) + H - win.winfo_height() - 10}")

    # ---------- events ----------
    def handle_events(self):
        while not self.events.empty():
            kind, data = self.events.get_nowait()
            if kind == "wake":
                if self.auto_hidden or self.approve_win:
                    self.ctl.abort.set()
                    continue
                if self.hidden and data != "voice":
                    self.toggle_visible()
                if self.entry_win is None and not (self.busy and self.state == "thinking"):
                    self.busy = False
                    self.open_entry(by_voice=data == "voice")
            elif kind == "followup_start":
                if not self.busy:
                    self.busy = True
                    self.set_state("listening")
            elif kind == "followup_query":
                if self.entry_win or self.approve_win or self.state != "listening":
                    continue
                self.busy = False
                self.set_state("idle")
                if data and (len(data.split()) > 1 or data.lower().strip(" .!?") in
                             ("yes", "yeah", "no", "okay", "sure", "why", "how", "thanks", "more")):
                    self.say(f"\u201c{data}\u201d", 2)
                    self.ask(data, by_voice=True)
            elif kind == "cancel":
                self.cancel_job()
            elif kind == "history":
                self.open_history()
            elif kind == "offer_wiki":
                self.offer_wiki(*data)
            elif kind == "song":
                if (data and not self.bubble and time.time() - self.reacted.get("_song", 0) > 1800
                        and not self.in_game and random.random() < 0.6):
                    self.reacted["_song"] = time.time()
                    if not self.request_comment(f"A new song or video just started playing: {data}."):
                        self.say_reaction(random.choice(["Ooh, I like this one! 🎵", "*bobs head to the music* 🎶",
                                                         "Good pick~ 🎵"]))
            elif kind == "news":
                reply, manual = data
                self.checking_games = False
                items = self.watchlist.parse(reply) if reply is not None else None
                if items:
                    self.history.add("Game watchlist", "\n".join(l for l, _ in items), [u for _, u in items if u])
                    self.pending_news = items
                elif manual and not self.busy:
                    self.say("No big news about your games right now~" if items is not None
                             else "I couldn't check the news just now. Try again later?", 6)
            elif kind == "code_done":
                self.finish_coding(*data)
            elif kind == "say":                 # a result from a background job
                text, secs = data
                self.chat_add(self.name, text)
                if not self.busy:
                    self.set_state("talking", 2 + len(text) / 30)
                self.say(text, secs)
            elif kind == "files":
                self.show_files(*data)
            elif kind == "study":
                self.study_done(*data)
            elif kind == "phone":
                self.phone_message(data)
            elif kind == "phone_web":
                self.phone_message(*data)
            elif kind == "phone_reply":
                self.phone_reply(*data)
            elif kind == "watched":
                self.watched(*data)
            elif kind == "watch_pause":
                w = self.watcher
                if w.paused_until > time.time():
                    w.paused_until = 0
                    self.say("Okay, I'm watching again! 👀", 3)
                else:
                    w.paused_until = time.time() + 3600
                    self.say("I'll stop looking for an hour~ (press it again to undo)", 4)
            elif kind == "phone_paired":
                self.save_cfg({"telegram_chat": data})
                self.say("Your phone is connected! You can text me from anywhere now 📱", 6)
            elif kind == "voice_query":
                if self.approve_win or self.thinking():
                    continue
                if self.entry_win and self.entry_box and self.entry_box.get().strip():
                    continue               # you started typing, so keep the box open
                if self.entry_win:
                    self.entry_win.destroy()
                    self.entry_win = None
                if data:
                    self.say(f"\u201c{data}\u201d", 2)
                    self.ask(data, by_voice=True)
                else:
                    self.busy = False
                    self.say("I didn't catch that~", 3)
                    self.set_state("idle")
            elif kind == "answer":
                jid, question, data = data
                if jid != self.job or data is None:      # cancelled in the meantime
                    continue
                self.busy = self.cancellable = False
                full = data
                data, code = split_code(data)
                data, sources = self.actions.split_sources(data)
                # output of a command you approved is only shown, never acted on
                text, acts = self.actions.extract(data) if question else (data, [])
                self.actions.tag_youtube(question or "", acts)
                looked, self.looked = self.looked, False
                if any(a.get("type") == "look_at_screen" for a in acts):
                    if question and not looked:
                        self.ask_about_screen(question)
                        continue
                    acts = [a for a in acts if a.get("type") != "look_at_screen"]
                    text = text or "I had a look, but I couldn't make it out. Can you ask me again?"
                if code:
                    show_code(self, "code" if question else "output",
                              [(lang or "code", c, file_name(lang, c)) for lang, c in code])
                    text = text or "Here you go! It's in the window~ 💻"
                    data = text
                if question:
                    note = self.actions.extract(self.actions.split_sources(full)[0])[0] if code else text
                    self.history.add(question, note or "(did it)", sources)
                    if note:
                        self.last_said = (time.time(), question, note, getattr(self.brain, "answered_by", None) or "")
                if not text and not acts and re.search(r"(?i)ACTION\s*:", data):
                    log.info("Dropped an action she can't do: %s", data[:200])
                    text = "Hmm, I'm not sure how to do that one yet~ Could you ask me another way?"
                self.chat_add(self.name, text or data)
                if acts:
                    self.do_actions(text, acts)
                else:
                    self.set_state("talking", 3 + len(text) / 25)
                    by = getattr(self.brain, "answered_by", None) if question else None
                    tag = (f"\n{'☁️' if by == 'Claude' else '🖥️'} {by}" if by and self.cfg.get("show_brain", True) else "")
                    self.say((text or data) + tag)
                    self.speak(text or data)
                    # a spoken question can be answered back without the wake word; with music or a
                    # game making noise she'd hear that instead, so not then
                    if self.convo and self.asked_by_voice and not self.in_game and not self.game_mode:
                        self.ctl.followup_until = time.time() + min(60, len(text) / 14 + 20)
                    elif (self.asked_by_voice and self.cfg.get("follow_up", True) and not self.in_game
                            and not self.game_mode and not self.music.playing):
                        self.ctl.followup_until = time.time() + min(
                            40, len(text) / 14 + float(self.cfg.get("follow_up_seconds", 8)))
                self.next_approval()
            elif kind == "toggle_visible":
                self.toggle_visible()
            elif kind == "settings":
                self.open_settings()
            elif kind == "game_toggle":
                self.game_var.set(not self.game_var.get())
                self.toggle_game()
            elif kind == "night_toggle":
                self.toggle_night()
            elif kind == "comment":
                self.smart_pending = False
                if data and not self.busy and not self.bubble:
                    self.watcher.said.append(data)
                    self.say_reaction(data, 6)
            elif kind == "quit":
                self.quit()
                return
            elif kind == "restart":
                self.restart()
                return
            elif kind == "report":
                self.save_report()

    # ---------- behaviour ----------
    def behave(self, now):
        if self.drag or self.busy:
            return
        self.update_area()
        if self.mode_until and now > self.mode_until:
            self.mode_until = 0
            self.state = "idle"

        # jumping up onto a window
        if self.jump:
            x0, y0, hwnd, t0 = self.jump
            rc = self.world.rect(hwnd) if self.world.usable(hwnd) else None
            if not rc:
                self.jump = None
            else:
                crouch = 0.3 if "jump_crouch" in self.sprites.imgs else 0.0
                if now - t0 < crouch:            # crouch down first...
                    self.state = "jump_crouch"
                    return
                p = min(1.0, (now - t0 - crouch) / 0.9)     # ...then fly
                tx = min(max(x0, rc[0] - W / 2 + 60), rc[2] - W / 2 - 60)
                ty = rc[1] - H + 8
                self.x = x0 + (tx - x0) * p
                self.y = y0 + (ty - y0) * p - math.sin(math.pi * p) * 120
                self.state = self.pose("jump_air", "dragged")
                if p >= 1:
                    self.jump = None
                    self.perch, self.perch_dx = hwnd, self.x - rc[0]
                    if "jump_crouch" in self.sprites.imgs:      # land softly, then sit
                        self.set_state("jump_crouch", 0.4)
                        self.root.after(250, lambda: self.state == "jump_crouch" and
                                        self.set_state("sit", random.uniform(8, 25)))
                    else:
                        self.set_state("sit", random.uniform(8, 25))
                return

        # standing on a window: follow it, fall if it goes away
        if self.perch:
            rc = self.world.rect(self.perch) if self.world.usable(self.perch) else None
            if not rc:
                self.perch = None
                self.say(random.choice(["Whoa-!", "Hey, where did my window go?!", "Waaah!"]), 2.5)
            else:
                self.perch_dx = min(max(self.perch_dx, -W / 2 + 40), rc[2] - rc[0] - W / 2 - 40)
                self.x = rc[0] + self.perch_dx

        g = self.ground()
        if self.y > g + 1:   # window moved up, or this monitor's floor is higher
            self.y = g
        if self.y < g - 1:  # falling
            self.vy = min(self.vy + 1.6, 30)
            self.y = min(g, self.y + self.vy)
            self.state = "dragged"
            if self.y >= g:
                self.vy = 0
                self.set_state("idle")
            return
        if getattr(self, "walk_to", None) is not None:
            self.walk_step(now)
            return
        if self.state in self.HELD:
            return

        if self.focus and self.focus["phase"] == "work":   # sit still and don't distract
            if self.state != "sit":
                self.set_state("sit")
            return

        if self.coding:          # typing away on her laptop
            if self.state != "coding":
                self.set_state("coding")
            return
        if self.state == "coding":
            self.set_state("idle")

        idle = idle_seconds()
        if getattr(self, "night_mode", False) and "sleep" in self.sprites.imgs:
            if (self.state not in ("sleep", "happy", "talking", "listening", "thinking", "dragged")
                    and not self.busy and not self.bubble):
                self.set_state("sleep")              # night mode: she sleeps, even while you're still up
            return
        if self.music.is_music and "music" in self.sprites.imgs and self.state in ("idle", "walk", "sit", "sleep") \
                and not self.mode_until and (idle > self.cfg.get("sleep_after_seconds", 300) or random.random() < 0.03):
            self.set_state("music", random.uniform(20, 45))   # music on: she vibes instead of dozing off
            return
        if self.state == "music" and self.music.is_music:
            return                                               # keep vibing while the song plays
        if idle > self.cfg.get("sleep_after_seconds", 300):
            if self.state != "sleep":
                self.set_state("sleep")
            return
        if self.state == "sleep":
            self.set_state(self.pose("wave", "happy"), 2.5)
            self.say(self.mood.welcome_line(), 3)
            if self.away_news and self.cfg.get("sticky_notes", True):
                self.sticky.add("While you were away:\n" + "\n".join("• " + n for n in self.away_news[:6]))
                self.away_news = []
            return

        # cursor play
        cx, cy = self.world.cursor()
        mx, my = self.x + W / 2, self.y + H - 120
        near = abs(cx - mx) < 260 and abs(cy - my) < 220
        if self.state == "walk" and now < self.chase_until:
            self.facing = 1 if cx > mx else -1
            if abs(cx - mx) < 25:
                self.chase_until = 0
                self.set_state("happy", 2)
                self.say(random.choice(["Gotcha! ✨", "Caught your cursor~ 😆", "Hehe, I win! 🏆"]), 2.5)
                return
        elif near and self.state in ("idle", "sit") and not self.mode_until:
            self.facing = 1 if cx > mx else -1

        if self.state == "walk":
            speed = 3.2 if now < self.chase_until else {"sleepy": 1.0, "sad": 1.2, "excited": 2.4}.get(self.feeling, 1.6)
            if self.perch:
                self.perch_dx += speed * self.facing
                rc = self.world.rect(self.perch)
                if rc and not (-W / 2 + 40 < self.perch_dx < rc[2] - rc[0] - W / 2 - 40):
                    self.facing *= -1
            else:
                self.x += speed * self.facing
                l, r = self.span
                if self.x < l - 40 or self.x > r - W + 40:
                    self.facing *= -1
                    self.x = max(l - 40, min(r - W + 40, self.x))
        if not self.mode_until and random.random() < 0.02:
            roll = random.random()
            music = self.music.is_music                             # pictures only: costs nothing while gaming
            if self.in_game and self.fg_exe not in self.VIDEO_APPS and roll < (0.3 if music else 0.5) \
                    and "gaming" in self.sprites.imgs:
                self.set_state("gaming", random.uniform(30, 90))      # plays along with you
            elif music and roll < 0.15 and "dance" in self.sprites.imgs and not self.in_game:
                self.set_state("dance", random.uniform(5, 9))
            elif music and roll < 0.75 and "music" in self.sprites.imgs:
                self.set_state("music", random.uniform(20, 45))      # vibes most of the time a song plays
            elif self.feeling in ("sleepy", "sad") and roll < 0.35:
                self.set_state("sit", random.uniform(10, 30))       # not in the mood to run around
            elif (self.feeling == "excited" or roll > 0.97) and roll < 0.2 and "cheer" in self.sprites.imgs:
                self.set_state("cheer", random.uniform(2, 3.5))
            elif self.toy_time(now) and roll < 0.3:
                self.play_with_toy()
            elif near and not self.perch and roll < 0.15:
                self.chase_until = now + 4
                self.set_state("walk", 4)
            elif roll < 0.45:
                self.facing = random.choice((-1, 1))
                self.set_state("walk", random.uniform(2, 7))
            elif roll < 0.6:
                self.set_state("sit", random.uniform(6, 20))
            elif roll < 0.7 and not self.perch and not self.in_game:
                self.start_jump()
            elif roll < 0.75 and self.perch:
                self.perch = None      # hop down
                self.say(random.choice(["Hup!", "Going down~"]), 1.5)
            else:
                self.set_state("idle", random.uniform(3, 8))

        if (now > self.next_chatter and not self.bubble and not self.game_mode and not self.in_game
                and not self.night_mode):
            self.next_chatter = now + random.randint(240, 600)
            if random.random() > 0.5 or not self.request_comment("Nothing special happened; just chatting idly."):
                self.say(self.chatter(), 6)

    # ---------- reacting to the PC ----------
    APP_REACTIONS = {
        "steam.exe": ["Steam! What are we playing today?", "Ooh, game time?"],
        "discord.exe": ["Say hi to your friends for me~", "Discord! Who are we talking to?"],
        "spotify.exe": ["Music time! Play something good~", "Ooh, what are we listening to?"],
        "code.exe": ["Coding? You've got this!", "Don't forget to save your work~"],
        "obs64.exe": ["Are we streaming?! Let me fix my hair!"],
        "chrome.exe": ["Browsing again~", "Don't open too many tabs, okay?"],
        "msedge.exe": ["Browsing again~"],
        "firefox.exe": ["Browsing again~"],
        "taskmgr.exe": ["Checking on your PC? Is everything okay?"],
    }

    def say_reaction(self, text, secs=4):
        if self.busy or self.game_mode or self.focused():
            return
        self.say(text, secs)
        if self.state in ("idle", "sit", "walk"):
            self.set_state("talking", 2)

    def focused(self):
        return bool(self.focus and self.focus["phase"] == "work")

    def situation(self, trigger):
        now = datetime.datetime.now()
        bits = [f"It's {now:%A} {now:%H:%M}.", trigger]
        if self.fg_title or self.fg_exe:
            bits.append(f"Focused window: '{self.fg_title}' ({self.fg_exe}).")
        if self.music.playing and self.music.describe():
            bits.append(f"Playing: {self.music.describe()}.")
        if self.in_game and self.game_start:
            bits.append(f"They've been playing a fullscreen game for {int((time.time() - self.game_start) // 60)} min.")
        return " ".join(bits)

    def request_comment(self, trigger):
        """Ask Claude for a one-off reaction line. Returns False if not allowed right now."""
        now = time.time()
        gap = float(self.cfg.get("smart_comment_minutes", 20)) * 60
        if (not self.cfg.get("smart_comments", True) or self.game_mode or self.hidden or self.busy or self.focused()
                or getattr(self, "gaming", False)          # game still open (even alt-tabbed): no model on its GPU
                or getattr(self, "smart_pending", False) or now - getattr(self, "last_smart", self.t0 - gap + 120) < gap):
            return False
        self.smart_pending = True
        self.last_smart = now
        situation = self.situation(trigger)
        if self.watcher.said:
            situation += " Lines you said recently (don't repeat them): " + " | ".join(list(self.watcher.said)[-8:])

        def work():
            line = self.brain.comment(situation, self.mood.level())
            self.events.put(("comment", line))
        threading.Thread(target=work, daemon=True).start()
        return True

    def watch_world(self, now):
        w = self.world
        # foreground app changes
        exe, fg_hwnd = w.foreground_exe()
        if exe and exe not in ("python.exe", "pythonw.exe") and fg_hwnd:
            self.fg_title = w.title(fg_hwnd)[:120]
            self.fg_hwnd = fg_hwnd
        if exe and exe != self.fg_exe and exe not in ("python.exe", "pythonw.exe"):
            self.fg_exe = exe
            reactions = dict(self.APP_REACTIONS)
            reactions.update({k.lower(): (v if isinstance(v, list) else [v])
                              for k, v in self.cfg.get("reactions", {}).items()})
            if exe in reactions and now - self.reacted.get(exe, 0) > 1800 and not self.bubble:
                self.reacted[exe] = now
                if exe in self.cfg.get("reactions", {}) or not self.request_comment(
                        f"The user just switched to {exe}."):
                    self.say_reaction(random.choice(reactions[exe]))
            elif now - self.reacted.get(exe, 0) > 1800 and not self.bubble and random.random() < 0.5:
                self.reacted[exe] = now      # apps without canned lines: sometimes a smart comment
                self.request_comment(f"The user just switched to {exe}.")

        # news & bond level-ups wait for a quiet moment when you're there to see them
        if not self.busy and not self.bubble and not self.in_game and not self.game_mode \
                and not self.focused() and not self.hidden and idle_seconds() < 60:
            if self.pending_news:
                items, self.pending_news = self.pending_news, None
                self.tell_news(items)
            elif self.mood.level_up:
                from mood import BOND
                lv, self.mood.level_up = self.mood.level_up, None
                self.set_state(self.pose("cheer", "happy"), 6)
                self.say(f"Bond level {lv + 1}: {BOND[lv][1]}! I've got new things to say to you~ 💖", 8)

        # games & play time
        if self.in_game:
            if self.game_start is None or now - self.game_last_seen > 120:
                self.game_start, self.game_hours_said = now, 0
                if now - self.reacted.get("_game", 0) > 1800:
                    self.reacted["_game"] = now
                    if not self.request_comment("The user just started playing a game (see window title)."):
                        self.say_reaction(random.choice(["Game time! Good luck~ 🎮", "Let's gooo! I'll cheer for you!",
                                                         "Go get 'em!"]))
            self.game_last_seen = now
            hours = int((now - self.game_start) // 3600)
            if hours > self.game_hours_said:
                self.game_hours_said = hours
                self.say_reaction({1: "You've been playing for an hour! Having fun?",
                                   2: "Two hours already! Maybe drink some water?",
                                   3: "Three hours... your eyes need a break, okay?"}
                                  .get(hours, f"{hours} hours of gaming! Please take a break~"), 6)

        self.companion_tick(now)

        # battery & CPU every ~10 s
        if now > self.next_slow:
            self.next_slow = now + 10
            for what, name in self.steam.poll():
                self.steam_event(what, name)
            self.mons = w.monitors() or self.mons
            if (now - self.t0 > 90 and not self.in_game and not self.game_mode and not self.focused()
                    and "--selftest" not in sys.argv
                    and self.watchlist.is_due(float(self.cfg.get("watch_every_hours", 24)))):
                self.check_games()
            b = w.battery()
            if b:
                pct, on_batt = b
                if not on_batt:
                    self.batt_warned.clear()
                else:
                    for lvl, line in ((10, f"Battery at {pct}%! Plug me in, quick!"),
                                      (20, f"Battery's getting low ({pct}%)... charger?")):
                        if pct <= lvl and lvl not in self.batt_warned:
                            self.batt_warned.update({l for l in (10, 20) if l >= lvl})
                            self.say(line, 8)
                            break
            cpu = self.cpu_last = self.cpu.usage()
            self.cpu_hot = self.cpu_hot + 1 if cpu > 90 else 0
            if self.cpu_hot >= 3 and now - self.cpu_warned > 900 and not self.in_game:
                self.cpu_warned = now
                self.say_reaction(f"Your PC is working really hard ({cpu:.0f}% CPU)! Is something stuck?", 6)

    # ---------- companion extras ----------
    def companion_tick(self, now):
        """Every ~2 s: what you're doing today, her feelings, the daily streak and the evening summary."""
        idle = idle_seconds()
        dt, self.last_day_tick = min(10, now - self.last_day_tick), now
        if idle < 120 and not self.hidden:
            self.day.add(dt, self.fg_exe, self.in_game, self.steam.current_game() or self.fg_title[:40],
                         video=self.in_game and self.fg_exe in self.VIDEO_APPS)
        h = datetime.datetime.now().hour
        if not self.cfg.get("moods", True):
            f = "normal"
        elif now < self.excited_until:
            f = "excited"
        elif (self.night_mode or h >= 23 or h < 6) and not self.in_game:
            f = "sleepy"
        elif self.mood.lonely():
            f = "sad"
        else:
            f = "normal"
        if f != self.feeling:
            self.feeling = f
            line = {"sleepy": ["*yawn*... it's getting late~", "So sleepy... are you going to bed soon?"],
                    "sad": ["...", "*sigh*"]}.get(f)
            if line and not self.bubble and not self.busy:
                self.say_reaction(random.choice(line), 3)
        self.night_tick(now, idle)
        game = self.current_game()
        if (self.watcher.due(now, self.in_game, self.fg_exe, self.fg_title, game) and not self.busy
                and not self.night_mode
                and not self.game_mode and not self.focused() and not self.hidden and not self.approve_win
                and idle < 90 and now - self.t0 > 60):
            self.watch_look(game)
        quiet = (not self.busy and not self.bubble and not self.in_game and not self.game_mode and not self.focused()
                 and not self.hidden and idle < 60 and now - self.t0 > 15)
        if not quiet:
            return
        got = self.streak.check_in()
        if got:
            msg, _ = got
            self.mood.bump(2)
            self.set_state(self.pose("cheer", "happy"), 4)
            self.say(msg + "  (say \"my stickers\" to see them all)", 9)
            return
        today = datetime.date.today().isoformat()
        st = self.cfg.get("summary_time", "22:00")
        if (self.cfg.get("evening_summary", True) and self.summary_day != today
                and datetime.datetime.now().strftime("%H:%M") >= st and sum(self.day.today()["time"].values()) > 1800):
            self.summary_day = today
            self.say(self.day.summary() + " 🌙", 18)
            self.set_state("talking", 4)

    def current_game(self):
        g = self.steam.current_game() if self.in_game else ""
        return g or re.sub(r"\s+", " ", self.fg_title).strip()[:40] or self.fg_exe

    def watch_look(self, game):
        """Take a quiet look at the screen (in a thread) and maybe react."""
        w = self.watcher
        w.looking = True
        w.schedule()
        hwnd = (self.in_game and getattr(self, "game_hwnd", None)) or self.fg_hwnd       # the game's own monitor
        hwnd = hwnd if hwnd and user32.IsWindow(hwnd) else None
        bbox = self.world.monitor_of(hwnd) if hwnd else (self.area[0], self.area[1], self.area[2], self.area[3])
        hide = [(int(self.x), int(self.y), int(self.x) + W, int(self.y) + H)]
        for win in (self.chat_win, self.entry_win, self.approve_win):
            try:
                if win and win.winfo_ismapped():
                    hide.append((win.winfo_rootx(), win.winfo_rooty(), win.winfo_rootx() + win.winfo_width(),
                                 win.winfo_rooty() + win.winfo_height()))
            except tk.TclError:
                pass
        mins = int((time.time() - self.game_start) // 60) if self.in_game and self.game_start else 0
        situation = self.situation(f"They're playing {game}" + (f" (for {mins} min)." if mins else ".")
                                   if self.in_game else f"They're using {game}.")

        def work():
            path = os.path.join(self.brain.workdir, "watch.png")
            reply = None
            try:
                img, motion = w.grab(bbox, hide)
                ok, why = w.worth_it(img, motion)
                if not ok:
                    log.info("Skipped a screen look: %s", why)
                    if why == "too intense right now":
                        w.schedule(soon=True)
                    return
                w.looks.append(time.time())
                img.thumbnail((1600, 1600))
                img.save(path)
                reply = self.brain.look(w.prompt(game, situation, path), image=path)
            except Exception:
                log.exception("Screen look failed")
            finally:
                try:
                    os.remove(path)        # never kept
                except OSError:
                    pass
                w.looking = False
                if reply is not None:
                    self.events.put(("watched", (game, reply)))
        threading.Thread(target=work, daemon=True, name="watch").start()

    def watched(self, game, reply):
        line, pose, note = self.watcher.parse(reply)
        self.watcher.learned(game, note)
        if not line or self.busy or self.bubble or self.focused() or self.game_mode or self.watcher.muted(game):
            return
        self.watcher.said.append(line)
        self.last_said = (time.time(), "", line, "a comment about the screen")
        self.say(line, 6)
        self.set_state(self.pose(pose, "happy") if pose in ("cheer", "angry", "happy") else
                       ("gaming" if self.in_game and "gaming" in self.sprites.imgs and pose == "thinking" else "talking"),
                       3)

    def toy_time(self, now):
        return (self.cfg.get("toys", True) and now > self.next_toy and not self.in_game and not self.focused()
                and not self.night_mode
                and not self.music.playing and idle_seconds() < 30 and self.feeling != "sad")

    def play_with_toy(self):
        self.next_toy = time.time() + random.uniform(900, 2400)
        (self.throw_plane if random.random() < 0.5 else self.blow_bubbles)()

    def throw_plane(self):
        if self.plane or self.hidden:
            return False
        from toys import PaperPlane
        self.set_state(self.pose("wave", "happy"), 1.5)
        hand = (self.x + W / 2 + 40 * self.facing, self.y + H - 150)

        def done():
            self.plane = None
            if not self.bubble:
                self.say(random.choice(["Bullseye! ✈️", "Hehe, got you~", "Did it hit? 😆"]), 2.5)
        self.plane = PaperPlane(self.root, hand[0], hand[1], self.world.cursor, done)
        return True

    def blow_bubbles(self):
        now = time.time()
        self.bubbles += [(random.uniform(-30, 50), now + i * 0.35, random.uniform(6, 13), random.uniform(-25, 25))
                         for i in range(7)]
        if self.state in ("idle", "walk"):
            self.set_state("idle", 3)

    def steam_event(self, what, name):
        if what == "done":
            line = f"{name} finished downloading! 🎮"
            if idle_seconds() > 300:
                self.away_news.append(line)
                if self.phone:
                    threading.Thread(target=self.phone.send, args=(line,), daemon=True).start()
            else:
                self.say_reaction(line + " Ready when you are~", 6)
        elif what == "started" and not self.game_mode:
            if not self.request_comment(f"The user just launched the game {name} from Steam."):
                self.say_reaction(f"{name}! Have fun~ 🎮", 4)

    def prompt_action(self, title, question, kind, field):
        from tkinter import simpledialog
        v = simpledialog.askstring(title, question, parent=self.root)
        if v and v.strip():
            self.do_actions("", [{"type": kind, field: v.strip()}])

    def save_cfg(self, changes):
        p = storage.CONFIG
        try:
            data = load_config()
            data.update(changes)
            storage.write_json(p, data)
            self.cfg.update(changes)
        except Exception:
            log.exception("Couldn't save config")

    def vram_free(self):
        """GB of video memory free right now (NVIDIA only; None if unknown)."""
        import pc
        g = pc.gpu()
        return (g[4] - g[3]) if g else None

    def slow_note(self, model, retry=False):
        """Called from the AI thread when the local model is slow, so she doesn't just go quiet."""
        if retry:
            self.later(f"My model didn't answer in time, so I'm trying {model}... one sec! ⏳", 6)
            return
        other = "Claude will step in if it takes much longer" if self.brain.mode == "hybrid" else "hang on"
        self.later(f"Still thinking... my local model is slow right now ({other}) ⏳", 6)

    def game_route_note(self, route):
        """Say once per game which brain she's using, so a slower or different answer isn't a surprise."""
        what = "Claude" if route[0] == "claude" else route[1]
        if getattr(self, "_route_said", None) == what:
            return
        self._route_said = what
        why = ("your game needs the graphics card" if route[0] == "claude" or route[1] != self.cfg.get("local_model")
               else "there's room next to your game")
        self.later(f"🎮 While you play I'll answer with {what} ({why})~", 4)

    def click_through(self, on):
        """While a game is in front, clicks pass through her to the game (no accidental pokes, drags or
        pats, and the game keeps focus). Alt-tab out and she's clickable again."""
        if on == getattr(self, "_click_through", False) or not getattr(self, "hwnd", None):
            return
        self._click_through = on
        try:
            ex = user32.GetWindowLongW(self.hwnd, -20)
            ex = (ex | 0x20) if on else (ex & ~0x20)                  # WS_EX_TRANSPARENT
            user32.SetWindowLongW(self.hwnd, -20, ex)
            log.debug("Click-through %s", "on (game in front)" if on else "off")
        except Exception:
            log.exception("Click-through change failed")

    def gaming_changed(self, in_game):
        """While a fullscreen game runs, the local model gives the graphics card back right after each answer
        (an 8 GB card can't hold a game and a 5 GB model at once without the FPS dropping)."""
        if getattr(self, "big", None):
            self.big.game(in_game)
        if not self.cfg.get("free_gpu_in_games", True):
            return
        if not in_game:
            self._left_game = time.time()
            played, self._played = getattr(self, "_played", ""), ""
            if played:
                self.root.after(8000, lambda: self.wiki_check(played))
        elif time.time() - getattr(self, "_left_game", 0) > 300:    # alt-tabbing back isn't a new game
            self._route_said = None
        for b in {id(x): x for x in (self.brain, getattr(self, "phone_brain", None)) if x}.values():
            b.gaming = in_game
            if b.local:
                b.local.free_after = in_game
                if in_game:
                    threading.Thread(target=b.local.unload, daemon=True, name="free-gpu").start()

    def note_game(self):
        """Tell her brain which game is open, read from the game's own window. Checked again and again: at the
        first moment the title can still be empty, or belong to the app you just came from."""
        hwnd = getattr(self, "game_hwnd", None)
        title = re.sub(r"[™®©]", "", self.world.title(hwnd) or "").strip()[:60] if hwnd else ""
        if title:
            self._played = title
        for b in (self.brain, getattr(self, "phone_brain", None)):
            if b and getattr(b, "game_title", "") != title:
                b.game_title = title
                if title and b is self.brain:
                    log.info("Playing: %s", title)

    def later(self, text, secs=None):
        """Show text from a background thread."""
        self.events.put(("say", (text, secs)))

    # files
    def show_files(self, query, results, open_first):
        import pc
        risky = (".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".scr", ".com", ".lnk",
                 ".reg", ".hta", ".jar", ".msc", ".cpl")
        if not results:
            return self.say(f"I couldn't find {query or 'anything like that'} in your usual folders~", 5)
        if open_first:
            p = results[0][0]
            if p.lower().endswith(risky):
                subprocess.Popen(["explorer", "/select,", p])
                return self.say(f"Found {os.path.basename(p)}! I showed it in its folder instead of running it.", 6)
            os.startfile(p)
            return self.say(f"Opening {os.path.basename(p)} ({pc.when(results[0][1])})! 📂", 5)
        win = tk.Toplevel(self.root)
        win.title(f"Files: {query}")
        win.config(bg="#fffaf5")
        win.attributes("-topmost", True)
        lb = tk.Listbox(win, width=90, height=min(15, len(results)), font=("Consolas", 9), activestyle="none")
        for p, mt, isdir in results:
            lb.insert("end", f"{'📁' if isdir else '📄'} {os.path.basename(p)}   ·  {pc.when(mt)}  ·  {os.path.dirname(p)}")
        lb.pack(padx=8, pady=8, fill="both", expand=True)

        def sel():
            i = lb.curselection()
            return results[i[0]][0] if i else results[0][0]

        def open_it(_=None):
            p = sel()
            if p.lower().endswith(risky):
                subprocess.Popen(["explorer", "/select,", p])
            else:
                os.startfile(p)
        row = tk.Frame(win, bg="#fffaf5")
        row.pack(pady=(0, 8))
        tk.Button(row, text="Open", command=open_it, relief="flat", bg="#c15f3c", fg="white").pack(side="left", padx=4)
        tk.Button(row, text="Show in folder", command=lambda: subprocess.Popen(["explorer", "/select,", sel()]),
                  relief="flat").pack(side="left", padx=4)
        tk.Button(row, text="Close", command=win.destroy, relief="flat").pack(side="left", padx=4)
        lb.bind("<Double-Button-1>", open_it)
        self.beside(win)
        self.say(f"I found {len(results)} match{'es' if len(results) != 1 else ''}! 📂", 4)

    # study
    def start_study(self, kind, topic, source=""):
        import study
        prompt = (study.quiz_prompt if kind == "quiz" else study.cards_prompt)(topic, source)

        def work():
            self.events.put(("study", (kind, topic, self.brain.quick(prompt))))
        threading.Thread(target=work, daemon=True, name="study").start()

    def study_done(self, kind, topic, reply):
        import study
        data = study.parse_json_list(reply)
        if kind == "quiz":
            qs = study.clean_quiz(data)
            if not qs:
                return self.say("I couldn't make that quiz just now... try again? 📝", 5)
            study.open_quiz(self, topic, qs)
            self.say(f"Here's your quiz on {topic}! Good luck~ 📝", 4)
        else:
            n = self.deck.add(data, topic)
            if not n:
                return self.say("I couldn't make those flashcards just now... try again?", 5)
            self.say(f"Made {n} flashcards about {topic}! Say \"study my flashcards\" to review 📚", 6)

    # running code
    def run_project_now(self, folder):
        import pc
        cmd = pc.project_command(folder)
        if not cmd:
            return self.say("I can't find a program to run there (no main method or main.py)~", 5)
        if sys.platform == "win32":
            subprocess.Popen(["powershell", "-NoProfile", "-Command", pc.terminal_command(folder, cmd)],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            subprocess.Popen(pc.terminal_command(folder, cmd), cwd=folder)
        self.say("Running it in a new window! 🏃", 4)

    # typing
    def type_into(self, hwnd, text, send=False, back=None):
        """Bring that window forward, type, maybe press Enter, then go back to your game."""
        import pc

        def work():
            try:
                if not pc.focus(hwnd, 2.5):
                    self.later("I couldn't get to that window... try clicking it once?", 5)
                    return
                time.sleep(0.25)
                if user32.GetForegroundWindow() != ctypes.c_void_p(hwnd).value:
                    pc.focus(hwnd, 1.5)                  # a game grabbed it back: once more
                if not pc.paste_text(text, hwnd):
                    if back:
                        pc.focus(back, 2)
                    self.later("Your game took the screen back before I could type, so I stopped - nothing went "
                               "into your game. Try again, or set the game to borderless windowed~", 7)
                    return
                if send:
                    time.sleep(0.15)
                    if user32.GetForegroundWindow() == ctypes.c_void_p(hwnd).value:
                        pc.press_enter()
                    else:
                        self.later("I typed it, but the window changed before I could press Enter~", 5)
                if back:
                    time.sleep(0.3)
                    pc.focus(back, 2)
                    self.later("Done! Back to your game~ 🎮", 3)
            except Exception:
                log.exception("Typing failed")
        threading.Thread(target=work, daemon=True, name="typing").start()

    # conversation window
    def chat_add(self, who, text):
        w = self.chat_win
        if not w or not text:
            return
        try:
            box = w.box
            box.config(state="normal")
            box.insert("end", f"{who}: ", "me" if who == "You" else "her")
            box.insert("end", text.strip() + "\n\n")
            box.config(state="disabled")
            box.see("end")
        except tk.TclError:
            pass

    def open_chat(self):
        if self.chat_win:
            try:
                self.chat_win.deiconify()
                if not self.fullscreen_app_in_front():
                    self.chat_win.entry.focus_force()
                return
            except tk.TclError:
                pass
        win = tk.Toplevel(self.root)
        win.title(f"Talking with {self.name}")
        win.config(bg="#fffaf5")
        win.attributes("-topmost", True)
        win.geometry("420x480")
        box = tk.Text(win, wrap="word", font=("Segoe UI", 10), bg="#fffaf5", fg="#3a2a22", relief="flat",
                      padx=10, pady=8, state="disabled")
        box.tag_config("me", foreground="#5a7ab0", font=("Segoe UI", 10, "bold"))
        box.tag_config("her", foreground="#c15f3c", font=("Segoe UI", 10, "bold"))
        box.pack(fill="both", expand=True)
        row = tk.Frame(win, bg="#fffaf5")
        row.pack(fill="x", padx=8, pady=8)
        entry = tk.Entry(row, font=("Segoe UI", 11), relief="solid", bd=1)
        entry.pack(side="left", fill="x", expand=True, ipady=4)

        def send(_=None):
            q = entry.get().strip()
            if not q or self.thinking():
                return
            entry.delete(0, "end")
            if self.entry_win:
                self.entry_win.destroy()
                self.entry_win = None
            self.busy = True
            self.set_state("thinking")
            self.ask(q)
        tk.Button(row, text="Send", command=send, relief="flat", bg="#c15f3c", fg="white", padx=10).pack(side="left", padx=(6, 0))
        entry.bind("<Return>", send)
        win.protocol("WM_DELETE_WINDOW", lambda: self.do_actions("", [{"type": "convo", "on": False}]))
        win.box, win.entry = box, entry
        self.chat_win = win
        self.beside(win)
        if not self.fullscreen_app_in_front():
            entry.focus_force()
        self.chat_add(self.name, "Let's talk! Type here, or just speak after I answer — I'll keep listening. "
                                 "Say \"bye\" when you're done~")

    # phone page (phone link over Wi-Fi / Tailscale)
    def start_phone_link(self):
        if not self.cfg.get("phone_link", False) or "--selftest" in sys.argv:
            return None
        if not getattr(self, "phonelink", None):
            from phonelink import PhoneLink
            self.phonelink = PhoneLink(self, int(self.cfg.get("phone_port", 8765)))
        return self.phonelink.start()

    def open_phone_link(self):
        """Window with the address to open on the phone and a fresh pairing code."""
        from phonelink import local_addresses
        if not self.cfg.get("phone_link", False):
            self.save_cfg({"phone_link": True})
        if not self.start_phone_link():
            return self.say("I couldn't start the phone link (is something else using port "
                            f"{self.cfg.get('phone_port', 8765)}?)", 6)
        link = self.phonelink
        code = link.new_code()
        port = link.port
        win = tk.Toplevel(self.root)
        win.title("Connect your phone")
        win.config(bg="#fffaf5", padx=18, pady=14)
        win.attributes("-topmost", True)
        ink, acc = "#3a2a22", "#c15f3c"
        tk.Label(win, text="📱 Connect your phone", font=("Segoe UI", 14, "bold"), bg="#fffaf5", fg=ink).pack(anchor="w")
        tk.Label(win, text="1. On your phone (same Wi-Fi as this PC), open Chrome and go to:", bg="#fffaf5",
                 fg=ink, justify="left").pack(anchor="w", pady=(10, 2))
        addrs = local_addresses() or ["(this PC's address)"]
        for ip in addrs[:3]:
            e = tk.Entry(win, font=("Consolas", 14), fg=acc, bd=0, width=28, justify="center")
            e.insert(0, f"http://{ip}:{port}")
            e.config(state="readonly")
            e.pack(pady=2)
        from phonelink import tailscale_info, tailscale_serve
        ts = tailscale_info()
        tk.Label(win, text="Anywhere (mobile data, other Wi-Fi) with Tailscale on both devices:", bg="#fffaf5",
                 fg=ink, justify="left").pack(anchor="w", pady=(10, 2))
        if ts["https"]:
            show = [ts["https"] + "   ← secure, the 🎤 works"]
        elif ts["ip"]:
            show = [f"http://{ts['ip']}:{port}"]
        else:
            show = []
        for url in show:
            e = tk.Entry(win, font=("Consolas", 12), fg=acc, bd=0, width=44, justify="center")
            e.insert(0, url)
            e.config(state="readonly")
            e.pack(pady=2)
        if not ts["installed"]:
            tk.Label(win, text="Install Tailscale (free) on this PC and your phone and sign in with the same account.",
                     bg="#fffaf5", fg="#8a7a70", wraplength=380, justify="left").pack(anchor="w")
        elif not ts["ip"]:
            tk.Label(win, text="Tailscale is installed but not connected: open it and sign in, then reopen this window.",
                     bg="#fffaf5", fg="#8a7a70", wraplength=380, justify="left").pack(anchor="w")
        elif not ts["https"]:
            def secure():
                ok, msg = tailscale_serve(port)
                self.say(("🔒 Secure link ready: " if ok else "") + msg, 10)
                win.destroy()
                if ok:
                    self.root.after(300, self.open_phone_link)
            tk.Button(win, text="Make a secure link (lets the 🎤 work)", command=secure).pack(pady=2)
        tk.Label(win, text="2. Type this code there:", bg="#fffaf5", fg=ink).pack(anchor="w", pady=(10, 2))
        tk.Label(win, text=" ".join(code), font=("Consolas", 26, "bold"), bg="#fffaf5", fg=acc).pack()
        tk.Label(win, text="The code works once, for 10 minutes. Tip: in Chrome's menu choose\n"
                           "\"Add to Home screen\" to open her like an app.\n"
                           "Never forward this port on your router: Tailscale keeps her private.",
                 bg="#fffaf5", fg="#8a7a70", justify="left").pack(anchor="w", pady=(10, 6))
        row = tk.Frame(win, bg="#fffaf5")
        row.pack(fill="x", pady=(4, 0))
        n = len(link.devices)

        def forget():
            link.forget_all()
            self.say("Forgot all connected phones 🔒", 4)
            win.destroy()

        def turn_off():
            link.stop()
            self.save_cfg({"phone_link": False})
            self.say("Phone link is off 🔒", 4)
            win.destroy()
        tk.Button(row, text=f"Forget connected phones ({n})", command=forget).pack(side="left")
        tk.Button(row, text="Turn phone link off", command=turn_off).pack(side="left", padx=6)
        tk.Button(row, text="Close", command=win.destroy).pack(side="right")

    # phone (Telegram)
    def start_phone(self):
        tok = str(self.cfg.get("telegram_token", "")).strip()
        if not tok or "--selftest" in sys.argv:
            return
        code = str(self.cfg.get("telegram_code") or "")
        if not code:
            code = str(random.randint(100000, 999999))
            self.save_cfg({"telegram_code": code})
        from phone import Phone
        self.phone = Phone(tok, self.cfg.get("telegram_chat", ""), code,
                           lambda t: self.events.put(("phone", t)), lambda c: self.events.put(("phone_paired", c)))
        self.phone.start()

    def phone_message(self, text, send=None, allowed=None):
        """A message from your phone: Telegram (send=None) or the phone page (send = its outbox)."""
        from phone import PHONE_OK
        send = send or self.phone.send
        allowed = allowed or PHONE_OK
        if self.video_list(text, send):
            return
        a = self.actions.quick_parse(text, self.apps, self.routines)
        if a and a["type"] not in ("clipboard", "screen"):
            return self.phone_reply("", [a], send, allowed)
        if a:
            return send("I need to be at the PC for that one~")
        ctx = (self.context_text() + " The user is NOT at the PC: they're texting you from their phone. "
               "Only use these actions: " + ", ".join(sorted(allowed)) + ".")
        if not getattr(self, "phone_brain", None):
            from brain import Brain
            self.phone_brain = Brain(self.name, self.cfg.get("model", ""), self.cfg.get("effort", ""),
                                     self.cfg.get("location", ""))
            self.phone_brain.memory_fn, self.phone_brain.extra = self.brain.memory_fn, self.brain.extra
            self.phone_brain.personality = self.char.personality
            self.phone_brain.hint_fn = self.mistakes.hint
            self.setup_ai(self.phone_brain)

        def work():
            try:
                reply = self.phone_brain.ask(text, context=ctx)
            except Exception:
                log.exception("Phone question failed")
                reply = "Sorry, my brain hiccuped. Try again?"
            reply, sources = self.actions.split_sources(reply or "")
            t, acts = self.actions.extract(reply)
            if not t.strip() and not acts:
                log.info("Phone answer came back empty (raw: %r)", (reply or "")[:300])
                t = "Hmm, I lost my words there 😅 Could you ask me again?"
            self.actions.tag_youtube(text, acts)
            self.history.add("📱 " + text, t, sources)
            self.events.put(("phone_reply", (t, acts, send, allowed)))
        threading.Thread(target=work, daemon=True, name="phone-ask").start()

    LIST_ASK = re.compile(
        r"^(?:hey \w+[,!]? )?(?:can you |could you |please )?(?:look for|search for|search|find|show me|list|give me|"
        r"busca|búscame|buscame|muéstrame|muestrame|enséñame|ensename|play|watch|put on|pon|ponme|ver|quiero ver)\s+(?:me\s+)?(?:some |a few |a list of |the |unos |"
        r"algunos )?(?:youtube )?(?:videos?|vídeos?)\s+(?:of|from|by|about|de|del|sobre)\s+(.+?)"
        r"(?:\s+(?:on|en) youtube)?(?: please| por favor)?[.!?]*$", re.I)
    LIST_PICK = re.compile(
        r"^(?:play |open |put on |pon |ponme |abre |select |choose |pick |watch |i want |let'?s (?:go with |watch )?|"
        r"go with |elige |escoge |selecciona |quiero )?(?:(?:the )?number |(?:el |la )?n[úu]mero |the |el |la |#)?"
        r"([1-5]|one|two|three|four|five|first|second|third|fourth|fifth|uno|dos|tres|cuatro|cinco|"
        r"primero|segundo|tercero|cuarto|quinto)(?:st|nd|rd|th)?(?: one| video| vídeo)?[,]?(?: please| por favor)?[.!?]*$", re.I)
    PICK_WORDS = {"one": 1, "first": 1, "uno": 1, "primero": 1, "two": 2, "second": 2, "dos": 2, "segundo": 2,
                  "three": 3, "third": 3, "tres": 3, "tercero": 3, "four": 4, "fourth": 4, "cuatro": 4, "cuarto": 4,
                  "five": 5, "fifth": 5, "cinco": 5, "quinto": 5}

    YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|ok|okay|send|send it|do it|go|go ahead|si|sí|dale|vale|"
                     r"envíalo|envialo|mándalo|mandalo|claro)(?: (?:please|send it|por favor|envíalo|envialo))?[.!]*$", re.I)
    NO = re.compile(r"^(?:no|nope|nah|cancel|stop|don'?t|don'?t send(?: it)?|never ?mind|forget it|cancela|"
                    r"cancelar|olvídalo|olvidalo|no lo (?:envíes|envies|mandes))[.!]*$", re.I)
    REDO = re.compile(r"^(?:change it|edit it|redo|again|let me (?:redo|change) it|say it again|"
                      r"cámbialo|cambialo|otra vez|de nuevo)[.!]*$", re.I)

    def compose_step(self, q):
        """The talk-through message: 'type a message on discord' -> she asks what to say -> reads it back
        -> 'yes' sends it, 'no' cancels, 'change it' asks again."""
        c = getattr(self, "compose", None)
        if not c:
            return False
        if time.time() > c["until"]:
            self.compose = None
            return False
        t = re.sub(r"(?i)^(?:hey |ok |okay )?(?:%s)[,!.]? " % re.escape(self.name), "", q.strip()).strip()
        app = c["app"].title()
        if self.NO.match(t):
            self.compose = None
            self.say("Okay, I won't send it~", 3)
            return True
        if c["stage"] == "text":
            if not t:
                return False
            c.update(stage="confirm", text=t, until=time.time() + 60)
            self.ctl.followup_until = time.time() + 40
            self.say(f"Send this on {app}?\n\"{t}\"\nSay yes to send, no to cancel, or \"change it\"~", 40)
            return True
        if self.REDO.match(t):
            c.update(stage="text", text="", until=time.time() + 60)
            self.ctl.followup_until = time.time() + 45
            self.say("Okay, what should it say instead?", 6)
            return True
        if self.YES.match(t):
            self.compose = None
            out = self.app_action({"type": "type_text", "app": c["app"], "text": c["text"], "send": True})
            self.say(out or "Sent! ✨", 4)
            return True
        self.ctl.followup_until = time.time() + 30
        self.say(f"Should I send it on {app}? Say yes or no~", 6)
        return True

    def video_list(self, text, send=None):
        """'look for videos of X' -> a numbered list of 5; then 'number 2' / 'el 2' plays that one.
        send = the phone's sender (the phone gets a tap-to-watch button); None = here on the PC."""
        import websearch
        t = text.strip()
        m = self.LIST_ASK.match(t)
        if m:
            query = websearch.fix_names(m.group(1).strip(" ,."))

            def go():
                try:
                    res = [r for r in websearch.youtube_search(query) if not r.get("live")][:5]
                except Exception:
                    log.exception("Video list search failed")
                    res = []
                if not res:
                    msg = f"I couldn't find videos of \"{query}\" right now 😣"
                else:
                    self.yt_list = (time.time(), res)
                    lines = []
                    for i, r in enumerate(res, 1):
                        title = r["title"] if len(r["title"]) <= 70 else r["title"][:67].rstrip() + "…"
                        ln = r.get("length") or 0
                        dur = f" ({ln // 60}:{ln % 60:02d})" if ln else ""
                        lines.append(f"{i}. {title} — {r.get('channel', '')}{dur}")
                    msg = (f"Here's what I found for \"{query}\" 📺\n" + "\n".join(lines)
                           + "\nSay a number to play it~")
                self.history.add(("📱 " if send else "") + text, msg)
                if send:
                    send(msg)
                else:
                    self.events.put(("say", (msg, 30)))
                    if res and getattr(self, "ctl", None):
                        self.ctl.followup_until = time.time() + 35   # just say the number, no wake word
            threading.Thread(target=go, daemon=True, name="video-list").start()
            if not send:
                self.say(f"Looking for videos of \"{query}\"… 🔎", 4)
            return True
        m = self.LIST_PICK.match(re.sub(r"(?i)^(?:hey |ok |okay |vale |pues )?(?:\w+[,!] )?", "", t) if
                                 not self.LIST_PICK.match(t) else t)
        when, res = getattr(self, "yt_list", (0, []))
        if not m or not res or time.time() - when > 900:
            return False                        # no recent list: "2" means something else
        w = m.group(1).lower()
        n = int(w) if w.isdigit() else self.PICK_WORDS.get(w, 0)
        if not 1 <= n <= len(res):
            msg = f"I only have {len(res)} on the list~ Pick 1 to {len(res)}."
            send(msg) if send else self.say(msg, 5)
            return True
        v = res[n - 1]
        url = f"https://www.youtube.com/watch?v={v['id']}"
        msg = f"Number {n}: {v['title']} — {v.get('channel', '')} 📺"
        self.history.add(("📱 " if send else "") + text, msg)
        if send:
            try:
                send(msg, [{"label": "Watch on YouTube", "url": url}])
            except TypeError:                   # Telegram: plain text only
                send(msg + "\n" + url)
        else:
            webbrowser.open(url)
            websearch.remember_channel(v, "video")
            self.say("Now playing: " + msg, 6)
        return True

    def phone_reply(self, text, acts, send=None, allowed=None):
        from phone import PHONE_OK
        send = send or self.phone.send
        allowed = allowed or PHONE_OK
        out = [text] if text else []
        for a in acts:
            if a.get("type") not in allowed:
                out.append(f"(I can only do \"{a.get('type')}\" when you're at the PC~)")
                continue
            if a.get("type") == "remember":
                self.memory.add(a.get("fact", ""))
                r = "Remembered! 💕"
            else:
                r = self.app_action(a, reply=send)
                if r is None:
                    r = self.actions.execute(a, self.apps, self.schedule_timer)
                if isinstance(r, tuple):
                    r = "That one needs your click at the PC~"
            if r and (not text or a.get("type") in ("pc_health", "steam", "day_summary", "reminders", "song")):
                out.append(r)
        msg = "\n".join(o for o in out if o) or "Done! ✔"
        threading.Thread(target=send, args=(msg,), daemon=True).start()

    MOVE_PX = {"bit": 150, "": 320, "lot": 700}

    def move_me(self, d, amount=""):
        """Voice commands to move her (handy in games, where she's click-through)."""
        stay = float(self.cfg.get("move_stay_seconds", 300))
        if d in ("left", "right", "center"):
            if self.perch:
                rc = self.world.rect(self.perch)
                lo, hi = (rc[0] - W / 2 + 40, rc[2] - W / 2 - 40) if rc else (self.x, self.x)
            else:
                l, r = self.span
                lo, hi = l - 40, r - W + 40
            if d == "center":
                target = (lo + hi) / 2
            elif amount == "edge":
                target = lo if d == "left" else hi
            else:
                step = self.MOVE_PX.get(amount, 320)
                target = self.x + (-step if d == "left" else step)
            target = max(lo, min(hi, target))
            if abs(target - self.x) < 10:
                return random.choice(["I can't go any further that way~", "This is the edge already!"])
            self.walk_to, self._walk_last = target, time.time()
            self.mode_until = time.time() + stay + 30
            return random.choice(["On my way~", "Okay, scooting over!", "Coming~"])
        if d == "here":
            cx, cy = self.world.cursor()
            mon = next((wa for full, wa in self.mons if full[0] <= cx < full[2] and full[1] <= cy < full[3]), None)
            l, r = self.span
            tx = cx - W / 2
            if mon and not (l - 40 <= tx <= r - W + 40):      # another monitor she doesn't walk to: pop over
                self.perch, self.jump, self.walk_to = None, None, None
                self.x = max(mon[0] - 40, min(mon[2] - W + 40, tx))
                self.y = mon[3] - H - 200
                self.mode_until = time.time() + stay
                self.update_area()
                return "Poof! Here I am~ ✨"
            if self.perch:
                self.perch = None
            self.walk_to, self._walk_last = max(l - 40, min(r - W + 40, tx)), time.time()
            self.mode_until = time.time() + stay + 30
            return random.choice(["Coming~!", "On my way to you!"])
        if d == "up":
            cands = self.world.perch_candidates(self.own_hwnds(), self.area)
            g = self.ground()
            cx = self.x + W / 2
            above = [(h, rc) for h in cands if h != self.perch
                     for rc in [self.world.rect(h)] if rc and rc[1] - H + 8 < g - 40]
            if not above:
                return "There's no window above me to climb on 🤔"
            hwnd = min(above, key=lambda hr: abs((hr[1][0] + hr[1][2]) / 2 - cx) + (g - hr[1][1]) * 0.3)[0]
            self.walk_to = None
            self.jump = (self.x, self.y, hwnd, time.time())
            self.mode_until = time.time() + stay
            return random.choice(["Hup! Up we go~", "Climbing up!"])
        if d == "down":
            if not self.perch:
                return "I'm already on the floor~"
            self.perch, self.walk_to = None, None
            self.mode_until = time.time() + stay
            return random.choice(["Hup! Going down~", "Wheee~"])
        if d == "stay":
            self.walk_to = None
            self.set_state("sit" if "sit" in self.sprites.imgs else "idle", float(self.cfg.get("stay_seconds", 1800)))
            return "Okay, I'll stay right here~"
        if d == "free":
            self.mode_until = 0
            self.set_state("idle")
            return "Yay, free to roam! 🎉"
        return None

    def walk_step(self, now):
        """One step toward walk_to (pixels per second, so it's the same speed when frames are slower in games)."""
        dt = min(0.2, now - getattr(self, "_walk_last", now))
        self._walk_last = now
        dx = self.walk_to - self.x
        step = 220 * dt
        if abs(dx) <= step:
            self.x = self.walk_to
            self.walk_to = None
            if self.perch:
                rc = self.world.rect(self.perch)
                if rc:
                    self.perch_dx = self.x - rc[0]
            self.set_state("idle", max(1.0, self.mode_until - now) if self.mode_until else 0)
            return
        self.facing = 1 if dx > 0 else -1
        self.x += step * self.facing
        if self.perch:
            rc = self.world.rect(self.perch)
            if rc:
                self.perch_dx = self.x - rc[0]
        self.state = "walk"

    def start_jump(self):
        cands = self.world.perch_candidates(self.own_hwnds(), self.area)
        if not cands:
            return
        hwnd = random.choice(cands)
        self.jump = (self.x, self.y, hwnd, time.time())
        self.say(random.choice(["Hup!", "Up we go~", "Let me sit up there!"]), 1.5)

    def chatter(self):
        h = datetime.datetime.now().hour
        lines = [self.mood.idle_line(), self.mood.idle_line()]
        if self.mood.lonely():
            lines += ["...it's quiet. Are you still there?", "*sigh* Nobody's talking to me..."]
        if h >= 1 and h < 5:
            lines += [f"It's {datetime.datetime.now():%H:%M}... shouldn't you be asleep?"]
        if 11 <= h <= 13:
            lines += ["Lunch time soon? I'm hungry just thinking about it."]
        return random.choice(lines)

    # ---------- drawing ----------
    def draw_bubble(self):
        if not self.bubble:
            return
        cx = W // 2
        txt = self.c.create_text(cx, 14, text=self.bubble, width=W - 50,
                                 font=("Segoe UI", 10), fill="#3a2a22", anchor="n")
        x1, y1, x2, y2 = self.c.bbox(txt)
        x1, y1, x2, y2 = x1 - 10, y1 - 7, x2 + 10, y2 + 8
        rr = 10
        pts = [x1 + rr, y1, x2 - rr, y1, x2, y1, x2, y1 + rr, x2, y2 - rr, x2, y2,
               x2 - rr, y2, cx + 8, y2, cx, y2 + 10, cx - 8, y2, x1 + rr, y2, x1, y2,
               x1, y2 - rr, x1, y1 + rr, x1, y1]
        poly = self.c.create_polygon(pts, smooth=True, fill="#fffaf5", outline="#c15f3c", width=2)
        self.c.tag_lower(poly, txt)
        self.bubble_bottom = y2 + 10

    @staticmethod
    def _is_emoji(ch):
        o = ord(ch)
        return o >= 0x1F000 or 0x2600 <= o <= 0x27BF or 0x2190 <= o <= 0x21FF or o in (0x2B50, 0x2B55, 0x3030)

    def _runs(self, text):
        """Split text into (chunk, font, is_emoji) runs."""
        runs, cur, cur_e = [], "", None
        for ch in text:
            if ord(ch) in (0xFE0F, 0xFE0E, 0x200D):
                continue
            e = self._is_emoji(ch)
            if cur and e != cur_e:
                runs.append((cur, self.font_emoji if cur_e else self.font, cur_e))
                cur = ""
            cur += ch
            cur_e = e
        if cur:
            runs.append((cur, self.font_emoji if cur_e else self.font, cur_e))
        return runs

    def _tlen(self, d, text):
        return sum(d.textlength(c, font=f) for c, f, _ in self._runs(text))

    def _draw_rich(self, d, x, y, text, fill):
        for chunk, f, is_e in self._runs(text):
            if is_e:
                d.text((x, y + 1), chunk, font=f, embedded_color=True)
            else:
                d.text((x, y), chunk, font=f, fill=fill)
            x += d.textlength(chunk, font=f)

    def _wrap(self, d, text, maxw):
        lines = []
        for para in text.split("\n"):
            cur = ""
            for word in para.split(" "):
                test = (cur + " " + word).strip()
                if self._tlen(d, test) <= maxw or not cur:
                    cur = test
                else:
                    lines.append(cur)
                    cur = word
            lines.append(cur)
        return lines

    def blink_frame(self, now):
        """blink_1.png = eyes half closed, blink_2.png = closed. None while her eyes are open."""
        frames = self.sprites.imgs.get("blink")
        if not frames or now < self.next_blink:
            return None
        dt = now - self.next_blink
        if dt < 0.07 or 0.18 <= dt < 0.25:
            return frames[0]
        if dt < 0.18:
            return frames[-1]
        # usually every few seconds, sometimes a quick double blink
        self.next_blink = now + (0.15 if random.random() < 0.15 else random.uniform(2.5, 6))
        return None

    def render_layered(self, now):
        from PIL import Image, ImageDraw
        t = now - self.t0
        frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(frame)
        st = self.state
        speaking = self.voice.speaking and st in ("idle", "talking", "happy")
        spr = self.sprites.get("talking" if speaking else st, self.facing, t, self.cfg.get("animation_fps", 4))
        if st == "idle" and not speaking:
            spr = self.blink_frame(now) or spr
        if st == "walk":
            bob = abs(math.sin(t * 6)) * 6
        elif st in ("sleep", "sit", "gaming"):
            bob = math.sin(t * 1.5) * 1   # slow breathing
        elif st == "cheer":
            bob = abs(math.sin(t * 8)) * 12
        elif st in ("dance", "music"):
            bob = abs(math.sin(t * 4)) * (6 if st == "dance" else 2)
        else:
            bob = (math.sin(t * 3) + 1) * 1.5
        if st == "dragged" and "dragged" not in self.sprites.imgs:
            spr = spr.rotate(math.sin(t * 8) * 8, resample=Image.BICUBIC, expand=True)
        elif st == "dragged":
            spr = spr.rotate(math.sin(t * 8) * 4, resample=Image.BICUBIC, expand=True)
        elif st in ("dance", "wave", "music"):      # sway with the beat
            spr = spr.rotate(math.sin(t * 4) * (4 if st == "dance" else 1.5), resample=Image.BICUBIC, expand=True)
        sx = W // 2 - spr.width // 2
        sy = int(H - 4 - spr.height - bob)
        frame.alpha_composite(spr, (sx, max(0, sy)))
        top = max(0, sy)

        # small effects over the sprite
        if st == "sleep":
            for i in range(3):
                ph = (t * 0.6 + i / 3) % 1
                d.text((W // 2 + 50 + ph * 25, top + 20 - ph * 40), "z",
                       font=self.font_big, fill=(120, 140, 190, int(255 * (1 - ph))))
        elif st in ("thinking", "coding"):
            for i in range(3):
                on = int(t * 4) % 4 > i
                cx, cy = W // 2 + 55 + i * 14, top + 10
                d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5),
                          fill=(193, 95, 60, 255) if on else (240, 225, 215, 220))
        elif st == "happy":
            ph = (t * 1.2) % 1
            d.text((W // 2 - 80, top + 30 - ph * 30), "\u2665", font=self.font_big,
                   fill=(224, 96, 122, int(255 * (1 - ph))))
        elif st == "listening":
            r = 8 + (t * 20) % 14
            cx, cy = W // 2 + 70, top + 60
            d.arc((cx - r, cy - r, cx + r, cy + r), -45, 45, fill=(193, 95, 60, 255), width=3)

        # how she feels, drawn around her
        if self.feeling == "sad" and st in ("idle", "sit", "walk"):     # a little rain cloud
            cx, cy = W // 2 + 30, top - 8
            for dx, r in ((-14, 9), (0, 12), (14, 9)):
                d.ellipse((cx + dx - r, cy - r, cx + dx + r, cy + r), fill=(170, 180, 196, 230))
            for i in range(3):
                ph = (t * 1.3 + i / 3) % 1
                x = cx - 12 + i * 12
                d.line([(x, cy + 10 + ph * 26), (x - 1, cy + 16 + ph * 26)], fill=(110, 150, 220, int(255 * (1 - ph))), width=2)
        elif self.feeling == "excited" and st not in ("sleep", "thinking", "coding"):
            for i in range(4):                                         # sparkles
                ph = (t * 0.9 + i / 4) % 1
                ang = i * 1.6 + t
                x, y = W // 2 + math.cos(ang) * 75, top + 60 + math.sin(ang * 1.3) * 50 - ph * 20
                s, a = 4 + 3 * math.sin(ph * math.pi), int(255 * math.sin(ph * math.pi))
                d.polygon([(x, y - s * 2), (x + s * 0.5, y - s * 0.5), (x + s * 2, y), (x + s * 0.5, y + s * 0.5),
                           (x, y + s * 2), (x - s * 0.5, y + s * 0.5), (x - s * 2, y), (x - s * 0.5, y - s * 0.5)],
                          fill=(255, 210, 90, a))
        elif self.feeling == "sleepy" and st in ("idle", "sit"):
            ph = (t * 0.35) % 1
            d.text((W // 2 + 40 + ph * 18, top + 30 - ph * 30), "z", font=self.font,
                   fill=(120, 140, 190, int(200 * (1 - ph))))
        if self.bubbles:                                              # soap bubbles floating up
            alive = []
            for bx, t0, r, drift in self.bubbles:
                age = now - t0
                if age < 0:
                    alive.append((bx, t0, r, drift))
                    continue
                if age > 3.2:
                    continue
                alive.append((bx, t0, r, drift))
                x = W // 2 + bx * self.facing + math.sin(age * 2 + drift) * 10 + drift * age
                y = top + 95 - age * 60
                rr = r * min(1, age * 3)
                a = 255 if age < 2.8 else int(255 * (3.2 - age) / 0.4)
                d.ellipse((x - rr, y - rr, x + rr, y + rr), outline=(130, 190, 235, a), width=2, fill=(210, 235, 255, a // 4))
                d.ellipse((x - rr * 0.5, y - rr * 0.6, x - rr * 0.15, y - rr * 0.25), fill=(255, 255, 255, a))
            self.bubbles = alive

        waiting = (now < self.ctl.followup_until or (self.convo and self.chat_win)) and not self.busy
        if waiting:      # you can answer back
            r = 8 + (t * 20) % 14
            cx, cy = W // 2 + 70, top + 60
            d.arc((cx - r, cy - r, cx + r, cy + r), -45, 45, fill=(193, 95, 60, 255), width=3)
        if self.watcher.enabled() and not (self.focus or self.coding) and (
                self.in_game or self.cfg.get("watch_where", "games") != "games"):
            ex, ey = W // 2 + 62, H - 30
            if self.watcher.looking:
                d.ellipse((ex - 4, ey - 2, ex + 26, ey + 24), fill=(255, 240, 200, 200))
            self._draw_rich(d, ex, ey, "👀", (58, 42, 34, 255))
        if self.focus or self.coding:   # countdown (or coding time) at her feet
            if self.focus:
                left = max(0, int(self.focus["until"] - now))
                label = f"{'Focus' if self.focus['phase'] == 'work' else 'Break'} {left // 60}:{left % 60:02d}"
            else:
                left = int(now - self.coding["start"])
                label = f"Coding {left // 60}:{left % 60:02d}"
            w2 = d.textlength(label, font=self.font) / 2 + 10
            d.rounded_rectangle((W // 2 - w2, H - 26, W // 2 + w2, H - 4), radius=10, fill=(255, 250, 245, 240),
                                outline=(193, 95, 60, 255) if not self.focus or self.focus["phase"] == "work" else (110, 170, 100, 255),
                                width=2)
            d.text((W // 2 - w2 + 10, H - 26), label, font=self.font, fill=(58, 42, 34, 255))

        # speech bubble
        self.bubble_bottom = 0
        if self.bubble:
            all_lines = self._wrap(d, self.bubble, W - 60)
            max_lines = max(1, (top - 56) // 20)
            pages = [all_lines[i:i + max_lines] for i in range(0, len(all_lines), max_lines)]
            self.bubble_pages = len(pages)
            self.bubble_page = min(self.bubble_page, len(pages) - 1)
            lines = pages[self.bubble_page]
            # turn pages automatically, giving enough time to read each one
            if self.page_until is None:
                self.page_until = now + 2.5 + sum(len(l) for l in lines) / 13
            if now > self.page_until and self.bubble_page < len(pages) - 1:
                self.bubble_page += 1
                lines = pages[self.bubble_page]
                self.page_until = now + 2.5 + sum(len(l) for l in lines) / 13
            if self.bubble_page == len(pages) - 1 and not self.busy:
                self.bubble_until = max(self.bubble_until, self.page_until + 1.5)
            lh = 20
            tw = max(self._tlen(d, l) for l in lines)
            footer = len(pages) > 1 or waiting
            if footer:
                tw = max(tw, 150 if waiting else 60)
            bw, bh = tw + 26, len(lines) * lh + 16 + (14 if footer else 0)
            bx1 = W // 2 - bw / 2
            by2 = top - 14
            by1 = by2 - bh
            if by1 < 2:
                by1, by2 = 2, 2 + bh
            d.rounded_rectangle((bx1, by1, bx1 + bw, by2), radius=12,
                                fill=(255, 250, 245, 245), outline=(193, 95, 60, 255), width=2)
            d.polygon([(W // 2 - 9, by2 - 1), (W // 2 + 9, by2 - 1), (W // 2, by2 + 11)],
                      fill=(255, 250, 245, 245))
            d.line([(W // 2 - 9, by2), (W // 2, by2 + 11), (W // 2 + 9, by2)],
                   fill=(193, 95, 60, 255), width=2)
            for i, l in enumerate(lines):
                self._draw_rich(d, bx1 + 13, by1 + 7 + i * lh, l, (58, 42, 34, 255))
            if waiting:
                d.text((bx1 + 13, by2 - 18), "listening for a reply...", font=self.font_small, fill=(150, 120, 105, 255))
            if len(pages) > 1:   # page counter, e.g. "1/3 ▼"
                more = self.bubble_page < len(pages) - 1
                label = f"{self.bubble_page + 1}/{len(pages)}" + (" ▼" if more else "")
                d.text((bx1 + bw - 12 - d.textlength(label, font=self.font_small), by2 - 18), label,
                       font=self.font_small, fill=(193, 95, 60, 255))
            self.bubble_bottom = by2 + 11
        # Skip the redraw when nothing changed: every blit makes Windows recompose the
        # screen over whatever is running, which games feel as lost FPS.
        key = (self.x, self.y)
        data = frame.tobytes()
        if key == getattr(self, "_last_blit_pos", None) and data == getattr(self, "_last_blit", None):
            return
        self._last_blit_pos, self._last_blit = key, data
        self._layered.blit(self.hwnd, frame, self.x, self.y)

    def render(self, now):
        if self.layered:
            return self.render_layered(now)
        self.c.delete("all")
        t = now - self.t0
        if now > self.next_blink:
            self.blink_until = now + 0.15
            self.next_blink = now + random.uniform(2.5, 6)
        blink = now < self.blink_until
        draw_nova(self.c, W // 2, H - 6, self.state, t, self.facing, blink)
        self.draw_bubble()

    def tick(self):
        now = time.time()
        try:
            self.handle_events()
            if not self.root.winfo_exists():
                return
            self.ctl.thinking = self.thinking()
            if self.ctl.thinking and not self.in_game and user32.GetAsyncKeyState(0x1B) & 0x8000:
                self.cancel_job()
            own = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            in_game = fullscreen_app_running({self.root.winfo_id(), own})
            hide = in_game and self.cfg.get("hide_in_fullscreen", False)
            # Re-asserting "topmost" makes Windows recompose the screen, which costs games FPS
            # (it can knock them off their fastest display path). In a game, only push back
            # on top when the game has really covered her, and check at most once a second.
            if (not hide and not getattr(self, "menu_open", False) and not self.dropdown_open()
                    and now - getattr(self, "_last_top", 0) > (1.0 if in_game else 0.5)):
                self._last_top = now
                fg = user32.GetForegroundWindow()
                if not in_game or covered_by(own, fg):
                    keep_on_top(own)
                    self.raise_popups()
            if hide != self.auto_hidden:
                self.auto_hidden = hide
                self.root.withdraw() if hide else self.root.deiconify()
            if self.bubble and now > self.bubble_until and not self.busy:
                self.bubble = None
            # "Gaming" for the AI lasts as long as the game's window exists: alt-tabbing out for a moment
            # doesn't free the game's video memory, so the heavy model must not come back in between.
            if in_game:
                video = (self.fg_exe or "").lower() in self.VIDEO_APPS     # a fullscreen video isn't a game
                self.game_hwnd = None if video else user32.GetForegroundWindow()
            elif getattr(self, "game_hwnd", None) and not still_a_game(self.game_hwnd):
                self.game_hwnd = None                         # the game was closed or left fullscreen
            video_front = (self.fg_exe or "").lower() in self.VIDEO_APPS
            self.click_through(in_game and not video_front and self.cfg.get("click_through_in_games", True))
            gaming = in_game or bool(getattr(self, "game_hwnd", None))
            if gaming != getattr(self, "gaming", False):
                self.gaming = gaming
                self.gaming_changed(gaming)
                self.note_game()
            self.in_game = in_game
            if now > self.next_world:
                self.next_world = now + 2
                self.note_game()
                self.watch_world(now)
            self.check_reminders(now)
            self.check_focus(now)
            self.clips.poll(self.root)
            self.behave(now)
            self.place()
            self.render(now)
        except tk.TclError as e:
            if "destroyed" in str(e):        # she was just closed
                return
            log.exception("Window error")
        except Exception as e:
            if now - self.last_errors.get(repr(e), 0) > 60:     # don't fill the log with the same error
                self.last_errors[repr(e)] = now
                log.exception("Error while running")
        if "--selftest" in sys.argv and now - self.t0 > 4:
            print("selftest ok, state:", self.state)
            self.root.destroy()
            return
        # ~30 fps normally; ~12 fps while a game is in front, so she costs it less
        self.root.after(int(self.cfg.get("game_frame_ms", 80)) if self.in_game else 33, self.tick)


if __name__ == "__main__":
    storage.setup_logging()
    if "--selftest" not in sys.argv:
        k32 = ctypes.windll.kernel32
        _mutex = k32.CreateMutexW(None, False, APP_ID + "SingleInstance")
        exists = k32.GetLastError() == 183   # ERROR_ALREADY_EXISTS
        if exists and "--restart" in sys.argv:
            for _ in range(40):          # wait for the old copy to finish closing
                k32.CloseHandle(_mutex)
                time.sleep(0.25)
                _mutex = k32.CreateMutexW(None, False, APP_ID + "SingleInstance")
                exists = k32.GetLastError() == 183
                if not exists:
                    break
        if exists:
            user32.MessageBoxW(None, f"{APP_NAME} is already running!\n(Right-click the character and choose Quit.)",
                               APP_NAME, 0x40)
            sys.exit(0)
    import i18n
    setup = None
    if storage.first_run() and "--selftest" not in sys.argv:
        import firstrun
        while True:
            i18n.install(load_config().get("ui_language") or i18n.system_language())
            setup = firstrun.run()
            if not setup.get("relaunch"):
                break
    else:
        i18n.install(load_config().get("ui_language") or i18n.system_language())
    try:
        app = Nova()
        if setup and setup.get("maker"):
            from charmaker import Maker
            app.root.after(1500, lambda: Maker(app))
        if setup and setup.get("offline"):
            app.root.after(1500, app.open_offline)
    except json.JSONDecodeError as e:
        user32.MessageBoxW(None, f"config.json has a typo (line {e.lineno}, column {e.colno}):\n{e.msg}\n\n"
                           "Check for missing commas or extra brackets.", APP_NAME, 0x10)
        sys.exit(1)
    except Exception as e:
        user32.MessageBoxW(None, f"{APP_NAME} couldn't start:\n{e!r}\n\nDetails are in {storage.LOG}", APP_NAME, 0x10)
        raise
    app.root.mainloop()
