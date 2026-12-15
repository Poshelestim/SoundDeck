"""Download audio from an http(s) link via yt-dlp and register it as a library track.
RU: Скачивает аудио по http(s)-ссылке через yt-dlp и регистрирует его как трек библиотеки.

Downloads the best audio and does not transcode it to mp3. Opus is saved as
``.opus`` and AAC as ``.m4a``, remuxed with stream copy when the container
differs. Any other codec is encoded to Opus once. Video is not kept.
The file is registered through ``SoundManager.add_track`` — the same path as a
multipart upload (library row, tags, loudness, content hash, allowed extension,
``data/uploads/<uuid><ext>``).
RU: Скачивает лучшее аудио и не перекодирует его в mp3. Opus сохраняется как
``.opus``, AAC — как ``.m4a``, с remux/copy если контейнер другой. Иной кодек
один раз кодируется в Opus. Видео не хранится.
Файл регистрируется через ``SoundManager.add_track`` — тот же путь, что и
multipart-загрузка (строка библиотеки, теги, громкость, content hash,
разрешённое расширение, ``data/uploads/<uuid><ext>``).
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from media_duration import probe_duration_seconds
from sound_manager import (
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
# Stored containers for a link. Opus stays Opus; AAC stays AAC in an m4a.
# RU: Контейнеры ссылки. Opus остаётся Opus; AAC остаётся AAC в m4a.
OPUS_EXTENSION = ".opus"
M4A_EXTENSION = ".m4a"
# Used only when the source codec is neither opus nor aac.
# RU: Только если исходный кодек не opus и не aac.
OPUS_ENCODE_BITRATE = "128k"
# Probe may round a clip a fraction past the metadata cap; allow one second of slack.
# RU: Probe может округлить клип чуть выше потолка метаданных; допуск одна секунда.
DURATION_PROBE_SLACK_SECONDS = 1.0
_FINAL_EXTENSIONS = {OPUS_EXTENSION, M4A_EXTENSION}
# Sidecar / partial names yt-dlp may leave next to the media file.
# RU: Соседние / частичные имена, которые yt-dlp может оставить рядом с медиа.
_JUNK_SUFFIXES = {
    ".part",
    ".ytdl",
    ".tmp",
    ".temp",
    ".json",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".vtt",
    ".srt",
    ".ass",
    ".txt",
    ".description",
}
# ffmpeg -i prints "Audio: opus, ..." / "Audio: aac (LC) ..." on stderr.
# RU: ffmpeg -i печатает «Audio: opus, ...» / «Audio: aac (LC) ...» в stderr.
_AUDIO_CODEC_RE = re.compile(r"Audio:\s*([A-Za-z0-9_]+)", re.IGNORECASE)
_PROBE_TIMEOUT_SECONDS = 15.0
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
    """Argv for one best-audio yt-dlp run. No shell, no mp3 transcode.
    RU: Argv одного запуска yt-dlp за лучшим аудио. Без shell и без перекодирования в mp3.

    ``-f bestaudio/best`` prefers an audio-only format. There is no ``-x`` and no
    ``--audio-format``: yt-dlp's extract-audio "best" path re-encodes unknown
    codecs to mp3, and a fixed ``--audio-format opus`` would re-encode AAC.
    This process only downloads. ``plan_audio_action`` then keeps Opus/AAC via
    stream copy or encodes anything else to Opus. ``--no-keep-video`` stays set
    so a post-processor cannot retain video. ``--ignore-config`` blocks a user
    yt-dlp config from turning that back on. The output template is relative;
    the caller sets ``cwd`` to the temp directory.
    RU: ``-f bestaudio/best`` предпочитает формат только с аудио. Нет ``-x`` и
    ``--audio-format``: путь extract-audio "best" у yt-dlp перекодирует неизвестные
    кодеки в mp3, а фиксированный ``--audio-format opus`` перекодировал бы AAC.
    Этот процесс только скачивает. Дальше ``plan_audio_action`` оставляет Opus/AAC
    через copy потока или кодирует всё остальное в Opus. ``--no-keep-video`` включён,
    чтобы постпроцессор не сохранил видео. ``--ignore-config`` не даёт пользовательскому
    конфигу yt-dlp включить это обратно. Шаблон относительный; вызывающий ставит
    ``cwd`` во временный каталог.
    """
    # ``<=?`` passes when duration is missing, rejects when it is known and too long.
    # RU: ``<=?`` пропускает, если длительности нет, и отклоняет известную слишком длинную.
    match_filter = f"duration <=? {int(max_duration_seconds)}"
    # Keep the download and any temporary media inside work_dir.
    # RU: Скачивание и временное медиа остаются внутри work_dir.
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


def _normalize_codec_name(codec: str | None) -> str | None:
    """Map ffprobe/ffmpeg codec labels onto ``opus`` / ``aac`` / the raw name.
    RU: Приводит подписи кодека ffprobe/ffmpeg к ``opus`` / ``aac`` / сырому имени.

    ``mp4a.40.2`` and ``m4a`` are AAC. Empty input is None.
    RU: ``mp4a.40.2`` и ``m4a`` — это AAC. Пустой ввод — None.
    """
    if codec is None:
        return None
    text = str(codec).strip().lower()
    if not text:
        return None
    if text == "opus":
        return "opus"
    if text in {"aac", "m4a"} or text.startswith("mp4a"):
        return "aac"
    return text


def plan_audio_action(codec: str | None, suffix: str) -> tuple[str, str]:
    """Choose the stored extension and whether to copy or encode.
    RU: Выбирает расширение и нужно ли копировать поток или кодировать.

    Returns ``(suffix, action)`` with action ``keep``, ``remux``, or ``encode``.
    Opus → ``.opus`` (keep when the file is already ``.opus``, otherwise remux
    with stream copy). AAC / m4a → ``.m4a`` the same way. Any other codec is
    encoded to Opus. Unknown codec on an already-final container is ``keep``
    so a copy is not re-encoded.
    RU: Возвращает ``(suffix, action)``: ``keep``, ``remux`` или ``encode``.
    Opus → ``.opus`` (keep, если файл уже ``.opus``, иначе remux с copy потока).
    AAC / m4a → ``.m4a`` так же. Иной кодек кодируется в Opus. Неизвестный кодек
    в уже итоговом контейнере — ``keep``, без перекодирования.
    """
    ext = (suffix or "").lower()
    normalized = _normalize_codec_name(codec)
    if normalized == "opus" or (normalized is None and ext == OPUS_EXTENSION):
        if ext == OPUS_EXTENSION:
            return OPUS_EXTENSION, "keep"
        return OPUS_EXTENSION, "remux"
    if normalized == "aac" or (normalized is None and ext == M4A_EXTENSION):
        if ext == M4A_EXTENSION:
            return M4A_EXTENSION, "keep"
        return M4A_EXTENSION, "remux"
    return OPUS_EXTENSION, "encode"


def build_ffmpeg_audio_command(
    source: str | Path,
    dest: str | Path,
    *,
    action: str,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """Argv that drops video and either copies or encodes the first audio stream.
    RU: Argv, который убирает видео и копирует либо кодирует первый аудиопоток.

    ``remux`` uses ``-c:a copy`` (no re-encode). ADTS AAC (``.aac``) also gets
    the bitstream filter required to mux into m4a; an already-packetized mp4/m4a
    source does not. ``encode`` uses libopus. ``-vn`` and ``-map 0:a:0`` drop
    the video track.
    RU: ``remux`` использует ``-c:a copy`` (без перекодирования). ADTS AAC (``.aac``)
    получает bitstream filter, нужный для mux в m4a; источник mp4/m4a уже в пакетах
    и filter не получает. ``encode`` использует libopus. ``-vn`` и ``-map 0:a:0``
    убирают видеодорожку.
    """
    src = Path(source)
    out = Path(dest)
    binary = ffmpeg_bin or "ffmpeg"
    cmd = [
        binary,
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vn",
        "-map",
        "0:a:0",
    ]
    if action == "remux":
        cmd.extend(["-c:a", "copy"])
        if out.suffix.lower() == M4A_EXTENSION and src.suffix.lower() in {".aac", ".adts"}:
            cmd.extend(["-bsf:a", "aac_adtstoasc"])
        if out.suffix.lower() == M4A_EXTENSION:
            cmd.extend(["-movflags", "+faststart"])
    elif action == "encode":
        cmd.extend([
            "-c:a",
            "libopus",
            "-b:a",
            OPUS_ENCODE_BITRATE,
            "-vbr",
            "on",
            "-application",
            "audio",
        ])
    else:
        raise ValueError(f"unsupported audio action: {action}")
    cmd.append(str(out))
    return cmd


def _probe_stdout(cmd: list[str]) -> str | None:
    """Run a short probe and return stdout, or None when it does not run.
    RU: Запускает короткий зонд и возвращает stdout, или None если он не запустился.
    """
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return completed.stdout or ""


def probe_audio_codec(path: str | Path) -> tuple[bool, str | None]:
    """Return ``(probe_ran, codec)`` for the first audio stream.
    RU: Возвращает ``(probe_ran, codec)`` для первого аудиопотока.

    ``probe_ran`` is False when neither ffprobe nor ffmpeg is on PATH.
    ``codec`` is a normalized name, or None when the file has no readable
    audio stream. A missing binary is not the same as "no audio": the caller
    keeps an already-final ``.opus`` / ``.m4a`` and otherwise reports that
    FFmpeg is required.
    RU: ``probe_ran`` False, когда на PATH нет ни ffprobe, ни ffmpeg.
    ``codec`` — нормализованное имя, или None, если читаемого аудиопотока нет.
    Отсутствие бинарника — не то же самое, что «нет аудио»: вызывающий оставляет
    уже итоговый ``.opus`` / ``.m4a``, иначе сообщает, что нужен FFmpeg.
    """
    audio = Path(path)
    if not audio.is_file():
        return (True, None)
    ffprobe = shutil.which("ffprobe")
    ffmpeg = shutil.which("ffmpeg")
    if not ffprobe and not ffmpeg:
        return (False, None)
    if ffprobe:
        stdout = _probe_stdout([
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name",
            "-of",
            "csv=p=0",
            str(audio),
        ])
        if stdout:
            codec = _normalize_codec_name(stdout.strip().splitlines()[0])
            if codec:
                return (True, codec)
    if ffmpeg:
        try:
            completed = subprocess.run(
                [ffmpeg, "-hide_banner", "-nostdin", "-i", str(audio)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_PROBE_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            completed = None
        if completed is not None:
            match = _AUDIO_CODEC_RE.search(completed.stderr or "")
            if match:
                codec = _normalize_codec_name(match.group(1))
                if codec:
                    return (True, codec)
    return (True, None)


def transcode_audio(
    source: Path,
    dest: Path,
    *,
    action: str,
    timeout: float,
) -> None:
    """Remux with stream copy, or encode to Opus. Raises on failure.
    RU: Remux с copy потока или кодирование в Opus. При сбое бросает ошибку.

    Missing ffmpeg → 503 ``extractor_unavailable``. A hung ffmpeg → 408
    ``download_timeout``. A non-zero exit or an empty output → 503.
    RU: Нет ffmpeg → 503 ``extractor_unavailable``. Зависший ffmpeg → 408
    ``download_timeout``. Ненулевой код или пустой выход → 503.
    """
    binary = shutil.which("ffmpeg")
    if not binary:
        raise SoundManagerError(FFMPEG_ERROR_RU, 503, code="extractor_unavailable")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_audio_command(source, dest, action=action, ffmpeg_bin=binary)
    try:
        completed = subprocess.run(
            cmd,
            timeout=timeout,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except subprocess.TimeoutExpired:
        dest.unlink(missing_ok=True)
        logger.warning("ffmpeg %s timed out after %ss", action, timeout)
        raise SoundManagerError(TIMEOUT_ERROR_RU, 408, code="download_timeout") from None
    except OSError as exc:
        dest.unlink(missing_ok=True)
        logger.warning("ffmpeg %s failed to start: %s", action, exc)
        raise SoundManagerError(FFMPEG_ERROR_RU, 503, code="extractor_unavailable") from None
    if completed.returncode != 0 or not dest.is_file() or dest.stat().st_size <= 0:
        dest.unlink(missing_ok=True)
        logger.warning(
            "ffmpeg %s exit %s: %s",
            action,
            completed.returncode,
            (completed.stderr or "").strip()[-500:],
        )
        raise SoundManagerError(FFMPEG_ERROR_RU, 503, code="extractor_unavailable")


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


def _media_files(work_dir: Path) -> list[Path]:
    """Non-empty files inside ``work_dir``, after junk and hidden names are removed.
    RU: Непустые файлы внутри ``work_dir`` после удаления мусора и скрытых имён.
    """
    kept: list[Path] = []
    for path in list(work_dir.rglob("*")):
        if not path.is_file() or not _inside(path, work_dir):
            continue
        suffix = path.suffix.lower()
        if (
            path.name.startswith(".")
            or suffix in _JUNK_SUFFIXES
            or path.stat().st_size <= 0
        ):
            path.unlink(missing_ok=True)
            continue
        kept.append(path)
    return kept


def _unlink_except(work_dir: Path, keep: Path) -> None:
    """Delete every file in ``work_dir`` except ``keep``.
    RU: Удаляет все файлы в ``work_dir``, кроме ``keep``.
    """
    keep_resolved = keep.resolve()
    for path in list(work_dir.rglob("*")):
        if not path.is_file() or not _inside(path, work_dir):
            continue
        if path.resolve() == keep_resolved:
            continue
        path.unlink(missing_ok=True)


def _finalize_downloaded_media(
    work_dir: Path,
    *,
    max_bytes: int,
    timeout: float,
) -> Path | None:
    """Turn the download into one ``.opus`` or ``.m4a`` and delete the rest.
    RU: Превращает скачанное в один ``.opus`` или ``.m4a`` и удаляет остальное.

    Opus and AAC are not re-encoded: an already-correct container is kept, and
    any other container is remuxed with ``-c:a copy``. Other codecs are encoded
    to Opus. Video files and the pre-remux source are unlinked. Returns None
    when nothing has a readable audio stream.
    RU: Opus и AAC не перекодируются: уже верный контейнер остаётся, другой
    контейнер remux-ится с ``-c:a copy``. Иные кодеки кодируются в Opus.
    Видео и исходник до remux удаляются. None, если читаемого аудиопотока нет.
    """
    confirmed: list[tuple[Path, str | None]] = []
    blocked_without_ffmpeg = False
    for path in _media_files(work_dir):
        probe_ran, codec = probe_audio_codec(path)
        if not probe_ran:
            if path.suffix.lower() in _FINAL_EXTENSIONS:
                confirmed.append((path, None))
            else:
                blocked_without_ffmpeg = True
            continue
        if not codec:
            path.unlink(missing_ok=True)
            continue
        confirmed.append((path, codec))

    if not confirmed:
        if blocked_without_ffmpeg:
            raise SoundManagerError(FFMPEG_ERROR_RU, 503, code="extractor_unavailable")
        return None

    chosen, codec = max(confirmed, key=lambda item: item[0].stat().st_size)
    _unlink_except(work_dir, chosen)
    if chosen.stat().st_size > max_bytes:
        chosen.unlink(missing_ok=True)
        raise SoundManagerError(
            size_error_message(max_bytes),
            400,
            code="download_too_large",
        )

    dest_suffix, action = plan_audio_action(codec, chosen.suffix)
    if action == "keep":
        logger.info("URL audio keep %s (%s)", chosen.name, codec or "unprobed")
        return chosen

    dest = chosen.with_name(f"{chosen.stem}{dest_suffix}")
    if dest.resolve() == chosen.resolve():
        dest = chosen.with_name(f"{chosen.stem}.sounddeck{dest_suffix}")
    logger.info(
        "URL audio %s %s (%s) -> %s",
        action,
        chosen.name,
        codec,
        dest.name,
    )
    transcode_audio(chosen, dest, action=action, timeout=timeout)
    if chosen.resolve() != dest.resolve():
        chosen.unlink(missing_ok=True)
    if dest.name.endswith(f".sounddeck{dest_suffix}"):
        proper = dest.with_name(f"{chosen.stem}{dest_suffix}")
        dest.replace(proper)
        dest = proper
    if dest.stat().st_size > max_bytes:
        dest.unlink(missing_ok=True)
        raise SoundManagerError(
            size_error_message(max_bytes),
            400,
            code="download_too_large",
        )
    return dest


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
        # The caller's finally deletes the work dir, including any video.
        # RU: finally у вызывающего удаляет рабочий каталог, включая видео.
        raise _failure_from_output(
            text,
            max_bytes=max_bytes,
            max_duration_seconds=max_duration_seconds,
        )

    audio = _finalize_downloaded_media(
        work_dir,
        max_bytes=max_bytes,
        timeout=timeout_seconds,
    )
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
