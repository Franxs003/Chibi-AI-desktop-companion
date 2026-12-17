# Technical Decisions

Decisions already made in the working application, with the reasons.

| Area | Decision | Why | Trade-offs |
|---|---|---|---|
| Platform | Windows 10/11 only | The companion relies on Win32: layered transparent windows, taskbar/work-area, SendInput typing, window control, audio devices (COM), Steam registry. | No macOS/Linux without rewriting the platform layer. |
| Language / UI | Python 3 + tkinter, Pillow for rendering, Win32 via ctypes | Fast iteration, no heavy UI framework, easy for contributors to read. | tkinter widgets look plain; performance is fine for one character. |
| Character window | UpdateLayeredWindow with per-pixel alpha | Smooth edges and true transparency over any wallpaper. | Win32-specific. |
| Character packs | Data-only folders: PNG poses + `character.json` | No code execution from packs; anyone can make one from pictures. | Animation is frame-based, not skeletal. |
| Cloud AI | Claude through the Claude Code CLI (`claude -p`) | Uses the user's own Claude subscription; no API keys, no server of ours. Own short system prompt replaces the CLI's default to cut tokens ~60%. | Depends on Claude Code being installed and its CLI flags. |
| Local AI | Any OpenAI-compatible server (Ollama, LM Studio, llama.cpp, Jan, vLLM) via the standard library | Free, private, works offline; no extra dependencies. | Small models give weaker answers. |
| Web search (local mode) | DuckDuckGo lite page + wttr.in for weather | No account or key. | HTML scraping may break if the page changes. |
| Speech | Vosk (wake word, offline) + faster-whisper (transcription, offline) | Private and light on CPU. | Vosk model is English-only. |
| Voice output | edge-tts (Microsoft neural voices) | High quality, many languages. | Online service; off by default. |
| Translations | English source strings, `lang/<code>.json`, applied automatically to all Tk widgets | One dictionary per language; code stays readable. | Text built at runtime (with names) stays English. |
| Packaging | PyInstaller (one folder) + Inno Setup | No Python needed by users; per-user install without admin rights. | ~300 MB installed. |
| Linux | A compatibility layer (`linuxport/`) answers the app's Windows calls with X11 / Linux tools; AppImage packaging | One code base, Windows behaviour untouched, fast to port. | Windows-shaped internals; Wayland limits window features. |
| User data | `%LOCALAPPDATA%\ChibiAIDesktopCompanion` when installed; next to the code when run from source | Updates never touch user data. | |
