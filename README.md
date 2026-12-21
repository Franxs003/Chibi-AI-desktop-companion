# Chibi AI Desktop Companion

**chibi-ai-desktop-companion** · A chibi character that lives on your Windows or Linux desktop: chats with Claude or a local AI, helps around your PC, and lets you make your own characters.

A free desktop companion for Windows and Linux: a little animated character that lives on your desktop, walks along the taskbar, reacts to what you do, and helps you around your PC. You can talk to her by typing, by a hotkey or by voice. She answers with Claude (through your own Claude subscription) or with a local AI model that runs on your PC.

**Source-available, non-commercial.** This project is free and has no ads, donations, subscriptions or paid features. The licence is not chosen yet; see [LICENSE-DECISION.md](LICENSE-DECISION.md). Until a licence is adopted, no rights to the code are granted beyond viewing it on GitHub.

**Not affiliated with COVER Corporation or hololive production.** See [NOTICE.md](NOTICE.md).

## What she can do

| Area | Features | Status |
|---|---|---|
| Desktop character | Walks, sits, sleeps, can be dragged, patted and poked, has moods, roams across monitors, blinks | `IMPLEMENTED` |
| Character packs | Modular packs (pictures + `character.json`), import/export as .zip, create-a-character wizard with automatic background removal | `IMPLEMENTED` |
| Talking | Typed questions, hotkey, wake word (Vosk) + speech recognition (Whisper), optional voice (Microsoft neural voices) | `IMPLEMENTED` |
| AI | Claude via Claude Code CLI (your subscription), local models (Ollama, LM Studio, llama.cpp, anything OpenAI-compatible), hybrid mode, free web search for local mode, usage meter with a daily limit | `IMPLEMENTED` |
| PC help | Open apps and sites, timers, reminders, notes, media and volume keys, window control, find files, PC health, clipboard history, sound output switching, type into another app | `IMPLEMENTED` |
| Screen | Look at the screen when asked; optional "watch while I play" reactions (off by default) | `IMPLEMENTED` |
| Coding | Writes and changes code in one chosen folder; builds and runs projects (asks first) | `IMPLEMENTED` |
| Study | Quizzes, flashcards with spaced repetition | `IMPLEMENTED` |
| Extras | Daily streak and stickers, evening summary, sticky notes, paper plane, Steam awareness, Telegram phone link | `IMPLEMENTED` |
| Languages | Interface in English, Spanish, French, German, Italian, Portuguese, Russian, Japanese, Korean, Chinese | `IMPLEMENTED` |
| Installer | Windows installer (no Python needed), first-run setup | `IMPLEMENTED` |
| Linux | Same app on X11 desktops (and XWayland), packaged as an AppImage; a few Windows-only features are off — see [docs/LINUX.md](docs/LINUX.md) | `EXPERIMENTAL` |

Default character packs: **Fubuki** and **Suisei** (fan packs, see [character-packs/](character-packs/README.md)). **Korone** is `PLANNED`. If no pack is installed, the app draws its own simple original character, so it always works.

## Linux

Download the `.AppImage` from the [Releases](../../releases) page (or the latest build under *Actions*), then:

```bash
chmod +x ChibiAIDesktopCompanion-*-x86_64.AppImage
./ChibiAIDesktopCompanion-*-x86_64.AppImage
```

Works best on an X11 session. What works, what doesn't, and running from source: [docs/LINUX.md](docs/LINUX.md).

## Running from source (Windows)

Requirements: Windows 10/11, Python 3.12+.

```powershell
cd app
python -m pip install pillow numpy pynput pystray sounddevice vosk faster-whisper edge-tts
python nova.py
```

- **Her offline brain (free, optional):** right-click her > Settings > *Set up her offline brain*. It checks your PC, then downloads one model (about 3 GB, through [Ollama](https://ollama.com/download)) that answers questions and can look at your screen. While you play it runs on the processor only, so your game keeps the graphics card. The same window finds wikis for your Steam games, which she reads offline. Needs about 12 GB of RAM; smaller PCs get a smaller model without eyes.
- **A bigger brain when you're not gaming (optional):** install [Magnitude](https://github.com/magnitudedev/magnitude), load a model there, and paste its id (from `magnitude models list`) in Settings > AI. She uses it for questions and chat, stops it when a game starts, and brings it back afterwards.
- **Wrong answers:** say "that's wrong" (or "that's wrong, it's ...") and she writes it down on your PC and uses your correction next time.
- **Claude (optional):** install Claude Code (`irm https://claude.ai/install.ps1 | iex`), then run `claude` once to sign in. The app uses your own subscription; there is no API key and no server of ours.
- **Local AI (optional):** install [Ollama](https://ollama.com), then pick or download a model in Settings → AI.
- **Offline library (optional):** `python -m pip install libzim` (GPL-3.0), then put Kiwix `.zim` files (from [library.kiwix.org](https://library.kiwix.org), e.g. English Wikipedia) in the `library` folder next to her settings. Her local model then answers fact questions from them, offline.
- **Wake word (optional):** download `vosk-model-small-en-us-0.15` from https://alphacephei.com/vosk/models and unzip it into `app/models/`.

Build the installer (needs [Inno Setup](https://jrsoftware.org/isinfo.php)):

```powershell
cd app
python packaging\build.py
```

## Repository layout

```text
app/                 the application (Python + tkinter)
  lang/              interface translations
  linuxport/         Linux support (answers the app's Windows calls with X11 / Linux tools)
  packaging/         installer build and translation tools; packaging/linux/ builds the AppImage
character-packs/     default character packs (data only: PNG + JSON)
docs/                architecture, privacy, technical decisions, release readiness
legal/               licence/rights review notes and registers
templates/           character pack templates
```

## Privacy in short

Everything is stored locally. No telemetry, no analytics, no account with us. What leaves your PC is only what you use: questions to Claude (Anthropic), web searches in local mode (DuckDuckGo, wttr.in), voice output (Microsoft), and Telegram if you link your phone. Details: [docs/PRIVACY_AND_AI.md](docs/PRIVACY_AND_AI.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Character packs need a filled-in rights record ([template](legal/RIGHTS_CLEARANCE_TEMPLATE.md)).

## Release status

Open items before a public release are tracked in [docs/RELEASE_READINESS.md](docs/RELEASE_READINESS.md).
