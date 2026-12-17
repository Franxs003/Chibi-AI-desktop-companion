"""A read-only stand-in for `winreg` on Linux.

The app only reads Steam's keys (HKCU\\Software\\Valve\\Steam ...). On Linux Steam keeps the same data
in ~/.steam/registry.vdf, so those reads work; anything else raises OSError like a missing key.
"""
import os
import re

HKEY_CURRENT_USER = "HKCU"
HKEY_LOCAL_MACHINE = "HKLM"
KEY_READ = 0x20019
REG_SZ, REG_DWORD = 1, 4
_FILES = ["~/.steam/registry.vdf", "~/.local/share/Steam/registry.vdf",
          "~/.var/app/com.valvesoftware.Steam/.steam/registry.vdf"]


def _parse(text):
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    stack, cur, key = [], {}, None
    for s, brace in tokens:
        if brace == "{":
            new = {}
            cur[key.lower()] = (key, new)
            stack.append(cur)
            cur, key = new, None
        elif brace == "}":
            cur = stack.pop() if stack else cur
        elif key is None:
            key = s
        else:
            cur[key.lower()] = (key, s)
            key = None
    return cur


def _root():
    for f in _FILES:
        p = os.path.expanduser(f)
        if os.path.exists(p):
            try:
                return _parse(open(p, encoding="utf-8", errors="replace").read())
            except OSError:
                pass
    return {}


class _Key:
    def __init__(self, node):
        self.node = node

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def Close(self):
        pass


def OpenKey(key, sub="", reserved=0, access=KEY_READ):
    if isinstance(key, _Key):
        node = key.node
        parts = []
    else:
        node = _root().get("registry", (None, {}))[1]
        parts = [key]
    parts += [p for p in re.split(r"[\\/]+", sub or "") if p]
    for p in parts:
        nxt = node.get(p.lower()) if isinstance(node, dict) else None
        if not nxt or not isinstance(nxt[1], dict):
            raise FileNotFoundError(2, "The system cannot find the file specified")
        node = nxt[1]
    return _Key(node)


def CloseKey(k):
    pass


def QueryValueEx(k, name):
    v = k.node.get(name.lower())
    if not v or isinstance(v[1], dict):
        raise FileNotFoundError(2, "The system cannot find the file specified")
    s = v[1].replace("\\\\", "\\")
    return (int(s), REG_DWORD) if re.fullmatch(r"-?\d+", s) else (s, REG_SZ)


def EnumKey(k, i):
    subs = [orig for orig, val in k.node.values() if isinstance(val, dict)]
    if i >= len(subs):
        raise OSError(259, "No more data is available")
    return subs[i]
