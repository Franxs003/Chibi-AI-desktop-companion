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


def as_context(results):
    """The results as text a model can read."""
    return "\n".join(f"[{i + 1}] {t} ({u})\n{s}" for i, (t, u, s) in enumerate(results))
