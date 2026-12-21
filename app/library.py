"""Her offline library: Kiwix .zim files (Wikipedia, Stack Exchange sites, game wikis...) and downloaded
wikis (*.wiki.sqlite, made by wikifetch.py) in one folder.

When a question asks for a fact, the best few articles are found and short notes from them are handed to the
local model with the question, so even a small model answers from real text instead of guessing.
Nothing is learned or changed - the files are only read. No files, or no `libzim`, means no library.
"""
import difflib
import glob
import html
import sqlite3
import os
import re
import threading
import time

from storage import log

# questions worth looking up (not commands, not chat)
FACT_Q = re.compile(r"(?i)^\W*(?:(?:hey|ok|so|and|but|um|uh)\W+)*(?:\w+,\s*)?(?:what|what's|whats|who|who's|whos|where|"
                    r"when|why|how|which|is|are|was|were|does|do|did|can|explain|tell me|define|describe|"
                    r"give me (?:info|information|facts)|i want to know|look up|search (?:the )?(?:library|wiki))\b")
NOT_FACT = re.compile(r"(?i)\b(?:you|your|yourself|my|today|tonight|tomorrow|now|right now|latest|"
                      r"newest|this week|weather|time is it|price|cost|news|update|patch|score)\b")
STOP = set("""a an the of to in on for and or is are was were be been do does did what whats what's who whos who's
where when why how which can could would should tell me about please explain define describe give info information
facts i want know look up search library wiki hey ok so um uh it its it's that this there their they them with from
by as at into vs versus fubuki best way good better fastest easiest farm farming get getting got find build builds
use using should right now currently still really most some any game ingame in-game play playing but yes yeah no not
also just then than if too very okay actually think like""".split())
GET = re.compile(r"(?i)\b(get|obtain|unlock|acquire|find|farm|craft|drop|buy)\b")
SOURCE_OF = re.compile(r"(?i)\b(acquisition|acquired|obtained|obtainable|blueprints?|drops? from|dropped by|reward(?:ed)?|purchased?|"
                       r"unlocked|crafted|sold by|earned)\b")
MAX_NOTES = 2400            # characters handed to the model: enough to answer, small enough to stay fast


def _text(raw):
    """Readable text from an article's HTML."""
    s = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray, memoryview)) else str(raw)
    s = re.sub(r"(?is)<(script|style|table|sup|figure)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<(?:p|br|li|h\d|div|tr)[^>]*>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"\[(?:\d+|edit|citation needed)\]", "", s)
    return [p.strip() for p in re.split(r"\n\s*", re.sub(r"[ \t]+", " ", s)) if len(p.strip()) > 40]


class Library:
    def __init__(self, folder):
        self.folder = folder
        self.zims = []                       # (short name, Archive)
        self.lock = threading.Lock()
        self.ok = False
        try:
            from libzim.reader import Archive
            for p in sorted(glob.glob(os.path.join(folder, "*.zim")), key=os.path.getsize, reverse=True):
                if time.time() - os.path.getmtime(p) < 180:
                    continue                                     # still downloading
                try:
                    a = Archive(p)
                    if a.has_fulltext_index:
                        self.zims.append((self._name(p), a))
                except Exception as e:                       # a half-downloaded or broken file
                    log.warning("Library: skipped %s (%s)", os.path.basename(p), e)
        except ImportError:
            log.info("Library: the 'libzim' package isn't installed, so no Kiwix files")
        for p in glob.glob(os.path.join(folder, "*.wiki.sqlite")):
            try:
                db = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
                done = db.execute("select v from meta where k='continue'").fetchone()
                name = db.execute("select v from meta where k='name'").fetchone()[0]
                db.close()
                if done and done[0] == "done":                   # still downloading otherwise
                    self.zims.append((name, WikiFile(p)))
            except Exception as e:
                log.warning("Library: skipped %s (%s)", os.path.basename(p), e)
        self.ok = bool(self.zims)
        if self.ok:
            log.info("Library: %s", ", ".join(n for n, _ in self.zims))

    @staticmethod
    def _name(path):
        b = os.path.basename(path).lower()
        if b.startswith("wikipedia"):
            return "Wikipedia"
        if "stackexchange" in b:
            return {"gaming": "Arqade", "superuser": "Super User", "rpg": "RPG Q&A",
                    "gamedev": "Game Dev Q&A"}.get(b.split(".")[0], b.split(".")[0].title() + " Q&A")
        known = {"superuser": "Super User", "wiktionary": "Wiktionary", "wikivoyage": "Wikivoyage",
                 "bulbagarden": "Bulbapedia", "stardewvalleywiki": "Stardew Valley Wiki",
                 "wiki.leagueoflegends": "League of Legends Wiki", "bindingofisaacrebirth": "Binding of Isaac Wiki",
                 "survivors": "Vampire Survivors Wiki", "riskofrain2": "Risk of Rain 2 Wiki"}
        for k, v in known.items():
            if b.startswith(k):
                return v
        b = re.sub(r"[_.](?:en|all|maxi|nopic|mini|full|\d{4}-\d\d).*$", "", b)
        b = re.sub(r"^wiki\.|\.wiki(?:\.gg)?$|wiki$|\.com$", "", b).replace("_", " ").replace(".", " ").strip()
        return b.title() + " Wiki"

    def wants(self, question, game=""):
        if not self.ok or not FACT_Q.search(question):
            return False
        if game and re.search(r"(?i)\bmy\b|\bnow\b", question) and not re.search(r"(?i)\byour?\b|\btoday\b|\bweather\b", question):
            return True                                # playing: "what counters my frame" is about the game
        return not NOT_FACT.search(question)

    def _articles(self, name, a, words, n, raw=()):
        if isinstance(a, WikiFile):
            return a.articles(words, n)
        from libzim.search import Query, Searcher
        from libzim.suggestion import SuggestionSearcher
        found = []
        for guess in ("_".join(words).capitalize(), "_".join(w.capitalize() for w in words)):
            try:                                                 # an article named exactly that: Roman_Empire
                if a.has_entry_by_path(guess):
                    found.append(guess)
                    break
            except Exception:
                pass
        for size in (4, 3, 2) if not found and raw else ():     # an article named like part of it: Tower_of_Babel
            small = ("of", "the", "and", "in", "a", "to", "for", "on")
            for i in range(len(raw) - size + 1):
                part = raw[i:i + size]
                if part[0] in STOP or part[-1] in STOP:
                    continue
                for guess in ("_".join(w if w in small else w.capitalize() for w in part), "_".join(part).capitalize()):
                    try:
                        if guess not in found and a.has_entry_by_path(guess):
                            found.append(guess)
                    except Exception:
                        pass
            if found:
                break
        for size in (3, 2, 1) if not found else ():
            for i in range(len(words) - size + 1 if size > 1 or len(words) <= 2 else 0):
                part = words[i:i + size]
                for guess in ("_".join(w.capitalize() for w in part), "_".join(part).capitalize()):
                    try:
                        if guess not in found and a.has_entry_by_path(guess):
                            found.append(guess)
                    except Exception:
                        pass
            if found:
                break
        found = found[:n]
        try:                                                     # titles first: "neutron star" -> Neutron star
            for path in SuggestionSearcher(a).suggest(" ".join(words)).getResults(0, 1):
                found.append(path)
        except Exception:
            pass
        try:
            for r in Searcher(a).search(Query().set_query(" ".join(words))).get_results(0, n + 1):
                p = r if isinstance(r, str) else getattr(r, "path", "")
                if p and p not in found and not p.lower().lstrip("a/").startswith("list_of"):
                    found.append(p)
        except Exception as e:
            log.debug("Library search failed in %s: %s", name, e)
        out = []
        for p in found[:n + 1]:
            try:
                e = a.get_entry_by_path(p)
                while e.is_redirect:
                    e = e.get_redirect_entry()
                item = e.get_item()
                if "html" not in item.mimetype:
                    continue
                out.append((e.title, _text(bytes(item.content))))
            except Exception:
                continue
        return out[:n]

    # libraries that only fit some questions
    ONLY_IF = {"Wiktionary": re.compile(r"(?i)\b(mean|meaning|define|definition|word|synonym|spell|pronounce)"),
               "Wikivoyage": re.compile(r"(?i)\b(travel|trip|visit|vacation|holiday|tourist|sightseeing)"),
               "Cooking Q&A": re.compile(r"(?i)\b(cook|bake|recipe|food|eat|kitchen|oven|fry|boil)")}

    # what people call a game when its wiki is named differently
    ALIASES = {"UESPWiki": ("skyrim", "oblivion", "morrowind", "elder scrolls"), "bg3.wiki": ("baldur's gate 3", "baldurs gate 3", "bg3", "baldur's gate"),
               "GTA Wiki": ("grand theft auto",), "Age of Empires Series Wiki": ("age of empires",),
               "Ghost Franchise Wiki": ("ghost of tsushima", "ghost of yotei"), "Megami Tensei Wiki": ("persona",),
               "Bulbapedia": ("pokemon",), "Pokémon Wiki": ("pokemon",), "Halo Alpha": ("halo",), "Escape from Tarkov Wiki": ("tarkov",),
               "Old School RuneScape Wiki": ("osrs",), "Warcraft Wiki": ("wow",), "Dead by Daylight Wiki": ("dbd",),
               "Truck Simulator Wiki": ("ets2",), "Warhammer 40K: Space Marine 2 Wiki": ("space marine", "space marines"),
               "Dark Souls Wiki": ("dark souls",), "Rainbow Six Wiki": ("siege",), "Path of Exile Wiki": ("poe",)}
    GENERAL = re.compile(r"Q&A$|^(Wikipedia|Wiktionary|Wikivoyage|Super User|Arqade|StrategyWiki|PCGamingWiki|Wikibooks Wiki|Wikiversity Wiki)$")

    def _named(self, name, q):
        """The words of the question that name this library's game ("elden ring"), or ""."""
        base = re.sub(r"(?i)\b(wiki|official|series|franchise)\b", "", name).strip(" .").lower()
        for p in (base, *base.split(": "), *self.ALIASES.get(name, ())):
            if len(p) > 2 and re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", q):
                return p
        return ""

    def knows(self, name, question, game=""):
        """True/False: is this a real thing in the game it's about (or in any game wiki)? None when there's no telling."""
        q = question.lower()
        wikis = [(n, a) for n, a in self.zims if not self.GENERAL.search(n)]
        named = [(n, a) for n, a in wikis if self._named(n, q)] or [(n, a) for n, a in wikis if game and self._named(n, game.lower())]
        if not named and game:
            return None                                          # a game there's no wiki for
        for t in dict.fromkeys((name, _TAIL.sub("", name))):
            for _, a in named or wikis:
                if not isinstance(a, WikiFile):
                    if named:
                        return None
                elif a.has(t):
                    return True
        return False

    def lookup(self, question, budget=MAX_NOTES, keep=3, game=""):
        """Short notes for a question from the best articles across all libraries, or "" if nothing fits."""
        if not self.ok:
            return ""
        words = [w for w in re.findall(r"[\w'+-]+", question.lower()) if w not in STOP and len(w) > 1]
        if not words:
            return ""
        q = question.lower()
        raw = re.findall(r"[\w'+-]+", q)
        found = []                                               # (score, library, title, paras)
        with self.lock:                                          # libzim archives aren't shared across threads
            games = {name: self._named(name, q) for name, _ in self.zims if not self.GENERAL.search(name)}
            any_named = any(games.values())
            playing = {name for name in games if game and self._named(name, game.lower())} if not any_named else set()
            game_words = {w for c in games.values() for w in re.findall(r"[\w'+-]+", c)}
            taken = set()
            for name, a in self.zims:
                gate = self.ONLY_IF.get(name)
                if gate and not gate.search(question):
                    continue
                is_game = name in games
                called = games.get(name, "")
                if is_game and any_named and not called:
                    continue                                       # asked about another game
                ask = words
                if called:                                         # its own pages rarely repeat the game's name
                    own = set(re.findall(r"[\w'+-]+", called))
                    ask = [w for w in words if w not in own] or words
                for title, paras in self._articles(name, a, ask, 2 if called or name == "Wikipedia" else 1, raw):
                    if not paras or (name, title) in taken:
                        continue
                    taken.add((name, title))
                    head = (title + " " + paras[0][:600]).lower()
                    tw = [w for w in re.findall(r"[\w'+-]+", title.lower()) if w not in STOP and w != "main"]
                    close = lambda w: w in tw or bool(difflib.get_close_matches(w, tw, 1, 0.8))   # noqa: E731  misheard: clump~clamp
                    in_title = sum(close(w) for w in ask)
                    cover = sum(w in head or close(w) for w in ask)
                    if not called and any_named and tw and set(tw) <= game_words:
                        continue                                   # the game's own article says nothing about the question
                    if cover < max(1, (len(ask) + 1) // 2) and not (called and in_title):
                        continue                                   # off-topic hit (most words missing up top)
                    exact = min(1.0, in_title / max(1, len(tw)))   # "Ender Dragon" beats "Elder (Dragon Village)"
                    score = cover + 2 * in_title + 3 * exact + (
                        4 if called else 3 if name in playing else -1.5 if is_game and exact < 1 else 1 if name == "Wikipedia" and exact == 1 else 0)
                    found.append((score, name, title, paras))
        found.sort(key=lambda f: -f[0])
        notes, used = [], 0
        for _, name, title, paras in found[:keep]:
            key = [w for w in words if w not in title.lower() and w not in name.lower()] or words   # what's asked about it
            hits = [p for p in paras[1:60] if sum(w in p.lower() for w in key) >= max(1, len(key) // 2)]
            if GET.search(question):                             # "how do I get it": the part that says where it comes from
                hits = [p for p in paras[1:80] if SOURCE_OF.search(p)][:2] + [h for h in hits if not SOURCE_OF.search(h)]
            body = " ".join([paras[0]] + hits[:3])               # the intro plus the most relevant parts
            room = min(budget - used, 1100)
            if room < 200:
                break
            body = body[:room].rsplit(" ", 1)[0]
            notes.append(f"[{name}: {title}] {body}")
            used += len(body)
        if notes:
            log.info("Library: %s for %r", ", ".join(n.split("]")[0][1:] for n in notes), question[:60])
        return "\n".join(notes)


# questions about one named thing: "where does the Pathos Clamp drop in warframe" -> Pathos Clamp
_ITEM_Q = [re.compile(p, re.I) for p in (
    r"\bwhere (?:does|do|can|could|would) (?:i|you|we) (?:get|find|farm|buy|unlock|craft) (?P<n>.+)",
    r"\bwhere (?:does|do|did) (?P<n>.+?) (?:drop|spawn|come from)\b", r"\bwhat (?:does|do) (?P<n>.+?) do\b",
    r"\b(?:how|where) (?:do i|do you|to|can i) (?:farm|get|craft|unlock|obtain|build) (?P<n>.+)",
    r"\bis (?P<n>.+?) (?:any )?(?:good|worth|viable|bad)\b", r"\bwhat drops (?P<n>.+)",
    r"\b(?:what is|what's|whats|who is|who's|whos|tell me about|explain) (?P<n>.+)")]
_CUT = re.compile(r"(?i)\s+(?:in|on|for|with|at|from|of the game|fast|faster|quickly|quick|solo|easily|early|right now|now|please|"
                  r"again|and|or|but|if|when|while|without|before|after|as|it|that|weak|worth|good)\b.*$")
_VAGUE = re.compile(r"(?i)\b(?:yourself|myself|it|this|that|these|those|he|she|they|them|him|her|my|your|you|i|we|me|best|better|more|some|any|"
                    r"thing|stuff|one|a lot|rid|there|here|to|way|difference|point|meaning|same|next|first|last)\b")
_TAIL = re.compile(r"(?i)\s+(?:blueprints?|bps?|parts?|sets?|mods?|relics?|weapons?|guns?|warframe|boss|enemy|quest|item|"
                   r"components?|build)$")


def item_name(question):
    """The one thing a question asks about by name, or "" when it doesn't name one."""
    q = re.sub(r"[?!.]+\s*$", "", question.strip())
    for p in _ITEM_Q:
        m = p.search(q)
        if m:
            n = re.sub(r"(?i)^(?:the|a|an)\s+", "", _CUT.sub("", m.group("n")).strip(" ,'\""))
            words = n.split()
            return n if 1 <= len(words) <= 5 and len(n) > 3 and not _VAGUE.search(n) else ""
    return ""


def mentions(name, text):
    """Is this name (or something that sounds like it: Pathos Clump ~ Pathos Clamp) in the text?"""
    words = re.findall(r"\w+", name.lower())
    low = re.findall(r"\w+", text.lower())
    if not words:
        return True
    for i in range(len(low) - len(words) + 1):
        if all(a == b or a.rstrip("s") == b.rstrip("s") or (len(a) > 3 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.75)
               for a, b in zip(words, low[i:i + len(words)])):
            return True
    return "".join(words) in "".join(low)                      # "ice storm" ~ "Icestorm"


class WikiFile:
    """A wiki saved by wikifetch.py: SQLite full-text search over plain-text pages."""
    def __init__(self, path):
        self.path = path

    def has(self, name):
        """Does this wiki mention the name anywhere (or have a page that sounds like it)?"""
        words = re.findall(r"\w+", name.lower())
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                tries = [" ".join(words), " ".join(words).rstrip("s"), "".join(words)]
                for t in dict.fromkeys(tries):
                    if db.execute("select 1 from pages where pages match ? limit 1", (f'"{t}"',)).fetchone():
                        return True
                heads = [w[:3] for w in words if len(w) > 3]    # misheard: compare with titles that start alike
                for h in heads:
                    for (title,) in db.execute("select title from pages where pages match ? limit 3000", (f"title : {h}*",)):
                        if len(title) < len(name) * 2 and mentions(name, title):
                            return True
                return False
            finally:
                db.close()
        except Exception as e:
            log.debug("Library name check failed in %s: %s", os.path.basename(self.path), e)
            return True                                          # can't tell: don't accuse anyone of inventing things

    def articles(self, words, n):
        words = [re.sub(r"[^\w]", "", w) for w in words]
        words = [w for w in words if w]
        if not words:
            return []
        out, seen = [], set()
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            queries = [" AND ".join(f'"{w}"' for w in words), " OR ".join(f'"{w}"' for w in words)]
            for q in queries:
                rows = db.execute("select rowid, title from pages where pages match ? "
                                  "order by bm25(pages, 8.0, 1.0) limit 20", (q,)).fetchall()
                rows += db.execute("select rowid, title from pages where pages match ? order by length(title) limit 10",
                                   ("title : (" + " OR ".join(f'"{w}"' for w in words) + ")",)).fetchall()

                def fit(row):                                     # "Malenia" or "Hunter's Mark" before pages that mention them
                    tw = [w for w in re.findall(r"[^\W_]+", row[1].lower()) if w not in STOP and w != "main"]   # "Brysko/Main"
                    hit = sum(w in tw for w in words)
                    return -(2 * hit + hit / max(1, len(tw)))
                for rowid, title in sorted(rows, key=fit)[:n + 2]:
                    if title in seen:
                        continue
                    seen.add(title)
                    body = db.execute("select body from pages where rowid = ?", (rowid,)).fetchone()[0]
                    paras = [x.strip() for x in body.split("\n") if len(x.strip()) > 2
                             and not re.search(r"(?i)\.(png|jpe?g|gif|webp|svg)\b", x)]
                    joined, cur = [], ""
                    for x in paras:                               # glue short wiki lines into paragraphs
                        cur = (cur + " " + x).strip()
                        if len(cur) > 120:
                            joined.append(cur)
                            cur = ""
                    if cur:
                        joined.append(cur)
                    out.append((title, joined))
                if len(out) >= n:
                    break
            db.close()
        except Exception as e:
            log.debug("Library search failed in %s: %s", os.path.basename(self.path), e)
        return out[:n]


def prompt_with(notes, prompt):
    return (prompt + "\n\n[Notes from your offline library - answer from these if they cover the question, in a few "
            "friendly sentences, and name the article in words (no links, no SOURCE lines). If they don't cover it, answer as usual.]\n"
            + notes)
