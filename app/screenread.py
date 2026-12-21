"""Exact text from a screenshot (Windows' own text reader, half a second, nothing to install), and plain facts worked out
from it by code instead of by a small model: which of two items has the higher numbers, what is only a progress counter."""
import difflib, json, logging, os, re, subprocess

log = logging.getLogger("companion")

_PS = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$as=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Wait-Op($op,$t){$k=$as.MakeGenericMethod($t).Invoke($null,@($op));[void]$k.Wait(15000);$k.Result}
$e=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$all=@()
foreach($p in $env:COMPANION_READ.Split('|')){
 $f=Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
 $s=Wait-Op ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
 $d=Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
 $b=Wait-Op ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
 $r=Wait-Op ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
 $o=@($r.Lines|%{$l=$_; $x=1e9;$y=1e9;$x2=0;$y2=0; foreach($w in $l.Words){$q=$w.BoundingRect; $x=[math]::Min($x,$q.X);$y=[math]::Min($y,$q.Y);$x2=[math]::Max($x2,$q.X+$q.Width);$y2=[math]::Max($y2,$q.Y+$q.Height)}; ,@($l.Text,[int]$x,[int]$y,[int]$x2,[int]$y2)})
 $all+=,$o; $s.Dispose()
}
[Console]::OutputEncoding=[Text.Encoding]::UTF8
ConvertTo-Json -Compress -Depth 5 -InputObject $all
"""
OVERLAY = re.compile(r"(?i)\b(?:frame ?rate|\d+ ?fps|v ?ram|gpu \d|\d ?ms\b)|^\W*(?:ti ?me|ram|gpu)\W*$|\dM[B8]\b")
STAT = re.compile(r"(?<![\d.,A-Za-z])([+\-\u2212\u2014x])\s?(\d{1,4}(?:[.,]\s?\d{1,2})?)\s?(%)?\s*([A-Za-z][A-Za-z .'/]{2,40})")
PROGRESS = re.compile(r"(?<![\d.,/])(\d[\d.,]*)\s?/\s?(\d[\d.,]*)(?![\d/])")


def read(path, workdir):
    """[(text, x, y, x2, y2)] in the picture's own pixels, or [] when this PC can't. Item cards get a second, closer look."""
    lines = _read(path, workdir)
    w = max((l[3] for l in lines), default=0)
    boxes = [(max(0, x - 40), max(0, y - 40), x2 + 40, y2 + 25) for _, _, (x, y, x2, y2) in cards(lines) if x2 - x < 0.5 * w][:4]
    if len(boxes) >= 2:                                          # one on its own has nothing to be compared with
        for box, new in zip(boxes, _read_parts(path, workdir, boxes)):
            if sum(bool(STAT.search(l[0])) for l in new) >= sum(bool(STAT.search(l[0])) for l in _inside(lines, box)):
                keep = _inside(lines, box)
                lines = [l for l in lines if l not in keep] + new
        lines.sort(key=lambda l: (l[2], l[1]))
    return lines


def _inside(lines, box):
    return [l for l in lines if box[0] <= (l[1] + l[3]) / 2 <= box[2] and box[1] <= (l[2] + l[4]) / 2 <= box[3]]


def _read_parts(path, workdir, boxes):
    from PIL import Image
    out = []
    with Image.open(path) as im:
        im = im.convert("RGB")
        for i, box in enumerate(boxes):
            p = os.path.join(workdir, f"part{i}.bmp")
            im.crop(box).save(p)
            try:
                out.append([(t, x + box[0], y + box[1], x2 + box[0], y2 + box[1]) for t, x, y, x2, y2 in _read(p, workdir, (5, 4, 3))])
            finally:
                os.remove(p)
    return out


def _read(path, workdir, zooms=(3, 2, 1)):
    if os.name != "nt" or not path or not os.path.exists(path):
        return []
    made = []
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        zooms = [z for z in zooms if z == 1 or max(im.size) * z <= 6000]
        for z in zooms:                                          # small coloured text only reads zoomed in, big text at 1x
            made.append(os.path.join(os.path.abspath(workdir), f"read{z}.bmp"))
            (im if z == 1 else im.resize((im.width * z, im.height * z), Image.BICUBIC)).save(made[-1])
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS], capture_output=True, timeout=25,
                           env={**os.environ, "COMPANION_READ": "|".join(made)},
                           creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        passes = json.loads(r.stdout.decode("utf-8", "replace"))
    except Exception as e:
        log.info("Couldn't read the screen's text: %s", str(e)[:150])
        return []
    finally:
        for p in made:
            try:
                os.remove(p)
            except OSError:
                pass
    out = []
    for z, lines in zip(zooms, passes):
        for text, *box in lines:
            box = [round(v / z) for v in box]
            text = re.sub(r"(\d[.,]) (?=\d)", r"\1", text.strip())
            text = re.sub(r"([+\-]\d{1,3}[.,]\d)(?:70|96|0/0|0/o)(?=\s+[A-Za-z])", r"\1%", text)     # "101,170 Critical": a % sign
            text = re.sub(r"^\W*(0[.,]\d+ [A-Z][a-z])", r"x\1", text)         # "x0,58 Damage to Infested"
            text = re.sub(r"([+\-]\d) (\d{1,3}[.,]\d+\s?%)", r"\1\2", text)      # "+1 01,1%"
            if OVERLAY.search(text) or len(re.sub(r"\W", "", text)) < 2:
                continue
            over = [i for i, (_, *b) in enumerate(out) if min(box[2], b[2]) > max(box[0], b[0]) and min(box[3], b[3]) - max(box[1], b[1])
                    > 0.4 * min(box[3] - box[1], b[3] - b[1])]
            if not over:
                out.append((text, *box))
            elif len(over) == 1 and _clean(text) > _clean(out[over[0]][0]):
                out[over[0]] = (text, *box)
    return sorted(out, key=lambda l: (l[2], l[1]))


def _clean(text):
    """How well a line was read: a whole stat beats half of one, words beat noise."""
    words = re.findall(r"[A-Za-z]+", text)
    odd = len(re.findall(r"[^\w\s.,:%+\-/()'\[\]!?&]", text)) + sum(bool(re.search(r"[a-z][A-Z]|[A-Za-z]\d[A-Za-z]", w)) for w in text.split())
    return 3 * bool(STAT.search(text)) + 2 * bool(STAT.search(text) and "%" in text) + 0.1 * min(5, sum(len(w) > 2 for w in words)) - odd


def rows(lines):
    """The text as a person reads it: things next to each other on one line ("Armor  555"), top to bottom."""
    out = []
    for l in lines:
        for r in out:
            last = r[-1]
            mid, h = (l[2] + l[4]) / 2, max(8, last[4] - last[2])
            if last[2] <= mid <= last[4] and 0 <= l[1] - last[3] < 9 * h:
                r.append(l)
                break
        else:
            out.append([l])
    value = re.compile(r"[\d.,:%x+\-/ s]+$")                      # "Efficiency ........ 45%": far apart in a panel
    width = max((l[3] for l in lines), default=0)
    for r in [r for r in out if len(r) == 1 and value.match(r[0][0]) and re.search(r"\d", r[0][0])]:
        v = r[0]
        near = [o for o in out if o is not r and re.search(r"[A-Za-z]{3}", o[-1][0]) and not re.search(r"\d", o[-1][0])
                and o[-1][2] <= (v[2] + v[4]) / 2 <= o[-1][4] and 0 < v[1] - o[-1][3] < 0.25 * width]
        if near:
            max(near, key=lambda o: o[-1][3])[-1:] = [max(near, key=lambda o: o[-1][3])[-1], v]
            out.remove(r)
    text = ["  ".join(x[0] for x in r) for r in out]
    return "\n".join(t for t in text if re.search(r"[A-Za-z]{3}", t) or re.search(r"\d{3}|[%:/]", t))      # not stray "16"s


def cards(lines):
    """Boxes of stats ("+101.1% Critical Damage") with the name above them: [(name, {stat: number}, (x, y, x2, y2))]."""
    groups = []
    for l in lines:                                              # lines right under each other, roughly in one column
        for g in groups:
            b = g[-1]
            h = max(8, l[4] - l[2], b[4] - b[2])
            if -h < l[2] - b[4] < 2 * h and min(l[3], b[3]) - max(l[1], b[1]) > 0.35 * min(l[3] - l[1], b[3] - b[1]):
                g.append(l)
                break
        else:
            groups.append([l])
    out = []
    for g in groups:
        stats, name, garbled = {}, "", False
        for i, l in enumerate(g):
            m = STAT.search(l[0])
            if not m:
                if not stats and not garbled and re.search(r"[A-Za-z]{3}", l[0]):
                    name = l[0]
                garbled = garbled or bool(re.search(r"\+\s?\d", l[0]))
                continue
            label = re.sub(r"\W+$", "", m.group(4))
            if i + 1 < len(g) and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+)?", g[i + 1][0]) and len(label.split()) == 1:
                label += " " + g[i + 1][0]                       # "+101.1% Critical" / "Damage"
            num = float(m.group(2).replace(" ", "").replace(",", "."))
            sign = m.group(1)
            if num < 2 and sign != "x" and not m.group(3):
                continue                                         # a stray "+1"
            if sign == "x":
                stats[label.strip().lower()] = (num, "x")
            else:
                stats[label.strip().lower()] = (num if sign == "+" else -num, m.group(3) or "")
        if len(stats) >= 2:
            out.append((name, stats, (min(l[1] for l in g), min(l[2] for l in g), max(l[3] for l in g), max(l[4] for l in g))))
    return out


def compare(found):
    """Two or more stat boxes, compared by arithmetic. "" when there's nothing to compare."""
    items = []
    for name, stats, _ in found:
        if not name:                                             # numbers in a sentence, not an item
            continue
        same = next((i for i, (n, _) in enumerate(items) if difflib.SequenceMatcher(None, n.lower(), name.lower()).ratio() > 0.85), None)
        if same is None:
            items.append((name, stats))
        else:                                                    # the same item shown twice (list and pop-up): the cleaner one
            items[same] = max(items[same], (name, stats), key=lambda i: (len(i[1]), sum(len(k) for k in i[1])))
    if len(items) != 2:
        return ""
    (a, sa), (b, sb) = items
    show = lambda v: f"x{v[0]:g}" if v[1] == "x" else f"{v[0]:+g}{v[1]}"
    bad = lambda k, v: (v[1] == "x" and v[0] < 1) or (v[0] < 0) != bool(re.search(r"recoil|cost|cooldown|reload time|weight", k))
    both, only = [], {a: ([], []), b: ([], [])}                  # per item: a small model mixes up who has what in a list of stats
    used = set()
    for k, x in sa.items():
        twin = k if k in sb else next(iter(difflib.get_close_matches(k, sb, 1, 0.8)), None)
        if twin is None:
            only[a][bad(k, x)].append(f"{k} {show(x)}")
            continue
        used.add(twin)
        y = sb[twin]
        both.append(f"{k} is the same, {show(x)}" if x == y else
                    f"{k}: {a if x[0] > y[0] else b} is higher ({a} {show(x)}, {b} {show(y)})")
    for k, y in sb.items():
        if k not in used:
            only[b][bad(k, y)].append(f"{k} {show(y)}")
    out = ["On both: " + "; ".join(both)] if both else []
    for n, (good, down) in only.items():
        if good or down:
            out.append(f"{n} also has: {', '.join(good) or 'nothing extra'}." + (f" Its downside: {', '.join(down)}." if down else ""))
    return "\n".join(out)


def progress(lines):
    """Things that are a counter, not something to pick ("HEADLINER 0/70.000")."""
    out = []
    for text, x, y, x2, y2 in lines:
        m = PROGRESS.search(text)
        if not m:
            continue
        near = [l for l in lines if l[0] != text and re.search(r"[A-Za-z]{3}", l[0]) and not PROGRESS.search(l[0])
                and min(l[3], x2 + 40) > max(l[1], x - 40) and 0 <= y - l[4] < 2.5 * (y2 - y)]
        name = max(near, key=lambda l: l[4])[0] if near else re.sub(r"[\W\d]+$", "", text[:m.start()]).strip()
        if name:
            out.append((name, f"{m.group(1)} of {m.group(2)}"))
    return out


def asked_rows(question, text):
    """The rows a question names ("what's my armor" -> "Armor  500"), when they come with a value."""
    words = {w.rstrip("s").replace("armour", "armor") for w in re.findall(r"[a-z]{4,}", question.lower())}
    out = []
    for row in text.split("\n"):
        m = re.match(r"([A-Za-z][A-Za-z ]{2,24}?)\W*\s{2}\W*([+\-x]?\d[\d.,:%/xs ]*)$", row)
        if m and {w.rstrip("s") for w in m.group(1).lower().split()} <= words:
            out.append(f"{m.group(1).strip()}: {m.group(2).strip()}")
    return "\n".join(out)


def wrong_numbers(reply, *sources):
    """Numbers in an answer that nobody read or wrote anywhere."""
    norm = lambda s: {re.sub(r"[.,]", "", n).lstrip("0") or "0" for n in re.findall(r"\d+(?:[.,]\d+)*", s)}
    known = set().union(*(norm(s or "") for s in sources))
    return [n for n in re.findall(r"\d+(?:[.,]\d+)*", reply) if len(re.sub(r"\D", "", n)) > 1
            and (re.sub(r"[.,]", "", n).lstrip("0") or "0") not in known]
