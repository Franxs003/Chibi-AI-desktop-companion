"""Install a game you own on Steam: find its ID, open Steam's install box and click through it
(Install, EULA / licence "Accept", "Next"...). Nothing is bought: if you don't own the game, Steam never
shows an install box, and that's how she knows.
"""
import ctypes
import glob
import json
import os
import re
import time
import urllib.parse
import urllib.request
import winreg

import numpy as np
from PIL import ImageGrab

import pc
import world
from storage import log

user32 = ctypes.windll.user32
DIALOG_WORDS = re.compile(r"install|eula|licen[cs]e|agreement|acuerdo|contrato|accept|aceptar|terms|setup|"
                          r"redistributable|instalar", re.I)


def steam_path():
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        return os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
    except OSError:
        return ""


def account_apps():
    """App IDs Steam lists for the logged-in account on this PC (owned or played)."""
    ids = set()
    for f in glob.glob(os.path.join(steam_path(), "userdata", "*", "config", "localconfig.vdf")):
        try:
            t = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        i = t.find('"apps"', t.find('"Steam"'))
        if i > 0:
            ids |= set(re.findall(r'\n\t{5}"(\d+)"\n\t{5}\{', t[i:]))
    return ids


def installed():
    """{app_id: name} of installed games, from every Steam library."""
    out = {}
    base = steam_path()
    try:
        libs = open(os.path.join(base, "steamapps", "libraryfolders.vdf"), encoding="utf-8").read()
        folders = [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', libs)] or [base]
    except OSError:
        folders = [base]
    for lib in folders:
        for m in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            n = re.search(r'"name"\s+"([^"]+)"', open(m, encoding="utf-8", errors="replace").read())
            out[os.path.basename(m)[12:-4]] = n.group(1) if n else "?"
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def search(name, timeout=10):
    """Store search: [(app_id, name)] best first. Only the game name is sent to Steam."""
    url = "https://store.steampowered.com/api/storesearch/?" + urllib.parse.urlencode(
        {"term": name, "l": "english", "cc": "US"})
    try:
        d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                              timeout=timeout).read())
        return [(str(i["id"]), i["name"]) for i in d.get("items", [])]
    except Exception as e:
        log.warning("Steam search failed: %r", e)
        return []


def installed_game(name):
    """(app_id, name) of an installed Steam game matching what was said, or None."""
    want = _norm(name)
    if len(want) < 3:
        return None
    try:
        have = installed()
    except Exception:
        return None
    best = None
    for i, n in have.items():
        nn = _norm(n)
        if want == nn:
            return i, n
        if want in nn and (best is None or len(nn) < len(_norm(best[1]))):
            best = (i, n)
    return best


def launch(name):
    """Starts an installed Steam game. Returns its name, or None if it isn't installed."""
    g = installed_game(name)
    if not g:
        return None
    os.startfile(f"steam://rungameid/{g[0]}")
    return g[1]


def find_game(name):
    """(app_id, name, owned_hint) for the game the user meant, preferring games on their account."""
    have = installed()
    for i, n in have.items():
        if _norm(name) in _norm(n):
            return i, n, True
    results = search(name)
    if not results:
        return None
    mine = account_apps()
    want = _norm(name)
    exact = [r for r in results if _norm(r[1]) == want]
    for i, n in exact + results:             # exact name on their account, then any match on their account
        if i in mine:
            return i, n, True
    i, n = (exact or results)[0]
    return i, n, False


def steam_dialogs(seen=()):
    return [(h, t) for h, t, e in pc.app_windows(set())
            if e.lower().startswith("steam") and h not in seen and t and t != "Steam"
            and DIALOG_WORDS.search(t)]


def primary_button(hwnd):
    """Screen position of the blue main button (Install / Accept / Next) in a Steam dialog, or None."""
    r = world.rect(hwnd)
    if not r or r[2] - r[0] < 150:
        return None
    x0, y0, x1, y1 = r
    top = y0 + int((y1 - y0) * 0.72)          # buttons sit along the bottom (above them: drive picker etc.)
    img = np.asarray(ImageGrab.grab((x0, top, x1, y1), all_screens=True).convert("RGB")).astype(int)
    R, G, B = img[..., 0], img[..., 1], img[..., 2]
    blue = (B > 180) & (B - R > 70) & (G > 90) & (B > G + 20)
    ys, xs = np.nonzero(blue)
    if len(xs) < 300:                          # no real button
        return None
    rows = np.bincount(ys)                     # the biggest blue band
    band = rows > rows.max() * 0.5
    y_sel = np.nonzero(band)[0]
    sel = blue[y_sel.min():y_sel.max() + 1]
    cols = np.nonzero(sel.any(0))[0]
    return x0 + int(cols.mean()), top + int(y_sel.mean())


def click(x, y):
    user32.SetCursorPos(x, y)
    for flag in (0x2, 0x4):                    # left down, left up
        user32.mouse_event(flag, 0, 0, 0, 0)
        time.sleep(0.05)


def install(app_id, say=lambda s: None, wait_dialog=25, follow=120):
    """Opens Steam's install box and accepts everything it asks. Returns a short report."""
    if app_id in installed():
        return "already"
    os.startfile(f"steam://install/{app_id}")
    clicked, seen, end = [], set(), time.time() + wait_dialog
    first = None
    while time.time() < end and not first:     # the install box
        for h, t in steam_dialogs():
            if "install" in t.lower():
                first = h
                break
        time.sleep(0.5)
    if not first:
        return "no_dialog"
    end = time.time() + follow
    while time.time() < end:
        did = False
        for h, t in steam_dialogs():
            if not user32.IsWindow(h):
                continue
            pc.focus(h, 1.5)
            time.sleep(0.6)
            pos = primary_button(h)
            if pos:
                click(*pos)
                clicked.append(t)
                log.info("Steam install: clicked the main button in '%s'", t)
                did = True
                time.sleep(2)
        if app_id in installed() and not steam_dialogs():
            break                              # Steam wrote the manifest: download is queued
        if not did:
            time.sleep(1)
    return "started" if app_id in installed() else ("clicked" if clicked else "stuck")
