# SoundDeck REST API

JSON API used by the local Flask UI. **No auth** in v1 — treat bind address as the trust boundary (`FLASK_HOST=127.0.0.1` by default; Docker often uses `0.0.0.0`).

Базовый JSON API локального Flask UI. **Без auth** в v1 — граница доверия = bind (`FLASK_HOST=127.0.0.1` по умолчанию; в Docker часто `0.0.0.0`).

Base URL: `http://127.0.0.1:5000` (or your `FLASK_HOST` / `FLASK_PORT`).

Unless noted, success bodies include `"ok": true`. Errors: `{"ok": false, "error": "..."}` plus optional `code` and extra fields. Many user-facing `error` strings are **Russian** (UI toasts show them as-is).

---

## Tracks

### `GET /api/tracks`

List library tracks. Name search, tag filter, and sort always apply; pagination is optional (SOU-23).

**Query**

| Param | Notes |
|-------|--------|
| `q` | Case-insensitive substring of the **display name**: non-empty `nickname`, otherwise `originalName`. A set nickname is not searched via `originalName`. Tags are not searched. Blank or whitespace → no name filter. |
| `tags` / `tag` | Comma-separated or repeated; **OR**-match any selected tag. Combined with `q` as **AND**. |
| `sort` | `index` (default) \| `name` \| `date` \| `tag` |
| `page` / `limit` | Optional. **Omit both** → full filtered list (UI-compatible). **Either present** → paginate: `page` defaults to **1**, `limit` to **50**, max limit **100**. Name search, tag filter, and sort run **before** the page slice. |

**Response (always)**

- `tracks` — page slice or full list
- `total` — count after name + tag filters, **before** page slice
- `libraryTotal` — track count in the whole library, ignoring `q` / tags (empty library vs no hits)
- `query` — stripped `q` (`""` when omitted or whitespace-only)
- `availableTags` — unique tags from the **full** library (for filter chips)
- `sort`, `filterTags`

**When paginating**, also: `page`, `limit`, `pages` (`0` when the filtered set is empty).

**UI:** the library toolbar search field filters as you type (`q`). An empty field shows the normal list. A miss shows «Ничего не найдено»; an empty library stays «Библиотека пуста» (uses `libraryTotal`, so a query on an empty library is not reported as a failed search). Page size **Все / All** omits `page`/`limit`; **25 / 50 / 100** sends both (never above 100). Search, filter, sort, and page-size changes reset to page **1**. Multi-select / batch actions apply to the **loaded page** only.

**UI:** поле поиска в панели библиотеки фильтрует по мере ввода (`q`). Пустое поле — обычный список. Нет совпадений — «Ничего не найдено»; пустая библиотека остаётся «Библиотека пуста» (`libraryTotal`, чтобы запрос по пустой библиотеке не выглядел как неудачный поиск). Размер **Все** не шлёт `page`/`limit`; **25 / 50 / 100** шлёт оба (не выше 100). Смена поиска, фильтра, сортировки и размера сбрасывает на страницу **1**. Multi-select / batch — только по **загруженной странице**.

```http
GET /api/tracks?sort=name&page=1&limit=50
GET /api/tracks?q=alpha&tag=sfx&sort=name&page=1&limit=25
```

### `GET /api/tracks/suggest-tags` (SOU-34)

Suggest **existing** library tags from a filename and/or nickname (upload helper).

**Query:** `filename`, `nickname` (either may be omitted/empty). Matching is case-insensitive token-based (`_`/`-` etc. as boundaries); multi-word library tags match contiguous token sequences. Response uses library spellings.

```http
GET /api/tracks/suggest-tags?filename=meme_sfx.mp3&nickname=Funny%20SFX
```

```json
{
  "ok": true,
  "suggestedTags": ["sfx", "funny"],
  "filename": "meme_sfx.mp3",
  "nickname": "Funny SFX"
}
```

Advisory only — clients must **not** auto-apply into the tags field or on save without user confirmation.

### `POST /api/tracks`

Multipart upload. Form fields: `file` (required), optional `nickname`, `tags` (comma-separated).

**Guards (before / during save)**

| Condition | HTTP | `code` |
|-----------|------|--------|
| Free space on uploads volume &lt; **1 GiB** | **507** | `insufficient_disk` (+ `disk` snapshot) |
| Same audio bytes already in library (SHA-256 `contentHash`) | **409** | `duplicate_track` (+ `existingTrack`) |
| Body over `SOUNDDECK_MAX_UPLOAD_BYTES` when capped | **413** | (Flask / size check) |
| Disallowed extension | **400** | — |

Success: **201** `{"ok": true, "track": {...}}`.

**Loudness (SOU-55):** when the global `autoLoudness` setting is on (`GET`/`PATCH /api/settings`, default **on**), upload measures FFmpeg loudnorm `input_i` and sets `track.volume` toward the global target LUFS **without re-encoding**. Per-upload multipart `autoLoudness` / `auto_loudness` fields are **ignored**.

### `POST /api/tracks/from-url` (SOU-27)

Download audio from an **http(s)** link (YouTube and other sites yt-dlp supports) and register it the same way as `POST /api/tracks`. This route does **not** accept a local video file.

JSON body:

| Field | Notes |
|-------|--------|
| `url` | Required. `http` or `https` with a host. Other schemes (`file:`, `ftp:`) → **400** `invalid_url` |
| `nickname` | Optional. Empty → title of the extracted file |
| `tags` | Optional. List or comma string (same parser as upload) |

The server downloads the best audio with yt-dlp (`-f bestaudio/best`, `--no-keep-video`) and does not transcode it to mp3. The stored file is always `.opus`. An Opus source is remuxed with stream copy when the container differs. AAC and every other codec are encoded to Opus. Video is dropped. The temporary `uploads/.ytdlp-*` directory is deleted before the response and again on startup. The audio file is then passed through `SoundManager.add_track`.

**Stored the same way as a file upload:** SQLite library row (`originalName` is the extracted title plus `.opus`, `nickname` is the form value or that title, `tags`, `volume`, `contentHash`) and one file `data/uploads/<uuid>.opus`. SHA-256 duplicate detection, global `autoLoudness`, and the 1 GiB disk guard all apply. The video file is not kept.

| Condition | HTTP | `code` |
|-----------|------|--------|
| Free space on uploads volume &lt; **1 GiB** | **507** | `insufficient_disk` |
| Same audio bytes already in the library | **409** | `duplicate_track` |
| URL missing / not http(s) | **400** | `invalid_url` |
| Known duration over the cap, or probed duration over the cap | **400** | `duration_exceeded` |
| Download or extracted file over the byte cap | **400** | `download_too_large` |
| Site error (yt-dlp failed) | **400** | `download_failed` |
| Page has no audio | **400** | `no_audio` |
| yt-dlp ran longer than the timeout | **408** | `download_timeout` |
| FFmpeg/ffprobe missing, or yt-dlp not installed | **503** | `extractor_unavailable` / `downloader_unavailable` |

`error` is Russian (the UI toast shows it as-is). Caps and env knobs: [`CONSTANTS.md`](CONSTANTS.md) (`SOUNDDECK_URL_MAX_BYTES`, `SOUNDDECK_URL_MAX_DURATION_SECONDS`, `SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS`). When `SOUNDDECK_MAX_UPLOAD_BYTES` is a positive cap, the link download uses the smaller of that cap and the URL cap.

Success: **201** `{"ok": true, "track": {...}}` — same `track` object as `POST /api/tracks`.

### `POST /api/tracks/bulk-tags` (SOU-33)

Bulk add or replace tags on many library tracks (multi-select).

JSON body:

| Field | Notes |
|-------|--------|
| `trackIds` / `track_ids` | Required; list or comma string (de-duped, order preserved) |
| `tags` | Required key; list or comma string (may be **empty** for `replace` → clear) |
| `mode` | `add` (case-insensitive union) or `replace` (**default**; set exact list) |

Missing id → **404** with **no writes**. Success: `{ "ok": true, "tracks": [...], "mode": "add"|"replace" }` (tracks in request order).

### `PATCH /api/tracks/<track_id>`

JSON body may include `nickname` and/or `tags` (list or comma string) and/or `volume` (`0.0`–`2.0`).

### `DELETE /api/tracks/<track_id>`

Removes DB row + file; releases Discord playback if that track is now-playing.

---

## Disk (SOU-22)

### `GET /api/disk`

Free/total space for the **uploads** volume (`shutil.disk_usage` on `SOUNDDECK_UPLOAD_DIR` / `data/uploads`).

```json
{
  "ok": true,
  "disk": {
    "path": "...",
    "freeBytes": 0,
    "totalBytes": 0,
    "usedBytes": 0,
    "minFreeBytes": 1073741824,
    "uploadAllowed": true
  }
}
```

`uploadAllowed` is `false` when `freeBytes < minFreeBytes` (1 GiB) — same guard as `POST /api/tracks`.

---

## Settings

### `GET /api/settings`

Returns global settings plus top-level **`version`** (SOU-68) — the same build string shown in the UI footer (`SOUNDDECK_VERSION` env, else package/git, else `unknown`):

```json
{
  "ok": true,
  "settings": {
    "targetLufs": -16.0,
    "backgroundRotateSeconds": 45,
    "autoFillQueue": false,
    "autoFillTags": [],
    "autoLoudness": true
  },
  "version": "1.0.0"
}
```

`autoLoudness` (SOU-55) is a **global** SQLite toggle (default **on**). It applies to every new upload; it is not per-track metadata and not a multipart form field on `POST /api/tracks`.

### `PATCH /api/settings`

JSON; at least one of:

| Field | Notes |
|-------|--------|
| `targetLufs` / `target_lufs` | Clamp **−50…0** (default **−16**). Does **not** recompute existing volumes |
| `backgroundRotateSeconds` / `background_rotate_seconds` | Clamp **5…600** (default **45**) |
| `autoFillQueue` / `auto_fill_queue` | Bool; **autoplay** — when pending is empty, start the next library track in **now-playing** (does not enqueue to pending) |
| `autoFillTags` / `auto_fill_tags` | Tag list / comma string (OR filter for autoplay; empty = full library) |
| `autoLoudness` / `auto_loudness` | Bool (or `1`/`true`/`yes`/`on` vs `0`/`false`/`no`/`off`). Global for **new** uploads; invalid value → **400** |

Enabling autoplay (or changing tags while on) wakes idle playback. Response may include **`autoFillEnqueued`**: `1` if a matching track is available to start (pending left empty), else `0` (compat key name; does not mean a pending enqueue).

### `POST /api/settings/recompute-volumes`

Batch-recompute library track volumes toward current target LUFS.

---

## Queue (related)

| Method | Path | Notes |
|--------|------|--------|
| `GET` | `/api/queue` | Snapshot: `pending`, `nowPlaying`, progress fields |
| `POST` | `/api/queue` | `{ "trackId": "..." }` — enqueue one; pending cap **15** → **409** `queue_full` |
| `POST` | `/api/queue/batch` | **SOU-33** — see below |
| `POST` | `/api/queue/random` | Optional tag filter (same OR semantics as tracks list) |
| `POST` | `/api/queue/<item_id>/move` | `{ "toIndex": N }` or `{ "direction": "up"\|"down" }` |
| `DELETE` | `/api/queue/<item_id>` | Remove pending item |
| `POST` | `/api/queue/clear` | Clear pending (not now-playing) |
| `POST` | `/api/queue/skip` \| `/api/queue/stop` | Skip / stop (+ stop clears queue) |

In-memory only — cleared on process restart.

### `POST /api/queue/batch` (SOU-33)

Enqueue many library tracks **in order** (multi-select).

JSON: `{ "trackIds": ["...", ...] }` (also `track_ids`; list or comma string). Resolves **all** ids first — missing → **404**, nothing enqueued. Then fills pending until the cap (**15**); partial fill is OK.

| Outcome | HTTP | Notes |
|---------|------|--------|
| At least one enqueued | **201** | `items`, `enqueued`, `requested`, `skippedDueToCap`, plus queue snapshot |
| Already full (zero added) | **409** | Same `queue_full` payload as single enqueue |
| Unknown track id | **404** | Fail-closed before any enqueue |

One queue notify for the whole batch (Discord pump does not wake N times).

---

## Discord

| Method | Path | Notes |
|--------|------|--------|
| `GET` | `/api/discord/status` | Bot status + queue snapshot; includes `selfDeaf` |
| `GET` | `/api/discord/guilds` | Guilds / voice channels visible to the bot |
| `POST` | `/api/discord/join` | `{ guildId, channelId }` or `.env` defaults |
| `POST` | `/api/discord/leave` | Leave VC |
| `POST` | `/api/discord/self-deaf` | **SOU-28** — see below |
| `POST` | `/api/discord/skip` \| `/stop` | Aliases of queue skip/stop |

### `POST /api/discord/self-deaf` (SOU-28)

Toggle **self-deaf only** (bot still plays; never self-mute). Default preferred state is **on** (in-memory; not SQLite).

```json
{ "selfDeaf": true }
```

Also accepts `self_deaf`. Response includes updated `discord` status (`selfDeaf` field) and queue snapshot.

---

## System restart (SOU-24)

### `POST /api/system/restart`

Schedules process exit **75** so a watchdog / Compose policy can relaunch. Body unused.

| Condition | HTTP | `code` |
|-----------|------|--------|
| Armed (`SOUNDDECK_WATCHDOG=1`) + ACL ok | **200** | — (`restarting`, `queueClearedOnRestart`, EN/RU messages) then delayed exit |
| Non-loopback client while bound to loopback | **403** | `restart_forbidden` |
| Watchdog not armed (bare `python app.py`) | **503** | `restart_unavailable` |

ACL uses `request.remote_addr` only (no `X-Forwarded-For` trust). On `FLASK_HOST=0.0.0.0` (Docker), any API client may restart — same trust as the rest of the unauthenticated API.

Prefer `python scripts/run_watchdog.py` or Compose (`SOUNDDECK_WATCHDOG=1` + `restart: unless-stopped`). Queue / nowPlaying always clear; SQLite + registered uploads survive. On start, orphan audio files in `uploads/` with no DB row are deleted.

---

## Upload limits (SOU-53)

| Limit | Default | Control |
|-------|---------|---------|
| Max upload / request body | **unlimited** (`-1`) | Env `SOUNDDECK_MAX_UPLOAD_BYTES` (bytes). Positive = cap (e.g. `52428800` = 50 MiB). Sets Flask `MAX_CONTENT_LENGTH` + SoundManager check. Empty / invalid / `0` / other negatives → unlimited |
| Formats | `.mp3` `.wav` `.flac` `.m4a` `.ogg` `.opus` | `ALLOWED_EXTENSIONS` |
| Free disk before upload | ≥ **1 GiB** | Fixed `MIN_UPLOAD_FREE_BYTES` → `507` `insufficient_disk` |
| Duplicate audio | SHA-256 | `409` `duplicate_track` |
| Link download (yt-dlp best audio) | **150 min**, **1 GiB**, **180 s** | `POST /api/tracks/from-url`. Always `.opus` (Opus stream copy when possible; AAC and every other codec are encoded). Video is not kept. Env: `SOUNDDECK_URL_MAX_DURATION_SECONDS`, `SOUNDDECK_URL_MAX_BYTES`, `SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS`. A positive `SOUNDDECK_MAX_UPLOAD_BYTES` can only shrink the byte cap |
| Pending queue | **15** | `409` `queue_full` |

See also README **Hard limits** and [`docs/CONSTANTS.md`](CONSTANTS.md) (symbol / env / HTTP notes).

---

## Other routes

| Method | Path | Notes |
|--------|------|--------|
| `GET` | `/` | Soundboard HTML |
| `GET` | `/api/backgrounds` | List rotating background filenames |
| `GET` | `/media/<filename>` | Served upload audio |
| `GET` | `/backgrounds/<filename>` | Background image bytes |
