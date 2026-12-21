# Changelog

## 1.2.0

- **Her own offline brain, set up for you:** right-click her > Settings > *Set up her offline brain…* checks your PC, downloads a free model (about 3 GB, through Ollama) and switches her to it. No Claude needed; you can still add it later. New users are offered this on first start.
- **Game wikis on your PC:** she downloads the wiki of your Steam games (Warframe, Path of Exile, and many fandom / wiki.gg wikis) and answers game questions from it offline. After you close a game she has no wiki for, she offers to get one. Say "get the wiki for …" for any other game.
- **"That's wrong":** say it after an answer (or "that's wrong, it's …") and she writes it down on your PC. Next time you ask nearly the same thing she uses the right answer. *Answers she got wrong…* in Settings lets you see, fix or delete them.
- **Reading your screen without Claude:** with a small picture model on your PC (Settings > AI), she reads stats exactly (Windows' own text reading), compares two items (Rivens, gear) side by side, and says when the choices on the screen have no names instead of guessing. New mode *Hybrid: Claude only for pictures*.
- She vibes and dances along while music plays.
- Questions in English get answers in English, even next to a video title in another language.
- Fix: a comment during a game could leave her stuck on the small game model.
- Fix: if her settings file couldn't be saved, a finished wiki could download again and again.
- The interface is translated into all 10 languages again, including the new windows.
- No more FPS dip when alt-tabbing out of a game: her unprompted AI comments now wait until the game is closed (they used to load a model onto the graphics card as soon as the game left the front).
- Offline library: put Kiwix `.zim` files (e.g. English Wikipedia, Stack Exchange sites, game wikis) in the `library` folder and her local model answers fact questions from them, offline. Kiwix files need the optional `libzim` package (GPL-3.0), which is not in the installer: it works when running from source with `pip install libzim`. The downloaded game wikis above don't need it. The answer tag shows "📚 library".
- Local answers no longer show made-up "SOURCE:" links.

- If the local model says it did something ("Turning the volume up!") without actually doing it, hybrid mode now asks Claude instead.
- A small tag under her answers shows which brain replied (🖥️ local model or ☁️ Claude). Setting: `show_brain`.
- Choose her brain by voice: "use Claude", "use the gaming model", "use your normal model" (even in games), "go back to automatic".
- Instant weather without the AI: "what's the weather", "…tomorrow", "…in Madrid", "is it going to rain", "qué tiempo hace", "va a llover mañana".
- "Come here" / "ven aquí": she walks to your mouse (or pops over to the monitor it's on).
- The tray icon's menu is grouped too: Chat, Modes (game mode, night mode) and Settings.

- Fixes from real use: "activate / turn on / disable game mode", "put the volume at 100%, please", "set video volume at 30%", "stop the music / video", "type on Discord" and "can you send a Discord message?" now work instantly instead of the AI claiming it did them. Farming questions ("best way to get…", "how do I farm…", "where can I get…") go to the AI that can search the web. The click-through on/off lines no longer fill the log.

- Talk-through messages: say "type a message on Discord" (or WhatsApp, Telegram…, also "escribe un mensaje en Discord"). She asks what to write and listens without the wake word, reads it back, and only sends it when you say "yes" ("no" cancels, "change it" lets you say it again). Works while you play: she types in Discord and puts you back in your game.

- Night mode now only switches on and off when you tell her ("good night" / "good morning", "night mode off", or the Modes menu). It no longer switches itself off when you use the PC or play in the daytime, and at bedtime she only suggests it. The old automatic behaviour is still there with `night_auto` / `night_auto_off` in her settings file.

- Her right-click menu is now short and grouped XP-style: Chat, Fun, Productivity, PC, Modes and Settings open sub-menus; Ask, Stop thinking, Hide, Restart and Quit stay on top.

- Move her by voice (handy in games, where she's click-through): "move a bit to the right", "go left", "move all the way to the left", "go to the middle", "go up" (jumps onto the nearest window above), "get down", "stay there", "you can move again"; Spanish too ("muévete un poco a la izquierda", "sube", "bájate", "quédate ahí"). On a window she walks along it. After a move she stays put for 5 minutes (`move_stay_seconds`).

- While a game is in front she's click-through: clicks that land on her go to the game (no accidental pokes, drags or pats, and the game keeps focus). Alt-tab out and she's clickable again. Setting: `click_through_in_games`.

## 1.1.0

- "Play some videos of X" / "pon unos vídeos de X" (PC and phone) shows the numbered list instead of playing one video.
- Misheard channel names are matched to channels she has played before ("will heater" → WildHater, "Megaglowem" → MegaGlowen), on the PC and the phone.

- Night mode now ends by itself whenever you use the PC between 6:00 and 20:00 (it only did until noon, so it could stay on all day), and there's a "Night mode on / off" menu item. More ways to end it: "wake up", "good afternoon", "turn off night mode", "quita el modo noche"…
- Leaving full screen works: "exit / quit / remove full screen", "quita la pantalla completa" press Esc. Full screen is now detected by the window losing its resizable frame, so a browser that went full screen from maximised is recognised.

- Picking from a video list also understands "select four", "choose number 2", "I want the third one", "elige el dos".
- Repeated voice phrases ("Good night. Good night.") and "good night <name>" start the night routine instead of going to the AI.
- Speech recognition is primed with the YouTube channels she has played, so "WildHater" isn't heard as "will heater".

- "Put the video on full screen" / "pon el vídeo en pantalla completa" (and "exit full screen") works on whichever monitor the video is on: YouTube uses its own full-screen key, other pages F11. Before, she searched YouTube for "on full screen".

- After showing a numbered video list she listens for 35 seconds without the wake word, so you can just say "number two".

- Numbered video lists: "look for videos of WildHater" / "busca vídeos de…" shows 5 YouTube videos with title, channel and length; say "2", "number 3", "el segundo"… within 15 minutes to play one (on the phone page you get a Watch button).

- YouTube: "a different one", "another one" or "otro vídeo de…" now skips videos she already played and reuses your last search instead of searching for the whole sentence.
- Phone page: she never sends an empty reply; dropped phone connections no longer fill the log with errors.
- While gaming she gives up on a stuck local model after 15 seconds instead of 30, so Claude or the small model answers sooner.

- She no longer drops your town into every reply: your location is only used for weather, local places and "near me" questions.
- Phone page: a language button next to the 🎤 (Auto / EN / ES) so the phone's speech recognition listens for the language you're actually speaking.

- Night mode keeps her in her sleep pose (she wakes briefly when poked or spoken to, then dozes off again) instead of sitting with a "z".
- Phone link from anywhere: the Connect window shows the PC's Tailscale address (works over mobile data or any Wi-Fi) and can set up Tailscale's private HTTPS link with one click, which also makes the phone's 🎤 work.

- Phone link (step 1): a small private web page your Android phone opens over home Wi-Fi or Tailscale, paired once with a 6-digit code. Chat with her (her picture follows what she's doing), spoken replies, PC requests ("open Steam on my PC"), and phone actions as tap-to-open buttons: WhatsApp with your message written, YouTube, Maps directions, calls, apps. Off until "Connect your phone...". See docs/PHONE.md.

- Night routine: she learns when you usually go to bed from when you're actually at the PC (split habits like 22:00 on some nights and 02:00 on others are handled with an early and a late time). Around your early time she switches on night mode (Windows Night light, volume down to 30%, no chatter or screen comments) and nudges once; on late nights she nudges once more. Never during games unless `night_in_games` is on. "Good night" / "buenas noches" starts it yourself; it turns off by itself in the morning or with "good morning". Night light has no official switch, so she learns it the first time you flip it yourself. Settings: `night_routine`, `night_auto`, `night_light`, `night_volume`, `night_earliest`, `night_latest`.

- Local models can no longer slip in actions nobody asked for: no YouTube for trivia questions, no timer for "how many hours is 300 minutes?", no pausing music, typing or opening apps unless asked; "how's my computer?" checks the PC instead of the screen. qwen3:8b and qwen3:1.7b pass all 78 command checks together with the instant matcher.

- Alt-tabbing out of a game no longer brings the heavy local model back: gaming mode for the AI lasts while the game's window is still fullscreen or minimized (fullscreen videos in a browser don't count), and ends when the game closes.

- She never shows a raw `ACTION:` line: a reply that is only an action she can't do (e.g. an invented "file_explorer") goes to Claude in hybrid mode, or she says she's not sure how to do that. "Get me a bill for…" (a misheard "build") counts as a web question, and speech recognition is primed with "build" and "loadout".

- Hybrid mode sends game builds, guides, tier lists, wikis and questions naming a website (e.g. overframe.gg) to Claude, which can search the web. If the local model answers with made-up code nobody asked for, Claude answers instead.

- Screenshots go straight to Claude when the local model can't see pictures (checked with Ollama), instead of failing first. In local-only mode she says the model can't see and suggests one that can.
- "Freed the graphics card" only happens (and is logged) when a model is actually loaded; alt-tabbing in and out of a game no longer repeats her "while you play" note.

- "Something went wrong? Save a report" (menu, tray, or say "something went wrong"): writes one local text file with her last answers, settings (secrets hidden) and log lines.
- Daily diary: once a day she writes a few lines about yesterday's chats (Claude in hybrid mode; lines not backed by the real chats are dropped) and can ask how things went. `diary: false` turns it off.
- Update checker: once a day she checks GitHub for a newer release and says so once; "Check for updates" in the menu. Never downloads anything. `check_updates: false` turns it off.
- Spanish commands like "abre steam", "cierra spotify", "pon un temporizador de 10 minutos", "recuérdame en 15 minutos…" and "sube el volumen a 50" now run instantly without the AI.

- YouTube shows creators' own titles instead of YouTube's machine translations (e.g. Spanish channels for English users). Dates and ranking still come from the English page so "latest"/"first" keep working. Optional `youtube_language` setting.
- Messages she pastes for you (e.g. typing on Discord) no longer land in her clipboard history.
- No more silent hangs: if the local model is slow she says so after 12 s (`slow_note_after`); after 30 s (`local_timeout`) hybrid mode hands the question to Claude, and local mode retries once with a small model.

- Less FPS cost in games: while a fullscreen game is in front the character redraws at about 12 fps instead of 30, skips redraws when nothing changed, and only moves back on top when the game has actually covered her.
- "Restart" in her right-click menu and the tray icon: she closes and comes back by herself (e.g. after changing settings).
- qwen3:1.7b is the first choice for the gaming brain: 34/34 on the command test, 1.6 GB of video memory, ~1.7 s from a cold start and ~0.2 s per reply. Listed in the model picker as "Tiny and quick".
- Timers and reminders are only set when you mention a time ("what is 25 times 4" is no longer a 100-second timer).
- Gaming brain: while a fullscreen game runs she checks how much video memory it leaves free before each answer, and uses your usual local model if it fits, a small one (qwen3:4b, qwen3.5:4b, ...) if not, or Claude when even that would hurt the game. Settings -> AI: "While a game runs, answer with" (Automatic / Small model / Claude / Same model) and an optional small model. She says once per game which one she's using.
- Typing into Discord (or any app) pastes the whole message at once, so a game taking the focus back can't split it or get half of it; if the game wins, nothing is typed and she says so. Your clipboard is put back afterwards.
- "type on Discord, <message>", "send on Discord: <message>", "escribe en Discord ..." work instantly, keep your capitals and punctuation, and understand common mishearings ("this cord" -> Discord).
- Less FPS loss while gaming with a local model: the model leaves the graphics card right after each answer while a fullscreen game runs (setting `free_gpu_in_games`), and screenshot reactions are skipped in games on the local model (hybrid uses Claude for them). Speech recognition uses at most 4 CPU threads (`whisper_threads`).
- After picking a YouTube video, her bubble (or your phone) shows its real title and channel: "Now playing: … — WildHater 📺".
- YouTube knows a song from a video: "play the song X" / "listen to X" picks the official track, "play a X video" / "watch X" skips songs and Shorts and prefers real videos. When you don't say, channels you've watched before (kept only on your PC, in youtube_channels.json) decide.
- No more terminal windows flashing when a local model wakes up: Ollama is started with a hidden console, and an Ollama left running the old way is restarted quietly while idle.
- Saying her name no longer pulls your game out of focus: the listening box appears without taking the keyboard (click it to type). The chat window doesn't grab focus over a fullscreen game either.
- YouTube picks the video you mean: matches the channel you name (even misheard, like "with hater" -> WildHater), skips live streams and hour-old uploads, prefers well-watched matches, and understands "latest", "first" and "most popular".
- "play <something>" goes to YouTube instead of opening Steam; a Steam install only happens when you say install or download.
- "my name is ..." / "call me ..." is remembered instantly.
- qwen3:8b passes the command test (34/34) and is marked in the model picker.

## 1.0.1
- Sticky notes can be dragged from anywhere on the note, and remember where you leave them.
- YouTube: "play <song> on YouTube", "put on some lofi music", "search cat videos on YouTube" (also in Spanish) play the best match or show results, without needing the AI.
- Local AI: clearer rules and examples, tolerant reading of the model's actions, invented actions ignored, no unasked notes. Command test: 34/34 on qwen3.5:4b and qwen2.5-coder:14b.
- Model picker scans your processor, memory and graphics card and recommends models that suit your PC.

## 1.0.0
- Desktop character with animations, moods, dragging, pats, multi-monitor roaming.
- Modular character packs, create-a-character wizard, .zip import/export.
- Default fan packs: Fubuki, Suisei.
- Claude (your subscription, lean prompts) and local AI models (Ollama/LM Studio/OpenAI-compatible), hybrid mode, free web search for local mode, usage meter and daily limit.
- Voice: wake word, speech recognition, optional spoken replies.
- PC help: apps, timers, reminders, notes, media, windows, files, PC health, clipboard history, sound output, typing into apps.
- Screen look and optional game-watching reactions; coding mode; study quizzes and flashcards; streaks, stickers, sticky notes, toys; Steam awareness; Telegram phone link.
- Interface in 10 languages; Windows installer with first-run setup.
- Linux (experimental): runs on X11 desktops and XWayland, AppImage built by GitHub Actions.
- Steam: "install <game> on Steam" installs a game you own and accepts Steam's install prompts.
