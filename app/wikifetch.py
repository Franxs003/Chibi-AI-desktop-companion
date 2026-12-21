"""Downloads MediaWiki sites (game wikis) into a searchable file for her offline library.

Polite: the wiki's official API, 50 pages per request, at most one request a second, resumable.
Each wiki becomes <library>/<name>.wiki.sqlite (SQLite full-text search), read by library.py.
Run:  python wikifetch.py <library folder> [--games]  [wiki api urls...]
"""
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request

UA = "chibi-companion-offline-library/1.0 (personal offline copy; 1 request/s)"
GENERAL = {
    "StrategyWiki": "https://strategywiki.org/w/api.php",
    "PCGamingWiki": "https://www.pcgamingwiki.com/w/api.php",
}
KNOWN_GAMES = {            # games whose best wiki isn't <name>.fandom.com
    "warframe": ["https://wiki.warframe.com/api.php"],
    "warhammer 40000 space marine 2": ["https://spacemarine2.fandom.com/api.php",
                                       "https://warhammer40k.fandom.com/api.php"],
    "holocure save the fans": ["https://holocure.fandom.com/api.php"],
    "euro truck simulator 2": ["https://truck-simulator.fandom.com/api.php"],
}
KNOWN_GAMES["path of exile 2"] = ["https://www.poe2wiki.net/api.php"]
KNOWN_GAMES["path of exile"] = ["https://www.poewiki.net/api.php"]
SKIP_GAMES = ("redistributable", "steamworks", "soundtrack", "dedicated server", "sdk")


PACE = {}                  # host -> seconds between requests, when it asked us to slow down


def get(api, **params):
    params.update(format="json", formatversion="2")
    url = api + "?" + urllib.parse.urlencode(params)
    for attempt in range(9):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            code = getattr(e, "code", None)
            if code and 400 <= code < 500 and code != 429:
                raise                                          # no such wiki: don't keep asking
            wait = min(300, 15 * 2 ** attempt)                 # a busy or strict site: back off properly
            try:
                wait = max(wait, min(900, int(e.headers.get("Retry-After") or 0)))
            except Exception:
                pass
            PACE[urllib.parse.urlparse(api).netloc] = 4.0      # and stay slower there from now on
            print(f"  retry in {wait}s ({type(e).__name__})", flush=True)
            time.sleep(wait)
    raise RuntimeError("wiki not answering: " + api)


def quick_info(api):
    """Like site_info, but one short try: for guessing addresses."""
    try:
        url = api + "?action=query&meta=siteinfo&siprop=general%7Cstatistics&format=json"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=12) as r:
            d = json.load(r)["query"]
        return d["general"]["sitename"], d["statistics"]["articles"]
    except Exception:
        return None, 0


def find_wiki(game):
    """The best wiki for a game by its window title: (name, api, articles), or None. Only looks at known wiki hosts."""
    clean = re.sub(r"[™®©]|\(\d{4}\)", "", game).lower()
    key = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", clean.replace("'", ""))).strip()
    if len(key) < 3 or any(s in key for s in SKIP_GAMES):
        return None
    if key in KNOWN_GAMES:
        tries = list(KNOWN_GAMES[key])
    else:
        names = [key, re.sub(r"\s+(\d+|[ivx]+)$", "", key)]                                   # "left 4 dead 2" -> left4dead
        if ":" in clean or " - " in clean:                                                    # subtitle or series left out
            parts = [re.sub(r"[^a-z0-9 ]+", " ", x).strip() for x in re.split(r":| - ", clean)]
            names += [" ".join(parts[0].split()), " ".join(parts[-1].split())]
        names += [re.sub(r"^star wars ", "", key)]
        slugs = list(dict.fromkeys(re.sub(r"[^a-z0-9]", "", n) for n in names if len(n) > 2))
        tries = [f"https://{s}.{host}/api.php" for s in slugs[:4] for host in ("fandom.com", "wiki.gg")]
    best = None
    words = {w for w in key.split() if len(w) > 2 and w not in ("the", "and", "for", "star", "wars", "game", "edition")} or set(key.split())
    for api in tries:
        site, n = quick_info(api)
        if not site or n < 30:
            continue
        if key not in KNOWN_GAMES and not words & set(re.findall(r"[a-z0-9]+", site.lower())):
            continue                                                                          # some other thing by that name
        if not best or n > best[2]:
            best = (site, api, n)
    return best


def site_info(api):
    try:
        d = get(api, action="query", meta="siteinfo", siprop="general|statistics")["query"]
        return d["general"]["sitename"], d["statistics"]["articles"]
    except Exception:
        return None, 0


KEEP_TEMPLATES = re.compile(r"(?i)^(game data/|fixbox|fixbox/fix|ii|--|code|term|file|p\||path)")


_LAYOUT = re.compile(r"(?i)^(image|img|icon|width|height|size|align|style|class|colou?r|bg|caption|theme|navbox|main|see ?also|toc|"
                     r"clear|stub|quote|lang|cite|ref|gallery|tabs?|title ?colou?r|file|audio|sound|video|sort|default|name ?space)\b")


def _template(m):
    """Most templates are layout - dropped. Data templates (PCGamingWiki's save paths, fixes...) keep their values."""
    inner = m.group(0)[2:-2]
    parts = [x.strip() for x in inner.split("|")]
    if not KEEP_TEMPLATES.match(parts[0] + "|"):
        named = [re.match(r"^([A-Za-z][\w ]{1,30}?)\s*=\s*(.+)$", x, re.S) for x in parts[1:]]
        facts = [(k.group(1).replace("_", " ").strip(), re.sub(r"\s+", " ", k.group(2)).strip()) for k in named if k]
        facts = [f"{k}: {v}" for k, v in facts if v and len(v) < 160 and not _LAYOUT.match(k)
                 and not re.search(r"(?i)\.(png|jpe?g|gif|webp|svg|ogg|mp3)", v)]
        if len(facts) >= 2:                                    # an info box: cost, health, where it drops...
            return "\n" + "; ".join(facts[:40]) + ".\n"
        plain_args = [x for x in parts[1:] if x and "=" not in x and len(x) < 60 and not re.search(r"(?i)\.(png|jpe?g|svg)", x)]
        if len(parts) <= 3 and len(plain_args) == 1 and not _LAYOUT.match(parts[0]):
            return " " + plain_args[0] + " "                   # {{Coin|25}} in the middle of a sentence
        return " "
    vals = [re.sub(r"^[\w ]+=\s*", "", x) for x in parts[1:]]
    vals = [v for v in vals if v and len(v) < 400 and not re.fullmatch(r"(?i)true|false|yes|no|unknown|n/a|\d+", v)]
    return " " + ", ".join(vals) + " " if vals else " "


def plain(wikitext):
    """Wiki markup -> readable text (good enough for search and notes)."""
    t = re.sub(r"(?s)<!--.*?-->|<ref[^>]*/>|<ref.*?</ref>|<gallery.*?</gallery>", "", wikitext)
    t = re.sub(r"(?im)^.*\.(png|jpe?g|gif|webp|svg)\b.*$", "", t)
    # links first: their | would split the templates around them
    t = re.sub(r"\[\[(?:File|Image|Category|Media):[^\]]*\]\]", "", t, flags=re.I)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", t)
    for _ in range(4):                                         # nested templates/tables, innermost first
        t = re.sub(r"\{\{[^{}]*\}\}", _template, t)
        t = re.sub(r"(?s)\{\|[^{}]*?\|\}", " ", t)
    t = re.sub(r"\[https?://\S+ ([^\]]*)\]|\[https?://\S+\]", r"\1", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"^=+\s*(.*?)\s*=+\s*$", r"\n\1:", t, flags=re.M)
    t = re.sub(r"^[*#:;]+\s*", "- ", t, flags=re.M)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def fetch(api, folder, name=None):
    sitename, articles = site_info(api)
    if not sitename:
        print("skip (no answer):", api, flush=True)
        return None
    name = name or sitename
    safe = re.sub(r"[^\w]+", "_", name).strip("_")
    path = os.path.join(folder, safe + ".wiki.sqlite")
    db = sqlite3.connect(path)
    db.execute("create table if not exists meta(k text primary key, v text)")
    db.execute("create virtual table if not exists pages using fts5(title, body)")
    db.execute("insert or replace into meta values('name', ?), ('api', ?)", (name, api))
    row = db.execute("select v from meta where k='continue'").fetchone()
    if row and row[0] == "done":
        print(f"{name}: already complete", flush=True)
        return path
    cont = json.loads(row[0]) if row else {}
    have = db.execute("select count(*) from pages").fetchone()[0]
    print(f"{name}: about {articles} articles, {have} saved so far", flush=True)
    while True:
        t0 = time.time()
        d = get(api, action="query", generator="allpages", gapnamespace=0, gapfilterredir="nonredirects",
                gaplimit=50, prop="revisions", rvprop="content", rvslots="main", **cont)
        for p in (d.get("query") or {}).get("pages", []):
            revs = p.get("revisions") or []
            if not revs:
                continue
            body = plain(revs[0].get("slots", {}).get("main", {}).get("content", "") or revs[0].get("content", ""))
            if len(body) > 80:
                db.execute("insert into pages values(?, ?)", (p["title"], body))
                have += 1
        cont = d.get("continue") or {}
        db.execute("insert or replace into meta values('continue', ?)", (json.dumps(cont) if cont else "done",))
        db.commit()
        if have % 1000 < 50:
            print(f"  {name}: {have} pages", flush=True)
        if not cont:
            break
        time.sleep(max(0, PACE.get(urllib.parse.urlparse(api).netloc, 1.0) - (time.time() - t0)))             # at most one request a second
    db.execute("insert into pages(pages) values('optimize')")
    db.commit()
    db.close()
    print(f"{name}: done, {have} pages, {os.path.getsize(path) / 2**20:.0f} MB", flush=True)
    return path


def game_wikis():
    """Wiki APIs for the Steam games installed on this PC."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import steamctl
    out = []
    for app_id, title in steamctl.installed().items():
        key = re.sub(r"[^a-z0-9 ]+", "", title.lower().replace(",", "")).strip()
        key = re.sub(r"\s+", " ", key)
        if any(s in key for s in SKIP_GAMES):
            continue
        if key in KNOWN_GAMES:
            out += [(title, a) for a in KNOWN_GAMES[key]]
            continue
        for slug in (re.sub(r"[^a-z0-9]", "", key), re.sub(r"[^a-z0-9]", "", key.split(" ")[0])):
            api = f"https://{slug}.fandom.com/api.php"
            site, n = site_info(api)
            if site and n >= 30:
                out.append((title, api))
                break
            time.sleep(1)
        else:
            print("no wiki found for", title, flush=True)
    return out


if __name__ == "__main__":
    folder = sys.argv[1]
    todo = []
    if "--games" in sys.argv:
        todo += [(None, api) for _, api in game_wikis()]
    if "--general" in sys.argv:
        todo += [(n, a) for n, a in GENERAL.items()]
    todo += [(None, a) for a in sys.argv[2:] if a.startswith("http")]
    failed = []
    for n, api in todo:
        try:
            fetch(api, folder, n)
        except Exception as e:
            print("FAILED", api, type(e).__name__, e, flush=True)
            failed.append(api)
    print("=== all wikis done ===" if not failed else f"=== NOT finished: {', '.join(failed)} - run again to go on ===", flush=True)
