# SoundDeck

Local Discord soundboard: Flask UI + SQLite library + in-memory queue + discord.py voice playback.

Локальный Discord soundboard: Flask UI + SQLite-библиотека + очередь в памяти + воспроизведение через discord.py.

## Как запустить / How to run

Source of truth for the short checklist: `docs/HANDOFF.md` §5. This section expands it for **Windows** and **Linux**.

Краткий чеклист — в `docs/HANDOFF.md` §5. Ниже — развёрнутые шаги для **Windows** и **Linux**.

### Requirements at a glance / Требования кратко

- **uv** (project & dependency manager — Windows: `winget install --id=astral-sh.uv -e`, Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`)
- **Python 3.10+**
- **FFmpeg on PATH** (Discord voice via `discord.FFmpegPCMAudio`)
- **Discord bot token** in local `.env` as `DISCORD_TOKEN`
  - Bot needs **Connect** + **Speak** in the target voice channel
  - Enable **Message Content Intent** (privileged) so `%` chat commands work (SOU-18)
  - Invite the bot to your guild; pick guild/channel in the UI (or set `DISCORD_*` defaults)

### Windows

1. **Clone / Клонировать**

   ```powershell
   git clone https://github.com/Poshelestim/SoundDeck.git
   cd SoundDeck
   ```

2. **Install uv / Установка uv** (one-time / одноразово)

   ```powershell
   winget install --id=astral-sh.uv -e
   ```

3. **Deps / Зависимости** (creates `.venv` from `uv.lock` / создаёт `.venv` из `uv.lock`)

   ```powershell
   uv sync
   ```

4. **Env / Токен**

   ```powershell
   copy .env.example .env
   ```

   Edit `.env`: set `DISCORD_TOKEN` (required for Discord voice). Optional: `DISCORD_GUILD_ID`, `DISCORD_VOICE_CHANNEL_ID`, `FLASK_HOST`, `FLASK_PORT`, `SOUNDDECK_MAX_UPLOAD_BYTES` (default `-1` unlimited — see **Hard limits**), `SOUNDDECK_VERSION` (UI/API build string — see [`docs/CONSTANTS.md`](docs/CONSTANTS.md)).
   
   Отредактируйте `.env`: укажите `DISCORD_TOKEN` (нужен для голосового Discord). Опционально: `DISCORD_GUILD_ID`, `DISCORD_VOICE_CHANNEL_ID`, `FLASK_HOST`, `FLASK_PORT`, `SOUNDDECK_MAX_UPLOAD_BYTES` (по умолчанию `-1` без лимита — см. **Hard limits**), `SOUNDDECK_VERSION` (строка сборки в UI/API — см. [`docs/CONSTANTS.md`](docs/CONSTANTS.md)).

   **Do not commit `.env` / secrets. / Не коммитьте `.env` и секреты.**

5. **FFmpeg install / PATH**

   Install FFmpeg so `ffmpeg` is on PATH (needed for Discord playback). Example with WinGet:

   Установите FFmpeg так, чтобы `ffmpeg` был в PATH (нужен для Discord). Пример через WinGet:

   ```powershell
   winget install --id Gyan.FFmpeg -e
   ```

   Confirm / Проверка:

   ```powershell
   ffmpeg -version
   ```

   If WinGet installed FFmpeg but a new shell still cannot find it, open a **new** terminal (user PATH refresh) or prepend the WinGet `bin` folder to `PATH` for that session. On this machine the package `bin` is typically:

   Если WinGet поставил FFmpeg, но новая оболочка его не видит — откройте **новый** терминал (обновление user PATH) или добавьте папку `bin` WinGet в `PATH` для сессии. На этой машине `bin` пакета обычно:

   `C:\Users\user\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.1-full_build\bin`

   Session prepend example / Пример для сессии:

   ```powershell
   $env:Path = "C:\Users\user\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.1-full_build\bin;" + $env:Path
   ```

6. **Run / Запуск**

   Prefer the watchdog so UI **Перезапуск** can relaunch the process (SOU-24):

   Предпочтительнее watchdog, чтобы UI **Перезапуск** мог поднять процесс снова (SOU-24):

   ```powershell
   uv run python scripts/run_watchdog.py
   ```

   Or bare (no auto-relaunch / без авто-relaunch):

   ```powershell
   uv run python app.py
   ```

   Open `http://127.0.0.1:5000`. Without `DISCORD_TOKEN`, library + queue UI still work; Discord controls stay disabled.

   Откройте `http://127.0.0.1:5000`. Без `DISCORD_TOKEN` библиотека и очередь в UI работают; Discord-контролы отключены.

7. **Tests / Тесты**

   ```powershell
   uv run pytest -q
   ```

   Hermetic / офлайн: temp upload dir + SQLite; Discord client mocked; no token required.

8. **Windows agent-shell FFmpeg PATH (handoff §5 item 7)**

   - **Symptom / Симптом:** Discord bot is **ready**, but play fails after a restart from an agent shell with `ClientException: ffmpeg was not found` (`ffmpeg was not found`).
   - **Cause / Причина:** WinGet FFmpeg is on the *user* PATH; agent shells often omit user PATH entries.
   - **Path / Путь (this machine):** `C:\Users\user\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.1-full_build\bin`
   - **Fix / Фикс:** start/restart with machine+user PATH so `ffmpeg` resolves, or prepend that `bin` to `PATH` before `python app.py`:

     ```powershell
     $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
     $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
     $env:Path = "$machinePath;$userPath"
     python app.py
     ```

### Linux

1. **Clone / Клонировать**

   ```bash
   git clone https://github.com/Poshelestim/SoundDeck.git
   cd SoundDeck
   ```

2. **Install uv / Установка uv** (one-time / одноразово)

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

3. **Deps / Зависимости** (creates `.venv` from `uv.lock` / создаёт `.venv` из `uv.lock`)

   ```bash
   uv sync
   ```

4. **Env / Токен**

   ```bash
   cp .env.example .env
   ```

   Edit `.env`: set `DISCORD_TOKEN` (required for Discord voice). Optional: `DISCORD_GUILD_ID`, `DISCORD_VOICE_CHANNEL_ID`, `FLASK_HOST`, `FLASK_PORT`, `SOUNDDECK_MAX_UPLOAD_BYTES` (default `-1` unlimited — see **Hard limits**), `SOUNDDECK_VERSION` (UI/API build string — see [`docs/CONSTANTS.md`](docs/CONSTANTS.md)).
   
   Отредактируйте `.env`: укажите `DISCORD_TOKEN` (нужен для голосового Discord). Опционально: `DISCORD_GUILD_ID`, `DISCORD_VOICE_CHANNEL_ID`, `FLASK_HOST`, `FLASK_PORT`, `SOUNDDECK_MAX_UPLOAD_BYTES` (по умолчанию `-1` без лимита — см. **Hard limits**), `SOUNDDECK_VERSION` (строка сборки в UI/API — см. [`docs/CONSTANTS.md`](docs/CONSTANTS.md)).

   **Do not commit `.env` / secrets. / Не коммитьте `.env` и секреты.**

5. **FFmpeg install / PATH**

   Install FFmpeg via your distro package manager so `ffmpeg` is on PATH.

   Установите FFmpeg через пакетный менеджер дистрибутива, чтобы `ffmpeg` был в PATH.

   Debian / Ubuntu:

   ```bash
   sudo apt update
   sudo apt install -y ffmpeg
   ```

   Fedora:

   ```bash
   sudo dnf install -y ffmpeg
   ```

   Arch:

   ```bash
   sudo pacman -S ffmpeg
   ```

   Confirm / Проверка:

   ```bash
   ffmpeg -version
   ```

6. **Run / Запуск**

   Prefer the watchdog so UI **Перезапуск** can relaunch the process (SOU-24):

   Предпочтительнее watchdog, чтобы UI **Перезапуск** мог поднять процесс снова (SOU-24):

   ```bash
   uv run python scripts/run_watchdog.py
   ```

   Or bare (no auto-relaunch / без авто-relaunch):

   ```bash
   uv run python app.py
   ```

   Open `http://127.0.0.1:5000`. Without `DISCORD_TOKEN`, library + queue UI still work; Discord controls stay disabled.

   Откройте `http://127.0.0.1:5000`. Без `DISCORD_TOKEN` библиотека и очередь в UI работают; Discord-контролы отключены.

7. **Tests / Тесты**

   ```bash
   uv run pytest -q
   ```

   Hermetic / офлайн: temp upload dir + SQLite; Discord client mocked; no token required.

## Restart bot and server (SOU-24)

Single process (Flask + Discord). Prefer watchdog relaunch over in-process restart.

Один процесс (Flask + Discord). Предпочтительнее watchdog relaunch, не хрупкий in-process restart.

| Piece | Role |
|-------|------|
| `scripts/run_watchdog.py` | Spawns `app.py`, sets `SOUNDDECK_WATCHDOG=1`, relaunches on exit code **75** |
| `POST /api/system/restart` | Localhost-only when bound to loopback; schedules exit 75 when armed |
| UI **Перезапуск** | Confirms, calls the API, polls until the server is back |
| Docker Compose | Sets `SOUNDDECK_WATCHDOG=1` + `restart: unless-stopped` |

**Cleared on restart / Сбрасывается при restart:** in-memory queue and nowPlaying. SQLite library + registered uploads survive. On start, `SoundManager` deletes orphan audio in `uploads/` with no DB row (e.g. hard-kill mid-upload).

**При старте:** сиротские аудиофайлы в `uploads/` без строки в БД удаляются (после hard-kill mid-upload).

**Safe failure modes / Безопасные отказы:**

- Without `SOUNDDECK_WATCHDOG=1` → `503` `restart_unavailable` (bare `python app.py` will not exit)
- Non-loopback client while `FLASK_HOST=127.0.0.1` → `403` `restart_forbidden`
- When `FLASK_HOST=0.0.0.0` (Docker), any API client may restart (same trust as the rest of the unauthenticated API)

## Docker

Multi-stage image: builder **uv + Python 3.14 (alpine/musl)**; deps installed with `uv sync --frozen --no-dev` from `uv.lock`. Runtime `python:3.14-alpine` + `apk` FFmpeg/opus/libsodium/ca-certificates — ~200–260 MB vs ~880 MB for the old debian + apt-ffmpeg image. The image is uid-agnostic: run it with `user:` / `--user` matching your data-mount owner. See `Dockerfile` and `.dockerignore`.

Образ: multi-stage — билдер **uv + Python 3.14 (alpine/musl)**, зависимости через `uv sync --frozen --no-dev` из `uv.lock`. Runtime `python:3.14-alpine` + `apk` FFmpeg/opus/libsodium/ca-certificates — ~200–260 МБ против ~880 МБ у старого debian + apt-ffmpeg. Образ uid-агностичен: запускайте с `user:` / `--user`, совпадающим с владельцем data-монтирования. См. `Dockerfile` и `.dockerignore`.

### Docker Compose (preferred) / Docker Compose (предпочтительно)

Single **directory** volume `./data` → `/data` for SQLite + uploads + backgrounds (avoids the missing-file bind-mount footgun). Token via `.env` / `${DISCORD_TOKEN}`.

Один **каталог** `./data` → `/data` для SQLite + uploads + backgrounds. Токен через `.env` / `${DISCORD_TOKEN}`.

```bash
cp .env.example .env   # set DISCORD_TOKEN=
mkdir -p data
docker compose up -d --build
```

UI: `http://127.0.0.1:5000`. See `docker-compose.yml`. GHCR image without rebuilding:

```bash
IMAGE=ghcr.io/poshelestim/sounddeck:latest docker compose up -d
```

| Path in `./data` | Container |
|------------------|-----------|
| `sounddeck.db` | `/data/sounddeck.db` (`SOUNDDECK_DB_PATH`) |
| `uploads/` | `/data/uploads` |
| `backgrounds/` | `/data/backgrounds` |

### `docker run` (manual) / ручной `docker run`

```bash
# Prefer a directory volume (same layout as Compose):
mkdir -p data
docker build -t sounddeck .
docker run --rm -p 5000:5000 --env-file .env \
  -e SOUNDDECK_UPLOAD_DIR=/data/uploads \
  -e SOUNDDECK_BACKGROUNDS_DIR=/data/backgrounds \
  -e SOUNDDECK_DB_PATH=/data/sounddeck.db \
  -v "$(pwd)/data:/data" \
  sounddeck
```

Legacy **file** bind-mount of `sounddeck.db` still works only if the host file already exists (`touch` first). Missing host file → Docker creates a **directory** → SQLite fails.

Устаревший mount **файла** `sounddeck.db` работает только если файл на host уже есть (`touch`). Нет файла → Docker создаёт **каталог** → SQLite падает.

### Pull from GHCR (VPS) / Скачать из GHCR

CI publishes on every push to `main` and on git tags matching `v*` to **`ghcr.io/poshelestim/sounddeck`** (workflow: `.github/workflows/docker-publish.yml`). Package names on GHCR are lowercase. The GHCR image tag mirrors the git tag name (e.g. git `v1.2.0` → image `:v1.2.0`).

CI публикует образ при каждом push в `main` и на git-теги `v*` в **`ghcr.io/poshelestim/sounddeck`**. Имена пакетов в GHCR — в нижнем регистре. Тег образа совпадает с именем git-тега.

**Image tags / теги образа** (each successful publish):

| Tag | When / use |
|-----|------------|
| `latest` | push to `main` — rolling tip for VPS |
| `vX.Y.Z` | push of git tag `vX.Y.Z` — **release pin** (same string as the git tag) |
| `<run_number>` | every workflow run (`github.run_number`, e.g. `123`) — **CI ordinal**, not a semver |
| `sha-<short>` | every run (short commit SHA) |
| `main` | branch ref on `main` pushes |

**Prefer for releases:** create and push a git tag; pull that exact version:

**Для релизов:** создайте и запушьте git-тег; тяните ту же версию:

```bash
git tag v1.2.0
git push origin v1.2.0
# after Actions finishes:
docker pull ghcr.io/poshelestim/sounddeck:v1.2.0
IMAGE=ghcr.io/poshelestim/sounddeck:v1.2.0 docker compose up -d
```

**Vs `run_number`:** use `:vX.Y.Z` when you tagged a release; use `:<run_number>` to pin an untagged CI build from the Actions run / GHCR versions list (not a product version).

**Vs `run_number`:** `:vX.Y.Z` — релизный тег; `:<run_number>` — порядковый номер CI-сборки без semver.

1. **Make the package visible** (first publish only): GitHub → Packages → `sounddeck` → Package settings → change visibility to **Public**, or keep Private and use a PAT with `read:packages` for `docker login`.

   **Видимость пакета** (после первой публикации): Packages → `sounddeck` → сделать **Public**, либо оставить Private и логиниться PAT с `read:packages`.

2. **Pull / Скачать**

   ```bash
   docker pull ghcr.io/poshelestim/sounddeck:latest
   ```

   Git tag / release (after `git push origin v1.2.0`):

   ```bash
   docker pull ghcr.io/poshelestim/sounddeck:v1.2.0
   ```

   Build number (Actions `run_number`, not a release) / номер сборки CI:

   ```bash
   docker pull ghcr.io/poshelestim/sounddeck:123
   ```

   Private package login (PAT or `GITHUB_TOKEN` with `read:packages`):

   ```bash
   echo "$CR_PAT" | docker login ghcr.io -u USERNAME --password-stdin
   docker pull ghcr.io/poshelestim/sounddeck:latest
   ```

3. **Run on a VPS / Запуск на VPS**

   Preferred — Compose + directory volume (from a checkout that includes `docker-compose.yml`):

   ```bash
   cp .env.example .env   # set DISCORD_TOKEN=
   mkdir -p data
   IMAGE=ghcr.io/poshelestim/sounddeck:latest docker compose up -d
   ```

   Or manual `docker run` with the same `/data` layout:

   ```bash
   mkdir -p data
   # cp .env.example .env  && edit DISCORD_TOKEN
   docker run -d --name sounddeck --restart unless-stopped \
     -p 5000:5000 \
     --env-file .env \
     -e SOUNDDECK_WATCHDOG=1 \
     -e SOUNDDECK_UPLOAD_DIR=/data/uploads \
     -e SOUNDDECK_BACKGROUNDS_DIR=/data/backgrounds \
     -e SOUNDDECK_DB_PATH=/data/sounddeck.db \
     -v "$(pwd)/data:/data" \
     ghcr.io/poshelestim/sounddeck:latest
   ```

   UI: `http://<host>:5000`. `FLASK_HOST` is already `0.0.0.0` in the image. Entrypoint `mkdir -p`s data parents and errors clearly if the DB path is a directory.

## Requirements

- **Python 3.10+** (Docker image runs **3.14**)
- **FFmpeg on PATH** (needed for Discord voice playback via `discord.FFmpegPCMAudio`, and for link → audio extract; included in the Docker image)
- **yt-dlp** (Python dependency) for `POST /api/tracks/from-url`: best audio saved as `.opus` (stream copy when the source is Opus, otherwise encoded); the video file is not kept
- **Discord bot token** in local `.env` as `DISCORD_TOKEN`
  - Bot needs **Connect** + **Speak** in the target voice channel
  - Enable **Message Content Intent** (privileged) in the Discord Developer Portal so `%` chat commands work (SOU-18)
  - Invite the bot to your guild; pick guild/channel in the UI (or set `DISCORD_*` defaults)
  - Text commands (any user in a guild text channel the bot can see): `%play` `%skip` `%stop` `%tags` `%random` `%queue` `%reconnect` `%np` `%clear` `%arrive` `%leave` `%commands`

## Data layout / Расположение данных

Local defaults (SOU-47), same relative layout Compose mounts as `./data` → `/data`:

| Path | Role |
|------|------|
| `data/sounddeck.db` | SQLite metadata |
| `data/uploads/` | Audio files |
| `data/backgrounds/` | Rotating UI images |

Override with `SOUNDDECK_DB_PATH` / `SOUNDDECK_UPLOAD_DIR` / `SOUNDDECK_BACKGROUNDS_DIR` (Compose already sets these to `/data/...`).

**Migrating from the old repo-root layout** (`uploads/`, `backgrounds/`, `sounddeck.db` next to `app.py`):

```bash
python scripts/migrate_to_data_dir.py --dry-run
python scripts/migrate_to_data_dir.py
```

Миграция со старых путей в корне репозитория — тем же скриптом (`--dry-run` сначала).

## REST API

JSON routes used by the UI (no auth in v1). Full reference: [`docs/API.md`](docs/API.md).

JSON-маршруты UI (без auth в v1). Полный справочник: [`docs/API.md`](docs/API.md).

Highlights / кратко:

| Area | Endpoints / notes |
|------|-------------------|
| Tracks list | `GET /api/tracks` — optional `page`/`limit` (omit both → full list); always `total`; UI: Все / 25 / 50 / 100 + prev/next |
| Suggest tags | `GET /api/tracks/suggest-tags?filename=&nickname=` — advisory existing-tag matches |
| Upload | `POST /api/tracks` — disk guard **507** `insufficient_disk`; duplicate SHA-256 **409** `duplicate_track`; loudness follows global `autoLoudness` |
| Link → audio | `POST /api/tracks/from-url` — yt-dlp best audio (YouTube and other sites), then the same library row as an upload (`uploads/<uuid>.opus`). Video is not kept. Caps: 15 min / 50 MiB / 120 s |
| Multi-select | `POST /api/queue/batch`, `POST /api/tracks/bulk-tags` (`mode`: `add`\|`replace`) |
| Disk | `GET /api/disk` — free/total on uploads volume + `uploadAllowed` |
| Settings | `GET`·`PATCH /api/settings` — LUFS, background rotate, autoplay (`autoFillQueue`), **`autoLoudness`** (default on); `GET` also returns top-level **`version`** (SOU-68) |
| Self-deaf | `POST /api/discord/self-deaf` — `{ "selfDeaf": true\|false }` (never self-mute) |
| Restart | `POST /api/system/restart` — needs `SOUNDDECK_WATCHDOG=1`; exit **75** |
| Upload max | `SOUNDDECK_MAX_UPLOAD_BYTES` (default `-1` unlimited) |
| Build version | `SOUNDDECK_VERSION` (optional) — UI footer under Discord settings; GHCR bake: `run_number` on main/branch, tag name on `v*`; else package/git/`unknown` |

## Hard limits / Жёсткие лимиты

Operator-facing caps enforced in code (not every constant — the ones that change day-to-day use). Symbol/env detail: [`docs/CONSTANTS.md`](docs/CONSTANTS.md). Full API detail: [`docs/API.md`](docs/API.md).

Операторские потолки в коде (не каждая константа — то, что влияет на повседневное использование). Символы/env: [`docs/CONSTANTS.md`](docs/CONSTANTS.md). Детали API: [`docs/API.md`](docs/API.md).

| Limit / Лимит | Default | Notes |
|---------------|---------|--------|
| Max upload / request body | **unlimited** (`-1`) | `SOUNDDECK_MAX_UPLOAD_BYTES` (bytes; default `-1`). Sets Flask `MAX_CONTENT_LENGTH` + SoundManager check. Positive = byte cap (e.g. `52428800` = 50 MiB). Empty/invalid/`0`/other negatives → default unlimited. |
| Audio formats | `.mp3` `.wav` `.flac` `.m4a` `.ogg` `.opus` | Allow-list only (`ALLOWED_EXTENSIONS`) |
| Free disk before upload | **≥ 1 GiB** free on uploads volume | POST `/api/tracks` → `507` `insufficient_disk` |
| Duplicate audio | SHA-256 `content_hash` | Same bytes → `409` `duplicate_track` (no second copy) |
| Link download | **15 min**, **50 MiB**, **120 s** | `POST /api/tracks/from-url`. Always `.opus` (Opus copy/remux; AAC and every other codec encoded), registered like an upload. Env `SOUNDDECK_URL_MAX_DURATION_SECONDS`, `SOUNDDECK_URL_MAX_BYTES`, `SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS`. A positive upload byte cap shrinks the link cap |
| Pending queue | **15** | Now-playing excluded; full → `409` `queue_full` |
| Track volume | **0–200%** (`0.0–2.0`) | Browser preview HTML audio capped at 100% |
| Target LUFS | **−16** default; clamp **−50…0** | `GET`·`PATCH /api/settings` (`targetLufs`) |
| Autoplay | **off** | Settings toggle (`autoFillQueue`); next track starts in **now-playing** when pending is empty (does not enqueue) |

Examples (default is already unlimited when unset):

```bash
# Optional 50 MiB cap
SOUNDDECK_MAX_UPLOAD_BYTES=52428800 python app.py
# Explicit unlimited (same as default)
SOUNDDECK_MAX_UPLOAD_BYTES=-1 python app.py
```

## v1 notes

- Audio files live in `data/uploads/`; metadata (`index`, `originalName`, `nickname`, `tags`, `contentHash`) in `data/sounddeck.db`
- Rename changes **nickname only** (stable file id)
- Queue is **in-memory** (lost on restart — use UI **Перезапуск** / `POST /api/system/restart` with watchdog or Compose); pending cap **15**
- Localhost only — no auth / no slash commands in v1 (Docker may bind `0.0.0.0`)
- Without `DISCORD_TOKEN`, the library + queue UI still work; Discord controls stay disabled

## Rotating backgrounds

Drop `.jpg` / `.jpeg` / `.png` / `.webp` / `.gif` files into `data/backgrounds/`. The UI rotates them as a full-bleed layer behind the board (also advances when the now-playing track changes). Rotation interval defaults to **45s** and is configurable via Discord-panel settings / `GET`·`PATCH /api/settings` (`backgroundRotateSeconds`, clamped 5–600, persisted in SQLite). A dim overlay keeps text readable. An empty folder keeps the default gradient — no errors.

Image bytes are gitignored; see `data/backgrounds/README.md`. Reload the page after adding or removing files.

## Tests

```bash
uv sync
uv run pytest -q
```

Suite is offline/hermetic (temp upload dir + SQLite; Discord client mocked; no token required).
