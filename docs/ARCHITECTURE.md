
# Architecture Notes

## Core separation

Keep these domains separate:

- `app-core`: lifecycle, settings, window/overlay, event loop.
- `character-runtime`: animation state, expression state, positioning, interaction.
- `pack-manager`: import, validation, versioning, enable/disable, removal.
- `ai-adapters`: optional local/cloud model integrations behind a common interface.
- `automation`: separate opt-in subsystem with explicit permissions and confirmations.
- `telemetry`: disabled by default; preferably no analytics at all.

## Character pack contract

A pack should contain:
- `manifest.json`
- `README.md`
- `NOTICE.md` or `ATTRIBUTION.md`
- asset files (images/animation frames/audio only where rights permit)
- optional personality/configuration data
- optional compatibility declaration

Do not allow a pack to execute arbitrary code. Prefer declarative JSON plus a limited, documented animation/state schema. If executable extensions are ever considered, treat them as untrusted code and design a permission/sandbox model first.

## Example manifest

See `templates/character-pack/manifest.example.json`.

## Pack validation

Validate:
- schema version;
- unique pack ID;
- semantic version;
- supported app version range;
- file paths stay inside pack directory (no path traversal);
- asset file size/dimensions and allowed formats;
- declared licences and attribution;
- no undeclared executable content;
- no duplicate IDs that silently overwrite another pack.

## Updates

- App updates and character-pack updates must be independent.
- Never silently replace user-created packs.
- Show changelog and pack source.
- Preserve user settings during updates.
- Provide rollback or restore from backup where practical.

## Failure behaviour

A broken or missing pack must not crash the app. Fall back to a bundled original placeholder/default character and show a useful error.

## Current implementation map

| Domain | Files (in `app/`) |
|---|---|
| app-core | `nova.py` (main loop, window, menu), `settings.py`, `firstrun.py`, `storage.py`, `branding.py`, `i18n.py` |
| character-runtime | `nova.py` (states, physics), `draw.py` (built-in drawn character), `layered.py`, `mood.py`, `toys.py` |
| pack-manager | `character.py` (load, list, import/export), `charmaker.py` (create-a-character) |
| ai-adapters | `brain.py` (Claude Code CLI + routing), `llm.py` (OpenAI-compatible local servers), `websearch.py`, `usage.py`, `modelpicker.py`, `watcher.py` |
| automation | `actions.py` (action parsing, approval gates), `pc.py`, `volume.py`, `music.py`, `coder.py` |
| other | `voice.py`/`speech.py` (hearing and voice), `companion.py`, `study.py`, `phone.py`, `history.py`, `memory.py`, `reminders.py`, `watchlist.py` |
| telemetry | none |
