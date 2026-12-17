# Release Readiness

Open items before a public release. None of these blocks development or removes features; they are decisions and checks to finish before publishing. Status: `OPEN`, `IN PROGRESS`, `DONE`.

## Licensing and rights

| # | Item | Status | Notes |
|---|---|---|---|
| L1 | Choose the application licence | `OPEN` | Candidate: PolyForm Noncommercial 1.0.0. No `LICENSE` file until the owner adopts one after review. See [LICENSE-DECISION.md](../LICENSE-DECISION.md). |
| L2 | Distribution of the Fubuki / Suisei / Korone fan packs | `OPEN` | They ship as default packs by the owner's decision. Still to confirm: how COVER's Derivative Works Guidelines apply to a free interactive desktop app (the "Digital Game" definition), and record the result in each pack's `RIGHTS_CLEARANCE.md`. Takedown route is in NOTICE.md. |
| L3 | Rights in AI-generated pack art | `OPEN` | Record the tool and prompts used for each pack and check that tool's terms on redistribution. Being AI-generated is not itself a permission for a recognisable character. |
| L4 | Contribution terms | `OPEN` | CONTRIBUTING.md wording is provisional until L1 is decided. |
| L5 | Claude Code usage terms | `OPEN` | Confirm Anthropic's terms allow an app that drives each user's own Claude Code CLI with their own subscription. |
| L6 | Third-party library licences | `IN PROGRESS` | Inventory in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). The installer bundles LGPL-3.0 libraries (pynput, pystray, edge-tts): ship their licence texts and keep them replaceable (they are separate files inside the install folder). |
| L7 | Final app name | `DONE` | Repository `chibi-ai-desktop-companion`, app name "Chibi AI Desktop Companion" (set in `app/branding.py`). |

## Linux

| # | Item | Status | Notes |
|---|---|---|---|
| X1 | Test the AppImage on real desktops | `OPEN` | Tested only on a virtual X11 desktop (Ubuntu 24.04 + Openbox) and in CI. Try Ubuntu GNOME (X11 and Wayland), KDE, Mint. |
| X2 | Soft edges on Linux | `OPEN` | Shaped windows give hard edges; a compositor-based (ARGB) window would look like Windows. |
| X3 | Clipboard history on Linux | `OPEN` | Not implemented yet. |
| X4 | Wayland-native mode | `OPEN` | Under Wayland, window features need XWayland and still can't see other windows. |

## Privacy and security

| # | Item | Status | Notes |
|---|---|---|---|
| P1 | Secrets stored in plain text | `OPEN` | The Telegram bot token and the optional local-model API key are saved in `config.json`. Move them to Windows Credential Manager. |
| P2 | PC actions on by default | `OPEN` | Safe actions (open apps, timers, volume…) run directly; commands, closing apps and power actions ask first. The handoff asks for automation to be opt-in: add a first-run switch "Let her control my PC" (default off) that gates all actions. |
| P3 | Delete local data | `OPEN` | Add one button that clears history, memory, notes, usage and day log. |
| P4 | Security contact | `OPEN` | Add a private reporting address to SECURITY.md. |
| P5 | Installer signing | `OPEN` | Unsigned installers trigger SmartScreen warnings. Publish SHA-256 checksums at minimum. |

## Product

| # | Item | Status | Notes |
|---|---|---|---|
| R1 | Pack manifest v1 (version, app compatibility, rights block) | `OPEN` | Current packs use `character.json`; add the fields from the template without breaking old packs. |
| R2 | Pack manager: enable/disable, update, remove | `OPEN` | Import/export and selection exist; removal is by deleting the folder. |
| R3 | Reduced-motion option | `OPEN` | Stop roaming/jumping/toys with one setting. |
| R4 | Korone pack | `OPEN` | Art not added yet. |
| R5 | Wake word in other languages | `OPEN` | The bundled Vosk model is English only; names from other languages need English sound-alikes. |
| R6 | Automated tests in the repository | `OPEN` | Tests exist in the development environment; move them into `tests/` with CI. |
