"""The welcome screen a new user sees once: Claude Code, a character, the basics and privacy choices."""
import json
import os
import sys
import subprocess
import tkinter as tk
from tkinter import ttk

import storage
from branding import APP_NAME

BG, ACCENT, INK, MUTED = "#fffaf5", "#c15f3c", "#3a2a22", "#8a7a70"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def set_icon(root):
    """The app icon on every window (instead of the Tk feather)."""
    for name in ("app.ico", "release_icon.ico"):
        p = os.path.join(storage.HERE, name)
        if os.path.exists(p):
            try:
                root.iconbitmap(default=p)
            except tk.TclError:
                pass
            return


def claude_status():
    """'missing', 'signed_out' or 'ok'."""
    from brain import find_claude
    exe = find_claude()
    if not exe:
        return "missing"
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
        txt = (r.stdout + r.stderr).lower()
        if r.returncode != 0 or "not logged in" in txt or "not signed in" in txt:
            return "signed_out"
    except Exception:
        pass
    return "ok"


def run(parent=None):
    """Shows the setup window and waits until it's closed. Saves into config.json."""
    with open(storage.CONFIG, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    import i18n
    own_root = parent is None
    result = {"maker": False}
    root = tk.Tk() if own_root else tk.Toplevel(parent)
    root.title(f"Welcome to {APP_NAME}")
    set_icon(root)
    root.config(bg=BG)
    root.resizable(False, False)
    root.attributes("-topmost", True)
    tk.Label(root, text=f"Welcome to {APP_NAME}! ✨", bg=BG, fg=ACCENT, font=("Segoe UI", 16, "bold")).pack(
        anchor="w", padx=20, pady=(16, 2))
    tk.Label(root, text="A little character that lives on your desktop, answers questions "
                        "and helps around your PC.\nA few quick choices and you're set (all of it can be "
                        "changed later in Settings).", bg=BG, fg=MUTED, justify="left").pack(anchor="w", padx=20)

    lrow = tk.Frame(root, bg=BG)
    lrow.pack(anchor="w", padx=20, pady=(8, 0))
    tk.Label(lrow, text="Language", bg=BG, fg=INK).pack(side="left")
    lang = ttk.Combobox(lrow, values=list(i18n.LANGUAGES.values()), state="readonly", width=14)
    lang.set(i18n.LANGUAGES[i18n.current])
    lang.pack(side="left", padx=6)

    def relang(_=None):
        code = next(c for c, n in i18n.LANGUAGES.items() if n == lang.get())
        cfg["ui_language"] = code
        storage.write_json(storage.CONFIG, cfg)
        result["relaunch"] = True       # the window is rebuilt in the new language
        root.destroy()
    lang.bind("<<ComboboxSelected>>", relang)

    # 1. brain: Claude Code, or a free model on this PC (set up in its own window right after this one)
    box = tk.LabelFrame(root, text=" 1. Her brain ", bg=BG, fg=INK, padx=12, pady=8)
    box.pack(fill="x", padx=20, pady=(12, 4))
    which = tk.StringVar(value="claude")
    for value, text in (("claude", "Claude: the smartest. Needs a Claude subscription (Pro/Max)."),
                        ("pc", "On this PC: free and private. I'll help you set it up right after this.")):
        tk.Radiobutton(box, text=text, variable=which, value=value, bg=BG, command=lambda: refresh()).pack(anchor="w")
    st = tk.Label(box, bg=BG, fg=INK, justify="left", wraplength=520)
    st.pack(anchor="w")
    btns = tk.Frame(box, bg=BG)
    btns.pack(anchor="w", pady=(6, 0))

    def show_terminal(cmd):
        if sys.platform == "win32":
            subprocess.Popen(["powershell", "-NoExit", "-Command", cmd], creationflags=subprocess.CREATE_NEW_CONSOLE)
        else:
            import pc
            cmd = cmd.replace("irm https://claude.ai/install.ps1 | iex", "curl -fsSL https://claude.ai/install.sh | bash")
            subprocess.Popen(pc.terminal_command(os.path.expanduser("~"), cmd.replace(";", " &&")))

    def refresh():
        if which.get() == "pc":
            for w in btns.winfo_children():
                w.destroy()
            st.config(text="It needs one free app (Ollama) and a download of about 3 GB. You can add Claude later.", fg=INK)
            return
        s = claude_status()
        for w in btns.winfo_children():
            w.destroy()
        if s == "ok":
            st.config(text="✔ Claude Code is installed and signed in. It uses your own Claude subscription.", fg="#3c7a32")
        elif s == "signed_out":
            st.config(text="Claude Code is installed but not signed in. Click below, sign in in the window "
                           "that opens, then press Check again.", fg=INK)
            tk.Button(btns, text="Sign in to Claude", relief="flat", bg=ACCENT, fg="white",
                      command=lambda: show_terminal("claude")).pack(side="left", padx=(0, 6))
        else:
            st.config(text="Claude Code isn't installed yet. It's Anthropic's free app that lets this use "
                           "your Claude subscription (Pro/Max). Click Install, wait for it to finish, then "
                           "sign in.", fg=INK)
            tk.Button(btns, text="Install Claude Code", relief="flat", bg=ACCENT, fg="white",
                      command=lambda: show_terminal("irm https://claude.ai/install.ps1 | iex; claude")).pack(
                side="left", padx=(0, 6))
        tk.Button(btns, text="Check again", relief="flat", command=refresh).pack(side="left")
    if claude_status() == "missing":
        which.set("pc")
    refresh()

    # 2. character
    import character as charpack
    packs = charpack.available()
    box = tk.LabelFrame(root, text=" 2. Your character ", bg=BG, fg=INK, padx=12, pady=8)
    box.pack(fill="x", padx=20, pady=4)
    choice = tk.StringVar(value=(cfg.get("character") or (packs[0][0] if packs else "")))
    row = tk.Frame(box, bg=BG)
    row.pack(anchor="w")
    tk.Label(row, text="Character:", bg=BG, fg=INK).pack(side="left")
    names = {f"{n} ({c})": c for c, n in packs}
    combo = ttk.Combobox(row, values=["(the simple built-in one)"] + list(names), state="readonly", width=32)
    combo.set(next((k for k, v in names.items() if v == choice.get()), "(the simple built-in one)"))
    combo.pack(side="left", padx=6)
    make_own = tk.BooleanVar(value=False)
    tk.Checkbutton(box, text="Open the character maker after setup (use your own pictures)", variable=make_own,
                   bg=BG).pack(anchor="w", pady=(4, 0))
    row2 = tk.Frame(box, bg=BG)
    row2.pack(anchor="w", pady=(6, 0))
    tk.Label(row2, text="Name:", bg=BG, fg=INK).pack(side="left")
    name = tk.Entry(row2, width=16)
    name.pack(side="left", padx=6)
    tk.Label(row2, text="Wake word:", bg=BG, fg=INK).pack(side="left", padx=(10, 0))
    wake = tk.Entry(row2, width=16)
    wake.pack(side="left", padx=6)

    def on_char(_=None):
        cid = names.get(combo.get(), "")
        c = charpack.Character(charpack.find(cid))
        name.delete(0, "end")
        name.insert(0, c.name if cid else "Buddy")
        wake.delete(0, "end")
        wake.insert(0, (c.wake_words or [f"hey {name.get().lower()}"])[0])
    combo.bind("<<ComboboxSelected>>", on_char)
    on_char()

    # 3. basics & privacy
    box = tk.LabelFrame(root, text=" 3. Basics & privacy ", bg=BG, fg=INK, padx=12, pady=8)
    box.pack(fill="x", padx=20, pady=4)
    row3 = tk.Frame(box, bg=BG)
    row3.pack(anchor="w")
    tk.Label(row3, text="Your city (for weather):", bg=BG, fg=INK).pack(side="left")
    city = tk.Entry(row3, width=26)
    city.pack(side="left", padx=6)
    city.insert(0, cfg.get("location", ""))
    listen = tk.BooleanVar(value=True)
    watch = tk.BooleanVar(value=False)
    start = tk.BooleanVar(value=True)
    tk.Checkbutton(box, text="Listen for the wake word (the microphone is processed on this PC; only what you "
                             "ask goes to her brain)", variable=listen, bg=BG).pack(anchor="w")
    tk.Checkbutton(box, text="Watch my screen while I play and react (with Claude as her brain, it gets a "
                             "screenshot now and then; never saved)", variable=watch, bg=BG).pack(anchor="w")
    tk.Checkbutton(box, text="Start when Windows starts" if sys.platform == "win32" else "Start when I log in", variable=start, bg=BG).pack(anchor="w")
    tk.Label(box, text="Anything that runs a program, closes apps or changes your PC always asks you first.",
             bg=BG, fg=MUTED).pack(anchor="w", pady=(4, 0))


    def done():
        cid = names.get(combo.get(), "")
        nm = name.get().strip() or "Buddy"
        wk = wake.get().strip().lower() or f"hey {nm.lower()}"
        cfg.update({"character": cid, "name": nm, "wake_phrases": [wk], "wake_sounds_like": [wk],
                    "location": city.get().strip(), "watch_screen": bool(watch.get())})
        if not listen.get():
            cfg["vosk_model"] = ""
        storage.write_json(storage.CONFIG, cfg)
        try:
            import settings
            settings.set_autostart(bool(start.get()))
        except Exception:
            storage.log.exception("Autostart setup failed")
        result["maker"] = bool(make_own.get())
        result["offline"] = which.get() == "pc"
        root.destroy()

    tk.Button(root, text="Let's go! →", command=done, relief="flat", bg=ACCENT, fg="white", padx=16, pady=4,
              font=("Segoe UI", 11, "bold")).pack(pady=14)
    root.protocol("WM_DELETE_WINDOW", done)
    if own_root:
        root.mainloop()
    else:
        root.wait_window()
    return result
