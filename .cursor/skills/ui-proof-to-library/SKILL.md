---
name: ui-proof-to-library
description: >-
  Capture a SoundDeck UI screenshot (or short screen recording) as proof and
  save it under the Project Library media/ folder. Use when the user says
  «сделай скрин», «сделай screenshot», «скрин UI», «UI proof», or asks for a
  visual proof of the running app.
---

# UI proof to Library

## Trigger

**«сделай скрин»**, «сделай screenshot», «скрин UI», «UI proof», «покажи как выглядит».

## Goal

Produce a **verified** image (or video) of the live SoundDeck UI and store it in Project Library `media/`, then link/embed it for the user.

## Paths

| Role | Path |
| --- | --- |
| Library media root | `/cursor/stores/bc-627e6392-6a53-4670-94ea-6976341b5de2/media/` |
| Filename | `sou-<task-or-topic>-<short-slug>.png` (or `.mp4` for video) |
| Example | `media/sou-68-build-version-ui.png` |

Prefer the **local Windows worker** (`C:\Projects\SoundDeck-1`) when the app runs there. Cloud VM only if SoundDeck is running on that machine.

## Steps

1. **Confirm target** — which panel/state (library, Discord settings, queue, build version footer, etc.). If unclear and more than one reasonable target, ask once; else default to the feature just shipped.
2. **Ensure app is up** — `http://127.0.0.1:5000` (or the URL in use). Start/restart via watchdog if needed. On Windows agent shells, prepend WinGet FFmpeg `bin` to `PATH` before start (prefs).
3. **Navigate** to the exact UI state (open Discord panel, scroll to footer, apply filter, etc.).
4. **Capture** — screenshot of the relevant viewport (not the whole desktop unless asked). Prefer PNG. Short recording only if motion/state change matters.
5. **Write to Library** — save under `media/` with the naming above. Verify the file exists and is non-empty.
6. **Hand off** — report the absolute Library path. Coordinator embeds with `![alt](absolute-path)` in chat. Do not leave proof only in checkout, `/tmp`, or worker-local paths.

## Rules

- Proof belongs in **Library `media/`**, not in the git repo (unless the user explicitly asks to commit a screenshot).
- Anonymize secrets: no tokens, no real Discord channel IDs in visible chrome if avoidable; crop if needed.
- One clear proof per request; extra angles only if asked.
- If the app cannot start (missing token/FFmpeg), report the blocker instead of a fake/static mock.

## Done when

- File exists at the Library `media/` path
- Path returned to coordinator/user
- Image/video shows the requested UI state
