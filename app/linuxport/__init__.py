"""Linux support.

The app was written against the Windows API (through ctypes). On Linux, install() puts small
stand-ins in place before the rest of the app is imported:

* ctypes.windll.user32 / kernel32 / ... answer the Windows calls the app makes using X11
  (python-xlib), /proc, PulseAudio (pactl), playerctl and loginctl - see win32.py;
* `winreg` reads Steam's ~/.steam/registry.vdf (the only registry data the app reads);
* `layered` (the see-through character window) and `volume` get Linux versions;
* os.startfile opens files and links with xdg-open.

Windows never imports this package, so the Windows app is unchanged.
"""
import os
import subprocess
import sys

LINUX = sys.platform.startswith("linux")
WAYLAND = bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
_done = False


def startfile(path, operation=None):
    subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def install():
    global _done
    if _done or sys.platform == "win32":
        return
    _done = True
    if WAYLAND and not os.environ.get("DISPLAY"):
        sys.stderr.write("No X11 display found. On Wayland the app needs XWayland (normally on by default).\n")
    import ctypes
    from . import win32, winreg_vdf, layered, volume
    ctypes.windll = win32.WinDLL()
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
    os.startfile = startfile
    sys.modules["winreg"] = winreg_vdf
    sys.modules["layered"] = layered
    sys.modules["volume"] = volume
