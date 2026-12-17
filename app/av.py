"""Stand-in for the PyAV package, which doesn't install on this Python version.

faster-whisper only needs PyAV to decode audio *files*; the app feeds it raw
microphone samples directly, so this module is never actually used.
"""


def open(*args, **kwargs):  # noqa: A001
    raise RuntimeError("Audio file decoding isn't available (PyAV not installed).")
