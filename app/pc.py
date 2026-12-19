"""Jarvis-style PC control: windows, finding files, PC health, audio devices, typing, running projects."""
import ctypes
import ctypes.wintypes as wt
import datetime
import os
import re
import subprocess
import time

import world

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_uint]
user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MY_PID = os.getpid()

# what people call apps -> process names
ALIASES = {"vs code": "code", "vscode": "code", "visual studio code": "code", "visual studio": "devenv",
           "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "firefox": "firefox",
           "file explorer": "explorer", "explorer": "explorer", "files": "explorer", "netbeans": "netbeans64",
           "intellij": "idea64", "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
           "terminal": "windowsterminal", "spotify": "spotify", "discord": "discord", "steam": "steamwebhelper",
           "obs": "obs64", "notepad": "notepad", "task manager": "taskmgr"}
TERMINALS = {"cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "conhost.exe", "openconsole.exe",
             "wt.exe", "bash.exe", "wsl.exe", "mintty.exe", "putty.exe", "alacritty.exe", "wezterm-gui.exe",
             "gnome-terminal-server", "konsole", "xterm", "alacritty", "kitty", "xfce4-terminal", "tilix",
             "wezterm-gui", "foot", "terminator", "ptyxis"}


# ---------- windows ----------
def app_windows(own=()):
    """[(hwnd, title, exe)] of normal visible windows, top to bottom."""
    out = []
    Proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if hwnd in own or not user32.IsWindowVisible(hwnd) or world.cloaked(hwnd):
            return True
        t = world.title(hwnd)
        cls = world.class_name(hwnd)
        if not t or (cls in world.IGNORE_CLASSES and cls != "TkTopLevel") or user32.GetWindow(ctypes.c_void_p(hwnd), 4):
            return True        # owned popups / tool windows
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if pid.value == MY_PID:          # her own windows (chat, notes...)
            return True        # owned popups / tool windows
        if user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20) & 0x80:
            return True
        out.append((hwnd, t, world.exe_of(hwnd)))
        return True
    user32.EnumWindows(Proc(cb), 0)
    return out


def find_window(name, own=()):
    name = name.lower().strip()
    name = re.sub(r"^(the |my )", "", name)
    name = re.sub(r" (app|window|browser)$", "", name)
    proc = ALIASES.get(name, name).replace(" ", "")
    wins = app_windows(own)
    for h, t, exe in wins:                     # process name first: "discord" -> discord.exe
        if exe.rsplit(".", 1)[0] == proc:
            return h, t, exe
    for h, t, exe in wins:                     # then the title: "youtube" -> the YouTube tab's window
        if name in t.lower():
            return h, t, exe
    for h, t, exe in wins:
        if proc in exe:
            return h, t, exe
    return None


def focus(hwnd, wait=1.5):
    """Bring a window to the front, even from behind a fullscreen game. True if it worked."""
    hwnd = ctypes.c_void_p(hwnd).value
    if user32.IsIconic(ctypes.c_void_p(hwnd)):
        user32.ShowWindow(hwnd, 9)
    end = time.time() + wait
    tries = 0
    while True:
        if user32.GetForegroundWindow() == hwnd:
            return True
        if tries % 4 == 0:
            user32.keybd_event(0x12, 0, 0, 0)      # tapping Alt lets us bring another app to the front
            user32.keybd_event(0x12, 0, 2, 0)
            fg = user32.GetForegroundWindow()
            me = kernel32.GetCurrentThreadId()
            other = user32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None) if fg else 0
            if other and other != me:              # borrow the front window's input for a moment
                user32.AttachThreadInput(me, other, True)
            user32.BringWindowToTop(ctypes.c_void_p(hwnd))
            user32.SetForegroundWindow(hwnd)
            if other and other != me:
                user32.AttachThreadInput(me, other, False)
        tries += 1
        if time.time() > end:
            return user32.GetForegroundWindow() == hwnd
        time.sleep(0.05)


def press_enter():
    for up in (0, 2):
        user32.keybd_event(0x0D, 0, up, 0)
        time.sleep(0.02)


def monitors_left_to_right():
    return sorted(world.monitors(), key=lambda m: (m[0][0], m[0][1]))


def monitor_number(word):
    mons = monitors_left_to_right()
    word = str(word).lower()
    n = {"first": 1, "main": 1, "primary": 1, "left": 1, "second": 2, "other": 2, "right": len(mons),
         "third": 3, "1": 1, "2": 2, "3": 3}.get(word)
    if word == "main" or word == "primary":   # the one with the taskbar at (0, 0)
        for i, m in enumerate(mons):
            if m[0][0] == 0 and m[0][1] == 0:
                return i, mons
    if not n or n > len(mons):
        return None, mons
    return n - 1, mons


BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "librewolf", "zen", "arc")


def _key(vk):
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


def video_fullscreen(on=True, app="", own=()):
    """Full screen for the video you're watching (any monitor): a YouTube tab first, else the front browser
    or video player. YouTube gets its own 'f' key (video fills that monitor); other pages get F11."""
    wins = app_windows(own)
    pick = None
    if app:
        pick = find_window(app, own)
    if not pick:
        pick = next((w for w in wins if "youtube" in w[1].lower()), None)
    if not pick:
        fg = user32.GetForegroundWindow()
        pick = next((w for w in wins if w[0] == fg and w[2].rsplit(".", 1)[0] in BROWSERS + ("vlc", "mpc-hc64", "mpv")),
                    None) or next((w for w in wins if w[2].rsplit(".", 1)[0] in BROWSERS), None)
    if not pick:
        return "I can't find a video playing in a browser 🤔"
    hwnd, title, exe = pick
    if not focus(hwnd):
        return "I couldn't bring the video window to the front 😣"
    time.sleep(0.25)
    youtube = "youtube" in title.lower()
    if on and is_fullscreen(hwnd):
        return "It's already full screen! 📺"
    if not on:
        _key(0x1B)                                   # Esc leaves full screen in YouTube, F11, VLC and mpv alike
        time.sleep(0.4)
        if is_fullscreen(hwnd) and not youtube:
            _key(0x7A)                               # F11 page: F11 again
        return "Back to normal size~"
    if youtube or exe.rsplit(".", 1)[0] in ("vlc", "mpv"):
        _key(0x46)                                   # F: YouTube / VLC / mpv full screen toggle
    elif not on:
        _key(0x7A)                                   # F11 back
    else:
        _key(0x7A)                                   # F11: the page fills the screen
    return "Full screen! 📺" if on else "Back to normal size~"


def is_fullscreen(hwnd):
    r = ctypes.wintypes.RECT()
    if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
        return False
    mon = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)

    class MI(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("rc", ctypes.wintypes.RECT), ("work", ctypes.wintypes.RECT),
                    ("flags", ctypes.c_ulong)]
    mi = MI()
    mi.cb = ctypes.sizeof(MI)
    if not user32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
        return False
    covers = r.left <= mi.rc.left and r.top <= mi.rc.top and r.right >= mi.rc.right and r.bottom >= mi.rc.bottom
    # a maximised browser also covers the monitor (its edges even hang over by a few pixels): that isn't
    # full screen. True full screen fills the monitor exactly and the window isn't "maximised".
    style = user32.GetWindowLongW(ctypes.c_void_p(hwnd), -16)          # GWL_STYLE
    resizable = bool(style & 0x00040000)                                   # WS_THICKFRAME: normal/maximised frame
    # browsers drop the resizable frame in full screen (even if Windows still calls them "maximised")
    return covers and not resizable


def window_action(op, app, monitor=None, own=()):
    """op: move, left, right, maximize, minimize, restore, focus, minimize_others, show_desktop."""
    if op == "show_desktop":
        user32.keybd_event(0x5B, 0, 0, 0)       # Win+D
        user32.keybd_event(0x44, 0, 0, 0)
        user32.keybd_event(0x44, 0, 2, 0)
        user32.keybd_event(0x5B, 0, 2, 0)
        return "Here's your desktop!"
    if op in ("fullscreen", "fullscreen_off"):
        return video_fullscreen(op == "fullscreen", app, own)
    found = find_window(app, own) if app else None
    if not found:
        return f"I can't find a {app} window open." if app else "Which window?"
    hwnd, title, exe = found
    label = app.strip().title()
    if op == "minimize_others":
        n = 0
        for h, t, e in app_windows(own):
            if h != hwnd and not user32.IsIconic(ctypes.c_void_p(h)):
                user32.ShowWindow(h, 6)
                n += 1
        focus(hwnd)
        return f"Minimized {n} window{'s' if n != 1 else ''}, it's just you and {label} now~"
    if op == "minimize":
        user32.ShowWindow(hwnd, 6)
        return f"Minimized {label}!"
    if op in ("maximize", "restore", "focus"):
        user32.ShowWindow(hwnd, {"maximize": 3, "restore": 9}.get(op, 5))
        focus(hwnd)
        return {"maximize": f"Maximized {label}!", "restore": f"{label} is back!"}.get(op, f"Here's {label}!")
    rc = world.rect(hwnd)
    if not rc:
        return "That window is being shy, I couldn't move it."
    was_max = bool(user32.IsZoomed(ctypes.c_void_p(hwnd)))
    if op == "move":
        i, mons = monitor_number(monitor)
        if i is None:
            return f"You have {len(mons)} monitor{'s' if len(mons) != 1 else ''}, which one?"
        dst = mons[i][1]
        src = world.nearest(mons, (rc[0] + rc[2]) / 2, (rc[1] + rc[3]) / 2)[1]
        if was_max:
            user32.ShowWindow(hwnd, 9)
            rc = world.rect(hwnd) or rc
        w, h = min(rc[2] - rc[0], dst[2] - dst[0]), min(rc[3] - rc[1], dst[3] - dst[1])
        x = dst[0] + (rc[0] - src[0]) if src != dst else rc[0]
        y = dst[1] + (rc[1] - src[1]) if src != dst else rc[1]
        x, y = max(dst[0], min(dst[2] - w, x)), max(dst[1], min(dst[3] - h, y))
        user32.SetWindowPos(hwnd, None, x, y, w, h, 0x0004 | 0x0010)
        if was_max:
            user32.ShowWindow(hwnd, 3)
        focus(hwnd)
        return f"Moved {label} to monitor {i + 1}!"
    if op in ("left", "right"):
        mons = world.monitors()
        wa = world.nearest(mons, (rc[0] + rc[2]) / 2, (rc[1] + rc[3]) / 2)[1]
        half = (wa[2] - wa[0]) // 2
        user32.ShowWindow(hwnd, 9)
        user32.SetWindowPos(hwnd, None, wa[0] + (half if op == "right" else 0), wa[1], half, wa[3] - wa[1],
                            0x0004 | 0x0010)
        focus(hwnd)
        return f"Snapped {label} to the {op}!"
    return None


# ---------- files ----------
KINDS = {"pdf": (".pdf",), "image": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"),
         "photo": (".png", ".jpg", ".jpeg", ".webp", ".heic"), "picture": (".png", ".jpg", ".jpeg", ".webp", ".gif"),
         "screenshot": (".png", ".jpg"), "video": (".mp4", ".mkv", ".mov", ".webm", ".avi"),
         "zip": (".zip", ".rar", ".7z"), "song": (".mp3", ".flac", ".wav", ".m4a", ".ogg"),
         "music": (".mp3", ".flac", ".wav", ".m4a", ".ogg"),
         "document": (".pdf", ".doc", ".docx", ".odt", ".txt", ".rtf", ".ppt", ".pptx", ".xls", ".xlsx"),
         "word": (".doc", ".docx"), "excel": (".xls", ".xlsx", ".csv"), "presentation": (".ppt", ".pptx"),
         "java": (".java",), "python": (".py",), "code": (".java", ".py", ".js", ".ts", ".cs", ".cpp", ".c", ".html"),
         "installer": (".exe", ".msi"), "program": (".exe", ".msi")}
SKIP = {"node_modules", ".git", "appdata", "__pycache__", ".venv", "venv", "$recycle.bin", "build", "dist",
        "target", "bin", "obj", ".gradle", ".idea", "steamapps", "my games", "roms"}


def search_roots(extra=()):
    home = os.path.expanduser("~")
    roots = [os.path.join(home, d) for d in ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music",
                                             "OneDrive")]
    return [r for r in list(extra) + roots if os.path.isdir(r)]


def find_files(query="", kind="", newest=False, folder="", extra_roots=(), limit=15, max_seconds=5.0):
    """[(path, modified time, is_folder)] best matches first."""
    exts = KINDS.get(kind.lower().rstrip("s"), ()) if kind else ()
    words = [w for w in re.split(r"[\s_\-.]+", query.lower()) if w and w not in ("my", "the", "a", "file", "files")]
    roots = search_roots(extra_roots)
    if folder:
        roots = [r for r in roots if os.path.basename(r).lower().startswith(folder.lower().rstrip("s"))] or roots
    found, t0 = [], time.time()
    for root in roots:
        for dirpath, dirs, files in os.walk(root):
            if time.time() - t0 > max_seconds:
                break
            dirs[:] = [d for d in dirs if d.lower() not in SKIP and not d.startswith(".")]
            low = dirpath.lower()
            for name in ([] if exts else dirs) + files:
                n = name.lower()
                if exts and not n.endswith(exts):
                    continue
                hay = n if not words else os.path.join(low, n)
                if words and not all(w in hay for w in words):
                    continue
                p = os.path.join(dirpath, name)
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                score = sum(w in n for w in words) * 10 + (5 if words and " ".join(words) in n else 0)
                found.append((score, mt, p, name in dirs))
    if newest or not words:
        found.sort(key=lambda f: -f[1])
    else:
        found.sort(key=lambda f: (-f[0], -f[1]))
    return [(p, mt, isdir) for _, mt, p, isdir in found[:limit]]


def when(ts):
    d = datetime.datetime.fromtimestamp(ts)
    days = (datetime.date.today() - d.date()).days
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago" if days < 30 else f"{d:%b %d %Y}"


# ---------- PC health ----------
class _Mem(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory():
    m = _Mem()
    m.dwLength = ctypes.sizeof(m)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullTotalPhys / 2 ** 30, (m.ullTotalPhys - m.ullAvailPhys) / 2 ** 30


def disks():
    if os.name != "nt":
        import shutil
        out, seen = [], set()
        for d in ("/", os.path.expanduser("~")):
            try:
                u = shutil.disk_usage(d)
            except OSError:
                continue
            if (u.total, u.free) not in seen:
                seen.add((u.total, u.free))
                out.append(("~" if d != "/" else "/", u.free / 2 ** 30, u.total / 2 ** 30))
        return out
    out, mask = [], kernel32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            d = f"{chr(65 + i)}:\\"
            if kernel32.GetDriveTypeW(d) == 3:
                free, total = ctypes.c_ulonglong(), ctypes.c_ulonglong()
                if kernel32.GetDiskFreeSpaceExW(d, None, ctypes.byref(total), ctypes.byref(free)):
                    out.append((d[:2], free.value / 2 ** 30, total.value / 2 ** 30))
    return out


def gpu():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                           creationflags=NO_WINDOW)
        name, temp, util, used, total = [x.strip() for x in r.stdout.splitlines()[0].split(",")]
        return name, int(temp), int(util), int(used) / 1024, int(total) / 1024
    except Exception:
        return None


def top_processes(n=4):
    if os.name != "nt":
        try:
            r = subprocess.run(["ps", "-eo", "comm=,rss="], capture_output=True, text=True, timeout=10)
            sums = {}
            for line in r.stdout.splitlines():
                name, _, rss = line.strip().rpartition(" ")
                if rss.isdigit():
                    sums[name.strip()] = sums.get(name.strip(), 0) + int(rss) * 1024
            return sorted(((k, v / 2 ** 30) for k, v in sums.items()), key=lambda x: -x[1])[:n]
        except Exception:
            return []
    ps = ("Get-Process | Group-Object ProcessName | ForEach-Object { '{0}|{1}' -f $_.Name, "
          "(($_.Group | Measure-Object WorkingSet64 -Sum).Sum) } ")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15,
                           creationflags=NO_WINDOW)
        rows = [l.rsplit("|", 1) for l in r.stdout.splitlines() if "|" in l]
        rows = sorted(((name, int(b) / 2 ** 30) for name, b in rows if b.isdigit()), key=lambda x: -x[1])
        return [r for r in rows if r[0].lower() not in ("memory compression", "idle", "system")][:n]
    except Exception:
        return []


def health_report(cpu_percent):
    total, used = memory()
    lines = [f"CPU {cpu_percent:.0f}%, RAM {used:.1f} of {total:.0f} GB ({used / total * 100:.0f}%)"]
    g = gpu()
    if g:
        lines.append(f"GPU {g[1]}°C, {g[2]}% busy, {g[3]:.1f}/{g[4]:.0f} GB")
    for d, free, tot in disks():
        lines.append(f"{d} {free:.0f} GB free of {tot:.0f}" + (" ⚠️ almost full!" if free / tot < 0.1 else ""))
    up = kernel32.GetTickCount64() / 3.6e6
    lines.append(f"On for {up / 24:.0f} days" if up > 48 else f"On for {up:.0f} h")
    tops = top_processes()
    if tops:
        lines.append("Using the most RAM: " + ", ".join(f"{n} {gb:.1f} GB" for n, gb in tops))
    worry = []
    if used / total > 0.85:
        worry.append("your RAM is nearly full, closing some apps would help")
    if g and g[1] >= 85:
        worry.append("your GPU is running hot")
    if up > 24 * 7:
        worry.append("a restart might make things snappier")
    head = ("Your PC looks healthy! ✨" if not worry else "Your PC is okay, but " + " and ".join(worry) + ".")
    return head + "\n" + "\n".join(lines)


# ---------- typing ----------
class _KEYBD(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSE(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("ki", _KEYBD), ("mi", _MOUSE)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def type_text(text):
    """Types text into whatever window has focus. Never presses Enter."""
    text = re.sub(r"[\r\n]+", " ", text)
    if os.name != "nt":
        from pynput.keyboard import Controller
        Controller().type(text)
        return
    events = []
    for ch in text:
        for unit in [int.from_bytes(ch.encode("utf-16-le")[i:i + 2], "little") for i in range(0, len(ch.encode("utf-16-le")), 2)]:
            for up in (0, 2):
                events.append(_INPUT(1, _U(ki=_KEYBD(0, unit, 4 | up, 0, 0))))
    arr = (_INPUT * len(events))(*events)
    for i in range(0, len(events), 40):         # in small bursts so apps keep up
        user32.SendInput(min(40, len(events) - i), ctypes.byref(arr, i * ctypes.sizeof(_INPUT)), ctypes.sizeof(_INPUT))
        time.sleep(0.01)


def _clip_setup():
    k, u = kernel32, user32
    k.GlobalAlloc.restype, k.GlobalAlloc.argtypes = ctypes.c_void_p, [ctypes.c_uint, ctypes.c_size_t]
    k.GlobalLock.restype, k.GlobalLock.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [ctypes.c_void_p]
    u.GetClipboardData.restype, u.GetClipboardData.argtypes = ctypes.c_void_p, [ctypes.c_uint]
    u.SetClipboardData.restype, u.SetClipboardData.argtypes = ctypes.c_void_p, [ctypes.c_uint, ctypes.c_void_p]
    u.OpenClipboard.argtypes = [ctypes.c_void_p]


def _open_clip():
    for _ in range(25):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def get_clip_text():
    """The clipboard's text, or None (empty / not text / busy)."""
    _clip_setup()
    if not _open_clip():
        return None
    try:
        h = user32.GetClipboardData(13)                 # CF_UNICODETEXT
        p = kernel32.GlobalLock(h) if h else None
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def set_clip_text(text):
    _clip_setup()
    data = (text + "\0").encode("utf-16-le")
    if not _open_clip():
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x0002, len(data))     # GMEM_MOVEABLE
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(13, h):
            kernel32.GlobalFree(h)
            return False
        return True
    finally:
        user32.CloseClipboard()


OWN_CLIPS = {}      # text she put on the clipboard herself -> when


def paste_text(text, hwnd=None):
    """Puts the whole text in at once (clipboard + Ctrl+V), so a game taking the focus back can't split it
    or get half of it. Your clipboard is put back afterwards. False (nothing typed) if `hwnd` isn't in front."""
    text = re.sub(r"[\r\n]+", " ", text)
    if os.name != "nt":
        type_text(text)
        return True
    want = ctypes.c_void_p(hwnd).value if hwnd else None
    old = get_clip_text()
    OWN_CLIPS[text] = time.time()                       # so clipboard history doesn't save her own pastes
    if not set_clip_text(text):
        return False
    try:
        if want and user32.GetForegroundWindow() != want:
            return False
        for vk, up in ((0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)):      # Ctrl+V
            user32.keybd_event(vk, 0, up, 0)
        time.sleep(0.4)                                  # let the app read it before the old text comes back
        return True
    finally:
        if old is not None:
            set_clip_text(old)


def _sh(s):
    import shlex
    return shlex.quote(s)


# ---------- running a project ----------
def project_command(folder):
    """A PowerShell command that builds and runs the project, or None. Picks the newest program."""
    mains = []
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP and d not in ("out", "build", "nbproject", "test")]
        for f in files:
            p = os.path.join(dirpath, f)
            if f == "package.json" and dirpath == folder:
                return "npm install; npm start"
            if f.endswith(".csproj"):
                return f"dotnet run --project '{p}'"
            if f.endswith((".java", ".py")):
                try:
                    src = open(p, encoding="utf-8", errors="ignore").read(200_000)
                except OSError:
                    continue
                if f.endswith(".java") and re.search(r"public\s+static\s+void\s+main\s*\(", src):
                    pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", src, re.M)
                    mains.append((os.path.getmtime(p), "java", (pkg.group(1) + "." if pkg else "") + f[:-5]))
                elif f.endswith(".py") and ("__main__" in src or f == "main.py"):
                    mains.append((os.path.getmtime(p), "py", os.path.relpath(p, folder)))
    if not mains:
        return None
    _, kind, target = max(mains)
    if kind == "java":
        return ("$src = Get-ChildItem -Recurse -Filter *.java | Where-Object { $_.FullName -notmatch '\\\\test\\\\' } | "
                "ForEach-Object FullName; javac -encoding UTF-8 -d out $src; if ($?) { java -cp out " + target + " }")
    return f"python '{target}'"


def terminal_command(folder, inner):
    """Opens a visible PowerShell window in the folder running `inner` (you can type into the program).
    On Linux: the argument list for a terminal window running `inner` in bash."""
    if os.name != "nt":
        import shutil
        inner = inner.replace("python '", "python3 '")
        script = f"cd {_sh(folder)} && {inner}; exec bash"
        for term, flag in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("konsole", "-e"),
                           ("xfce4-terminal", "-x"), ("xterm", "-e")):
            if shutil.which(term):
                return [term, flag, "bash", "-c", script]
        return ["bash", "-c", script]
    q = inner.replace("'", "''")
    f = folder.replace("'", "''")
    return (f"Start-Process powershell -WorkingDirectory '{f}' -ArgumentList '-NoExit','-Command','{q}'")
