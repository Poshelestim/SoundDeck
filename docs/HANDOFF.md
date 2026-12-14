# SoundDeck Handoff

Date: 2026-12-14 (Europe/Moscow)  
Merged: [PR #8](https://github.com/Poshelestim/SoundDeck/pull/8) (v1 core), [PR #9](https://github.com/Poshelestim/SoundDeck/pull/9) (silent voice / pump), [PR #10](https://github.com/Poshelestim/SoundDeck/pull/10) (handoff), [PR #11](https://github.com/Poshelestim/SoundDeck/pull/11) (RAM / task storm), [PR #12](https://github.com/Poshelestim/SoundDeck/pull/12) (auto-leave empty VC), [PR #13](https://github.com/Poshelestim/SoundDeck/pull/13) (volume / LUFS), [PR #14](https://github.com/Poshelestim/SoundDeck/pull/14) (random enqueue), [PR #15](https://github.com/Poshelestim/SoundDeck/pull/15) (sort / tag filter), [PR #16](https://github.com/Poshelestim/SoundDeck/pull/16) (now-playing duration); later Docker/GHCR/data-dir/watchdog/uv/API/pagination on `main` ([PR #43](https://github.com/Poshelestim/SoundDeck/pull/43), [PR #46](https://github.com/Poshelestim/SoundDeck/pull/46)–[PR #49](https://github.com/Poshelestim/SoundDeck/pull/49)); since tip `24475a3`: [PR #50](https://github.com/Poshelestim/SoundDeck/pull/50) (handoff + Docker db-dir gotcha), [PR #51](https://github.com/Poshelestim/SoundDeck/pull/51) (GHCR `run_number` + `v*` tags), [PR #52](https://github.com/Poshelestim/SoundDeck/pull/52) (anonymize paths), [PR #70](https://github.com/Poshelestim/SoundDeck/pull/70) (right column height), [PR #73](https://github.com/Poshelestim/SoundDeck/pull/73) (autoplay to one pending), [PR #74](https://github.com/Poshelestim/SoundDeck/pull/74) (Discord `%` commands), [PR #75](https://github.com/Poshelestim/SoundDeck/pull/75) (AGENTS.md), [PR #76](https://github.com/Poshelestim/SoundDeck/pull/76) (build version), [PR #77](https://github.com/Poshelestim/SoundDeck/pull/77) (autoplay direct now-playing), [PR #78](https://github.com/Poshelestim/SoundDeck/pull/78) (track row icons), [PR #79](https://github.com/Poshelestim/SoundDeck/pull/79) (update-handoff skill), [PR #80](https://github.com/Poshelestim/SoundDeck/pull/80) (ui-proof skill), [PR #81](https://github.com/Poshelestim/SoundDeck/pull/81) (session-feedback skill)  
`main` tip (current as of): `ef1ffa0` (`ef1ffa06f27f736b5df116dc32a7394a750d25d6`) — 2026-12-14 (Europe/Moscow); subject: Add session-feedback Cursor skill  
Plan: Cursor Project store `plans/soundboard.plan.md` (not in this repo)  
Test inventory: Cursor Project store `docs/sounddeck-test-inventory.md` (not in this repo)

---

## 1. Цель

Локальный SoundDeck v1: Flask UI + SQLite/`data/uploads`, очередь в памяти, Discord voice bot (discord.py + FFmpeg), без auth/slash-команд (текстовые команды с префиксом `%`). Канал из UI, nickname rename, теги, per-track volume / LUFS, random enqueue, library filter/sort + UI pagination, multi-select batch, now-playing duration, autoplay (по умолчанию выкл; прямой старт в now-playing), строка сборки в UI. Backlog GitHub issues #1–#7 + tracker SOU-19/20 (SOU-18 сдан) как дети SOU-1.

Стек: **uv** (`pyproject.toml` + `uv.lock`) + Flask + SQLite + `data/` (uploads/backgrounds/db), discord.py/FFmpeg, Docker **python 3.14 alpine** (~200–260 MB), localhost, без auth в v1.

---

## 2. Статус

| Область | Статус |
|--------|--------|
| Core library / queue / Flask UI / Discord bot (SOU-3, SOU-5, SOU-6) | **Done** — merged [PR #8](https://github.com/Poshelestim/SoundDeck/pull/8) |
| Discord Developer Portal / token / FFmpeg (SOU-2) | **Done** — portal/bot locally: token in `.env`, FFmpeg installed, bot online |
| Silent Discord voice + queue pump (follow-up to SOU-2/6) | **Done** — merged [PR #9](https://github.com/Poshelestim/SoundDeck/pull/9); root cause was `davey` 0.2 |
| Empty-queue pump Task storm / RAM (follow-up) | **Done** — merged [PR #11](https://github.com/Poshelestim/SoundDeck/pull/11) |
| Auto-leave empty Discord VC | **Done** — merged [PR #12](https://github.com/Poshelestim/SoundDeck/pull/12) |
| Per-track volume + upload LUFS / global target + «Пересчитать все» | **Done** — merged [PR #13](https://github.com/Poshelestim/SoundDeck/pull/13) |
| Random enqueue («Случайный») | **Done** — merged [PR #14](https://github.com/Poshelestim/SoundDeck/pull/14) |
| Library tag filter chips + sort; random respects tags | **Done** — merged [PR #15](https://github.com/Poshelestim/SoundDeck/pull/15) |
| Library UI pagination (page size + prev/next; All = full list) | **Done** — merged [PR #49](https://github.com/Poshelestim/SoundDeck/pull/49) (SOU-54) on optional GET `/api/tracks` `page`/`limit` ([PR #40](https://github.com/Poshelestim/SoundDeck/pull/40) / SOU-23) |
| Now-playing elapsed/total (ffprobe duration) | **Done** — merged [PR #16](https://github.com/Poshelestim/SoundDeck/pull/16) |
| Allowed formats `.ogg` / `.opus` | **Done** — merged [PR #48](https://github.com/Poshelestim/SoundDeck/pull/48) |
| REST API docs (`docs/API.md`) | **Done** — merged [PR #46](https://github.com/Poshelestim/SoundDeck/pull/46) (SOU-52) |
| Upload constants docs (`docs/CONSTANTS.md`) | **Done** — merged [PR #47](https://github.com/Poshelestim/SoundDeck/pull/47) |
| Discord chat commands (SOU-18) | **Done** — merged [PR #74](https://github.com/Poshelestim/SoundDeck/pull/74); prefix `%`; any guild text user; needs Message Content Intent. `%play` (enable autoplay), `%skip`, `%stop`, `%tags`, `%random`, `%queue`, `%reconnect`, `%np`, `%clear`, `%arrive`, `%leave` (leaves the **guild**), `%commands` |
| Autoplay (SOU-64 / SOU-66, then SOU-69) | **Done** — [PR #73](https://github.com/Poshelestim/SoundDeck/pull/73) topped empty pending to one item; [PR #77](https://github.com/Poshelestim/SoundDeck/pull/77) starts the next library track in **now-playing** and does not enqueue. Default **off** (`autoFillQueue`); tag pool `autoFillTags` |
| Build version in UI + settings (SOU-68) | **Done** — merged [PR #76](https://github.com/Poshelestim/SoundDeck/pull/76); footer + `GET /api/settings` `version` (`version_info.py`). Precedence: `SOUNDDECK_VERSION` → package → git SHA → `unknown`. GHCR bakes `run_number` (branch) or the `v*` tag name |
| Voice commands optional (SOU-19) | **Queued** — after chat commands |
| Auto-join when humans present (SOU-20) | **Queued** — pairs with existing auto-leave |
| UI redesign (SOU-60) | **Queued** — layout/hierarchy pass; keep library, queue, Discord, settings; no auth |
| Discord OAuth (SOU-4 / issue #3) | **Queued** — deferred |
| Docker / install (SOU-7 / issue #6) | **Done** — Dockerfile + compose + GHCR + entrypoint (SOU-44/46); alpine rebuild [PR #43](https://github.com/Poshelestim/SoundDeck/pull/43) |
| GHCR sequential build tags (SOU-61) | **Done** — merged [PR #51](https://github.com/Poshelestim/SoundDeck/pull/51); `:latest` (default branch), `:<run_number>`, `:sha-*`, `:main`, and git `v*` → `:vX.Y.Z` |
| uv layout + minimal Docker image | **Done** — [PR #43](https://github.com/Poshelestim/SoundDeck/pull/43): pyproject/uv.lock; alpine 3.14 image (~200–260 MB vs 880 MB); entrypoint guards |
| Data folder layout (SOU-47) | **Done** — defaults `data/sounddeck.db`, `data/uploads/`, `data/backgrounds/`; keep `SOUNDDECK_*`; migrate script |
| README polish (SOU-8 / issue #7) | **Done** — merged [PR #22](https://github.com/Poshelestim/SoundDeck/pull/22) (bilingual How-to); Docker/GHCR notes on `main` |
| Тесты | **Актуальны** through chat commands, autoplay, and build version (`test_chat_commands`, `test_queue_autofill`, `test_version_info`, `test_api`, …); Selenium UI test often **skipped** in cloud CI |

**UI note:** the speaker icon next to a track = **browser preview**; Discord playback goes through **«В очередь»** (enqueue) / batch enqueue / **«Случайный»**, not the preview button.

**Tracks row (icons 3×2, [PR #78](https://github.com/Poshelestim/SoundDeck/pull/78)):** the five text buttons are now a fixed **3-col × 2-row icon grid** (`--track-btn-size`, right-aligned) — row 1: speaker preview, **+** enqueue (primary), **ⓘ info**; row 2: pencil rename, tag, trash delete (danger); labels are Russian hover tooltips (`title`/`aria-label`). Track name is clamped to **`--track-name-lines` (default 2)** lines; the full name appears in the `title` tooltip **only when the clamp actually truncated** (checked via `scrollHeight > clientHeight` after render); the `#index · filename · id` meta line is no longer rendered; the tags field is hidden entirely when a track has no tags (no «Без тегов» placeholder); the volume row is pinned to the bottom of the row (flex column + `margin-top: auto`). **ⓘ** opens a read-only plain-text modal with all track API fields (`to_dict`); no extra request (data already in the page cache). Queue list keeps the old `.actions` flex layout (CSS scoped to `#track-list`).

**UI pagination (SOU-54):** library page size **Все / All** omits `page`/`limit` (full filtered list); **25 / 50 / 100** sends both (API max **100**). Filter, sort, and page-size changes reset to page **1**. Multi-select / batch actions apply to the **loaded page** only. Details: [`docs/API.md`](API.md).

---

## 3. Файлы

Ключевые в репо `Poshelestim/SoundDeck`:

| Файл | Роль |
|------|------|
| `app.py` | Flask app, JSON API, delete/rename/queue/discord/volume/settings/random/filter routes |
| `docs/API.md` | REST API reference (pagination, suggest-tags, disk, restart, self-deaf, duplicate, upload limits, global autoLoudness, multi-select batch) |
| `docs/CONSTANTS.md` | Upload constants plus `SOUNDDECK_VERSION`: `SOUNDDECK_MAX_UPLOAD_BYTES`, `MIN_UPLOAD_FREE_BYTES`, `ALLOWED_EXTENSIONS` |
| `sound_manager.py` | SQLite tracks, upload/rename/tags/volume, tag filter + sort, loudness recompute hooks, unlink-before-commit delete |
| `queue_service.py` | In-memory queue + nowPlaying; title/volume updates; progress fields; idle notify coalesce for pump |
| `bot.py` | DiscordBotService: join/play/skip/stop, auto-leave empty VC, volume via PCM transform, duration probe at play, `_schedule_pump` coalesce, `release_current_for_delete`, `_ensure_opus`, FFmpeg `-nostdin`/`-vn`, `%` chat commands (SOU-18) |
| `queue_autofill.py` | Autoplay picker: one random library track straight into now-playing when pending is empty (SOU-69); does not enqueue |
| `version_info.py` | Build string for UI footer + `GET /api/settings` `version` (SOU-68): env → package → git SHA → `unknown` |
| `loudness.py` | FFmpeg loudnorm / LUFS helpers; global upload autoLoudness (settings); batch recompute |
| `media_duration.py` | ffprobe duration probe for now-playing elapsed/total |
| `templates/index.html` | UI: library filter/sort chips, page size + prev/next (SOU-54), multi-select, volume/LUFS, random, autoplay, queue, askText modal, tracks row icon grid 3×2 + name clamp + info modal, speaker preview vs «В очередь», now-playing time, build version footer |
| `tests/` | `test_api`, `test_bot`, `test_chat_commands`, `test_queue_autofill`, `test_version_info`, `test_queue_service`, `test_sound_manager`, `test_loudness`, `test_media_duration`, `test_four_bugs`, `test_ui_tags_modal` |
| `AGENTS.md` | Repo conventions for agents: bilingual comments, `davey` pin, hermetic tests, AI disclosure |
| `.cursor/skills/` | `update-handoff`, `ui-proof-to-library`, `session-feedback` |
| `pyproject.toml`, `uv.lock`, `.env.example`, `README.md` | deps (`davey>=0.1.7,<0.2`) + pytest/ruff config / docs |
| `data/` | Default local SQLite + uploads + backgrounds (SOU-47); Compose mounts `./data` → `/data` |
| `scripts/migrate_to_data_dir.py` | One-shot move from legacy root `uploads/` / `backgrounds/` / `sounddeck.db` |
| `scripts/run_watchdog.py`, `restart_control.py` | SOU-24: watchdog relaunch + localhost `/api/system/restart` (queue clears) |
| `sound_manager.cleanup_orphan_uploads` | SOU-24: on open, delete `uploads/` audio with no DB row (mid-upload kill) |
| `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh` | Image (uv + python 3.14 alpine, apk ffmpeg) + preferred data-dir volume + `SOUNDDECK_*` + watchdog arm |

Store (не в git): plan, preferences, test inventory, handoff source in Cursor Project store. This file is the repo mirror.

---

## 4. Что поменяли и зачем

- **v1 core (PR #8):** Flask + SQLite + uploads + Discord playback + UI queue/library/tags; hang fix (lazy Discord client / `create_app(start_bot=False)`); rename/tags via in-page `askText`; delete/skip/env/rename/Stop/nudge races (`release_current_for_delete`, `_wake_after_stop`); bilingual EN/`RU:` tests.
- **Silent voice + pump (PR #9):** pin `davey>=0.1.7,<0.2` (0.2.0 + discord.py 2.7.1 → green speaking, no audio / DAVE key mismatch); `_schedule_pump` uses `create_task` on bot loop, `run_coroutine_threadsafe` off-loop (avoids heartbeat deadlock); `_ensure_opus` loads bundled libopus at `start()`; `FFmpegPCMAudio` with `before_options="-nostdin"`, `options="-vn"`; regressions in `tests/test_bot.py`.
- **Handoff doc (PR #10):** repo `docs/HANDOFF.md` + Library mirror after #8/#9.
- **RAM / Task storm (PR #11):** empty-queue pump no longer schedules unbounded `create_task` loops; skip queue notify when nowPlaying already clear; `_pump_scheduled` coalesce — fixes RAM balloon on idle VC.
- **Auto-leave empty VC (PR #12):** debounce Leave on `voice_state_update` and after join when no humans remain (bots-only); avoids mid-move false leaves.
- **Volume / LUFS (PR #13):** per-track volume in SQLite/API/UI/Discord PCM; upload loudness auto-adjust + global target LUFS (−50..0) + batch «Пересчитать все»; `loudness.py`.
- **Global autoLoudness (SOU-55):** `autoLoudness` is a SQLite settings toggle (default ON), not per-upload/per-track; PATCH `/api/settings`; upload form checkbox removed.
- **Random enqueue (PR #14):** «Случайный» API + UI button to enqueue a random library track.
- **Sort / tag filter (PR #15):** library tag filter chips + sort options; random enqueue respects selected tag filter.
- **Now-playing duration (PR #16):** ffprobe duration at Discord play start (`media_duration.py`); progress on queue/Discord status APIs; elapsed/total in UI.
- **Data folder layout (SOU-47):** local defaults `data/sounddeck.db`, `data/uploads/`, `data/backgrounds/` (align with Docker `./data`); keep `SOUNDDECK_*` overrides; `scripts/migrate_to_data_dir.py` for old root paths.
- **uv layout + minimal image (PR #43):** `pyproject.toml` + `uv.lock` replace `requirements.txt`/`pytest.ini`; Dockerfile builder `uv:python3.14-alpine` + runtime `python:3.14-alpine` with apk ffmpeg/opus/libsodium (image ~200–260 MB vs 880 MB); entrypoint write/db-dir guards; `tests/` excluded from image.
- **GHCR build + git tags (PR #51 / SOU-61):** Docker publish tags `:latest` (default branch), `:<run_number>`, `:sha-*`, `:main`; push git tag `vX.Y.Z` → image `:vX.Y.Z`. Prefer `IMAGE=...:vX.Y.Z` for releases; `:<n>` for untagged CI builds; `:latest` for rolling VPS.
- **REST API docs (PR #46 / SOU-52):** [`docs/API.md`](API.md) for pagination, suggest-tags, disk, restart, self-deaf, duplicate/limits, global autoLoudness, multi-select batch.
- **Upload constants docs (PR #47):** [`docs/CONSTANTS.md`](CONSTANTS.md) for `SOUNDDECK_MAX_UPLOAD_BYTES`, `MIN_UPLOAD_FREE_BYTES`, `ALLOWED_EXTENSIONS`.
- **`.ogg` / `.opus` (PR #48):** added to `ALLOWED_EXTENSIONS` (upload + orphan cleanup); play via existing FFmpeg path.
- **Library UI pagination (PR #49 / SOU-54):** Tracks toolbar page size + prev/next on optional GET `/api/tracks` `page`/`limit` (SOU-23 / PR #40); **Все** = full list.
- **Handoff + Docker db-dir gotcha (PR #50):** refreshed this file through PR #49 (`24475a3`); documented the missing `sounddeck.db` file bind-mount → directory pitfall (subsection below).
- **Anonymize Windows paths (PR #52 / SOU-62):** FFmpeg WinGet example path uses `Users\user`, not a real account name.
- **Right column height (PR #70):** main `.grid` uses `align-items: start` so the right stack does not stretch to the taller left panel.
- **Autoplay to one pending (PR #73 / SOU-64, SOU-66):** renamed auto-fill → autoplay in the UI (API keys stay `autoFillQueue` / `autoFillTags`) and topped an empty pending queue to one item. Superseded for playback by PR #77.
- **Discord `%` commands (PR #74 / SOU-18):** any user in a guild text channel the bot can see. `%play` turns autoplay on and wakes direct play; `%skip` / `%stop` / `%clear` mirror the UI; `%random` enqueues one library track (respects `autoFillTags`); `%queue` lists pending; `%np` is now-playing; `%tags` lists tags; `%reconnect` leaves the current VC and rejoins it (queue kept); `%arrive` joins the caller's VC; `%leave` makes the bot **leave the guild**; `%commands` lists them. Requires privileged **Message Content Intent**. Tests: `tests/test_chat_commands.py`.
- **AGENTS.md (PR #75):** agent-facing conventions (uv, bilingual comments, Russian API errors, `davey>=0.1.7,<0.2` pin, hermetic pytest, AI disclosure on commits/PRs).
- **Build version (PR #76 / SOU-68):** `version_info.py` resolves `SOUNDDECK_VERSION` → package/`pyproject.toml` → short git SHA → `unknown`. Shown in the UI footer under Discord settings and as top-level `version` on `GET /api/settings`. GHCR build-arg matches `:<run_number>` or `:vX.Y.Z`. Docs: [`docs/CONSTANTS.md`](CONSTANTS.md).
- **Autoplay direct now-playing (PR #77 / SOU-69):** when `autoFillQueue` is on and pending is empty, the idle pump starts one random library track (OR-filter `autoFillTags`, empty = full library) **in now-playing**. It does not enqueue. Default remains **off**. `%play` and PATCH `/api/settings` wake idle playback the same way.
- **Track row icons (PR #78):** library actions are a 3×2 icon grid, clamped name, info modal (see UI note above). Preview control is a speaker icon, not a play glyph.
- **Cursor skills (PR #79, #80, #81):** `.cursor/skills/update-handoff`, `ui-proof-to-library`, `session-feedback`.
- **Duplicate upload hash (SOU-51):** SHA-256 `content_hash`; identical bytes → `409` `duplicate_track`.
- **Hard limits docs + upload env (SOU-53 / PR #44):** README table; `SOUNDDECK_MAX_UPLOAD_BYTES` (default `-1` unlimited; positive = byte cap) for Flask + SoundManager; symbol reference [`docs/CONSTANTS.md`](CONSTANTS.md).
- **Local Discord setup (SOU-2):** Developer Portal bot created; token in local `.env` (not committed); FFmpeg installed; bot online.

**Hard limits (see README):** upload default **unlimited** (`-1`; optional positive cap e.g. 50 MiB); formats `.mp3/.wav/.flac/.m4a/.ogg/.opus`; disk guard **1 GiB** free; queue pending **15**; volume **0–200%**; LUFS default **−16** (−50…0); duplicate SHA-256; autoplay default **off** (when on, the next track starts in now-playing, not pending). Constants detail: [`docs/CONSTANTS.md`](CONSTANTS.md).

**REST API:** [`docs/API.md`](API.md) — tracks pagination (`page`/`limit`), `GET /api/tracks/suggest-tags`, `GET /api/disk`, `POST /api/system/restart`, `POST /api/discord/self-deaf`, upload duplicate/limits, global `autoLoudness`, autoplay `autoFillQueue` / `autoFillTags`, top-level `version` on `GET /api/settings`, multi-select `POST /api/queue/batch` + `POST /api/tracks/bulk-tags`.

**Deploy notes:** prefer Compose (`./data` → `/data`, `.env` `DISCORD_TOKEN`); image uid-agnostic — run with `user:` / `--user` matching data-mount owner; GHCR `ghcr.io/poshelestim/sounddeck` tags `:latest`, `:<run_number>`, `:sha-*`, `:main`, and git `v*` → `:vX.Y.Z` (image bakes matching `SOUNDDECK_VERSION`); `SOUNDDECK_WATCHDOG=1` + `restart: unless-stopped` for UI **Перезапуск**. Details: repo `README.md` Docker section.

### Docker gotcha: missing `sounddeck.db` bind-mount → directory (SOU-46)

**Problem / Проблема:** bind-mounting a host path that is meant to be the **SQLite file** (`…/sounddeck.db`) when that file does **not** exist yet → Docker creates an empty **directory** named `sounddeck.db` on the host and mounts it. SQLite then fails with `unable to open database file` (cannot open a directory as a DB). The container **entrypoint** (SOU-46) detects this and exits early:

```text
sounddeck: ERROR: SQLite path is a directory: …
sounddeck: Docker creates a directory when the host file is missing.
```

See guard in `docker-entrypoint.sh` (`[ -d "$DB_PATH" ]` → exit 1). Same footgun called out in `.env.example` (Docker Compose comments) and `docker-compose.yml` header / volume comments.

**Solution / Решение:**

1. Mount the **data directory**, not a missing db *file*: `./data` → `/data` (Compose default: `${SOUNDDECK_DATA_DIR:-./data}:/data`).
2. Set `SOUNDDECK_DB_PATH=/data/sounddeck.db` (Compose already does this, plus `SOUNDDECK_UPLOAD_DIR` / `SOUNDDECK_BACKGROUNDS_DIR` under `/data`).
3. Prefer `mkdir -p data && docker compose up -d` so the app/entrypoint can create a real DB **file** under `/data`.
4. If a mistaken **directory** already exists at the db path (host `data/sounddeck.db/` or a bare `./sounddeck.db/` from an old `-v` file mount), **remove that directory** (`rmdir` / `rm -rf` only if empty of real data — it should be empty), then restart so the app creates a real SQLite file. Do **not** bind-mount a missing file path again.

Legacy file bind-mount of `sounddeck.db` only works if the host file already exists (`touch` first) — still prefer the directory volume.

---

## 5. Как запустить / How to run

1. **uv** — install once (Windows: `winget install --id=astral-sh.uv -e`; Linux: installer script). `uv sync` creates `.venv` from `uv.lock` (no separate activate needed for `uv run`).
2. **Deps / Зависимости** — `uv sync`
3. **Env** — `cp .env.example .env`; set `DISCORD_TOKEN` (and optional guild/channel defaults). Optional: `SOUNDDECK_MAX_UPLOAD_BYTES` (default `-1` = unlimited; positive = byte cap). Do not commit `.env` / secrets.
4. **Run / Запуск** — prefer `uv run python scripts/run_watchdog.py` (SOU-24 UI restart); or `uv run python app.py`; open `http://127.0.0.1:5000`. Needs **Python 3.10+**, **FFmpeg on PATH**, bot **Connect + Speak**. For `%` chat commands, enable privileged **Message Content Intent** in the Developer Portal. Without `DISCORD_TOKEN`, library + queue UI still work; Discord controls stay disabled. Data defaults under `data/` (override via `SOUNDDECK_*`). Legacy root → `uv run python scripts/migrate_to_data_dir.py`. Restart: `POST /api/system/restart` + Compose `SOUNDDECK_WATCHDOG=1` / `restart: unless-stopped`; in-memory queue clears.
5. **Tests / Тесты** — `uv run pytest -q` (hermetic; Discord mocked). Details: repo `README.md`.
6. **Windows agent-shell FFmpeg PATH** — Discord can be **ready** but play fails with `ffmpeg was not found` after a restart from an agent shell.
   - **Symptom / Симптом:** bot online / API `ready`, enqueue/play → `ClientException: ffmpeg was not found`.
   - **Cause / Причина:** WinGet FFmpeg is on the *user* PATH; agent shells often omit user PATH entries.
   - **Path / Путь (this machine):** `C:\Users\user\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.1-full_build\bin`
   - **Fix / Фикс:** start/restart with machine+user PATH so `ffmpeg` resolves (or prepend that `bin` to `PATH` before `python app.py`).

---

## 6. Что не сработало и почему — явно: не сработало

1. **Не сработало: первый прогон Bugbot-фиксов на локальном self-hosted** — машина ушла offline mid-start → cloud-retry; позже local снова online.
2. **Не сработало (исторически): live Discord sound до pin davey** — portal/token/FFmpeg/bot были настроены локально, но listeners слышали тишину при зелёном speaking; **root cause `davey` 0.2** — закрыто в PR #9. Discord Developer Portal task **done**; не считать unfinished hear-check блокером handoff.
3. **Не сработало (исторически): idle VC RAM balloon** — empty-queue pump Task storm; **закрыто в PR #11**.
4. **Не сработало: стабильный Selenium в cloud CI** — Chrome WebDriver часто отсутствует → `test_ui_tags_modal` **skipped**; локально на Windows иногда полный green.
5. **Не сработало: GitHub Projects API для backlog** — нет доступа; backlog из TSV (Cursor Project store) и Cursor tracker.
6. **Не сработало: один проход «починить и забыть» delete** — серия гонок до tip PR #8; уроки: pytest green ≠ нет гонок.
7. **Не сработало: держать локальный checkout всегда на tip** — бывало отставание до явного pull.
8. **Не сработало: CI checks на PR #8/#9 (и далее)** — нет reported GitHub Actions / status checks; merge опирается на локальный pytest.
9. **Не закрыто (medium, polish):** параллельный upload → сырой SQLite `IntegrityError` (HTML 500); `PATCH nickname`+битые `tags` — никнейм уже закоммичен при 400 на tags.
10. **Не закрыто (low):** `Leave` оставляет `_stop_requested=True` до Join; Flask читает `VoiceClient` status cross-thread.
11. **Не закрыто (medium):** `nudge_playback()` глобально снимает `_hold_advance` — нужен refcount/generation hold.
12. **Не закрыто (medium, fail-path):** в `release_current_for_delete` порядок remove/stop/wait и mid-pump `pop_next` без requeue — follow-up polish delete, не текущий blocker.

---

## 7. План и текущий / следующий шаг

**План (кратко):** v1 localhost soundboard → Discord playback → UX polish (through PR #49) → chat commands, autoplay, build version, GHCR tags (through PR #81) → (далее) UI redesign / voice / auto-join → OAuth deferred.

**Текущий шаг / current as of:** `main` at `ef1ffa0` (2026-12-14 Europe/Moscow) — through PR #81 session-feedback skill; handoff refreshed from tip `24475a3` (PR #49) through #50, #51, #52, #70, #73–#81.

**Следующий шаг (queued backlog):**
1. **SOU-60** — UI redesign (clearer layout/hierarchy; keep library, queue, Discord, settings; no auth).
2. **SOU-19** — Voice commands (optional; after chat commands).
3. **SOU-20** — Auto-join when humans present (pairs with auto-leave #12).
4. **SOU-4 / issue #3** — Discord OAuth — **deferred**.

Optional polish (не блокеры): IntegrityError JSON, hold refcount, release fail-path — см. §6.
