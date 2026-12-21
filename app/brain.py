"""Answers questions using your Claude subscription via the Claude Code CLI.

Runs:  claude -p "<question>" --output-format json --allowedTools WebSearch,WebFetch
Only web search/fetch are allowed - no file or shell access.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

import llm
import screenread
from storage import log

NEED_WEB = "NEED_WEB"
# questions that clearly need the internet go straight to Claude in hybrid mode (no wasted local try)
WEB_HINT = re.compile(r"\b(weather|forecast|news|latest|today|tonight|tomorrow|this week|price|cost|stock|score|"
                      r"who won|results?|release date|released|patch notes|search|look up|google|online|"
                      r"open now|near me|tiempo|noticias|precio|busca|"
                     # game help lives online: builds, guides, tier lists, wikis
                     r"builds?|loadouts?|guides?|walkthrough|tier ?list|meta|wiki|reddit|best (?:mods?|weapons?|"
                     r"gear|settings)|gu[ií]as?|farm(?:ing)?|drop ?(?:rate|location)s?|best way to (?:get|farm|make|unlock|beat)|"
                     r"where (?:do i|to|can i) (?:get|find|farm)|how (?:do i|to) (?:get|farm|unlock) )\b"
                     r"|\b[\w-]+\.(?:gg|com|net|org|io|wiki|tv|fandom)\b"
                     r"|\b(?:get|find|give|show) me an? (?:bill|bild|built) for\b", re.I)   # "build", misheard
# things only the internet knows right now - the offline library can't help with these
CURRENT = re.compile(r"(?i)\b(weather|forecast|news|latest|newest|today|tonight|tomorrow|this week|price|cost|stock|"
                     r"score|who won|results?|release date|patch|update|meta|tier ?list|reddit|"
                     r"open now|near me|google|online|tiempo|noticias|precio)\b|\b[\w-]+\.(?:gg|com|net|org|io|tv)\b")
# "turn the volume up" answered with "Turning it up!" and no ACTION: the model only *said* it did it
COMMANDISH = re.compile(r"(?i)^\W*(?:(?:hey|ok|okay|please|can you|could you)\W+)*(?:\w+,\s*)?(?:put|set|turn|switch|stop|pause|"
                        r"play|open|close|launch|start|send|type|write|activate|enable|disable|mute|unmute|skip|"
                        r"queue|unpause|resume|ping|kill|next|previous|search|google|save|remember|find|show|get|add|crank|"
                        r"move|make|change|lower|raise|minimi[sz]e|maximi[sz]e|remind|pon|abre|cierra|para|sube|baja|"
                        r"activa|desactiva|manda|escribe)\b")
CLAIMED = re.compile(r"(?i)\b(?:i'?ve|i have|i'?ll|i will|let me|let'?s|i'?m|all set|done|got it|"
                     r"turning|setting|opening|playing|pausing|stopping|sending|typing|launching|closing|muting|"
                     r"switching|activating|putting)\b")
# "what does it say", "read this": the screen itself is the whole answer
READ_ONLY = re.compile(r"(?i)\b(read|translate|say|says|written|how (?:much|many)|what(?:'s| is| are) (?:my|the) (?:\w+ ){0,3}"
                       r"(?:health|armou?r|shields?|energy|strength|efficiency|range|duration|chance|damage|capacity))\b")
# "what mods am I using": a wiki page can't know that
MINE = re.compile(r"(?i)\b(?:am i|do i have|have i|i have|i'?m|my|equipped|installed|on (?:the|this) screen|see)\b")
GAME_WORDS = re.compile(r"(?i)\b(farm|drops?|spawn|steel path|loot|craft|unlock|boss|build|mod|blueprint)\b")
BUILDS = re.compile(r"(?i)\b(builds?|loadouts?|best (?:mods?|weapons?|gear|perks?|settings))\b")
# "is this build good?" while playing: the answer is on the screen, not in her head
ON_SCREEN = re.compile(r"(?i)^(?!.*\b(?:open|close|play|remind|remember|search|google)\b).*\b(?:this|these|my(?: current)?) "
                       r"(?:\w+ )?(?:builds?|mods?|loadouts?|gear|setup|perks?|stats?|inventory|equipment|skill tree)\b")
FIGHT = re.compile(r"(?i)\b(fight\w*|boss\w*|battl\w*|intense|combat|enem(?:y|ies)|attack\w*|squad|mission|kill\w*|dodg\w*|"
                   r"shoot\w*|headshots?|died|dying|victory)\b")
# "which riven is better", "which mission should I do": there are choices on the screen
CHOOSE = re.compile(r"(?i)\b(?:which|what)\b.*\b(?:better|best|pick|choose|should i|worth|stronger|higher)\b|\bcompare\b|\bbetter\b.*\bor\b")
ASKING = re.compile(r"(?i)^\W*(?:(?:hey|ok|okay|so|and|but|well)\W+)*(?:what|why|how|which|who|when|where|is|are|am|do|does|did|would|should|tell me|"
                    r"explain|give me|suggest|recommend)\b")
KEEP_IT = re.compile(r"(?i)\b(?:remember|forget|jot|note|keep in mind|my name|birthday|favou?rite)\b|^\W*i(?:'m| am| like| love| hate| play)\b.{0,50}$")
EXPLAIN = re.compile(r"(?i)^\W*(?:please |can you |could you )?(?:explain|why|who|describe|compare|write (?:me )?a|what(?:'s| is) the difference)\b")
NOT_A_CHOICE = re.compile(r"(?i)\b(?:normal|easy|hard|remaining|cap|daily|weekly|\d+[hm] ?\d*)\b")      # switches, limits and timers
JUDGE = re.compile(r"(?i)\b(good|bad|better|best|improve|rate|think of|thoughts|change|missing|wrong|worth|ok|okay|optimal|fix)\b")
NOT_ABOUT_GAME = re.compile(r"(?i)\b(weather|forecast|rain|temperature|news|stock|price|president|movie|song|time is it)\b")
# things on the PC: here "Done!" without having done it is a lie (unlike "make me laugh")
DEVICE = re.compile(r"(?i)\b(volume|sound|audio|music|song|track|video|youtube|timer|reminder|alarm|window|app|mute|unmute|"
                    r"pause|unpause|skip|open|close|launch|play|queue|remind|ping)\b")
CODE_ASKED = re.compile(r"(?i)\b(code|script|program|python|java|json|html|css|function|command|regex|sql|mod)\b")
LOCAL_RULES = ("\nYou can't browse the web yourself. If answering a QUESTION needs current or online information (news, "
               "weather, prices, scores, release dates, anything after your training), reply with exactly NEED_WEB and "
               "nothing else. Requests to open, play, search or show something (YouTube, websites, apps) are NOT questions:"
               " do them with an ACTION line - you CAN open websites, YouTube and apps that way.")
# small local models follow examples far better than rules
LOCAL_EXAMPLES = """
How to reply (examples):
User: play bohemian rhapsody
You: Ooh, a classic! 🎵
ACTION: {"type": "youtube", "query": "bohemian rhapsody queen", "play": true, "kind": "music"}
User: play the latest video from markiplier
You: Fresh one coming up! 🎬
ACTION: {"type": "youtube", "query": "markiplier", "play": true, "order": "newest", "kind": "video"}
User: play some jacksepticeye
You: On it! 🎬
ACTION: {"type": "youtube", "query": "jacksepticeye", "play": true}
User: play with hater paranormal
You: Spooky time! 👻
ACTION: {"type": "youtube", "query": "with hater paranormal", "play": true, "kind": "video"}
User: find me some cooking videos on youtube
You: Here you go!
ACTION: {"type": "youtube", "query": "cooking videos", "play": false}
User: open reddit
You: Opening Reddit!
ACTION: {"type": "open_url", "url": "https://www.reddit.com"}
User: leave a note on my desktop: call grandma
You: Stuck it on your desktop! 📌
ACTION: {"type": "sticky", "text": "call grandma"}
User: what's 12 times 12?
You: That's 144! 😊
User: how are you?
You: I'm doing great, thanks for asking! How about you? 💕
Rules: use only the action types listed above. For music, songs or videos use youtube (Spotify only if they
say Spotify). Don't add a note or remember action unless they ask you to note or remember something. Never say you did something unless you add its ACTION line.
For plain questions and chat, just answer - no ACTION. Never open the calculator just to do math; answer it."""

SYSTEM = (
    "You are {name}, {personality}, living on the user's "
    "Windows desktop. Today is {date}. Answer in at most 3 short sentences of plain "
    "text (no markdown, no lists, no links) because your reply is shown in a small "
    "speech bubble. Use web search whenever the question needs current or factual "
    "information you are not sure about. Be warm and a little playful, but put the "
    "answer first. Feel free to add one or two cute emoji when it fits (like a heart or a smile), but not in every sentence. "
    "Always reply in the language the user writes or speaks in. "
    "{where}"
)


ASKED_TO_KEEP = re.compile(r"\b(note|notes|write|jot|remember|forget|recuerda|apunta|nota|my name|me llamo|i am|i'm|"
                           r"i like|i love|i hate|i play|favou?rite|birthday|cumpleaños)\b", re.I)


def _written(said, text, but=()):
    """Is a name from this answer really written on the screen (other than the ones in "but")?"""
    low, skip = re.sub(r"\W+", " ", text.lower()), {re.sub(r"\W+", " ", b.lower()).strip() for b in but}
    names = re.findall(r"[A-Z][\w'-]+(?: [A-Z][\w'-]+)*", said)
    names = [re.sub(r"\W+", " ", n.lower()).strip() for n in names]
    return any(len(n) > 3 and n in low and n not in skip for n in names)


def _english(text):
    """Clearly English? (a Spanish video title next to an English question made her answer in Spanish)"""
    words = re.findall(r"[a-z']+", text.lower())
    hits = sum(w in ("the", "what", "how", "is", "are", "i", "i'm", "you", "my", "this", "that", "to", "of", "and", "can", "do", "it", "for",
                     "tell", "would", "which", "why", "should", "watching", "with", "give", "about", "where", "who") for w in words)
    return hits >= 2 or (hits == 1 and len(words) <= 4)


def _drop_unasked(question, reply):
    """Small local models like to add a note/remember action to everything: keep those only when asked."""
    drop = []
    if not ASKED_TO_KEEP.search(question):
        drop += ["note", "remember", "forget"]
    if not re.search(r"\b(install|reinstall|download|instala|descarga)", question, re.I):
        drop.append("steam_install")            # "play elden ring" must never start a download
    if not re.search(r"\b(another one for \d+|ping me|timer|remind|reminder|alarm|alert|wake|minutes?|mins?|seconds?|secs?|hours?|hrs?|"
                     r"o'?clock|tonight|tomorrow|later|in an? |at \d|\d+ ?(am|pm)|minutos?|segundos?|horas?|"
                     r"recu[eé]rda|av[ií]same|alarma)", question, re.I):
        drop += ["timer", "reminder"]            # "what is 25 times 4" isn't a 100-second timer
    elif (re.match(r"(?i)\s*(how|what|why|who|is|are|does|do|cu[aá]nt[oa]s?|qu[eé]|c[oó]mo)\b", question)
          and not re.search(r"(?i)\b(set|start|remind|timer|alarm|wake|tell me|av[ií]same|recu[eé]rda|pon)\b", question)):
        drop += ["timer", "reminder"]            # "how many hours is 300 minutes?" is a question, not a timer
    if not re.search(r"(?i)\b(play|put|throw|pon|ponme|watch|listen|hear|youtube|yt|song|songs|music|video|videos|"
                     r"trailer|clip|stream|mix|playlist|show me|ver|v[ií]deos?|escuchar|canci[oó]n|m[uú]sica|"
                     r"upload|episode|vlog|gameplay|soundtrack|ost|queue|tunes?|beats|jazz|rock|metal|pop|rap|hip ?hop|phonk|"
                     r"lo-?fi|techno|edm|classical|synthwave|ambient)\b", question):
        drop.append("youtube")                   # "who wrote romeo and juliet?" isn't a request for a video
    if not re.search(r"(?i)\b(unpause|(?:turn|crank|bring) (?:it|that|this) (?:up|down)|(?:turn|crank) (?:up|down)|"
                     r"pause|resume|play|skip|next|previous|prev|back|volume|louder|quieter|loud|quiet|"
                     r"mute|unmute|sound|track|song|music|stop|sube|baja|pausa|siguiente|anterior|silencio)", question):
        drop.append("media")                     # "i just beat a boss" isn't "pause my music"
    if not re.search(r"(?i)\b(type|write|send|post|say|message|reply|tell \w+ (on|in)|escribe|manda|env[ií]a|"
                     r"contesta)\b", question):
        drop.append("type_text")                 # never type into an app unless asked to
    if not re.search(r"(?i)\b(^and .+ (?:too|also|as well)$|open|launch|start|run|fire|boot|load|play|get \w+ running|abre|abrir|inicia|"
                     r"lanza|ejecuta|juega)\b", question):
        drop.append("open_app")
    if not re.search(r"(?i)\b(screen|see|look|this|that|what'?s on|pantalla|mira|ves|showing|window|game|playing)\b",
                     question):
        drop.append("look_at_screen")
        if re.search(r"(?i)\b(pc|computer|ordenador|cpu|ram|memory|temps?|temperature|disk|gpu)\b", question) \
                and '"pc_health"' not in reply:
            reply += '\nACTION: {"type": "pc_health"}'     # it meant "check how the PC is doing"
    if not drop:
        return reply
    return "\n".join(l for l in reply.splitlines()
                     if not re.search(r'ACTION:.*"type"\s*:\s*"(' + "|".join(drop) + ')"', l))


def find_claude():
    exe = shutil.which("claude")
    if exe:
        return exe
    for p in (r"~\.local\bin\claude.exe", r"~\AppData\Roaming\npm\claude.cmd", "~/.local/bin/claude",
              "~/.claude/local/claude", "~/.npm-global/bin/claude"):
        p = os.path.expanduser(p)
        if os.path.exists(p):
            return p
    return None


class Cancelled(Exception):
    pass


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Brain:
    def __init__(self, name="Companion", model="", effort="", location=""):
        self.name = name
        self.model = model          # e.g. "claude-opus-5-5", "haiku"; empty = Claude Code default
        self.effort = effort        # "low" / "medium" / "high"; empty = default
        self._help = None
        self.location = location
        self.extra = ""             # extra instructions (PC actions), set by the app
        self.personality = "a cheerful little chibi desktop companion"     # from the character pack
        self.memory_fn = None       # returns the "things you remember" text
        self.session = None
        self._proc = None           # the running question, so it can be cancelled
        self._lock = threading.Lock()
        self.last = 0
        self.workdir = os.path.join(tempfile.gettempdir(), "companion_brain")
        os.makedirs(self.workdir, exist_ok=True)
        self.backend = "claude"     # "claude", "local" (only the local model) or "hybrid" (local first, Claude for the web)
        self.local = None           # llm.Local
        self.history = []           # local model's short conversation
        self.used = {"claude": 0, "local": 0}
        self.local_web = True       # local mode may search the web (DuckDuckGo + wttr.in for weather)
        self.on_usage = None        # called with the token counts of every Claude reply (usage meter)
        self.over_limit = None      # returns True when today's Claude budget is used up

    def _make_good(self, system, question, reply):
        """She was told to do something and only talked about it: ask once more for the action itself. If there is none and
        she claimed it was done, say so honestly."""
        import actions as _acts
        if _acts.extract(reply)[1] or NEED_WEB in reply or not self.extra:
            return reply
        again = self._local(system, f"{question}\n\n(This is a command. Reply with only the one ACTION line that does it. "
                                    "If no action type fits, reply NONE.)", max_tokens=120, timeout=45)
        did = _acts.extract(again or "")[1]
        if did:
            log.info("She only said it; the second try did it: %s", json.dumps(did[0])[:120])
            return _acts.extract(reply)[0].strip() + "\nACTION: " + json.dumps(did[0], ensure_ascii=False)
        if (CLAIMED.search(reply) or len(reply) < 40):
            return "Hmm, I'm not sure how to do that one. Could you say it another way?"
        return reply

    def _invented(self, question, game):
        """If the question names something that's in no game wiki and in no web result, an honest answer; else ""."""
        import library as _lib
        lib = getattr(self, "library", None)
        name = _lib.item_name(question)
        if not name or not lib or not lib.ok or not hasattr(lib, "knows") or NOT_ABOUT_GAME.search(question):
            return ""
        about_game = game or any(lib._named(n, question.lower()) for n, _ in lib.zims if not lib.GENERAL.search(n))
        if not about_game and not GAME_WORDS.search(question):
            return ""                                          # everyday questions: not the game wikis' business
        known = lib.knows(name, question, game)
        if known or (known is None and not self.local_web):
            return ""
        if self.local_web:
            import websearch
            try:
                res = websearch.search(question)               # without the game: he may be asking about real life
            except Exception as e:
                log.info("Name check: web search failed (%r)", e)
                res = []
            if not res and known is None:
                return ""
            if _lib.mentions(name, websearch.as_context(res) if res else ""):
                return ""
        log.info("Nothing called %r in the library%s", name, " or online" if self.local_web else "")
        return (f"I couldn't find anything called \"{name}\"" + (", not in my wikis and not online" if self.local_web else " in my wikis")
                + ". Maybe I misheard the name? Try saying it again or spelling it~")

    def _local_web(self, system, question, prompt):
        """Search the web for free, then let the local model answer from the results."""
        import websearch
        q = re.sub(r"^(hey|ok|okay)\s+\w+[,!]?\s*", "", question, flags=re.I)
        game = getattr(self, "game_title", "") if getattr(self, "gaming", False) else ""
        if game and game.lower() not in q.lower() and not NOT_ABOUT_GAME.search(q):
            q += " " + game                            # "how do I beat this boss" while playing
        found, sources = "", []
        if re.search(r"\b(weather|forecast|rain|temperature|tiempo|llover|clima|wetter|météo|meteo)\b", q, re.I):
            found = websearch.weather(self.location)
            if found:
                sources = ["https://wttr.in/" + self.location.replace(" ", "+")]
        if not found:
            res = websearch.search(q)
            found = websearch.as_context(res)
            sources = [u for _, u, _ in res[:3]]
        if not found:
            return None
        reply = self._local(system.replace(LOCAL_RULES, "") + "\nAnswer using these web results (today's info). "
                            "Don't mention that you searched unless asked.",
                            f"Web results:\n{found}\n\nQuestion: {prompt}", max_tokens=500)
        if reply and sources:
            reply = re.sub(r"(?i)\s*\bSOURCES?:\s*(?:\[?\d+\]?|https?://\S+)", "", reply)     # its own, often mid-sentence
            reply = reply.replace(NEED_WEB, "").strip() + "\n" + "\n".join("SOURCE: " + u for u in sources)
        return reply

    # small models that are good enough for quick questions while a game runs (best first)
    GAME_MODELS = ("qwen3:1.7b", "qwen3:4b", "qwen3.5:4b", "gemma3:4b", "llama3.2:3b", "gemma3:1b")   # 1.7b: 33/34, 1.6 GB

    def game_route(self):
        """While a game runs: ("local", model) or ("claude", None). Based on how much video memory the game
        leaves free: your normal model if it fits, else a small one, else Claude (if it's set up)."""
        main = self.local.model or ""
        how = getattr(self, "game_ai", "auto")
        sizes = self.local.sizes()
        small = getattr(self, "game_model", "") or next((m for m in self.GAME_MODELS if m in sizes), "")
        if not small:              # any installed model that's clearly smaller than the normal one
            smaller = sorted((s, m) for m, s in sizes.items() if s < min(3.6, sizes.get(main, 99) - 1))
            small = smaller[0][1] if smaller else ""
        claude_ok = bool(find_claude()) and not (self.over_limit and self.over_limit())
        if how == "same":
            return "local", main
        if how == "claude" and claude_ok:
            return "claude", None
        if how == "small" and small:
            return "local", small
        if small and self.local.on_cpu(small):         # runs on the processor: no video memory needed at all
            return "local", small
        free = self.vram_free() if getattr(self, "vram_free", None) else None
        if free is None:           # can't measure (not an NVIDIA card): play it safe
            return ("local", small) if small else ("claude", None) if claude_ok else ("local", main)
        free += self.local.loaded_vram()               # our own model would be swapped, not added
        need = lambda m: sizes.get(m, 5.0) + 0.8       # weights + room to think   # noqa: E731
        spare = 1.0                                     # left for the game's own spikes
        if main and free - spare >= need(main):
            return "local", main
        if small and free - spare >= need(small):
            return "local", small
        return ("claude", None) if claude_ok else ("local", small or main)

    _now = threading.local()            # what this thread is busy with: a picture or only words

    def use_local(self, backend, url="", model="", key=""):
        self.backend = backend if backend in ("claude", "local", "hybrid") else "claude"
        self.local = self._usual = llm.Local(url, model, key) if (self.backend != "claude" or url) else None

    @property
    def mode(self):
        """The mode right now: over today's Claude limit, the local model takes over (if there is one)."""
        if self.backend != "local" and self.local and self.over_limit and self.over_limit():
            return "local"
        if (self.backend == "hybrid" and self.local and getattr(self, "claude_pictures_only", False)
                and not getattr(self._now, "picture", False)):
            return "local"                             # "Claude only for pictures": words stay on this PC
        return self.backend

    def _count(self, data):
        self.used["claude"] += 1
        if self.on_usage:
            try:
                self.on_usage("claude", data)
            except Exception:
                log.exception("Usage meter failed")

    def _lean(self, exe, system, effort="low"):
        """Our own short system prompt instead of Claude Code's big built-in one (saves ~2,000 tokens a call),
        and none of the user's Claude Code settings, plugins, skills or MCP servers."""
        if self._supports(exe, "--system-prompt"):
            cmd = ["--system-prompt", system]
            for flag, extra in (("--setting-sources", [""]), ("--strict-mcp-config", []),
                                ("--disable-slash-commands", [])):
                if self._supports(exe, flag):
                    cmd += [flag] + extra
        else:
            cmd = ["--append-system-prompt", system]
        if self.model:
            cmd += ["--model", self.model]
        if effort and self._supports(exe, "--effort"):
            cmd += ["--effort", effort]
        return cmd

    def _big_now(self):
        """The bigger model, if it's loaded and no game is running."""
        big = getattr(self, "big", None)
        return big if big and self.mode != "claude" and not getattr(self, "gaming", False) and big.ready() else None

    def _local(self, system, prompt, image=None, max_tokens=300, history=None, timeout=120):
        """Ask the local model. None if it isn't set up or failed (then Claude may take over)."""
        if not self.local:
            return None
        big = self._big_now()
        if big and self.local is not big.local and not getattr(self._now, "small", False):
            try:                                                    # it's loaded anyway: don't load a second model next to it
                r = big.local.chat(system, (history or []) + [{"role": "user", "content": prompt}], image=image,
                                   max_tokens=max_tokens, timeout=min(timeout, 60))
                self.used["local"] += 1
                return r
            except llm.LocalError as e:
                log.warning("Big model failed: %s", e)
                big.failed()
        own = getattr(self._now, "model", None)                    # this thread's own model (a comment while you play)
        client = llm.Local(self.local.url, own, self.local.key) if own else self.local
        client.free_after = getattr(self, "gaming", False)          # set by the app while a game runs
        try:
            r = client.chat(system, (history or []) + [{"role": "user", "content": prompt}], image=image,
                                max_tokens=max_tokens, timeout=timeout)
            self.used["local"] += 1
            if self.on_usage:
                self.on_usage("local", None)
            return r
        except llm.LocalError as e:
            log.warning("Local model failed: %s", e)
            return None

    def _local_patient(self, system, prompt, image, history):
        """A local answer that can't hang for minutes: a "still thinking" note after `slow_after` seconds,
        a hard stop after `local_timeout`, then (local-only mode) one try with a smaller model.
        None means no answer - in hybrid mode Claude then takes over."""
        import threading
        slow_after = getattr(self, "slow_after", 12)
        limit = getattr(self, "local_timeout", 30)
        if self.local.on_cpu(self.local.model):
            limit = max(limit, 60)               # slower to start reading, but it always gets there
        elif getattr(self, "gaming", False):
            limit = min(limit, 15)               # the game is holding the graphics card: don't wait long
        note = threading.Timer(slow_after, lambda: self.on_slow and self.on_slow(self.local.model))
        note.daemon = True
        note.start()
        t0 = time.time()
        try:
            reply = self._local(system, prompt, image=image, max_tokens=500, history=history, timeout=limit)
        finally:
            note.cancel()
        if reply is not None or time.time() - t0 < limit - 1:
            return reply                                   # answered, or failed for another reason
        log.warning("Local model %s gave no answer in %ss", self.local.model, limit)
        if self.mode == "hybrid":
            return None                                    # Claude answers instead
        main = self.local.model
        sizes = self.local.sizes()
        small = next((m for m in self.GAME_MODELS if m in sizes and m != main), "")
        if not small:
            return None
        if self.on_slow:
            self.on_slow(small, retry=True)
        self.local.model = small
        try:
            return self._local(system, prompt, image=image, max_tokens=500, history=history, timeout=limit)
        finally:
            self.local.model = main

    on_slow = None

    def _claude_json(self, cmd, timeout):
        r = subprocess.run(cmd, cwd=self.workdir, capture_output=True, text=True, encoding="utf-8",
                           input="", timeout=timeout, creationflags=NO_WINDOW)
        data = json.loads(r.stdout)
        self._count(data)
        return data

    def _supports(self, exe, flag):
        if self._help is None:
            try:
                self._help = subprocess.run([exe, "--help"], capture_output=True, text=True,
                                            encoding="utf-8", timeout=30,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            except Exception:
                self._help = ""
        return flag in self._help

    def cancel(self):
        """Stop the question she's working on right now."""
        with self._lock:
            p, self._proc = self._proc, None
        if p and p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                           creationflags=NO_WINDOW)

    def _run_cancellable(self, cmd, text, timeout, cwd=None):
        p = subprocess.Popen(cmd, cwd=cwd or self.workdir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=NO_WINDOW)
        with self._lock:
            self._proc = p
        try:
            out, err = p.communicate(text, timeout=timeout)
        except subprocess.TimeoutExpired:
            self.cancel()
            p.communicate()
            raise
        with self._lock:
            if self._proc is not p:
                raise Cancelled()
            self._proc = None
        return out, err

    def code(self, task, folder, system, effort="medium"):
        """Let Claude Code work on the files in one folder. Returns (summary, finished)."""
        exe = find_claude()
        if not exe:
            return "I can't find Claude Code, so I can't write code yet!", False
        if not self._supports(exe, "--restricted"):
            return "Your Claude Code is too old for this. Run 'claude update' in a terminal, then try again!", False
        cmd = [exe, "-p", "--output-format", "json", "--restricted", "--strict-mcp-config",
               "--permission-mode", "acceptEdits", "--tools", "Read,Write,Edit,Glob,Grep",
               "--append-system-prompt", system]
        if self.model:
            cmd += ["--model", self.model]
        if effort and self._supports(exe, "--effort"):
            cmd += ["--effort", effort]
        if self.session and time.time() - self.last < 3600:      # "now add a delete method too"
            cmd += ["--resume", self.session]
        try:
            out, err = self._run_cancellable(cmd, task, 900, cwd=folder)
            data = json.loads(out)
            self._count(data)
        except Cancelled:
            return None, False
        except subprocess.TimeoutExpired:
            return "That was taking over 15 minutes, so I stopped. Maybe ask for a smaller piece?", False
        except (OSError, ValueError) as e:
            log.error("Coding failed: %r", e)
            return "Claude Code had a problem while I was coding. Try again?", False
        if data.get("is_error"):
            res = str(data.get("result", ""))
            log.error("Coding error: %s", res[:500])
            return ("We've hit your Claude usage limit for now!" if "limit" in res.lower()
                    else f"Something went wrong: {res[:150]}"), False
        self.session, self.last = data.get("session_id"), time.time()
        return (data.get("result") or "All done!").strip(), True

    def background(self, prompt):
        """A quiet web research job (game watchlist). Doesn't touch the chat. None if it failed."""
        exe = find_claude()
        if not exe:
            return None
        if self.mode == "local":
            return None
        cmd = [exe, "-p", prompt, "--output-format", "json",
               "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch"]
        cmd += self._lean(exe, "You research things on the web and reply briefly in plain text.")
        try:
            data = self._claude_json(cmd, 240)
        except Exception as e:
            log.warning("Background research failed: %r", e)
            return None
        if data.get("is_error"):
            log.warning("Background research failed: %s", str(data.get("result"))[:200])
            return None
        return data.get("result") or ""

    def quick(self, prompt, timeout=180, prefer_claude=False):
        """A one-off job with no tools and no chat session (quizzes, flashcards). None if it failed.
        prefer_claude: in hybrid mode go straight to Claude (for jobs a small local model gets wrong)."""
        if self.mode == "local" or (self.mode == "hybrid" and not (prefer_claude and find_claude())):
            r = self._local("You are a helpful study assistant. Follow the requested format exactly.", prompt,
                            max_tokens=2000, timeout=timeout)
            if r is not None or self.mode == "local":
                return r
        exe = find_claude()
        if not exe:
            return None
        cmd = [exe, "-p", prompt, "--output-format", "json", "--tools", ""]
        cmd += self._lean(exe, "You are a helpful study assistant. Follow the requested format exactly.")
        try:
            data = self._claude_json(cmd, timeout)
        except Exception as e:
            log.warning("Quick job failed: %r", e)
            return None
        return None if data.get("is_error") else (data.get("result") or "")

    def look(self, prompt, timeout=120, image=None):
        """Look at a screenshot in the work folder and answer (screen watching). Only reads that folder."""
        system = (f"You are {self.name}, {self.personality}, watching the user play. "
                  + (self.memory_fn() if self.memory_fn else ""))
        self._now.picture = True
        m = re.search(r"saved at: (.+?\.(?:png|jpg))", prompt)
        if self.mode != "claude" and getattr(self, "eyes_model", ""):
            # only the picture: a small model takes what she remembers for what it sees
            ask = re.sub(r"\(A screenshot.*?Read that image\.\)\n?", "", prompt, flags=re.S)
            ask = re.sub(r"(?m)^(?:Things you know about|Lines you said recently).*\n", "", ask)
            ask = re.sub(r"(?m) ?\bPlaying: .*?(?= They've been|$)", "", ask)
            ask = re.sub(r"React to what's ACTUALLY on screen \(.*?\) like", "React to what is ACTUALLY on screen like", ask, flags=re.S)
            ask += "\nOnly use a name if you can read it in the picture."
            pic, t0 = image or (m.group(1) if m else None), time.time()
            kind = self._eyes([("What does this game screenshot show? Answer with ONE of these words: menu, chat, map, "
                                "walking, fight, cutscene, loading. Say fight only if enemies are being attacked right now.", 6)],
                              pic, timeout=timeout)
            if not kind:
                return None
            kind = (re.findall(r"menu|chat|map|walking|fight|cutscene|loading", kind[0].lower()) or ["walking"])[0]
            ask += f"\nThe picture shows: {kind}." + ("" if kind == "fight" else " Nobody is fighting.")
            r = self._eyes([(f"You are {self.name}, {self.personality}, watching the user play.\n{ask}", 150)], pic, timeout=timeout)
            if r and kind != "fight" and FIGHT.search(r[0]):
                log.info("Kept a comment to herself: there is no fight on the screen (%s)", kind)
                return None
            if r:
                names = self._names_said(r[0], ask)
                if names:                                  # is it really written there? (it has the picture ready, so it's quick)
                    seen = self._eyes([("Copy the text on this screen exactly, one line per item. Do not describe the picture.", 350)],
                                      pic, timeout=max(10, timeout - (time.time() - t0)))
                    wrong = [n for n in names if n.lower() not in (seen or [""])[0].lower()]
                    if wrong:
                        log.info("Kept a comment to herself: %s isn't on the screen", ", ".join(wrong))
                        return None
                return r[0]
        if self.mode != "claude" and getattr(self, "gaming", False):
            if self.mode == "local":
                return None                 # a picture through the local model would eat the game's FPS
        elif self.mode != "claude" and self.local and self.local.can_see():
            m = re.search(r"saved at: (.+?\.(?:png|jpg))", prompt)
            pic = image or (m.group(1) if m else None)
            r = self._local(system, re.sub(r"\(A screenshot.*?Read that image\.\)\n?", "", prompt, flags=re.S),
                            image=pic, max_tokens=150, timeout=timeout)
            if r is not None or self.mode == "local":
                return r
        exe = find_claude()
        if not exe:
            return None
        cmd = [exe, "-p", prompt, "--output-format", "json", "--tools", "Read", "--allowedTools", "Read"]
        cmd += self._lean(exe, system)
        if self._supports(exe, "--restricted"):
            cmd += ["--restricted"]
        try:
            data = self._claude_json(cmd, timeout)
        except Exception as e:
            log.warning("Screen look failed: %r", e)
            return None
        return None if data.get("is_error") else (data.get("result") or "")

    def comment(self, situation, mood_level):
        """One short unprompted line reacting to what the user is doing (no tools, fast)."""
        system = (f"You are {self.name}, {self.personality}, with a {mood_level} attitude toward "
                  "the user. " + (self.memory_fn() if self.memory_fn else ""))
        prompt = (f"Situation on the user's PC: {situation}\n"
                  "Write ONE short, natural, playful line (max 15 words) you'd say out of the blue about it. "
                  "Be specific to the situation (game, app, song, time of day), not generic. "
                  "At most one emoji. No quotes, no ACTION lines - reply with only the line.")
        if self.mode == "claude" and self.over_limit and self.over_limit():
            return None
        if self.mode != "claude":
            small = self.small_model() if getattr(self, "gaming", False) and self.local else ""
            self._now.model = small or None                 # a game is open: never the heavy model (and never switch
            try:                                            # the shared one: a question may be running right now)
                text = self._local(system, prompt, max_tokens=60, timeout=90)
            finally:
                self._now.model = None
            if text is None and self.mode == "local":
                return None
        else:
            text = None
        if text is None:
            exe = find_claude()
            if not exe:
                return None
            cmd = [exe, "-p", prompt, "--output-format", "json", "--tools", ""] + self._lean(exe, system)
            try:
                data = self._claude_json(cmd, 90)
            except Exception:
                return None
            if data.get("is_error"):
                return None
            text = data.get("result") or ""
        line = text.strip().strip('"').splitlines()
        return line[0][:160] if line else None

    def ask(self, question, on_status=None, context="", stdin_text=None, image=None, fresh=False):
        """context: what's on screen right now; stdin_text: e.g. clipboard contents;
        image: path to a screenshot Claude may look at; fresh: don't continue the chat."""
        system = SYSTEM.format(name=self.name, personality=self.personality,
                               date=datetime.date.today().strftime("%A, %B %d, %Y"),
                               where=((f"Only for weather, local places, 'near me', 'here' or time-zone questions: the user lives in "
                                      f"{self.location}. Never mention their town or city otherwise - not in greetings, "
                                      "small talk or jokes.") if self.location else "If you need the user's location, ask them for their city."))
        system += "\n" + (self.memory_fn() if self.memory_fn else "")
        system += ("\nIf the user tells you something worth remembering long-term about themselves "
                   "(name, likes, games they play, plans), save it with an ACTION line "
                   '{"type": "remember", "fact": "..."}; to forget: {"type": "forget", "fact": "..."}.')
        system += ("\nIf you used the web, finish with up to 3 lines like 'SOURCE: https://...' for the pages "
                   "your answer came from. They are hidden from the bubble and shown in the history window.")
        prompt = question
        if context:
            prompt = (f"[Right now on the user's PC: {context}]\n{question}\n"
                      + ("(Answer in English, but keep names and titles exactly as written above.)" if _english(question) else
                         "(Names and titles above may be in another language: answer in the language of the question itself.)"))
        self.trace = {"q": question}                    # what this answer was based on, in case it turns out wrong
        fix = self.hint_fn(question, getattr(self, "game_title", "") if getattr(self, "gaming", False) else "") \
            if getattr(self, "hint_fn", None) else ""
        if fix:
            prompt = f"[{fix}]\n{prompt}"
        route, normal = None, None
        self.answered_by = None
        self._now.picture = bool(image)
        force = getattr(self, "force", None)            # set by voice: "use Claude" / "use the small model"
        if force == "claude" and find_claude():
            return self._ask_claude_now(question, on_status, context, stdin_text, image, fresh)
        if force == "small" and self.local and self.mode != "claude" and self.small_model():
            normal, self.local.model = self.local.model, self.small_model()
            try:
                return self._ask(system, prompt, question, on_status, context, stdin_text, image, fresh)
            finally:
                self.local.model = normal
        if getattr(self, "gaming", False) and self.local and self.mode != "claude" and force != "normal":
            try:
                route = self.game_route()
            except Exception:
                log.exception("Game route failed")
            if route:
                log.info("Gaming: answering with %s", route[1] or "Claude")
                if getattr(self, "on_route", None):
                    self.on_route(route)
                if route[0] == "claude":
                    return self._ask_claude_now(question, on_status, context, stdin_text, image, fresh)
                normal, self.local.model = self.local.model, route[1]
        big = self._big_now() if self.local and not route and force != "normal" else None
        self._now.small = bool(force == "normal" or (big and not image and self._small_job(question) and self._usual_there()))
        if big and not self._now.small:
            usual, before = self.local, list(self.history)
            self.local = big.local
            try:
                reply = self._ask(system, prompt, question, on_status, context, stdin_text, image, fresh)
            finally:
                self.local = usual
            if reply and self.answered_by and not reply.startswith("My local AI didn't answer"):
                self.answered_by = self.answered_by.replace(big.model, "big model")
                if EXPLAIN.search(question):            # "explain RAM" is no reason to run a PC check
                    reply = re.sub(r"(?im)^\s*ACTION:.*$", "", reply).strip() or reply
                return reply
            big.failed()                                 # her usual model answers instead
            self.history, self.answered_by = before, None
        try:
            return self._ask(system, prompt, question, on_status, context, stdin_text, image, fresh)
        finally:
            self._now.small = False
            if normal is not None:
                self.local.model = normal

    def _small_job(self, question):
        """Commands and things to remember: her own trained model knows those better than a bigger one."""
        if COMMANDISH.search(question):
            return True
        if ASKING.search(question) or question.strip().endswith("?"):       # "what video am I watching?" is a question
            return False
        return bool(DEVICE.search(question) or KEEP_IT.search(question))

    def _usual_there(self):
        return self.local.model in self.local.models()

    def small_model(self):
        sizes = self.local.sizes() if self.local else {}
        return getattr(self, "game_model", "") or next((m for m in self.GAME_MODELS if m in sizes), "")

    def _ask_claude_now(self, *args):
        """One answer from Claude, whatever the mode (a heavy game is running)."""
        saved = self.backend
        self.backend = "claude"
        try:
            return self.ask(*args)
        finally:
            self.backend = saved

    def _names_said(self, reply, given):
        """Names in a comment (or its note) that weren't in the question. A sentence's first word only counts if it's
        a name she remembers: "Brysko looks fierce" and not "Nice shot"."""
        m = re.search(r"\{.*\}", reply or "", re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except ValueError:
            d = {}
        given, memory = given.lower(), (self.memory_fn() if self.memory_fn else "") or ""
        names = []
        for text in (str(d.get("line", "")), str(d.get("note", ""))):
            for w in re.finditer(r"\b[A-Z][a-z]{2,}(?:'[a-z]+)?\b", text):
                word = re.sub(r"'s$", "", w.group())
                first = not text[:w.start()].strip() or re.search(r"[.!?~:]\W*$", text[:w.start()])
                known = re.search(r"[a-z,;(] " + re.escape(word) + r"\b", memory)
                if word.lower() not in given and (known or not first):
                    names.append(word)
        return list(dict.fromkeys(names))

    def _eyes(self, prompts, image, timeout=120):
        """Ask the small picture model on this PC one or more things about a picture (after the first, answers are
        quick: it has already looked). prompts: [(text, max_tokens)]. None if there isn't one or it failed."""
        name = getattr(self, "eyes_model", "")
        if not (name and self.local and image and os.path.exists(image)):
            return None
        small = os.path.join(self.workdir, "eyes.jpg")
        out, until = [], time.time() + timeout
        try:
            from PIL import Image
            pic = Image.open(image).convert("RGB")
            pic.thumbnail((1600, 1600))                # big enough for a game's small numbers, still quick to read
            pic.save(small, quality=90)
            big = self._big_now()
            if big:                                    # it can see too, and it's already loaded
                try:
                    for text, tokens in prompts:
                        out.append(big.local.chat("You read screenshots carefully.", [{"role": "user", "content": text}], image=small,
                                                  max_tokens=tokens, timeout=max(5, min(60, until - time.time()))))
                    self.used["local"] += 1
                    return out if out[0] else None
                except llm.LocalError as e:
                    log.warning("Big model couldn't look: %s", e)
                    big.failed()
                    out = []
            usual = getattr(self, "_usual", None) or self.local
            eyes = llm.Local(usual.url, name, usual.key)
            for text, tokens in prompts:
                out.append(eyes.chat("You read screenshots carefully.", [{"role": "user", "content": text}], image=small,
                                     max_tokens=tokens, timeout=max(5, until - time.time())))
            self.used["local"] += 1
        except (llm.LocalError, OSError) as e:
            log.warning("Her eyes (%s) failed: %s", name, e)
        return out if out and out[0] else None

    def game_question_on_screen(self, question):
        """In a game, "is this build good?" needs a look first."""
        return bool(getattr(self, "gaming", False) and getattr(self, "game_title", "") and ON_SCREEN.search(question))

    def _see(self, system, prompt, question, image, fresh):
        """A question about the screen, without Claude: the picture model reads it, the library adds what it knows
        about the thing in question, and her own model answers. None if that didn't work out."""
        t0 = time.time()
        simple = bool(READ_ONLY.search(question))        # "what's my armor": one look is enough
        lib = getattr(self, "library", None)
        game = getattr(self, "game_title", "") if getattr(self, "gaming", False) else ""
        # exact text first (half a second, no AI): what's written, what has higher numbers, what's only a counter
        lines = screenread.read(image, self.workdir)
        exact = screenread.rows(lines)
        choosing = bool(CHOOSE.search(question))
        facts = screenread.compare(screenread.cards(lines)) if choosing else ""
        row = screenread.asked_rows(question, exact) if simple else ""
        counters = screenread.progress(lines) if choosing and not facts else []
        meaning = ""
        for name, count in counters[:3]:
            what = lib.explain(name, game) if lib and lib.ok and game else ""
            meaning += f"- {name} ({count}) is the user's own progress. It is NOT a mission and not a choice." + (f" Wiki: {what}" if what else "") + "\n"
        first = ("Copy every label with its value from the list or panel on this screen that has the answer, one per line as "
                 f"label: value. Question: {question}" if simple else          # row by row: numbers don't slip a line
                 f"{question}\nAnswer briefly from this screenshot. Look in its menus and lists, not only at the picture. "
                 "Copy names and numbers exactly as written.")
        judge = bool(not simple and ON_SCREEN.search(question) and JUDGE.search(question))
        if judge:
            first = ("List the names of the mods, perks or gear that are EQUIPPED in the slots of this build, one name per line, "
                     "exactly as written. Leave out the collection or inventory list they can be picked from.")
        elif choosing and lines:
            first = (f"{question}\n" + (f"Careful: {', '.join(n for n, _ in counters)} is a progress counter, not a choice.\n" if counters else "")
                     + "Which choices does this screen show BY NAME, and what does it say about each? Copy names and numbers exactly. "
                       "Page titles, tabs, difficulty switches (Normal, Hard...), timers and counters are NOT choices. "
                       "If the choices are only pictures without names, reply exactly: NO NAMES")
        if facts or row:
            got = [facts or row, exact, ""]              # nothing left for the picture model to do
        elif lines:
            got = self._eyes([(first, 200),
                              (f'Question: "{question}"\nWhich ONE item, enemy, place or thing on this screen is it about? Reply with its '
                               "exact name as written on screen and nothing else, or reply none.", 16)][:1 if simple or choosing else 2], image)
            if got:
                got = [got[0], exact, (got + [""])[1]]
        else:
            got = self._eyes([(first, 200),
                          ("Copy the text on this screen exactly, area by area (left side, middle, right side). One line per "
                           "item, labels with their values. Do not describe the picture.", 350),
                          (f'Question: "{question}"\nWhich ONE item, enemy, place or thing on this screen is it about? Reply with its '
                           "exact name as written on screen and nothing else, or reply none.", 16)][:1 if simple else 3], image)
        if not got:
            return None
        said, text, topic = (got + ["", "", ""])[:3]
        topic = topic.strip().strip('".').split("\n")[0]
        if topic.lower() in ("none", "") or len(topic) > 50 or topic.lower() not in (text + said).lower():
            topic = ""
        log.info("Her eyes: %.0f s, topic %r", time.time() - t0, topic)
        # a "choice" that is only a counter, or that isn't written anywhere on the screen, is a guess
        unnamed = bool(lines and choosing and not facts and not judge
                       and ("NO NAMES" in said.upper() or not _written(said, exact, [n for n, _ in counters] + [
                           w for row in exact.split("\n") if NOT_A_CHOICE.search(row) for w in (row, *row.split("  "))])))
        if unnamed:
            said = ""
        notes = ""
        mine = MINE.search(question) and not WEB_HINT.search(question)
        if judge:
            names = [re.sub(r"^[\W\d]+|\s*[\W\d]+$", "", n) for n in said.splitlines()]
            names = list(dict.fromkeys(n for n in names if 3 < len(n) < 40))[:12]
            for n in names if lib and lib.ok and game else []:         # what each piece really does
                got = lib.lookup(n, budget=260, keep=1, game=game, only_game=True)
                if n.lower() in got[:200].lower():
                    notes += re.split(r"\s(?:Stats|Acquisition|Notes):", got[:260].replace("\n", " "))[0].strip() + "\n"
            said = "Equipped: " + ", ".join(names) if names else ""
        elif lib and lib.ok and topic and not mine:
            notes = lib.lookup(topic, budget=1200, keep=1, game=game, only_game=getattr(self, "gaming", False))
        elif lib and lib.ok and not simple and not mine and WEB_HINT.search(question):       # "where do I farm this": not on the screen
            notes = lib.lookup(question, budget=1200, keep=1, game=game, only_game=getattr(self, "gaming", False))
        if text and re.match(r"(?i)\W*(?:none|no|nothing|unknown|not visible|n/a)\b", said):
            said = ""                                   # it only looked at the art: the text knows better
        ask = f"[The user is playing {game}.]\n" if game else ""
        if facts:
            ask += f"[The two items on the user's screen, compared exactly. This is right, don't change it:]\n{facts[:900]}\n"
            said = ""
        ask += f"[A quick look at the user's screen:] {said[:700]}\n" if said else ""
        ask += f"[What these words on the screen are:]\n{meaning}" if meaning else ""
        if text and not facts and not row and (judge or not notes) and not (not judge and mine and len(said) > 25):      # more than she needs only confuses her
            ask += f"[All the text on it, in reading order - trust these names over the quick look:]\n{text[:1100]}\n"
        ask += "\n"
        if notes:
            ask += f"[From your offline library:]\n{notes}\n\n"
        ask += f"{prompt}\n(Answer from the above in 1-4 friendly sentences, with names and numbers exactly as written. Don't guess.)"
        if judge:
            ask += ("\n(Say what this build is made for, naming two or three of its equipped pieces and what they do, and one weak "
                    "spot you can see in its numbers. If you can't tell whether it's good, say so. No empty praise.)")
        if facts:
            ask += ("\n(Say which one you'd pick and why, using only the comparison above, and what the other one has instead. "
                    "A plus on recoil or a cost, or a value like x0.58, is a downside. "
                    "Which is better can depend on the build: say so if it's close.)")
        if fresh or time.time() - self.last > 600:
            self.history = []
        t1 = time.time()
        if unnamed:                                      # said by code: a small model picks one anyway
            mine_ = " and ".join(f"{n} ({c})" for n, c in counters[:2])
            reply = ("I can't tell which one is best from here: this screen doesn't show their names or rewards. "
                     + (f"{mine_} is your own progress, not one of the choices. " if mine_ else "") + "Hover over or open one and ask me again! 👀")
        else:
            reply = self._local_patient(system, ask, None, self.history[-4:])
        if lines and reply and not unnamed:
            bad = screenread.wrong_numbers(reply, ask, said, text)
            if bad:                                      # a number nobody read anywhere: once more, or without it
                log.info("Numbers that aren't on the screen: %s", bad)
                again = self._local_patient(system, ask + f"\n(Don't use these numbers, they are wrong: {', '.join(bad)}.)", None, [])
                if again and not screenread.wrong_numbers(again, ask, said, text):
                    reply = again
                else:
                    reply = " ".join(x for x in re.split(r"(?<=[.!?~])\s+", reply) if not screenread.wrong_numbers(x, ask, said, text))
        log.info("Screen answer: looking %.0f s, wording %.0f s", t1 - t0, time.time() - t1)
        if not reply or NEED_WEB in reply:                       # her own words failed: what the eyes said still helps
            reply = facts or said or ("I can't read the names of the choices on this screen. Hover over one and ask me again?" if unnamed else text[:300])
        reply = re.sub(r"(?i)\s*\bSOURCES?:\s*(?:\[?\d+\]?|https?://\S+)", "", reply)
        reply = re.sub(r"(?im)^\s*(?:SOURCE|ACTION):.*$", "", reply).strip()       # looking never does anything
        if not reply:
            return None
        self.answered_by = f"{self.local.model} · 👀 {'its own eyes' if self._big_now() and self.local is self.big.local else self.eyes_model}" + (" · 📚 library" if notes else "")
        if facts or row:
            self.answered_by = f"{self.local.model} · 👀 exact text"
        self.trace.update(notes=notes + meaning, screen=f"{facts or said}\n{text}".strip())
        self.history += [{"role": "user", "content": f"{question}\n[On screen: {(facts or said)[:500]}\n{text[:700]}]"},
                         {"role": "assistant", "content": reply}]
        self.last = time.time()
        return reply

    def _ask(self, system, prompt, question, on_status, context, stdin_text, image, fresh):
        if image and self.mode != "claude":
            reply = self._see(system, prompt, question, image, fresh)
            if reply:
                return reply
        if image and self.mode == "local" and self.local and not self.local.can_see():
            return (f"My local model ({self.local.model}) can't see pictures 🙈 Pick one that can (like "
                    "qwen2.5vl or gemma3:4b) in the local AI models window, or use hybrid mode so Claude looks.")
        if self.mode != "claude" and not (image and self.local and not self.local.can_see()):
            local_prompt = prompt + (f"\n\n[Text the user gave you:]\n{stdin_text[:6000]}" if stdin_text else "")
            if fresh or time.time() - self.last > 600:
                self.history = []
            sys_local = (system.replace("Use web search whenever the question needs current or factual "
                                        "information you are not sure about. ", "")
                         + "\n" + self.extra + LOCAL_RULES + (LOCAL_EXAMPLES if self.extra else ""))
            reply = None
            hinted = bool(WEB_HINT.search(question))
            plain_prompt, from_library = local_prompt, False
            lib = getattr(self, "library", None)
            game = getattr(self, "game_title", "") if getattr(self, "gaming", False) else ""
            if lib and not image and not hinted and lib.wants(question, game):
                notes = lib.lookup(question, game=game)        # offline Wikipedia etc.: facts to answer from
                self.trace["notes"] = notes
                if notes:
                    import library as _lib
                    local_prompt, from_library = _lib.prompt_with(notes, local_prompt), True
            elif lib and lib.ok and not image and hinted and not CURRENT.search(question):
                notes = lib.lookup(question, game=game)        # builds, drops, guides: the game wikis first
                self.trace["notes"] = notes
                if notes and self.mode == "local" and self.local_web and BUILDS.search(question):
                    import library as _lib                     # wikis describe, players' guides recommend: use both
                    local_prompt = _lib.prompt_with(notes[:1200], local_prompt)
                elif notes and not notes.startswith("[Wikipedia"):
                    import library as _lib
                    local_prompt, from_library, hinted = _lib.prompt_with(notes, local_prompt), True, False
                    log.info("Game question answered from the library instead of the web")
            missing = "" if image or stdin_text or self.mode != "local" else self._invented(question, game)
            if missing:                                        # nobody has heard of it: say so instead of making it up
                reply, from_library = missing, False
            elif self.mode == "local" and self.local_web and hinted:
                reply = self._local_web(sys_local, question, local_prompt)
            elif not (self.mode == "hybrid" and hinted):
                reply = self._local_patient(sys_local, local_prompt, image, self.history[-8:])
                if reply:                                      # no web here, so any link it "cites" is made up
                    reply = re.sub(r"(?im)^\s*SOURCE:.*$", "", reply.replace("SOURCE:", "\nSOURCE:")).strip()
                if reply is not None and NEED_WEB in reply and self.mode == "local" and self.local_web:
                    reply = self._local_web(sys_local, question, local_prompt)
            if reply and self.mode == "hybrid" and "```" in reply and not CODE_ASKED.search(question):
                log.info("Local reply looked made up (code nobody asked for); asking Claude instead")
                reply = None                                   # small models sometimes invent "tool code"
            if reply and self.mode == "hybrid" and "ACTION" in reply.upper():
                import actions as _acts
                said, did = _acts.extract(reply)
                if not did and not said.strip():
                    log.info("Local reply was only an unknown action (%s); asking Claude instead", reply[:120])
                    reply = None                               # e.g. an invented "file_explorer" action
            if reply and self.mode == "hybrid" and COMMANDISH.search(question) and CLAIMED.search(reply):
                import actions as _acts
                if not _acts.extract(reply)[1]:
                    log.info("Local reply claimed an action it didn't do (%r); asking Claude instead", reply[:100])
                    reply = None                               # "Turning the volume up!" with nothing done
            if reply and self.mode == "local" and not image and not from_library and COMMANDISH.search(question) and DEVICE.search(question):
                reply = self._make_good(sys_local, question, reply)
            if reply:
                reply = _drop_unasked(question, reply)
            if reply is not None and NEED_WEB not in reply:
                self.answered_by = self.local.model + (" · 📚 library" if from_library else "")
                self.history += [{"role": "user", "content": plain_prompt}, {"role": "assistant", "content": reply}]
                self.last = time.time()
                return reply or "Hmm, I couldn't find an answer."
            if self.mode == "local":
                if reply and NEED_WEB in reply and len(reply.replace(NEED_WEB, "").strip()) > 25:
                    return reply.replace(NEED_WEB, "").strip()
                if reply is None:
                    return ("My local AI didn't answer in time 😣 Is the local model app (like Ollama or LM Studio) "
                            "running? A smaller model, or hybrid mode, would answer faster.")
                return "I couldn't find that online right now. Try asking another way?"
        self.answered_by = "Claude"
        exe = find_claude()
        if not exe:
            how = ("'irm https://claude.ai/install.ps1 | iex'" if os.name == "nt"
                   else "'curl -fsSL https://claude.ai/install.sh | bash'")
            return ("I don't have a brain yet! 🧠 Right-click me > Settings > Set up her offline brain (free, on this PC). "
                    f"Or use Claude: install Claude Code with {how}, run 'claude' once to sign in, then restart me.")
        tools = "WebSearch,WebFetch"
        allowed = tools
        if image:
            tools += ",Read"
            prompt += (f"\n\n(A screenshot of exactly what is on the user's screen right now is saved at: {image}. "
                       "Read that image, then answer about what it shows - whatever is in it IS their screen.)")
        cmd = [exe, "-p", prompt, "--output-format", "json",
               "--tools", tools, "--allowedTools", allowed] + self._lean(exe, system + "\n" + self.extra, self.effort)
        if image and self._supports(exe, "--restricted"):
            cmd += ["--restricted"]      # reading is limited to the folder with the screenshot
        # keep a short conversation going so follow-ups work (10 min window)
        if self.session and time.time() - self.last < 600 and not fresh:
            cmd += ["--resume", self.session]
        try:
            out, err_text = self._run_cancellable(cmd, (stdin_text or "")[:20000], 180)
        except Cancelled:
            return None
        except subprocess.TimeoutExpired:
            return "That took too long, sorry! Try asking again?"
        except OSError as e:
            return f"I couldn't start Claude Code ({e})."
        try:
            data = json.loads(out)
            self._count(data)
        except json.JSONDecodeError:
            err = (err_text or out or "").strip().splitlines()
            msg = err[-1] if err else "unknown error"
            if "login" in msg.lower() or "auth" in msg.lower():
                return "I'm not signed in! Run 'claude' in a terminal once and log in."
            log.error("Claude Code problem: %s", msg[:500])
            return f"Claude Code had a problem: {msg[:150]}"
        if data.get("is_error"):
            res = str(data.get("result", ""))
            log.error("Claude error: %s", res[:500])
            if "limit" in res.lower():
                return "We've hit your Claude usage limit for now. Let's try again later!"
            return f"Hmm, something went wrong: {res[:150]}"
        self.session = data.get("session_id") or self.session
        self.last = time.time()
        return (data.get("result") or "").strip() or "Hmm, I couldn't find an answer."
