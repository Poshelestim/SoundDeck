# SoundDeck constants / Константы

Upload-related knobs operators and API clients hit most often. Symbol names match code; env names match `.env` / Compose.

Рычаги загрузки, с которыми чаще всего сталкиваются операторы и клиенты API. Имена символов = код; env = `.env` / Compose.

See also: [Hard limits](../README.md#hard-limits--жёсткие-лимиты) · [API Upload limits](API.md#upload-limits-sou-53) · [HANDOFF](HANDOFF.md).

---

## `SOUNDDECK_MAX_UPLOAD_BYTES`

| | |
|--|--|
| **Kind** | Env var (`ENV_MAX_UPLOAD_BYTES` in code) |
| **Default** | `-1` (unlimited) |
| **Defined** | Parsed in `sound_manager.resolve_max_upload_bytes()`; wired in `app.create_app()` into Flask `MAX_CONTENT_LENGTH` **and** `SoundManager(max_upload_bytes=…)` |
| **Override** | Set env `SOUNDDECK_MAX_UPLOAD_BYTES` before process start (`.env`, Compose, shell). Restart required. |

**Parse rules / Правила:** positive integer → byte cap; missing / empty / `-1` → unlimited; `0` / other negatives / non-integer → default unlimited (warning logged).

**Behavior / Поведение:**

- Unlimited → Flask `MAX_CONTENT_LENGTH=None`; SoundManager skips the size gate.
- Cap set → Flask rejects oversized request bodies with **413** (`RequestEntityTooLarge`); if the body still reaches `SoundManager.add_track` and the stream is seekable, oversize → **400** with `format_max_upload_error(…)`.
- Module alias `MAX_UPLOAD_BYTES` is the documented default (`-1`), not the live env-resolved value. Example optional cap constant: `EXAMPLE_MAX_UPLOAD_BYTES` = 50 MiB (`52428800`).

```bash
SOUNDDECK_MAX_UPLOAD_BYTES=52428800   # 50 MiB cap
SOUNDDECK_MAX_UPLOAD_BYTES=-1         # explicit unlimited (same as unset)
```

---

## `MIN_UPLOAD_FREE_BYTES`

| | |
|--|--|
| **Kind** | Module constant (not env-tunable) |
| **Default** | `1 * 1024 ** 3` (**1 GiB**) |
| **Defined** | `app.py` |
| **Override** | None at runtime — change code / rebuild |

**Behavior / Поведение:**

- Before `POST /api/tracks` writes, `app` measures `shutil.disk_usage` on the uploads volume (`SOUNDDECK_UPLOAD_DIR` / `data/uploads`).
- `free < MIN_UPLOAD_FREE_BYTES` → **507** `insufficient_disk` (+ `disk` snapshot; RU toast via `INSUFFICIENT_DISK_ERROR_RU`).
- Same threshold exposed on `GET /api/disk` as `minFreeBytes` / `uploadAllowed`.

---

## `ALLOWED_EXTENSIONS`

| | |
|--|--|
| **Kind** | Module constant (frozenset-like `set`) |
| **Default** | `{".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus"}` |
| **Defined** | `sound_manager.py` |
| **Override** | None at runtime — change code / rebuild |

**Behavior / Поведение:**

- Case-insensitive suffix check on upload (`Path(…).suffix.lower()`).
- Disallowed extension → **400** (`Unsupported format. Allowed: …`).
- Also filters which files under `uploads/` are treated as library audio (orphan cleanup / listing).

---

## `SOUNDDECK_VERSION`

| | |
|--|--|
| **Kind** | Env var (`ENV_VERSION` in `version_info.py`) |
| **Default** | unset → package version (`pyproject.toml` / `importlib.metadata`) → short git SHA → `unknown` |
| **Defined** | Resolved by `version_info.resolve_version()`; exposed on `GET /api/settings` as top-level `version` and in the UI footer under Discord settings |
| **Override** | Set env `SOUNDDECK_VERSION` before process start (`.env`, Compose, Docker build `ARG`/`ENV`). Restart required. |

**Precedence / Приоритет:** non-empty `SOUNDDECK_VERSION` wins; else package version; else `git rev-parse --short HEAD`; else `unknown`.

**Docker / GHCR:** image build passes `SOUNDDECK_VERSION` as a build-arg:

| Build trigger | Baked `SOUNDDECK_VERSION` | Matches image tag |
|---------------|---------------------------|-------------------|
| `main` / branch push | `github.run_number` (e.g. `123`) | `:<run_number>` |
| git tag `v*` | tag name (e.g. `v1.2.0`) | `:v1.2.0` |

Operators can still override at runtime via Compose/env.

```bash
SOUNDDECK_VERSION=123          # same as GHCR :123 CI ordinal
SOUNDDECK_VERSION=v1.2.0       # same as release image tag
SOUNDDECK_VERSION=1.0.0+local  # local override
```

---

## URL download / Загрузка по ссылке (SOU-27)

`POST /api/tracks/from-url` downloads the best audio with yt-dlp (`-f bestaudio/best`, no mp3 transcode) and registers `.opus` through the same `SoundManager.add_track` path as a file upload. Opus is stream-copied when a remux is enough; AAC and every other codec are encoded to Opus. Video is not kept. These knobs cap the link; they do not change multipart uploads.

`POST /api/tracks/from-url` скачивает лучшее аудио через yt-dlp (`-f bestaudio/best`, без перекодирования в mp3) и регистрирует `.opus` тем же `SoundManager.add_track`, что и загрузка файла. Opus копируется потоком, если хватает remux; AAC и любой другой кодек кодируются в Opus. Видео не хранится. Эти рычаги ограничивают ссылку; multipart-загрузки они не меняют.

### `SOUNDDECK_URL_MAX_BYTES`

| | |
|--|--|
| **Kind** | Env var (`ENV_URL_MAX_BYTES`) |
| **Default** | `1073741824` (**1 GiB**) |
| **Defined** | `DEFAULT_URL_MAX_BYTES` (`1 * 1024 ** 3`) in `url_download.py`, read by `resolve_url_max_bytes()` |
| **Override** | Env before the request (read per download). Restart not required |

**Parse rules / Правила:** positive integer → byte cap. Missing / empty / `0` / negative / non-integer (including `-1`) → `DEFAULT_URL_MAX_BYTES` (1 GiB). This cap is **never** unlimited. If `SOUNDDECK_MAX_UPLOAD_BYTES` is a positive cap smaller than this, the download uses the smaller value so `add_track` can accept the file.

### `SOUNDDECK_URL_MAX_DURATION_SECONDS`

| | |
|--|--|
| **Kind** | Env var (`ENV_URL_MAX_DURATION_SECONDS`) |
| **Default** | `9000` (**150 minutes**) |
| **Defined** | `DEFAULT_URL_MAX_DURATION_SECONDS` (`150 * 60`) in `url_download.py`, read by `resolve_url_max_duration_seconds()` |
| **Override** | Env before the request. Restart not required |

**Parse rules / Правила:** positive integer, clamped to **1…9000** (150 minutes, `MAX_URL_DURATION_SECONDS`, same as the default — the old 2 hour ceiling was below 150 minutes). Missing / empty / non-integer / non-positive → `DEFAULT_URL_MAX_DURATION_SECONDS` (9000). yt-dlp `--match-filters "duration <=? N"` rejects a known duration over the cap and still allows a missing duration; a post-download probe (when ffprobe is available) rejects audio longer than the cap plus 1 second.

### `SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS`

| | |
|--|--|
| **Kind** | Env var (`ENV_URL_TIMEOUT_SECONDS`) |
| **Default** | `180` |
| **Defined** | `DEFAULT_URL_TIMEOUT_SECONDS` (`180`) in `url_download.py`, read by `resolve_url_timeout_seconds()` |
| **Override** | Env before the request. Restart not required |

**Parse rules / Правила:** positive integer, clamped to **5…600** seconds (`MIN_URL_TIMEOUT_SECONDS`…`MAX_URL_TIMEOUT_SECONDS`). Missing / empty / non-integer / non-positive → `DEFAULT_URL_TIMEOUT_SECONDS` (180). The yt-dlp process is killed on timeout → **408** `download_timeout`.

---

## Quick map / Краткая карта

| Symbol / env | Default | Where | Runtime override | Typical HTTP |
|--------------|---------|-------|------------------|--------------|
| `SOUNDDECK_MAX_UPLOAD_BYTES` | `-1` unlimited | `sound_manager.py` + `app.py` | Env | **413** (Flask) / **400** (SoundManager) |
| `SOUNDDECK_VERSION` | package → git SHA → `unknown` | `version_info.py` + UI/API | Env | `GET /api/settings` → `version` |
| `MIN_UPLOAD_FREE_BYTES` | 1 GiB | `app.py` | — | **507** `insufficient_disk` |
| `ALLOWED_EXTENSIONS` | `.mp3` `.wav` `.flac` `.m4a` `.ogg` `.opus` | `sound_manager.py` | — | **400** |
| `DEFAULT_URL_MAX_BYTES` / `SOUNDDECK_URL_MAX_BYTES` | 1 GiB | `url_download.py` | Env | **400** `download_too_large` |
| `DEFAULT_URL_MAX_DURATION_SECONDS` / `SOUNDDECK_URL_MAX_DURATION_SECONDS` | 9000 (150 min) | `url_download.py` | Env | **400** `duration_exceeded` |
| `DEFAULT_URL_TIMEOUT_SECONDS` / `SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS` | 180 | `url_download.py` | Env | **408** `download_timeout` |
