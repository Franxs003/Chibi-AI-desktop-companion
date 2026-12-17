# Character Packs

## Format (as implemented)

A pack is one folder of data only; nothing in it is ever executed.

```text
<pack-id>/
  character.json     name, personality, wake words, sound-alikes, lines
  idle.png           required; every other pose falls back to it
  walk_1.png ...     numbered files are animation frames
  talking.png, thinking.png, happy.png, sit.png, sleep.png, ...
  README.md, NOTICE.md, RIGHTS_CLEARANCE.md   (for packs that are shared)
```

Poses: idle, walk, talking, listening, thinking, happy, sit, sleep, dragged, wave, snack, dance, music, gaming, cheer, angry, blink_1, blink_2, jump_crouch, jump_air.

`character.json` keys: `name`, `personality`, `wake_words`, `sounds_like` (English sound-alikes so the wake-word model can hear non-English names), `lines` (`greeting`, `idle`, `pat`, `poke`, `annoyed`, `sulk`, `welcome_back`).

The handoff's richer manifest ([templates/character-pack/manifest.example.json](../templates/character-pack/manifest.example.json): version, compatibility, rights block) is `PLANNED`; see the release-readiness list.

## Where packs live

| Location | What |
|---|---|
| `character-packs/` (repository) / `app/characters/` (installed) | default packs that ship with the app |
| `%LOCALAPPDATA%\ChibiAIDesktopCompanion\characters\` | packs the user made or imported; never touched by updates |

User packs win over default packs with the same id. A missing or broken pack falls back to the built-in drawn character.

## Import safety

`.zip` import accepts only `.png` and `.json` files, requires `idle.png`, keeps paths inside the pack folder and never overwrites an existing pack (it adds `_2`).

## Default packs

| Pack ID | Character | Status | Notes |
|---|---|---|---|
| `fubuki` | Shirakami Fubuki (fan pack) | `IMPLEMENTED`, distribution review open | default character |
| `suisei` | Hoshimachi Suisei (fan pack) | `IMPLEMENTED`, distribution review open | |
| `korone` | Inugami Korone (fan pack) | `PLANNED` | art not added yet |

These are unofficial fan works of COVER Corporation characters. Each pack carries its own `NOTICE.md` and `RIGHTS_CLEARANCE.md`. The open questions are listed in [RELEASE_READINESS.md](RELEASE_READINESS.md).

## Making a pack

Settings → Look → **Create a character...**: add a folder of pictures named after the poses, the wizard removes plain/green backgrounds, matches sizes, warns about cut-off pictures, and saves the pack. **Share this character (.zip)** exports it.
