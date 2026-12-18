"""Talk to your companion from your phone through your own Telegram bot.

Setup: message @BotFather on Telegram, /newbot, paste the token in Settings > Phone, then send your bot
"/start <code>" with the code shown there. Only that one chat is ever answered.
"""
import json
import logging
import threading
import time
import urllib.parse
import urllib.request

log = logging.getLogger("companion")
API = "https://api.telegram.org/bot{token}/{method}"

# what the phone may make her do (nothing that runs programs, types, closes things or needs a click)
PHONE_OK = {"reminder", "timer", "cancel_reminder", "reminders", "note", "show_notes", "remember", "forget",
            "media", "volume", "song", "watch_game", "unwatch_game", "watchlist", "check_games", "quiet",
            "focus", "focus_stop", "pc_health", "steam", "day_summary", "find_file", "clip_last", "audio_output",
            "streak", "time", "lock", "bond", "sticky", "flashcards_due", "steam_install", "youtube"}


class Phone:
    def __init__(self, token, chat_id, code, on_message, on_paired):
        self.token, self.chat_id, self.code = token.strip(), str(chat_id or ""), str(code)
        self.on_message, self.on_paired = on_message, on_paired
        self.offset = 0
        self.stop = threading.Event()
        self.ok = False

    def call(self, method, timeout=40, **params):
        url = API.format(token=self.token, method=method)
        data = urllib.parse.urlencode(params).encode()
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
        if not out.get("ok"):
            raise OSError(out.get("description", "Telegram error"))
        return out["result"]

    def updates(self):
        url = API.format(token=self.token, method="getUpdates")
        data = urllib.parse.urlencode({"offset": self.offset, "timeout": 30}).encode()
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=45) as r:
            out = json.loads(r.read().decode("utf-8"))
        if not out.get("ok"):
            raise OSError(out.get("description", "Telegram error"))
        return out["result"]

    def send(self, text):
        if not self.chat_id or not text:
            return False
        try:
            self.call("sendMessage", timeout=20, chat_id=self.chat_id, text=text[:4000])
            return True
        except Exception as e:
            log.warning("Telegram send failed: %s", e)
            return False

    def start(self):
        threading.Thread(target=self.loop, daemon=True, name="phone").start()

    def loop(self):
        wait = 5
        while not self.stop.is_set():
            try:
                ups = self.updates()
                self.ok, wait = True, 5
                for u in ups:
                    self.offset = u["update_id"] + 1
                    msg = u.get("message") or {}
                    text = (msg.get("text") or "").strip()
                    chat = str((msg.get("chat") or {}).get("id", ""))
                    if not text or not chat:
                        continue
                    if not self.chat_id:
                        if text == f"/start {self.code}":
                            self.chat_id = chat
                            self.on_paired(chat)
                            self.send("Paired! 💕 It's me, from your PC. Ask me things or tell me to remind you~")
                        else:
                            self._reply_to(chat, "Send /start followed by the code from my Settings > Phone tab.")
                        continue
                    if chat != self.chat_id:
                        continue                      # strangers get nothing
                    if text.startswith("/start"):
                        self.send("We're already paired~ Just talk to me!")
                        continue
                    self.on_message(text)
            except Exception as e:
                self.ok = False
                log.warning("Telegram: %s", e)
                self.stop.wait(wait)
                wait = min(wait * 2, 300)

    def _reply_to(self, chat, text):
        try:
            self.call("sendMessage", timeout=20, chat_id=chat, text=text)
        except Exception:
            pass
