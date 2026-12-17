"""Where the app keeps its files, safe JSON writing, and the error log.

Installed (a built .exe): the program's files stay where it was installed, and everything personal
(settings, memory, characters you make, downloaded voice models) goes to %LOCALAPPDATA%\\<APP_ID>.
Run from source: everything stays next to the code, like before.
"""
import json
import logging
import logging.handlers
import os
import shutil
import sys
import threading

from branding import APP_ID

FROZEN = bool(getattr(sys, "frozen", False))
# program files (pictures, models that ship with it)
HERE = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)) if FROZEN else os.path.dirname(os.path.abspath(__file__))
if os.environ.get("COMPANION_DATA"):     # tests point this somewhere else
    DATA = os.environ["COMPANION_DATA"]
elif FROZEN and sys.platform != "win32":           # Linux AppImage: ~/.local/share/<APP_ID>
    DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), APP_ID)
elif FROZEN:
    DATA = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_ID)
else:
    DATA = HERE
os.makedirs(DATA, exist_ok=True)
CONFIG = os.path.join(DATA, "config.json")
LOG = os.path.join(DATA, "companion.log")
log = logging.getLogger("companion")


def first_run():
    """True (and a starting config is put in place) when there are no settings yet."""
    if os.path.exists(CONFIG):
        return False
    src = os.path.join(HERE, "default_config.json")
    if os.path.exists(src):
        shutil.copy(src, CONFIG)
    else:
        write_json(CONFIG, {})
    return True


def launch_command(*args):
    """How to start the app again (restart, autostart, shortcuts)."""
    if os.environ.get("APPIMAGE"):                    # Linux AppImage: the .AppImage file itself
        return [os.environ["APPIMAGE"], *args]
    if FROZEN:
        return [sys.executable, *args]
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return [pyw if os.path.exists(pyw) else sys.executable, os.path.join(HERE, "nova.py"), *args]


def path(name):
    return os.path.join(DATA, name)


def load(name, default):
    try:
        with open(path(name), encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        log.warning("Couldn't read %s: %s", name, e)
        try:      # keep the damaged file instead of overwriting it later
            os.replace(path(name), path(name) + ".broken")
        except OSError:
            pass
        return default


def write_json(full_path, data):
    """Write to a temp file first, so a crash or power cut can't leave half a file."""
    tmp = full_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, full_path)


def save(name, data):
    try:
        write_json(path(name), data)
    except OSError as e:
        log.warning("Couldn't save %s: %s", name, e)


class _ToLog:
    """Stands in for the console when she runs without one."""
    encoding = "utf-8"

    def __init__(self, level):
        self.level = level

    def write(self, s):
        if s.strip():
            log.log(self.level, s.rstrip())
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


def setup_logging():
    h = logging.handlers.RotatingFileHandler(LOG, maxBytes=300_000, backupCount=1, encoding="utf-8", delay=True)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False
    sys.excepthook = lambda t, v, tb: log.error("Crash", exc_info=(t, v, tb))
    threading.excepthook = lambda a: log.error(
        "Error in background thread %s", a.thread.name if a.thread else "?",
        exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    if sys.stdout is None:
        sys.stdout = _ToLog(logging.INFO)
    if sys.stderr is None:
        sys.stderr = _ToLog(logging.WARNING)
