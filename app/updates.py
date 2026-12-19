"""Tells you when a newer version is out. Asks GitHub's public releases page at most once a day
(no account, nothing about you is sent - just a normal web request). Never downloads or installs anything."""
import json
import re
import time
import urllib.request

import storage
from branding import RELEASES, VERSION
from storage import log

FILE = "updates.json"


def _ver(tag):
    return tuple(int(x) for x in re.findall(r"\d+", tag or "")[:3]) or (0,)


def latest(timeout=8):
    """(version, page url) of the newest release, or None if offline / no releases."""
    if not RELEASES:
        return None
    req = urllib.request.Request(f"https://api.github.com/repos/{RELEASES}/releases/latest",
                                 headers={"User-Agent": "desktop-companion-update-check",
                                          "Accept": "application/vnd.github+json"})
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8"))
    except Exception as e:
        log.info("Update check failed: %r", e)
        return None
    if d.get("draft") or d.get("prerelease") or not d.get("tag_name"):
        return None
    return d["tag_name"].lstrip("vV"), d.get("html_url") or f"https://github.com/{RELEASES}/releases/latest"


def check(force=False):
    """A newer (version, url) to tell the user about, else None. Without force: once a day, and each
    new version is announced only once."""
    st = storage.load(FILE, {})
    if not force and time.time() - st.get("checked", 0) < 86400:
        return None
    got = latest()
    st["checked"] = time.time()
    storage.save(FILE, st)
    if not got or _ver(got[0]) <= _ver(VERSION):
        return None
    if not force and st.get("told") == got[0]:
        return None
    st["told"] = got[0]
    storage.save(FILE, st)
    return got
