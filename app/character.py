"""Character packs: everything that makes a character *theirs* lives in one folder.

characters/<id>/
    character.json   name, personality, wake word, their own lines (all optional except name)
    idle.png         the only picture that's required; every other pose falls back to it
    walk.png, walk_1.png, walk_2.png ...   (numbered files are animation frames)
    sit, sleep, listening, thinking, talking, dragged, happy, wave, snack, dance, angry,
    cheer, gaming, music, blink_1, blink_2, jump_crouch, jump_air
"""
import json
import os
import re
import zipfile

import storage

BUILTIN = os.path.join(storage.HERE, "characters")      # the ones that come with the app
# in the source repository the default packs live next to the app folder, in character-packs/
REPO_PACKS = os.path.normpath(os.path.join(storage.HERE, "..", "character-packs"))
FOLDER = os.path.join(storage.DATA, "characters")       # yours: made or imported (same folder when run from source)
os.makedirs(FOLDER, exist_ok=True)


def find(char_id):
    """Folder of a character by id: yours first, then the built-in ones. '' if there's none."""
    if not char_id:
        return ""
    for base in (FOLDER, BUILTIN, REPO_PACKS):
        p = os.path.join(base, char_id)
        if os.path.isdir(p):
            return p
    return ""

# (file name, what it is) - in the order the maker shows them
POSES = [
    ("idle", "Standing, the default (required)"), ("walk", "Walking (numbered frames animate)"),
    ("talking", "Talking, mouth open"), ("listening", "Listening to you"), ("thinking", "Thinking / searching"),
    ("happy", "Happy, after pats"), ("sit", "Sitting"), ("sleep", "Sleeping"), ("dragged", "Being dragged"),
    ("wave", "Waving hello"), ("snack", "Eating a snack"), ("dance", "Dancing to music"),
    ("music", "Headphones on"), ("gaming", "Playing along with you"), ("cheer", "Cheering"),
    ("angry", "Annoyed (too many pokes)"), ("blink_1", "Eyes half closed"), ("blink_2", "Eyes closed"),
    ("jump_crouch", "Crouching before a jump"), ("jump_air", "In the air"),
]
LINE_KINDS = {"greeting": "When she starts ({part} = Good morning..., {name} = her name)",
              "idle": "Random chatter", "pat": "When you double-click (pat) her",
              "poke": "When you poke her a few times", "annoyed": "When you poke her too much",
              "sulk": "When you've been away a long time", "welcome_back": "When you come back to the PC"}

DEFAULT_PERSONALITY = "a cheerful little chibi desktop companion"


class Character:
    def __init__(self, folder=""):
        self.folder = folder
        self.id = os.path.basename(folder.rstrip("\\/")) if folder else ""
        data = {}
        p = os.path.join(folder, "character.json") if folder else ""
        if p and os.path.exists(p):
            try:
                with open(p, encoding="utf-8-sig") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
        self.data = data if isinstance(data, dict) else {}
        self.name = str(self.data.get("name") or self.id.replace("_", " ").title() or "Nova")
        self.personality = str(self.data.get("personality") or DEFAULT_PERSONALITY)
        self.wake_words = [str(w).lower() for w in self.data.get("wake_words", []) if str(w).strip()]
        self.sounds_like = [str(w).lower() for w in self.data.get("sounds_like", []) if str(w).strip()]
        lines = self.data.get("lines", {})
        self.lines = {k: [str(x) for x in v if str(x).strip()] for k, v in lines.items()
                      if isinstance(v, list)} if isinstance(lines, dict) else {}

    def line_pool(self, kind):
        return list(self.lines.get(kind, []))


def available():
    """[(id, name)] of character folders that have at least an idle picture (or any picture)."""
    out, seen = [], set()
    for base in (FOLDER, BUILTIN, REPO_PACKS):
        if not os.path.isdir(base):
            continue
        for d in sorted(os.listdir(base)):
            p = os.path.join(base, d)
            if (d not in seen and os.path.isdir(p) and not d.endswith("_backup")
                    and any(f.lower().endswith(".png") for f in os.listdir(p))):
                seen.add(d)
                out.append((d, Character(p).name))
    return out


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s or "character"


def export_zip(char_id, dest):
    src = find(char_id)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in os.listdir(src):
            if f.lower().endswith((".png", ".json")):
                z.write(os.path.join(src, f), f"{char_id}/{f}")
    return dest


def import_zip(path):
    """Installs a shared character pack. Only pictures and character.json are taken. Returns its id."""
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        files = [n for n in names if os.path.basename(n).lower().endswith((".png", ".json"))]
        if not any(os.path.basename(n).lower() == "idle.png" for n in files):
            raise ValueError("That pack has no idle.png, so it isn't a character pack.")
        meta = next((n for n in files if os.path.basename(n).lower() == "character.json"), None)
        name = ""
        if meta:
            try:
                name = json.loads(z.read(meta).decode("utf-8-sig")).get("name", "")
            except ValueError:
                pass
        cid = slug(name or os.path.splitext(os.path.basename(path))[0])
        dest = os.path.join(FOLDER, cid)
        n = 2
        while os.path.exists(dest):
            dest = os.path.join(FOLDER, f"{cid}_{n}")
            n += 1
        os.makedirs(dest)
        for f in files:
            base = os.path.basename(f)
            if not re.match(r"^[\w.-]+$", base) or z.getinfo(f).file_size > 30_000_000:
                continue
            with open(os.path.join(dest, base), "wb") as out:
                out.write(z.read(f))
    return os.path.basename(dest)
