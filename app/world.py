"""Reading what's happening on the PC: windows, foreground app, cursor, battery, CPU."""
import ctypes
import ctypes.wintypes as wt
import os

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
user32.IsWindow.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.IsZoomed.argtypes = [ctypes.c_void_p]
user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_wchar_p,
                                                ctypes.POINTER(wt.DWORD)]

user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, wt.DWORD]
user32.MonitorFromWindow.restype = ctypes.c_void_p
user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def _info(hmon):
    mi = _MonitorInfo()
    mi.cbSize = ctypes.sizeof(mi)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    f = lambda r: (r.left, r.top, r.right, r.bottom)
    return f(mi.rcMonitor), f(mi.rcWork)


def monitors():
    """[(full rect, rect without the taskbar), ...]"""
    out = []
    Proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hmon, *_):
        i = _info(hmon)
        if i:
            out.append(i)
        return True
    user32.EnumDisplayMonitors(None, None, Proc(cb), 0)
    return out


def monitor_of(hwnd):
    """Full rect of the monitor a window is on."""
    i = _info(user32.MonitorFromWindow(hwnd, 2))
    return i[0] if i else None


def nearest(mons, x, y):
    """The monitor containing (x, y), or the closest one."""
    def dist(m):
        l, t, r, b = m[0]
        dx = max(l - x, 0, x - (r - 1))
        dy = max(t - y, 0, y - (b - 1))
        return dx * dx + dy * dy
    return min(mons, key=dist)


def walk_span(mons, cur):
    """How far left/right she can walk from this monitor, crossing onto neighbours."""
    l, r = cur[1][0], cur[1][2]
    cl, ct, cr, cb_ = cur[0]
    grown = True
    while grown:
        grown = False
        for (ml, mt, mr, mb), (wl, _, wr, wb) in mons:
            if not mt < cur[1][3] <= mb + 400 or mb < ct:      # not beside the current one
                continue
            if abs(mr - cl) <= 2:
                cl, l, grown = ml, wl, True
            elif abs(ml - cr) <= 2:
                cr, r, grown = mr, wr, True
    return l, r


IGNORE_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                  "Windows.UI.Core.CoreWindow", "TkTopLevel", "#32768"}


def rect(hwnd):
    r = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right, r.bottom


def title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def cloaked(hwnd):
    v = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 14, ctypes.byref(v), ctypes.sizeof(v))
    return v.value != 0


def usable(hwnd):
    """Still a visible, normal, on-screen window she could stand on?"""
    return bool(hwnd and user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd)
                and not user32.IsIconic(hwnd) and not user32.IsZoomed(hwnd) and not cloaked(hwnd))


def perch_candidates(own, area):
    """Visible normal windows whose top edge is a good place to sit."""
    out = []
    l, t, r, b = area
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(hwnd, _):
        if hwnd in own or not usable(hwnd) or class_name(hwnd) in IGNORE_CLASSES or not title(hwnd):
            return True
        rc = rect(hwnd)
        if rc and rc[2] - rc[0] > 350 and rc[3] - rc[1] > 200 and t + 200 < rc[1] < b - 150 \
                and rc[0] > l - 50 and rc[2] < r + 50:
            out.append(hwnd)
        return True
    user32.EnumWindows(EnumProc(cb), 0)
    return out


def foreground_exe():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "", None
    return exe_of(hwnd), hwnd


def exe_of(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    buf = ctypes.create_unicode_buffer(520)
    size = wt.DWORD(520)
    ok = kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
    kernel32.CloseHandle(h)
    return os.path.basename(buf.value).lower() if ok else ""


def cursor():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


class _Power(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wt.DWORD), ("BatteryFullLifeTime", wt.DWORD)]


def battery():
    """(percent, on_battery) or None on desktops without a battery."""
    s = _Power()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(s)) or s.BatteryFlag & 128 or s.BatteryLifePercent > 100:
        return None
    return s.BatteryLifePercent, s.ACLineStatus == 0


class CPU:
    def __init__(self):
        self.prev = self._times()

    @staticmethod
    def _times():
        idle, kern, user = wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
        f = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return f(idle), f(kern), f(user)

    def usage(self):
        cur = self._times()
        di, dk, du = (c - p for c, p in zip(cur, self.prev))
        self.prev = cur
        total = dk + du
        return 0.0 if total <= 0 else max(0.0, min(100.0, (total - di) * 100.0 / total))
