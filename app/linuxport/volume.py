"""Speaker volume and output device on Linux, through PulseAudio / PipeWire's `pactl`.
Same functions as volume.py on Windows."""
import re
import shutil
import subprocess


def _pactl(*args):
    if not shutil.which("pactl"):
        return ""
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def get():
    m = re.search(r"(\d+)%", _pactl("get-sink-volume", "@DEFAULT_SINK@"))
    return int(m.group(1)) if m else None


def set(percent):
    _pactl("set-sink-volume", "@DEFAULT_SINK@", f"{max(0, min(100, int(percent)))}%")
    return get()


def outputs():
    """[(id, name, is_default)]"""
    default = _pactl("get-default-sink").strip()
    out, cur = [], {}
    for line in _pactl("list", "sinks").splitlines():
        line = line.strip()
        if line.startswith("Sink #"):
            if cur:
                out.append(cur)
            cur = {}
        elif line.startswith("Name:"):
            cur["id"] = line.split(":", 1)[1].strip()
        elif line.startswith("Description:"):
            cur["name"] = line.split(":", 1)[1].strip()
    if cur:
        out.append(cur)
    return [(s.get("id", ""), s.get("name", s.get("id", "")), s.get("id") == default) for s in out if s.get("id")]


def set_output(dev_id):
    _pactl("set-default-sink", dev_id)
    for line in _pactl("list", "short", "sink-inputs").splitlines():
        _pactl("move-sink-input", line.split()[0], dev_id)
    return True


HEADPHONE_WORDS = ("headphone", "headset", "auricular", "airpods", "buds", "earphone", "cascos", "hyperx", "arctis")
SPEAKER_WORDS = ("speaker", "altavoc", "realtek", "monitor", "display", "hdmi", "tv")


def switch_output(want=""):
    """want: 'headphones', 'speakers', part of a device name, or '' for the next one. Returns a message."""
    devs = outputs()
    if not devs:
        return "I can't find any sound devices!"
    want = want.lower().strip()
    if want in ("", "other", "next"):
        cur = next((i for i, d in enumerate(devs) if d[2]), -1)
        pick = devs[(cur + 1) % len(devs)]
    else:
        words = (HEADPHONE_WORDS if want.startswith(("headphone", "headset", "earphone"))
                 else SPEAKER_WORDS if want.startswith("speaker") else (want,))
        matches = [d for d in devs if any(w in d[1].lower() for w in words)]
        if not matches:
            return f"I couldn't find {want}. Your devices are: " + ", ".join(d[1] for d in devs)
        pick = next((d for d in matches if not d[2]), matches[0])
    if pick[2]:
        return f"You're already using {pick[1]}~"
    set_output(pick[0])
    return f"Switched sound to {pick[1]}! 🎧"
