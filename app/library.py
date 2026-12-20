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

    def wants(self, question):
        return self.ok and bool(FACT_Q.search(question)) and not NOT_FACT.search(question)

    def _articles(self, name, a, words, n):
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

    def lookup(self, question, budget=MAX_NOTES, keep=3):
        """Short notes for a question from the best articles across all libraries, or "" if nothing fits."""
        if not self.ok:
            return ""
        words = [w for w in re.findall(r"[\w'+-]+", question.lower()) if w not in STOP and len(w) > 1]
        if not words:
            return ""
        q = question.lower()
        found = []                                               # (score, library, title, paras)
        with self.lock:                                          # libzim archives aren't shared across threads
            for name, a in self.zims:
                gate = self.ONLY_IF.get(name)
                if gate and not gate.search(question):
                    continue
                named = any(w in q for w in name.lower().replace("q&a", "").split() if len(w) > 3)
                for title, paras in self._articles(name, a, words, 1 if not named and name != "Wikipedia" else 2):
                    if not paras:
                        continue
                    head = (title + " " + paras[0][:600]).lower()
                    tw = re.findall(r"\w+", title.lower())
                    cover = sum(w in head or bool(difflib.get_close_matches(w, tw, 1, 0.75)) for w in words)  # misheard: clump~clamp
                    if cover < max(1, (len(words) + 1) // 2):
                        continue                                   # off-topic hit (most words missing up top)
                    score = cover + 2 * sum(w in title.lower() for w in words) + (3 if named else 0)
                    found.append((score, name, title, paras))
        found.sort(key=lambda f: -f[0])
        notes, used = [], 0
        for _, name, title, paras in found[:keep]:
            key = [w for w in words if w not in title.lower() and w not in name.lower()] or words   # what's asked about it
            hits = [p for p in paras[1:60] if sum(w in p.lower() for w in key) >= max(1, len(key) // 2)]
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


class WikiFile:
    """A wiki saved by wikifetch.py: SQLite full-text search over plain-text pages."""
    def __init__(self, path):
        self.path = path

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
                for title, body in db.execute("select title, body from pages where pages match ? "
                                              "order by bm25(pages, 8.0, 1.0) limit ?", (q, n + 2)):
                    if title in seen:
                        continue
                    seen.add(title)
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
