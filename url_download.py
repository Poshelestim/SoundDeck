"""Download audio from an http(s) link via yt-dlp and register it as a library track.
RU: Скачивает аудио по http(s)-ссылке через yt-dlp и регистрирует его как трек библиотеки.

Uses ``yt-dlp -x`` (extract audio only). The intermediate video is not kept.
The extracted file is registered through ``SoundManager.add_track`` — the same
path as a multipart upload (library row, tags, loudness, content hash,
allowed extension, ``data/uploads/<uuid><ext>``).
RU: Использует ``yt-dlp -x`` (только извлечение аудио). Промежуточное видео не хранится.
Извлечённый файл регистрируется через ``SoundManager.add_track`` — тот же путь,
что и multipart-загрузка (строка библиотеки, теги, громкость, content hash,
разрешённое расширение, ``data/uploads/<uuid><ext>``).
"""

from __future__ import annotations

import importlib.util
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from media_duration import probe_duration_seconds
from sound_manager import (
    ALLOWED_EXTENSIONS,
    SoundManager,
    SoundManagerError,
    is_upload_unlimited,
)

logger = logging.getLogger("sounddeck.url_download")

# URL ingest caps (SOU-27). Multipart uploads may be unlimited; a link must not be.
# RU: Потолки загрузки по ссылке (SOU-27). Multipart может быть без лимита; ссылка — нет.
DEFAULT_URL_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_URL_MAX_DURATION_SECONDS = 15 * 60
DEFAULT_URL_TIMEOUT_SECONDS = 120
MIN_URL_DURATION_SECONDS = 1
MAX_URL_DURATION_SECONDS = 2 * 60 * 60
MIN_URL_TIMEOUT_SECONDS = 5
MAX_URL_TIMEOUT_SECONDS = 600
ENV_URL_MAX_BYTES = "SOUNDDECK_URL_MAX_BYTES"
ENV_URL_MAX_DURATION_SECONDS = "SOUNDDECK_URL_MAX_DURATION_SECONDS"
ENV_URL_TIMEOUT_SECONDS = "SOUNDDECK_URL_DOWNLOAD_TIMEOUT_SECONDS"
# Temp dirs under the uploads volume; scrubbed on startup if a download is killed.
# RU: Временные каталоги на томе uploads; при убитом скачивании чистятся на старте.
DOWNLOAD_WORKDIR_PREFIX = ".ytdlp-"
# Probe may round a clip a fraction past the metadata cap; allow one second of slack.
# RU: Probe может округлить клип чуть выше потолка метаданных; допуск одна секунда.
DURATION_PROBE_SLACK_SECONDS = 1.0
MAX_URL_LENGTH = 2048

# User-facing reject copy (UI toasts API ``error`` as-is; product UI is RU).
# EN: "Enter a valid http(s) link".
# RU: Текст отказа для тоста (UI показывает ``error`` как есть).
INVALID_URL_ERROR_RU = "Укажите корректную ссылку http(s)"
# EN: "The link download timed out".
TIMEOUT_ERROR_RU = "Превышено время загрузки по ссылке"
# EN: "That page has no audio".
NO_AUDIO_ERROR_RU = "На странице нет аудио"
# EN: "Could not download audio from that site".
FAILED_ERROR_RU = "Не удалось скачать аудио с сайта"
# EN: "Could not extract audio (FFmpeg is required)".
FFMPEG_ERROR_RU = "Не удалось извлечь аудио (нужен FFmpeg)"
# EN: "Link download is unavailable (yt-dlp is not installed)".
UNAVAILABLE_ERROR_RU = "Загрузка по ссылке недоступна (нет yt-dlp)"


def duration_error_message(max_seconds: int) -> str:
    """RU toast when the clip is longer than the duration cap.
    RU: RU-тост, когда клип длиннее потолка длительности.

    EN equivalent: "Track is longer than allowed (maximum N min)".
    RU: EN-эквивалент: "Track is longer than allowed (maximum N min)".
    """
    minutes = max(1, round(int(max_seconds) / 60))
    return f"Трек длиннее допустимого (максимум {minutes} мин)"


def size_error_message(max_bytes: int) -> str:
    """RU toast when the extracted audio exceeds the byte cap.
    RU: RU-тост, когда извлечённое аудио больше потолка в байтах.

    EN equivalent: "Downloaded file is larger than allowed (maximum N MB)".
    RU: EN-эквивалент: "Downloaded file is larger than allowed (maximum N MB)".
    """
    mib = 1024 * 1024
    if max_bytes % mib == 0:
        label = f"{max_bytes // mib} МБ"
    else:
        label = f"{max_bytes} байт"
    return f"Скачанный файл больше допустимого размера (максимум {label})"


def _parse_positive_int(
    raw: str | None,
    *,
    env_name: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    """Parse a positive int env value, clamp to ``minimum``..``maximum``.
    RU: Парсит положительный int из env и ограничивает ``minimum``..``maximum``.

    Missing / empty → ``default``. Non-integer / non-positive → ``default``
    (warning). Values outside the clamp are clamped (warning).
    RU: Нет / пусто → ``default``. Не int / неположительное → ``default``
    (warning). Вне диапазона — clamp (warning).
    """
    if raw is None:
        raw = os.getenv(env_name)
    if raw is None:
        return default
    text = str(raw).strip()
    if not text:
        return default
    try:
        value = int(text, 10)
    except ValueError:
        logger.warning("Invalid %s=%r; using default %s", env_name, raw, default)
        return default
    if value <= 0:
        logger.warning("Non-positive %s=%r; using default %s", env_name, raw, default)
        return default
    if value < minimum or value > maximum:
        clamped = min(maximum, max(minimum, value))
        logger.warning(
            "%s=%s outside %s..%s; using %s",
            env_name,
            value,
            minimum,
            maximum,
            clamped,
        )
        return clamped
    return value


def resolve_url_max_bytes(raw: str | None = None) -> int:
    """Byte cap for a link download. Never unlimited.
    RU: Потолок байтов для загрузки по ссылке. Никогда не безлимитный.

    ``SOUNDDECK_URL_MAX_BYTES`` when it is a positive integer; otherwise 50 MiB.
    ``-1`` is not "unlimited" here (unlike multipart uploads).
    RU: ``SOUNDDECK_URL_MAX_BYTES``, если это положительный int; иначе 50 МиБ.
    ``-1`` здесь не значит «без лимита» (в отличие от multipart).
    """
    if raw is None:
        raw = os.getenv(ENV_URL_MAX_BYTES)
    if raw is None or not str(raw).strip():
        return DEFAULT_URL_MAX_BYTES
    text = str(raw).strip()
    try:
        value = int(text, 10)
    except ValueError:
        logger.warning(
            "Invalid %s=%r; using default %s",
            ENV_URL_MAX_BYTES,
            raw,
            DEFAULT_URL_MAX_BYTES,
        )
        return DEFAULT_URL_MAX_BYTES
    if value <= 0:
        logger.warning(
            "Non-positive %s=%r; using default %s",
            ENV_URL_MAX_BYTES,
            raw,
            DEFAULT_URL_MAX_BYTES,
        )
        return DEFAULT_URL_MAX_BYTES
    return value


def resolve_url_max_duration_seconds(raw: str | None = None) -> int:
    """Duration cap in seconds (default 15 minutes, clamp 1s..2h).
    RU: Потолок длительности в секундах (default 15 минут, clamp 1с..2ч).
    """
    return _parse_positive_int(
        raw,
        env_name=ENV_URL_MAX_DURATION_SECONDS,
        default=DEFAULT_URL_MAX_DURATION_SECONDS,
        minimum=MIN_URL_DURATION_SECONDS,
        maximum=MAX_URL_DURATION_SECONDS,
    )


def resolve_url_timeout_seconds(raw: str | None = None) -> int:
    """Subprocess timeout for yt-dlp (default 120s, clamp 5s..10min).
    RU: Таймаут процесса yt-dlp (default 120с, clamp 5с..10мин).
    """
    return _parse_positive_int(
        raw,
        env_name=ENV_URL_TIMEOUT_SECONDS,
        default=DEFAULT_URL_TIMEOUT_SECONDS,
        minimum=MIN_URL_TIMEOUT_SECONDS,
        maximum=MAX_URL_TIMEOUT_SECONDS,
    )


def effective_max_bytes(upload_max_bytes: int, url_max_bytes: int | None = None) -> int:
    """Smaller of the URL cap and a positive multipart cap, so add_track can accept the file.
    RU: Меньшее из потолка ссылки и положительного multipart-потолка, чтобы add_track принял файл.
    """
    cap = resolve_url_max_bytes() if url_max_bytes is None else int(url_max_bytes)
    if not is_upload_unlimited(upload_max_bytes):
        return min(cap, int(upload_max_bytes))
    return cap


def normalize_http_url(url: str) -> str:
    """Return a stripped http(s) URL, or raise ``invalid_url``.
    RU: Возвращает обрезанный http(s) URL или бросает ``invalid_url``.

    Rejects empty values, control characters, non-http(s) schemes (``file:``),
    and URLs without a host. Does not fetch the URL.
    RU: Отклоняет пустое, управляющие символы, не-http(s) схемы (``file:``)
    и URL без хоста. Сам URL не запрашивает.
    """
    text = (url or "").strip()
    if (
        not text
        or len(text) > MAX_URL_LENGTH
        or any(ch.isspace() or ord(ch) < 32 for ch in text)
    ):
        raise SoundManagerError(INVALID_URL_ERROR_RU, 400, code="invalid_url")
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SoundManagerError(INVALID_URL_ERROR_RU, 400, code="invalid_url")
    return text


def build_ytdlp_command(
    url: str,
    work_dir: str | Path,
    *,
    max_bytes: int,
    max_duration_seconds: int,
    socket_timeout: int,
) -> list[str]:
    """Argv for one audio-only yt-dlp run. No shell, no ``--keep-video``.
    RU: Argv одного audio-only запуска yt-dlp. Без shell и без ``--keep-video``.

    ``-x`` extracts audio and, with ``--no-keep-video``, drops the intermediate
    video. ``--audio-format mp3`` forces an allow-listed extension. Output
    template is relative; the caller sets ``cwd`` to the temp directory.
    ``--ignore-config`` so a user yt-dlp config cannot turn video retention back on.
    RU: ``-x`` извлекает аудио и вместе с ``--no-keep-video`` убирает промежуточное
    видео. ``--audio-format mp3`` даёт расширение из allow-list. Шаблон относительный;
    вызывающий ставит ``cwd`` во временный каталог.
    ``--ignore-config`` — пользовательский конфиг yt-dlp не включит сохранение видео.
    """
    # ``<=?`` passes when duration is missing, rejects when it is known and too long.
    # RU: ``<=?`` пропускает, если длительности нет, и отклоняет известную слишком длинную.
    match_filter = f"duration <=? {int(max_duration_seconds)}"
    # Keep the download, the temp video, and the extracted audio inside work_dir.
    # RU: Скачивание, временное видео и извлечённое аудио остаются внутри work_dir.
    root = str(Path(work_dir).resolve())
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-playlist",
        "--no-progress",
        "--no-warnings",
        "--max-downloads",
        "1",
        "-f",
        "bestaudio/best",
        "-x",
        "--audio-format",
        "mp3",
        "--audio-quality",
        "5",
        "--no-keep-video",
        "--max-filesize",
        str(int(max_bytes)),
        "--match-filters",
        match_filter,
        "--socket-timeout",
        str(int(socket_timeout)),
        "--retries",
        "2",
        "--fragment-retries",
        "2",
        "--trim-filenames",
        "80",
        "--paths",
        f"home:{root}",
        "--paths",
        f"temp:{root}",
        "-o",
        "%(title).80B.%(ext)s",
        url,
    ]


def run_ytdlp(
    cmd: list[str],
    *,
    timeout: float,
    cwd: str | Path,
) -> subprocess.CompletedProcess[str]:
    """Run yt-dlp. Raises ``downloader_unavailable`` when the package is missing.
    RU: Запускает yt-dlp. Бросает ``downloader_unavailable``, если пакета нет.

    Tests replace this function. It does not use a shell.
    RU: Тесты подменяют эту функцию. Shell не используется.
    """
    if importlib.util.find_spec("yt_dlp") is None:
        raise SoundManagerError(UNAVAILABLE_ERROR_RU, 503, code="downloader_unavailable")
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        timeout=timeout,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def scrub_incomplete_downloads(upload_dir: str | Path) -> list[str]:
    """Delete leftover ``.ytdlp-*`` work directories under the uploads folder.
    RU: Удаляет оставшиеся рабочие каталоги ``.ytdlp-*`` в папке uploads.

    A hard kill mid-download can leave a temp dir (audio and/or video) behind.
    Startup calls this so that video is not kept. Returns removed directory names.
    RU: Hard kill посреди скачивания может оставить временный каталог (аудио и/или видео).
    Старт вызывает это, чтобы видео не оставалось. Возвращает имена удалённых каталогов.
    """
    root = Path(upload_dir)
    if not root.is_dir():
        return []
    removed: list[str] = []
    for child in root.iterdir():
        if not child.is_dir() or not child.name.startswith(DOWNLOAD_WORKDIR_PREFIX):
            continue
        shutil.rmtree(child, ignore_errors=True)
        if not child.exists():
            removed.append(child.name)
            logger.info("removed incomplete URL download dir %s", child.name)
    return removed


def _inside(child: Path, parent: Path) -> bool:
    """True when ``child`` resolves inside ``parent``.
    RU: True, если ``child`` после resolve лежит внутри ``parent``.
    """
    try:
        child.resolve().relative_to(parent.resolve())
    except (OSError, ValueError):
        return False
    return True


def _pick_audio_file(work_dir: Path) -> Path | None:
    """Keep the largest allow-listed audio file; delete everything else in the work dir.
    RU: Оставляет самый большой allow-listed аудиофайл; остальное в рабочем каталоге удаляет.

    Video, partials, and extra audio files are unlinked. Returns None when no
    non-empty allowed audio file remains.
    RU: Видео, частичные и лишние аудиофайлы удаляются. None, если непустого
    разрешённого аудио не осталось.
    """
    audio_files: list[Path] = []
    for path in list(work_dir.rglob("*")):
        if not path.is_file() or not _inside(path, work_dir):
            continue
        if path.suffix.lower() in ALLOWED_EXTENSIONS and path.stat().st_size > 0:
            audio_files.append(path)
            continue
        path.unlink(missing_ok=True)
    if not audio_files:
        return None
    audio_files.sort(key=lambda item: item.stat().st_size, reverse=True)
    chosen = audio_files[0]
    for extra in audio_files[1:]:
        extra.unlink(missing_ok=True)
    return chosen


def _failure_from_output(
    text: str,
    *,
    max_bytes: int,
    max_duration_seconds: int,
) -> SoundManagerError:
    """Map yt-dlp stdout/stderr to a user-facing error. Does not echo the raw log.
    RU: Превращает stdout/stderr yt-dlp в ошибку для пользователя. Сырой лог не отдаёт.
    """
    lowered = text.lower()
    if (
        "ffmpeg not found" in lowered
        or "ffprobe not found" in lowered
        or "ffprobe and ffmpeg not found" in lowered
    ):
        return SoundManagerError(FFMPEG_ERROR_RU, 503, code="extractor_unavailable")
    if "does not pass filter" in lowered:
        return SoundManagerError(
            duration_error_message(max_duration_seconds),
            400,
            code="duration_exceeded",
        )
    if "larger than max-filesize" in lowered:
        return SoundManagerError(
            size_error_message(max_bytes),
            400,
            code="download_too_large",
        )
    if "requested format is not available" in lowered or "no audio" in lowered:
        return SoundManagerError(NO_AUDIO_ERROR_RU, 400, code="no_audio")
    return SoundManagerError(FAILED_ERROR_RU, 400, code="download_failed")


def _output_is_hard_failure(text: str) -> bool:
    """True when yt-dlp output means we must not register a leftover file.
    RU: True, если вывод yt-dlp значит, что оставшийся файл регистрировать нельзя.
    """
    lowered = text.lower()
    return (
        "ffmpeg not found" in lowered
        or "ffprobe not found" in lowered
        or "does not pass filter" in lowered
        or "larger than max-filesize" in lowered
        or "requested format is not available" in lowered
    )


def _download_audio_file(
    url: str,
    work_dir: Path,
    *,
    max_bytes: int,
    max_duration_seconds: int,
    timeout_seconds: int,
) -> Path:
    """Run yt-dlp in ``work_dir`` and return the extracted audio path.
    RU: Запускает yt-dlp в ``work_dir`` и возвращает путь извлечённого аудио.

    Deletes non-audio leftovers (including video) before returning.
    RU: Перед возвратом удаляет не-аудио остатки (включая видео).
    """
    socket_timeout = min(20, max(1, int(timeout_seconds)))
    cmd = build_ytdlp_command(
        url,
        work_dir,
        max_bytes=max_bytes,
        max_duration_seconds=max_duration_seconds,
        socket_timeout=socket_timeout,
    )
    try:
        completed = run_ytdlp(cmd, timeout=timeout_seconds, cwd=work_dir)
    except subprocess.TimeoutExpired:
        logger.warning("yt-dlp timed out after %ss", timeout_seconds)
        raise SoundManagerError(TIMEOUT_ERROR_RU, 408, code="download_timeout") from None

    text = f"{completed.stdout or ''}\n{completed.stderr or ''}"
    if completed.returncode != 0:
        logger.warning(
            "yt-dlp exit %s: %s",
            completed.returncode,
            text.strip()[-500:],
        )
    if _output_is_hard_failure(text):
        # Drop whatever landed on disk (video or a partial audio file).
        # RU: Убираем всё, что успело лечь на диск (видео или частичное аудио).
        _pick_audio_file(work_dir)
        raise _failure_from_output(
            text,
            max_bytes=max_bytes,
            max_duration_seconds=max_duration_seconds,
        )

    audio = _pick_audio_file(work_dir)
    if audio is None:
        if completed.returncode != 0:
            raise _failure_from_output(
                text,
                max_bytes=max_bytes,
                max_duration_seconds=max_duration_seconds,
            )
        raise SoundManagerError(NO_AUDIO_ERROR_RU, 400, code="no_audio")

    size = audio.stat().st_size
    if size > max_bytes:
        audio.unlink(missing_ok=True)
        raise SoundManagerError(
            size_error_message(max_bytes),
            400,
            code="download_too_large",
        )

    probed = probe_duration_seconds(audio)
    if (
        probed is not None
        and probed > float(max_duration_seconds) + DURATION_PROBE_SLACK_SECONDS
    ):
        audio.unlink(missing_ok=True)
        raise SoundManagerError(
            duration_error_message(max_duration_seconds),
            400,
            code="duration_exceeded",
        )
    return audio


def _register_audio_file(
    sounds: SoundManager,
    audio_path: Path,
    *,
    nickname: str | None,
    tags: list[str] | None,
) -> dict:
    """Register extracted audio with the same ``add_track`` path as an upload.
    RU: Регистрирует извлечённое аудио тем же ``add_track``, что и загрузку файла.
    """
    from werkzeug.datastructures import FileStorage

    original_name = Path(audio_path.name).name
    display = (nickname or "").strip() or None
    with audio_path.open("rb") as handle:
        storage = FileStorage(stream=handle, filename=original_name)
        return sounds.add_track(storage, nickname=display, tags=tags)


def ingest_url_as_track(
    sounds: SoundManager,
    url: str,
    *,
    nickname: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Download audio for ``url`` and register one library track.
    RU: Скачивает аудио по ``url`` и регистрирует один трек библиотеки.

    Work directory lives on the uploads volume (``uploads/.ytdlp-*``) so the
    free-space guard and the download share a disk. It is removed in ``finally``,
    including any video file. The library copy is the uuid file written by
    ``add_track``, same as a normal upload.
    RU: Рабочий каталог на томе uploads (``uploads/.ytdlp-*``), чтобы проверка
    места и скачивание делили один диск. ``finally`` его удаляет, включая видео.
    Копия в библиотеке — uuid-файл от ``add_track``, как у обычной загрузки.
    """
    normalized = normalize_http_url(url)
    host = urlparse(normalized).hostname
    max_bytes = effective_max_bytes(sounds.max_upload_bytes)
    max_duration = resolve_url_max_duration_seconds()
    timeout_seconds = resolve_url_timeout_seconds()
    logger.info("URL audio download host=%s", host)

    work_root = Path(sounds.upload_dir)
    work_root.mkdir(parents=True, exist_ok=True)
    work_dir = Path(
        tempfile.mkdtemp(prefix=DOWNLOAD_WORKDIR_PREFIX, dir=work_root)
    )
    try:
        audio = _download_audio_file(
            normalized,
            work_dir,
            max_bytes=max_bytes,
            max_duration_seconds=max_duration,
            timeout_seconds=timeout_seconds,
        )
        return _register_audio_file(
            sounds,
            audio,
            nickname=nickname,
            tags=tags,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
