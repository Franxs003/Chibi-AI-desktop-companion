"""The Windows calls the app makes, answered on Linux.

Each Windows DLL (user32, kernel32, ...) is an object whose attributes are functions with the Windows
names. Pointer arguments arrive as ctypes.byref(...) objects; `_out()` gets the structure behind them
so it can be filled in the same way Windows would. Calls that have no Linux meaning return 0, which the
app already treats as "nothing there".
"""
import ctypes
import fcntl
import glob
import os
import shutil
import subprocess
import tempfile
import time

from . import x11

_logged = set()


def _out(arg):
    """The ctypes object behind a byref() / pointer argument (or the object itself)."""
    return getattr(arg, "_obj", arg)


def _v(x):
    """A plain int from an int, c_void_p, or None."""
    if x is None:
        return 0
    return int(getattr(x, "value", x) or 0)


class _Fn:
    """A callable that tolerates `.argtypes` / `.restype` being set like a ctypes function."""
    def __init__(self, f):
        self.f = f
        self.argtypes = self.restype = self.errcheck = None

    def __call__(self, *a):
        return self.f(*a)


class _Dll:
    def __init__(self, name):
        self._name = name
        self._fns = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        fns = self.__dict__["_fns"]
        if name not in fns:
            impl = getattr(self, "_" + name, None)
            if impl is None:
                def impl(*a, _n=f"{self._name}.{name}"):
                    if _n not in _logged:
                        _logged.add(_n)
                        import logging
                        logging.getLogger("companion").debug("Linux: %s has no Linux version (ignored)", _n)
                    return 0
            fns[name] = _Fn(impl)
        return fns[name]


# ---------------------------------------------------------------- monitors
def _monitors():
    """[(full rect, work rect)] from RandR, cut down by the desktop's work area (panels, docks)."""
    mons = []
    try:
        with x11._lock:
            r = x11.display().xrandr_get_monitors(x11.root(), is_active=True)
        for m in r.monitors:
            mons.append((m.x, m.y, m.x + m.width_in_pixels, m.y + m.height_in_pixels))
    except Exception:
        pass
    if not mons:
        try:
            s = x11.display().screen()
            mons = [(0, 0, s.width_in_pixels, s.height_in_pixels)]
        except Exception:
            mons = [(0, 0, 1920, 1080)]
    wa = x11.prop(None, "_NET_WORKAREA")
    out = []
    for m in mons:
        work = m
        if wa and len(wa) >= 4:
            l, t, w, h = wa[:4]
            cut = (max(m[0], l), max(m[1], t), min(m[2], l + w), min(m[3], t + h))
            if cut[2] > cut[0] and cut[3] > cut[1]:
                work = cut
        out.append((m, work))
    return out


def _fill_rect(r, rc):
    r.left, r.top, r.right, r.bottom = (int(v) for v in rc)


# ---------------------------------------------------------------- keys
VK_KEYSYMS = {0x0D: "Return", 0x1B: "Escape", 0x08: "BackSpace", 0x09: "Tab", 0x20: "space",
              0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down", 0x2E: "Delete",
              0x10: "Shift_L", 0x11: "Control_L", 0x5B: "Super_L"}
MEDIA = {0xAD: ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
         0xAE: ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-2%"],
         0xAF: ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+2%"],
         0xB0: ["playerctl", "next"], 0xB1: ["playerctl", "previous"],
         0xB2: ["playerctl", "stop"], 0xB3: ["playerctl", "play-pause"]}
_down = set()


def _run(cmd):
    if shutil.which(cmd[0]):
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _keycode(vk):
    from Xlib import XK
    name = VK_KEYSYMS.get(vk)
    if name is None and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
        name = chr(vk).lower()
    if name is None:
        return 0
    return x11.display().keysym_to_keycode(XK.string_to_keysym(name))


def _fake_key(vk, up):
    try:
        from Xlib import X
        from Xlib.ext import xtest
        code = _keycode(vk)
        if code:
            with x11._lock:
                xtest.fake_input(x11.display(), X.KeyRelease if up else X.KeyPress, code)
                x11.flush()
    except Exception:
        pass


# ---------------------------------------------------------------- windows
def _show_desktop():
    x11.client_message(x11.root().id, "_NET_SHOWING_DESKTOP", [1])


def _activate(h):
    x11.client_message(h, "_NET_ACTIVE_WINDOW", [2, 0, 0])


def _set_state(h, add, *names):
    atoms = [x11.atom(n) for n in names] + [0, 0]
    x11.client_message(h, "_NET_WM_STATE", [1 if add else 0, atoms[0], atoms[1], 2])


class User32(_Dll):
    def __init__(self):
        super().__init__("user32")
        self.mons = []

    # windows
    def _GetForegroundWindow(self):
        v = x11.prop(None, "_NET_ACTIVE_WINDOW")
        return int(v[0]) if v else 0

    def _EnumWindows(self, cb, lparam):
        ids = x11.prop(None, "_NET_CLIENT_LIST_STACKING") or x11.prop(None, "_NET_CLIENT_LIST") or []
        for wid in reversed(list(ids)):           # top of the stack first, like Windows
            if not cb(int(wid), lparam):
                break
        return 1

    def _IsWindow(self, h):
        h = _v(h)
        if not h:
            return 0
        try:
            with x11._lock:
                x11.win(h).get_geometry()
            return 1
        except Exception:
            return 0

    def _IsWindowVisible(self, h):
        try:
            from Xlib import X
            with x11._lock:
                return int(x11.win(_v(h)).get_attributes().map_state == X.IsViewable)
        except Exception:
            return 0

    def _IsIconic(self, h):
        return int("_NET_WM_STATE_HIDDEN" in x11.net_state(_v(h)))

    def _IsZoomed(self, h):
        s = x11.net_state(_v(h))
        return int({"_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ"} <= s)

    def _GetWindowRect(self, h, pr):
        rc = x11.geometry(_v(h))
        if not rc:
            return 0
        _fill_rect(_out(pr), rc)
        return 1

    def _GetWindowTextLengthW(self, h):
        return len(self._title(_v(h)))

    def _title(self, h):
        return x11.text_prop(h, "_NET_WM_NAME") or x11.text_prop(h, "WM_NAME")

    def _GetWindowTextW(self, h, buf, n):
        _out(buf).value = self._title(_v(h))[: max(0, n - 1)]
        return len(_out(buf).value)

    def _GetClassNameW(self, h, buf, n):
        cls = x11.text_prop(_v(h), "WM_CLASS").split("\0")
        _out(buf).value = (cls[1] if len(cls) > 1 and cls[1] else cls[0])[: max(0, n - 1)]
        return len(_out(buf).value)

    def _GetWindowThreadProcessId(self, h, ppid):
        v = x11.prop(_v(h), "_NET_WM_PID")
        pid = int(v[0]) if v else 0
        if ppid is not None:
            _out(ppid).value = pid
        return pid

    def _GetWindow(self, h, cmd):
        if cmd == 4:                                       # GW_OWNER: dialogs belong to another window
            v = x11.prop(_v(h), "WM_TRANSIENT_FOR")
            return int(v[0]) if v else 0
        return 0

    def _GetParent(self, h):
        try:
            with x11._lock:
                p = x11.win(_v(h)).query_tree().parent
            return 0 if p.id == x11.root().id else p.id
        except Exception:
            return 0

    def _GetWindowLongW(self, h, idx):
        h = _v(h)
        if idx == -16:                                     # GWL_STYLE: has a title bar?
            ext = x11.prop(h, "_NET_FRAME_EXTENTS")
            full = "_NET_WM_STATE_FULLSCREEN" in x11.net_state(h)
            return 0 if full or not ext or not ext[2] else 0x00C00000
        if idx == -20:                                     # GWL_EXSTYLE: tool window?
            t = x11.prop(h, "_NET_WM_WINDOW_TYPE") or []
            normal = x11.atom("_NET_WM_WINDOW_TYPE_NORMAL")
            return 0 if (not t or normal in t) else 0x80
        return 0

    _GetWindowLongPtrW = _GetWindowLongW

    def _SetWindowLongPtrW(self, h, idx, value):
        if idx == -20 and value & 0x20:                    # WS_EX_TRANSPARENT: clicks pass through
            from . import layered
            layered.click_through(_v(h))
        return 0

    def _ShowWindow(self, h, cmd):
        h = _v(h)
        if cmd in (6, 2, 7):                               # minimize
            x11.client_message(h, "WM_CHANGE_STATE", [3])
        elif cmd == 3:
            _set_state(h, True, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")
        elif cmd == 9:
            _set_state(h, False, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")
            _activate(h)
        elif cmd in (5, 1):
            _activate(h)
        return 1

    def _SetForegroundWindow(self, h):
        _activate(_v(h))
        return 1

    _BringWindowToTop = _SetForegroundWindow

    def _SetWindowPos(self, h, after, x, y, cx, cy, flags):
        h, after = _v(h), _v(after)
        try:
            from Xlib import X
            with x11._lock:
                w = x11.win(h)
                if after in (-1, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF) or flags & 0x0003 == 0x0003:
                    w.configure(stack_mode=X.Above)        # keep on top
                if not flags & 0x0001 or not flags & 0x0002:
                    ext = x11.prop(h, "_NET_FRAME_EXTENTS", [0, 0, 0, 0]) or [0, 0, 0, 0]
                    kw = {}
                    if not flags & 0x0002:                 # move (Windows rects include the frame)
                        kw.update(x=int(x), y=int(y))
                    if not flags & 0x0001:
                        kw.update(width=max(1, int(cx) - ext[0] - ext[1]), height=max(1, int(cy) - ext[2] - ext[3]))
                    w.configure(**kw)
                x11.flush()
            return 1
        except Exception:
            return 0

    # monitors and input
    def _EnumDisplayMonitors(self, hdc, clip, cb, lparam):
        self.mons = _monitors()
        for i in range(len(self.mons)):
            if not cb(i + 1, None, None, lparam):
                break
        return 1

    def _GetMonitorInfoW(self, hmon, pmi):
        if not self.mons:
            self.mons = _monitors()
        i = _v(hmon) - 1
        if not 0 <= i < len(self.mons):
            return 0
        mi = _out(pmi)
        _fill_rect(mi.rcMonitor, self.mons[i][0])
        _fill_rect(mi.rcWork, self.mons[i][1])
        mi.dwFlags = 1 if i == 0 else 0
        return 1

    def _MonitorFromWindow(self, h, flags):
        self.mons = _monitors()
        rc = x11.geometry(_v(h))
        if not rc:
            return 1
        cx, cy = (rc[0] + rc[2]) / 2, (rc[1] + rc[3]) / 2

        def dist(m):
            l, t, r, b = m[0]
            return max(l - cx, 0, cx - r) ** 2 + max(t - cy, 0, cy - b) ** 2
        return 1 + min(range(len(self.mons)), key=lambda i: dist(self.mons[i]))

    def _SystemParametersInfoW(self, action, ui, pv, flags):
        if action == 0x30:                                 # SPI_GETWORKAREA (main monitor)
            _fill_rect(_out(pv), _monitors()[0][1])
            return 1
        return 0

    def _GetCursorPos(self, pp):
        try:
            with x11._lock:
                q = x11.root().query_pointer()
            p = _out(pp)
            p.x, p.y = q.root_x, q.root_y
            return 1
        except Exception:
            return 0

    def _SetCursorPos(self, x, y):
        try:
            with x11._lock:
                x11.root().warp_pointer(int(x), int(y))
                x11.flush()
            return 1
        except Exception:
            return 0

    def _mouse_event(self, flags, dx, dy, data, extra):
        try:
            from Xlib import X
            from Xlib.ext import xtest
            ev = {0x2: (X.ButtonPress, 1), 0x4: (X.ButtonRelease, 1),
                  0x8: (X.ButtonPress, 3), 0x10: (X.ButtonRelease, 3)}.get(flags)
            if ev:
                with x11._lock:
                    xtest.fake_input(x11.display(), ev[0], ev[1])
                    x11.flush()
        except Exception:
            pass
        return 0

    def _GetAsyncKeyState(self, vk):
        try:
            code = _keycode(vk)
            with x11._lock:
                keys = x11.display().query_keymap()
            return 0x8000 if code and keys[code // 8] & (1 << (code % 8)) else 0
        except Exception:
            return 0

    def _keybd_event(self, vk, scan, flags, extra):
        up = bool(flags & 2)
        if vk in MEDIA:
            if not up:
                _run(MEDIA[vk])
            return 0
        if vk == 0x12:                                     # Alt taps only matter on Windows
            return 0
        if vk == 0x5B:                                     # Win key: only used for Win+D
            (_down.discard if up else _down.add)(vk)
            return 0
        if vk == 0x44 and 0x5B in _down:
            if not up:
                _show_desktop()
            return 0
        _fake_key(vk, up)
        return 0

    def _GetLastInputInfo(self, plii):
        try:
            with x11._lock:
                idle = x11.display().screensaver_query_info(x11.root()).idle
        except Exception:
            idle = 0
        _out(plii).dwTime = (_tick() - int(idle)) & 0xFFFFFFFF
        return 1

    def _GetClipboardSequenceNumber(self):
        return 0                                           # clipboard watching is Windows-only for now

    def _LockWorkStation(self):
        for cmd in (["loginctl", "lock-session"], ["xdg-screensaver", "lock"]):
            if shutil.which(cmd[0]):
                subprocess.Popen(cmd)
                return 1
        return 0

    def _MessageBoxW(self, h, text, title, flags):
        import sys
        print(f"{title}: {text}", file=sys.stderr)
        try:
            import tkinter as tk
            from tkinter import messagebox
            r = tk.Tk()
            r.withdraw()
            (messagebox.showerror if flags & 0x10 else messagebox.showinfo)(title, text, parent=r)
            r.destroy()
        except Exception:
            print(f"{title}: {text}")
        return 1


def _tick():
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class Kernel32(_Dll):
    def __init__(self):
        super().__init__("kernel32")
        self.handles = {}
        self.last_error = 0

    def _GetTickCount(self):
        return _tick()

    def _GetTickCount64(self):
        try:
            return int(float(open("/proc/uptime").read().split()[0]) * 1000)
        except OSError:
            return int(time.monotonic() * 1000)

    def _GetCurrentThreadId(self):
        return os.getpid()

    def _AttachThreadInput(self, *a):
        return 1

    def _OpenProcess(self, access, inherit, pid):
        return int(pid) + 1 if pid else 0             # handle = pid + 1 (never 0)

    def _QueryFullProcessImageNameW(self, h, flags, buf, psize):
        pid = _v(h) - 1
        try:
            path = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            try:
                path = open(f"/proc/{pid}/comm").read().strip()
            except OSError:
                return 0
        _out(buf).value = path
        return 1

    def _CloseHandle(self, h):
        f = self.handles.pop(_v(h), None)
        if f:
            f.close()
        return 1

    def _CreateMutexW(self, attrs, owner, name):
        """One-instance lock: a file lock in the user's runtime folder."""
        folder = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
        f = open(os.path.join(folder, f"{name}.lock"), "w")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.last_error = 0
        except OSError:
            self.last_error = 183                          # ERROR_ALREADY_EXISTS
        h = f.fileno() + 1000
        self.handles[h] = f
        return h

    def _GetLastError(self):
        return self.last_error

    def _GlobalMemoryStatusEx(self, pm):
        info = {}
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
        m = _out(pm)
        m.ullTotalPhys = info.get("MemTotal", 0)
        m.ullAvailPhys = info.get("MemAvailable", info.get("MemFree", 0))
        m.dwMemoryLoad = int(100 - m.ullAvailPhys * 100 / max(1, m.ullTotalPhys))
        return 1

    def _GetSystemTimes(self, pidle, pkern, puser):
        v = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        user, nice, system, idle, iowait, irq, softirq = (v + [0] * 7)[:7]
        idle_t = idle + iowait
        for p, val in ((pidle, idle_t), (pkern, system + irq + softirq + idle_t), (puser, user + nice)):
            ft = _out(p)
            ft.dwHighDateTime, ft.dwLowDateTime = val >> 32, val & 0xFFFFFFFF
        return 1

    def _GetSystemPowerStatus(self, ps):
        s = _out(ps)
        bats = glob.glob("/sys/class/power_supply/BAT*")
        if not bats:
            s.BatteryFlag, s.BatteryLifePercent = 128, 255
            return 1
        try:
            s.BatteryLifePercent = int(open(os.path.join(bats[0], "capacity")).read())
            status = open(os.path.join(bats[0], "status")).read().strip()
            s.ACLineStatus = 0 if status == "Discharging" else 1
            s.BatteryFlag = 0
        except (OSError, ValueError):
            s.BatteryFlag = 128
        return 1

    def _GetUserDefaultUILanguage(self):
        return 0


class WinMM(_Dll):
    """mciSendStringW, enough for speech.py: open / play ... wait / stop / close an mp3."""
    PLAYERS = (["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"], ["mpg123", "-q"], ["mpv", "--no-video",
               "--really-quiet"], ["paplay"])

    def __init__(self):
        super().__init__("winmm")
        self.files, self.procs = {}, {}

    def _mciSendStringW(self, cmd, buf, n, cb):
        import re
        m = re.match(r'open "(.+?)" .*alias (\S+)', cmd)
        if m:
            self.files[m.group(2)] = m.group(1)
            return 0
        m = re.match(r"(play|stop|close) (\S+)( wait)?", cmd)
        if not m:
            return 0
        op, alias, wait = m.groups()
        if op == "play" and alias in self.files:
            for p in self.PLAYERS:
                if shutil.which(p[0]):
                    proc = subprocess.Popen(p + [self.files[alias]], stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL)
                    self.procs[alias] = proc
                    if wait:
                        proc.wait()
                    break
        elif op in ("stop", "close"):
            proc = self.procs.pop(alias, None)
            if proc and proc.poll() is None:
                proc.terminate()
            if op == "close":
                self.files.pop(alias, None)
        return 0


class WinDLL:
    def __init__(self):
        self.user32 = User32()
        self.kernel32 = Kernel32()
        self.winmm = WinMM()
        self.gdi32 = _Dll("gdi32")
        self.dwmapi = _Dll("dwmapi")
        self.shcore = _Dll("shcore")
        self.ole32 = _Dll("ole32")
        self.shell32 = _Dll("shell32")

    def __getattr__(self, name):
        d = _Dll(name)
        setattr(self, name, d)
        return d
