"""Wake word + speech-to-text, fully offline.

- Vosk (small model) listens for the wake word all the time - very light on CPU.
- After the wake word, your question is recorded until you stop talking and
  transcribed with Whisper (much more accurate). Falls back to Vosk if Whisper
  isn't available.
- After she answers a spoken question, she listens a few more seconds so you can
  reply without the wake word (follow-up).
- While she's thinking, she only listens for "never mind".
"""
import difflib
import json
import re
import math
import os
import queue
import struct
import threading
import time
import wave

import storage
from storage import log

HERE = os.path.dirname(os.path.abspath(__file__))
RATE = 16000
CHUNK_S = 0.25
CANCEL_WORDS = ("never mind", "cancel that", "forget it")


class VoiceControl:
    """How the app talks to the listening thread."""
    def __init__(self):
        self.message = ""
        self.ready = False
        self.followup_until = 0.0        # reply without wake word until this time
        self.thinking = False            # only listen for "never mind"
        self.abort = threading.Event()   # throw away what's being recorded


class WakeDetector:
    """sensitivity: high = reacts at the first hint, normal = must hear it twice in a row,
    low = waits for the whole phrase and needs to be sure."""
    def __init__(self, model, phrases, sensitivity="normal"):
        import vosk
        self.phrases = phrases
        self.sensitivity = sensitivity
        self.rec = vosk.KaldiRecognizer(model, RATE, json.dumps(list(phrases) + ["[unk]"]))
        self.rec.SetWords(True)
        self.hits = 0

    def reset(self):
        self.rec.Reset()
        self.hits = 0

    def feed(self, data):
        final = self.rec.AcceptWaveform(data)
        r = json.loads(self.rec.Result() if final else self.rec.PartialResult())
        heard = r.get("text" if final else "partial", "")
        found = any(p in heard for p in self.phrases)
        if self.sensitivity == "low":
            if not (final and found):
                return False
            words = [w["conf"] for w in r.get("result", []) if w["word"] != "[unk]"]
            return bool(words) and min(words) >= 0.85
        if not found:
            self.hits = 0
            return False
        self.hits += 1
        return final or self.sensitivity == "high" or self.hits >= 2


def make_chime():
    """Two soft notes, generated once."""
    p = storage.path("chime.wav")
    if not os.path.exists(p):
        rate, data = 22050, b""
        for freq, dur in ((784, 0.09), (1175, 0.16)):
            n = int(rate * dur)
            for i in range(n):
                env = min(1, i / 200) * (1 - i / n) ** 1.5
                data += struct.pack("<h", int(7000 * env * math.sin(2 * math.pi * freq * i / rate)))
        with wave.open(p, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(data)
    return p


def play_chime():
    try:
        import winsound
        winsound.PlaySound(make_chime(), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception as e:
        log.warning("Chime failed: %s", e)


def rms(a):
    import numpy as np
    return float(np.sqrt(np.mean(a.astype(np.float32) ** 2))) if len(a) else 0.0


def record(get_chunk, threshold, pause_s, max_s, abort, pre=(), start_timeout=8.0, skip_s=0.0):
    """Record until you stop talking for pause_s. `pre` = chunks already heard (then talking has
    already started); skip_s = ignore loudness at the very start (her own chime)."""
    import numpy as np
    chunks = list(pre)
    started, quiet, t = bool(pre), 0.0, 0.0
    while True:
        a = np.frombuffer(get_chunk(), dtype=np.int16)
        if abort.is_set():
            return None
        chunks.append(a)
        dur = len(a) / RATE
        t += dur
        if rms(a) > threshold:
            if t > skip_s:
                started = True
            quiet = 0.0
        elif started:
            quiet += dur
        if started and quiet >= pause_s:
            break
        if not started and t > start_timeout:
            return None
        if t > max_s:
            break
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def start_voice(cfg, events, is_paused):
    ctl = VoiceControl()
    try:
        import numpy as np
        import sounddevice as sd
        import vosk
    except ImportError:
        ctl.message = "Voice off (vosk/sounddevice not installed)"
        return ctl
    model_dir = os.path.join(storage.HERE, cfg.get("vosk_model", "models/vosk-model-small-en-us-0.15"))
    if not cfg.get("vosk_model", "x"):
        ctl.message = "Wake word off"
        return ctl
    if not os.path.isdir(model_dir):
        ctl.message = "Voice off (no Vosk model in models/)"
        return ctl
    vosk.SetLogLevel(-1)
    model = vosk.Model(model_dir)
    phrases = [p.lower() for p in cfg.get("wake_sounds_like") or cfg.get("wake_phrases", ["hey companion"])]
    shown = cfg.get("wake_phrases", phrases)[0]
    lang = cfg.get("language", "en") or None
    whisper = {"model": None, "failed": False}

    def load_whisper():
        try:
            from faster_whisper import WhisperModel
            whisper["model"] = WhisperModel(cfg.get("whisper_model", "base"), device="cpu",
                                            compute_type="int8", cpu_threads=int(cfg.get("whisper_threads", 4)),
                                            download_root=os.path.join(storage.DATA, "models", "whisper"))
        except Exception as e:
            whisper["failed"] = True
            log.warning("Whisper unavailable, using Vosk: %r", e)
    if cfg.get("use_whisper", True):
        threading.Thread(target=load_whisper, daemon=True, name="whisper").start()

    audio = queue.Queue()

    def cb(indata, frames, t, status):
        audio.put(bytes(indata))

    pause_s = float(cfg.get("end_of_speech_pause", 1.8))   # silence that ends your question
    max_s = float(cfg.get("max_question_seconds", 30))
    chime = cfg.get("chime", True)
    noise = {"level": 300.0}                                # learned background noise

    def threshold():
        return max(250.0, noise["level"] * 2.5)

    def known_names():
        try:                                # channels she has played: "WildHater", not "will heater"
            import websearch
            return ", ".join(list(websearch._load_channels())[-12:])
        except Exception:
            return ""

    def transcribe(samples):
        names = known_names()
        segs, _ = whisper["model"].transcribe(
            samples, language=lang, beam_size=5, condition_on_previous_text=False,
            initial_prompt=f"Hey {cfg.get('name', 'there')}. Open Steam, open Discord, type on Discord, play on YouTube, "
                           f"Spotify, search the web, remind me, translate. Get me a build for Warframe, a loadout. Number one, number two, number three." + (f" {names}." if names else ""))
        return " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.6).strip()

    names = {w for p in phrases for w in re.findall(r"[a-z]+", p) if w not in ("hey", "hi", "ok", "okay", "yo")}

    def really_said_name(clip):
        """The quick listener only knows her name or 'unknown', so similar speech from friends or videos
        gets forced into a match. Whisper hears the words freely: was her name really said?"""
        if whisper["model"] is None or not names or clip is None:
            return True
        try:
            segs, _ = whisper["model"].transcribe(clip, language=lang, beam_size=1, condition_on_previous_text=False)
            heard = " ".join(x.text for x in segs).lower()
        except Exception:
            return True
        ok = any(difflib.SequenceMatcher(None, w, n).ratio() >= 0.75 for w in re.findall(r"[a-z]+", heard)
                 for n in names)
        if not ok:                       # run together: two words heard as one have the same consonants
            def bones(x):
                return re.sub(r"[^b-df-hj-np-tv-xz]", "", x.lower().replace("ng", "n"))
            ws = re.findall(r"[a-z]+", heard)
            spoken = {bones(a) for a in ws} | {bones(a + b) for a, b in zip(ws, ws[1:])}
            ok = any(len(bones(p)) >= 3 and bones(p) in spoken for p in phrases)
        if not ok:
            log.info("Ignored a false wake (heard %r)", heard.strip()[:80])
        return ok

    def vosk_question():
        rec = vosk.KaldiRecognizer(model, RATE)
        t = 0.0
        while t < 15 and not ctl.abort.is_set():
            t += CHUNK_S
            if rec.AcceptWaveform(audio.get()):
                return json.loads(rec.Result()).get("text", "").strip()
        return json.loads(rec.FinalResult()).get("text", "").strip()

    def drain():
        while not audio.empty():
            audio.get_nowait()

    def question():
        ctl.abort.clear()
        events.put(("wake", "voice"))
        drain()
        if chime:
            play_chime()
        if cfg.get("use_whisper", True):
            for _ in range(40):          # Whisper still loading at startup: wait a bit
                if whisper["model"] is not None or whisper["failed"] or ctl.abort.is_set():
                    break
                time.sleep(0.5)
        if whisper["model"] is not None:
            samples = record(audio.get, threshold(), pause_s, max_s, ctl.abort, skip_s=0.5 if chime else 0.0)
            text = transcribe(samples) if samples is not None else ""
        else:
            text = vosk_question()
        if not ctl.abort.is_set():
            events.put(("voice_query", text))

    def followup(pre):
        ctl.followup_until = 0
        ctl.abort.clear()
        events.put(("followup_start", None))
        samples = record(audio.get, threshold(), pause_s, max_s, ctl.abort, pre=pre)
        text = transcribe(samples) if samples is not None else ""
        events.put(("followup_query", "" if ctl.abort.is_set() else text))

    def loop():
        wake = WakeDetector(model, phrases, cfg.get("wake_sensitivity", "normal"))
        stop = WakeDetector(model, CANCEL_WORDS, "normal")
        recent, was_thinking, clip = [], False, []
        with sd.RawInputStream(samplerate=RATE, blocksize=int(RATE * CHUNK_S), dtype="int16", channels=1,
                               callback=cb):
            ctl.ready = True
            while True:
                data = audio.get()
                a = np.frombuffer(data, dtype=np.int16)
                loud = rms(a) > threshold()
                # keep learning the room's background noise level
                noise["level"] = 0.97 * noise["level"] + 0.03 * min(rms(a), 3000)
                recent = (recent + [(a, loud)])[-4:]
                clip = (clip + [a])[-12:]                       # the last 3 seconds, to double-check a wake
                if ctl.thinking:
                    if not was_thinking:
                        stop.reset()
                    was_thinking = True
                    if stop.feed(data):
                        stop.reset()
                        events.put(("cancel", None))
                    continue
                was_thinking = False
                if is_paused():
                    recent = []
                    continue
                if wake.feed(data):
                    wake.reset()
                    heard_clip = np.concatenate(clip).astype(np.float32) / 32768.0 if clip else None
                    if not really_said_name(heard_clip):
                        continue
                    recent, clip = [], []
                    question()
                    drain()
                elif (time.time() < ctl.followup_until and whisper["model"] is not None
                      and len(recent) >= 3 and all(l for _, l in recent[-2:])):
                    pre = [x for x, _ in recent]
                    recent = []
                    followup(pre)
                    wake.reset()
                    drain()

    def run():
        while True:     # microphone unplugged etc.: log it and try again
            try:
                loop()
            except Exception:
                ctl.ready = False
                log.exception("Listening stopped, trying again in 15 s")
                time.sleep(15)

    threading.Thread(target=run, daemon=True, name="listening").start()
    ctl.message = f"Voice on: say \"{shown}\""
    return ctl
