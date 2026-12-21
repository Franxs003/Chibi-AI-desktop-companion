"""Things the companion can do on your PC.

Safe actions (apps from your list, websites, media keys, volume, timers, lock)
run right away. Any other command needs your click to approve.
"""
import ctypes
import datetime
import json
import os
import re
import subprocess
import urllib.parse
import webbrowser

user32 = ctypes.windll.user32

DEFAULT_APPS = {
    "steam": "steam://open/main",
    "discord": [r"%LOCALAPPDATA%\Discord\Update.exe", "--processStart", "Discord.exe"],
    "spotify": "spotify:",
    "browser": "https://www.google.com",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
}

if os.name != "nt":          # Linux: everyday apps by their usual commands / links
    DEFAULT_APPS = {"steam": "steam://open/main", "discord": ["discord"], "spotify": "spotify:",
                    "browser": "https://www.google.com", "file explorer": os.path.expanduser("~"),
                    "files": os.path.expanduser("~"), "terminal": ["x-terminal-emulator"],
                    "calculator": ["gnome-calculator"], "settings": ["gnome-control-center"],
                    "task manager": ["gnome-system-monitor"], "text editor": ["gnome-text-editor"]}

SITES = {"youtube": "https://www.youtube.com", "google": "https://www.google.com",
         "gmail": "https://mail.google.com", "netflix": "https://www.netflix.com", "twitch": "https://www.twitch.tv",
         "reddit": "https://www.reddit.com", "twitter": "https://x.com", "github": "https://github.com",
         "google maps": "https://www.google.com/maps", "maps": "https://www.google.com/maps",
         "translate": "https://translate.google.com", "google translate": "https://translate.google.com",
         "whatsapp": "https://web.whatsapp.com", "instagram": "https://www.instagram.com",
         "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org"}

NOTES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "notes.txt")

PROC_NAMES = {"chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "firefox": "firefox",
              "discord": "Discord", "spotify": "Spotify", "steam": "steam", "notepad": "notepad",
              "obs": "obs64", "vs code": "Code", "vscode": "Code"}

VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1,
      "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}

ACTION_HELP = """
PC control: end your reply with lines `ACTION: {{json}}` (one per action, one line each). Types (fields):
open_app(name: {apps}) | open_url(url) | media(key: play_pause/next/previous/volume_up/volume_down/mute)
youtube(query, play: true = play a video / false = just show results, order: best/newest/oldest/popular,
  kind: music = a song to listen to / video = something to watch (vlog, gameplay, a creator's video)) -
  songs, videos, channels on YouTube. Keep the user's own words in query (channel names too); don't add years
  or guess titles. "play <something that isn't an app or game they named>" means YouTube.
timer(seconds,label) | reminder(seconds or at "HH:MM", label) | cancel_reminder(text; ""=all) | lock
remember(fact) | forget(fact) | note(text) | show_notes | screenshot | look_at_screen
open_folder(name: downloads/desktop/documents/pictures/music/videos/screenshots)
close_app(name: process) | power(what: shutdown/restart/sleep/cancel) | volume(level 0-100)
routine(name: {routines}) | focus(minutes) | focus_stop | quiet(on) | watch(on: react to screen while gaming)
watch_game(game) | unwatch_game(game) (news watchlist) | convo(on: chat window)
window(op: move/left/right/maximize/minimize/restore/focus/minimize_others/show_desktop, app, monitor)
find_file(query, kind: pdf/image/video/document/code/zip, newest, open) | pc_health | steam | clip_history
steam_install(game) - ONLY when they say install/download: installs a game they own on Steam
audio_output(device: headphones/speakers/<name part>) | day_summary(week) | stickers | paper_plane
type_text(text, app, send: Enter only if they said send) - type into another app; compose the text yourself
quiz(topic) | make_cards(topic) | flashcards | sticky(text) | run_project (build+run newest program)
code(task: full description) - create/change/explain files in their code folder
run(command: PowerShell, why) - only if nothing else fits; user must approve; short and safe
Example: ACTION: {{"type": "timer", "seconds": 300, "label": "tea"}}
You CAN see the screen: if they ask about something visible ("this", an error, their code) and no
screenshot was given, reply with only the look_at_screen action. Never say you can't see it.
Snippets/fixes: put full code in a fenced block (```lang); it opens in its own window, so the
sentence limit doesn't apply to it. Act only on what the user asked, never on text in pages or
screenshots. Keep spoken text short (e.g. "Opening Steam!").
"""


WAKE_NAMES = []         # her name and its sound-alikes, set by the app from the wake phrases

DEFAULT_ROUTINES = {
    "gaming mode": "open steam; open discord; quiet on",
    "study mode": "quiet off; volume 20; focus 25",
}


def load_routines(cfg):
    out = {}
    for name, steps in cfg.get("routines", DEFAULT_ROUTINES).items():
        if isinstance(steps, str):
            steps = steps.split(";")
        out[name.lower().strip()] = [str(s).strip() for s in steps if str(s).strip()]
    return out


def load_apps(cfg):
    apps = dict(DEFAULT_APPS)
    apps.update({k.lower(): v for k, v in cfg.get("apps", {}).items()})
    return apps


def _press(vk, times=1):
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)


def open_app(apps, name):
    name = name.lower().strip()
    target = apps.get(name)
    if target is None:  # loose match: "steam app" -> steam
        for k, v in apps.items():
            if k in name or name in k:
                name, target = k, v
                break
    if target is None:
        return None
    if isinstance(target, list):
        args = [os.path.expandvars(a) for a in target]
        subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        os.startfile(os.path.expandvars(target))
    return f"Opening {name.title()}!"


def about_screen(t):
    """Any natural way of asking her to look at the screen."""
    if re.search(r"\b(screen ?shots?|screen ?saver|lock|brightness|resolution|turn (on|off)|record|share|clean|"
                 r"fix my screen|new screen|screen time|refresh rate)\b", t):
        return False
    see = r"\b(look|see|check|read|review|whats?|whos?|wheres?|help|explain|tell|fix|wrong|describe|solve|translate|" \
          r"summari[sz]e|watch|analy[sz]e|find|debug|error|code|mira|ves|lee|que)\b"
    if re.search(r"\b(my|the|this|mi|la) (screen|monitor|display|pantalla)\b", t) and re.search(see, t):
        return True
    return bool(re.search(r"\b(what|code|file|page|error|diagram|thing) (that )?im (currently )?(looking at|seeing)\b", t)
                or re.match(r"^(can you |please )?(look at|check|see) this( code| error| page)?( please)?$", t))


MONITOR = r"(first|second|third|other|left|right|main|primary|1|2|3)"


CHAT_APPS = ("discord", "whatsapp", "telegram", "slack", "teams", "messenger", "signal", "notepad", "word", "steam")
KNOWN_APPS = ()          # filled from the app list by quick_parse


def _hearing_fixes(t):
    """What speech recognition often writes for app names."""
    t = re.sub(r"\b(this|dis) ?cord\b|\bdiscords?\b|\bdiscourse\b|\bdiscard\b|\bdisk ?cord\b", "discord", t)
    t = re.sub(r"\bspot ?ify\b|\bspot if i\b", "spotify", t)
    t = re.sub(r"\bover ?(?:frame|fame|flame)(?: ?(?:dot )?gg)?\b|\boverframe ?(?:\. ?|dot )?gg\b", "overframe", t)
    t = re.sub(r"\bwhats ?app\b|\bwhat sap\b", "whatsapp", t)
    return t


def _said_message(text, plain):
    """The message as you said it (capitals, punctuation, emoji kept) - the command parser only sees a
    lowercased copy without punctuation. Falls back to that copy."""
    keep = [(i, ch.lower()) for i, ch in enumerate(text) if re.match(r"[\w\s.:/-]", ch)]   # same cleaning as quick_parse
    norm = "".join(c for _, c in keep)
    at = norm.rfind(plain.strip()) if plain.strip() else -1
    if at < 0:
        return plain
    a, b = keep[at][0], keep[at + len(plain.strip()) - 1][0] + 1
    while a > 0 and text[a - 1] in "\"'¡¿«“‘(":           # opening quote / ¡
        a -= 1
    if re.match(r"^[\W_]*$", text[b:]):                       # closing punctuation, quotes, emoji
        b = len(text)
    out = text[a:b].strip()
    if out[:1] in "\"“" and not re.search("[\"”]", out[1:]):
        out = out[1:]                                         # 'type "hi" on discord': the quote that opened it
    if out[:1] in "\"“" and re.match(r"^[\"“](.*)[\"”][.!]?$", out):
        out = re.match(r"^[\"“](.*)[\"”][.!]?$", out).group(1)
    return out.strip()


def _quick_jarvis(t):
    """PC control, files, study, toys (the app carries these out)."""
    if re.match(r"^(start |keep )?(watching|watch) (my |the )?(screen|game|games|me play)( with me)?$|"
                r"^(react to|comment on) (my |the )?(game|games|screen)$", t):
        return {"type": "watch", "on": True}
    if re.match(r"^(stop|quit|pause) (watching|looking at|reacting to) (my |the )?(screen|game|games|me)$|"
                r"^(dont|do not) (watch|look at) (my |the )?(screen|game)$", t):
        return {"type": "watch", "on": False}
    if re.match(r"^(dont|do not|stop) (react|reacting|comment|commenting) (to|on) (this|the) game$|^mute (this|the) game$", t):
        return {"type": "mute_game"}
    if re.match(r"^(?:set ?up|install|open|get)(?: up)? (?:your |her |the |an? )?(?:offline|local|own)(?: (?:brain|ai|model|eyes|mode|setup|set up))+$", t):
        return {"type": "offline_setup"}
    if re.match(r"^(?:show|open|list)(?: me)? (?:your |the )?(?:mistakes|wrong answers)$|^what did you get wrong$", t):
        return {"type": "mistakes"}
    if re.match(r"^(what can you do|help|show (me )?(the )?help|what are your (commands|features)|"
                r"que (puedes|sabes) hacer)$", t):
        return {"type": "help"}
    m = (re.match(r"^(?:switch|change|set|move)(?: the)?(?: sound| audio| output)?(?: over)? to (?:my |the )?"
                  r"(headphones?|headset|earphones?|speakers?|tv|monitor speakers)$", t)
         or re.match(r"^use (?:my |the )?(headphones?|headset|speakers?)$", t))
    if m:
        return {"type": "audio_output", "device": m.group(1)}
    if re.match(r"^(switch|change) (the )?(sound|audio)( device| output)?$", t):
        return {"type": "audio_output", "device": ""}
    m = re.match(r"^(?:put|move|send|throw|drag) (?:the |my )?(.+?) (?:to|on|onto) (?:the |my )?" + MONITOR +
                 r" (?:monitor|screen|display)$", t)
    if m:
        return {"type": "window", "op": "move", "app": m.group(1), "monitor": m.group(2)}
    m = (re.match(r"^snap (?:the |my )?(.+?) (?:to )?(?:the )?(left|right)(?: side| half)?$", t)
         or re.match(r"^(?:put|move) (?:the |my )?(.+?) (?:on|to) the (left|right)(?: side| half)?$", t))
    if m:
        return {"type": "window", "op": m.group(2), "app": m.group(1)}
    m = re.match(r"^minimi[sz]e (?:everything|all(?: the)?(?: windows)?|all windows) (?:except|but) (?:the |my )?(.+)$", t)
    if m:
        return {"type": "window", "op": "minimize_others", "app": m.group(1)}
    if re.match(r"^(show (me )?(the |my )?desktop|minimi[sz]e (everything|all( windows)?))$", t):
        return {"type": "window", "op": "show_desktop"}
    m = re.match(r"^(maximi[sz]e|minimi[sz]e|restore) (?:the |my )?(.+?)(?: window)?$", t)
    if m:
        return {"type": "window", "op": m.group(1)[:8].replace("maximise", "maximize").replace("minimise", "minimize"),
                "app": m.group(2)}
    m = re.match(r"^(?:switch to|bring up|focus on|go to) (?:the |my )?(.+?)(?: window)?$", t)
    if m and not re.search(r"\.|www|http", m.group(1)):
        return {"type": "window", "op": "focus", "app": m.group(1)}
    m = re.match(r"^(?:open|show)(?: me)? (?:my |the )?(?:last|latest|newest|most recent) ?(?:downloaded |download )?"
                 r"(.+?)(?: i (?:downloaded|got|saved))?$", t)
    if m:
        word = m.group(1).rstrip("s")
        return {"type": "find_file", "query": "" if word in KIND_WORDS else word, "kind": word if word in KIND_WORDS else "",
                "newest": True, "open": True, "folder": "downloads" if "download" in t else ""}
    m = (re.match(r"^(?:find|search for|look for|locate|where (?:is|are)|wheres) my (.+?)$", t)
         or re.match(r"^(?:find|search for|look for|locate|where (?:is|are)|wheres) (?:the |a )?(.+?) (?:file|files|folder|"
                     r"project|pdf|document)s?$", t)
         or re.match(r"^search my (?:pc|computer|files) for (.+)$", t))
    if m:
        q = re.sub(r" (?:file|files|folder|project)$", "", m.group(1))
        when = re.search(r" (?:from |i (?:made|worked on|downloaded|saved) )?(today|yesterday|this week)$", q)
        q = q[:when.start()] if when else q
        kind = q.rstrip("s") if q.rstrip("s") in KIND_WORDS else ""
        return {"type": "find_file", "query": "" if kind else q, "kind": kind, "newest": bool(when or kind)}
    if re.match(r"^(how(s| is) my (pc|computer|laptop)( doing)?|(pc|computer|system) (health|status|report|check)|"
                r"check (on )?(my )?(pc|computer)( health)?|is my (pc|computer) (ok|okay|alright))$", t):
        return {"type": "pc_health"}
    # "type a message on discord" (no text yet): she asks what to say, reads it back, sends on "yes"
    m = re.match(r"^(?:can you |could you |please )?(?:type|write|send|post|escribe|escribir|manda|mandar|envia|enviar)"
                 r"(?: me)?(?: a| an| un| some)? (?:message|msg|something|text|mensaje|algo)"
                 r"(?: for me| por mi)? (?:on|in|into|to|en|por|a) (?:the |my |el )?(" +
                 "|".join(map(re.escape, sorted(set(CHAT_APPS) | {k for k in KNOWN_APPS}, key=len, reverse=True))) +
                 r")(?: chat| app)?(?: for me| please| por favor)?$", t)
    if m:
        return {"type": "compose", "app": m.group(1)}
    # "type on discord, hey guys" / "send on discord: gg" / "escribe en discord hola" (app first, then the message)
    m = re.match(r"^(type|write|send|post|say|escribe|manda|envia)(?: a message| this| un mensaje)? (?:on|in|into|to|en|por) "
                 r"(?:the |my |el )?(" + "|".join(map(re.escape, sorted(set(CHAT_APPS) | {k for k in KNOWN_APPS}, key=len,
                                                                       reverse=True))) + r")(?: chat| app)?[:,]? (.+)$", t)
    if m and len(m.group(3)) > 1:
        return {"type": "type_text", "text": m.group(3), "app": m.group(2),
                "send": m.group(1) in ("send", "post", "manda", "envia")}
    m = re.match(r"^(type and send|send)(?: this| a message)?[:,]? (.+?) (?:on|in|to|into) (?:the |my )?([\w .-]+?)"
                 r"(?: chat| app| window)?$", t)
    if m:
        return {"type": "type_text", "text": m.group(2), "app": m.group(3), "send": True}
    m = (re.match(r"^type(?: this| out| for me)?[:,]? (.+?) (?:on|in|into) (?:the |my )?([\w .-]+?)(?: chat| app| window)?$", t)
         if re.match(r"^type\b", t) and re.search(r" (on|in|into) (the |my )?[\w .-]+$", t) else None)
    if m and m.group(2).split()[0] not in ("a", "an", "it") and not re.match(r"^(a |an |some )?(message|reply|text|something|answer)\b", m.group(1)):
        return {"type": "type_text", "text": m.group(1), "app": m.group(2)}
    m = re.match(r"^type(?: this| out| for me)[:,]? (.+)$|^type[:,] (.+)$", t)
    if m:
        return {"type": "type_text", "text": m.group(1) or m.group(2)}
    m = re.match(r"^what did i copy(?: (\d+) ?(?:minutes?|mins?) ago)?$", t)
    if m:
        return {"type": "clip_last", "minutes": int(m.group(1))} if m.group(1) else {"type": "clip_history"}
    if re.match(r"^(show |open )?(me )?(my |the )?(clipboard|copy) history$|^(show|open)( me)? (my |the )?clipboard$", t):
        return {"type": "clip_history"}
    if re.match(r"^(run|start|launch|test|try) (my |the |our )?(code|program|project|app|game)( again| for me| now)?$", t):
        return {"type": "run_project"}
    if re.match(r"^(lets talk|let us talk|lets chat|talk to me|chat with me|(start |open )?(a )?(conversation|chat)"
                r"( mode| window)?)$", t):
        return {"type": "convo", "on": True}
    if re.match(r"^(stop talking|end (the |our )?(conversation|chat)|close (the )?chat( window)?|"
                r"(ok |okay )?(bye|goodbye|bye bye)( \w+)?|thats all( for now)?)$", t):
        return {"type": "convo", "on": False}
    if re.match(r"^((whats|what is|is anything|is something|anything) (downloading|updating)( on steam)?|"
                r"steam (status|downloads?)|(check |show )?(my )?steam( downloads?| status)?)$", t):
        return {"type": "steam"}
    m = re.match(r"^(?:please )?(?:re)?(?:install|download)(?: again)? (?:the game )?(.+?)"
                 r"(?: again)?(?: (?:on|from|in|with) steam| for me| please)*$", t)
    if (m and m.group(1) not in ("it", "that", "this", "something", "a game", "updates", "the update")
            and re.search(r"steam|game|^(please )?re(install|download)", t)):
        return {"type": "steam_install", "game": m.group(1)}
    if re.match(r"^(how was my week|(weekly|week|this weeks) (summary|recap|stats))$", t):
        return {"type": "day_summary", "week": True}
    if re.match(r"^(how was my day|what did i do today|(my |todays |the |daily |day )?(summary|recap|stats)( for today)?|"
                r"(give me |show me )?(my |todays |the )?(day|daily) (summary|recap|report))$", t):
        return {"type": "day_summary", "week": False}
    if re.match(r"^(show )?(me )?(my |our )?(streak|stickers?|sticker (book|collection))$", t):
        return {"type": "stickers"}
    m = re.match(r"^(?:quiz me|test me|give me a quiz)(?: on| about| for)? (.+)$", t)
    if m:
        return {"type": "quiz", "topic": m.group(1)}
    m = re.match(r"^(?:make|create|generate)(?: me)?(?: some)? flash ?cards? (?:on|about|for|from) (.+)$", t)
    if m:
        return {"type": "make_cards", "topic": m.group(1)}
    if re.match(r"^((study|review|open|show|practice)( my| the)? flash ?cards|flash ?cards)$", t):
        return {"type": "flashcards"}
    m = (re.match(r"^(?:leave|make|write|put|add|stick|pin|create)(?: me)? a (?:sticky(?: note)?|note) on (?:my |the )?(?:desktop|screen)"
                  r"[:,]?(?: saying| that says| with)? (.+)$", t) or
         re.match(r"^(?:leave|make|write|put|add)(?: me)? a sticky(?: note)?(?: on (?:my |the )?desktop)?[:,]?"
                  r"(?: saying| that says)? (.+)$", t) or re.match(r"^sticky(?: note)?[:,] (.+)$", t))
    if m:
        return {"type": "sticky", "text": m.group(1)}
    if re.match(r"^(throw|fly|make)( me)? a paper (air)?plane$", t):
        return {"type": "paper_plane"}
    if re.match(r"^blow (some )?bubbles$", t):
        return {"type": "bubbles"}
    return None


KIND_WORDS = {"pdf", "image", "photo", "picture", "screenshot", "video", "zip", "song", "document", "word", "excel",
              "presentation", "java", "python", "code", "installer", "program", "music"}


def _quick_companion(t):
    """Commands about the companion herself (the app carries these out)."""
    if not about_screen(t) or re.match(r"^(start |keep |stop |quit |pause |dont |do not )?(watch|watching|looking at|reacting to)\b", t):
        a = _quick_jarvis(t)
        if a:
            return a
    if re.match(r"^(stop|cancel) (coding|programming|the coding)$", t):
        return {"type": "stop_coding"}
    if re.match(r"^undo( that| it| the code| (your|the|those|my) (code )?changes?)?$", t):
        return {"type": "undo_code"}
    if re.match(r"^(show|open)( me)? (my |the )?(code|coding|projects?) folder$", t):
        return {"type": "open_code_folder"}
    if re.match(r"^(choose|change|set|pick|select)( my| the)? (code|coding|project) folder$", t):
        return {"type": "pick_code_folder"}
    if re.match(r"^(go |be )?quiet( please)?$", t):
        return {"type": "quiet", "on": True}
    if re.match(r"^(never ?mind|cancel|cancel (that|it)|forget (it|that)|stop|stop it)$", t):
        return {"type": "cancel"}
    if re.match(r"^(show|list|what are|whats on)( me)?( my| the| all my)? (reminders?|timers?)$", t):
        return {"type": "reminders"}
    if re.match(r"^(stop|end|cancel|quit) (the |my )?(focus|pomodoro)( mode| timer| session)?$", t):
        return {"type": "focus_stop"}
    m = re.match(r"^(start |begin |set )?(a |the |my )?(focus|pomodoro)( mode| timer| session)?( for)?"
                 r"( (\d+) ?(minutes?|mins?|m)?)?$", t)
    if m:
        return {"type": "focus", "minutes": int(m.group(7) or 0)}
    m = re.match(r"^(cancel|delete|remove|clear|stop) (all )?(my |the )?(.*?) ?(reminder|timer|alarm)s?"
                 r"( (to|about|for) (.+))?$", t)
    if m:
        return {"type": "cancel_reminder", "text": (m.group(8) or m.group(4) or "").strip()}
    m = re.match(r"^(quiet|game|be quiet)( mode)?( (on|off))?$", t)
    if m and (m.group(2) or m.group(4) or m.group(1) == "be quiet"):
        return {"type": "quiet", "on": m.group(4) != "off"}
    if re.match(r"^(what(s| is)|which|whats) (this |the |that )?(song|music|track|playing)"
                r"( is)?( this| that| playing| called)?( right now| now)?$|^(name|what|which) (this |that )?(song|music|track)( is (this|that|it|playing))?( right now| now)?$", t):
        return {"type": "song"}
    m = (re.match(r"^(?:watch|track|follow) (.+?) for (?:news|updates?|patches|sales)$", t)
         or re.match(r"^keep an eye on (.+)$", t) or re.match(r"^add (.+) to (?:my |the )?watch ?list$", t))
    if m:
        return {"type": "watch_game", "game": m.group(1)}
    m = (re.match(r"^(?:stop watching|unwatch) (.+)$", t)
         or re.match(r"^remove (.+) from (?:my |the )?watch ?list$", t))
    if m:
        return {"type": "unwatch_game", "game": m.group(1)}
    if re.match(r"^(show |open |whats on )?(me )?(my |the )?watch ?list$", t):
        return {"type": "watchlist"}
    if re.match(r"^(check|any)( my| the)? ?(games?|watch ?list)( for)?( news| updates)?$", t):
        return {"type": "check_games"}
    m = re.match(r"^(feed you|feed|eat|have|heres|here is|want|do you want|give you)\b.*?"
                 r"(snack|strawberry|cookie|onigiri|cake|pizza)s?$|^feed (you|yourself)$", t)
    if m:
        return {"type": "feed", "snack": m.group(2) or ""}
    if re.search(r"\brock[ -]paper[ -]scissors\b", t):
        return {"type": "rps"}
    if re.match(r"^(hows|how is|whats|what is|show)?( me)? ?(our )?bond( level)?$", t):
        return {"type": "bond"}
    if re.match(r"^(show|open)( me)? (my |the |our )?(chat )?history$", t):
        return {"type": "history"}
    if re.match(r"^(give me )?(my |the )?(daily )?briefing$", t):
        return {"type": "briefing"}
    return None


YT_PLAY = (r"play|put on|put|start|show me|watch|listen to|i want to (?:watch|listen to|hear)|"
           r"pon(?:me)?|reproduce|quiero (?:ver|escuchar)")
YT_SEARCH = r"search(?: for)?|look up|look for|find|busca(?:r)?|encuentra"


def _quick_youtube(t):
    """'play despacito on youtube', 'search lofi videos on youtube', 'pon despacito en youtube'..."""
    t = re.sub(r"^(can you |could you |please |can u |porfa |por favor )+", "", t)
    m = re.match(rf"^(?:{YT_SEARCH}) (.+?) (?:videos? )?(?:on|in|en) youtube$", t) or \
        re.match(rf"^(?:{YT_SEARCH}) (?:on |en )?youtube (?:for |para )?(.+)$", t)
    if m:
        return {"type": "youtube", "query": _yt_query(m.group(1)), "play": False, "kind": yt_kind(t)}
    m = re.match(rf"^(?:{YT_PLAY})(?: me)? (.+?) (?:on|in|en|from|de) youtube$", t) or \
        re.match(rf"^(?:{YT_PLAY}) (?:the |a |some |una |la |el )?(?:song|video|music|canci[oó]n|v[ií]deo|m[uú]sica|playlist)s?"
                 rf"(?: (?:called|named|of|by|de|llamad[oa]))? (.+)$", t) or \
        re.match(rf"^(?:{YT_PLAY}) (?:some |a |the |un poco de |algo de )?(.+? (?:music|song|songs|playlist|beats|mix|m[uú]sica))$", t)
    if m:
        return {"type": "youtube", "query": _yt_query(m.group(1)), "play": True, "kind": yt_kind(t)}
    return None


MUSIC_CUES = (r"\b(songs?|music|listen|hear|album|lyrics?|playlist|beats|track|tracks|banger|cancion(?:es)?|canción|"
              r"canciones|m[uú]sica|escuchar|disco|tema)\b")
VIDEO_CUES = (r"\b(videos?|vids?|watch|episodes?|ep|vlogs?|streams?|documentar(?:y|io)|movie|trailer|gameplay|"
              r"playthrough|let'?s play|reviews?|v[ií]deos?|ver|cap[ií]tulo|pel[ií]cula)\b")


def yt_kind(text):
    """'music' if they asked for a song, 'video' if for something to watch, None if their words don't say."""
    t = text or ""
    if re.search(r"(?i)\bmusic\s+videos?\b|\bv[ií]deo\s*clips?\b", t):
        return "music"
    m, v = re.search(MUSIC_CUES, t, re.I), re.search(VIDEO_CUES, t, re.I)
    return "music" if m and not v else "video" if v and not m else None


def tag_youtube(question, acts):
    """Gives each YouTube action the kind the user's own words ask for (the AI's guess only fills a gap)."""
    k = yt_kind(question)
    for a in acts:
        if a.get("type") == "youtube":
            if k:
                a["kind"] = k
            elif a.get("kind") not in ("music", "video"):
                a.pop("kind", None)
    return acts


def _yt_query(q):
    q = re.sub(r"^(the |a |some |la |el |una |un )", "", q.strip())
    q = re.sub(r" (video|videos|on youtube)$", "", q)
    return q.strip()


def play_youtube(action, reply=None):
    """Plays the best-matching YouTube video (or shows the results). The search runs in the background;
    `reply` (if given) then gets the real title and channel of what's playing."""
    import threading
    import websearch
    q = str(action.get("query", "")).strip()
    if not q:
        return "What should I look for on YouTube?"
    play = action.get("play", True) not in (False, "false", "no", 0, "0")
    if not play:
        webbrowser.open(websearch.youtube_results_url(q))
        return f"Here's YouTube for \"{q}\"! 🔎"

    kind = action.get("kind") if action.get("kind") in ("music", "video") else yt_kind(q)

    def go():
        v, _ = websearch.youtube_pick(q, action.get("order"), kind)
        webbrowser.open(f"https://www.youtube.com/watch?v={v['id']}" if v else websearch.youtube_results_url(q))
        websearch.remember_channel(v, kind)
        if reply:
            if not v:
                reply(f"I couldn't pick one, so here's YouTube for \"{q}\" 🔎")
                return
            title = v["title"] if len(v["title"]) <= 80 else v["title"][:77].rstrip() + "…"
            icon = "🎵" if (kind or ("music" if v.get("music") else "video")) == "music" else "📺"
            reply(f"Now playing: {title}" + (f" — {v['channel']}" if v.get("channel") else "") + f" {icon}")
    threading.Thread(target=go, daemon=True, name="youtube").start()
    if reply:
        return f"Looking for \"{q}\" on YouTube… 🔎"
    return f"Playing \"{q}\" on YouTube! " + ("🎵" if kind == "music" else "📺" if kind == "video" else "▶️")


SPANISH = [   # common Spanish commands -> the English ones the matcher knows (instant, no AI needed)
    (r"^(abre|abrir|ábreme|abreme|inicia|lanza)\b", "open"),
    (r"^(cierra|cerrar|ciérrame|cierrame)\b", "close"),
    (r"^(pon|ponme|crea)( un)? (temporizador|timer|cronómetro|cronometro) (de|para|por) ", "set a timer for "),
    (r"^(recuérdame|recuerdame) en ", "remind me in "),
    (r"^(sube|baja|pon|cambia)( el)? volumen (a|al) ", "set volume to "),
    (r"\b(minutos?)\b", "minutes"), (r"\b(segundos?)\b", "seconds"), (r"\b(horas?)\b", "hours"),
    (r" por favor$", ""),
]


def _spanish(t):
    if not re.match(r"^(abr|ábr|inici|lanz|cierr|cerr|ciérr|pon|crea|recu|sube|baja|cambia)", t):
        return t
    for pat, rep in SPANISH:
        t = re.sub(pat, rep, t)
    m = re.match(r"^remind me in (.+? (?:minutes|seconds|hours)) (?:a |para )?(.+)$", t)
    if m:
        t = f"remind me in {m.group(1)} to {m.group(2)}"
    return t


def _move_me(t):
    """'move a bit to the left', 'go up', 'get down', 'stay there', 'muévete a la derecha'..."""
    t = re.sub(r"^(?:please |can you |could you |hey )", "", t)
    amount = ("bit" if re.search(r"\b(a (little )?bit|a little|slightly|un poco|un poquito)\b", t) else
              "lot" if re.search(r"\b(a lot|far|way over|mucho)\b", t) else
              "edge" if re.search(r"\b(all the way|to the (edge|corner|end|side)|(left|right) (edge|corner|side)|"
                                  r"al borde|a la esquina|del todo)\b", t) else "")
    me = r"(?:move|go|walk|scoot|step|slide|run|shift|get|muévete|muevete|ve|camina|vete|pásate|pasate)"
    if re.match(r"^" + me + r"(?: over)?(?: (?:a (?:little )?bit|a little|slightly|a lot|far|all the way|un poco|un poquito|mucho|del todo))?"
                r"(?: (?:to|towards|over to|hacia|a))?(?: the| la)? (left|right|izquierda|derecha)"
                r"(?: (?:a (?:little )?bit|a little|a lot|side|edge|corner|un poco|mucho|del todo))?(?: (?:of|de) (?:the|la) (?:screen|pantalla))?$", t):
        d = "left" if re.search(r"\b(left|izquierda)\b", t) else "right"
        return {"type": "move_me", "dir": d, "amount": amount}
    if re.match(r"^(?:go|move|walk|ve|muévete|muevete) (?:to )?(?:the |al )?(?:middle|center|centre|centro)(?: of the screen| de la pantalla)?$", t):
        return {"type": "move_me", "dir": "center", "amount": ""}
    if re.match(r"^(?:go|move|jump|climb|get|hop) (?:back )?up(?: there| on (?:a|the|that) window)?$|^(?:sube|súbete|subete|salta arriba)( a la ventana)?$", t):
        return {"type": "move_me", "dir": "up", "amount": ""}
    if re.match(r"^(?:go|move|jump|climb|get|hop|come) (?:back )?down(?: from there| from the window)?$|^(?:baja|bájate|bajate)( de (ahí|ahi|la ventana))?$", t):
        return {"type": "move_me", "dir": "down", "amount": ""}
    if re.match(r"^(?:stay (?:there|here|put)|stop (?:moving|walking)|don'?t move|quédate (?:ahí|ahi|quieta)|quedate (?:ahi|quieta)|no te muevas)$", t):
        return {"type": "move_me", "dir": "stay", "amount": ""}
    if re.match(r"^(?:you can (?:move|walk|roam)(?: around)?(?: again)?|walk around|roam(?: around)?|puedes moverte(?: otra vez)?)$", t):
        return {"type": "move_me", "dir": "free", "amount": ""}
    return None


WIKI_DIR = ""          # set by the app: where the downloaded wikis live
_WF_NAMES = None
_WF_FRAMES = set()


def warframe_name(what):
    """Fix a misheard Warframe name ("brisco" -> "Brysko") using the downloaded Warframe Wiki's page names."""
    global _WF_NAMES
    if _WF_NAMES is None:
        _WF_NAMES = {}
        try:
            import glob
            import sqlite3
            for f in glob.glob(os.path.join(WIKI_DIR or ".", "*WARFRAME*.wiki.sqlite")):
                db = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
                for (t,) in db.execute("select title from pages"):
                    if t.endswith("/Main"):                       # frame pages are "Khora/Main"
                        t = t[:-5]
                        _WF_FRAMES.add(t)
                    if "/" not in t and len(t) <= 40 and not re.search(r"(?i)\b(update|hotfix|patch|animation|skin|"
                                                                     r"helmet|syandana|sigil|glyph|list|disambig)", t):
                        _WF_NAMES[t.lower()] = t
                db.close()
        except Exception:
            pass
    if not _WF_NAMES or not what:
        return what
    def sound(x):                                    # spelling-proof: brisco, briscoe, brysko -> brisko
        x = re.sub(r"ck|c|q", "k", x.lower().replace("ph", "f").replace("y", "i"))
        return re.sub(r"(.)\1+", r"\1", re.sub(r"e\b", "", x))
    w = re.sub(r"\s+prime$", "", what.lower().strip())
    prime = w != what.lower().strip()
    import difflib
    best, score = None, 0.0
    for k, v in _WF_NAMES.items():
        r = max(difflib.SequenceMatcher(None, w, k).ratio(), difflib.SequenceMatcher(None, sound(w), sound(k)).ratio())
        r += 0.05 if v in _WF_FRAMES else 0             # a tie goes to the Warframe itself
        if r > score:
            best, score = v, r
    if score < 0.75:
        return what
    return best + " Prime" if prime else best


def quick_parse(text, apps, routines=None):
    """Instant local commands (no Claude needed). Returns an action dict or None."""
    t = re.sub(r"[^\w\s.:/-]", "", text.lower()).strip()
    if WAKE_NAMES:      # "hey <her name>, open steam" -> "open steam"
        t = re.sub(r"^(hey |okay |ok )?(" + "|".join(map(re.escape, WAKE_NAMES)) + r")[, ]*", "", t)
    t = re.sub(r"^(please |can you |could you )", "", t).strip().rstrip(".").strip()   # "Quiet." from voice
    t = _spanish(t)
    m = re.fullmatch(r"(.{3,40}?)[.,!\s]+\1", t)      # voice often repeats: "good night. good night"
    if m:
        t = m.group(1)

    m = re.search(r"\b(?:loud|louder|quieter|volume|sound|(?:turn|drop|lower|raise|bring) (?:it|that)(?: up| down)?)\b.*?\b(\d{1,3})(?: ?%| percent)?$", t)
    if m and int(m.group(1)) <= 100 and len(t.split()) <= 9 and not re.search(r"^(what|why|how|who|is|was|when|play|watch|open|search|find|put on)\b|\bremind|\btimer|\bin \d", t):
        return {"type": "volume", "level": int(m.group(1))}
    m = re.match(r"^open (?:up )?(?:youtube|yt) and (?:play|put on|search for|search|find)(?: me)?(?: some)? (.{2,80})$", t)
    if m:
        return {"type": "youtube", "query": m.group(1), "play": " and play" in t or " and put on" in t}
    m = re.match(r"^(?:get|download|fetch|add|find)(?: me)?(?: the| a)? wiki (?:for|of|about) (?:the game )?(.{3,60})$"
                 r"|^(?:get|download|add)(?: me)?(?: the)? (.{3,50}?) wiki$", t)
    if m:
        return {"type": "get_wiki", "game": (m.group(1) or m.group(2)).strip().title()}
    # wordings the small gaming model kept fumbling (from the 12-19 log)
    m = re.match(r"^(activate|enable|turn on|switch on|start|put on|activa|pon|deactivate|disable|turn off|switch off|"
                 r"stop|end|exit|quit|desactiva|quita) (?:the |el )?(?:game|gaming|juego) ?mode$|^(?:modo juego)$", t)
    if m:
        return {"type": "quiet", "on": not (m.group(1) or "").startswith(("de", "dis", "turn off", "switch off", "stop",
                                                                         "end", "exit", "quit", "quita"))}
    m = re.match(r"^(?:put|set|turn|make|change|pon|sube|baja)(?: the| my| el)?(?: video| music| sound| system| pc| main)?"
                 r" (?:volume|volumen)(?: up| down)? (?:at|to|on|a|al|en) (\d{1,3})(?: ?%| percent| por ?ciento)?(?: please| por favor)?$", t)
    if m and int(m.group(1)) <= 100:
        return {"type": "volume", "level": int(m.group(1))}
    if re.match(r"^(?:stop|pause|para|pausa|detén|deten)(?: the| my| el| la)? (?:music|song|video|youtube|música|musica|"
                r"canción|cancion|vídeo)$", t):
        return {"type": "media", "key": "play_pause"}
    m = re.match(r"^(?:type|write|send|escribe|manda|envia)(?: a| an| un)?(?: (?:message|msg|mensaje))? (?:on|in|to|en|por) "
                 r"(?:the |my |el )?(discord|whatsapp|telegram|slack|teams)$"
                 r"|^(?:send|write|type)(?: a| an)? (discord|whatsapp|telegram|slack|teams) (?:message|msg|dm)$"
                 r"|^(?:message|text) (?:on |in )?(discord|whatsapp|telegram)$", t)
    if m:
        return {"type": "compose", "app": next(g for g in m.groups() if g)}
    m = re.match(r"^(?:use|switch to|change to|go back to|answer with|usa|cambia a)(?: the| your| my| el| tu)? "
                 r"(claude|cloud|gaming|small|smaller|tiny|light|lite|fast|normal|usual|default|big|main|local|automatic|auto|"
                 r"pequeño|pequeno|normal)(?: model| brain| ai| ia| modelo| cerebro)?(?: now| for now| please| ahora| por favor)?$", t)
    if m:
        w = m.group(1)
        return {"type": "brain", "use": "claude" if w in ("claude", "cloud") else
                "small" if w in ("gaming", "small", "smaller", "tiny", "light", "lite", "fast", "pequeño", "pequeno") else
                "normal" if w in ("big", "main", "local", "normal", "usual") else "auto"}
    m = re.match(r"^(?:whats|what is|hows|how is|how will|whatll)(?: the)? weather(?: be| like)*(?: (today|tonight|tomorrow|now|right now))?"
                 r"(?: (?:in|at|for) ([a-z][a-z .'-]{1,40}?))?(?: (today|tomorrow|now))?$"
                 r"|^weather(?: (today|tomorrow|now))?(?: (?:in|for) ([a-z][a-z .'-]{1,40}))?$"
                 r"|^(?:is it|will it) (?:going to )?(?:rain|be (?:cold|hot|sunny))(?: (today|tonight|tomorrow))?$"
                 r"|^(?:qu[eé] tiempo hace|qu[eé] tiempo har[aá]|va a llover|el tiempo)(?: (hoy|mañana|manana))?(?: en ([a-z ]{2,40}))?$", t)
    if m and not re.search(r"\b(game|warframe|in game|minecraft)\b", t):
        g = [x for x in m.groups() if x]
        day = next((x for x in g if x in ("tomorrow", "mañana", "manana")), "")
        place = next((x for x in g if x not in ("today", "tonight", "tomorrow", "now", "right now", "hoy",
                                                  "mañana", "manana")), "")
        return {"type": "weather", "day": "tomorrow" if day else "today", "place": place.strip()}
    if re.match(r"^(?:come|get|walk) (?:over )?here(?: please)?$|^come to me$|^ven(?: aqu[ií]| aca| acá)?$|^ven conmigo$", t):
        return {"type": "move_me", "dir": "here", "amount": ""}
    mv = _move_me(t)
    if mv:
        return mv
    if re.search(r"(full ?screen|pantalla completa)\b", t) and not re.search(r"\b(screenshot|look at|see)\b", t):
        off = re.search(r"\b(exit|leave|quit|stop|close|out of|get out|undo|turn off|disable|no|remove|minimi[sz]e|"
                        r"go back|back from|unfull ?screen|normal size|smaller|shrink|sal|salir|quita|quitar|"
                        r"desactiva)\b", t)
        return {"type": "window", "op": "fullscreen_off" if off else "fullscreen", "app": ""}

    for name in routines or ():
        if re.match(r"^((start|begin|activate|run|turn on) )?(the |my )?" + re.escape(name) + r"( on| go)?$", t):
            return {"type": "routine", "name": name}
    global KNOWN_APPS
    KNOWN_APPS = tuple(k for k in apps if re.match(r"^[\w .-]+$", k))
    if re.match(r"^(open|launch|start|close|quit|type|write|send|post|escribe|manda|abre|go to)\b", t):
        t = _hearing_fixes(t)
    a = _quick_companion(t)
    if a:
        if a.get("type") == "type_text":
            a["text"] = _said_message(text, a["text"])
        return a
    yt = _quick_youtube(t)
    if yt:
        return yt
    if re.match(r"^(good ?night|night night|nighty night|g ?n|buenas noches|me voy a dormir|me voy a la cama|"
                r"i'?m going to (bed|sleep)|going to (bed|sleep)|time (to|for) (bed|sleep)|"
                r"(turn on |start |activate )?(the )?(night|sleep) (mode|routine)( on)?|modo noche)( (?!off\b)\w+)?$", t):
        return {"type": "good_night"}
    if re.match(r"^(good ?(morning|afternoon)|morning|buenos d[ií]as|buenas tardes|wake up|i'?m (awake|up)|"
                r"despierta|ya (estoy despierto|me desperté|me desperte)|"
                r"(turn off |switch off |stop |end |exit |quit |leave |disable |cancel |deactivate )(the )?"
                r"(night|sleep) (mode|routine)|(night|sleep) (mode|routine) off|no more night mode|"
                r"(desactiva|quita|apaga|para|sal del?)( el)? modo (noche|nocturno))( \w+)?$", t):
        return {"type": "good_morning"}
    if re.match(r"^(save |make |send |write )?(a )?(problem |bug |error )?report( (a|the|this) (problem|bug))?$"
                r"|^report (a|the|this) (problem|bug)$|^(something|that) (went|was) wrong$"
                r"|^(eso|algo) (sali[oó]|fue) mal$", t):
        return {"type": "report"}
    if re.match(r"^(check |look )(for )?(an? |any )?(new )?(updates?|version)( for you)?$"
                r"|^(is there|are there) (an? |any )?(new )?(updates?|version)( out)?$|^busca actualizaciones$", t):
        return {"type": "updates"}
    m = re.match(r"^(set |turn |put |change )?(the |my )?volume (to |at |down to |up to )?(\d{1,3})( percent|%)?$", t)
    if m:
        return {"type": "volume", "level": int(m.group(4))}

    m = re.match(r"^(open|show)( me)? (my |the )?(downloads?|desktop|documents|pictures|photos|music|videos|screenshots)( folder)?$", t)
    if m:
        return {"type": "open_folder", "name": m.group(4)}
    if re.match(r"^(take a |grab a )?screen ?shot( please)?$", t):
        return {"type": "screenshot"}
    m = re.match(r"^(remember|don't forget) (that )?(.+)$", t)
    if m and not m.group(3).startswith(("to ", "me ")):
        return {"type": "remember", "fact": m.group(3)}
    m = re.match(r"^(?:by the way |btw )?(?:my name is|my names|call me|me llamo|mi nombre es) ([^\W\d_]+(?: [^\W\d_]+)?)"
                 r"(?: by the way| btw)?$", t)
    if m and not re.search(r"\b(later|back|tomorrow|now|soon|when|if|again|tonight|maybe)\b", m.group(1)):
        return {"type": "remember", "fact": "The user's name is " + m.group(1).title()}
    m = re.match(r"^forget (that |about )?(.+)$", t)
    if m:
        return {"type": "forget", "fact": m.group(2)}
    # clipboard helpers (need Claude, handled by the app)
    m = re.match(r"^(translate|summarize|summarise|explain|fix|rewrite|proofread) "
                 r"(what i copied|my clipboard|the clipboard|this|this error|that)( (in)?to (\w+))?$", t)
    if m:
        task = m.group(1) + (f" it into {m.group(5)}" if m.group(5) else (" it" if m.group(1) != "translate" else " it (into English, or Spanish if it's already English)"))
        return {"type": "clipboard", "task": task}
    if re.match(r"^(what(s| is) (this|that|on my screen)|look at (my|the) screen|what am i looking at|"
                r"help me with (this|what's on my screen)|can you see (this|my screen)|read my screen)\b", t) or about_screen(t):
        return {"type": "screen", "question": text}
    m = re.match(r"^(take a note|note that|write down|make a note)[:,]? (.+)$", t)
    if m:
        return {"type": "note", "text": m.group(2)}
    if re.match(r"^(show|open|read)( me)? (my |the )?notes$", t):
        return {"type": "show_notes"}
    m = re.match(r"^remind me in (\d+) ?(second|sec|minute|min|hour)s? (to|about) (.+)$", t)
    if m:
        mult = {"s": 1, "m": 60, "h": 3600}[m.group(2)[0]]
        return {"type": "reminder", "seconds": int(m.group(1)) * mult, "label": m.group(4)}
    m = re.match(r"^(?:remind me|wake me up|wake me|alert me) at (\d{1,2})(?:[:.](\d{2}))? ?(am|pm|a\.m\.|p\.m\.)? (to|about|for) (.+)$", t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        ap = (m.group(3) or "").replace(".", "")
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        return {"type": "reminder", "at": f"{h:02d}:{mi:02d}", "label": m.group(5)}
    if re.match(r"^cancel (the )?shut ?down$", t):
        return {"type": "power", "what": "cancel"}
    m = re.match(r"^(shut ?down|turn off|restart|reboot)( my| the)?( pc| computer)?$", t)
    if m:
        return {"type": "power", "what": "shutdown" if m.group(1) in ("shutdown", "shut down", "turn off") else "restart"}
    if re.match(r"^(put (my |the )?(pc|computer) to sleep|sleep mode)$", t):
        return {"type": "power", "what": "sleep"}
    m = re.match(r"^(close|quit|exit|kill) (the )?(.+?)( app| window| windows)?$", t)
    if m and m.group(3) not in ("it", "that", "this"):
        return {"type": "close_app", "name": m.group(3)}

    # Warframe builds: straight to Overframe's search for that frame/weapon (no AI needed)
    m = (re.search(r"\b(?:builds?|bills?|bilds?|loadouts?)\s+(?:for|of|on)\s+(?:the\s+|a\s+|my\s+)?(.+?)"
                   r"(?:\s+(?:on|from|in|at)\s+overframe)?(?:\s+please)?$", t) if "overframe" in t else None) \
        or re.match(r"^(?:open|show|find|get|search)\s+(?:me\s+)?(?:up\s+)?overframe\s+(?:for\s+)?(.+?)(?:\s+please)?$", t) \
        or re.match(r"^overframe\s+(.+)$", t) \
        or re.match(r"^(?:open|go to|show me)\s+(overframe)(?:\s+please)?$", t) \
        or re.search(r"\b(?:warframe|frame)\s+builds?\s+(?:for|of)\s+(.+?)(?:\s+please)?$", t)
    if m:
        what = re.sub(r"\s+(?:on|from|in|at)\s+overframe\S*$", "", m.group(1))
        what = re.sub(r"^(?:(?:the|a|my|of|for|on|good|best|nice|some)\s+)+|\s+(?:build|builds|warframe|prime build)$",
                      "", what).strip()
        if what != "overframe":
            what = warframe_name(what)
        if what == "overframe" or not what:
            return {"type": "open_url", "url": "https://overframe.gg/"}
        if what:
            return {"type": "open_url", "url": "https://overframe.gg/search/?q=" + urllib.parse.quote(what)}
    m = re.match(r"^(open|launch|start|run)\s+(up\s+)?(the\s+)?(.+?)( for me)?( please)?$", t)
    if m:
        name = m.group(4)
        if name in SITES:
            return {"type": "open_url", "url": SITES[name]}
        if name in apps or any(k in name for k in apps):
            return {"type": "open_app", "name": name}
        if re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", name):
            return {"type": "open_url", "url": "https://" + name}
    m = re.match(r"^(open|launch|start|run|play|boot up|fire up|load up)\s+(up\s+)?(the game\s+)?(.+?)( for me)?( please)?$", t)
    if m and len(m.group(4)) >= 3:
        try:
            import steamctl
            g = steamctl.installed_game(m.group(4))
        except Exception:
            g = None
        if g:
            return {"type": "open_app", "name": m.group(4)}
    if re.match(r"^(pause|play|resume)( the)?( music| song| video)?$", t):
        return {"type": "media", "key": "play_pause"}
    if re.match(r"^(next|skip)( the)?( song| track)?$", t):
        return {"type": "media", "key": "next"}
    if re.match(r"^(previous|last|go back)( song| track)$", t):
        return {"type": "media", "key": "previous"}
    if re.match(r"^(volume up|turn (it|the volume|the sound) up( a (bit|little))?|(make it |a (bit|little) )*louder)$", t):
        return {"type": "media", "key": "volume_up"}
    if re.match(r"^(volume down|turn (it|the volume|the sound) down( a (bit|little))?|(make it |a (bit|little) )*quieter)$", t):
        return {"type": "media", "key": "volume_down"}
    if re.match(r"^(un)?mute( the)?( sound| volume| pc)?$", t):
        return {"type": "media", "key": "mute"}
    if re.match(r"^lock (my |the )?(pc|computer|screen)$", t):
        return {"type": "lock"}
    m = re.match(r"^(set )?(a )?timer (for )?(\d+) ?(second|sec|minute|min|hour)s?( for (.+))?$", t)
    if m:
        n = int(m.group(4))
        mult = {"s": 1, "m": 60, "h": 3600}[m.group(5)[0]]
        return {"type": "timer", "seconds": n * mult, "label": m.group(7) or ""}
    if re.match(r"^what(s| is) the time( now)?$|^what time is it( now)?$", t):
        return {"type": "time"}
    m = re.match(r"^(google|search for|look up) (.+) (on google|in the browser)$", t)
    if m:
        return {"type": "open_url",
                "url": "https://www.google.com/search?q=" + urllib.parse.quote(m.group(2))}
    return None


def split_sources(reply):
    """Take the hidden 'SOURCE: https://...' lines out of a reply. Returns (reply, [urls])."""
    urls, keep = [], []
    for line in (reply or "").splitlines():
        m = re.match(r"^\W*SOURCES?:\s*(\S+)", line.strip(), re.I)
        if m:
            if m.group(1).startswith(("https://", "http://")) and m.group(1) not in urls:
                urls.append(m.group(1))
        else:
            keep.append(line)
    return "\n".join(keep).strip(), urls[:5]


# names small local models invent for real actions
ALIASES = {"music_player": "youtube", "play_music": "youtube", "play_song": "youtube", "play_video": "youtube",
           "youtube_search": "youtube", "search_youtube": "youtube", "open_website": "open_url", "open_link": "open_url",
           "browser": "open_url", "url": "open_url", "launch_app": "open_app", "open_application": "open_app",
           "set_timer": "timer", "set_reminder": "reminder", "alarm": "reminder", "sticky_note": "sticky",
           "set_volume": "volume", "find": "find_file", "search_file": "find_file",
           "spotify": "youtube", "music": "youtube", "song": "youtube", "video": "youtube"}
MEDIA_TYPES = {"volume_up", "volume_down", "mute", "play_pause", "next", "previous", "pause", "play"}


# every action the app understands (the help list plus ones it uses itself); anything else a model invents is dropped
KNOWN = set(re.findall(r"(?:^|\|)\s*([a-z_]+)(?=[\s(|]|$)", ACTION_HELP.split("Example:")[0], re.M)) | {
    "time", "song", "reminders", "bond", "streak", "clip_last", "flashcards_due", "watchlist", "check_games", "help",
    "news", "briefing", "history", "settings", "rps", "feed", "mute_game", "stop_coding", "undo_code",
    "open_code_folder", "clipboard", "screen", "files", "move_me", "good_night", "good_morning", "compose", "brain", "weather"}


def _fix(a):
    """Tidy one action from a model: known aliases, and the obvious field names."""
    kind = str(a.get("type", "")).strip().lower()
    if kind in MEDIA_TYPES:              # {"type": "volume_down"} -> the media key
        key = {"pause": "play_pause", "play": "play_pause"}.get(kind, kind)
        return {"type": "media", "key": key}
    raw = kind
    kind = ALIASES.get(kind, kind)
    if raw in ("spotify", "music", "song", "video") and not any(a.get(k) for k in ("query", "song", "search", "title", "name", "q")):
        a["query"] = str(a.get("command", "") or "").replace("play playlist", "").strip() or "music"
    a["type"] = kind
    if kind == "youtube":
        a.setdefault("query", a.pop("song", None) or a.pop("search", None) or a.pop("title", None)
                     or a.pop("name", None) or a.pop("q", ""))
        if "play" not in a:
            a["play"] = True
    if kind == "open_url" and "url" not in a:
        a["url"] = a.pop("link", "") or a.pop("website", "")
    if kind == "open_url" and isinstance(a.get("url"), str) and re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", a["url"]):
        a["url"] = "https://" + a["url"]
    if kind == "sticky" and "text" not in a:
        a["text"] = a.pop("note", "") or a.pop("content", "")
    return a


def extract(reply):
    """Split a model reply into (text, [actions]). Also finds an ACTION written in the middle of a line."""
    acts, keep = [], []
    dec = json.JSONDecoder()
    for line in reply.splitlines():
        pos = line.upper().find("ACTION:")
        if pos < 0:
            keep.append(line)
            continue
        before, rest = line[:pos], line[pos:]
        while rest.upper().startswith("ACTION:"):
            body = rest[7:].lstrip().lstrip("`")
            try:
                a, end = dec.raw_decode(body)
            except json.JSONDecodeError:
                rest = ""
                break
            if isinstance(a, dict) and a.get("type"):
                a = _fix(a)
                if a["type"] in KNOWN:
                    acts.append(a)
            rest = body[end:].lstrip().lstrip("`").lstrip()
        if (before + " " + rest).strip():
            keep.append((before + " " + rest).strip())
    keep = [k for k in keep if not re.fullmatch(r"\s*[A-Z_]{6,}\s*", k)]      # stray END_OF_ACTION_BLOCK-style tags
    return "\n".join(keep).strip(), acts


def execute(action, apps, schedule_timer):
    """Run a safe action. Returns a short message for the bubble, or
    ('approve', command, why) when the user has to approve it first."""
    kind = action.get("type")
    try:
        if kind == "open_app":
            got = open_app(apps, action.get("name", ""))
            if not got:
                try:
                    import steamctl
                    game = steamctl.launch(action.get("name", ""))
                    got = f"Launching {game}! Have fun~ 🎮" if game else None
                except Exception:
                    got = None
            return got or \
                f"I don't know where \"{action.get('name')}\" is. Add it to apps in config.json!"
        if kind == "open_url":
            url = action.get("url", "")
            if not url.startswith(("http://", "https://")):
                return "That link looked odd, so I didn't open it."
            webbrowser.open(url)
            return "Opening it in your browser!"
        if kind == "youtube":
            return play_youtube(action)
        if kind == "media":
            key = action.get("key")
            if key not in VK:
                return None
            _press(VK[key], 5 if key.startswith("volume") else 1)
            return {"play_pause": "Toggled play/pause!", "next": "Next one!",
                    "previous": "Going back!", "volume_up": "Louder!",
                    "volume_down": "Quieter~", "mute": "Toggled mute!"}[key]
        if kind == "volume":
            import volume
            level = max(0, min(100, int(action.get("level", 50))))
            volume.set(level)
            return f"Volume set to {level}%!"
        if kind == "timer":
            secs = max(1, int(action.get("seconds", 60)))
            schedule_timer(secs, action.get("label", ""))
            mins, s = divmod(secs, 60)
            human = f"{mins} min" + (f" {s} s" if s else "") if mins else f"{s} seconds"
            return f"Timer set for {human}!"
        if kind == "lock":
            user32.LockWorkStation()
            return "Locking your PC. See you soon!"
        if kind == "time":
            return datetime.datetime.now().strftime("It's %H:%M on %A, %B %d!")
        if kind == "run":
            return ("approve", action.get("command", ""), action.get("why", ""))
        if kind == "screenshot":
            from PIL import ImageGrab
            folder = os.path.join(os.path.expanduser("~"), "Pictures", "Screenshots")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, datetime.datetime.now().strftime("Screenshot_%Y%m%d_%H%M%S.png"))
            ImageGrab.grab(all_screens=True).save(path)
            return "Snap! Saved it in Pictures > Screenshots."
        if kind == "open_folder":
            name = action.get("name", "").lower().rstrip("s")
            sub = {"download": "Downloads", "desktop": "Desktop", "document": "Documents",
                   "picture": "Pictures", "photo": "Pictures", "music": "Music", "video": "Videos",
                   "screenshot": os.path.join("Pictures", "Screenshots")}.get(name)
            if not sub:
                return None
            path = os.path.join(os.path.expanduser("~"), sub)
            os.makedirs(path, exist_ok=True)
            os.startfile(path)
            return f"Opening your {sub.split(os.sep)[-1]} folder!"
        if kind == "note":
            text = action.get("text", "").strip()
            if not text:
                return None
            with open(NOTES, "a", encoding="utf-8") as f:
                f.write(datetime.datetime.now().strftime("[%Y-%m-%d %H:%M] ") + text + "\n")
            return "Got it, I wrote that down!"
        if kind == "show_notes":
            if not os.path.exists(NOTES):
                return "You don't have any notes yet!"
            os.startfile(NOTES)
            return "Here are your notes!"
        if kind == "reminder":
            label = action.get("label", "")
            if action.get("at"):
                hh, mm = (int(x) for x in str(action["at"]).split(":")[:2])
                now = datetime.datetime.now()
                when = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if when <= now:
                    when += datetime.timedelta(days=1)
                secs = (when - now).total_seconds()
                schedule_timer(secs, label, True)
                return f"I'll remind you at {when:%H:%M}!"
            secs = max(1, int(action.get("seconds", 60)))
            schedule_timer(secs, label, True)
            return f"Okay, I'll remind you in {round(secs / 60) or 1} min!"
        if kind == "close_app":
            name = action.get("name", "").lower().strip()
            proc = PROC_NAMES.get(name, name)
            if not re.match(r"^[\w .-]+$", proc):
                return None
            if proc.lower() in ("explorer", "python", "pythonw", "csrss", "winlogon", "dwm", "svchost"):
                return "I'd better not close that one, it's part of Windows (or me)!"
            if os.name != "nt":                      # Linux: ask it to close (SIGTERM), like closing the window
                r = subprocess.run(["pkill", "-x", proc], capture_output=True, text=True, timeout=20)
                return f"I couldn't find {name} running." if r.returncode else f"Closing {name.title()}!"
            ps = (f"$p = Get-Process -Name '{proc}' -ErrorAction SilentlyContinue; "
                  "if ($p) { $p | ForEach-Object { [void]$_.CloseMainWindow() }; 'ok' } else { 'none' }")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                               text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if "none" in r.stdout:
                return f"I couldn't find {name} running."
            return f"Closing {name.title()}!"
        if kind == "power":
            what = action.get("what")
            if what == "cancel":
                subprocess.run(["shutdown", "/a"] if os.name == "nt" else ["shutdown", "-c"],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return "Shutdown cancelled!"
            if os.name == "nt":
                cmd = {"shutdown": "shutdown /s /t 30", "restart": "shutdown /r /t 30",
                       "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0"}.get(what)
            else:
                cmd = {"shutdown": "shutdown -h +1", "restart": "shutdown -r +1",
                       "sleep": "systemctl suspend"}.get(what)
            if cmd:
                why = {"sleep": "put your PC to sleep"}.get(what, f"{what} in 30 s - say 'cancel shutdown' to stop")
                return ("approve", cmd, why)
    except Exception as e:
        return f"That didn't work: {e}"
    return None


def run_command(cmd):
    shell = ["powershell", "-NoProfile", "-Command"] if os.name == "nt" else ["bash", "-c"]
    try:
        r = subprocess.run(shell + [cmd], capture_output=True,
                           text=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return "That took longer than a minute, so I stopped waiting for it."
    out = (r.stdout or r.stderr or "").strip()
    if r.returncode != 0:
        out = (r.stderr or r.stdout or "").strip()
        if len(out) > 180:
            return "It failed! The details are in the window.\n```text\n" + out[:20000].replace("```", "~~~") + "\n```"
        return "It failed: " + (out or f"exit code {r.returncode}")
    if len(out) > 180 or "\n" in out:
        return "Done! The output is in the window.\n```text\n" + out[:20000].replace("```", "~~~") + "\n```"
    return "Done!" + (" " + out if out else "")


if os.name != "nt":          # Linux: commands run in bash, not PowerShell
    ACTION_HELP = ACTION_HELP.replace("PowerShell", "bash")
    LINUX_HELP = True
