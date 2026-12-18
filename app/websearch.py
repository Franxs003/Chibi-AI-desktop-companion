"""Free web search for local-model mode (no account or API key): DuckDuckGo's plain HTML page.
Only the search words are sent - nothing else about you or your PC."""
import html
import re
import urllib.parse
import urllib.request

from storage import log

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ChibiAIDesktopCompanion/1.0"}


def _clean(s):
    return html.unescape(re.sub(r"<.*?>", "", s)).strip()


def search(query, n=5, timeout=15):
    """[(title, url, snippet)] - empty list if offline or blocked."""
    url = "https://lite.duckduckgo.com/lite/?" + urllib.parse.urlencode({"q": query})
    try:
        page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read().decode(
            "utf-8", "replace")
    except Exception as e:
        log.warning("Web search failed: %r", e)
        return []
    out = []
    for m in re.finditer(r"<a[^>]*href=\"([^\"]+)\"[^>]*class='result-link'>(.*?)</a>.*?class='result-snippet'>(.*?)</td>",
                         page, re.S):
        link = html.unescape(m.group(1))
        if link.startswith("//"):
            link = "https:" + link
        q = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("uddg")
        if q:
            link = q[0]
        if "duckduckgo.com/y.js" in link:          # ads
            continue
        out.append((_clean(m.group(2)), link, _clean(m.group(3))))
        if len(out) >= n:
            break
    return out


def weather(place, timeout=15):
    """Current weather and the next days for a place, from wttr.in (free, no key). '' if it failed."""
    url = "https://wttr.in/" + urllib.parse.quote(place or "") + "?format=j1"
    try:
        import json
        d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read())
        c = d["current_condition"][0]
        lines = [f"Now in {place or 'your area'}: {c['weatherDesc'][0]['value']}, {c['temp_C']}°C "
                 f"(feels {c['FeelsLikeC']}°C), humidity {c['humidity']}%, wind {c['windspeedKmph']} km/h"]
        for day in d.get("weather", [])[:3]:
            rain = max(int(h.get("chanceofrain", 0)) for h in day.get("hourly", [{}]))
            lines.append(f"{day['date']}: {day['mintempC']}-{day['maxtempC']}°C, "
                         f"{day['hourly'][4]['weatherDesc'][0]['value']}, rain chance up to {rain}%")
        return "\n".join(lines)
    except Exception as e:
        log.warning("Weather lookup failed: %r", e)
        return ""


def youtube_results_url(query):
    return "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})


def _yt_json_str(s):
    import json
    try:
        return json.loads('"' + s + '"')
    except ValueError:
        return s


def _views(text):
    """'71,205 views' / '1.2M views' / '13K watching' -> number."""
    m = re.search(r"([\d.,]+)\s*([KMB]?)", text or "")
    if not m:
        return 0
    n = float(m.group(1).replace(",", "")) if m.group(2) else float(re.sub(r"[.,]", "", m.group(1)))
    return int(n * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)])


def _age_days(text):
    """'8mo ago', '1 year ago', 'Streamed 4d ago', '3 hours ago' -> days (None if unknown)."""
    m = re.search(r"(\d+)\s*(s|sec|second|mi?n|minute|h|hour|d|day|w|week|mo|month|y|year)", text or "")
    if not m:
        return None
    unit = m.group(2)
    per = {"s": 0, "sec": 0, "second": 0, "m": 0, "mn": 0, "min": 0, "minute": 0, "h": 1 / 24, "hour": 1 / 24,
           "d": 1, "day": 1, "w": 7, "week": 7, "mo": 30, "month": 30, "y": 365, "year": 365}.get(unit, 0)
    return int(m.group(1)) * per


def youtube_search(query, newest=False, timeout=10):
    """[{id, title, channel, views, age_days, live}] from YouTube's public results page ([] if offline/blocked).
    Only the search words are sent (no account, no key). newest=True asks YouTube to sort by upload date."""
    headers = dict(UA, **{"Accept-Language": "en-US,en;q=0.8",
                          "Cookie": "SOCS=CAI; CONSENT=YES+"})      # skip the EU cookie-consent page
    url = youtube_results_url(query) + ("&sp=CAI%253D" if newest else "")
    try:
        page = urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                      timeout=timeout).read().decode("utf-8", "replace")
    except Exception as e:
        log.warning("YouTube search failed: %r", e)
        return []
    out, seen = [], set()
    # each result is a "videoRenderer"; ads, shorts shelves and channels use other renderers
    marks = list(re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})"', page))
    for i, m in enumerate(marks):
        vid = m.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        chunk = page[m.start(): marks[i + 1].start() if i + 1 < len(marks) else m.start() + 8000]
        g = lambda p: (re.search(p, chunk) or [None, ""])[1]   # noqa: E731
        title = _yt_json_str(g(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"'))
        if not title:
            continue
        views = g(r'"viewCountText":\{"simpleText":"([^"]*)"') or g(r'"viewCountText":\{"runs":\[\{"text":"([^"]*)"')
        age = g(r'"publishedTimeText":\{"simpleText":"([^"]*)"')
        live = ("BADGE_STYLE_TYPE_LIVE_NOW" in chunk or "watching" in views or "upcomingEventData" in chunk
                or age.lower().startswith("streamed"))
        out.append({"id": vid, "title": title, "views": _views(views), "age_days": _age_days(age), "live": live,
                    "channel": _yt_json_str(g(r'"ownerText":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"'))})
        if len(out) >= 20:
            break
    return out


def youtube_videos(query, n=5, timeout=10):
    """[(video_id, title)] best match first (kept for older callers)."""
    return [(v["id"], v["title"]) for v in youtube_search(query, timeout=timeout)[:n]]


def _words(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return set(re.findall(r"[a-z0-9]+", s))


ORDER_WORDS = {
    "newest": r"\b(latest|newest|new|recent|last|most recent|ultimo|nuevo|reciente)\b",
    "oldest": r"\b(first|oldest|earliest|primer|primero|mas antiguo)\b",
    "popular": r"\b(most popular|most viewed|popular|best|famous|top|mas visto|famoso)\b",
}
FILLER = r"\b(video|videos|vid|the|a|an|of|from|by|on|youtube|channel|some|stuff|please|el|la|de|del|un|una)\b"


def pick_video(query, results, order="best"):
    """The result a person most likely means. order: best / newest / oldest / popular."""
    import math
    if not results:
        return None
    q = _words(re.sub(FILLER, " ", query, flags=re.I))
    # a channel the query names ("wildhater paranormal" -> WildHater's videos)
    def names(r):                                   # "WildHater" is named by "wild hater" or "wildhater"
        cw = _words(r["channel"])
        joined = "".join(re.findall(r"[a-z0-9]+", " ".join(sorted(cw))))
        return cw and (cw & q - {"music", "official", "tv", "channel"} or (len(joined) > 3 and joined in "".join(sorted(q)))
                       or any(len(w) >= 5 and w in joined for w in q))   # misheard: "hater" -> WildHater
    chan = [r for r in results if r["channel"] and names(r)]
    named = {r["channel"] for r in chan}
    pool = chan or results
    rest = q - set().union(*(_words(c) for c in named)) if named else q
    if order in ("newest", "oldest"):
        dated = [r for r in pool if r["age_days"] is not None and not r["live"]] or pool
        key = (lambda r: r["age_days"] or 0) if order == "newest" else (lambda r: -(r["age_days"] or 0))
        topical = [r for r in dated if not rest or _words(r["title"]) & rest] or dated
        return min(topical, key=key)

    def score(r):
        t = _words(r["title"]) | _words(r["channel"])
        s = 3.0 * len(t & rest) / max(1, len(rest)) + (2 if r["channel"] in named else 0)
        s += math.log10(r["views"] + 10) * (1.5 if order == "popular" else 0.6)
        if r["live"]:
            s -= 6                                  # a live stream or premiere is rarely what's meant
        if r["age_days"] is not None and r["age_days"] < 2:
            s -= 1.5                                # brand-new uploads float to the top of search
        return s - results.index(r) * 0.15          # YouTube's own order still counts a little
    return max(pool, key=score)


def youtube_pick(query, order=None):
    """(video, order used) for what the user asked; order words in the query ('latest', 'first') are understood."""
    order = order if order in ORDER_WORDS else None
    if not order:
        order = next((o for o, p in ORDER_WORDS.items() if re.search(p, query, re.I)), "best")
    clean = re.sub(ORDER_WORDS.get(order, "$^"), " ", query, flags=re.I)
    clean = re.sub(r"\s+", " ", clean).strip() or query
    results = youtube_search(clean, newest=(order == "newest"))
    v = pick_video(clean, results, order)
    if v:
        log.info("YouTube %r (%s) -> %s | %s | %s views | %s days | live=%s", query, order, v["id"], v["channel"],
                 v["views"], v["age_days"], v["live"])
    return v, order


def as_context(results):
    """The results as text a model can read."""
    return "\n".join(f"[{i + 1}] {t} ({u})\n{s}" for i, (t, u, s) in enumerate(results))
