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
                whole = bool(done and done[0] == "done")
                some = whole or db.execute("select max(rowid) from pages").fetchone()[0] or 0
                db.close()
                if whole or some > 500:                          # half a wiki is better than none
                    self.zims.append((name, WikiFile(p, whole)))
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
            return a.articles(words, n, raw)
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
    ALIASES = {"UESPWiki": ("skyrim", "oblivion", "morrowind", "elder scrolls"), "Elder Scrolls": ("skyrim", "oblivion", "morrowind"), "bg3.wiki": ("baldur's gate 3", "baldurs gate 3", "bg3", "baldur's gate"),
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
            if p == "path of exile" and re.search(r"path of exile (?:2|ii)\b", q):
                continue                                         # the second game has its own wiki
            if len(p) > 2 and re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", q):
                return p
        return ""

    def covers(self, game):
        """Is there a wiki for this game (by its window title)?"""
        if re.search(r"(?i)path of exile (?:2|ii)\b", game):    # not the first game's wiki
            return any(re.search(r"(?i)path of exile 2", n) for n, _ in self.zims)
        return any(self._named(n, game.lower()) for n, _ in self.zims if not self.GENERAL.search(n))

    def knows(self, name, question, game=""):
        """True/False: is this a real thing in the game it's about (or in any game wiki)? None when there's no telling."""
        q = question.lower()
        wikis = [(n, a) for n, a in self.zims if not self.GENERAL.search(n)]
        named = [(n, a) for n, a in wikis if self._named(n, q)] or [(n, a) for n, a in wikis if game and self._named(n, game.lower())]
        if not named and game:
            return None                                          # a game there's no wiki for
        # "Pyreblaster's maximum range", "durability of the Fenris Set": the thing itself is what has to exist
        tries = [name, _TAIL.sub("", name), re.split(r"(?i)['\u2019]s\s", name)[0], re.split(r"(?i)\bof (?:the |a )?", name)[-1]]
        for t in dict.fromkeys(x.strip() for x in tries if len(x.strip()) > 2):
            for _, a in named or wikis:
                if not isinstance(a, WikiFile):
                    if named:
                        return None
                elif a.has(t):
                    return True
        for n, a in self.zims:                                   # a real thing outside the game wikis (an old game, a person...)
            if n == "Wikipedia" and not named:
                with self.lock:
                    for t in ("_".join(w.capitalize() for w in name.split()), "_".join(name.split()).capitalize(), "_".join(name.split())):
                        try:
                            if a.has_entry_by_path(t):
                                return True
                        except Exception:
                            pass
        return None if any(not getattr(a, "whole", True) for _, a in named) else False

    def explain(self, name, game):
        """One line on what a word on a game's screen is, even when it has no page ("Headliner": a rank), or ""."""
        for n, a in self.zims:
            if isinstance(a, WikiFile) and not self.GENERAL.search(n) and game and self._named(n, game.lower()):
                got = a.line_about(name)
                if got:
                    return got
        return ""

    def lookup(self, question, budget=MAX_NOTES, keep=3, game="", only_game=False):
        """Short notes for a question from the best articles across all libraries, or "" if nothing fits.
        only_game: it's about what is on the screen, so other games' wikis can't be right."""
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
                if only_game and not called and name not in playing and (is_game or playing):
                    continue                                       # "Atlas Prime" is also a star system elsewhere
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
        if any(f[1] in playing for f in found):                  # the game they're in knows it: leave other games out
            found = [f for f in found if f[1] in playing or f[1] not in games]
        found.sort(key=lambda f: -f[0])
        notes, used = [], 0
        top = found[0][0] if found else 0
        for score, name, title, paras in found[:keep]:
            if notes and score < top * 0.55:
                break                                            # a much weaker match only distracts
            room = min(budget - used, 1500 if not notes else 700)
            if room < 200:
                break
            key = [w for w in words if w not in title.lower() and w not in name.lower()] or words   # what's asked about it
            body = best_parts(paras, key, question, room)
            notes.append(f"[{name}: {title}] {body}")
            used += len(body)
        if notes:
            log.info("Library: %s for %r", ", ".join(n.split("]")[0][1:] for n in notes), question[:60])
        return "\n".join(notes)


# what an answer to a question looks like, so the right part of a long page is found: (question, words in the answer)
_LOOKS = [(re.compile(q, re.I), re.compile(a, re.I)) for q, a in (
    (r"\b(where|get|find|farm|obtain|unlock|drop|buy|located?|spawn|acquire|craft|come from)\b",
     r"\b(locat\w+|found|find|obtain\w*|acqui\w+|drop\w*|reward\w*|purchas\w*|buy|bought|sold|sells|vendor|merchant|unlock\w*|craft\w*|"
     r"blueprints?|spawns?|appears?|chest|quest|defeat\w*|region|area|near|inside|loot\w*|biome|earned|chance)\b"),
    (r"\b(how (?:much|many|long|far|often)|cost|price|damage|range|level|health|number|percent|chance|duration|cooldown|timer|when)\b", r"\d"),
    (r"\b(weak\w*|counter|beat|kill|defeat|resist\w*|fight|strateg\w+)\b",
     r"\b(weak\w*|vulnerable|resist\w*|immune|dodge|attacks?|strateg\w+|fire|frost|poison|lightning|stagger\w*|damage|tips?)\b"),
    (r"\b(what (?:does|do|is|are)|effect|ability|abilities|use for|used for)\b",
     r"\b(increas\w+|grants?|gives?|deals?|allows?|reduc\w+|effect\w*|used|causes?|provides?|restores?|abilit\w+)\b"))]


def best_parts(paras, key, question, room):
    """The passages of a page that answer the question, in page order; the opening lines come along for context."""
    parts = []
    for p in paras[:400]:                                        # long paragraphs in pieces, so one can't eat all the room
        while len(p) > 420:
            cut = max(p.rfind(". ", 150, 400), p.rfind("; ", 150, 400), p.rfind("\n", 150, 400))
            cut = cut + 1 if cut > 0 else p.rfind(" ", 0, 400) if " " in p[:400] else 400
            parts.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            parts.append(p)
    if not parts:
        return ""
    low = [p.lower() for p in parts]
    stems = {w: w[:max(4, len(w) - 2)] if len(w) > 4 else w for w in key}
    seen_in = {w: sum(s in x for x in low) for w, s in stems.items()}
    looks = [a for q, a in _LOOKS if q.search(question)]
    scored = []
    for i, x in enumerate(low):
        s = sum(1 + 2 / seen_in[w] for w, st in stems.items() if seen_in[w] and st in x)       # rare words count more
        s += sum(min(2.5, 0.8 * len(set(a.findall(x)))) for a in looks)
        s += 0.8 if i < 3 else 0                                 # pages open with the point
        s -= 1.5 if re.search(r"\b(update \d|hotfix|patch notes|introduced in|version history|references:|gallery:|trivia:)", x) else 0
        scored.append((s, -i))
    first = parts[0][:260 if len(parts) > 1 else room].rsplit(" ", 1)[0] if len(parts[0]) > 260 else parts[0]
    left, chosen = room - len(first), {0}
    for s, i in sorted(scored, reverse=True):
        i = -i
        if i in chosen and len(first) == len(parts[0]) or s <= 0:
            continue
        if len(parts[i]) <= left:
            chosen.add(i)
            left -= len(parts[i]) - (len(first) if i == 0 else 0)
            if i == 0:
                first = parts[0]
        if left < 60:
            break
    return " ".join(first if i == 0 else parts[i] for i in sorted(chosen))[:room + 40]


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
    def __init__(self, path, whole=True):
        self.path, self.whole = path, whole                      # whole: False while it's still downloading

    def named_in(self, raw):
        """Titles that the question says word for word ("the mimic", "interstate 2"), longest first."""
        out = []
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                raw = [w for w in re.findall(r"\w+", " ".join(raw))]
                for size in range(min(6, len(raw)), 0, -1):
                    for i in range(len(raw) - size + 1):
                        part = raw[i:i + size]
                        if part[-1] in STOP or all(w in STOP for w in part) or (size == 1 and len(part[0]) < 4):
                            continue
                        if any(set(part) <= set(d) for _, d in out):
                            continue                             # inside a longer title already found
                        tries = [part] + ([part[:-1] + [part[-1][:-1]]] if part[-1].endswith("s") else [])
                        for t in tries:
                            hit = [r for r in db.execute("select rowid, title from pages where pages match ? order by length(title) "
                                                         "limit 8", ('title : "' + " ".join(t) + '"',))
                                   if [w for w in re.findall(r"\w+", r[1].lower())
                                       if w not in ("the", "a", "main")] == [w for w in t if w not in ("the", "a")]]
                            if hit:
                                out.append((hit[0], part))
                                break
            finally:
                db.close()
        except Exception as e:
            log.debug("Title check failed in %s: %s", os.path.basename(self.path), e)
        return [r for r, _ in out][:2]

    def line_about(self, name):
        """The most telling sentence with this name in it."""
        words = re.findall(r"\w+", name.lower())
        if not words or all(w in STOP for w in words):
            return ""
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                rows = db.execute("select title, body from pages where pages match ? order by rank limit 25",
                                  ('"' + " ".join(words) + '"',)).fetchall()
            finally:
                db.close()
        except Exception as e:
            log.debug("No line about %s: %s", name, e)
            return ""
        find, best = re.compile(r"(?i)\b" + r"\W+".join(words) + r"\b"), (0, "")
        for title, body in rows:
            for s in re.split(r"\n|(?<=[.!?])\s", body):
                m = find.search(s)
                if not m or len(s) > 400 or '"' in s:
                    continue
                near = s[max(0, m.start() - 25):m.end() + 30]
                score = (4 * bool(re.search(r"(?i)\b(rank|tier|level|title)\b[^.]{0,8}$", s[max(0, m.start() - 25):m.start()]))
                         + 3 * bool(re.match(r"(?i)\W*(?:\([^)]*\)\W*)?(?:is|are) (?:an?|the)\b", s[m.end():]))
                         + bool(re.search(r"(?i)\b(currency|resource|mission|mode|faction|syndicate|weapon)\b", near))
                         + (m.group()[:1].isupper()) - ("Quotes" in title) + 0.5 * (len(s) > 40))
                if score > best[0]:
                    best = (score, f"{title}: {s.strip(' -*')[:220]}")
        return best[1] if best[0] >= 3 else ""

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

    def articles(self, words, n, raw=()):
        words = [re.sub(r"[^\w]", "", w) for w in words]
        words = [w for w in words if w]
        if not words:
            return []
        out, seen = [], set()
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            queries = [" AND ".join(f'"{w}"' for w in words), " OR ".join(f'"{w}"' for w in words)]
            exact = self.named_in(raw) if raw else []
            for q in queries:
                rows = db.execute("select rowid, title from pages where pages match ? "
                                  "order by bm25(pages, 8.0, 1.0) limit 20", (q,)).fetchall()
                rows += db.execute("select rowid, title from pages where pages match ? order by length(title) limit 10",
                                   ("title : (" + " OR ".join(f'"{w}"' for w in words) + ")",)).fetchall()

                def fit(row):                                     # "Malenia" or "Hunter's Mark" before pages that mention them
                    tw = [w for w in re.findall(r"[^\W_]+", row[1].lower()) if w not in STOP and w != "main"]   # "Brysko/Main"
                    hit = sum(w in tw for w in words)
                    return -(2 * hit + hit / max(1, len(tw)))
                for rowid, title in exact + sorted(rows, key=fit)[:n + 2]:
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
