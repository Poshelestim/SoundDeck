"""Sound library: SQLite metadata + audio files under data/uploads/ (default).
RU: Библиотека звуков: метаданные в SQLite + аудиофайлы в data/uploads/ (по умолчанию).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger("sounddeck.sounds")

# Split filename/nickname (and multi-word tags) into alphanumeric tokens for suggest-tags.
# RU: Режет имя файла/никнейм (и многословные теги) на буквенно-цифровые токены для suggest-tags.
_TAG_TOKEN_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+", re.UNICODE)

ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus"}
# Sentinel / default: -1 → no size cap (Flask MAX_CONTENT_LENGTH=None).
# Set SOUNDDECK_MAX_UPLOAD_BYTES to a positive byte count to enforce a cap (e.g. 50 MiB).
# RU: Сентинел / default: -1 → без лимита (Flask MAX_CONTENT_LENGTH=None).
# Положительное значение SOUNDDECK_MAX_UPLOAD_BYTES — потолок в байтах (напр. 50 МиБ).
UNLIMITED_MAX_UPLOAD_BYTES = -1
DEFAULT_MAX_UPLOAD_BYTES = UNLIMITED_MAX_UPLOAD_BYTES
# Optional documented example cap (not the runtime default).
# RU: Пример опционального потолка (не runtime default).
EXAMPLE_MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ENV_MAX_UPLOAD_BYTES = "SOUNDDECK_MAX_UPLOAD_BYTES"
# Backward-compatible alias: documented default (not the live env-resolved value).
# RU: Совместимый алиас: задокументированный default (не live значение из env).
MAX_UPLOAD_BYTES = DEFAULT_MAX_UPLOAD_BYTES
# Uniqueness: SHA-256 of file bytes (stored filename is UUID — original name alone is weak).
# RU: Уникальность: SHA-256 байтов файла (filename в БД — UUID; одно original_name слабо).
HASH_CHUNK_BYTES = 1024 * 1024
# User-facing reject copy (UI toasts API `error` as-is; product UI is RU).
# EN equivalent: "This track is already in the library".
# RU: Текст отказа для пользователя (тост показывает `error` как есть; UI на RU).
# EN-эквивалент: "This track is already in the library".
DUPLICATE_TRACK_ERROR_RU = "Такой трек уже есть в библиотеке"
DUPLICATE_TRACK_CODE = "duplicate_track"
# Per-track playback gain: 1.0 = 100%, up to 2.0 (200%) for quiet clips.
# RU: Громкость трека: 1.0 = 100%, до 2.0 (200%) для тихих клипов.
DEFAULT_TRACK_VOLUME = 1.0
MIN_TRACK_VOLUME = 0.0
MAX_TRACK_VOLUME = 2.0
# Settings keys persisted in the same SQLite file as tracks.
# RU: Ключи настроек в том же файле SQLite, что и tracks.
SETTING_TARGET_LUFS = "target_lufs"
SETTING_BACKGROUND_ROTATE_SECONDS = "background_rotate_seconds"
# Autoplay: next track → now-playing when pending empty (SOU-69); off by default.
# RU: Автозаполнение пустой pending-очереди при простое (SOU-32); по умолчанию выкл.
SETTING_AUTO_FILL_QUEUE = "auto_fill_queue"
SETTING_AUTO_FILL_TAGS = "auto_fill_tags"
# Global upload auto-loudness (SOU-55); not per-track / not per-upload form.
# RU: Глобальная авторегулировка при загрузке (SOU-55); не per-track / не form на загрузке.
SETTING_AUTO_LOUDNESS = "auto_loudness"
# Default / clamp for UI background rotation interval (seconds).
# RU: Значение по умолчанию / clamp интервала смены фонов UI (секунды).
DEFAULT_BACKGROUND_ROTATE_SECONDS = 45
MIN_BACKGROUND_ROTATE_SECONDS = 5
MAX_BACKGROUND_ROTATE_SECONDS = 600
# Auto-fill defaults: disabled; empty tags = full library (same as random enqueue).
# RU: Дефолты автозаполнения: выкл; пустые теги = вся библиотека (как random enqueue).
DEFAULT_AUTO_FILL_QUEUE = False
# Auto-loudness on upload defaults ON — meme/sfx packs vary wildly in level.
# RU: Авторегулировка при загрузке по умолчанию ВКЛ — громкость мемов/sfx сильно гуляет.
DEFAULT_AUTO_LOUDNESS = True


def resolve_max_upload_bytes(raw: str | None = None) -> int:
    """Parse ``SOUNDDECK_MAX_UPLOAD_BYTES`` (bytes); default unlimited (``-1``).
    RU: Парсит ``SOUNDDECK_MAX_UPLOAD_BYTES`` (байты); default — без лимита (``-1``).

    Used by Flask ``MAX_CONTENT_LENGTH`` and ``SoundManager`` size checks so both
    share one knob. Missing / empty / ``-1`` → unlimited. Positive → cap in bytes.
    Non-integer / ``0`` / other negatives → default unlimited (warning on bad
    explicit values).
    RU: Flask ``MAX_CONTENT_LENGTH`` и проверка размера в ``SoundManager`` делят
    один рычаг. Нет / пусто / ``-1`` → без лимита. Положительное → потолок в байтах.
    Не int / ``0`` / другие отрицательные → default unlimited (warning при мусоре).
    """
    if raw is None:
        raw = os.getenv(ENV_MAX_UPLOAD_BYTES)
    if raw is None:
        return DEFAULT_MAX_UPLOAD_BYTES
    text = str(raw).strip()
    if not text:
        return DEFAULT_MAX_UPLOAD_BYTES
    try:
        value = int(text, 10)
    except ValueError:
        logger.warning(
            "Invalid %s=%r; using default unlimited (%s)",
            ENV_MAX_UPLOAD_BYTES,
            raw,
            UNLIMITED_MAX_UPLOAD_BYTES,
        )
        return DEFAULT_MAX_UPLOAD_BYTES
    if value == UNLIMITED_MAX_UPLOAD_BYTES:
        return UNLIMITED_MAX_UPLOAD_BYTES
    if value <= 0:
        logger.warning(
            "Non-positive %s=%r; using default unlimited (%s)",
            ENV_MAX_UPLOAD_BYTES,
            raw,
            UNLIMITED_MAX_UPLOAD_BYTES,
        )
        return DEFAULT_MAX_UPLOAD_BYTES
    return value


def is_upload_unlimited(max_bytes: int) -> bool:
    """True when upload size checks / Flask body cap should be disabled.
    RU: True, когда проверку размера / лимит тела Flask нужно отключить.
    """
    return int(max_bytes) == UNLIMITED_MAX_UPLOAD_BYTES


def format_max_upload_error(max_bytes: int) -> str:
    """English API error for oversize uploads (UI toasts may show this as-is).
    RU: EN-ошибка API для слишком большого файла (тост UI может показать как есть).
    """
    # Prefer a clean MiB label when the limit is an exact multiple of 1 MiB.
    # RU: Чистая подпись в МиБ, если лимит кратен 1 МиБ.
    mib = 1024 * 1024
    if max_bytes % mib == 0:
        return f"File too large (max {max_bytes // mib} MB)"
    return f"File too large (max {max_bytes} bytes)"


class SoundManagerError(Exception):
    """Domain error with an HTTP-friendly message.
    RU: Доменная ошибка с сообщением, удобным для HTTP-ответа.
    """

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        *,
        code: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Store message, suggested HTTP status, optional machine code + extra JSON fields.
        RU: Сохраняет сообщение, HTTP-статус, опциональный machine-code и extra для JSON.
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.extra = dict(extra or {})


class SoundManager:
    """CRUD for local audio tracks (DB row + file on disk).
    RU: CRUD локальных аудио-треков (строка в БД + файл на диске).
    """

    def __init__(
        self,
        upload_dir: str | Path = "data/uploads",
        db_path: str | Path = "data/sounddeck.db",
        max_upload_bytes: int | None = None,
    ) -> None:
        """Open (or create) the upload dir and SQLite schema.
        RU: Открывает (или создаёт) каталог загрузок и схему SQLite.

        Creates ``upload_dir`` and the parent directory of ``db_path`` so Docker
        volume mounts like ``/data/sounddeck.db`` work when ``/data`` is empty.
        On open, removes orphan audio files in ``upload_dir`` with no DB row
        (e.g. left by a hard kill mid-upload during restart — SOU-24).
        ``max_upload_bytes`` defaults to ``resolve_max_upload_bytes()`` (env
        ``SOUNDDECK_MAX_UPLOAD_BYTES``, else ``-1`` unlimited).
        RU: Создаёт ``upload_dir`` и родительский каталог ``db_path``, чтобы
        Docker volume вроде ``/data/sounddeck.db`` работал при пустом ``/data``.
        При открытии удаляет сиротские аудиофайлы в ``upload_dir`` без строки БД
        (напр. после hard kill mid-upload при restart — SOU-24).
        ``max_upload_bytes`` по умолчанию — ``resolve_max_upload_bytes()`` (env
        ``SOUNDDECK_MAX_UPLOAD_BYTES``, иначе ``-1`` без лимита).
        """
        self.upload_dir = Path(upload_dir)
        self.db_path = Path(db_path)
        self.max_upload_bytes = (
            int(max_upload_bytes)
            if max_upload_bytes is not None
            else resolve_max_upload_bytes()
        )
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_db_parent()
        self._init_db()
        # Scrub orphans after schema is ready so SELECT filenames is valid.
        # RU: Чистим сирот после готовности схемы, чтобы SELECT filenames был валиден.
        self.cleanup_orphan_uploads()

    def cleanup_orphan_uploads(self) -> list[str]:
        """Delete ``upload_dir`` audio files that have no ``tracks.filename`` row.
        RU: Удаляет аудиофайлы в ``upload_dir``, для которых нет строки ``tracks.filename``.

        Only considers ``ALLOWED_EXTENSIONS`` (``.mp3`` / ``.wav`` / ``.flac`` /
        ``.m4a`` / ``.ogg`` / ``.opus``); directories, non-audio junk (e.g. ``.gitkeep``,
        ``README``), and files still referenced by SQLite are left alone. Safe to
        call repeatedly (idempotent). Typical cause: ``os._exit`` during
        ``add_track`` after ``save`` but before the INSERT commits — restart then
        opens SoundManager and scrubs the orphan. Returns the list of deleted
        basenames (empty when nothing to do).
        RU: Только ``ALLOWED_EXTENSIONS`` (``.mp3`` / ``.wav`` / ``.flac`` /
        ``.m4a`` / ``.ogg`` / ``.opus``);
        каталоги, не-аудио (напр. ``.gitkeep``, ``README``) и файлы со строкой в
        SQLite не трогаем. Можно вызывать повторно (идемпотентно). Типичная причина:
        ``os._exit`` во время ``add_track`` после ``save``, но до commit INSERT —
        при старте SoundManager подчищает сироту. Возвращает список удалённых
        имён (пустой, если нечего делать).
        """
        if not self.upload_dir.is_dir():
            return []
        with self._connect() as conn:
            rows = conn.execute("SELECT filename FROM tracks").fetchall()
        known = {str(row["filename"]) for row in rows}
        deleted: list[str] = []
        for path in self.upload_dir.iterdir():
            if not path.is_file():
                continue
            if path.suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            if path.name in known:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                # Best-effort: log and continue so startup is not blocked.
                # RU: Best-effort: логируем и идём дальше, чтобы старт не блокировался.
                logger.warning(
                    "orphan upload cleanup: could not delete %s: %s",
                    path,
                    exc,
                )
                continue
            deleted.append(path.name)
            logger.info("orphan upload cleanup: deleted %s", path.name)
        return deleted

    def _ensure_db_parent(self) -> None:
        """Create the DB parent dir; fail clearly if ``db_path`` is a directory.
        RU: Создаёт родительский каталог БД; ясно падает, если ``db_path`` — каталог.

        Docker bind-mounts a missing host *file* as an empty *directory* at the
        container path — SQLite then raises ``unable to open database file``.
        RU: Docker монтирует отсутствующий host-*файл* как пустой *каталог* в
        контейнере — тогда SQLite даёт ``unable to open database file``.
        """
        if self.db_path.exists() and self.db_path.is_dir():
            raise SoundManagerError(
                f"SQLite path is a directory (not a file): {self.db_path}. "
                "If you bind-mounted a missing host file, Docker created a "
                "directory there — touch the host file first, or mount a data "
                "directory and set the DB file inside it.",
                500,
            )
        parent = self.db_path.parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection with Row factory.
        RU: Открывает соединение SQLite с фабрикой Row.
        """
        # Re-ensure parent in case the path was remounted after init (Docker).
        # RU: Повторно гарантируем parent на случай remount после init (Docker).
        self._ensure_db_parent()
        try:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
        except sqlite3.OperationalError as exc:
            raise SoundManagerError(
                f"Unable to open SQLite database at {self.db_path}: {exc}. "
                "Ensure the parent directory exists and is writable, and that "
                "the path is a file (not a bind-mounted directory).",
                500,
            ) from exc
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Create tracks/settings tables; migrate volume + content_hash on older DBs.
        RU: Создаёт таблицы tracks/settings; мигрирует volume + content_hash на старых БД.
        """
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    id TEXT PRIMARY KEY,
                    idx INTEGER NOT NULL UNIQUE,
                    filename TEXT NOT NULL UNIQUE,
                    original_name TEXT NOT NULL,
                    nickname TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '[]',
                    volume REAL NOT NULL DEFAULT 1.0,
                    content_hash TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            # Existing installs created tracks without volume — add it safely.
            # RU: Старые установки создали tracks без volume — добавляем безопасно.
            self._ensure_volume_column(conn)
            # Content-hash uniqueness for duplicate upload detection (SOU-51).
            # RU: Уникальность по content-hash для детекта дублей при загрузке (SOU-51).
            self._ensure_content_hash_column(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.commit()
        # Hash existing on-disk files so re-uploads of old library audio are caught.
        # RU: Хешируем существующие файлы на диске, чтобы ловить повторную загрузку старых.
        self._backfill_content_hashes()

    def _ensure_volume_column(self, conn: sqlite3.Connection) -> None:
        """ALTER TABLE ADD volume when upgrading a pre-volume SQLite schema.
        RU: ALTER TABLE ADD volume при апгрейде схемы SQLite без volume.

        Idempotent: no-op when the column already exists (new installs / re-open).
        Existing rows receive SQLite DEFAULT 1.0 (100% gain).
        RU: Идемпотентно: no-op, если колонка уже есть (новые установки / повторный open).
        Существующие строки получают SQLite DEFAULT 1.0 (100% gain).
        """
        cols = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info(tracks)").fetchall()
        }
        if "volume" not in cols:
            conn.execute(
                "ALTER TABLE tracks ADD COLUMN volume REAL NOT NULL DEFAULT 1.0"
            )

    def _ensure_content_hash_column(self, conn: sqlite3.Connection) -> None:
        """ALTER TABLE ADD content_hash + unique index when upgrading older DBs.
        RU: ALTER TABLE ADD content_hash + уникальный индекс при апгрейде старых БД.

        Idempotent. Multiple NULLs are allowed by SQLite UNIQUE until backfill runs.
        RU: Идемпотентно. Несколько NULL допустимы в UNIQUE SQLite до backfill.
        """
        cols = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info(tracks)").fetchall()
        }
        if "content_hash" not in cols:
            conn.execute("ALTER TABLE tracks ADD COLUMN content_hash TEXT")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_content_hash
            ON tracks(content_hash)
            WHERE content_hash IS NOT NULL
            """
        )

    def _backfill_content_hashes(self) -> None:
        """Compute SHA-256 for library rows missing content_hash when the file exists.
        RU: Считает SHA-256 для строк без content_hash, если файл на диске есть.

        Skips rows whose file is missing; leaves hash NULL so a later upload of
        that audio can still be stored (orphan metadata is not treated as a hit).
        RU: Пропускает строки без файла; hash остаётся NULL — поздняя загрузка
        того же аудио всё ещё сохранится (осиротевшие метаданные не считаем hit).
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, filename FROM tracks
                WHERE content_hash IS NULL OR TRIM(content_hash) = ''
                """
            ).fetchall()
            for row in rows:
                path = self.upload_dir / row["filename"]
                if not path.is_file():
                    continue
                digest = self._hash_file_path(path)
                # Ignore unique conflicts if two legacy files somehow match.
                # RU: Игнорируем unique-конфликт, если два legacy-файла вдруг совпали.
                try:
                    conn.execute(
                        "UPDATE tracks SET content_hash = ? WHERE id = ?",
                        (digest, row["id"]),
                    )
                except sqlite3.IntegrityError:
                    continue
            conn.commit()

    @staticmethod
    def _hash_file_path(path: Path) -> str:
        """SHA-256 hex digest of a file on disk (chunked read).
        RU: SHA-256 hex-дайджест файла на диске (чтение чанками).
        """
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(HASH_CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _hash_file_storage(file_storage) -> str:
        """SHA-256 hex digest of an upload stream; rewinds the stream afterward.
        RU: SHA-256 hex-дайджест потока загрузки; после — rewind потока.
        """
        digest = hashlib.sha256()
        stream = file_storage.stream
        stream.seek(0)
        while True:
            chunk = stream.read(HASH_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
        stream.seek(0)
        return digest.hexdigest()

    def find_track_by_content_hash(self, content_hash: str) -> dict[str, Any] | None:
        """Return the existing track for a content hash, or None.
        RU: Возвращает существующий трек по content-hash или None.
        """
        digest = (content_hash or "").strip().lower()
        if not digest:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tracks WHERE content_hash = ?",
                (digest,),
            ).fetchone()
        return self._row_to_track(row) if row else None

    @staticmethod
    def duplicate_track_message(existing: dict[str, Any]) -> str:
        """Build the RU user-facing duplicate message, including display name when known.
        RU: Собирает RU-сообщение о дубле с отображаемым именем, если оно известно.
        """
        label = (
            str(existing.get("nickname") or existing.get("title") or "").strip()
            or str(existing.get("originalName") or "").strip()
        )
        if label:
            return f"{DUPLICATE_TRACK_ERROR_RU}: «{label}»"
        return DUPLICATE_TRACK_ERROR_RU

    @staticmethod
    def clamp_volume(raw: Any) -> float:
        """Parse and clamp track volume into [0.0, 2.0] (0–200%).
        RU: Парсит и ограничивает громкость трека в [0.0, 2.0] (0–200%).

        Shared by update_volume, loudness.suggest_volume_for_file, and API PATCH.
        RU: Общий хелпер для update_volume, loudness.suggest_volume_for_file и API PATCH.
        """
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise SoundManagerError("volume must be a number", 400) from exc
        # NaN is rejected (not clamped) so bad clients get a clear 400.
        # RU: NaN отклоняем (не clamp), чтобы клиент получил понятный 400.
        if value != value:
            raise SoundManagerError("volume must be a number", 400)
        return max(MIN_TRACK_VOLUME, min(MAX_TRACK_VOLUME, value))

    def _next_index(self, conn: sqlite3.Connection) -> int:
        """Allocate the next monotonic library index.
        RU: Выдаёт следующий монотонный индекс библиотеки.
        """
        row = conn.execute("SELECT COALESCE(MAX(idx), 0) + 1 AS next_idx FROM tracks").fetchone()
        return int(row["next_idx"])

    def _row_to_track(self, row: sqlite3.Row) -> dict[str, Any]:
        """Convert a DB row into the API track dict.
        RU: Преобразует строку БД в словарь трека для API.
        """
        tags = json.loads(row["tags"] or "[]")
        # Older rows / defensive default before migration — treat missing as 100%.
        # RU: Старые строки / защита до миграции — отсутствие volume = 100%.
        try:
            volume = float(row["volume"])
        except (KeyError, IndexError, TypeError, ValueError):
            volume = DEFAULT_TRACK_VOLUME
        # created_at may be missing on very old rows; expose ISO-ish string or None.
        # RU: created_at может отсутствовать на очень старых строках; отдаём ISO-строку или None.
        try:
            created_at = row["created_at"]
        except (KeyError, IndexError):
            created_at = None
        try:
            content_hash = row["content_hash"]
        except (KeyError, IndexError):
            content_hash = None
        return {
            "id": row["id"],
            "index": row["idx"],
            "originalName": row["original_name"],
            "nickname": row["nickname"],
            "tags": tags,
            "volume": volume,
            "filename": row["filename"],
            "title": row["nickname"],
            "url": f"/media/{row['filename']}",
            "path": str(self.upload_dir / row["filename"]),
            "createdAt": created_at,
            # SHA-256 of audio bytes; used for duplicate upload detection.
            # RU: SHA-256 байтов аудио; для детекта дублей при загрузке.
            "contentHash": content_hash,
        }

    # Allowed sort keys for list_tracks / GET /api/tracks?sort=
    # RU: Допустимые ключи сортировки для list_tracks / GET /api/tracks?sort=
    SORT_INDEX = "index"
    SORT_NAME = "name"
    SORT_DATE = "date"
    SORT_TAG = "tag"
    ALLOWED_SORTS = frozenset({SORT_INDEX, SORT_NAME, SORT_DATE, SORT_TAG})

    def list_all_tags(self) -> list[str]:
        """Return unique tags across the library, sorted case-insensitively.
        RU: Уникальные теги библиотеки, отсортированные без учёта регистра.

        Reads raw tag JSON from SQLite (ignores list filter/sort) so the UI can
        still show every chip while a tag filter is active.
        RU: Читает сырой JSON тегов из SQLite (без list filter/sort), чтобы UI
        показывал все чипы даже при активном фильтре тегов.
        """
        seen: dict[str, str] = {}
        with self._connect() as conn:
            rows = conn.execute("SELECT tags FROM tracks").fetchall()
        for row in rows:
            try:
                tags = json.loads(row["tags"] or "[]")
            except (TypeError, json.JSONDecodeError):
                tags = []
            if not isinstance(tags, list):
                continue
            for tag in tags:
                text = str(tag).strip()
                key = text.casefold()
                if key and key not in seen:
                    seen[key] = text
        return sorted(seen.values(), key=lambda t: t.casefold())

    def count_tracks(self) -> int:
        """Return the library size, ignoring list filters and pagination.
        RU: Размер библиотеки без фильтров списка и пагинации.
        """
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM tracks").fetchone()
        return int(row["n"]) if row is not None else 0

    @staticmethod
    def track_display_name(track: dict[str, Any]) -> str:
        """Visible library name: non-empty nickname, otherwise originalName.
        RU: Отображаемое имя: непустой nickname, иначе originalName.
        """
        nickname = str(track.get("nickname") or "").strip()
        if nickname:
            return nickname
        return str(track.get("originalName") or "").strip()

    @staticmethod
    def _tokenize_for_tag_match(*parts: str | None) -> str:
        """Join filename stem / nickname parts into a space-separated token string.
        RU: Склеивает stem файла / никнейм в строку токенов через пробел.

        Non-alphanumeric separators become spaces so `loud_sfx-meme.mp3` and tag
        `sfx` share the same token boundary model.
        RU: Небуквенно-цифровые разделители → пробелы, чтобы `loud_sfx-meme.mp3`
        и тег `sfx` совпадали по границам токенов.
        """
        chunks: list[str] = []
        for part in parts:
            if part is None:
                continue
            text = str(part).strip()
            if not text:
                continue
            tokens = _TAG_TOKEN_RE.findall(text.casefold())
            if tokens:
                chunks.extend(tokens)
        return " ".join(chunks)

    def suggest_tags(
        self,
        *,
        filename: str | None = None,
        nickname: str | None = None,
    ) -> list[str]:
        """Suggest existing library tags matching filename and/or nickname.
        RU: Предлагает существующие теги библиотеки по совпадению с именем файла и/или никнеймом.

        Case-insensitive token match against the filename stem and nickname
        (e.g. tag `sfx` matches `loud_sfx.mp3`). Multi-word tags match a
        contiguous token sequence. Returns canonical library spellings; never
        invents new tags. Callers must let the user confirm before save.
        RU: Сопоставление без учёта регистра по stem файла и никнейму
        (например тег `sfx` → `loud_sfx.mp3`). Многословные теги — непрерывная
        последовательность токенов. Возвращает каноническое написание из
        библиотеки; новые теги не придумывает. Перед сохранением пользователь
        должен подтвердить.
        """
        available = self.list_all_tags()
        if not available:
            return []

        stem: str | None = None
        if filename is not None and str(filename).strip():
            # Use stem only — extension is never a tag signal.
            # RU: Только stem — расширение никогда не сигнал для тега.
            stem = Path(str(filename).strip()).stem

        hay = self._tokenize_for_tag_match(stem, nickname)
        if not hay:
            return []

        # Pad with spaces so multi-token needles match with boundaries.
        # RU: Пробелы по краям, чтобы многотокенные иглы совпадали по границам.
        hay_padded = f" {hay} "
        suggested: list[str] = []
        for tag in available:
            needle = self._tokenize_for_tag_match(tag)
            if not needle:
                continue
            if f" {needle} " in hay_padded:
                suggested.append(tag)
        return suggested

    def list_tracks(
        self,
        *,
        tags: list[str] | None = None,
        sort: str = SORT_INDEX,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return tracks, optionally filtered by tags and name, then sorted.

        Tag filter: OR — a track matches if it has any of the selected tags
        (empty/missing tags → no tag filter). Name query: case-insensitive
        substring of the display name (nickname, otherwise originalName).
        Blank/whitespace query → no name filter. Sort: index (default), name,
        date (newest first), tag (first tag A–Z, then name). Tag filter and
        name query both apply before sort.

        RU: Возвращает треки с опциональным фильтром по тегам и имени, затем сортирует.
        Фильтр тегов: ИЛИ — трек подходит, если есть любой из выбранных тегов
        (пустые/нет тегов → без фильтра тегов). Запрос по имени: подстрока без
        учёта регистра в отображаемом имени (nickname, иначе originalName).
        Пустой запрос → без фильтра имени. Сортировка: index (по умолчанию),
        name, date (сначала новые), tag (первый тег A–Z, затем имя). Фильтр
        тегов и запрос по имени применяются до сортировки.
        """
        sort_key = (sort or self.SORT_INDEX).strip().lower()
        if sort_key not in self.ALLOWED_SORTS:
            raise SoundManagerError(
                f"Invalid sort. Allowed: {', '.join(sorted(self.ALLOWED_SORTS))}",
                400,
            )

        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tracks ORDER BY idx ASC").fetchall()
        tracks = [self._row_to_track(row) for row in rows]

        wanted = [str(t).strip() for t in (tags or []) if str(t).strip()]
        if wanted:
            wanted_fold = {t.casefold() for t in wanted}

            def _matches(track: dict[str, Any]) -> bool:
                track_tags = {str(t).casefold() for t in (track.get("tags") or [])}
                return bool(track_tags & wanted_fold)

            tracks = [t for t in tracks if _matches(t)]

        # Display name only — a set nickname hides originalName from search.
        # RU: Только отображаемое имя — заданный nickname скрывает originalName от поиска.
        needle = str(query or "").strip().casefold()
        if needle:
            tracks = [
                track
                for track in tracks
                if needle in self.track_display_name(track).casefold()
            ]

        if sort_key == self.SORT_NAME:
            tracks.sort(key=lambda t: (str(t.get("nickname") or "").casefold(), t.get("index") or 0))
        elif sort_key == self.SORT_DATE:
            # Newest first: non-empty createdAt DESC, then higher index; missing dates last.
            # RU: Сначала новые: непустой createdAt DESC, затем больший index; без даты — в конец.
            tracks.sort(
                key=lambda t: (
                    1 if t.get("createdAt") else 0,
                    str(t.get("createdAt") or ""),
                    t.get("index") or 0,
                ),
                reverse=True,
            )
        elif sort_key == self.SORT_TAG:
            tracks.sort(
                key=lambda t: (
                    (t.get("tags") or [""])[0].casefold() if t.get("tags") else "\uffff",
                    str(t.get("nickname") or "").casefold(),
                    t.get("index") or 0,
                )
            )
        else:
            tracks.sort(key=lambda t: t.get("index") or 0)

        return tracks

    def get_track(self, track_id: str) -> dict[str, Any] | None:
        """Fetch one track by id, or None if missing.
        RU: Возвращает один трек по id или None, если не найден.
        """
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        return self._row_to_track(row) if row else None

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Read a string setting from the settings table.
        RU: Читает строковую настройку из таблицы settings.

        Low-level KV used by get_target_lufs / get_background_rotate_seconds;
        missing keys return default.
        RU: Низкоуровневый KV для get_target_lufs / get_background_rotate_seconds;
        нет ключа → default.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return default
        return str(row["value"])

    def set_setting(self, key: str, value: str) -> None:
        """Upsert a string setting into the settings table.
        RU: Upsert строковой настройки в таблицу settings.

        SQLite ON CONFLICT keeps a single row per key (e.g. target_lufs).
        RU: SQLite ON CONFLICT держит одну строку на ключ (напр. target_lufs).
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )
            conn.commit()

    @staticmethod
    def clamp_background_rotate_seconds(raw: Any) -> int:
        """Parse and clamp background rotation interval into 5–600 seconds.
        RU: Парсит и ограничивает интервал смены фонов в диапазон 5–600 секунд.

        Used by set_background_rotate_seconds / GET settings defaults for the UI.
        RU: Используется set_background_rotate_seconds / defaults в GET settings для UI.
        """
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("backgroundRotateSeconds must be a number") from exc
        # NaN / inf are not usable intervals.
        # RU: NaN / inf — недопустимый интервал.
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("backgroundRotateSeconds must be a number")
        return int(
            max(
                MIN_BACKGROUND_ROTATE_SECONDS,
                min(MAX_BACKGROUND_ROTATE_SECONDS, round(value)),
            )
        )

    def get_background_rotate_seconds(self) -> int:
        """Return background rotation interval in seconds; default 45.
        RU: Возвращает интервал смены фонов в секундах; по умолчанию 45.

        Corrupt/missing settings rows fall back to DEFAULT_BACKGROUND_ROTATE_SECONDS.
        RU: Битые/пустые settings → DEFAULT_BACKGROUND_ROTATE_SECONDS.
        """
        raw = self.get_setting(SETTING_BACKGROUND_ROTATE_SECONDS)
        if raw is None or str(raw).strip() == "":
            return DEFAULT_BACKGROUND_ROTATE_SECONDS
        try:
            return self.clamp_background_rotate_seconds(raw)
        except ValueError:
            return DEFAULT_BACKGROUND_ROTATE_SECONDS

    def set_background_rotate_seconds(self, raw: Any) -> int:
        """Persist a clamped background rotation interval (seconds).
        RU: Сохраняет ограниченный интервал смены фонов (секунды).

        UI restarts the rotator timer after a successful PATCH.
        RU: UI перезапускает таймер ротатора после успешного PATCH.
        """
        try:
            value = self.clamp_background_rotate_seconds(raw)
        except ValueError as exc:
            raise SoundManagerError(str(exc), 400) from exc
        self.set_setting(SETTING_BACKGROUND_ROTATE_SECONDS, str(value))
        return value

    def get_target_lufs(self) -> float:
        """Return the global loudness target (LUFS); default −16.
        RU: Возвращает глобальную цель громкости (LUFS); по умолчанию −16.

        Corrupt/missing settings rows fall back to DEFAULT_TARGET_LUFS.
        Changing this value does not rewrite existing track.volume rows.
        RU: Битые/пустые settings → DEFAULT_TARGET_LUFS.
        Смена значения не переписывает существующие track.volume.
        """
        from loudness import DEFAULT_TARGET_LUFS, clamp_target_lufs

        raw = self.get_setting(SETTING_TARGET_LUFS)
        if raw is None or str(raw).strip() == "":
            return DEFAULT_TARGET_LUFS
        try:
            return clamp_target_lufs(raw)
        except ValueError:
            return DEFAULT_TARGET_LUFS

    def set_target_lufs(self, raw: Any) -> float:
        """Persist a clamped global loudness target (LUFS).
        RU: Сохраняет ограниченную глобальную цель громкости (LUFS).

        New uploads with global autoLoudness on use this target immediately.
        Existing tracks keep their volume until recompute_all_volumes() runs.
        RU: Новые загрузки при включённом глобальном autoLoudness сразу берут эту цель.
        Существующие треки сохраняют volume, пока не вызовут recompute_all_volumes().
        """
        from loudness import clamp_target_lufs

        try:
            value = clamp_target_lufs(raw)
        except ValueError as exc:
            raise SoundManagerError(str(exc), 400) from exc
        self.set_setting(SETTING_TARGET_LUFS, f"{value:.4g}")
        return value

    def recompute_all_volumes(
        self,
        *,
        target_lufs: float | None = None,
    ) -> dict[str, Any]:
        """Remeasure every track and rewrite volume toward the global LUFS target.
        RU: Переизмеряет каждый трек и переписывает volume под глобальную цель LUFS.

        Driven by UI «Пересчитать все» / POST /api/settings/recompute-volumes.
        Does not re-encode files — only updates the volume column (same as upload auto).
        Tracks that fail measurement are left unchanged and listed under failed.
        Near-identical volumes (eps) count as unchanged to avoid noisy writes.
        RU: Вызывается из UI «Пересчитать все» / POST /api/settings/recompute-volumes.
        Не перекодирует файлы — только колонку volume (как auto при загрузке).
        Треки с ошибкой измерения не меняются и попадают в failed.
        Почти тот же volume (eps) считается unchanged, чтобы не шуметь записью.
        """
        from loudness import suggest_volume_for_file

        # Optional override for tests; production passes None → settings target.
        # RU: Опциональный override для тестов; в проде None → цель из settings.
        target = self.get_target_lufs() if target_lufs is None else float(target_lufs)
        updated: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        unchanged = 0

        for track in self.list_tracks():
            path = Path(track["path"])
            # One-pass FFmpeg loudnorm → clamped linear gain, or None on failure.
            # RU: Однопроходный FFmpeg loudnorm → clamped линейный gain, или None при сбое.
            suggested = suggest_volume_for_file(path, target)
            if suggested is None:
                failed.append(
                    {
                        "id": track["id"],
                        "nickname": track.get("nickname") or track.get("title"),
                        "reason": "measure_failed",
                    }
                )
                continue
            previous = float(track.get("volume", DEFAULT_TRACK_VOLUME))
            # Skip no-op updates so PATCH listeners / queue churn stay quiet.
            # RU: Пропускаем пустые апдейты, чтобы не будить слушателей / очередь зря.
            if abs(previous - suggested) < 1e-6:
                unchanged += 1
                continue
            saved = self.update_volume(track["id"], suggested)
            updated.append(
                {
                    "id": saved["id"],
                    "nickname": saved.get("nickname") or saved.get("title"),
                    "volume": saved["volume"],
                    "previousVolume": previous,
                }
            )

        return {
            "targetLufs": target,
            "updated": updated,
            "failed": failed,
            "unchanged": unchanged,
            "total": len(updated) + len(failed) + unchanged,
        }

    def get_auto_fill_queue(self) -> bool:
        """Return whether empty-queue auto-fill is enabled (default False).
        RU: Включено ли автозаполнение пустой очереди (по умолчанию False).

        Corrupt/missing settings rows fall back to DEFAULT_AUTO_FILL_QUEUE.
        RU: Битые/пустые settings → DEFAULT_AUTO_FILL_QUEUE.
        """
        raw = self.get_setting(SETTING_AUTO_FILL_QUEUE)
        if raw is None or str(raw).strip() == "":
            return DEFAULT_AUTO_FILL_QUEUE
        return str(raw).strip().lower() in {"1", "true", "yes", "on"}

    def set_auto_fill_queue(self, raw: Any) -> bool:
        """Persist the auto-fill empty-queue toggle.
        RU: Сохраняет переключатель автозаполнения пустой очереди.

        Accepts bool or common truthy/falsey strings (1/true/yes/on vs 0/false/no/off).
        RU: Принимает bool или обычные truthy/falsey строки.
        """
        if isinstance(raw, bool):
            value = raw
        elif raw is None:
            value = DEFAULT_AUTO_FILL_QUEUE
        else:
            text = str(raw).strip().lower()
            if text in {"1", "true", "yes", "on"}:
                value = True
            elif text in {"0", "false", "no", "off", ""}:
                value = False
            else:
                raise SoundManagerError(
                    "autoFillQueue must be a boolean",
                    400,
                )
        self.set_setting(SETTING_AUTO_FILL_QUEUE, "1" if value else "0")
        return value

    def get_auto_fill_tags(self) -> list[str]:
        """Return OR-filter tags used when auto-filling (empty = full library).
        RU: Теги OR-фильтра для автозаполнения (пустой список = вся библиотека).

        Stored as JSON array in settings; corrupt rows → [].
        Same semantics as POST /api/queue/random ``tags``.
        RU: Хранится как JSON-массив в settings; битые строки → [].
        Та же семантика, что ``tags`` у POST /api/queue/random.
        """
        raw = self.get_setting(SETTING_AUTO_FILL_TAGS)
        if raw is None or str(raw).strip() == "":
            return []
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        if not isinstance(parsed, list):
            return []
        # Normalize like track tags: strip, drop empties, de-dupe casefold.
        # RU: Нормализуем как теги треков: strip, без пустых, дедуп без учёта регистра.
        seen: set[str] = set()
        tags: list[str] = []
        for item in parsed:
            tag = str(item or "").strip()
            if not tag:
                continue
            fold = tag.casefold()
            if fold in seen:
                continue
            seen.add(fold)
            tags.append(tag)
        return tags

    def set_auto_fill_tags(self, raw: Any) -> list[str]:
        """Persist auto-fill OR-filter tags (list or comma-separated string).
        RU: Сохраняет теги OR-фильтра автозаполнения (список или строка через запятую).

        Empty list clears the filter (auto-fill uses the full library).
        RU: Пустой список сбрасывает фильтр (автозаполнение по всей библиотеке).
        """
        if raw is None:
            tags: list[str] = []
        elif isinstance(raw, str):
            tags = [part.strip() for part in raw.split(",") if part.strip()]
        elif isinstance(raw, list):
            tags = [str(part).strip() for part in raw if str(part).strip()]
        else:
            raise SoundManagerError(
                "autoFillTags must be a list or comma-separated string",
                400,
            )
        # De-dupe case-insensitively, preserve order.
        # RU: Убираем дубли без учёта регистра, сохраняя порядок.
        seen: set[str] = set()
        unique: list[str] = []
        for tag in tags:
            fold = tag.casefold()
            if fold in seen:
                continue
            seen.add(fold)
            unique.append(tag)
        self.set_setting(SETTING_AUTO_FILL_TAGS, json.dumps(unique, ensure_ascii=False))
        return unique

    def get_auto_loudness(self) -> bool:
        """Return whether new uploads auto-adjust volume to the LUFS target (default True).
        RU: Включена ли авторегулировка volume новых загрузок под цель LUFS (по умолчанию True).

        Global setting (SOU-55) — not a per-track flag and not a per-upload form field.
        Corrupt/missing settings rows fall back to DEFAULT_AUTO_LOUDNESS.
        RU: Глобальная настройка (SOU-55) — не флаг трека и не поле формы загрузки.
        Битые/пустые settings → DEFAULT_AUTO_LOUDNESS.
        """
        raw = self.get_setting(SETTING_AUTO_LOUDNESS)
        if raw is None or str(raw).strip() == "":
            return DEFAULT_AUTO_LOUDNESS
        return str(raw).strip().lower() in {"1", "true", "yes", "on"}

    def set_auto_loudness(self, raw: Any) -> bool:
        """Persist the global upload auto-loudness toggle (SOU-55).
        RU: Сохраняет глобальный переключатель авторегулировки при загрузке (SOU-55).

        Accepts bool or common truthy/falsey strings (1/true/yes/on vs 0/false/no/off).
        RU: Принимает bool или обычные truthy/falsey строки.
        """
        if isinstance(raw, bool):
            value = raw
        elif raw is None:
            value = DEFAULT_AUTO_LOUDNESS
        else:
            text = str(raw).strip().lower()
            if text in {"1", "true", "yes", "on"}:
                value = True
            elif text in {"0", "false", "no", "off", ""}:
                value = False
            else:
                raise SoundManagerError(
                    "autoLoudness must be a boolean",
                    400,
                )
        self.set_setting(SETTING_AUTO_LOUDNESS, "1" if value else "0")
        return value

    def get_settings(self) -> dict[str, Any]:
        """JSON-friendly app settings snapshot (LUFS + rotate + auto-fill + autoLoudness + defaults).
        RU: JSON-снимок настроек (LUFS + ротация + автозаполнение + autoLoudness + defaults).

        Exposed as GET /api/settings for LUFS, rotator, auto-fill, and global auto-loudness UI.
        RU: Отдаётся как GET /api/settings для LUFS, ротатора, auto-fill и глобальной авторегулировки.
        """
        from loudness import (
            DEFAULT_TARGET_LUFS,
            MAX_TARGET_LUFS,
            MIN_TARGET_LUFS,
        )

        return {
            "targetLufs": self.get_target_lufs(),
            "backgroundRotateSeconds": self.get_background_rotate_seconds(),
            "autoFillQueue": self.get_auto_fill_queue(),
            "autoFillTags": self.get_auto_fill_tags(),
            # Global (SOU-55): applies to every new upload; not per-track.
            # RU: Глобально (SOU-55): для каждой новой загрузки; не per-track.
            "autoLoudness": self.get_auto_loudness(),
            "defaults": {
                "targetLufs": DEFAULT_TARGET_LUFS,
                "minTargetLufs": MIN_TARGET_LUFS,
                "maxTargetLufs": MAX_TARGET_LUFS,
                "backgroundRotateSeconds": DEFAULT_BACKGROUND_ROTATE_SECONDS,
                "minBackgroundRotateSeconds": MIN_BACKGROUND_ROTATE_SECONDS,
                "maxBackgroundRotateSeconds": MAX_BACKGROUND_ROTATE_SECONDS,
                "autoLoudness": DEFAULT_AUTO_LOUDNESS,
                "autoFillQueue": DEFAULT_AUTO_FILL_QUEUE,
            },
        }

    def add_track(
        self,
        file_storage,
        nickname: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Validate, save, and register a new uploaded audio file.
        RU: Проверяет, сохраняет и регистрирует новый загруженный аудиофайл.

        When the global ``autoLoudness`` setting is on, measure integrated LUFS and
        set volume so playback gain matches the global target (file is not re-encoded).
        RU: Если глобальный ``autoLoudness`` включён, измеряет LUFS и ставит volume
        под глобальную цель (файл не перекодируется).
        """
        if file_storage is None or not getattr(file_storage, "filename", None):
            raise SoundManagerError("No file provided", 400)

        original_name = Path(file_storage.filename).name
        suffix = Path(original_name).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise SoundManagerError(
                f"Unsupported format. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
                400,
            )

        # Bound size when stream supports seeking (skipped when unlimited / -1).
        # RU: Ограничиваем размер при seek (пропуск при unlimited / -1).
        if not is_upload_unlimited(self.max_upload_bytes):
            try:
                file_storage.stream.seek(0, 2)
                size = file_storage.stream.tell()
                file_storage.stream.seek(0)
                if size > self.max_upload_bytes:
                    raise SoundManagerError(
                        format_max_upload_error(self.max_upload_bytes),
                        400,
                    )
            except (OSError, AttributeError):
                pass

        # Reject byte-identical uploads before writing a second copy to disk.
        # RU: Отклоняем байт-идентичные загрузки до записи второй копии на диск.
        try:
            content_hash = self._hash_file_storage(file_storage)
        except Exception as exc:  # noqa: BLE001
            raise SoundManagerError(f"Failed to read file: {exc}", 400) from exc

        existing = self.find_track_by_content_hash(content_hash)
        if existing is not None:
            raise SoundManagerError(
                self.duplicate_track_message(existing),
                409,
                code=DUPLICATE_TRACK_CODE,
                extra={
                    "existingTrack": {
                        "id": existing["id"],
                        "nickname": existing.get("nickname"),
                        "title": existing.get("title"),
                        "originalName": existing.get("originalName"),
                        "filename": existing.get("filename"),
                        "url": existing.get("url"),
                        "contentHash": existing.get("contentHash"),
                    }
                },
            )

        track_id = uuid.uuid4().hex
        filename = f"{track_id}{suffix}"
        dest = self.upload_dir / filename
        display_name = (nickname or Path(original_name).stem).strip() or Path(original_name).stem
        tag_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
        volume = DEFAULT_TRACK_VOLUME

        try:
            file_storage.save(dest)
        except Exception as exc:  # noqa: BLE001
            raise SoundManagerError(f"Failed to save file: {exc}", 500) from exc

        if self.get_auto_loudness():
            # Prefer writing volume over re-encoding; failures keep default 1.0.
            # RU: Предпочитаем писать volume вместо перекодирования; сбой → 1.0.
            from loudness import suggest_volume_for_file

            suggested = suggest_volume_for_file(dest, self.get_target_lufs())
            if suggested is not None:
                volume = suggested

        try:
            with self._connect() as conn:
                idx = self._next_index(conn)
                try:
                    conn.execute(
                        """
                        INSERT INTO tracks (
                            id, idx, filename, original_name, nickname, tags, volume,
                            content_hash
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            track_id,
                            idx,
                            filename,
                            original_name,
                            display_name,
                            json.dumps(tag_list, ensure_ascii=False),
                            volume,
                            content_hash,
                        ),
                    )
                    conn.commit()
                except sqlite3.IntegrityError as exc:
                    # Race: another upload with the same hash committed first.
                    # RU: Гонка: другая загрузка с тем же hash уже закоммичена.
                    conn.rollback()
                    raced = self.find_track_by_content_hash(content_hash)
                    if raced is not None:
                        raise SoundManagerError(
                            self.duplicate_track_message(raced),
                            409,
                            code=DUPLICATE_TRACK_CODE,
                            extra={
                                "existingTrack": {
                                    "id": raced["id"],
                                    "nickname": raced.get("nickname"),
                                    "title": raced.get("title"),
                                    "originalName": raced.get("originalName"),
                                    "filename": raced.get("filename"),
                                    "url": raced.get("url"),
                                    "contentHash": raced.get("contentHash"),
                                }
                            },
                        ) from exc
                    raise SoundManagerError(
                        f"Failed to save track metadata: {exc}",
                        500,
                    ) from exc
        except SoundManagerError:
            if dest.exists():
                dest.unlink(missing_ok=True)
            raise
        except Exception:
            if dest.exists():
                dest.unlink(missing_ok=True)
            raise

        track = self.get_track(track_id)
        assert track is not None
        return track

    def rename_track(self, track_id: str, nickname: str) -> dict[str, Any]:
        """Change the display nickname without renaming the stored file.
        RU: Меняет отображаемый никнейм, не переименовывая файл на диске.
        """
        nickname = (nickname or "").strip()
        if not nickname:
            raise SoundManagerError("Nickname is required", 400)

        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tracks SET nickname = ? WHERE id = ?",
                (nickname, track_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise SoundManagerError("Track not found", 404)

        track = self.get_track(track_id)
        assert track is not None
        return track

    def update_tags(self, track_id: str, tags: list[str] | None) -> dict[str, Any]:
        """Replace the track's tag list (empty list clears tags).
        RU: Заменяет список тегов трека (пустой список очищает теги).
        """
        tag_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tracks SET tags = ? WHERE id = ?",
                (json.dumps(tag_list, ensure_ascii=False), track_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise SoundManagerError("Track not found", 404)
        track = self.get_track(track_id)
        assert track is not None
        return track

    @staticmethod
    def _normalize_tag_list(tags: list[str] | None) -> list[str]:
        """Strip empties and de-dupe tags case-insensitively (first spelling wins).
        RU: Убирает пустые и дубли тегов без учёта регистра (первая форма побеждает).
        """
        unique: list[str] = []
        seen: set[str] = set()
        for raw in tags or []:
            text = str(raw).strip()
            if not text:
                continue
            fold = text.casefold()
            if fold in seen:
                continue
            seen.add(fold)
            unique.append(text)
        return unique

    def add_tags(self, track_id: str, tags: list[str] | None) -> dict[str, Any]:
        """Merge tags onto a track (union; case-insensitive; existing spelling kept).
        RU: Добавляет теги к треку (объединение; без учёта регистра; старое написание сохраняется).

        Empty input leaves tags unchanged. Missing track → SoundManagerError 404.
        RU: Пустой ввод не меняет теги. Нет трека → SoundManagerError 404.
        """
        track = self.get_track(track_id)
        if track is None:
            raise SoundManagerError("Track not found", 404)
        incoming = self._normalize_tag_list(tags)
        if not incoming:
            return track
        existing = [str(t).strip() for t in (track.get("tags") or []) if str(t).strip()]
        fold_seen = {t.casefold() for t in existing}
        merged = list(existing)
        for tag in incoming:
            fold = tag.casefold()
            if fold in fold_seen:
                continue
            fold_seen.add(fold)
            merged.append(tag)
        return self.update_tags(track_id, merged)

    def update_tags_bulk(
        self,
        track_ids: list[str],
        tags: list[str] | None,
        *,
        mode: str = "replace",
    ) -> list[dict[str, Any]]:
        """Bulk add or replace tags for many track ids (SOU-33).
        RU: Пакетное добавление или замена тегов для многих id (SOU-33).

        ``mode`` is ``replace`` (set exact list) or ``add`` (union merge).
        Validates every id exists before writing; first missing → 404 (no partial write).
        RU: ``mode`` — ``replace`` (точный список) или ``add`` (объединение).
        Проверяет все id до записи; первый отсутствующий → 404 (без частичной записи).
        """
        mode_key = (mode or "replace").strip().lower()
        if mode_key not in {"add", "replace"}:
            raise SoundManagerError("mode must be 'add' or 'replace'", 400)
        ids = [str(t).strip() for t in track_ids if str(t).strip()]
        if not ids:
            raise SoundManagerError("trackIds is required", 400)
        # Fail closed: resolve all tracks first so we never half-apply.
        # RU: Fail-closed: сначала резолвим все треки, чтобы не применить наполовину.
        resolved: list[dict[str, Any]] = []
        for track_id in ids:
            track = self.get_track(track_id)
            if track is None:
                raise SoundManagerError(f"Track not found: {track_id}", 404)
            resolved.append(track)
        tag_list = self._normalize_tag_list(tags)
        updated: list[dict[str, Any]] = []
        for track in resolved:
            if mode_key == "add":
                updated.append(self.add_tags(track["id"], tag_list))
            else:
                updated.append(self.update_tags(track["id"], tag_list))
        return updated

    def update_volume(self, track_id: str, volume: Any) -> dict[str, Any]:
        """Set per-track playback volume (clamped 0.0–2.0).
        RU: Задаёт громкость трека (ограничение 0.0–2.0).

        Used by the UI slider and by global upload autoLoudness after measurement.
        Does not change audio bytes on disk — gain is applied at play time.
        RU: Используется слайдером UI и глобальным autoLoudness после измерения.
        Байты файла не меняет — gain применяется при воспроизведении.
        """
        clamped = self.clamp_volume(volume)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tracks SET volume = ? WHERE id = ?",
                (clamped, track_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise SoundManagerError("Track not found", 404)
        track = self.get_track(track_id)
        assert track is not None
        return track

    def delete_track(self, track_id: str) -> dict[str, Any]:
        """Unlink the audio file first, then delete the DB row (Windows lock retry).
        RU: Сначала удаляет аудиофайл, затем строку БД (повтор при блокировке Windows).

        Unlink-before-commit keeps the DB row if the file is still locked (e.g. FFmpeg).
        Persistent PermissionError becomes SoundManagerError (JSON-friendly), not a raw 500.
        RU: Unlink до commit сохраняет строку БД, если файл ещё заблокирован (напр. FFmpeg).
        Стойкий PermissionError → SoundManagerError (удобно для JSON), а не сырой 500.
        """
        track = self.get_track(track_id)
        if track is None:
            raise SoundManagerError("Track not found", 404)

        path = Path(track["path"])
        if path.exists():
            # Windows can briefly keep a lock after media/serve; retry once.
            # RU: Windows может кратко держать блокировку после раздачи media; один повтор.
            try:
                path.unlink(missing_ok=True)
            except PermissionError:
                import time

                time.sleep(0.1)
                try:
                    path.unlink(missing_ok=True)
                except PermissionError as exc:
                    raise SoundManagerError(
                        "Audio file is busy (in use by playback); "
                        "stop playback and try again",
                        409,
                    ) from exc

        with self._connect() as conn:
            conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
            conn.commit()
        return track
