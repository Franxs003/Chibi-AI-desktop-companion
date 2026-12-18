"""Looks at this PC's processor, memory and graphics card, and says which local AI models suit it.
Everything is read locally; nothing is sent anywhere."""
import os
import re
import subprocess
import sys

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GB = 1024 ** 3

# Ollama models: (name, download GB, memory it needs to run GB, quality 1-10, label, what it's good for)
CATALOG = [
    ("qwen3:1.7b", 1.4, 2.0, 3, "Tiny and quick", "Great while gaming: 1.6 GB of video memory, answers in a blink."),
    ("llama3.2:3b", 2.0, 3.0, 3, "Tiny", "For older or low-memory PCs. Weaker answers."),
    ("qwen3.5:4b", 3.3, 4.5, 5, "Fast", "Quick chats and PC commands. Can see the screen."),
    ("gemma3:4b", 3.3, 4.5, 5, "Fast, sees images", "Good at reacting to your screen."),
    ("qwen3:8b", 5.2, 6.5, 7, "Smarter", "Better answers, quizzes and Spanish."),
    ("gemma3:12b", 8.1, 9.5, 7, "Smart, sees images", "Strong all-rounder that can also look at your screen."),
    ("qwen2.5-coder:14b", 9.0, 10.0, 8, "Coding + commands", "Very reliable at PC commands; explains and fixes code."),
    ("qwen3:14b", 9.3, 10.5, 8, "Smartest mid-size", "Great answers and reasoning."),
    ("qwen3:30b", 19.0, 20.0, 9, "Big brain", "Much smarter. Only a small part works at a time, so it stays usable."),
]
TESTED = {"qwen3:1.7b": "34/34", "qwen3:8b": "34/34", "qwen3.5:4b": "34/34", "qwen2.5-coder:14b": "34/34"}     # tests/local_ai_eval.py results


def _run(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW).stdout
    except Exception:
        return ""


def _ram_gb():
    if sys.platform == "win32":
        import ctypes

        class MEM(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                        ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
        m = MEM()
        m.len = ctypes.sizeof(MEM)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.total / GB
    try:
        kb = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1))
        return kb / 1024 / 1024
    except Exception:
        return 0.0


def _cpu():
    name = ""
    if sys.platform == "win32":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            name = winreg.QueryValueEx(k, "ProcessorNameString")[0]
        except OSError:
            pass
    else:
        m = re.search(r"model name\s*:\s*(.+)", open("/proc/cpuinfo").read()) if os.path.exists("/proc/cpuinfo") else None
        name = m.group(1) if m else ""
    return " ".join(name.split()), os.cpu_count() or 0


def _gpus():
    """[(name, VRAM GB)] - NVIDIA via nvidia-smi, others from the driver's own record (Windows) or lspci."""
    out = []
    smi = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    for line in smi.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 2 and parts[1].isdigit():
            out.append((parts[0], int(parts[1]) / 1024))
    if out:
        return out
    if sys.platform == "win32":
        try:
            import winreg
            base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    k = winreg.OpenKey(root, winreg.EnumKey(root, i))
                    name = winreg.QueryValueEx(k, "DriverDesc")[0]
                    mem = winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
                    mem = int.from_bytes(mem, "little") if isinstance(mem, bytes) else int(mem)
                    out.append((name, mem / GB))
                except (OSError, ValueError):
                    continue
        except OSError:
            pass
    else:
        for line in _run(["lspci"]).splitlines():
            if re.search(r"VGA|3D controller", line):
                out.append((line.split(":", 2)[-1].strip(), 0.0))
    return out


def scan():
    cpu, threads = _cpu()
    gpus = _gpus()
    vram = max((v for _, v in gpus), default=0.0)
    gpu = next((n for n, v in gpus if v == vram), gpus[0][0] if gpus else "")
    nvidia_amd = bool(re.search(r"nvidia|geforce|rtx|gtx|radeon|amd", gpu, re.I))
    return {"cpu": cpu, "threads": threads, "ram": round(_ram_gb()), "gpu": gpu,
            "vram": round(vram, 1) if nvidia_amd else 0.0}       # Intel/basic graphics don't speed models up


def fit(model_need, pc):
    """'gpu' = runs fully on the graphics card (fast), 'mixed' = partly on the processor (slower), None = too big."""
    if pc["vram"] and model_need <= pc["vram"] - 0.5:
        return "gpu"
    if model_need <= pc["vram"] + pc["ram"] * 0.6:
        return "mixed"
    return None


def recommend(pc=None):
    """[(model row, fit, tag)] best first. Tags: 'best' (smartest that's fast here), 'smarter' (smartest that fits)."""
    pc = pc or scan()
    rows = [(m, fit(m[2], pc)) for m in CATALOG]
    ok = [(m, f) for m, f in rows if f]
    fast = [(m, f) for m, f in ok if f == "gpu"]
    best = max(fast or ok, key=lambda r: (r[0][3], r[0][0] in TESTED), default=None)
    smarter = max([r for r in ok if r[1] == "mixed" and best and r[0][3] > best[0][3]], key=lambda r: r[0][3],
                  default=None)
    out = []
    for m, f in sorted(rows, key=lambda r: ({"gpu": 0, "mixed": 1, None: 2}[r[1]], -r[0][3])):
        tag = "best" if best and m == best[0] else "smarter" if smarter and m == smarter[0] else ""
        out.append((m, f, tag))
    out.sort(key=lambda r: {"best": 0, "smarter": 1}.get(r[2], 2))
    return out


def describe(pc):
    gpu = f"{pc['gpu']} ({pc['vram']:g} GB)" if pc["vram"] else (pc["gpu"] or "no graphics card found") + \
        (" - models will run on the processor" if pc["gpu"] else "")
    return f"{pc['cpu'] or 'Processor'} · {pc['ram']} GB RAM · {gpu}"


if __name__ == "__main__":
    pc = scan()
    print(describe(pc))
    for m, f, tag in recommend(pc):
        print(f"{tag:8} {f or 'too big':6} {m[0]:20} {m[4]}")
