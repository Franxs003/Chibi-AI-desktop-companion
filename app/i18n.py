"""Interface languages. Every window, menu, button and label is translated automatically from
lang/<code>.json (English text -> translation), so the rest of the code stays in plain English.

Add or refresh a language:  python packaging\\translate.py fr
"""
import json
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk

import storage

LANGUAGES = {"en": "English", "es": "Español", "fr": "Français", "de": "Deutsch", "it": "Italiano",
             "pt": "Português", "ru": "Русский", "ja": "日本語", "ko": "한국어", "zh": "中文"}
FOLDER = os.path.join(storage.HERE, "lang")
_table = {}
current = "en"
_installed = False


def tr(s):
    if not _table or not isinstance(s, str):
        return s
    return _table.get(s) or _table.get(s.strip()) or s


def system_language():
    try:
        import ctypes
        import locale
        if sys.platform != "win32":
            code = (os.environ.get("LANGUAGE") or os.environ.get("LC_ALL") or os.environ.get("LANG") or "en")
            code = code.split(":")[0].split(".")[0]
        else:
            code = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "en")
        return code.split("_")[0] if code.split("_")[0] in LANGUAGES else "en"
    except Exception:
        return "en"


def load(code):
    global _table, current
    current = code if code in LANGUAGES else "en"
    _table = {}
    if current != "en":
        try:
            with open(os.path.join(FOLDER, current + ".json"), encoding="utf-8") as f:
                _table = json.load(f)
        except (OSError, ValueError):
            storage.log.warning("No translation file for %s", current)


def _wrap_init(cls, keys=("text", "label")):
    orig = cls.__init__

    def init(self, *a, **kw):
        for k in keys:
            if k in kw:
                kw[k] = tr(kw[k])
        orig(self, *a, **kw)
    cls.__init__ = init
    for name in ("configure", "config"):
        o = getattr(cls, name)

        def conf(self, cnf=None, _o=o, **kw):
            for k in keys:
                if k in kw:
                    kw[k] = tr(kw[k])
            return _o(self, cnf, **kw)
        setattr(cls, name, conf)


def _wrap_kw(cls, meth, keys=("label", "text")):
    orig = getattr(cls, meth)

    def f(self, *a, **kw):
        for k in keys:
            if k in kw:
                kw[k] = tr(kw[k])
        return orig(self, *a, **kw)
    setattr(cls, meth, f)


def _wrap_index(cls, meth):
    """Menus are looked up by their label ('Hide'), so translate the label being looked up too."""
    orig = getattr(cls, meth)

    def f(self, index, *a, **kw):
        if isinstance(index, str) and index not in ("end", "last", "active", "none") and not index.isdigit():
            index = tr(index)
        for k in ("label",):
            if k in kw:
                kw[k] = tr(kw[k])
        return orig(self, index, *a, **kw)
    setattr(cls, meth, f)


def install(code):
    """Call once, before any window is made."""
    load(code)
    global _installed
    if _installed:
        return
    _installed = True
    for cls in (tk.Label, tk.Button, tk.Checkbutton, tk.Radiobutton, tk.LabelFrame, tk.Message,
                ttk.Label, ttk.Button, ttk.Checkbutton, ttk.Radiobutton, ttk.LabelFrame):
        _wrap_init(cls)
    for meth in ("add_command", "add_checkbutton", "add_cascade", "add_radiobutton"):
        _wrap_kw(tk.Menu, meth)
    for meth in ("entryconfig", "entryconfigure", "index", "insert_command"):
        if hasattr(tk.Menu, meth):
            _wrap_index(tk.Menu, meth)
    _wrap_kw(ttk.Notebook, "add", ("text",))
    orig_title = tk.Wm.wm_title

    def title(self, string=None):
        return orig_title(self, tr(string) if string else string)
    tk.Wm.wm_title = tk.Wm.title = title
    for name in ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel", "askyesnocancel"):
        o = getattr(messagebox, name)

        def box(title=None, message=None, _o=o, **kw):
            return _o(tr(title), tr(message), **kw)
        setattr(messagebox, name, box)
