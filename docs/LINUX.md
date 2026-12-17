# Linux

Status: `EXPERIMENTAL`. Tested on Ubuntu 24.04 with an X11 desktop (in a virtual desktop and in CI), not yet on many real machines. Reports are welcome as GitHub issues.

## Install (AppImage)

1. Download `ChibiAIDesktopCompanion-<version>-x86_64.AppImage` from Releases.
2. `chmod +x ChibiAIDesktopCompanion-*.AppImage` and run it (or double-click it in your file manager).
3. For the microphone and voice: `sudo apt install libportaudio2` (most desktops already have it; the AppImage uses your system's audio library).
4. If it says FUSE is missing: `sudo apt install libfuse2t64` (Ubuntu 24.04+) or `libfuse2` (older), or run it with `--appimage-extract-and-run`.

Your settings and characters are kept in `~/.local/share/ChibiAIDesktopCompanion/`. Settings → "Start with my computer" adds `~/.config/autostart/ChibiAIDesktopCompanion.desktop`.

The AppImage is built on Ubuntu 24.04, so it needs a 2024-or-newer distribution (glibc 2.39+): Ubuntu 24.04+, Debian 13+, Fedora 40+, current Arch/openSUSE Tumbleweed, Linux Mint 22+.

## X11 and Wayland

| Session | What you get |
|---|---|
| **X11** (Xorg) | Everything below marked *works*: she walks, stands on your windows, finds and moves windows. |
| **Wayland** (GNOME, KDE...) | The app runs through XWayland. She appears, talks, walks along the bottom of the screen and answers questions, but Wayland doesn't let apps see or move other apps' windows, so standing on windows, window control and "what game is open" don't work. Choose an "Xorg"/"X11" session at the login screen for the full version. |

## What works

| Feature | Linux | Notes |
|---|---|---|
| Character, moods, dragging, speech bubble | works | Edges are hard instead of soft (X11 shaped windows) |
| Chat with Claude | works | Install Claude Code: `curl -fsSL https://claude.ai/install.sh \| bash`, then run `claude` once |
| Local AI (Ollama etc.) | works | |
| Wake word, speech recognition | should work | Not yet tested on Linux; needs a microphone that PulseAudio/PipeWire can see |
| Spoken replies | should work | Not yet tested on Linux; needs `ffplay` (ffmpeg), `mpg123` or `mpv` installed |
| Timers, reminders, notes, study, toys, streaks, Telegram | works | |
| Open apps and sites | works | Uses `xdg-open`; add your own apps in Settings |
| Media keys, volume, sound output | works | Uses `playerctl` and `pactl` (PulseAudio or PipeWire) |
| "What's playing" | works | Needs `playerctl` |
| Window control (snap, move, minimize, focus) | X11 only | |
| Find files, PC health, close apps, lock, shutdown | works | Commands she runs use `bash` instead of PowerShell |
| Typing into another app | X11 only | |
| Look at the screen | X11 only | Not yet tested on Linux |
| Steam: what's downloading, install a game you own | works if Steam is installed | Clicking through Steam's install box is untested on Linux |
| Tray icon | depends on the desktop | Needs a system tray (most desktops; GNOME needs the AppIndicator extension) |
| Clipboard history | not yet | |
| Windows installer, Start-menu shortcut | Windows only | The AppImage replaces it |

## Running from source

```bash
sudo apt install python3-venv python3-tk python3-dev build-essential libportaudio2 playerctl pulseaudio-utils ffmpeg
cd app
python3 -m venv .venv
.venv/bin/pip install -r packaging/linux/requirements-linux.txt
.venv/bin/python nova.py
```

## How the port works

The app talks to Windows through `ctypes` (`user32`, `kernel32`, ...). On Linux, `linuxport.install()` runs first and puts stand-ins in place: the same function names, answered with X11 (python-xlib), `/proc`, `pactl`, `playerctl`, `loginctl` and `xdg-open`. Steam's registry values come from `~/.steam/registry.vdf`. The see-through character window becomes an X11 shaped window. Windows never loads any of this, so the Windows app is unchanged. Code: `app/linuxport/`.

## Building the AppImage

GitHub Actions builds it on every push (`.github/workflows/linux-appimage.yml`); tags like `v1.0.0` attach it to the release. Locally on Linux:

```bash
cd app
.venv/bin/pip install pyinstaller
.venv/bin/python packaging/linux/build_appimage.py ../dist
```

`packaging/linux/Dockerfile.test` and `test_in_docker.sh` run the app on a virtual X11 desktop for testing from Windows or macOS with Docker.
