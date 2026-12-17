"""Exact system volume (0-100) through Windows' audio API, no extra packages."""
import ctypes
import ctypes.wintypes as wt
import uuid

ole32 = ctypes.windll.ole32


class GUID(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 16)]

    def __init__(self, s):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(s).bytes_le))


def _call(obj, index, *args):
    """Call method number `index` of a COM object. args = (ctype, value) pairs."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *[t for t, _ in args])(vtbl[index])
    hr = fn(obj, *[v for _, v in args])
    if hr < 0:
        raise OSError(f"audio error 0x{hr & 0xFFFFFFFF:08x}")


def _with_endpoint(fn):
    P = ctypes.c_void_p
    ole32.CoInitialize(None)
    enum, dev, vol = P(), P(), P()
    try:
        clsid, iid = GUID("BCDE0395-E52F-467C-8E3D-C4579291692E"), GUID("A95664D2-9614-4F35-A746-DE8DB63617E6")
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 23, ctypes.byref(iid), ctypes.byref(enum))
        if hr < 0:
            raise OSError("no audio system")
        _call(enum, 4, (ctypes.c_int, 0), (ctypes.c_int, 1), (P, ctypes.addressof(dev)))
        iid_vol = GUID("5CDF2C82-841E-4546-9722-0CF74078229A")
        _call(dev, 3, (P, ctypes.addressof(iid_vol)), (wt.DWORD, 23), (P, None), (P, ctypes.addressof(vol)))
        return fn(vol)
    finally:
        for o in (vol, dev, enum):
            if o.value:
                vt = ctypes.cast(o, ctypes.POINTER(ctypes.POINTER(P)))[0]
                ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(vt[2])(o)
        ole32.CoUninitialize()


def get():
    def f(vol):
        v = ctypes.c_float()
        _call(vol, 9, (ctypes.c_void_p, ctypes.addressof(v)))
        return round(v.value * 100)
    return _with_endpoint(f)


def set(percent):
    level = max(0, min(100, int(percent))) / 100
    _with_endpoint(lambda vol: _call(vol, 7, (ctypes.c_float, level), (ctypes.c_void_p, None)))


# ---------- choosing the output device ----------
class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wt.DWORD)]


def _devices(fn):
    P = ctypes.c_void_p
    ole32.CoInitialize(None)
    enum, coll = P(), P()
    try:
        clsid, iid = GUID("BCDE0395-E52F-467C-8E3D-C4579291692E"), GUID("A95664D2-9614-4F35-A746-DE8DB63617E6")
        if ole32.CoCreateInstance(ctypes.byref(clsid), None, 23, ctypes.byref(iid), ctypes.byref(enum)) < 0:
            raise OSError("no audio system")
        return fn(enum)
    finally:
        if enum.value:
            vt = ctypes.cast(enum, ctypes.POINTER(ctypes.POINTER(P)))[0]
            ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(vt[2])(enum)
        ole32.CoUninitialize()


def _release(o):
    if o.value:
        vt = ctypes.cast(o, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])(o)


def _dev_id(dev):
    s = ctypes.c_wchar_p()
    _call(dev, 5, (ctypes.c_void_p, ctypes.addressof(s)))
    v = s.value
    ole32.CoTaskMemFree(s)
    return v


def _dev_name(dev):
    P = ctypes.c_void_p
    store = P()
    _call(dev, 4, (wt.DWORD, 0), (P, ctypes.addressof(store)))
    try:
        key = PROPERTYKEY(GUID("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
        pv = (ctypes.c_byte * 24)()
        _call(store, 5, (P, ctypes.addressof(key)), (P, ctypes.addressof(pv)))
        ptr = ctypes.c_void_p.from_buffer(pv, 8).value
        name = ctypes.wstring_at(ptr) if ptr else ""
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(pv))
        return name
    finally:
        _release(store)


def outputs():
    """[(id, name, is_default)] of active playback devices."""
    def f(enum):
        P = ctypes.c_void_p
        coll, dflt = P(), P()
        _call(enum, 4, (ctypes.c_int, 0), (ctypes.c_int, 0), (P, ctypes.addressof(dflt)))
        default = _dev_id(dflt)
        _release(dflt)
        _call(enum, 3, (ctypes.c_int, 0), (wt.DWORD, 1), (P, ctypes.addressof(coll)))
        out = []
        try:
            n = wt.UINT()
            _call(coll, 3, (P, ctypes.addressof(n)))
            for i in range(n.value):
                dev = P()
                _call(coll, 4, (wt.UINT, i), (P, ctypes.addressof(dev)))
                try:
                    did = _dev_id(dev)
                    out.append((did, _dev_name(dev), did == default))
                finally:
                    _release(dev)
        finally:
            _release(coll)
        return out
    return _devices(f)


def set_output(dev_id):
    P = ctypes.c_void_p
    ole32.CoInitialize(None)
    pc = P()
    try:
        clsid, iid = GUID("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9"), GUID("F8679F50-850A-41CF-9C72-430F290290C8")
        if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(pc)) < 0:
            raise OSError("can't change the sound device")
        for role in (0, 1, 2):
            _call(pc, 13, (ctypes.c_wchar_p, dev_id), (ctypes.c_int, role))
    finally:
        _release(pc)
        ole32.CoUninitialize()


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
