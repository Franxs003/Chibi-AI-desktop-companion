"""Free web search for local-model mode (no account or API key): DuckDuckGo's plain HTML page.
Only the search words are sent - nothing else about you or your PC."""
import html
import os
import re
import urllib.parse
import urllib.request

from storage import log, DATA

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


def weather_data(place, timeout=12):
    """wttr.in data for a place (free, no key), or None."""
    url = "https://wttr.in/" + urllib.parse.quote(place or "") + "?format=j1"
    try:
        import json
        return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read())
    except Exception as e:
        log.warning("Weather lookup failed: %r", e)
        return None


def weather_line(d, day="today", place=""):
    """One friendly bubble line from weather_data()."""
    icon = lambda desc: ("⛈️" if "thunder" in desc else "🌧️" if re.search("rain|drizzle|shower", desc) else    # noqa: E731
                         "❄️" if re.search("snow|sleet|ice", desc) else "🌫️" if re.search("fog|mist", desc) else
                         "☁️" if re.search("cloud|overcast", desc) else "☀️")
    where = f" in {place.title()}" if place else ""
    days = d.get("weather", [])
    i = 1 if day == "tomorrow" and len(days) > 1 else 0
    w = days[i] if days else {}
    rain = max((int(h.get("chanceofrain", 0)) for h in w.get("hourly", [{}])), default=0)
    span = f"{w.get('mintempC', '?')}–{w.get('maxtempC', '?')}°C"
    rain_txt = f", rain chance up to {rain}% ☔" if rain >= 40 else ""
    if i == 1:
        desc = w["hourly"][4]["weatherDesc"][0]["value"] if w.get("hourly") else ""
        return f"{icon(desc.lower())} Tomorrow{where}: {desc.lower() or 'mixed'}, {span}{rain_txt}"
    c = d["current_condition"][0]
    desc = c["weatherDesc"][0]["value"]
    return (f"{icon(desc.lower())} Right now{where}: {desc.lower()}, {c['temp_C']}°C (feels like {c['FeelsLikeC']}°C). "
            f"Today {span}{rain_txt}")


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


def _seconds(text):
    """'12:34' / '1:02:03' -> seconds (None if unknown)."""
    if not text:
        return None
    n = 0
    for part in text.split(":"):
        n = n * 60 + int(part or 0)
    return n


# what a song upload looks like (as opposed to a video you sit and watch)
MUSIC_TITLE = (r"(?i)official\s+(music\s+)?video|official\s+audio|official\s+visuali[sz]er|lyrics?\b|lyric\s+video|"
               r"\baudio\b|\bmv\b|\(feat\.?|\bft\.|\bremix\b|\bcover\b|\bkaraoke\b")


YOUTUBE_LANGUAGE = ""      # set from config "youtube_language" (blank = creators' original titles)


def youtube_search(query, newest=False, timeout=10):
    """[{id, title, channel, views, age_days, live, length, music}] from YouTube's public results page ([] if offline/blocked).
    Only the search words are sent (no account, no key). newest=True asks YouTube to sort by upload date."""
    # Ranking, views and dates come from an English page (so they can be read reliably). But with an
    # English preference YouTube machine-translates titles of creators who upload in other languages,
    # so the creators' own titles come from a second request without a language preference, sent at
    # the same time and matched by video id.
    url = youtube_results_url(query) + ("&sp=CAI%253D" if newest else "")
    cookie = {"Cookie": "SOCS=CAI; CONSENT=YES+"}                   # skip the EU cookie-consent page
    en = dict(UA, **{"Accept-Language": "en-US,en;q=0.8"}, **cookie)
    plain = dict(UA, **cookie)
    plain.pop("Accept-Language", None)
    if YOUTUBE_LANGUAGE:                                             # optional override from settings
        plain["Accept-Language"] = YOUTUBE_LANGUAGE
    originals = {}

    def own_titles():
        try:
            pg = urllib.request.urlopen(urllib.request.Request(url, headers=plain),
                                        timeout=timeout).read().decode("utf-8", "replace")
            for vid, t in re.findall(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,800}?'
                                     r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', pg):
                originals.setdefault(vid, _yt_json_str(t))
        except Exception as e:
            log.info("YouTube original titles unavailable: %r", e)
    import threading
    th = threading.Thread(target=own_titles, daemon=True, name="yt-titles")
    th.start()
    try:
        page = urllib.request.urlopen(urllib.request.Request(url, headers=en),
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
        channel = _yt_json_str(g(r'"ownerText":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"'))
        ln = chunk.find('"lengthText"')
        length = _seconds((re.search(r'"simpleText":"([\d:]+)"', chunk[ln:ln + 600]) or [None, ""])[1]) if ln >= 0 else None
        music = bool("BADGE_STYLE_TYPE_VERIFIED_ARTIST" in chunk or re.search(r"(?i)vevo|- topic$", channel)
                     or re.search(MUSIC_TITLE, title)
                     or (length and length <= 400 and re.match(r"^[^-–|]{2,40}\s[-–]\s[^-–|]{2,60}$", title)))  # "Artist - Song"
        out.append({"id": vid, "title": title, "views": _views(views), "age_days": _age_days(age), "live": live,
                    "channel": channel, "length": length, "music": music})
        if len(out) >= 20:
            break
    th.join(min(timeout, 4))
    for v in out:                         # show the creator's own title (decisions above used the English one)
        if originals.get(v["id"]):
            v["title"] = originals[v["id"]]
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


CHANNELS = os.path.join(DATA, "youtube_channels.json")


def _load_channels():
    """{channel: {"video": n, "music": n}} - what was played from each channel (stays on this PC)."""
    import json
    try:
        with open(CHANNELS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def remember_channel(video, kind):
    import json
    if not video or not video.get("channel"):
        return
    seen = _load_channels()
    c = seen.setdefault(video["channel"], {"video": 0, "music": 0})
    c[kind if kind in ("video", "music") else ("music" if video.get("music") else "video")] += 1
    if len(seen) > 300:            # keep the most played
        seen = dict(sorted(seen.items(), key=lambda kv: -sum(kv[1].values()))[:300])
    try:
        with open(CHANNELS, "w", encoding="utf-8") as f:
            json.dump(seen, f, ensure_ascii=False, indent=1)
    except OSError:
        log.warning("Couldn't save YouTube channels")


def pick_video(query, results, order="best", kind=None, known=None):
    """The result a person most likely means. order: best / newest / oldest / popular.
    kind: "music" (a song) / "video" (something to watch) / None (unsure). known: channels played before."""
    import math
    if not results:
        return None
    known = known or {}
    if not kind:                   # unsure: a channel they usually watch videos from decides
        fav = [known[r["channel"]] for r in results[:8] if r["channel"] in known]
        if fav:
            v, m = sum(c.get("video", 0) for c in fav), sum(c.get("music", 0) for c in fav)
            kind = "video" if v > m else "music" if m > v else None
    if kind == "video":            # songs and shorts aren't what "a video" means
        keep = [r for r in results if not r["music"] and (r["length"] or 999) >= 60]
        results = keep or results
    elif kind == "music":
        keep = [r for r in results if (r["length"] or 0) <= 15 * 60 or re.search(r"(?i)mix|playlist|album|full|hour", query)]
        results = keep or results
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
        if r["channel"] in known:
            s += min(2.0, 0.5 + 0.3 * sum(known[r["channel"]].values()))   # a channel they keep coming back to
        if kind == "music" and r["music"]:
            s += 2.5
        if kind == "video" and r["length"] and r["length"] >= 4 * 60:
            s += 0.8
        if not kind and r["length"] is not None and r["length"] < 60:
            s -= 2                                  # a Short is rarely what's meant
        s += math.log10(r["views"] + 10) * (1.5 if order == "popular" else 0.6)
        if r["live"]:
            s -= 6                                  # a live stream or premiere is rarely what's meant
        if r["age_days"] is not None and r["age_days"] < 2:
            s -= 1.5                                # brand-new uploads float to the top of search
        return s - results.index(r) * 0.15          # YouTube's own order still counts a little
    return max(pool, key=score)


PLAYED = []                 # video ids picked recently, newest last (for "a different one")
LAST_QUERY = [""]
ANOTHER = re.compile(r"\b(another|a different|different|other|next|new one|not that one|not the same|otro|otra|"
                     r"distinto|distinta|diferente|siguiente)\b", re.I)
ANOTHER_FILLER = re.compile(r"\b(but|it|needs? to be|has to be|should be|one|from|of|by|de|del|pero|que sea|uno|una|"
                    r"another|a different|different|other|next|new|not that|not the same|otro|otra|distinto|"
                    r"distinta|diferente|siguiente|video|vídeo|videos|please|por favor)\b", re.I)


def fix_names(query):
    """Misheard channel names -> the channels she has played: 'will heater' -> WildHater, 'Megaglowem' -> MegaGlowen."""
    import difflib
    names = [c for c in _load_channels() if len(re.sub(r"\W", "", c)) >= 5]
    if not names:
        return query
    words = query.split()
    i, out = 0, []
    while i < len(words):
        best = None
        for n in (3, 2, 1):
            gram = words[i:i + n]
            if len(gram) < n:
                continue
            g = re.sub(r"\W", "", "".join(gram)).lower()
            if len(g) < 5:
                continue
            for c in names:
                cc = re.sub(r"\W", "", c).lower()
                if abs(len(cc) - len(g)) > 3:
                    continue
                r = difflib.SequenceMatcher(None, g, cc).ratio()
                if r >= 0.8 and (not best or r > best[0]):
                    best = (r, n, c)
        if best:
            out.append(best[2])
            i += best[1]
        else:
            out.append(words[i])
            i += 1
    fixed = " ".join(out)
    if fixed != query:
        log.info("Heard %r, searching %r", query, fixed)
    return fixed


def youtube_pick(query, order=None, kind=None):
    """(video, order used) for what the user asked; order words in the query ('latest', 'first') are understood.
    kind: "music" / "video" / None. "a different one from X" skips what she already played."""
    query = fix_names(str(query))
    avoid = set()
    if ANOTHER.search(query):
        avoid = set(PLAYED[-15:])
        rest = re.sub(r"\s+", " ", ANOTHER_FILLER.sub(" ", query)).strip(" ,.!?")
        query = rest if len(rest) >= 3 else (LAST_QUERY[0] or query)
    order = order if order in ORDER_WORDS else None
    if not order:
        order = next((o for o, p in ORDER_WORDS.items() if re.search(p, query, re.I)), "best")
    clean = re.sub(ORDER_WORDS.get(order, "$^"), " ", query, flags=re.I)
    clean = re.sub(r"\s+", " ", clean).strip() or query
    results = youtube_search(clean, newest=(order == "newest"))
    if avoid:
        results = [r for r in results if r.get("id") not in avoid] or results
    v = pick_video(clean, results, order, kind, _load_channels())
    LAST_QUERY[0] = clean
    if v:
        PLAYED.append(v["id"])
        del PLAYED[:-50]
        log.info("YouTube %r (%s, %s) -> %s | %s | %s views | %s days | %ss | music=%s live=%s", query, order, kind,
                 v["id"], v["channel"], v["views"], v["age_days"], v["length"], v["music"], v["live"])
    return v, order


def as_context(results):
    """The results as text a model can read."""
    return "\n".join(f"[{i + 1}] {t} ({u})\n{s}" for i, (t, u, s) in enumerate(results))
