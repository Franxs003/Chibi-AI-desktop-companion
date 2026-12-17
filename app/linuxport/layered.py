"""The see-through character window on Linux (X11 / XWayland).

Windows draws per-pixel alpha with UpdateLayeredWindow. Tk on X11 can't do that, so each frame is
shown in a borderless window whose *shape* is cut to the picture's visible pixels (the X Shape
extension). Outside the shape the desktop shows through and clicks go to whatever is behind, as on
Windows. Soft edges become hard edges; nothing else changes for the app.
"""
import numpy as np
from PIL import Image, ImageTk

from . import x11

EDGE = 110                  # alpha above this counts as part of her
BACK = (46, 40, 38)         # colour half-transparent edge pixels are blended onto
_wins = {}                  # handle -> state


class _State:
    def __init__(self, top, label):
        self.top, self.label = top, label
        self.geo = None
        self.mask_key = None
        self.photo = None
        self.click_through = False


def make_layered(tk_root):
    import tkinter as tk
    tk_root.update_idletasks()
    try:
        tk_root.overrideredirect(True)
    except tk.TclError:
        pass
    label = tk.Label(tk_root, bd=0, highlightthickness=0, bg="#%02x%02x%02x" % BACK)
    label.place(x=0, y=0)
    for child in tk_root.winfo_children():          # her canvas sits underneath, unused on Linux
        if child is not label and isinstance(child, tk.Canvas):
            tk.Misc.lower(child, label)
    tk_root.update_idletasks()
    from .win32 import User32
    handle = User32()._GetParent(tk_root.winfo_id()) or tk_root.winfo_id()
    _wins[handle] = _State(tk_root, label)
    return handle


def _rects(mask):
    """Row runs of True pixels as X rectangles; equal runs on following rows are merged."""
    h, w = mask.shape
    padded = np.zeros((h, w + 2), dtype=np.int8)
    padded[:, 1:-1] = mask
    d = np.diff(padded, axis=1)
    out, open_ = [], {}
    for y in range(h):
        starts = np.nonzero(d[y] == 1)[0]
        ends = np.nonzero(d[y] == -1)[0]
        runs = set(zip(starts.tolist(), ends.tolist()))
        for run in list(open_):
            if run not in runs:
                y0 = open_.pop(run)
                out.append((run[0], y0, run[1] - run[0], y - y0))
        for run in runs:
            open_.setdefault(run, y)
    for run, y0 in open_.items():
        out.append((run[0], y0, run[1] - run[0], h - y0))
    return out


def _shape(handle, rects, kind):
    from Xlib.ext import shape
    with x11._lock:
        x11.win(handle).shape_rectangles(shape.SO.Set, kind, 0, 0, 0,
                                         [dict(x=x, y=y, width=w, height=h) for x, y, w, h in rects])
        x11.flush()


def click_through(handle):
    st = _wins.get(handle)
    if st:
        st.click_through = True
    try:
        from Xlib.ext import shape
        _shape(handle, [], shape.SK.Input)
    except Exception:
        pass


def blit(handle, img, x, y):
    st = _wins.get(handle)
    if st is None:
        return 0, None
    w, h = img.size
    a = np.asarray(img.getchannel("A"))
    mask = a > EDGE
    flat = Image.new("RGB", img.size, BACK)
    flat.paste(img, (0, 0), img)
    st.photo = ImageTk.PhotoImage(flat)
    st.label.configure(image=st.photo, width=w, height=h)
    geo = (w, h, int(x), int(y))
    if geo != st.geo:
        st.geo = geo
        st.top.geometry(f"{w}x{h}+{int(x)}+{int(y)}")
    key = hash(mask.tobytes())
    if key != st.mask_key:
        st.mask_key = key
        try:
            from Xlib.ext import shape
            st.top.update_idletasks()
            _shape(handle, _rects(mask), shape.SK.Bounding)
            if st.click_through:
                _shape(handle, [], shape.SK.Input)
        except Exception:
            pass
    return 1, None
