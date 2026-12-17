"""Shared X11 connection and helpers (python-xlib). Every call is guarded: no X server -> harmless defaults."""
import threading

_lock = threading.RLock()
_d = None
_atoms = {}


def display():
    global _d
    if _d is None:
        from Xlib import display as xd
        _d = xd.Display()
    return _d


def root():
    return display().screen().root


def atom(name):
    if name not in _atoms:
        _atoms[name] = display().intern_atom(name)
    return _atoms[name]


def win(wid):
    return display().create_resource_object("window", int(wid))


def prop(wid, name, default=None):
    from Xlib import X
    try:
        with _lock:
            w = root() if wid is None else win(wid)
            p = w.get_full_property(atom(name), X.AnyPropertyType)
        return p.value if p is not None else default
    except Exception:
        return default


def text_prop(wid, name):
    v = prop(wid, name)
    if v is None:
        return ""
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return str(v)


def client_message(wid, name, data, target=None):
    from Xlib import X
    from Xlib.protocol import event
    with _lock:
        data = (list(data) + [0] * 5)[:5]
        ev = event.ClientMessage(window=win(wid), client_type=atom(name), data=(32, data))
        r = root() if target is None else target
        r.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        display().flush()


def net_state(wid):
    v = prop(wid, "_NET_WM_STATE", []) or []
    names = set()
    for a in v:
        try:
            names.add(display().get_atom_name(a))
        except Exception:
            pass
    return names


def geometry(wid):
    """(left, top, right, bottom) on screen, including the window manager's frame."""
    try:
        with _lock:
            w = win(wid)
            g = w.get_geometry()
            pos = root().translate_coords(w, 0, 0)
        ext = prop(wid, "_NET_FRAME_EXTENTS", [0, 0, 0, 0]) or [0, 0, 0, 0]
        l, r, t, b = (list(ext) + [0, 0, 0, 0])[:4]
        return pos.x - l, pos.y - t, pos.x + g.width + r, pos.y + g.height + b
    except Exception:
        return None


def flush():
    try:
        display().flush()
    except Exception:
        pass
