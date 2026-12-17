# Threat Model

## Assets
The user's files, accounts and messages; their screen contents; their Claude subscription; their PC's stability.

## Entry points and how they are handled

| Entry point | Risk | Current protection | Gaps |
|---|---|---|---|
| Imported character pack (.zip) | Malicious files, path traversal, code execution | Only `.png`/`.json` extracted, paths kept inside the pack, `idle.png` required, no code ever loaded from packs | No size/dimension limits yet |
| AI replies (`ACTION:` lines) | Prompt injection from web pages or screenshots makes her act | System prompt says to act only on the user's request; consequential actions (`run` commands, close apps, power, project run) need an Allow click; phone requests use a strict allowlist (no run/power/typing/close) | Safe actions run without asking (see RELEASE_READINESS P2) |
| Web pages read by Claude / search results | Injection | Treated as content; same action gates as above | |
| Screen watching | Leaking private info | Off by default; skips password managers, chats, email, banking/incognito windows; screenshot deleted after use; never saved in history | Relies on window titles/process names |
| Typing into other apps | Sending text to the wrong window | Only into a named app or the previous window; never into terminals; Enter only when the user said "send"; never from the phone | |
| Telegram link | Strangers controlling the PC | Pairing needs a one-time `/start <code>`; only the paired chat is answered; phone allowlist | Token stored in plain text (P1) |
| Coding mode | Claude Code editing files | Restricted to one chosen folder (`--restricted`), file tools only, no shell | |
| Local model server | Untrusted server answers | Only localhost addresses are suggested; replies go through the same action gates | |

## Emergency controls
Esc / "Stop thinking" cancels the current request; Game mode and Quiet stop listening and chatting; Quit from the tray or menu ends everything.
