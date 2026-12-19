"""Phone link: a small private web server inside her, so your phone can talk to her (chat, voice, a little
chibi) while your PC does the thinking.

Safety:
- Off until you turn it on ("Connect your phone..." in her menu).
- A phone must pair once with a 6-digit code shown on the PC (valid 10 minutes, 5 wrong tries and the
  code is thrown away). It then gets its own long random key; every request must carry it.
- Phones only get the actions the Telegram link already allows, plus opening apps/sites on the PC.
  Anything that needs approval still needs your click at the PC.
- Phone actions (WhatsApp, YouTube, Maps...) come back as buttons: the phone never acts without your tap.
"""
import hmac
import http.server
import json
import os
import queue
import re
import secrets
import socket
import threading
import time
import urllib.parse

import storage
from storage import log

FILE = "phone_devices.json"
WEB = os.path.join(storage.HERE, "phone_web")
PORT = 8765
STATES = {"idle", "talking", "thinking", "happy", "sleep", "listening", "gaming", "music", "wave", "sit", "cheer"}


def local_addresses():
    """This PC's addresses a phone could reach: home Wi-Fi/LAN and Tailscale (100.x)."""
    out = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith(("127.", "169.254.")) and ip not in out:
                out.append(ip)
    except OSError:
        pass
    try:                                    # the address used to reach the internet (most likely the Wi-Fi one)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
        s.close()
        if ip not in out:
            out.insert(0, ip)
    except OSError:
        pass
    return sorted(out, key=lambda ip: (not ip.startswith(("192.168.", "10.", "172.")), ip.startswith("100.")))


# ---------- Tailscale: reach the PC from anywhere (mobile data, other Wi-Fi) without opening it to the internet
def tailscale_exe():
    import shutil
    exe = shutil.which("tailscale")
    for p in (r"C:\Program Files\Tailscale\tailscale.exe", "/usr/bin/tailscale", "/usr/local/bin/tailscale"):
        if not exe and os.path.exists(p):
            exe = p
    return exe


def _ts(*args, timeout=8):
    import subprocess
    exe = tailscale_exe()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def tailscale_info():
    """{"installed", "ip", "name", "https"} - name is the PC's https://<name>.ts.net address when available."""
    info = {"installed": bool(tailscale_exe()), "ip": None, "name": None, "https": None}
    out = _ts("status", "--json")
    if not out:
        return info
    try:
        me = json.loads(out).get("Self") or {}
    except ValueError:
        return info
    ips = [i for i in me.get("TailscaleIPs") or [] if "." in i]
    info["ip"] = ips[0] if ips else None
    info["name"] = (me.get("DNSName") or "").rstrip(".") or None
    serve = _ts("serve", "status")
    if serve and info["name"] and "https://" in serve:
        info["https"] = "https://" + info["name"]
    return info


def tailscale_serve(port):
    """Ask Tailscale to give this page a private HTTPS address (only your own devices can open it).
    Run only when the user clicks the button. Returns (ok, message)."""
    out = _ts("serve", "--bg", f"http://127.0.0.1:{port}", timeout=30)
    if out is None:
        return False, ("Tailscale couldn't make the secure link. In the Tailscale admin page, turn on "
                       "MagicDNS and HTTPS certificates, then try again.")
    info = tailscale_info()
    return True, info.get("https") or "Secure link is on."


# ---------- phone-side actions (returned as buttons; the phone opens them on your tap) ----------
PC_WORDS = re.compile(r"(?i)\b(on|in|at) (my|the) (pc|computer|desktop|laptop)\b|\ben (el|mi) (pc|ordenador|computador)\b")
PHONE_APPS = {   # name -> link that opens the app on Android (falls back to the website)
    "whatsapp": "https://wa.me/", "youtube": "https://www.youtube.com/", "spotify": "https://open.spotify.com/",
    "maps": "https://www.google.com/maps", "google maps": "https://www.google.com/maps",
    "instagram": "https://www.instagram.com/", "tiktok": "https://www.tiktok.com/", "telegram": "https://t.me/",
    "gmail": "https://mail.google.com/", "twitter": "https://x.com/", "x": "https://x.com/",
    "reddit": "https://www.reddit.com/", "twitch": "https://www.twitch.tv/", "netflix": "https://www.netflix.com/",
    "discord": "https://discord.com/app", "steam": "https://store.steampowered.com/", "camera": "intent:#Intent;"
    "action=android.media.action.STILL_IMAGE_CAMERA;end", "calendar": "https://calendar.google.com/",
}


def phone_action(text):
    """If this is something to do ON the phone, return (reply, [{"label", "url"}]). None = ask the PC brain."""
    t = text.strip()
    low = re.sub(r"[^\w\s:'/.,!?¿¡-]", "", t.lower()).strip().rstrip(".!")
    if PC_WORDS.search(low):
        return None
    low = re.sub(r"^(hey \w+[, ]+|please |can you |could you |por favor )", "", low).strip()
    low = re.sub(r"\s+(on|in|en) (my|the|el|mi) (phone|mobile|móvil|movil|celular)$", "", low)
    wa = (r"^(?:send|text|message|write|tell|manda|env[ií]a|escribe)(?: an?| un)?(?: whats ?app| wa)?(?: message| mensaje)?"
          r"(?: (?:to|a) (\w+))?(?: (?:on|by|in|por|en) whats ?app)?[,:]? (?:saying |that |que |diciendo )?(.+)$")
    orig = re.sub(r"(?i)^(hey \w+[, ]+|please |can you |could you |por favor )", "", t).strip()
    m = re.match(wa, orig, re.I)
    if m and re.search(r"(?i)whats ?app|\bwa\b", t):
        who = m.group(1)
        msg = re.sub(r"(?i)\s*\b(on|by|in|por|en) whats ?app\b", "", m.group(2)).strip()
        url = "https://wa.me/?text=" + urllib.parse.quote(msg)
        return (f"Here's your WhatsApp message{' for ' + who.title() if who else ''} — pick the chat and tap "
                "Send 💬", [{"label": "Open WhatsApp", "url": url}])
    m = re.match(r"^(?:directions|navigate|take me|how do i get|route|ll[eé]vame|c[oó]mo llego|ruta)"
                 r"(?: to| a| hasta)? (.+)$", low)
    if m:
        dest = m.group(1)
        return (f"Directions to {dest} 🗺️",
                [{"label": "Open Maps", "url": "https://www.google.com/maps/dir/?api=1&destination=" +
                  urllib.parse.quote(dest)}])
    m = re.match(r"^(?:call|ring|llama a|llamar a)\s+([+\d][\d\s-]{5,})$", orig.lower().rstrip(".!"))
    if m:
        num = re.sub(r"[\s-]", "", m.group(1))
        return f"Calling {num} 📞", [{"label": f"Call {num}", "url": "tel:" + num}]
    m = re.match(r"^(?:open|launch|start|abre|abrir|inicia)(?: the| la| el)? (.+?)(?: app)?$", low)
    if m and m.group(1) in PHONE_APPS:
        name = m.group(1)
        nice = {"whatsapp": "WhatsApp", "youtube": "YouTube", "tiktok": "TikTok", "x": "X"}.get(name, name.title())
        return f"Opening {nice} 📱", [{"label": f"Open {nice}", "url": PHONE_APPS[name]}]
    if re.search(r"\bv[ií]deos\b.*\b(of|from|by|about|de|del|sobre)\b", low):
        return None                     # "some videos of X": the PC makes a numbered list to pick from
    m = re.match(r"^(?:play|watch|put on|pon|ponme|reproduce|ver)(?: the)? (.+?)(?: on youtube| en youtube)?$", low)
    if m and not re.search(r"(?i)\b(spotify|steam)\b", low):
        return ("youtube", m.group(1))
    return None


class Outbox:
    """Messages for one phone (answers can arrive later, e.g. "Now playing...")."""

    def __init__(self):
        self.q = queue.Queue()

    def send(self, text, buttons=None):
        self.q.put({"t": time.time(), "text": text, "buttons": buttons or []})
        return True

    def take(self, wait=0.0):
        out = []
        try:
            out.append(self.q.get(timeout=wait) if wait else self.q.get_nowait())
            while True:
                out.append(self.q.get_nowait())
        except queue.Empty:
            pass
        return out


class PhoneLink:
    def __init__(self, app, port=PORT, host="0.0.0.0"):
        self.app = app
        self.port, self.host = port, host
        d = storage.load(FILE, {})
        self.devices = d.get("devices", {})            # key -> {"name", "added"}
        self.code, self.code_until, self.tries = None, 0, 0
        self.outboxes = {}
        self.server = None

    def save(self):
        storage.save(FILE, {"devices": self.devices})

    # ---------- pairing ----------
    def new_code(self):
        self.code = f"{secrets.randbelow(10**6):06d}"
        self.code_until, self.tries = time.time() + 600, 0
        return self.code

    def pair(self, code, name):
        if not self.code or time.time() > self.code_until:
            return None
        self.tries += 1
        if self.tries > 5:
            self.code = None                            # too many wrong tries: make a new code at the PC
            return None
        if not hmac.compare_digest(str(code).strip(), self.code):
            return None
        key = secrets.token_urlsafe(32)
        self.devices[key] = {"name": (name or "Phone")[:40], "added": time.time()}
        self.code = None
        self.save()
        log.info("Phone link: paired %s", self.devices[key]["name"])
        return key

    def forget_all(self):
        self.devices = {}
        self.save()

    def device(self, headers):
        key = (headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        for k in self.devices:
            if key and hmac.compare_digest(k, key):
                return k
        return None

    # ---------- server ----------
    def start(self):
        if self.server:
            return True
        link = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "CompanionPhoneLink"

            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (ConnectionError, OSError):
                    pass                     # the phone closed the page or lost signal mid-reply

            def _json(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n > 20000:
                    return None
                try:
                    return json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return None

            def do_GET(self):
                path = urllib.parse.urlparse(self.path).path
                if path in ("/", "/index.html", "/manifest.json", "/app.js", "/style.css"):
                    name = "index.html" if path == "/" else path.lstrip("/")
                    try:
                        with open(os.path.join(WEB, name), "rb") as f:
                            data = f.read()
                    except OSError:
                        return self._send(404, {"error": "missing"})
                    ctype = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8",
                             "css": "text/css; charset=utf-8", "json": "application/manifest+json"}[name.rsplit(".", 1)[1]]
                    return self._send(200, data, ctype)
                m = re.fullmatch(r"/sprite/(\w+)\.png", path)
                if m:                               # her pictures are not secret: the page needs them before pairing
                    st = m.group(1) if m.group(1) in STATES else "idle"
                    folder = link.app.char.folder
                    for name in (st, "idle"):
                        p = os.path.join(folder, name + ".png")
                        if os.path.exists(p):
                            with open(p, "rb") as f:
                                return self._send(200, f.read(), "image/png")
                    return self._send(404, {"error": "no picture"})
                dev = link.device(self.headers)
                if not dev:
                    return self._send(401, {"error": "not paired"})
                if path == "/api/poll":
                    box = link.outboxes.setdefault(dev, Outbox())
                    return self._send(200, {"messages": box.take(wait=20), "state": link.state()})
                if path == "/api/hello":
                    return self._send(200, {"name": link.app.name, "state": link.state()})
                return self._send(404, {"error": "unknown"})

            def do_POST(self):
                path = urllib.parse.urlparse(self.path).path
                body = self._json()
                if body is None:
                    return self._send(400, {"error": "bad request"})
                if path == "/api/pair":
                    key = link.pair(body.get("code", ""), body.get("name", ""))
                    if not key:
                        return self._send(403, {"error": "wrong or expired code - get a new one at the PC"})
                    link.app.events.put(("say", ("📱 Your phone is connected! 💕", 5)))
                    return self._send(200, {"key": key, "name": link.app.name})
                dev = link.device(self.headers)
                if not dev:
                    return self._send(401, {"error": "not paired"})
                if path == "/api/ask":
                    text = str(body.get("text", "")).strip()[:1000]
                    if not text:
                        return self._send(400, {"error": "empty"})
                    link.ask(dev, text)
                    return self._send(200, {"ok": True})
                return self._send(404, {"error": "unknown"})

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                import sys as _sys
                if isinstance(_sys.exc_info()[1], (ConnectionError, TimeoutError)):
                    return                   # dropped phone connections are expected; don't fill the log
                log.warning("Phone link request failed", exc_info=True)

            daemon_threads = True

        try:
            self.server = Server((self.host, self.port), Handler)
        except OSError as e:
            log.warning("Phone link couldn't start on port %s: %r", self.port, e)
            return False
        threading.Thread(target=self.server.serve_forever, daemon=True, name="phone-link").start()
        log.info("Phone link listening on port %s", self.port)
        return True

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def state(self):
        a = self.app
        st = "thinking" if a.busy else ("talking" if a.bubble else a.state)
        return st if st in STATES else "idle"

    def ask(self, dev, text):
        box = self.outboxes.setdefault(dev, Outbox())
        act = phone_action(text)
        if act and act[0] == "youtube":
            query = act[1]

            def pick():
                import websearch
                got = websearch.youtube_pick(query)
                if got:
                    v = got[0]
                    box.send(f"Found it: {v['title'][:80]} — {v['channel']} ▶️",
                             [{"label": "Watch on YouTube", "url": f"https://www.youtube.com/watch?v={v['id']}"}])
                else:
                    box.send("I couldn't find that one on YouTube~",
                             [{"label": "Search YouTube", "url": "https://www.youtube.com/results?search_query="
                               + urllib.parse.quote(query)}])
            threading.Thread(target=pick, daemon=True, name="phone-yt").start()
            self.app.history.add("📱 " + text, f"(YouTube on the phone: {query})")
            return
        if act:
            box.send(act[0], act[1])
            self.app.history.add("📱 " + text, act[0])
            return
        text = re.sub(r"\s+", " ", PC_WORDS.sub("", text)).strip(" ,.")   # "open steam on my pc" -> "open steam"
        from phone import PHONE_OK
        allowed = PHONE_OK | {"open_app", "close_app", "open_url", "window", "routine", "type_text", "good_night"}
        self.app.events.put(("phone_web", (text, box.send, allowed)))
