"""Night routine: learns when you usually go to bed (from when you're actually at the PC), nudges you
gently around that time, and can switch on night mode (Windows Night light, lower volume, no chatter).

Everything stays in night.json on this PC. A "night" runs from noon to noon, so 1:30 am belongs to the
evening before. Bedtimes are stored as minutes after noon (e.g. 23:00 = 660, 02:00 = 840).
"""
import datetime
import os
import statistics
import time

import storage
from storage import log

FILE = "night.json"
KEEP = 45                 # nights remembered
GAP = 150                 # minutes away from the PC that count as "went to bed"
EVENING = 8 * 60          # bedtimes are looked for after 20:00 ...
MORNING = 20 * 60         # ... and before 08:00


def night_of(dt):
    """(night date, minutes after that night's noon) for a datetime."""
    noon = dt.replace(hour=12, minute=0, second=0, microsecond=0)
    if dt.hour < 12:
        noon -= datetime.timedelta(days=1)
    return noon.date().isoformat(), int((dt - noon).total_seconds() // 60)


def clock(minutes):
    """Minutes after noon -> '23:30'."""
    m = (12 * 60 + int(minutes)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def from_clock(text):
    """'23:30' / '1:00' -> minutes after noon."""
    h, m = (int(x) for x in str(text).split(":")[:2])
    return (h * 60 + m - 12 * 60) % (24 * 60)


def bedtime(active):
    """The last moment you were at the PC before a long break, between 20:00 and 08:00 (None if unknown)."""
    pts = sorted(a for a in set(active) if EVENING <= a <= MORNING)
    if not pts:
        return None
    for a, b in zip(pts, pts[1:]):
        if b - a >= GAP:
            return a
    return pts[-1]


class Night:
    def __init__(self):
        d = storage.load(FILE, {})
        self.nights = d.get("nights", {})          # night date -> bedtime (minutes after noon)
        self.active = d.get("active", {})          # night date -> [minutes after noon you were active]
        self.light = d.get("light", {})            # learned Night light blobs: {"on": hex, "off": hex}
        self.state = d.get("state", {})            # this night: nudges, night mode, volume to restore
        self._saved = 0

    def save(self, force=False):
        if not force and time.time() - self._saved < 600:
            return
        self._saved = time.time()
        keep = sorted(self.nights)[-KEEP:]
        self.nights = {k: self.nights[k] for k in keep}
        self.active = {k: v for k, v in self.active.items() if k >= (keep[0] if keep else "")}
        storage.save(FILE, {"nights": self.nights, "active": self.active, "light": self.light, "state": self.state})

    # ---------- learning ----------
    def record(self, now=None):
        """Call while you're at the PC (roughly once a minute is plenty)."""
        day, m = night_of(datetime.datetime.fromtimestamp(now or time.time()))
        bucket = m - m % 5
        lst = self.active.setdefault(day, [])
        if not lst or lst[-1] != bucket:
            lst.append(bucket)
        self.close_nights(day)
        self.save()

    def close_nights(self, current):
        """Turn finished nights' activity into bedtimes."""
        for day in [d for d in self.active if d < current and d not in self.nights]:
            b = bedtime(self.active[day])
            if b is not None:
                self.nights[day] = b

    def seed(self, times):
        """First run: learn from old timestamps (e.g. chat history) so it doesn't start from zero."""
        if self.nights:
            return
        by = {}
        for t in times:
            day, m = night_of(datetime.datetime.fromtimestamp(t))
            by.setdefault(day, []).append(m)
        today = night_of(datetime.datetime.now())[0]
        for day, ms in by.items():
            b = bedtime(ms)
            if day < today and b is not None:
                self.nights[day] = b
        if self.nights:
            log.info("Night: learned %d past bedtimes from your history", len(self.nights))
            self.save(force=True)

    def said_good_night(self, now=None):
        day, m = night_of(datetime.datetime.fromtimestamp(now or time.time()))
        if EVENING - 120 <= m <= MORNING:
            self.nights[day] = m                    # the clearest signal there is
            self.save(force=True)

    # ---------- predicting ----------
    def usual(self, now=None, earliest="21:00", latest="04:00", default="23:30"):
        """When you'll probably go to bed tonight (minutes after noon). Recent nights of the same kind
        (Fri/Sat vs other nights) count most, so changing habits are followed quickly."""
        dt = datetime.datetime.fromtimestamp(now or time.time())
        day = datetime.date.fromisoformat(night_of(dt)[0])
        recent = sorted((d, b) for d, b in self.nights.items()
                        if 0 < (day - datetime.date.fromisoformat(d)).days <= 28)
        weekend = day.weekday() in (4, 5)
        same = [b for d, b in recent if (datetime.date.fromisoformat(d).weekday() in (4, 5)) == weekend][-4:]
        pick = same if len(same) >= 3 else [b for _, b in recent][-5:]
        lo, hi = from_clock(earliest), from_clock(latest)
        clamp = lambda v: int(min(max(v, lo), hi))      # noqa: E731
        if not pick:
            return clamp(from_clock(default)), clamp(from_clock(default))
        pick = sorted(pick)
        # Two times, because habits can be split (some nights ~22:00, others ~02:00): the earlier usual time
        # (first gentle nudge) and the later one (a second nudge on late nights). A plain average would land
        # in between and fit neither.
        early = pick[(len(pick) - 1) // 4]
        late = pick[-1] if len(pick) < 4 else pick[(3 * len(pick)) // 4]
        return clamp(early), clamp(max(late, early))

    def tonight(self, now=None):
        day = night_of(datetime.datetime.fromtimestamp(now or time.time()))[0]
        if self.state.get("night") != day:
            self.state = {"night": day, "nudges": 0}
        return self.state


# ---------- Windows Night light ----------
# Windows keeps Night light's on/off state in an undocumented binary value. It has no public switch, so
# instead of guessing the format she learns it: when you flip Night light yourself she remembers what
# Windows wrote for "on" and "off", and later writes the same thing back with a fresh timestamp.
NL_KEY = (r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
          r"\default$windows.data.bluelightreduction.bluelightreductionstate"
          r"\windows.data.bluelightreduction.bluelightreductionstate")


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _stamp_span(blob):
    """Where the 'last changed' timestamp sits: the varint right after bytes 2A 06 (None if not found)."""
    i = blob.find(b"\x2a\x06")
    if i < 0:
        return None
    j = i + 2
    while j < len(blob) and blob[j] & 0x80:
        j += 1
    return i + 2, j + 1


def _shape(blob):
    s = _stamp_span(blob)
    return blob if not s else blob[:s[0]] + blob[s[1]:]


def nl_read():
    if os.name != "nt":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, NL_KEY) as k:
            return bytes(winreg.QueryValueEx(k, "Data")[0])
    except OSError:
        return None


def nl_learn(night):
    """Watch for Night light changes you make; remember the "on" and "off" values. True once both are known."""
    blob = nl_read()
    if not blob or not _stamp_span(blob) or len(blob) < 20:
        return bool(night.light.get("on") and night.light.get("off"))
    seen = night.light.setdefault("seen", [])
    shape = _shape(blob).hex()
    if shape not in seen:
        seen.append(shape)
        night.light["seen"] = seen[-4:]
        night.light.setdefault("blobs", {})[shape] = blob.hex()
    shapes = sorted(night.light["seen"], key=len)
    if len(shapes) >= 2 and len(shapes[0]) != len(shapes[-1]):
        night.light["off"] = night.light["blobs"][shapes[0]]     # "on" carries an extra enabled flag
        night.light["on"] = night.light["blobs"][shapes[-1]]
        night.save(force=True)
        return True
    return False


def nl_is_on(night):
    blob = nl_read()
    if not blob or not night.light.get("on"):
        return None
    return _shape(blob).hex() == _shape(bytes.fromhex(night.light["on"])).hex()


def nl_set(night, on):
    """Turn Night light on/off using what was learned. False if it hasn't been learned (or failed)."""
    tpl = night.light.get("on" if on else "off")
    if os.name != "nt" or not tpl:
        return False
    blob = bytes.fromhex(tpl)
    s = _stamp_span(blob)
    if not s:
        return False
    blob = blob[:s[0]] + _varint(int(time.time())) + blob[s[1]:]
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, NL_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "Data", 0, winreg.REG_BINARY, blob)
        log.info("Night light %s", "on" if on else "off")
        return True
    except OSError as e:
        log.warning("Couldn't switch Night light: %r", e)
        return False
