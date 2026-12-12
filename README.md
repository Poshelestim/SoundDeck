# SoundDeck

Local Discord soundboard: Flask UI + SQLite library + in-memory queue + discord.py voice playback.

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env — set DISCORD_TOKEN (and optional guild/channel defaults)
python app.py
```

Open `http://127.0.0.1:5000`.

## Requirements

- **Python 3.10+**
- **FFmpeg on PATH** (needed for Discord voice playback via `discord.FFmpegPCMAudio`)
- **Discord bot token** in local `.env` as `DISCORD_TOKEN`
  - Bot needs **Connect** + **Speak** in the target voice channel
  - Invite the bot to your guild; pick guild/channel in the UI (or set `DISCORD_*` defaults)

## v1 notes

- Audio files live in `uploads/`; metadata (`index`, `originalName`, `nickname`, `tags`) in `sounddeck.db`
- Rename changes **nickname only** (stable file id)
- Queue is **in-memory** (lost on restart)
- Localhost only — no auth / no slash commands in v1
- Without `DISCORD_TOKEN`, the library + queue UI still work; Discord controls stay disabled

## Library list modes (demo)

In the library toolbar, **Режим списка** switches between three ways to render a large library (choice is saved in `localStorage`):

- **Все сразу** — current behavior: one full `/api/tracks` response and full DOM
- **Виртуализация** — still loads all tracks once; only rows near the scrollport stay in the DOM
- **Подгрузка при скролле** — `/api/tracks?limit=&offset=` pages (40); IntersectionObserver loads the next page

## Rotating backgrounds

Drop `.jpg` / `.jpeg` / `.png` / `.webp` / `.gif` files into `backgrounds/` (next to `app.py`). The UI rotates them as a full-bleed layer behind the board (also advances when the now-playing track changes). Rotation interval defaults to **45s** and is configurable via Discord-panel settings / `GET`·`PATCH /api/settings` (`backgroundRotateSeconds`, clamped 5–600, persisted in SQLite). A dim overlay keeps text readable. An empty folder keeps the default gradient — no errors.

Image bytes are gitignored; see `backgrounds/README.md`. Reload the page after adding or removing files.

## Tests

```bash
pip install -r requirements.txt
python3 -m pytest -q --timeout=10
```

Suite is offline/hermetic (temp upload dir + SQLite; Discord client mocked; no token required).
