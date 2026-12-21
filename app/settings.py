"""Settings window: edit config.json safely, start with Windows."""
import json
import os
import re
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

import storage

from branding import APP_NAME

HERE = storage.HERE
CONFIG = storage.CONFIG
_STARTUP = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
STARTUP_LNK = os.path.join(_STARTUP, APP_NAME + ".lnk")
OLD_LNK = STARTUP_LNK

BG, FG, ACCENT = "#fffaf5", "#3a2a22", "#c15f3c"


RENAMED_LNK = os.path.join(_STARTUP, "Desktop Companion.lnk")     # the app's earlier name


LINUX_AUTOSTART = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                               "autostart", storage.APP_ID + ".desktop")


def autostart_enabled():
    if sys.platform != "win32":
        return os.path.exists(LINUX_AUTOSTART)
    return any(os.path.exists(p) for p in (STARTUP_LNK, OLD_LNK, RENAMED_LNK))


def linux_desktop_entry(path, autostart=False):
    """A freedesktop .desktop file that starts the app (menus, login autostart)."""
    import shlex
    os.makedirs(os.path.dirname(path), exist_ok=True)
    icon = os.path.join(HERE, "app.png")
    lines = ["[Desktop Entry]", "Type=Application", f"Name={APP_NAME}",
             "Comment=A chibi AI companion for your desktop",
             "Exec=" + " ".join(shlex.quote(a) for a in storage.launch_command()),
             f"Icon={icon if os.path.exists(icon) else 'face-smile'}", "Terminal=false",
             "Categories=Utility;"]
    if autostart:
        lines.append("X-GNOME-Autostart-enabled=true")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def set_autostart(on):
    if sys.platform != "win32":
        if os.path.exists(LINUX_AUTOSTART):
            os.remove(LINUX_AUTOSTART)
        if on:
            linux_desktop_entry(LINUX_AUTOSTART, autostart=True)
        return
    for p in (STARTUP_LNK, OLD_LNK, RENAMED_LNK):
        if os.path.exists(p):
            os.remove(p)
    if on:
        make_shortcut(STARTUP_LNK)


def make_shortcut(lnk):
    """A Windows shortcut that starts the app (works from source and when installed)."""
    cmd = storage.launch_command()
    args = " ".join('"' + a + '"' for a in cmd[1:])
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); "
          "$s.TargetPath = $env:EXE; $s.Arguments = $env:ARGS; $s.WorkingDirectory = $env:WD; "
          "if (Test-Path $env:ICO) { $s.IconLocation = $env:ICO }; $s.Description = $env:DESC; $s.Save()")
    env = dict(os.environ, LNK=lnk, EXE=cmd[0], ARGS=args, WD=os.path.dirname(cmd[-1]) if len(cmd) > 1 else HERE,
               ICO=os.path.join(HERE, "app.ico"), DESC=APP_NAME)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _dict_to_lines(d):
    return "\n".join(f"{k} = {v if isinstance(v, str) else json.dumps(v)}" for k, v in d.items())


def _lines_to_dict(text):
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k and v:
                if v.startswith("["):
                    try:
                        v = json.loads(v)
                    except ValueError:
                        pass
                out[k] = v
    return out


def open_settings(app):
    if getattr(app, "settings_win", None):
        app.settings_win.lift()
        return
    from speech import VOICES
    with open(CONFIG, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    voice = cfg.get("voice", {})

    win = tk.Toplevel(app.root)
    app.settings_win = win
    win.title(f"{cfg.get('name', APP_NAME)} - Settings")
    win.configure(bg=BG)
    win.attributes("-topmost", True)
    win.resizable(False, False)

    def close():
        app.settings_win = None
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", close)

    nb = ttk.Notebook(win)
    nb.pack(padx=10, pady=10, fill="both")
    fields = {}

    def tab(title):
        f = tk.Frame(nb, bg=BG, padx=12, pady=10)
        nb.add(f, text=title)
        f.columnconfigure(1, weight=1)
        return f

    def row(parent, r, label, key, value, kind="entry", options=None, width=34):
        tk.Label(parent, text=label, bg=BG, fg=FG, anchor="w").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
        if kind == "check":
            var = tk.BooleanVar(value=bool(value))
            tk.Checkbutton(parent, variable=var, bg=BG, activebackground=BG).grid(row=r, column=1, sticky="w")
        elif kind == "combo":
            var = tk.StringVar(value=str(value))
            ttk.Combobox(parent, textvariable=var, values=options, width=width - 2).grid(row=r, column=1, sticky="w")
        else:
            var = tk.StringVar(value=str(value))
            tk.Entry(parent, textvariable=var, width=width).grid(row=r, column=1, sticky="w")
        fields[key] = var

    t = tab("General")
    row(t, 0, "Name", "name", cfg.get("name", ""))
    row(t, 1, "Your city", "location", cfg.get("location", ""))
    import i18n
    row(t, 10, "Language", "ui_language", i18n.LANGUAGES.get(cfg.get("ui_language") or i18n.current, "English"),
        "combo", list(i18n.LANGUAGES.values()))
    row(t, 2, "Claude model", "model", cfg.get("model", ""), "combo",
        ["claude-opus-5-5", "sonnet", "haiku", ""])
    row(t, 3, "Effort", "effort", cfg.get("effort", "low"), "combo", ["low", "medium", "high"])
    row(t, 4, "Daily briefing", "daily_briefing", cfg.get("daily_briefing", True), "check")
    row(t, 5, "Hide in fullscreen games", "hide_in_fullscreen", cfg.get("hide_in_fullscreen", False), "check")
    row(t, 6, "Sleep after (seconds idle)", "sleep_after_seconds", cfg.get("sleep_after_seconds", 300))
    row(t, 7, "Start with Windows" if sys.platform == "win32" else "Start when I log in", "_autostart", autostart_enabled(), "check")
    row(t, 8, "Smart comments (Claude)", "smart_comments", cfg.get("smart_comments", True), "check")
    row(t, 9, "...at most every (minutes)", "smart_comment_minutes", cfg.get("smart_comment_minutes", 20))

    t = tab("AI")
    import llm
    modes = {"Claude (your subscription)": "claude", "Local model only (free, private, no web)": "local",
             "Hybrid: local first, Claude for web & code": "hybrid"}
    cur_mode = next((k for k, v in modes.items() if v == cfg.get("ai_backend", "claude")), list(modes)[0])
    row(t, 0, "Who answers", "ai_backend", cur_mode, "combo", list(modes), width=44)
    row(t, 1, "Local server address", "local_url", cfg.get("local_url", "") or llm.PRESETS["Ollama"], "combo",
        list(llm.PRESETS.values()), width=44)
    row(t, 2, "Local model name", "local_model", cfg.get("local_model", ""), width=44)
    row(t, 3, "API key (usually empty)", "local_key", cfg.get("local_key", ""), width=44)
    ai_status = tk.Label(t, text="", bg=BG, fg=ACCENT, justify="left")
    ai_status.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def test_local():
        loc = llm.Local(fields["local_url"].get(), fields["local_model"].get().strip(), fields["local_key"].get().strip())
        ms = loc.models()
        if not ms:
            ai_status.config(text="Can't reach that address. Is Ollama / LM Studio running?")
            return
        if not fields["local_model"].get().strip():
            fields["local_model"].set(ms[0])
        ai_status.config(text="Connected ✔  Models: " + ", ".join(ms[:6]) + (" ..." if len(ms) > 6 else ""))
    btns = tk.Frame(t, bg=BG)
    btns.grid(row=4, column=1, sticky="w")
    tk.Button(btns, text="Test connection", relief="flat", command=test_local).pack(side="left")

    def easy():
        close()                                    # it changes these same settings
        app.open_offline()
    tk.Button(btns, text="Set it all up for me...", relief="flat", bg=ACCENT, fg="white", command=easy).pack(side="left", padx=(6, 0))

    def pick(m):
        fields["local_url"].set(llm.PRESETS["Ollama"])
        fields["local_model"].set(m)
        ai_status.config(text=f"Using {m}. Press Save.")
    tk.Button(btns, text="Get / pick models...", relief="flat",
              command=lambda: __import__("modelpicker").open_picker(win, pick)).pack(side="left", padx=6)
    row(t, 15, "Offer to get a wiki after a new game", "offer_wikis", cfg.get("offer_wikis", True), "check")
    row(t, 7, "Local mode can search the web", "local_web", cfg.get("local_web", True), "check")
    row(t, 14, "Hybrid: Claude only for pictures", "claude_pictures_only", cfg.get("claude_pictures_only", False), "check")
    row(t, 8, "Claude requests per day (0 = no limit)", "claude_daily_limit", cfg.get("claude_daily_limit", 0))
    game_modes = {"Automatic (fits it to the game)": "auto", "Small model": "small", "Claude": "claude",
                  "Same model as usual": "same"}
    row(t, 10, "While a game runs, answer with", "game_ai",
        next((k for k, v in game_modes.items() if v == cfg.get("game_ai", "auto")), "Automatic (fits it to the game)"),
        "combo", list(game_modes))
    row(t, 13, "Model that looks at the screen (blank = Claude)", "eyes_model", cfg.get("eyes_model", ""))
    row(t, 11, "Small model for games (blank = pick one)", "game_model", cfg.get("game_model", ""))
    row(t, 16, "Bigger model when not gaming (Magnitude id)", "big_model", cfg.get("big_model", ""), width=44)
    tk.Label(t, text="Automatic: your usual model if the game leaves room on the graphics card, else a small one\n"
                     "(e.g. qwen3:4b), else Claude. Only with the local or hybrid AI.",
             bg=BG, fg="#8a7a70", justify="left").grid(row=12, column=0, columnspan=2, sticky="w")
    tk.Label(t, text="Over the limit she switches to the local model (if set up), or stays quiet until tomorrow.\nSee how much she used: right-click her -> AI usage.",
             bg=BG, fg="#8a7a70", justify="left").grid(row=9, column=0, columnspan=2, sticky="w")
    tk.Label(t, text="Works with any app that offers an OpenAI-compatible server: Ollama, LM Studio, llama.cpp,\n"
                     "KoboldCpp, Jan, vLLM... \"Set it all up for me\" picks a brain and eyes that suit this PC.\n"
                     "Coding in your projects always uses Claude.",
             bg=BG, fg="#8a7a70", justify="left").grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 0))

    t = tab("Voice")
    names = list(VOICES)
    cur = next((k for k, v in VOICES.items() if v == voice.get("name", "en-US-AnaNeural")), names[0])
    row(t, 0, "She speaks out loud", "voice_enabled", voice.get("enabled", True), "check")
    row(t, 1, "Her voice", "voice_name", cur, "combo", names)
    row(t, 2, "Pitch (e.g. +12Hz)", "voice_pitch", voice.get("pitch", "+12Hz"))
    row(t, 3, "Speed (e.g. +5%)", "voice_rate", voice.get("rate", "+5%"))
    row(t, 4, "Talk during games", "voice_in_games", voice.get("in_games", False), "check")
    tk.Label(t, text="Her voice is made by Microsoft's online voice service\n(the text she says is sent there).",
             bg=BG, fg="#8a7a70", justify="left").grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))

    t = tab("Hearing")
    row(t, 0, "Wake phrases", "wake_phrases", ", ".join(cfg.get("wake_phrases", [])))
    row(t, 1, "Sounds like (for the model)", "wake_sounds_like", ", ".join(cfg.get("wake_sounds_like", [])))
    row(t, 2, "Language", "language", cfg.get("language", "en"), "combo", ["en", "es", "ja", ""])
    row(t, 3, "Use Whisper (more accurate)", "use_whisper", cfg.get("use_whisper", True), "check")
    row(t, 4, "Whisper model", "whisper_model", cfg.get("whisper_model", "base"), "combo",
        ["tiny", "base", "small"])
    row(t, 5, "Ask hotkey", "hotkey", cfg.get("hotkey", "<ctrl>+<alt>+<space>"))
    row(t, 6, "Pause that ends a question (s)", "end_of_speech_pause", cfg.get("end_of_speech_pause", 1.8))
    row(t, 8, "Wake word sensitivity", "wake_sensitivity", cfg.get("wake_sensitivity", "normal"), "combo",
        ["low", "normal", "high"])
    row(t, 9, "Sound when she wakes up", "chime", cfg.get("chime", True), "check")
    row(t, 10, "Listen for a reply after answering", "follow_up", cfg.get("follow_up", True), "check")
    row(t, 11, "...for how long after reading (s)", "follow_up_seconds", cfg.get("follow_up_seconds", 8))
    tk.Label(t, text="'small' Whisper understands much better but is a ~480 MB one-time download\n"
                     "and a bit slower. Raise the pause if she cuts you off mid-sentence.\n"
                     "Sensitivity: high if she misses you, low if she wakes up by accident.",
             bg=BG, fg="#8a7a70", justify="left").grid(row=7, column=0, columnspan=2, sticky="w", pady=(8, 0))

    t = tab("Look")
    import character as charpack
    packs = charpack.available()
    row(t, 0, "Character", "character", cfg.get("character", ""), "combo", [c for c, _ in packs])
    cbar = tk.Frame(t, bg=BG)
    cbar.grid(row=5, column=0, columnspan=2, sticky="w", pady=(12, 0))

    def make():
        from charmaker import Maker
        close()
        Maker(app)

    def import_pack():
        from tkinter import filedialog, messagebox
        p = filedialog.askopenfilename(parent=win, title="Character pack", filetypes=[("Character pack", "*.zip")])
        if not p:
            return
        try:
            cid = charpack.import_zip(p)
        except Exception as e:
            messagebox.showerror("Import", f"That didn't work: {e}", parent=win)
            return
        fields["character"].set(cid)
        status.config(text=f"Added {cid}! Press Save to switch to them.")

    def export_pack():
        from tkinter import filedialog
        cid = fields["character"].get().strip()
        if not cid:
            return
        p = filedialog.asksaveasfilename(parent=win, defaultextension=".zip", initialfile=f"{cid}.zip",
                                         filetypes=[("Character pack", "*.zip")])
        if p:
            charpack.export_zip(cid, p)
            status.config(text=f"Saved {os.path.basename(p)} - share it with anyone!")
    for label, fn in (("✨ Create a character...", make), ("Import a character (.zip)...", import_pack),
                      ("Share this character (.zip)...", export_pack)):
        tk.Button(cbar, text=label, command=fn, relief="flat", bg=ACCENT if "Create" in label else "#efe2d8",
                  fg="white" if "Create" in label else FG, padx=8).pack(side="left", padx=(0, 6))
    row(t, 1, "Size (pixels tall)", "sprite_height", cfg.get("sprite_height", 260))
    row(t, 2, "Animation speed (fps)", "animation_fps", cfg.get("animation_fps", 4))
    tk.Label(t, text="Animations: name frames idle_1.png, idle_2.png, ... in the character folder.",
             bg=BG, fg="#8a7a70").grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

    row(t, 4, "Walk across all monitors", "roam_monitors", cfg.get("roam_monitors", True), "check")

    t = tab("Extras")
    row(t, 0, "Notice what music is playing", "music_aware", cfg.get("music_aware", True), "check")
    row(t, 1, "Focus time (minutes)", "focus_minutes", cfg.get("focus_minutes", 25))
    row(t, 2, "Break time (minutes)", "break_minutes", cfg.get("break_minutes", 5))
    from coder import DEFAULT_FOLDER
    row(t, 5, "Code folder", "code_folder", cfg.get("code_folder") or DEFAULT_FOLDER, width=48)
    row(t, 6, "Effort for coding", "code_effort", cfg.get("code_effort", "medium"), "combo", ["low", "medium", "high"])
    row(t, 3, "Check watched games every (hours)", "watch_every_hours", cfg.get("watch_every_hours", 24))
    tk.Label(t, text="Say \"add Path of Exile 2 to my watchlist\" to watch a game.\n"
                     "Each check is one web search on your Claude plan.",
             bg=BG, fg="#8a7a70", justify="left").grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))

    row(t, 7, "Evening summary of my day", "evening_summary", cfg.get("evening_summary", True), "check")
    row(t, 8, "Summary time (HH:MM)", "summary_time", cfg.get("summary_time", "22:00"))
    row(t, 9, "Moods (sleepy at night, sad when ignored...)", "moods", cfg.get("moods", True), "check")
    row(t, 10, "Toys (paper planes, bubbles)", "toys", cfg.get("toys", True), "check")
    row(t, 11, "Sticky note of what happened while I was away", "sticky_notes", cfg.get("sticky_notes", True), "check")

    t = tab("Watching")
    tk.Label(t, text="She peeks at your screen now and then and reacts to your game. Pictures are never saved,\n"
                     "never go in the history, and private apps (passwords, banking, chats, email) are skipped.",
             bg=BG, fg="#6a5a50", justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
    row(t, 1, "Watch my screen and react", "watch_screen", cfg.get("watch_screen", False), "check")
    row(t, 2, "Where", "watch_where", cfg.get("watch_where", "games"), "combo", ["games", "everywhere"])
    row(t, 3, "Look every (min minutes)", "watch_min_minutes", cfg.get("watch_min_minutes", 3))
    row(t, 4, "... up to (max minutes)", "watch_max_minutes", cfg.get("watch_max_minutes", 8))
    row(t, 5, "At most looks per hour", "watch_per_hour", cfg.get("watch_per_hour", 10))
    row(t, 6, "Pause hotkey (1 hour)", "watch_hotkey", cfg.get("watch_hotkey", "<ctrl>+<alt>+w"))
    row(t, 7, "Never look at (apps/words, commas)", "watch_never", ", ".join(cfg.get("watch_never", [])), width=40)
    row(t, 8, "Games she won't comment on", "watch_muted", ", ".join(cfg.get("watch_muted", [])), width=40)

    t = tab("Phone")
    tk.Label(t, text="Talk to her from your phone with your own Telegram bot:\n"
                     "1. In Telegram, message @BotFather, send /newbot and follow the steps.\n"
                     "2. Paste the token it gives you here and press Save (she restarts the link).\n"
                     "3. Send your new bot the message below. Only that chat is ever answered.",
             bg=BG, fg="#6a5a50", justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
    row(t, 1, "Bot token", "telegram_token", cfg.get("telegram_token", ""), width=52)
    code = cfg.get("telegram_code") or "(appears after you save a token and restart)"
    paired = cfg.get("telegram_chat")
    tk.Label(t, text=("Paired with your phone ✔" if paired else f"Send your bot:   /start {code}"),
             bg=BG, fg=ACCENT, font=("Segoe UI", 11, "bold")).grid(row=2, column=0, columnspan=2, sticky="w", pady=8)
    unpair = tk.BooleanVar(value=False)
    if paired:
        tk.Checkbutton(t, text="Unpair this phone when I save", variable=unpair, bg=BG).grid(row=3, column=0, sticky="w")
    tk.Label(t, text="From the phone she can set reminders, take notes, check your PC, Steam and your day,\n"
                     "control music and volume. She never runs programs or types from there.",
             bg=BG, fg="#8a7a70", justify="left").grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))

    from actions import DEFAULT_ROUTINES
    texts = {}
    for title, key, hint in (("Apps", "apps", "one per line:  name = path, steam://..., or a URL"),
                             ("Routines", "routines", "one per line:  gaming mode = open steam; open discord; volume 30; quiet on"),
                             ("Reactions", "reactions", "one per line:  program.exe = what she says")):
        t = tab(title)
        tk.Label(t, text=hint, bg=BG, fg="#8a7a70").pack(anchor="w")
        txt = tk.Text(t, width=60, height=12, font=("Consolas", 10))
        txt.insert("1.0", _dict_to_lines(cfg.get(key, DEFAULT_ROUTINES if key == "routines" else {})))
        txt.pack(pady=4)
        texts[key] = txt

    status = tk.Label(win, text="", bg=BG, fg=ACCENT)
    status.pack()

    def save():
        g = {k: v.get() for k, v in fields.items()}
        try:
            with open(CONFIG, encoding="utf-8-sig") as f:
                new = json.load(f)                 # what changed while this window was open stays (wiki downloads...)
            for k in ("name", "location", "model", "effort", "language", "whisper_model", "hotkey", "character", "code_folder",
                      "code_effort", "telegram_token", "summary_time", "local_url", "local_model", "local_key"):
                new[k] = g[k].strip()
            new["local_web"] = bool(g["local_web"])
            new["offer_wikis"] = bool(g["offer_wikis"])
            new["claude_pictures_only"] = bool(g["claude_pictures_only"])
            new["game_ai"] = game_modes.get(g["game_ai"], g["game_ai"] if g["game_ai"] in game_modes.values() else "auto")
            new["game_model"] = g["game_model"].strip()
            new["eyes_model"] = g["eyes_model"].strip()
            new["big_model"] = g["big_model"].strip()
            new["ui_language"] = next((c for c, n in i18n.LANGUAGES.items() if n == g["ui_language"]), "en")
            new["claude_daily_limit"] = max(0, int(float(g["claude_daily_limit"] or 0)))
            new["ai_backend"] = modes.get(g["ai_backend"], g["ai_backend"] if g["ai_backend"] in modes.values() else "claude")
            if new["telegram_token"] != cfg.get("telegram_token", "") or unpair.get():
                new.pop("telegram_chat", None)
                new.pop("telegram_code", None)
            if not re.match(r"^\d{1,2}:\d{2}$", new["summary_time"]):
                raise ValueError
            new["summary_time"] = "%02d:%s" % (int(new["summary_time"].split(":")[0]), new["summary_time"].split(":")[1])
            for k in ("daily_briefing", "hide_in_fullscreen", "use_whisper", "smart_comments", "roam_monitors",
                      "music_aware", "chime", "follow_up", "evening_summary", "moods", "toys", "sticky_notes"):
                new[k] = bool(g[k])
            new["smart_comment_minutes"] = float(g["smart_comment_minutes"])
            new["end_of_speech_pause"] = float(g["end_of_speech_pause"])
            for k in ("focus_minutes", "break_minutes"):
                new[k] = max(1, int(g[k]))
            new["watch_every_hours"] = max(1.0, float(g["watch_every_hours"]))
            new["follow_up_seconds"] = float(g["follow_up_seconds"])
            new["watch_screen"] = bool(g["watch_screen"])
            new["watch_where"] = g["watch_where"].strip() or "games"
            new["watch_min_minutes"] = max(1.0, float(g["watch_min_minutes"]))
            new["watch_max_minutes"] = max(new["watch_min_minutes"], float(g["watch_max_minutes"]))
            new["watch_per_hour"] = max(1, int(g["watch_per_hour"]))
            new["watch_hotkey"] = g["watch_hotkey"].strip()
            new["watch_never"] = [x.strip() for x in g["watch_never"].split(",") if x.strip()]
            new["watch_muted"] = [x.strip() for x in g["watch_muted"].split(",") if x.strip()]
            new["wake_sensitivity"] = g["wake_sensitivity"].strip() or "normal"
            new["routines"] = _lines_to_dict(texts["routines"].get("1.0", "end"))
            new["sleep_after_seconds"] = int(g["sleep_after_seconds"])
            new["sprite_height"] = int(g["sprite_height"])
            new["animation_fps"] = float(g["animation_fps"])
            new["wake_phrases"] = [p.strip().lower() for p in g["wake_phrases"].split(",") if p.strip()]
            new["wake_sounds_like"] = [p.strip().lower() for p in g["wake_sounds_like"].split(",") if p.strip()]
            new["voice"] = {"enabled": bool(g["voice_enabled"]), "name": VOICES.get(g["voice_name"], g["voice_name"]),
                            "pitch": g["voice_pitch"].strip(), "rate": g["voice_rate"].strip(),
                            "in_games": bool(g["voice_in_games"])}
            new["apps"] = _lines_to_dict(texts["apps"].get("1.0", "end"))
            new["reactions"] = _lines_to_dict(texts["reactions"].get("1.0", "end"))
        except ValueError:
            status.config(text="Sizes, speeds and times must be numbers!")
            return
        if new.get("character") != cfg.get("character"):        # a different character: their name & wake word
            import character as charpack
            c = charpack.Character(charpack.find(new["character"]))
            new["name"] = c.name
            if c.wake_words:
                new["wake_phrases"] = c.wake_words
                new["wake_sounds_like"] = c.sounds_like or c.wake_words
        storage.write_json(CONFIG, new)
        set_autostart(bool(g["_autostart"]))
        close()
        app.restart()

    btns = tk.Frame(win, bg=BG)
    btns.pack(pady=(0, 10))
    tk.Button(btns, text="Save & restart her", command=save, bg=ACCENT, fg="white", relief="flat",
              padx=14).pack(side="left", padx=5)
    tk.Button(btns, text="Cancel", command=close, relief="flat", padx=14).pack(side="left", padx=5)
