"""Something went wrong?" - saves one text file with what happened, so a problem can be reported and fixed fast.

Everything stays on this PC (reports/ next to her other files). Nothing is sent anywhere.
Secrets (tokens, keys, passwords) are left out of the settings copy.
"""
import datetime
import json
import os
import platform
import re

import storage
from branding import APP_NAME, VERSION

FOLDER = os.path.join(storage.DATA, "reports")
SECRET = re.compile(r"(?i)token|api_?key|_key$|^key$|secret|password|passwd|chat_id|cookie|^location$|telegram")


def _clean_config(cfg):
    def scrub(v, k=""):
        if isinstance(v, dict):
            return {kk: scrub(vv, kk) for kk, vv in v.items()}
        if isinstance(v, list):
            return [scrub(x, k) for x in v]
        if SECRET.search(k) and v not in ("", None, False, True, 0):
            return "(hidden)"
        return v
    return scrub(cfg)


def _log_tail(n=150):
    try:
        with open(storage.LOG, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-n:]
    except OSError:
        return "(no log yet)"
    return "".join(SECRET_LINE.sub(r"\1(hidden)", l) for l in lines)


SECRET_LINE = re.compile(r"(?i)((?:token|key|password|secret)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+")


def save(app, note=""):
    """Write reports/report-<time>.txt and return its path."""
    os.makedirs(FOLDER, exist_ok=True)
    now = datetime.datetime.now()
    path = os.path.join(FOLDER, now.strftime("report-%Y%m%d-%H%M%S.txt"))
    b = getattr(app, "brain", None)
    local = getattr(b, "local", None)
    out = [f"{APP_NAME} {VERSION} - problem report, {now:%Y-%m-%d %H:%M}",
           f"System: {platform.system()} {platform.release()} | Python {platform.python_version()}",
           f"AI: {getattr(b, 'backend', '?')} (now {getattr(b, 'mode', '?')}) | local model: "
           f"{getattr(local, 'model', '') or '-'} | in a game: {getattr(app, 'in_game', False)}"
           f" | foreground app: {getattr(app, 'fg_exe', '')}",
           ""]
    if note:
        out += ["What you said went wrong:", note, ""]
    hist = getattr(getattr(app, "history", None), "items", [])[-5:]
    out.append("Last questions and answers (newest last):")
    for h in hist:
        when = datetime.datetime.fromtimestamp(h.get("t", 0)).strftime("%H:%M:%S")
        out += [f"[{when}] You: {h.get('q', '')}", f"         Her: {h.get('a', '')[:1500]}"]
        if h.get("src"):
            out.append("         Links: " + ", ".join(h["src"][:5]))
    if not hist:
        out.append("(none yet)")
    wrong = getattr(app, "mistakes", None)
    if wrong and wrong.items:
        out += ["", "Answers marked as wrong (newest last):", wrong.text(5)]
    out += ["", "Settings (secrets hidden):",
            json.dumps(_clean_config(getattr(app, "cfg", {})), indent=1, ensure_ascii=False)[:6000],
            "", "Last log lines:", _log_tail()]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    storage.log.info("Saved problem report %s", path)
    return path
