"""Pick and download local AI models through Ollama, with a progress bar. Also starts Ollama if needed."""
import json
import os
import shutil
import subprocess
import threading
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import ttk

from storage import log

BG, INK, MUTED, ACCENT, OK = "#fffaf5", "#3a2a22", "#8a7a70", "#c15f3c", "#3c7a32"
OLLAMA = "http://localhost:11434"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def _suggested():
    import hwscan
    return [(m[0], f"{m[1]:g} GB", m[4], m[5]) for m in hwscan.CATALOG]


SUGGESTED = _suggested()


def ollama_exe():
    p = shutil.which("ollama")
    if p:
        return p
    p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
    return p if os.path.exists(p) else None


def running():
    try:
        urllib.request.urlopen(OLLAMA + "/api/version", timeout=2)
        return True
    except Exception:
        return False


def _processes():
    """[(pid, parent pid, exe name)] of everything running (Windows)."""
    import ctypes
    import ctypes.wintypes as W

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                    ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = W.HANDLE
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    out, e = [], PE()
    e.dwSize = ctypes.sizeof(PE)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        out.append((e.th32ProcessID, e.th32ParentProcessID, e.szExeFile.lower()))
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return out


def _headless_servers():
    """Ollama servers started with no console at all (older versions of this app did that). Every time such a
    server loads a model, Windows opens a terminal window for each loader for a moment and steals focus."""
    if os.name != "nt":
        return []
    procs = _processes()
    names = {pid: name for pid, _, name in procs}
    has_console = {ppid for _, ppid, name in procs if name == "conhost.exe"}
    return [pid for pid, ppid, name in procs if name == "ollama.exe" and pid not in has_console
            and names.get(ppid) != "ollama app.exe"]        # the official tray app starts it properly


def _start_server(exe):
    # CREATE_NO_WINDOW gives Ollama a hidden console that its model loaders share. (DETACHED_PROCESS gave it
    # none, so each loader opened its own visible terminal window.)
    subprocess.Popen([exe, "serve"], creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def fix_flashing(wait=15):
    """Restart an Ollama server that would flash terminal windows, while no model is loaded. True if restarted."""
    bad = _headless_servers()
    exe = ollama_exe()
    if not bad or not exe:
        return False
    try:
        if json.loads(urllib.request.urlopen(OLLAMA + "/api/ps", timeout=3).read()).get("models"):
            return False                                       # busy right now; try again next start
    except Exception:
        return False
    for pid in bad:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    import time
    for _ in range(20):
        if not running():
            break
        time.sleep(0.25)
    log.info("Restarted Ollama without a console (was flashing terminal windows)")
    return ensure_running(wait)


def ensure_running(wait=15):
    """Start Ollama's server in the background if it's installed but not running. True if it's up."""
    if running():
        return True
    exe = ollama_exe()
    if not exe:
        return False
    try:
        _start_server(exe)
    except OSError as e:
        log.warning("Couldn't start Ollama: %r", e)
        return False
    import time
    for _ in range(wait * 2):
        time.sleep(0.5)
        if running():
            return True
    return False


def installed():
    try:
        d = json.loads(urllib.request.urlopen(OLLAMA + "/api/tags", timeout=5).read())
        return {m["name"]: m.get("size", 0) for m in d.get("models", [])}
    except Exception:
        return {}


def pull(model, progress):
    """Downloads a model. progress(fraction 0-1 or None, status text). Returns '' or an error."""
    body = json.dumps({"model": model, "stream": True}).encode()
    req = urllib.request.Request(OLLAMA + "/api/pull", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            for line in r:
                if not line.strip():
                    continue
                d = json.loads(line)
                if d.get("error"):
                    return d["error"]
                total, done = d.get("total"), d.get("completed")
                progress(done / total if total and done else None, d.get("status", ""))
        return ""
    except Exception as e:
        return str(e)


def open_picker(parent, on_pick=None):
    """on_pick(model_name) is called when the user chooses a model to use."""
    win = tk.Toplevel(parent)
    win.title("Local AI models")
    win.config(bg=BG)
    win.attributes("-topmost", True)
    head = tk.Label(win, text="Local AI models", bg=BG, fg=ACCENT, font=("Segoe UI", 14, "bold"))
    head.pack(anchor="w", padx=16, pady=(12, 0))
    note = tk.Label(win, text="", bg=BG, fg=MUTED, justify="left")
    note.pack(anchor="w", padx=16)
    body = tk.Frame(win, bg=BG)
    body.pack(fill="both", padx=16, pady=8)

    def build():
        for w in body.winfo_children():
            w.destroy()
        if not ollama_exe():
            note.config(text="These run on your own PC with Ollama (free). Install it first, then open this again.")
            tk.Button(body, text="Get Ollama (ollama.com)", relief="flat", bg=ACCENT, fg="white",
                      command=lambda: webbrowser.open("https://ollama.com/download")).pack(anchor="w")
            return
        note.config(text="Starting Ollama...")
        win.update()
        if not ensure_running():
            note.config(text="Ollama is installed but didn't start. Open it from the Start menu, then try again.")
            return
        have = installed()
        import hwscan
        try:
            pc = hwscan.scan()
            recs = hwscan.recommend(pc)
            note.config(text="Your PC: " + hwscan.describe(pc) + "\nEverything runs on your PC: private and free. "
                             "I picked the models that suit it.")
        except Exception:
            log.exception("PC scan failed")
            recs = [(m, "mixed", "") for m in hwscan.CATALOG]
            note.config(text="Everything runs on your PC: private and free. Bigger = smarter but slower.")
        known = [m[0] for m, *_ in recs]
        rows = [(m[0], f"{m[1]:g} GB", m[4], m[5], f, tag) for m, f, tag in recs] + \
               [(m, f"{have[m] / 1e9:.1f} GB", "", "", "gpu", "") for m in have if m not in known]
        for r, (model, size, label, desc, f, tag) in enumerate(rows):
            badge = {"best": "★ Best for your PC — ", "smarter": "Smarter but slower — "}.get(tag, "")
            if f == "mixed" and not tag:
                desc += " Slower here: part of it runs on the processor."
            elif f is None:
                desc = "Too big for this PC's memory."
            if model in hwscan.TESTED:
                desc += f" (Passed {hwscan.TESTED[model]} of my command tests.)"
            label = badge + label
            tk.Label(body, text=model, bg=BG, fg=INK, font=("Segoe UI", 10, "bold")).grid(row=2 * r, column=0, sticky="w")
            tk.Label(body, text=f"{label}  ·  {size}" if label else size, bg=BG,
                     fg=OK if tag == "best" else ACCENT if f else MUTED).grid(row=2 * r, column=1,
                                                                                               sticky="w", padx=8)
            if desc:
                tk.Label(body, text=desc, bg=BG, fg=MUTED).grid(row=2 * r + 1, column=0, columnspan=2, sticky="w",
                                                                pady=(0, 6))
            cell = tk.Frame(body, bg=BG)
            cell.grid(row=2 * r, column=2, rowspan=2, sticky="e", padx=(12, 0))
            if model in have:
                tk.Label(cell, text="✔ installed", bg=BG, fg=OK).pack(side="left", padx=4)
                tk.Button(cell, text="Use", relief="flat", bg=ACCENT, fg="white",
                          command=lambda m=model: (on_pick and on_pick(m), win.destroy())).pack(side="left")
            elif f is None:
                tk.Label(cell, text="too big", bg=BG, fg=MUTED).pack(side="left", padx=4)
            else:
                tk.Button(cell, text="Download", relief="flat",
                          command=lambda m=model, c=cell: download(m, c)).pack(side="left")

    def download(model, cell):
        for w in cell.winfo_children():
            w.destroy()
        bar = ttk.Progressbar(cell, length=140, maximum=1.0)
        bar.pack(side="left")
        lab = tk.Label(cell, text="starting...", bg=BG, fg=MUTED, width=16, anchor="w")
        lab.pack(side="left", padx=4)

        def prog(f, status):
            def show():
                if not bar.winfo_exists():
                    return
                if f is not None:
                    bar.config(value=f)
                    lab.config(text=f"{f * 100:.0f}%")
                else:
                    lab.config(text=status[:16])
            win.after(0, show)

        def work():
            err = pull(model, prog)
            win.after(0, lambda: (lab.winfo_exists() and lab.config(text="error: " + err[:30])) if err else build())
        threading.Thread(target=work, daemon=True).start()

    win.after(50, build)
    return win
