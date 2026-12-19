
# Privacy and AI Design Requirements

## Default stance

- No account required for basic app functionality.
- No telemetry or analytics by default.
- No collection of desktop contents, keystrokes, screenshots, microphone, or files unless a feature explicitly needs it and the user enables it.
- Explain what data leaves the device before enabling a cloud AI provider.
- Never send character pack contents, personal files, prompts, or desktop context to a provider without clear user action and disclosure.
- Store API keys in the operating system's credential store where available; never in plaintext config files or logs.
- Redact secrets from logs and crash reports.
- Provide a way to delete local conversation/context data.
- Local AI and cloud AI must be separate provider options.

## PC automation

Automation must be disabled by default. Use allowlisted actions and narrow scopes. Require user confirmation before consequential actions (sending messages, deleting files, purchases, account changes, or submitting forms). Provide a visible stop/pause control and an activity history. Do not implement stealth, persistence against user wishes, credential harvesting, or hidden monitoring.

## Transparency

Settings should clearly distinguish:
- local processing;
- cloud processing;
- optional integrations;
- permissions granted;
- data retained and how to clear it.

## What the app does today

| Feature | Default | What leaves the PC | Where to |
|---|---|---|---|
| Asking questions (Claude mode) | on if Claude Code is installed | The question, a short description of the active window, remembered facts | Anthropic, via the user's Claude Code |
| Local AI mode | off | Nothing (the model runs on the PC) | — |
| Web search in local mode | on in local mode | The search words only | DuckDuckGo, wttr.in |
| Wake word and speech recognition | on (choice at first run) | Nothing (processed on the PC) | — |
| Spoken replies | off | The text she says | Microsoft Edge voice service |
| Look at the screen | only when asked | One screenshot (deleted after use) | Claude, or the local model |
| Watch while playing | off | A screenshot now and then (deleted after use; private apps skipped) | Claude, or the local model |
| Phone link | off | Messages with the user's own bot | Telegram |
| Phone page (phone link) | off (`phone_link`) | Chat between your phone and your PC over your own network or Tailscale; nothing goes to third parties beyond what the answer itself needs (Claude, YouTube search) | Your phone |
| Smart comments | on | A one-line description of what's on screen (app/game/song name) | Claude, or the local model |
| YouTube search | when asked | The search words only | YouTube |
| Update check | on (`check_updates`) | A plain request for the latest release, once a day (no data about the user) | GitHub API |
| Daily diary | on (`diary`) | One day's chat history, once a day, to write a few diary lines (stored in `diary.json` on the PC) | Claude in Claude/hybrid mode, else the local model |
| Night routine | on (`night_routine`) | Nothing: when you're at the PC (5-minute steps between noon and noon) is kept in `night.json` to learn your usual bedtime | — |
| Problem report | only when asked | Nothing: the report is a local text file (secrets, location and Telegram settings hidden); the user decides whether to share it | — |

Stored on the PC only: settings, chat history, memory, notes, reminders, usage, day log, streak, flashcards. Clipboard history is kept in memory only and never saved.

Gaps against this document are tracked in [RELEASE_READINESS.md](RELEASE_READINESS.md) (P1–P3).
