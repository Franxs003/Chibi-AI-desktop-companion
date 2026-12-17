"""Makes lang/<code>.json for the interface with Claude Code (your subscription).

    python packaging\\translate.py            # every language in i18n.LANGUAGES
    python packaging\\translate.py fr de      # only these

It collects the interface text from the code, so run it again after adding windows or buttons;
lines already translated are kept.
"""
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SRC)
os.environ.setdefault("COMPANION_DATA", os.path.join(os.environ.get("TEMP", "."), "companion_translate"))
from brain import find_claude  # noqa: E402
from i18n import FOLDER, LANGUAGES  # noqa: E402

PAT = re.compile(r'''(?:\b(?:text|label|message)\s*=\s*|\.title\(\s*|row\(\s*\w+\s*,\s*\d+\s*,\s*|tab\(\s*|'''
                 r'''show(?:info|warning|error)\(\s*|ask(?:yesno|okcancel)\(\s*)'''
                 r'''("(?:[^"\\\n]|\\.)*"(?:\s*\n?\s*"(?:[^"\\\n]|\\.)*")*)''')


def strings():
    out = set()
    for f in glob.glob(os.path.join(SRC, "*.py")):
        src = open(f, encoding="utf-8").read()
        for m in PAT.finditer(src):
            if src[m.start(1) - 1] == "f":
                continue
            try:
                s = "".join(eval(p) for p in re.findall(r'"(?:[^"\\\n]|\\.)*"', m.group(1)))
            except Exception:
                continue
            if re.search(r"[A-Za-z]{2}", s):
                out.add(s)
    return sorted(out)


def translate(code, todo):
    exe = find_claude()
    prompt = (f"Translate the values of this JSON object from English into {LANGUAGES[code]} ({code}) for the "
              "interface of a friendly Windows desktop-companion app. Keep it short, natural and casual, like a "
              "real app in that language. Keep emoji, symbols (→ ✔ ✨ ...), line breaks (\\n), placeholders, "
              "keyboard keys, file names and these names unchanged: Claude, Claude Code, Ollama, LM Studio, "
              "Telegram, Steam, Whisper, Vosk, Windows, PowerShell. Reply with ONLY the JSON object, same keys.\n\n"
              + json.dumps({s: s for s in todo}, ensure_ascii=False, indent=0))
    cmd = [exe, "-p", prompt, "--output-format", "json", "--tools", "", "--model", "claude-opus-5-5",
           "--effort", "low", "--system-prompt", "You are a professional software localizer.",
           "--setting-sources", "", "--strict-mcp-config"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", input="", timeout=900)
    res = json.loads(r.stdout).get("result", "")
    m = re.search(r"\{.*\}", res, re.S)
    return json.loads(m.group(0)) if m else {}


def main(codes):
    os.makedirs(FOLDER, exist_ok=True)
    allx = strings()
    print(len(allx), "interface strings")

    def one(code):
        path = os.path.join(FOLDER, code + ".json")
        old = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        todo = [s for s in allx if s not in old]
        if todo:
            for i in range(0, len(todo), 120):
                old.update({k: v for k, v in translate(code, todo[i:i + 120]).items() if k in allx and v})
            with open(path, "w", encoding="utf-8") as f:
                json.dump({k: old[k] for k in sorted(old) if k in allx}, f, ensure_ascii=False, indent=1)
        missing = [s for s in allx if s not in old]
        return f"{code}: {len(allx) - len(missing)}/{len(allx)} translated"

    with concurrent.futures.ThreadPoolExecutor(5) as ex:
        for line in ex.map(one, codes):
            print(line)


if __name__ == "__main__":
    main(sys.argv[1:] or [c for c in LANGUAGES if c != "en"])
