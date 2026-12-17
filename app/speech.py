"""The companion's speaking voice (Microsoft neural voices via edge-tts).

Note: the text she speaks is sent to Microsoft's online voice service to be
turned into audio. Turn it off in Settings if you don't want that.
"""
import asyncio
import ctypes
import os
import re
import tempfile
import threading

winmm = ctypes.windll.winmm

VOICES = {
    "Ana (young, cute, English)": "en-US-AnaNeural",
    "Nanami (Japanese accent)": "ja-JP-NanamiNeural",
    "Jenny (adult, English)": "en-US-JennyNeural",
    "Elvira (Spanish)": "es-ES-ElviraNeural",
    "Ximena (Spanish, soft)": "es-ES-XimenaNeural",
}

_EMOJI = re.compile("[\U0001F000-\U0001FFFF☀-➿️‍←-⇿⭐⭕]")


def _mci(cmd):
    return winmm.mciSendStringW(cmd, None, 0, None)


class Voice:
    def __init__(self, cfg):
        v = cfg.get("voice", {})
        self.enabled = v.get("enabled", True)
        self.name = v.get("name", "en-US-AnaNeural")
        self.rate = v.get("rate", "+5%")
        self.pitch = v.get("pitch", "+12Hz")
        self.lock = threading.Lock()
        self.gen = 0
        self.speaking = False
        self.dir = os.path.join(tempfile.gettempdir(), "companion_voice")
        os.makedirs(self.dir, exist_ok=True)
        try:
            import edge_tts  # noqa: F401
            self.available = True
        except ImportError:
            self.available = False

    def stop(self):
        self.gen += 1
        _mci("stop companion_voice")
        _mci("close companion_voice")
        self.speaking = False

    def say(self, text, on_start=None, on_end=None):
        if not (self.enabled and self.available):
            return
        text = _EMOJI.sub("", text).replace("*", "").replace("~", "!").strip()
        if not text:
            return
        self.stop()
        gen = self.gen
        threading.Thread(target=self._run, args=(text, gen, on_start, on_end), daemon=True).start()

    def _run(self, text, gen, on_start, on_end):
        import edge_tts
        path = os.path.join(self.dir, f"say_{gen}.mp3")
        try:
            asyncio.run(edge_tts.Communicate(text, self.name, rate=self.rate, pitch=self.pitch).save(path))
        except Exception:
            return  # offline or service down: she just doesn't speak
        with self.lock:
            if gen != self.gen:
                return
            _mci(f'open "{path}" type mpegvideo alias companion_voice')
            self.speaking = True
            if on_start:
                on_start()
            _mci("play companion_voice wait")
            _mci("close companion_voice")
            self.speaking = False
        if on_end and gen == self.gen:
            on_end()
        try:
            os.remove(path)
        except OSError:
            pass
